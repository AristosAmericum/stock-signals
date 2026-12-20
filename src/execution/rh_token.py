"""Out-of-band Robinhood OAuth token refresh.

The mcp SDK refreshes only in-flow, with zero clock-skew margin, and its 401
path goes straight to full browser re-consent — so headless reliability comes
from refreshing OUTSIDE the MCP session: at the top of every job (called from
McpConnection.connect) and from a periodic launchd keep-alive job, so the
rotating refresh-token chain never goes idle long enough to lapse (observed
lapse < ~6.5 weeks; access-token TTL observed ~3 days, but treat both as
variable).

Robinhood's AS metadata (…/.well-known/oauth-authorization-server/mcp/trading)
confirms: token_endpoint https://api.robinhood.com/oauth2/token/ (trailing
slash matters), grant_types authorization_code+refresh_token, PKCE S256,
token_endpoint_auth_method "none" — so a refresh needs only refresh_token +
client_id. Robinhood ROTATES the refresh token on every use and invalidates
the old one immediately, hence the hard rules encoded here:

  - all refreshes serialize behind an fcntl lock next to tokens.json;
  - tokens are RE-READ after acquiring the lock (another process may have
    already refreshed);
  - the new token response is persisted atomically BEFORE it is used — a
    crash between refresh and persist would strand the only valid refresh
    token in memory and force re-consent;
  - invalid_grant is a dead-end (chain revoked/lapsed): alert the operator
    and raise, never loop into the browser flow from a headless job.

CLI (used by launchd/com.graham.stockmarket.rhrefresh + verification):
    python -m src.execution.rh_token             # ensure fresh (default margin)
    python -m src.execution.rh_token --margin 129600
    python -m src.execution.rh_token --status    # print status JSON, no refresh
Exit codes: 0 ok/refreshed · 2 no tokens · 3 chain dead (re-auth needed) ·
1 transient error (kept old tokens).
"""
from __future__ import annotations

import argparse
import fcntl
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import httpx

log = logging.getLogger("agent.rh_token")

DEFAULT_TOKEN_URL = "https://api.robinhood.com/oauth2/token/"
# Refresh when less than this many seconds of access-token life remain.
# 24h default: >> any single job's runtime, << the ~3d observed TTL.
DEFAULT_MARGIN_S = int(os.environ.get("RH_REFRESH_MARGIN_S", 24 * 3600))

_RETRY_DELAYS = (2.0, 8.0)  # transport retries inside one ensure_fresh call

# Only these response fields are persisted. RH's token endpoint returns
# non-standard extras (backup_code, user_uuid, ...) that OAuthToken/pydantic
# must never see, and that we must never write to disk.
_PERSIST_FIELDS = ("access_token", "refresh_token", "expires_in", "scope",
                   "token_type")


class RhAuthDead(RuntimeError):
    """The refresh-token chain is revoked/lapsed — interactive re-auth needed."""


def _read_json(p: Path) -> dict | None:
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def token_status(token_dir: str | Path) -> dict[str, Any]:
    """Inspection-only summary (Health tab / --status / verification).

    Never includes token material — ages and booleans only."""
    d = Path(token_dir)
    tokens = _read_json(d / "tokens.json")
    client = _read_json(d / "client.json")
    now = time.time()
    out: dict[str, Any] = {
        "token_dir": str(d),
        "client_registered": bool(client and client.get("client_id")),
        "tokens_present": bool(tokens and tokens.get("access_token")),
        "has_refresh_token": bool(tokens and tokens.get("refresh_token")),
        "issued_at": None, "expires_at": None, "remaining_s": None,
    }
    if tokens:
        issued = tokens.get("issued_at")
        ttl = tokens.get("expires_in")
        if issued is not None:
            out["issued_at"] = float(issued)
            if ttl is not None:
                out["expires_at"] = float(issued) + float(ttl)
                out["remaining_s"] = int(out["expires_at"] - now)
    return out


def _refresh_request(token_url: str, refresh_token: str, client_id: str) -> httpx.Response:
    return httpx.post(
        token_url,
        data={"grant_type": "refresh_token",
              "refresh_token": refresh_token,
              "client_id": client_id},
        headers={"Accept": "application/json"},
        timeout=30.0,
    )


