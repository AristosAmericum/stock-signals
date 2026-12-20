# Congress Sell-Side Edge Study Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A research-only study answering: do any slices of congress SELL disclosures predict underperformance vs SPY? Output = per-slice PASS/FAIL/INCONCLUSIVE verdict against pre-registered criteria.

**Architecture:** New `src/research/sell_study.py` built on the existing T2 harness — `panel.py` supplies point-in-time price/event machinery, `signal_eval.congress_event_study` supplies the sign-adjusted event study. Sell study adds: a Stock Watcher member-name bridge to BioGuide IDs, five slice builders (pure event-frame → mask functions), a ticker-week collapse, a short-basket simulation, and a verdict runner wired into `python -m src.research.run --study sells`.

**Tech Stack:** Python 3.13, pandas/numpy, rapidfuzz (already a dep), pyyaml (already a dep), sqlite3 stdlib, pytest. NO new dependencies.

**Spec:** `docs/superpowers/specs/2026-07-09-congress-sell-study-design.md` — criteria in §5 are pre-registered; do not adjust thresholds during implementation.

## Global Constraints

- Tests are network-free (convention of `tests/test_research.py`: synthetic fixtures, no DB).
- `data/reference.sqlite` is read via plain `sqlite3.connect` SELECTs only — never write to it.
- Nothing in `src/research/` may import from `src/execution/` (existing guard test enforces this).
- Pre-registered constants, verbatim from spec §5: `PASS_T = 2.0`, `MIN_N_AGG = 100`, `MIN_N_MEMBER = 50`, horizons judged = 20d and 60d only, cost haircut = 20 bps round-trip, era split for criterion 3 = 2024-01-01, minimum per-era n = 20.
- Point-in-time rules: entry at first trading day ≥ `report_date`; S1 track record uses only trades whose 20d return window COMPLETED before the event's report_date; S3 cluster entry = the date the second member's sell was disclosed. NEVER join KB `member_scores` (full-sample = look-ahead).
- Commit after every task with the trailer `Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>`.
- Run tests as `source .venv/bin/activate && python -m pytest ...` from repo root.

---

### Task 1: Stock Watcher keeps the member name

`data_sources._norm_watcher` currently drops the member's name, which S1/S2/S3 need. House rows carry `representative`, Senate rows carry `senator`.

**Files:**
- Modify: `src/research/data_sources.py:61-87` (`_norm_watcher`)
- Test: `tests/test_sell_study.py` (create)

**Interfaces:**
- Consumes: nothing new.
- Produces: `_norm_watcher(rows, chamber)` output gains a `member_name` string column (may be empty string when the feed lacks it). `stock_watcher_congress()` therefore carries `member_name` too.

- [ ] **Step 1: Write the failing test**

Create `tests/test_sell_study.py`:

```python
"""Sell-side edge study tests: no network, no DB (synthetic fixtures)."""
import numpy as np
import pandas as pd

from src.research import data_sources


# ------------------------------------------------------------- data sources
def test_norm_watcher_keeps_member_name():
    house = data_sources._norm_watcher([{
        "ticker": "AAPL", "type": "sale_full", "transaction_date": "2022-03-01",
        "disclosure_date": "2022-03-20", "amount": "$1,001 - $15,000",
        "representative": "Hon. Nancy Pelosi",
    }], "house")
    senate = data_sources._norm_watcher([{
        "ticker": "MSFT", "type": "Purchase", "transaction_date": "2022-04-01",
        "disclosure_date": "2022-04-10", "amount": "$15,001 - $50,000",
        "senator": "Thomas R. Carper",
    }], "senate")
    assert house.loc[0, "member_name"] == "Hon. Nancy Pelosi"
    assert senate.loc[0, "member_name"] == "Thomas R. Carper"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_sell_study.py::test_norm_watcher_keeps_member_name -v`
Expected: FAIL with `KeyError: 'member_name'`

- [ ] **Step 3: Implement**

In `src/research/data_sources.py`, inside `_norm_watcher`'s row loop, the appended dict currently ends with `"amount_mid": mid, "chamber": chamber,`. Add one key:

```python
        out.append({
            "ticker": tkr, "txn_type": side,
            "txn_date": r.get("transaction_date") or r.get("Traded"),
            "report_date": r.get("disclosure_date") or r.get("Filed") or r.get("report_date"),
            "amount_mid": mid, "chamber": chamber,
            "member_name": (r.get("representative") or r.get("senator")
                            or r.get("Name") or "").strip(),
        })
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_sell_study.py -v`
Expected: PASS (1 test). NOTE: the file imports only `data_sources` for now; Task 2 extends the import to `from src.research import data_sources, sell_study`.

- [ ] **Step 5: Regression check + commit**

Run: `python -m pytest tests/test_research.py -q`
Expected: all pass (Stock Watcher consumers ignore extra columns).

```bash
git add src/research/data_sources.py tests/test_sell_study.py
git commit -m "feat(research): stock watcher rows keep member_name

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 2: Name→BioGuide bridge (pure matching + cached fetch)

Stock Watcher rows are name-keyed. Bridge them to BioGuide via the congress-legislators YAML (current + historical files — historical matters because 2020-2023 traders may have left office).

**Files:**
- Create: `src/research/sell_study.py`
- Test: `tests/test_sell_study.py`

**Interfaces:**
- Consumes: `rapidfuzz.fuzz/process` (same import pattern as `src/data/resolve.py:35`).
- Produces:
  - `name_pairs(legislators: list[dict]) -> pd.DataFrame` with columns `[alias, bioguide]` (multiple alias rows per member).
  - `match_names(names: list[str], pairs: pd.DataFrame, threshold: int = 90) -> dict[str, str | None]`.
  - `load_legislators(cache_dir: Path = CACHE) -> list[dict]` (network, day-cached).
  - `build_bridge(names: list[str]) -> dict[str, str | None]` (fetch + match + audit CSV at `data/research/member_bridge_audit.csv`).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_sell_study.py` (and extend the import line to `from src.research import data_sources, sell_study`):

