"""Read-only check of the SEC EDGAR name->ticker resolver.

Downloads (and daily-caches) company_tickers.json, then resolves a few sample
company names. Makes NO trades and needs no API key.

    python scripts/smoke_resolve.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import load_config
from src.data.resolve import TickerResolver

SAMPLES = [
    "Apple Inc.", "Meta Platforms, Inc.", "Tesla, Inc.", "JPMorgan Chase & Co.",
    "Exxon Mobil Corporation", "Some Unlisted Private Holding Co.",
]


def main() -> int:
    cfg = load_config()
    cache = cfg.path(cfg.data.get("cache_dir", "data/cache"))
    threshold = int(cfg.section("external").get("fuzzy_match_threshold", 88))
    r = TickerResolver(cache, threshold=threshold)
    print(f"{'name':<40} -> ticker   (threshold={threshold})")
    print("-" * 60)
    for name in SAMPLES:
        print(f"{name:<40} -> {r.resolve(name)}")
    print("-" * 60)
    print("Done (read-only).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