def ensure_fresh(token_dir: str | Path, margin_s: int = DEFAULT_MARGIN_S,
                 token_url: str | None = None) -> str:
    """Refresh the cached RH tokens if fewer than margin_s seconds remain.

    Returns one of: 'ok' (fresh enough), 'refreshed', 'missing' (no usable
    cache — first-time auth needed), 'error' (transient failure, old tokens
    kept). Raises RhAuthDead on invalid_grant.
    """
    d = Path(token_dir)
    token_url = token_url or os.environ.get("RH_TOKEN_URL", DEFAULT_TOKEN_URL)

    tokens = _read_json(d / "tokens.json")
    client = _read_json(d / "client.json")
    if not tokens or not tokens.get("refresh_token") or not client or \
            not client.get("client_id"):
        log.warning("no usable RH token cache in %s (run scripts/rh_mcp_auth.py)", d)
        return "missing"

    if _remaining(tokens) > margin_s:
        return "ok"

    d.mkdir(parents=True, exist_ok=True)
    lock_path = d / "refresh.lock"
    with open(lock_path, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            # Another process may have refreshed while we waited on the lock.
            tokens = _read_json(d / "tokens.json") or tokens
            if _remaining(tokens) > margin_s:
                return "ok"
            return _do_refresh(d, tokens, client, token_url)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _remaining(tokens: dict) -> float:
    issued = tokens.get("issued_at")
    ttl = tokens.get("expires_in")
    if issued is None or ttl is None:
        return 0.0  # unknown issue time: treat as expired -> refresh now
    return float(issued) + float(ttl) - time.time()


def _do_refresh(d: Path, tokens: dict, client: dict, token_url: str) -> str:
    from src.execution.mcp_client import atomic_write_json
    from src.ops.notify import alert

    last_exc: Exception | None = None
    for attempt, delay in enumerate((0.0, *_RETRY_DELAYS)):
        if delay:
            time.sleep(delay)
        try:
            resp = _refresh_request(token_url, tokens["refresh_token"],
                                    client["client_id"])
        except Exception as e:
            last_exc = e
            log.warning("RH token refresh transport error (try %d): %s",
                        attempt + 1, e)
            continue

        if resp.status_code == 200:
            try:
                body = resp.json()
            except ValueError:
                log.error("RH token refresh returned non-JSON 200")
                return "error"
            new = {k: body[k] for k in _PERSIST_FIELDS if body.get(k) is not None}
            if not new.get("access_token"):
                log.error("RH token refresh 200 without access_token")
                return "error"
            # RH rotates the refresh token; if a response ever omits it, the
            # old one may still be live — keep it rather than dropping it.
            new.setdefault("refresh_token", tokens["refresh_token"])
            new.setdefault("scope", tokens.get("scope"))
            new.setdefault("token_type", tokens.get("token_type", "Bearer"))
            new["issued_at"] = time.time()
            # Persist FIRST: after this line the rotated refresh token is on
            # disk and a crash costs nothing.
            atomic_write_json(d / "tokens.json", new)
            log.info("RH tokens refreshed (ttl %ss)", new.get("expires_in"))
            return "refreshed"

        body_text = resp.text[:300]
        if resp.status_code in (400, 401) and "invalid_grant" in body_text:
            alert("Robinhood refresh-token chain is dead",
                  "invalid_grant from the token endpoint — the refresh token "
                  "was revoked or lapsed. Re-auth: RH_INTERACTIVE_AUTH=1 "
                  "python scripts/rh_mcp_auth.py in a GUI session on the mini.")
            raise RhAuthDead(f"invalid_grant from {token_url}")
        if resp.status_code in (500, 502, 503, 504, 429):
            log.warning("RH token refresh HTTP %s (try %d)", resp.status_code,
                        attempt + 1)
            continue
        log.error("RH token refresh failed: HTTP %s %s", resp.status_code, body_text)
        return "error"

    log.error("RH token refresh exhausted retries (%s)", last_exc)
    return "error"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--margin", type=int, default=DEFAULT_MARGIN_S,
                    help="refresh when fewer than this many seconds remain")
    ap.add_argument("--status", action="store_true",
                    help="print token status JSON and exit (no refresh)")
    ap.add_argument("--token-dir", default=None,
                    help="override token dir (default: canonical resolution)")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    from src.config import ROOT, load_config
    from src.execution.mcp_client import resolve_token_dir
    cfg = load_config()
    token_dir = Path(args.token_dir) if args.token_dir else \
        resolve_token_dir(cfg.execution, root=ROOT)

    if args.status:
        print(json.dumps(token_status(token_dir), indent=2))
        return 0

    from src.execution.mcp_client import rh_host_allowed
    if not rh_host_allowed():
        print("refusing to refresh: RH token ownership belongs to the mini "
              "(RH_ALLOW_HOST=1 overrides deliberately)")
        return 1

    try:
        status = ensure_fresh(token_dir, margin_s=args.margin)
    except RhAuthDead:
        print(json.dumps({"status": "dead", **token_status(token_dir)}, indent=2))
        return 3
    print(json.dumps({"status": status, **token_status(token_dir)}, indent=2))
    return {"ok": 0, "refreshed": 0, "missing": 2}.get(status, 1)


if __name__ == "__main__":
    raise SystemExit(main())