```python
# ------------------------------------------------------------- name bridge
def _legislators():
    return [
        {"id": {"bioguide": "P000197"},
         "name": {"first": "Nancy", "last": "Pelosi", "official_full": "Nancy Pelosi"}},
        {"id": {"bioguide": "C000174"},
         "name": {"first": "Thomas", "last": "Carper", "official_full": "Thomas R. Carper"}},
    ]


def test_name_pairs_builds_aliases():
    pairs = sell_study.name_pairs(_legislators())
    assert set(pairs.columns) == {"alias", "bioguide"}
    assert "Nancy Pelosi" in set(pairs["alias"])
    assert "Thomas Carper" in set(pairs["alias"])         # first+last alias
    assert "Thomas R. Carper" in set(pairs["alias"])      # official_full alias


def test_match_names_exact_honorific_and_miss():
    pairs = sell_study.name_pairs(_legislators())
    got = sell_study.match_names(
        ["Nancy Pelosi", "Hon. Nancy Pelosi", "Thomas R. Carper", "Zzz Qqq"], pairs)
    assert got["Nancy Pelosi"] == "P000197"
    assert got["Hon. Nancy Pelosi"] == "P000197"          # honorific stripped
    assert got["Thomas R. Carper"] == "C000174"
    assert got["Zzz Qqq"] is None                          # below threshold
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_sell_study.py -v`
Expected: 2 FAIL with `ModuleNotFoundError: No module named 'src.research.sell_study'` (or ImportError), 1 PASS.

- [ ] **Step 3: Implement**

Create `src/research/sell_study.py`:

```python
"""Sell-side edge study: do slices of congress SELL disclosures predict
underperformance vs SPY?

Spec: docs/superpowers/specs/2026-07-09-congress-sell-study-design.md.
Built on the T2 harness (panel.py point-in-time machinery + signal_eval's
sign-adjusted event study). Research only — no scorer, no execution.

Pre-registered pass criteria (spec §5) live in the constants below; they must
not be tuned after seeing results.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from src.config import ROOT
from src.research import data_sources, metrics, panel, signal_eval

log = logging.getLogger("agent.research.sell_study")

CACHE = ROOT / "data" / "cache" / "research"
OUT_DIR = ROOT / "data" / "research"

# --- pre-registered criteria (spec §5) — do not tune after seeing results ---
PASS_T = 2.0                 # criterion 1: t-stat floor at 20d or 60d
JUDGED_HORIZONS = (20, 60)   # criterion 1: horizons that can pass
MIN_N_AGG = 100              # criterion 2: collapsed n, aggregate slices
MIN_N_MEMBER = 50            # criterion 2: collapsed n, member slices
ERA_SPLIT = pd.Timestamp("2024-01-01")  # criterion 3: era boundary
MIN_ERA_N = 20               # criterion 3: per-era n floor
COST_BPS = 20.0              # criterion 4: round-trip cost haircut

_LEGIS_BASE = ("https://unitedstates.github.io/congress-legislators")
LEGIS_URLS = [f"{_LEGIS_BASE}/legislators-current.yaml",
              f"{_LEGIS_BASE}/legislators-historical.yaml"]
_HONORIFIC = re.compile(r"^(hon|mr|mrs|ms|dr)\.?\s+", re.IGNORECASE)


# ------------------------------------------------------------- name bridge
def name_pairs(legislators: list[dict]) -> pd.DataFrame:
    """Legislators YAML -> [alias, bioguide] rows (official_full + 'First Last')."""
    rows = []
    for m in legislators or []:
        bio = ((m.get("id") or {}).get("bioguide") or "").strip()
        nm = m.get("name") or {}
        if not bio:
            continue
        aliases = {str(nm.get("official_full") or "").strip(),
                   f"{str(nm.get('first') or '').strip()} {str(nm.get('last') or '').strip()}".strip()}
        for a in aliases:
            if a:
                rows.append({"alias": a, "bioguide": bio})
    return pd.DataFrame(rows, columns=["alias", "bioguide"]).drop_duplicates()


def match_names(names: list[str], pairs: pd.DataFrame,
                threshold: int = 90) -> dict[str, str | None]:
    """Fuzzy name -> bioguide (rapidfuzz token_sort), None below threshold."""
    from rapidfuzz import fuzz, process
    out: dict[str, str | None] = {}
    if pairs is None or pairs.empty:
        return {n: None for n in names}
    choices = pairs["alias"].tolist()
    for nm in names:
        cleaned = _HONORIFIC.sub("", str(nm).strip())
        hit = process.extractOne(cleaned, choices, scorer=fuzz.token_sort_ratio,
                                 score_cutoff=threshold)
        out[nm] = str(pairs.iloc[hit[2]]["bioguide"]) if hit else None
    return out


def load_legislators(cache_dir: Path = CACHE) -> list[dict]:
    """Current + historical legislators YAML, day-cached like data_sources."""
    import requests
    import yaml
    cache_dir.mkdir(parents=True, exist_ok=True)
    out: list[dict] = []
    day = datetime.now().strftime("%Y%m%d")
    for url in LEGIS_URLS:
        tag = url.rsplit("/", 1)[-1].replace(".yaml", "")
        cached = cache_dir / f"{tag}_{day}.json"
        if cached.exists():
            out.extend(json.loads(cached.read_text()))
            continue
        try:
            r = requests.get(url, timeout=60,
                             headers={"User-Agent": "stockMarket-research/1.0"})
            r.raise_for_status()
            data = yaml.safe_load(r.content) or []
            cached.write_text(json.dumps(data, default=str))
            out.extend(data)
        except Exception as e:  # offline -> partial/empty bridge, never a crash
            log.warning("legislators fetch %s failed: %s", url, e)
    return out


def build_bridge(names: list[str]) -> dict[str, str | None]:
    """Name->bioguide for Stock Watcher names + audit CSV for hand review."""
    pairs = name_pairs(load_legislators())
    bridge = match_names(sorted(set(names)), pairs)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    audit = pd.DataFrame([{"member_name": k, "bioguide": v} for k, v in bridge.items()])
    audit.to_csv(OUT_DIR / "member_bridge_audit.csv", index=False)
    n_miss = sum(1 for v in bridge.values() if v is None)
    log.info("bridge: %d names, %d unmatched (audit: member_bridge_audit.csv)",
             len(bridge), n_miss)
    return bridge
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_sell_study.py -v`
Expected: 3 PASS.

- [ ] **Step 5: Commit**

