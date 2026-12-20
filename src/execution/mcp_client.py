"""MCP client plumbing: OAuth (DCR + PKCE), token persistence, and a sync
bridge so the rest of the (synchronous) agent can call an async streamable-HTTP
MCP server without caring that it's async.

The Robinhood agent MCP server is a standard OAuth 2.1 protected resource:
  - dynamic client registration (public client, token_endpoint_auth_method=none)
  - authorization_code + PKCE(S256), refresh_token
The one-time authorization step opens a browser; afterwards the access/refresh
tokens are cached on disk (token_dir, gitignored) and refreshed automatically,
so scheduled/headless runs work until the refresh token itself expires.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import logging
import os
import platform
import sys
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken

log = logging.getLogger("agent.mcp_client")

DEFAULT_MCP_URL = "https://agent.robinhood.com/mcp/trading"
DEFAULT_REDIRECT_PORT = 8765
DEFAULT_SCOPE = "internal"
# Per-call ceilings (seconds). Tool calls are sub-second; connect may include a
# first-time browser OAuth round-trip, so it gets a long but finite bound.
DEFAULT_CALL_TIMEOUT_S = 120.0
DEFAULT_CONNECT_TIMEOUT_S = 600.0

# Canonical shared token cache: one grant per MACHINE, not per checkout.
# Robinhood rotates the refresh token on every use, so two worktrees each
# holding their own tokens.json means N independent grants and N re-consents.
DEFAULT_TOKEN_DIR = "~/.config/stockmarket/rh_mcp"

# Seconds subtracted from the stored lifetime when restoring expiry, so the
# in-SDK refresh fires slightly early instead of racing the server clock.
_EXPIRY_SKEW_S = 300


def resolve_token_dir(order_cfg: dict | None = None, root: Path | None = None) -> Path:
    """Resolve the RH token cache directory.

    Precedence: execution.token_dir config -> RH_TOKEN_DIR env -> canonical
    ~/.config/stockmarket/rh_mcp. A relative path resolves against `root`.
    If the canonical dir has no tokens yet but a legacy repo-relative cache
    (root/data/.rh_mcp) does, the legacy dir is used so existing grants keep
    working until scripts/install.sh migrates the files.
    """
    raw = (order_cfg or {}).get("token_dir") or os.environ.get("RH_TOKEN_DIR")
    if raw:
        p = Path(os.path.expanduser(str(raw)))
        return p if p.is_absolute() else (root or Path.cwd()) / p
    p = Path(os.path.expanduser(DEFAULT_TOKEN_DIR))
    if not (p / "tokens.json").exists() and root is not None:
        legacy = root / "data" / ".rh_mcp"
        if (legacy / "tokens.json").exists():
            log.warning("using legacy token dir %s — run scripts/install.sh to "
                        "migrate to %s", legacy, p)
            return legacy
    return p


def rh_host_allowed() -> bool:
    """RH-connected code runs only on the machine that owns the token cache
    (refresh rotation kills whichever machine refreshes second). Allowed
    hostnames come from RH_ALLOWED_HOSTS (comma list, prefix match, default
    "homeserver"); RH_ALLOW_HOST=1 overrides for deliberate exceptions."""
    if os.environ.get("RH_ALLOW_HOST") == "1":
        return True
    allowed = os.environ.get("RH_ALLOWED_HOSTS", "homeserver")
    node = platform.node().lower()
    return any(node.startswith(a.strip().lower())
               for a in allowed.split(",") if a.strip())


def interactive_auth_allowed() -> bool:
    """The browser authorization flow is allowed only in a deliberate
    interactive session (scripts/rh_mcp_auth.py sets RH_INTERACTIVE_AUTH=1, or
    stdin is a real TTY). Headless jobs must fail fast instead of silently
    blocking on the localhost callback server forever."""
    if os.environ.get("RH_INTERACTIVE_AUTH") == "1":
        return True
    try:
        return sys.stdin.isatty()
    except (ValueError, OSError):
        return False


# --------------------------------------------------------------- token storage
def atomic_write_json(path: Path, payload: dict) -> None:
    """Write JSON via tempfile + os.replace (atomic on APFS), mode 0600.

    A crash mid-write must never leave a truncated tokens.json: with rotating
    refresh tokens, losing the only valid refresh token forces re-consent."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(payload, f)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class FileTokenStorage(TokenStorage):
    """Persists the OAuth client registration + tokens as JSON under a directory.

    Two files: client.json (DCR result) and tokens.json (access/refresh). The
    directory should be gitignored — these are bearer credentials to the user's
    brokerage account.

    tokens.json additionally carries `issued_at` (epoch seconds at persist
    time). The SDK's OAuthToken only stores the RELATIVE `expires_in`, and its
    provider derives expiry solely from in-process token responses — so a
    restarted process would treat an arbitrarily old access token as valid,
    send it, get a 401, and fall into full browser re-consent (the refresh
    token never fires). get_tokens() therefore rewrites `expires_in` to the
    REMAINING lifetime (minus a skew margin) so restored tokens carry a
    truthful relative expiry for ExpiryRestoringOAuthProvider to re-anchor.
    """

    def __init__(self, token_dir: str | Path):
        self.dir = Path(token_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        try:
            self.dir.chmod(0o700)
        except OSError:
            pass
        self._client = self.dir / "client.json"
        self._tokens = self.dir / "tokens.json"

    def _read(self, p: Path) -> dict | None:
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text())
        except (ValueError, OSError):
            return None

    async def get_tokens(self) -> OAuthToken | None:
        d = self._read(self._tokens)
        if not d:
            return None
        issued_at = d.pop("issued_at", None)
        if issued_at is not None and d.get("expires_in") is not None:
            remaining = int(float(issued_at) + float(d["expires_in"])
                            - time.time() - _EXPIRY_SKEW_S)
            d["expires_in"] = max(remaining, 0)
        return OAuthToken(**d)

    async def set_tokens(self, tokens: OAuthToken) -> None:
        payload = json.loads(tokens.model_dump_json())
        payload["issued_at"] = time.time()
        atomic_write_json(self._tokens, payload)

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        d = self._read(self._client)
        return OAuthClientInformationFull(**d) if d else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        atomic_write_json(self._client, json.loads(client_info.model_dump_json()))


