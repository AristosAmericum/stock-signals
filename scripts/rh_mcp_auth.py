"""One-time Robinhood MCP authorization + read-only validation.

Run this once to connect the agent to your Robinhood account. It:
  1. connects to the Robinhood agent MCP server (opens a browser to authorize),
  2. caches OAuth tokens under data/.rh_mcp/ for headless reuse,
  3. prints the tool list, then dumps sample responses from the READ tools and
     simulates one order via review_equity_order (NO real order is placed).

The samples confirm the field mapping in src/execution/robinhood.py.

    python scripts/rh_mcp_auth.py
"""
import json
import os
import signal
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import ROOT, load_config
from src.execution.mcp_client import DEFAULT_MCP_URL, McpConnection, resolve_token_dir

# This script IS the deliberate interactive auth path; mark it so the headless
# guard in mcp_client never blocks it (e.g. when run via Screen Sharing where
# stdin may not be a TTY).
os.environ.setdefault("RH_INTERACTIVE_AUTH", "1")

# Output is mirrored to a temp file so it can be read after the terminal is
# cleared; it is auto-deleted on the next run, and meant to be removed once read.
OUT_FILE = Path(tempfile.gettempdir()) / "rh_mcp_auth_output.json"
_CAPTURE: dict = {}


def _watchdog(seconds: int = 120) -> None:
    if hasattr(signal, "SIGALRM"):
        signal.signal(signal.SIGALRM,
                      lambda *_: (_flush(), print("\nTIMEOUT — no auth completed",
                                                  flush=True), os._exit(2)))
        signal.alarm(seconds)


def _flush() -> None:
    try:
        OUT_FILE.write_text(json.dumps(_CAPTURE, indent=2, default=str))
        OUT_FILE.chmod(0o600)
    except OSError:
        pass


def _show(conn, label, name, args):
    try:
        r = conn.call(name, args)
        _CAPTURE[name] = r
        print(f"\n===== {label} ({name}) =====", flush=True)
        print(json.dumps(r, indent=2, default=str)[:2500], flush=True)
        return r
    except Exception as e:
        _CAPTURE[name] = {"_error": str(e)}
        print(f"\n===== {label} ({name}) ERROR: {e}", flush=True)
        return None


def main() -> int:
    _watchdog(120)
    OUT_FILE.unlink(missing_ok=True)  # clear any stale prior output
    cfg = load_config()
    ex = cfg.execution
    conn = McpConnection(
        url=ex.get("mcp_url", DEFAULT_MCP_URL),
        token_dir=str(resolve_token_dir(ex, root=ROOT)),
        redirect_port=int(ex.get("oauth_redirect_port", 8765)),
    )
    print("Connecting to Robinhood MCP (a browser may open to authorize)...", flush=True)
    conn.connect()
    _CAPTURE["tools"] = sorted(conn.tools)
    print(f"\nConnected. {len(conn.tools)} tools cached.", flush=True)
    print("Tools:", ", ".join(sorted(conn.tools)), flush=True)

    accts = _show(conn, "ACCOUNTS", "get_accounts", {})
    acct_no = None
    rows = accts if isinstance(accts, list) else (
        (accts or {}).get("results") or (accts or {}).get("accounts") or [])
    if rows and isinstance(rows[0], dict):
        acct_no = rows[0].get("account_number") or rows[0].get("number")
    print(f"\n>>> account_number = {acct_no}", flush=True)

    if acct_no:
        _show(conn, "PORTFOLIO", "get_portfolio", {"account_number": acct_no})
        _show(conn, "POSITIONS", "get_equity_positions", {"account_number": acct_no})
        _show(conn, "REVIEW (simulation, no order placed)", "review_equity_order",
              {"account_number": acct_no, "symbol": "AAPL", "side": "buy",
               "type": "market", "dollar_amount": "5"})
    _show(conn, "QUOTES", "get_equity_quotes", {"symbols": ["AAPL", "MSFT"]})

    _flush()
    print("\nDone. No orders placed (review only). Tokens cached for headless runs.",
          flush=True)
    print(f"Full output saved to: {OUT_FILE}", flush=True)
    print("(temporary — delete it once read; auto-cleared on next run)", flush=True)
    sys.stdout.flush()
    os._exit(0)  # skip async teardown (avoids streamable-HTTP aclose hang)


if __name__ == "__main__":
    raise SystemExit(main())