```bash
git add src/research/sell_study.py tests/test_sell_study.py
git commit -m "feat(research): sell study name->bioguide bridge

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 3: Event assembly — merge KB + Stock Watcher, dedup

Full event frame (buys AND sells — S1's track record needs a member's whole history), KB rows preferred on overlap.

**Files:**
- Modify: `src/research/sell_study.py`
- Test: `tests/test_sell_study.py`

**Interfaces:**
- Consumes: `panel.congress_events(db)` (KB rows with `bioguide_id`), `data_sources.stock_watcher_congress()` (rows with `member_name` from Task 1), `build_bridge` (Task 2).
- Produces:
  - `EVENT_COLS = ["bioguide_id", "member_name", "ticker", "txn_type", "txn_date", "report_date", "value", "amount_mid", "disclosure_lag_days", "source"]`
  - `merge_events(kb: pd.DataFrame, sw: pd.DataFrame, bridge: dict) -> pd.DataFrame` — pure, network-free.
  - `build_events(db=panel.DEFAULT_DB) -> pd.DataFrame` — KB + best-effort SW; `df.attrs["stock_watcher"]` records the SW status string.

- [ ] **Step 1: Write the failing test**

```python
# ------------------------------------------------------------- event merge
def test_merge_events_dedups_preferring_kb():
    kb = pd.DataFrame([{
        "bioguide_id": "P000197", "ticker": "AAPL", "txn_type": "sell",
        "txn_date": pd.Timestamp("2025-08-01"), "report_date": pd.Timestamp("2025-08-20"),
        "value": -8000.0, "amount_mid": 8000.0, "disclosure_lag_days": 19,
    }])
    sw = pd.DataFrame([
        {   # duplicate of the KB row (same ticker/date/type, ~same amount)
            "member_name": "Hon. Nancy Pelosi", "ticker": "AAPL", "txn_type": "sell",
            "txn_date": pd.Timestamp("2025-08-01"), "report_date": pd.Timestamp("2025-08-20"),
            "value": -8000.0, "amount_mid": 8000.0, "disclosure_lag_days": 19,
        },
        {   # unique SW-era row, name bridged to bioguide
            "member_name": "Thomas R. Carper", "ticker": "MSFT", "txn_type": "sell",
            "txn_date": pd.Timestamp("2022-04-01"), "report_date": pd.Timestamp("2022-04-10"),
            "value": -30000.0, "amount_mid": 30000.0, "disclosure_lag_days": 9,
        },
    ])
    bridge = {"Hon. Nancy Pelosi": "P000197", "Thomas R. Carper": "C000174"}
    ev = sell_study.merge_events(kb, sw, bridge)
    assert len(ev) == 2                                       # duplicate dropped
    aapl = ev[ev["ticker"] == "AAPL"].iloc[0]
    assert aapl["source"] == "kb"                             # KB preferred
    msft = ev[ev["ticker"] == "MSFT"].iloc[0]
    assert msft["bioguide_id"] == "C000174"                   # bridged
    assert msft["source"] == "sw"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_sell_study.py::test_merge_events_dedups_preferring_kb -v`
Expected: FAIL with `AttributeError: ... no attribute 'merge_events'`

- [ ] **Step 3: Implement**

Append to `src/research/sell_study.py`:

```python
# ------------------------------------------------------------- event frame
EVENT_COLS = ["bioguide_id", "member_name", "ticker", "txn_type", "txn_date",
              "report_date", "value", "amount_mid", "disclosure_lag_days", "source"]


def merge_events(kb: pd.DataFrame, sw: pd.DataFrame, bridge: dict) -> pd.DataFrame:
    """KB + Stock Watcher trades, deduped on (ticker, txn_date, txn_type,
    amount rounded to $1k), KB row preferred. SW names bridged to bioguide."""
    kb = kb.copy()
    kb["member_name"] = kb.get("member_name")
    kb["source"] = "kb"
    sw = sw.copy()
    if not sw.empty:
        sw["bioguide_id"] = sw["member_name"].map(bridge)
        sw["source"] = "sw"
    both = pd.concat([kb.reindex(columns=EVENT_COLS), sw.reindex(columns=EVENT_COLS)],
                     ignore_index=True)
    both["_amt"] = pd.to_numeric(both["amount_mid"], errors="coerce").round(-3)
    both = both.drop_duplicates(subset=["ticker", "txn_date", "txn_type", "_amt"],
                                keep="first")
    return (both.drop(columns="_amt")
            .dropna(subset=["ticker", "txn_date"]).reset_index(drop=True))


def build_events(db=panel.DEFAULT_DB) -> pd.DataFrame:
    """Merged event frame: KB (bioguide-keyed, 2025+) + best-effort Stock
    Watcher deepening (name-keyed, 2020+). Degrades to KB-only offline."""
    kb = panel.congress_events(db)
    sw = data_sources.stock_watcher_congress()
    status = sw.attrs.get("status", "?")
    if sw.empty:
        ev = merge_events(kb, sw, {})
    else:
        bridge = build_bridge(sw["member_name"].dropna().unique().tolist())
        ev = merge_events(kb, sw, bridge)
    ev.attrs["stock_watcher"] = status
    return ev
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_sell_study.py -v`
Expected: 4 PASS.

- [ ] **Step 5: Commit**

```bash
git add src/research/sell_study.py tests/test_sell_study.py
git commit -m "feat(research): sell study event assembly (KB + stock watcher)

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 4: Ticker-week collapse + per-event abnormal returns

Two core computations everything downstream uses. Collapse fights clustered-event t-stat inflation; `event_abn` computes each event's sign-adjusted 20d abnormal return AND the date that return became knowable (for S1's leak-free track record).

**Files:**
- Modify: `src/research/sell_study.py`
- Test: `tests/test_sell_study.py`

**Interfaces:**
- Consumes: `panel.trading_dates`, `panel.align_forward_returns` (signature `(close, horizon) -> (assets_fwd, bench_fwd)`).
- Produces:
  - `collapse_ticker_week(ev: pd.DataFrame) -> pd.DataFrame` — one row per (ticker, ISO week of report_date): earliest-reported row kept, `amount_mid` = bucket sum.
  - `event_abn(ev: pd.DataFrame, close: pd.DataFrame, horizon: int = 20) -> pd.DataFrame` — copy of `ev` plus `entry_date` (first trading day ≥ report_date), `abn` (sign-adjusted abnormal vs SPY over `horizon`), `known_by` (trading date `horizon` rows after entry; NaT if unrealized).

- [ ] **Step 1: Write the failing tests**

```python
# ------------------------------------------------------- collapse + returns
def _close_panel(days=160, aaa_break=40):
    """AAA: flat 50 then linear decline to 40. SPY: flat 100."""
    idx = pd.bdate_range("2026-01-02", periods=days)
    aaa = np.full(days, 50.0)
    aaa[aaa_break:] = np.linspace(50.0, 40.0, days - aaa_break)
    return pd.DataFrame({"AAA": aaa, "SPY": np.full(days, 100.0)}, index=idx)


def _sell(ticker, report_date, member="M1", amount=10_000.0, txn_date=None):
    rd = pd.Timestamp(report_date)
    return {"bioguide_id": member, "member_name": None, "ticker": ticker,
            "txn_type": "sell", "txn_date": pd.Timestamp(txn_date) if txn_date else rd,
            "report_date": rd, "value": -amount, "amount_mid": amount,
            "disclosure_lag_days": 10, "source": "kb"}


def test_collapse_ticker_week():
    close = _close_panel()
    # bdate_range starts Fri 2026-01-02, so index[11]=Mon Jan 19 and
    # index[13]=Wed Jan 21 share an ISO week; index[20]=Fri Jan 30 does not.
    d0, d1 = close.index[11], close.index[13]
    d2 = close.index[20]
    ev = pd.DataFrame([_sell("AAA", d0, "M1"), _sell("AAA", d1, "M2"),
                       _sell("AAA", d2, "M1")])
    out = sell_study.collapse_ticker_week(ev)
    assert len(out) == 2
    wk1 = out[out["report_date"] == d0].iloc[0]
    assert wk1["amount_mid"] == 20_000.0          # bucket sum
    assert wk1["report_date"] == d0               # earliest-reported row kept


def test_event_abn_sell_decline_is_positive():
    close = _close_panel(aaa_break=40)
    ev = pd.DataFrame([_sell("AAA", close.index[40])])  # sell right at the break
    out = sell_study.event_abn(ev, close, horizon=20)
    assert out.loc[0, "entry_date"] == close.index[40]
    assert out.loc[0, "abn"] > 0                  # stock underperformed -> sell right
    assert out.loc[0, "known_by"] == close.index[60]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_sell_study.py -v`