class ExpiryRestoringOAuthProvider(OAuthClientProvider):
    """OAuthClientProvider that re-anchors token expiry after loading tokens
    from storage.

    mcp 1.28's _initialize() restores current_tokens but never sets
    context.token_expiry_time, so is_token_valid() is vacuously True for a
    restored (possibly long-dead) token and the proactive-refresh branch never
    runs — the root cause of the repeated Robinhood re-consent prompts. Here,
    after the stock _initialize(), the expiry is recomputed from the restored
    token's expires_in (already rewritten to REMAINING seconds by
    FileTokenStorage.get_tokens), so an expired token is seen as expired and
    the refresh_token grant actually fires. Fix mirrors fastmcp #1649; touches
    private-ish SDK surface, hence the attribute asserts (mcp is pinned)."""

    async def _initialize(self) -> None:
        await super()._initialize()  # type: ignore[misc]
        ctx = getattr(self, "context", None)
        assert ctx is not None and hasattr(ctx, "update_token_expiry") and \
            hasattr(ctx, "token_expiry_time"), \
            "mcp SDK internals changed — revisit ExpiryRestoringOAuthProvider"
        tokens = ctx.current_tokens
        if tokens is not None and tokens.expires_in is not None:
            ctx.update_token_expiry(tokens)


# ------------------------------------------------------- browser OAuth handlers
def _make_oauth_handlers(redirect_port: int):
    """Returns (redirect_handler, callback_handler) for OAuthClientProvider.

    redirect_handler opens the authorization URL in the user's browser.
    callback_handler runs a one-shot localhost HTTP server to capture the
    ?code=&state= redirect, then returns (code, state).
    """

    async def redirect_handler(authorization_url: str) -> None:
        if not interactive_auth_allowed():
            # A headless job reaching this point used to block forever on the
            # localhost callback server — the silent hang behind every "why is
            # autopull stuck / why must I re-approve" incident. Fail loudly.
            from src.ops.notify import alert
            alert("Robinhood re-authorization required",
                  "Cached RH tokens are unusable and this is a headless run. "
                  "Run: RH_INTERACTIVE_AUTH=1 python scripts/rh_mcp_auth.py "
                  "in a GUI session (Screen Sharing on the mini).")
            raise RuntimeError(
                "RH OAuth re-authorization required but this is a headless run "
                "(no TTY, RH_INTERACTIVE_AUTH not set); refusing to block on a "
                "browser flow. Run scripts/rh_mcp_auth.py in a GUI session.")
        print("\nOpening browser to authorize Robinhood access:")
        print(f"  {authorization_url}\n")
        try:
            webbrowser.open(authorization_url)
        except Exception:
            print("  (could not open a browser automatically — open the URL above)")

    async def callback_handler() -> tuple[str, str | None]:
        captured: dict[str, str | None] = {}

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                qs = parse_qs(urlparse(self.path).query)
                captured["code"] = (qs.get("code") or [None])[0]
                captured["state"] = (qs.get("state") or [None])[0]
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(
                    b"<html><body><h3>Authorization received.</h3>"
                    b"You can close this tab and return to the terminal.</body></html>"
                )

            def log_message(self, *args):  # silence
                pass

        def serve_once() -> None:
            with HTTPServer(("localhost", redirect_port), _Handler) as httpd:
                httpd.handle_request()

        await asyncio.get_event_loop().run_in_executor(None, serve_once)
        if not captured.get("code"):
            raise RuntimeError("OAuth callback did not include an authorization code")
        return captured["code"], captured.get("state")

    return redirect_handler, callback_handler


