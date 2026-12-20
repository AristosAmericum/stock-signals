"""Read-only check of the Congress.gov + congress-legislators data layer.

Builds the bioguide->committee map (no key) and pulls recent advanced bills
(needs CONGRESS_GOV_API_KEY). Prints shapes so the field mappings can be verified
against the live JSON before tuning. Makes NO trades.

    python scripts/smoke_congress_gov.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import load_config
from src.data.congress_gov import CongressGovClient


def main() -> int:
    cfg = load_config()
    cache = cfg.path(cfg.data.get("cache_dir", "data/cache"))
    cg = CongressGovClient(cfg.secrets.congress_gov_key, cache)

    print("== committee map (congress-legislators, no key) ==")
    cmap = cg.committee_map()
    print(f"members mapped: {len(cmap)}")
    for bio, committees in list(cmap.items())[:3]:
        print(f"  {bio}: {sorted(committees)[:3]}")

    print("\n== recent advanced bills (Congress.gov API) ==")
    bills = cg.recent_bills()
    print(f"status={bills.attrs.get('status')}  rows={len(bills)}")
    if not bills.empty:
        print(bills.head(10).to_string(index=False))
    else:
        print("  (no rows — missing key or none matched passage keywords)")
    print("\nDone (read-only).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