Expected: 2 new FAIL (`no attribute 'collapse_ticker_week'`), 4 PASS.

- [ ] **Step 3: Implement**

Append to `src/research/sell_study.py`:

```python
# ------------------------------------------------------- collapse + returns
def collapse_ticker_week(ev: pd.DataFrame) -> pd.DataFrame:
    """One event per (ticker, ISO week of report_date). Keeps the earliest-
    reported row's fields (earliest actionable, no late-disclosure leak into
    the entry date); amount_mid becomes the bucket sum for size context."""
    if ev is None or ev.empty:
        return pd.DataFrame(columns=EVENT_COLS)
    e = ev.sort_values("report_date").copy()
    iso = e["report_date"].dt.isocalendar()
    e["_wk"] = list(zip(e["ticker"], iso["year"], iso["week"]))
    e["amount_mid"] = e.groupby("_wk")["amount_mid"].transform("sum")
    out = e.drop_duplicates(subset="_wk", keep="first").drop(columns="_wk")
    return out.reset_index(drop=True)


def event_abn(ev: pd.DataFrame, close: pd.DataFrame, horizon: int = 20) -> pd.DataFrame:
    """Per-event sign-adjusted abnormal return vs SPY at `horizon`, plus the
    trading date it became knowable (entry + horizon rows). Positive abn =
    the disclosed direction was right. Index preserved from `ev`."""
    td = panel.trading_dates(close)
    assets, bench = panel.align_forward_returns(close, horizon)
    out = ev.copy()
    out["entry_date"] = pd.NaT
    out["abn"] = np.nan
    out["known_by"] = pd.NaT
    for i, e in ev.iterrows():
        later = td[td >= e["report_date"]]
        if not len(later):
            continue
        entry = later[0]
        pos = td.get_loc(entry)
        out.at[i, "entry_date"] = entry
        if pos + horizon < len(td):
            out.at[i, "known_by"] = td[pos + horizon]
        tkr = e["ticker"]
        if entry in assets.index and tkr in assets.columns and e["value"]:
            ar, br = assets.loc[entry, tkr], bench.loc[entry]
            if pd.notna(ar) and pd.notna(br):
                sign = 1.0 if e["value"] > 0 else -1.0
                out.at[i, "abn"] = sign * (ar - br)
    return out
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_sell_study.py -v`
Expected: 6 PASS.

- [ ] **Step 5: Commit**

```bash
git add src/research/sell_study.py tests/test_sell_study.py
git commit -m "feat(research): ticker-week collapse + per-event abnormal returns

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 5: S1 — track-record slice (leak-free expanding window)

A sell qualifies when the member had ≥ 10 prior trades whose 20d sign-adjusted abnormal returns were fully REALIZED (`known_by` ≤ this event's report_date) and average > 0.

**Files:**
- Modify: `src/research/sell_study.py`
- Test: `tests/test_sell_study.py`

**Interfaces:**
- Consumes: `event_abn` (Task 4).
- Produces: `slice_track_record(ev: pd.DataFrame, close: pd.DataFrame, min_trades: int = 10) -> pd.Series` — boolean mask on `ev.index`, True only on sell rows.

- [ ] **Step 1: Write the failing tests**

```python
# ------------------------------------------------------------- S1 track record
def _buy(ticker, report_date, member="M1", amount=10_000.0):
    r = _sell(ticker, report_date, member, amount)
    r["txn_type"] = "buy"
    r["value"] = amount
    return r


def _rising_panel(days=200):
    """AAA rises steadily (buys look smart), SPY flat."""
    idx = pd.bdate_range("2026-01-02", periods=days)
    return pd.DataFrame({"AAA": np.linspace(50, 100, days),
                         "SPY": np.full(days, 100.0)}, index=idx)


def test_slice_track_record_flags_proven_member():
    close = _rising_panel()
    rows = [_buy("AAA", close.index[5 + k]) for k in range(10)]   # realized by ~idx[34]
    rows.append(_sell("AAA", close.index[80]))                    # the event under test
    ev = pd.DataFrame(rows)
    mask = sell_study.slice_track_record(ev, close, min_trades=10)
    assert bool(mask.iloc[-1]) is True
    assert mask.iloc[:-1].sum() == 0                              # buys never flagged


def test_slice_track_record_no_lookahead():
    close = _rising_panel()
    rows = [_buy("AAA", close.index[5 + k]) for k in range(9)]    # only 9 realized early
    rows.append(_buy("AAA", close.index[75]))   # 10th: known_by=idx[95] AFTER the event
    rows.append(_sell("AAA", close.index[80]))
    ev = pd.DataFrame(rows)
    mask = sell_study.slice_track_record(ev, close, min_trades=10)
    assert bool(mask.iloc[-1]) is False          # unrealized trade must not count
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_sell_study.py -v`
Expected: 2 new FAIL (`no attribute 'slice_track_record'`), 6 PASS.

- [ ] **Step 3: Implement**

Append to `src/research/sell_study.py`:

```python
# ------------------------------------------------------------------ slices
def _member_key(ev: pd.DataFrame) -> pd.Series:
    """bioguide_id when present, else member_name; NaN rows drop out of
    member-identity slices."""
    bio = ev["bioguide_id"]
    return bio.where(bio.notna() & (bio != ""), ev["member_name"])


