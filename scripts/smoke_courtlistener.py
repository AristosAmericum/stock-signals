"""Read-only check of the CourtListener SCOTUS signal.

Runs ONE daily-cached SCOTUS sweep (needs COURTLISTENER_TOKEN; rate-limited to
125 req/day) and prints the resolved, signed canonical events. Makes NO trades.

    python scripts/smoke_courtlistener.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import load_config
from src.data.courtlistener import CourtListenerClient
from src.data.resolve import TickerResolver


def main() -> int:
    cfg = load_config()
    cache = cfg.path(cfg.data.get("cache_dir", "data/cache"))
    ext = cfg.section("external")
    clcfg = ext.get("courtlistener", {}) or {}
    resolver = TickerResolver(cache, threshold=int(ext.get("fuzzy_match_threshold", 88)))
    cl = CourtListenerClient(cfg.secrets.courtlistener_token, resolver, cache,
                             sweep_days=int(clcfg.get("sweep_days", 120)),
                             max_pages=int(clcfg.get("max_pages", 5)))
    df = cl.pull()
    print(f"status={df.attrs.get('status')}  signed SCOTUS events={len(df)}")
    if not df.empty:
        print(df.to_string(index=False))
    else:
        print("  (no rows — missing token, throttled, or no public-company parties)")
    print("Done (read-only).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
