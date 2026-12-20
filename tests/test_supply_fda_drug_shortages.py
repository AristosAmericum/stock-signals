"""Network-free transform tests for the `fda_drug_shortages` loader.

Mirrors the split-transform discipline of test_dataset.py: the openFDA fetch is
separated from `shortages_to_frame`, so we exercise the tidy transform on a
synthetic shortages-JSON fixture with zero network. Asserts:
  - tidy frame has EXACTLY the 6 target `supply_shortage` columns
  - FDA status -> {current, resolved} mapping (Current / To Be Discontinued /
    Discontinued all collapse to current; only Resolved -> resolved)
  - date_resolved is set (from change_date) only for resolved rows, NULL otherwise
  - dates normalize MM/DD/YYYY -> ISO YYYY-MM-DD
  - product prefers proprietary/brand over generic
  - manufacturer/company -> ticker via the starter map
  - rows with no product are dropped; natural-key dedupe holds
"""
import pandas as pd

from src.dataset import fda_drug_shortages as fds


# A synthetic openFDA drug/shortages.json "results" array covering the cases the
# transform must handle.
SAMPLE = [
    {  # ongoing shortage, brand name present, maps to PFE via Hospira
        "generic_name": "Lorazepam Injection",
        "proprietary_name": "ATIVAN",
        "company_name": "Hospira, Inc., a Pfizer Company",
        "status": "Current",
        "initial_posting_date": "09/05/2018",
        "change_date": "06/11/2026",
        "update_date": "06/11/2026",
        "openfda": {"manufacturer_name": ["Hospira"], "brand_name": ["LORAZEPAM"]},
    },
    {  # resolved shortage -> resolved + date_resolved from change_date; maps PFE
        "generic_name": "Hydrocortisone Sodium Succinate Injection",
        "company_name": "Hospira, Inc., a Pfizer Company",
        "status": "Resolved",
        "initial_posting_date": "03/24/2023",
        "change_date": "02/24/2026",
        "update_date": "02/24/2026",
        "openfda": {"manufacturer_name": ["Hospira"]},
    },
    {  # "To Be Discontinued" is still an active shortage -> current; Teva
        "generic_name": "Potassium Chloride ER Tablet",
        "proprietary_name": "KLOR-CON",
        "company_name": "Teva Pharmaceuticals USA",
        "status": "To Be Discontinued",
        "initial_posting_date": "07/23/2025",
        "change_date": "07/23/2025",
        "openfda": {"manufacturer_name": ["Teva"]},
    },
    {  # unknown maker -> ticker None, falls back to generic_name for product
        "generic_name": "Sodium Chloride Injection",
        "company_name": "Some Obscure Generics LLC",
        "status": "Current",
        "initial_posting_date": "01/02/2024",
        "openfda": {},
    },
    {  # no product at all -> dropped
        "company_name": "Pfizer Inc.",
        "status": "Current",
        "initial_posting_date": "01/01/2024",
    },
]


def _frame():
    return fds.shortages_to_frame(SAMPLE, fds._maker_map(_cfg()))


class _Cfg:
    """Minimal config stub mirroring Config.section() (the real API the loader uses)."""

    def __init__(self, data=None):
        self._d = data or {}

    def section(self, name):
        return self._d.get(name, {}) or {}


def _cfg(data=None):
    return _Cfg(data)


def test_tidy_has_exactly_six_target_columns():
    df = _frame()
    assert list(df.columns) == [
        "ticker", "product", "date_added", "date_resolved", "status", "source"
    ]
    # the no-product row is dropped -> 4 staged rows
    assert len(df) == 4
    assert (df["source"] == "fda_drug_shortages").all()


def test_status_mapping_collapses_to_two_values():
    df = _frame()
    by_product = dict(zip(df["product"], df["status"]))
    assert by_product["ATIVAN"] == "current"                     # Current
    assert by_product["KLOR-CON"] == "current"                   # To Be Discontinued
    assert by_product["Hydrocortisone Sodium Succinate Injection"] == "resolved"
    assert set(df["status"]) <= {"current", "resolved"}


def test_resolved_date_only_for_resolved_rows():
    df = _frame()
    resolved = df[df["status"] == "resolved"].iloc[0]
    assert resolved["date_resolved"] == "2026-02-24"            # from change_date, ISO
    # every ongoing/current row has NULL date_resolved
    assert df[df["status"] == "current"]["date_resolved"].isna().all()


def test_dates_normalized_to_iso():
    df = _frame()
    row = df[df["product"] == "ATIVAN"].iloc[0]
    assert row["date_added"] == "2018-09-05"


def test_product_prefers_proprietary_then_generic():
    df = _frame()
    products = set(df["product"])
    # proprietary used when present
    assert "ATIVAN" in products and "KLOR-CON" in products
    # falls back to generic when no proprietary/brand
    assert "Sodium Chloride Injection" in products
    assert "Hydrocortisone Sodium Succinate Injection" in products


def test_ticker_mapped_via_maker_dict():
    df = _frame()
    by_product = dict(zip(df["product"], df["ticker"]))
    assert by_product["ATIVAN"] == "PFE"        # Hospira -> PFE
    assert by_product["KLOR-CON"] == "TEVA"     # Teva -> TEVA
    assert by_product["Hydrocortisone Sodium Succinate Injection"] == "PFE"
    assert pd.isna(by_product["Sodium Chloride Injection"])  # unknown maker -> no ticker


def test_config_override_extends_maker_map():
    cfg = _cfg({"supply_chain": {"fda_drug_shortages": {
        "maker_ticker_map": {"Some Obscure Generics": "OBSC"}}}})
    df = fds.shortages_to_frame(SAMPLE, fds._maker_map(cfg))
    by_product = dict(zip(df["product"], df["ticker"]))
    assert by_product["Sodium Chloride Injection"] == "OBSC"


def test_empty_and_garbage_input_is_safe():
    import pandas as pd
    empty = fds.shortages_to_frame([], {})
    assert list(empty.columns) == fds.SHORTAGE_COLS and empty.empty
    # non-dict entries are skipped, not fatal
    junk = fds.shortages_to_frame([None, 42, "x"], {})
    assert junk.empty
    assert isinstance(empty, pd.DataFrame)


def test_natural_key_dedupe():
    dup = SAMPLE[:1] + SAMPLE[:1]  # same product+date_added+source twice
    df = fds.shortages_to_frame(dup, fds._maker_map(_cfg()))
    assert len(df) == 1