def slice_track_record(ev: pd.DataFrame, close: pd.DataFrame,
                       min_trades: int = 10) -> pd.Series:
    """S1: sells by members whose >=min_trades PRIOR trades (20d abnormal
    fully realized before this event's report_date) average abn > 0."""
    enriched = event_abn(ev, close, horizon=20)
    mask = pd.Series(False, index=ev.index)
    key = _member_key(enriched)
    for _, grp in enriched[key.notna()].groupby(key[key.notna()]):
        hist = grp.dropna(subset=["abn", "known_by"])
        for i, e in grp.iterrows():
            if e["txn_type"] != "sell":
                continue
            prior = hist[(hist["known_by"] <= e["report_date"]) & (hist.index != i)]
            if len(prior) >= min_trades and float(prior["abn"].mean()) > 0:
                mask.at[i] = True
    return mask
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_sell_study.py -v`
Expected: 8 PASS.

- [ ] **Step 5: Commit**

```bash
git add src/research/sell_study.py tests/test_sell_study.py
git commit -m "feat(research): S1 track-record slice, leak-free expanding window

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 6: S2 — committee-relevance slice + KB dimension loaders

Reuses `_keywords_for_member` from `src/signals/congress_committee.py` (committee-name fragment → sector keywords, substring match) so live-pipeline and study semantics stay identical.

**Files:**
- Modify: `src/research/sell_study.py`
- Test: `tests/test_sell_study.py`

**Interfaces:**
- Consumes: `src.signals.congress_committee._keywords_for_member(committees: set[str], committee_sectors: dict) -> set[str]`.
- Produces:
  - `load_member_committees(db) -> dict[str, set[str]]` (bioguide → committee full names, from KB `member_committees`).
  - `load_ticker_sectors(db) -> dict[str, str]` (from KB `securities.sector`).
  - `slice_committee(ev, member_committees: dict, committee_sectors: dict, ticker_sectors: dict) -> pd.Series` — pure, network/DB-free.

- [ ] **Step 1: Write the failing test**

```python
# ------------------------------------------------------------- S2 committee
def test_slice_committee_matches_jurisdiction():
    close = _close_panel()
    ev = pd.DataFrame([
        _sell("AAA", close.index[10], member="M1"),   # M1 covers AAA's sector
        _sell("AAA", close.index[12], member="M2"),   # M2 has no relevant committee
        _buy("AAA", close.index[14], member="M1"),    # buys never flagged
    ])
    mask = sell_study.slice_committee(
        ev,
        member_committees={"M1": {"House Committee on Financial Services"},
                           "M2": {"House Committee on Agriculture"}},
        committee_sectors={"Financial Services": ["financial", "bank"]},
        ticker_sectors={"AAA": "Financial Services"},
    )
    assert mask.tolist() == [True, False, False]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_sell_study.py::test_slice_committee_matches_jurisdiction -v`
Expected: FAIL with `no attribute 'slice_committee'`

- [ ] **Step 3: Implement**

Append to `src/research/sell_study.py`:

```python
def load_member_committees(db=panel.DEFAULT_DB) -> dict[str, set[str]]:
    """KB member_committees -> {bioguide: {committee full names}}.
    CAVEAT (spec §3): current rosters only — anachronistic for 2020-2022 rows."""
    import sqlite3
    con = sqlite3.connect(str(db))
    try:
        rows = con.execute(
            "SELECT bioguide_id, committee FROM member_committees").fetchall()
    finally:
        con.close()
    out: dict[str, set[str]] = {}
    for bio, com in rows:
        out.setdefault(str(bio), set()).add(str(com))
    return out


def load_ticker_sectors(db=panel.DEFAULT_DB) -> dict[str, str]:
    import sqlite3
    con = sqlite3.connect(str(db))
    try:
        rows = con.execute(
            "SELECT ticker, sector FROM securities WHERE sector IS NOT NULL").fetchall()
    finally:
        con.close()
    return {str(t).upper(): str(s) for t, s in rows}


def slice_committee(ev: pd.DataFrame, member_committees: dict,
                    committee_sectors: dict, ticker_sectors: dict) -> pd.Series:
    """S2: sells where the member's committee jurisdiction covers the ticker's
    sector (same substring semantics as the live committee-tagging signal)."""
    from src.signals.congress_committee import _keywords_for_member
    mask = pd.Series(False, index=ev.index)
    kw_cache: dict[str, set[str]] = {}
    for i, e in ev.iterrows():
        if e["txn_type"] != "sell":
            continue
        bio = e["bioguide_id"]
        if not isinstance(bio, str) or not bio:
            continue
        kws = kw_cache.get(bio)
        if kws is None:
            kws = _keywords_for_member(member_committees.get(bio, set()),
                                       committee_sectors)
            kw_cache[bio] = kws
        sector = str(ticker_sectors.get(str(e["ticker"]).upper(), "")).lower()
        if kws and sector and any(k in sector for k in kws):
            mask.at[i] = True
    return mask
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_sell_study.py -v`
Expected: 9 PASS.

- [ ] **Step 5: Commit**

```bash
git add src/research/sell_study.py tests/test_sell_study.py
git commit -m "feat(research): S2 committee-relevance slice over KB dims

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 7: S3 cluster (disclosure-aware entry) + S4 size/lag slices

S3 point-in-time subtlety: a cluster is only knowable once the SECOND member's sell is disclosed, so flagged events get an adjusted entry `report_date`.

**Files:**
- Modify: `src/research/sell_study.py`
- Test: `tests/test_sell_study.py`

**Interfaces:**
- Consumes: `_member_key` (Task 5).
- Produces:
  - `slice_cluster(ev, window_days: int = 21) -> tuple[pd.Series, pd.Series]` — (bool mask, adjusted report_date Series covering all of `ev.index`; adjusted = max(own report_date, earliest qualifying other-member report_date) on flagged rows, unchanged elsewhere).
  - `slice_size(ev, min_usd: float = 100_000.0) -> pd.Series`
  - `slice_fast_lag(ev, max_days: float = 15.0) -> pd.Series`

- [ ] **Step 1: Write the failing tests**

```python
# ------------------------------------------------------------- S3 + S4
def test_slice_cluster_two_members_and_entry_adjustment():
    close = _close_panel()
    e1 = _sell("AAA", close.index[20], member="M1", txn_date=close.index[10])
    e2 = _sell("AAA", close.index[30], member="M2", txn_date=close.index[12])  # txn 2d later, disclosed later
    lone = _sell("AAA", close.index[90], member="M1", txn_date=close.index[80])  # outside window
    same = _sell("BBB", close.index[22], member="M1", txn_date=close.index[10])
    same2 = _sell("BBB", close.index[24], member="M1", txn_date=close.index[11])  # same member twice
    ev = pd.DataFrame([e1, e2, lone, same, same2])
    mask, entry = sell_study.slice_cluster(ev, window_days=21)
    assert mask.tolist() == [True, True, False, False, False]
    # e1's cluster only knowable when M2 discloses at idx[30]:
    assert entry.iloc[0] == close.index[30]
    assert entry.iloc[1] == close.index[30]      # e2: own disclosure is the later one
    assert entry.iloc[2] == close.index[90]      # unflagged rows untouched