# ------------------------------------------------------------- async/sync bridge
class _AsyncBridge:
    """A dedicated event loop on a background thread; run coroutines from sync
    code via run(). One loop for the lifetime of a connection so the MCP
    session's background tasks stay on a single loop."""

    def __init__(self):
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()

    def run(self, coro, timeout: float | None = None):
        """Run `coro` on the bridge loop and wait at most `timeout` seconds.
        On timeout the in-flight task is cancelled and TimeoutError raised —
        a caller must never block forever on a dead socket (2026-09-08: one
        half-open RH request froze the conductor's main thread for 5 hours)."""
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        try:
            return fut.result(timeout)
        except concurrent.futures.TimeoutError:
            fut.cancel()
            raise TimeoutError(f"MCP call timed out after {timeout:.0f}s") from None

    def close(self):
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)
        self._loop.close()


# ------------------------------------------------------------------- connection
class McpConnection:
    """Synchronous facade over an authenticated streamable-HTTP MCP session.

    connect() establishes (and, first time, browser-authorizes) the session and
    lists tools. call(name, args) invokes a tool and returns its parsed result.
    """

    def __init__(self, url: str = DEFAULT_MCP_URL, token_dir: str | Path = "data/.rh_mcp",
                 redirect_port: int = DEFAULT_REDIRECT_PORT, scope: str = DEFAULT_SCOPE):
        self.url = url
        self.token_dir = token_dir
        self.redirect_port = redirect_port
        self.scope = scope
        self._bridge: _AsyncBridge | None = None
        self._session: ClientSession | None = None
        self._stack = None
        self.tools: dict[str, Any] = {}

    # -- lifecycle
    def connect(self) -> None:
        if self._session is not None:
            return
        if not rh_host_allowed():
            raise RuntimeError(
                f"Robinhood is disabled on host '{platform.node()}': the mini "
                "owns the RH token cache and refresh rotation kills whichever "
                "machine refreshes second. Set RH_ALLOW_HOST=1 only for a "
                "deliberate exception.")
        # Out-of-band refresh BEFORE the session: the SDK's in-flow refresh has
        # sharp edges (zero skew margin; 401 always means full re-consent), so
        # every connection starts from a token that is fresh for >= the margin.
        # Best-effort: a transport hiccup here falls through to the SDK path.
        try:
            from src.execution.rh_token import RhAuthDead, ensure_fresh
            ensure_fresh(self.token_dir)
        except RhAuthDead:
            raise
        except Exception as e:
            log.warning("pre-connect token refresh skipped (%s: %s)",
                        type(e).__name__, e)
        self._bridge = _AsyncBridge()
        self._bridge.run(self._aconnect(), timeout=DEFAULT_CONNECT_TIMEOUT_S)

    async def _aconnect(self) -> None:
        from contextlib import AsyncExitStack

        redirect_uri = f"http://localhost:{self.redirect_port}/callback"
        client_metadata = OAuthClientMetadata(
            client_name="stockMarket trading agent",
            redirect_uris=[redirect_uri],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            token_endpoint_auth_method="none",
            scope=self.scope,
        )
        redirect_handler, callback_handler = _make_oauth_handlers(self.redirect_port)
        auth = ExpiryRestoringOAuthProvider(
            server_url=self.url,
            client_metadata=client_metadata,
            storage=FileTokenStorage(self.token_dir),
            redirect_handler=redirect_handler,
            callback_handler=callback_handler,
        )
        self._stack = AsyncExitStack()
        read, write, _ = await self._stack.enter_async_context(
            streamablehttp_client(self.url, auth=auth))
        self._session = await self._stack.enter_async_context(ClientSession(read, write))
        await self._session.initialize()
        listed = await self._session.list_tools()
        self.tools = {t.name: t for t in listed.tools}

    def close(self) -> None:
        if self._bridge is None:
            return
        try:
            if self._stack is not None:
                # Bounded: streamable-HTTP teardown can hang on a held SSE
                # stream; stop the loop regardless rather than block the caller.
                self._bridge.run(self._stack.aclose(), timeout=5)
        except Exception:
            pass
        finally:
            self._bridge.close()
            self._bridge = None
            self._session = None
            self._stack = None

    # -- calls
    def call(self, name: str, arguments: dict | None = None,
             timeout: float | None = None) -> Any:
        if self._session is None:
            raise RuntimeError("MCP session not connected; call connect() first")
        res = self._bridge.run(self._session.call_tool(name, arguments or {}),
                               timeout=DEFAULT_CALL_TIMEOUT_S if timeout is None else timeout)
        return _parse_tool_result(res)


def _parse_tool_result(res) -> Any:
    """Extract a Python object from a CallToolResult.

    Prefers structuredContent; otherwise parses the first text block as JSON,
    falling back to the raw text. Raises on tool-reported errors.
    """
    if getattr(res, "isError", False):
        text = _first_text(res) or "tool returned an error"
        raise RuntimeError(f"MCP tool error: {text}")
    sc = getattr(res, "structuredContent", None)
    if sc:
        # MCP wraps non-object results under {"result": ...}
        return sc.get("result", sc) if isinstance(sc, dict) else sc
    text = _first_text(res)
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def _first_text(res) -> str | None:
    for block in getattr(res, "content", None) or []:
        t = getattr(block, "text", None)
        if t is not None:
            return t
    return None
