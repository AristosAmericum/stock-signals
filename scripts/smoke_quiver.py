"""Read-only Quiver connectivity check.

Pulls each dataset we use, printing raw row counts + raw columns (to verify/
refine normalizers) and the canonical row count. Makes NO trades and touches
nothing in Robinhood. Requires QUIVER_TOKEN in .env.

    python scripts/smoke_quiver.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import load_config
from src.data.quiver import DATASETS, QuiverClient


def main() -> int:
    cfg = load_config()
    cfg.secrets.require("quiver_token")
    client = QuiverClient(cfg.secrets.quiver_token, cfg.path(cfg.data.get("cache_dir", "data/cache")))

    print(f"{'dataset':<12} {'raw_rows':>8} {'canon_rows':>10}  raw_columns")
    print("-" * 90)
    failures = 0
    for i, name in enumerate(DATASETS):
        if i:
            time.sleep(1.5)  # space out live calls to avoid API throttling
        try:
            raw = client.pull_raw(name, use_cache=False)
            _, normalizer = DATASETS[name]
            canon = normalizer(raw)
            cols = ", ".join(map(str, raw.columns[:12]))
            print(f"{name:<12} {len(raw):>8} {len(canon):>10}  {cols}")
            if not raw.empty and canon.empty:
                print(f"             ^ WARNING: {name} normalized to empty — check column mapping")
        except Exception as e:
            failures += 1
            print(f"{name:<12} {'ERROR':>8}  {type(e).__name__}: {e}")
    print("-" * 90)
    print("Done. No trades placed (read-only)." if not failures
          else f"Done with {failures} dataset error(s).")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