def test_slice_size_and_lag():
    close = _close_panel()
    big = _sell("AAA", close.index[10], amount=250_000.0)
    small = _sell("AAA", close.index[40], amount=5_000.0)
    ev = pd.DataFrame([big, small])
    ev.loc[0, "disclosure_lag_days"] = 30
    ev.loc[1, "disclosure_lag_days"] = 5
    assert sell_study.slice_size(ev).tolist() == [True, False]
    assert sell_study.slice_fast_lag(ev).tolist() == [False, True]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_sell_study.py -v`
Expected: 2 new FAIL (`no attribute 'slice_cluster'`), 9 PASS.

- [ ] **Step 3: Implement**

Append to `src/research/sell_study.py`:

```python
def slice_cluster(ev: pd.DataFrame, window_days: int = 21) -> tuple[pd.Series, pd.Series]:
    """S3: sells where >=2 DISTINCT members sold the same ticker within
    window_days (by txn_date). Point-in-time: the cluster exists only once a
    second member's sell is disclosed, so flagged rows get an adjusted entry
    report_date = max(own, earliest qualifying other-member report_date)."""
    mask = pd.Series(False, index=ev.index)
    entry = ev["report_date"].copy()
    sells = ev[ev["txn_type"] == "sell"].copy()
    key = _member_key(sells)
    sells = sells.assign(_mk=key).dropna(subset=["_mk"])
    for _, grp in sells.groupby("ticker"):
        if grp["_mk"].nunique() < 2:
            continue
        for i, e in grp.iterrows():
            near = grp[(grp["txn_date"] - e["txn_date"]).abs()
                       <= pd.Timedelta(days=window_days)]
            others = near[near["_mk"] != e["_mk"]]
            if others.empty:
                continue
            mask.at[i] = True
            entry.at[i] = max(e["report_date"], others["report_date"].min())
    return mask, entry


def slice_size(ev: pd.DataFrame, min_usd: float = 100_000.0) -> pd.Series:
    """S4a: large sells only."""
    return (ev["txn_type"] == "sell") & (pd.to_numeric(ev["amount_mid"],
                                                       errors="coerce") >= min_usd)


def slice_fast_lag(ev: pd.DataFrame, max_days: float = 15.0) -> pd.Series:
    """S4b: quickly-disclosed sells only."""
    lag = pd.to_numeric(ev["disclosure_lag_days"], errors="coerce")
    return (ev["txn_type"] == "sell") & (lag < max_days)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_sell_study.py -v`
Expected: 11 PASS.

- [ ] **Step 5: Commit**

```bash
git add src/research/sell_study.py tests/test_sell_study.py
git commit -m "feat(research): S3 cluster + S4 size/lag slices

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 8: Short-basket simulation (criterion 4)

Equal-weight daily-rebalanced basket: while an event is active (h trading days from entry) it contributes −(asset − SPY) daily, with the 20 bps round-trip cost amortized over the window.

**Files:**
- Modify: `src/research/sell_study.py`
- Test: `tests/test_sell_study.py`

**Interfaces:**
- Consumes: `panel.trading_dates`, `panel.BENCHMARK`, `metrics.sharpe`.
- Produces: `short_basket_sim(sells: pd.DataFrame, close: pd.DataFrame, horizon: int, cost_bps: float = COST_BPS) -> dict` with keys `n, total_return, sharpe, mean_event_return, active_days`.

- [ ] **Step 1: Write the failing tests**

```python
# ------------------------------------------------------------- basket sim
def test_short_basket_sim_profits_on_decline():
    close = _close_panel(aaa_break=40)
    sells = pd.DataFrame([_sell("AAA", close.index[40])])
    out = sell_study.short_basket_sim(sells, close, horizon=20)
    assert out["n"] == 1
    assert out["total_return"] > 0               # AAA fell vs flat SPY
    assert out["active_days"] == 20


def test_short_basket_sim_costs_can_sink_it():
    close = _close_panel(aaa_break=40)
    sells = pd.DataFrame([_sell("AAA", close.index[40])])
    out = sell_study.short_basket_sim(sells, close, horizon=20, cost_bps=5000.0)
    assert out["total_return"] < 0               # absurd cost drowns the edge
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_sell_study.py -v`
Expected: 2 new FAIL (`no attribute 'short_basket_sim'`), 11 PASS.

- [ ] **Step 3: Implement**

Append to `src/research/sell_study.py`:

```python
# --------------------------------------------------------------- basket sim
def short_basket_sim(sells: pd.DataFrame, close: pd.DataFrame, horizon: int,
                     cost_bps: float = COST_BPS) -> dict:
    """Equal-weight short basket (criterion 4's tradeable proxy). Each sell is
    'short' for `horizon` trading days from entry; its daily return is
    -(asset - SPY) minus the cost haircut amortized over the window. Portfolio
    daily return = mean over active positions; flat when nothing is active."""
    td = panel.trading_dates(close)
    daily = close.pct_change()
    bench = (daily[panel.BENCHMARK] if panel.BENCHMARK in daily.columns
             else pd.Series(np.nan, index=daily.index))
    contrib = pd.Series(0.0, index=daily.index)
    count = pd.Series(0, index=daily.index)
    per_event: list[float] = []
    for _, e in sells.iterrows():
        later = td[td >= e["report_date"]]
        if not len(later) or e["ticker"] not in daily.columns:
            continue
        pos = td.get_loc(later[0])
        window = td[pos + 1: pos + 1 + horizon]   # returns realized after entry
        if not len(window):
            continue
        r = -(daily.loc[window, e["ticker"]] - bench.loc[window])
        r = r.dropna() - (cost_bps / 1e4) / horizon
        if r.empty:
            continue
        contrib.loc[r.index] += r
        count.loc[r.index] += 1
        per_event.append(float(r.sum()))
    active = count > 0
    port = pd.Series(0.0, index=daily.index)
    port[active] = contrib[active] / count[active]
    equity = (1.0 + port.fillna(0.0)).cumprod()
    return {
        "n": len(per_event),
        "total_return": float(equity.iloc[-1] - 1.0) if len(equity) else float("nan"),
        "sharpe": metrics.sharpe(port[active]) if int(active.sum()) > 2 else float("nan"),
        "mean_event_return": float(np.mean(per_event)) if per_event else float("nan"),
        "active_days": int(active.sum()),
    }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_sell_study.py -v`
Expected: 13 PASS.

- [ ] **Step 5: Commit**

```bash
git add src/research/sell_study.py tests/test_sell_study.py
git commit -m "feat(research): short-basket simulation with cost haircut

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 9: Verdict engine, report writer, CLI entrypoint

Ties everything together: evaluate each slice against the pre-registered criteria, write `data/research/sell_study.md` + `.json`, expose `python -m src.research.run --study sells`.

**Files:**
- Modify: `src/research/sell_study.py`
- Modify: `src/research/run.py:151-166` (`main`)
- Test: `tests/test_sell_study.py`

**Interfaces:**
- Consumes: everything above, plus `signal_eval.congress_event_study(events, close) -> dict` (keys `overall/by_side/...`; `overall` has `n`, `mean_abn_{h}`, `t_{h}`), `load_config().external()` for `committee_sectors`.
- Produces:
  - `judge(overall: dict, early: dict, late: dict, sims: dict, min_n: int) -> dict` with `verdict` ∈ {"PASS", "FAIL", "INCONCLUSIVE"} and `reasons: list[str]` — pure.
  - `evaluate_slice(name: str, sells: pd.DataFrame, close: pd.DataFrame, min_n: int) -> dict`.
  - `run_study(db=panel.DEFAULT_DB) -> str` (path of the markdown report).

- [ ] **Step 1: Write the failing tests (judge is the pure core — test it directly)**

```python
# ------------------------------------------------------------- verdict
def _overall(n=200, t20=3.0, m20=0.01):
    return {"n": n, "t_20": t20, "mean_abn_20": m20, "t_60": 0.5, "mean_abn_60": 0.001}


def test_judge_pass_requires_all_four_criteria():
    era_ok = {"n": 60, "mean_abn_20": 0.005}
    sims = {20: {"total_return": 0.04}, 60: {"total_return": 0.0}}
    out = sell_study.judge(_overall(), era_ok, era_ok, sims, min_n=100)
    assert out["verdict"] == "PASS"
    assert out["horizons"] == [20]


def test_judge_fails_on_each_criterion():
    era_ok = {"n": 60, "mean_abn_20": 0.005}
    era_bad = {"n": 60, "mean_abn_20": -0.001}
    sims_ok = {20: {"total_return": 0.04}, 60: {"total_return": 0.0}}
    sims_bad = {20: {"total_return": -0.01}, 60: {"total_return": 0.0}}
    # criterion 1: weak t
    assert sell_study.judge(_overall(t20=1.0), era_ok, era_ok, sims_ok, 100)["verdict"] == "FAIL"
    # criterion 2: small n
    assert sell_study.judge(_overall(n=40), era_ok, era_ok, sims_ok, 100)["verdict"] == "FAIL"
    # criterion 3: era flip
    assert sell_study.judge(_overall(), era_ok, era_bad, sims_ok, 100)["verdict"] == "FAIL"
    # criterion 4: basket loses after costs
    assert sell_study.judge(_overall(), era_ok, era_ok, sims_bad, 100)["verdict"] == "FAIL"


def test_judge_inconclusive_when_era_data_thin():
    era_thin = {"n": 3, "mean_abn_20": 0.005}
    sims = {20: {"total_return": 0.04}, 60: {"total_return": 0.0}}
    out = sell_study.judge(_overall(), era_thin, era_thin, sims, 100)
    assert out["verdict"] == "INCONCLUSIVE"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_sell_study.py -v`
Expected: 3 new FAIL (`no attribute 'judge'`), 13 PASS.

- [ ] **Step 3: Implement judge + evaluate_slice + run_study**

Append to `src/research/sell_study.py`:

```python
# ------------------------------------------------------------------ verdict
def judge(overall: dict, early: dict, late: dict, sims: dict, min_n: int) -> dict:
    """Pre-registered criteria (spec §5). PASS needs all four at some judged
    horizon; thin era data (criterion 3 unevaluable) -> INCONCLUSIVE."""
    overall, early, late = overall or {}, early or {}, late or {}
    reasons: list[str] = []
    passing = [h for h in JUDGED_HORIZONS
               if (overall.get(f"t_{h}") or 0) >= PASS_T
               and (overall.get(f"mean_abn_{h}") or 0) > 0]
    if not passing:
        return {"verdict": "FAIL", "horizons": [],
                "reasons": ["criterion 1: no judged horizon with t>=2 and mean>0"]}
    n = int(overall.get("n") or 0)
    if n < min_n:
        return {"verdict": "FAIL", "horizons": [],
                "reasons": [f"criterion 2: collapsed n={n} < {min_n}"]}
    surviving, thin_era = [], False
    for h in passing:
        e_n, l_n = int(early.get("n") or 0), int(late.get("n") or 0)
        if e_n < MIN_ERA_N or l_n < MIN_ERA_N:
            thin_era = True
            reasons.append(f"criterion 3 @{h}d: era n too thin ({e_n}/{l_n})")
            continue
        if (early.get(f"mean_abn_{h}") or 0) <= 0 or (late.get(f"mean_abn_{h}") or 0) <= 0:
            reasons.append(f"criterion 3 @{h}d: direction not stable across eras")
            continue
        if ((sims.get(h) or {}).get("total_return") or 0) <= 0:
            reasons.append(f"criterion 4 @{h}d: basket not positive after costs")
            continue
        surviving.append(h)
    if surviving:
        return {"verdict": "PASS", "horizons": surviving,
                "reasons": [f"criteria 1-4 hold at {surviving}"]}
    if thin_era:
        return {"verdict": "INCONCLUSIVE", "horizons": [], "reasons": reasons}
    return {"verdict": "FAIL", "horizons": [], "reasons": reasons}


def evaluate_slice(name: str, sells: pd.DataFrame, close: pd.DataFrame,
                   min_n: int) -> dict:
    """One slice -> event studies (raw + collapsed + eras), sims, verdict."""
    collapsed = collapse_ticker_week(sells)
    col_es = signal_eval.congress_event_study(collapsed, close) or {}
    overall = col_es.get("overall") or {}
    early = (signal_eval.congress_event_study(
        collapsed[collapsed["report_date"] < ERA_SPLIT], close) or {}).get("overall") or {}
    late = (signal_eval.congress_event_study(
        collapsed[collapsed["report_date"] >= ERA_SPLIT], close) or {}).get("overall") or {}
    sims = {h: short_basket_sim(collapsed, close, h) for h in JUDGED_HORIZONS}
    raw_es = (signal_eval.congress_event_study(sells, close) or {}).get("overall")
    return {"name": name, "n_raw": int(len(sells)), "n_collapsed": int(len(collapsed)),
            "overall": overall, "raw_overall": raw_es,
            "eras": {"early": early, "late": late}, "sims": sims,
            **judge(overall, early, late, sims, min_n)}


# ------------------------------------------------------------------ runner
def run_study(db=panel.DEFAULT_DB) -> str:
    from src.config import load_config
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    ev = build_events(db)
    sw_status = ev.attrs.get("stock_watcher", "?")
    sells = ev[ev["txn_type"] == "sell"]
    universe = sorted(ev["ticker"].dropna().unique())
    close = panel.price_panel(panel.load_prices(db, tickers=universe))
    if close.empty:
        raise SystemExit("no price panel — check data/reference.sqlite security_prices")

    committee_sectors = (load_config().external() or {}).get("committee_sectors") or {}
    member_committees = load_member_committees(db)
    ticker_sectors = load_ticker_sectors(db)

    s1 = slice_track_record(ev, close)
    s2 = slice_committee(ev, member_committees, committee_sectors, ticker_sectors)
    s3_mask, s3_entry = slice_cluster(ev)
    s4a, s4b = slice_size(ev), slice_fast_lag(ev)

    slices = [
        ("S0 baseline (all sells)", sells, MIN_N_AGG),
        ("S1 track record", ev[s1], MIN_N_MEMBER),
        ("S2 committee relevance", ev[s2], MIN_N_MEMBER),
        ("S3 cluster (>=2 members/21d)",
         ev[s3_mask].assign(report_date=s3_entry[s3_mask]), MIN_N_MEMBER),
        ("S4a large (>=100k)", ev[s4a], MIN_N_AGG),
        ("S4b fast disclosure (<15d)", ev[s4b], MIN_N_AGG),
        ("S4c large + fast", ev[s4a & s4b], MIN_N_AGG),
    ]
    results = [evaluate_slice(nm, sub, close, mn) for nm, sub, mn in slices]

    (OUT_DIR / "sell_study.json").write_text(
        json.dumps({"generated": datetime.now().isoformat(),
                    "stock_watcher": sw_status, "n_events": int(len(ev)),
                    "n_sells": int(len(sells)), "results": results},
                   indent=2, default=str))

    def fmt(v, pct=False):
        if v is None or (isinstance(v, float) and v != v):
            return "—"
        return f"{v*100:+.2f}%" if pct else f"{v:+.2f}"

    lines = [
        f"# Sell-Side Edge Study ({datetime.now():%Y-%m-%d %H:%M})", "",
        f"- Events: {len(ev)} ({len(sells)} sells); Stock Watcher: {sw_status}.",
        f"- Price panel: {close.shape[1]} tickers × {close.shape[0]} days; benchmark {panel.BENCHMARK}.",
        f"- Criteria (pre-registered): t>={PASS_T} & mean>0 at 20/60d on ticker-week-",
        f"  collapsed events; n>={MIN_N_AGG}/{MIN_N_MEMBER} (agg/member); direction stable",
        f"  across eras (split {ERA_SPLIT:%Y-%m-%d}, era n>={MIN_ERA_N}); basket positive",
        f"  after {COST_BPS:.0f}bps.",
        "- CAVEAT: S2 uses CURRENT committee rosters (anachronistic pre-2023).",
        "- CAVEAT: closes from security_prices are not guaranteed dividend-adjusted",
        "  (see panel.py docstring); Tiingo override deliberately not wired (same as",
        "  iter1 — per-ticker fetch too slow for this universe, drag is small).", "",
        "| slice | n raw | n coll | 20d abn (t) | 60d abn (t) | basket 20d | verdict |",
        "|---|--:|--:|--:|--:|--:|---|",
    ]
    for r in results:
        o = r["overall"]
        lines.append(
            f"| {r['name']} | {r['n_raw']} | {r['n_collapsed']} "
            f"| {fmt(o.get('mean_abn_20'), pct=True)} ({fmt(o.get('t_20'))}) "
            f"| {fmt(o.get('mean_abn_60'), pct=True)} ({fmt(o.get('t_60'))}) "
            f"| {fmt(r['sims'][20].get('total_return'), pct=True)} "
            f"| **{r['verdict']}** |")
    lines += ["", "## Reasons", ""]
    for r in results:
        lines.append(f"- **{r['name']}** → {r['verdict']}: " + "; ".join(r["reasons"]))
    path = OUT_DIR / "sell_study.md"
    path.write_text("\n".join(lines) + "\n")
    log.info("wrote %s", path)
    return str(path)
```

- [ ] **Step 4: Wire the CLI**

In `src/research/run.py`, replace `main()`:

```python
def main():
    ap = argparse.ArgumentParser(description="T2 decision-methods research harness")
    ap.add_argument("--iter", type=int, choices=[1, 2, 3])
    ap.add_argument("--study", choices=["sells"])
    ap.add_argument("--db", default=str(panel.DEFAULT_DB))
    ap.add_argument("--freq", default="W-FRI", help="rebalance frequency (pandas offset)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    if args.study == "sells":
        from src.research import sell_study
        print(sell_study.run_study(args.db))
    elif args.iter == 1:
        print(iter1(args.db, args.freq))
    elif args.iter == 2:
        from src.research import backtest
        print(backtest.run_iter2(args.db, args.freq))
    elif args.iter == 3:
        from src.research import backtest
        print(backtest.run_iter3(args.db, args.freq))
    else:
        ap.error("pass --iter 1|2|3 or --study sells")
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_sell_study.py -v`
Expected: 16 PASS.

- [ ] **Step 6: Commit**

```bash
git add src/research/sell_study.py src/research/run.py tests/test_sell_study.py
git commit -m "feat(research): sell study verdict engine, report, --study sells CLI

Co-Authored-By: Claude Fable 5 <noreply@anthropic.com>"
```

---

### Task 10: Full-suite regression + run the real study

**Files:**
- None created; produces `data/research/sell_study.md`, `data/research/sell_study.json`, `data/research/member_bridge_audit.csv` (all reviewed, NOT committed — `data/` outputs are working artifacts).

- [ ] **Step 1: Full test suite**

Run: `python -m pytest tests/ -q`
Expected: all pass (including the existing research broker-isolation guard).

- [ ] **Step 2: Run the study**

Run: `python -m src.research.run --study sells`
Expected: prints the path `data/research/sell_study.md`. Needs network for Stock Watcher + legislators YAML; if offline/unreachable, the report will say `Stock Watcher: unavailable` and era criteria will read INCONCLUSIVE — that is a valid degraded outcome, rerun when online.

- [ ] **Step 3: Sanity-check the report**

Read `data/research/sell_study.md`. Verify: S0 baseline behaves like T2 (expect FAIL — aggregate sells are the known-dead control; if S0 PASSES, suspect a sign or leak bug and stop for review). Check `member_bridge_audit.csv` unmatched count is a small fraction of names.

- [ ] **Step 4: Report results to the user**

Summarize per-slice verdicts + the reasons table. The study's outcome (not the code) decides next steps: any PASS/INCONCLUSIVE slice → discuss forward-eval registration (Approach C); all FAIL → document and stop, per spec §1.
