# T4 Insider-Cluster Study Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the T4 insider-trading study — a SEC Form 4 loader feeding a new KB table `insider_trades`, plus a research module that answers "do sliced insider open-market buys predict abnormal returns?" with pre-registered pass criteria.

**Architecture:** Two independent tracks that meet at the end. Track A (dataset): a quarterly-flat-file loader following the staging-parquet → merge house pattern. Track B (research): shared event-study helpers (`study_common.py`) + pure slice builders (`insider_slices.py`) + a runner (`insider_study.py`) in the T2/sell-study house style. Spec: `docs/superpowers/specs/2026-07-09-strategy-catalog-and-insider-study-design.md` (§4–§9).

**Tech Stack:** Python 3.11, pandas, requests, SQLite (via `DatasetStore`), pytest. No new dependencies.

## Global Constraints

- Free/public data only; SEC requests carry the declared User-Agent from `user_agent(cfg)` and respect ≤10 req/s (throttle via `throttle_from_cfg`).
- Loaders write **staging parquet only** — `src/dataset/merge.py` is the sole DB writer (house rule).
- All tests network-free (synthetic fixtures), matching `tests/test_dataset.py` / `tests/test_sell_study.py` conventions.
- Pre-registered pass criteria (spec §7) are constants; **never tune after seeing results**.
- No scorer registration, no config weight changes, no execution code, no UI (spec §10).
- Never touch `DRY_RUN`, guardrails, or the `KILL` check (repo safety rules).
- Python style: match existing modules (module docstring explaining why, `log = logging.getLogger("agent....")`, defensive column lookup).

## Parallel Execution Map

```
Wave 1 (4 agents in parallel — disjoint files):
  Task 1: KB table registration        (src/storage/dataset_db.py)
  Task 2: insider_form345 loader       (src/dataset/insider_form345.py)
  Task 3: study_common helpers         (src/research/study_common.py)
  Task 4: insider slice builders       (src/research/insider_slices.py)

Wave 2 (2 agents in parallel — after wave 1):
  Task 5: wiring (build.py, autopull, config.yaml, prices extras)   [needs 1+2]
  Task 6: insider_study runner + CLI                                [needs 3+4]

Wave 3 (serial — after wave 2):
  Task 7: real-data end-to-end run + report commit                  [needs 5+6]
```

Conflict warning for the integrator: sell-study work is in flight on this
branch and will eventually touch `src/research/run.py` and `config.yaml` too.
Tasks 5/6 make minimal, additive edits to those files; rebase conflicts there
are expected to be trivial (adjacent additions).

## Shared Interface Contracts (read before starting any task)

**KB table `insider_trades`** — exact columns (Task 1 defines, Task 2 stages, Task 6 reads):

```
uid, ticker, issuer_cik, insider_cik, insider_name, is_officer, is_director,
is_ten_pct, officer_title, txn_code, txn_date, filing_date, shares, price,
value, accession, source
```

- `txn_code` ∈ {"P","S"} (open-market purchase/sale only — A/M/X/G/F etc. dropped at normalize time)
- `is_officer`/`is_director`/`is_ten_pct` are 0/1 ints; `value = shares × price` (floats)
- dates ISO `YYYY-MM-DD` strings in the DB; `source = "insider_form345"`

**Event frame** (Task 6 builds from the KB; Tasks 3–4 consume) — a pandas DataFrame with columns:

```
ticker(str, upper), insider_cik(str), insider_name(str), is_officer(int),
is_director(int), is_ten_pct(int), officer_title(str|None), txn_code(str),
txn_date(datetime64), filing_date(datetime64), value(float)
```

plus, added by the runner before lens computation: `entry` (datetime64, first
trading day ≥ filing_date) and `bench2` (str, sector ETF ticker, default "SPY").

**Function signatures produced/consumed across tasks:**

```python
# Task 3 produces (src/research/study_common.py):
HORIZONS = (5, 20, 60, 125, 250)
def first_trading_on_or_after(td: pd.DatetimeIndex, when: pd.Series) -> pd.Series  # NaT if past end
def event_abnormal(ev: pd.DataFrame, close: pd.DataFrame, horizons=HORIZONS,
                   bench: str = "SPY") -> pd.DataFrame   # adds abn_{h}, abn2_{h}
def collapse_ticker_week(ev: pd.DataFrame) -> pd.DataFrame
def slice_stats(ev: pd.DataFrame, horizons=HORIZONS, prefix: str = "abn") -> dict
def basket_sim(ev: pd.DataFrame, close: pd.DataFrame, horizon: int,
               cost_bps: float = 15.0, bench: str = "SPY") -> dict
def era_split(ev: pd.DataFrame, boundary: pd.Timestamp) -> tuple[pd.DataFrame, pd.DataFrame]

# Task 4 produces (src/research/insider_slices.py) — every builder returns a
# boolean pd.Series aligned to ev.index; ev is a BUYS-ONLY event frame:
def i0_baseline(ev) -> pd.Series
def i1_cluster(ev, window_days: int = 21, min_insiders: int = 2) -> pd.Series
def i2_officer(ev) -> pd.Series
def i3_size(ev, min_value: float = 50_000.0) -> pd.Series
def i4_opportunistic(ev, min_years: int = 3) -> pd.Series
def i5_smallcap(ev, mktcap: pd.DataFrame) -> pd.Series   # mktcap: [ticker, date, mktcap]

# Task 2 produces (src/dataset/insider_form345.py):
SOURCE = "insider_form345"
INSIDER_COLS = [...16 staging columns, see task]
def form345_to_frame(sub: pd.DataFrame, owners: pd.DataFrame,
                     txns: pd.DataFrame) -> pd.DataFrame
def load(cfg, *, limit=None, shard=None) -> LoaderResult

# Task 6 produces (src/research/insider_study.py):
def load_insider_events(db) -> pd.DataFrame        # KB -> event frame (buys + sells)
def analyze(ev: pd.DataFrame, close: pd.DataFrame,
            mktcap: pd.DataFrame | None) -> dict   # pure; all lenses + verdicts
def run_study(db=panel.DEFAULT_DB) -> str          # I/O wrapper, writes report
```

---

### Task 1: Register `insider_trades` in the KB schema

**Files:**
- Modify: `src/storage/dataset_db.py` (two places: the DDL string and the `TABLES` registry — find them by grepping `supply_shortage`, and add the new block adjacent to it in BOTH places)
- Test: `tests/test_insider_form345.py` (create; loader tests land in the same file in Task 2)

**Interfaces:**
- Consumes: nothing.
- Produces: table `insider_trades` creatable/upsertable via `DatasetStore.upsert_frame("insider_trades", df)` with the 17 columns listed in Shared Interface Contracts.

- [ ] **Step 1: Write the failing test**

Create `tests/test_insider_form345.py`:

```python
"""insider_form345 loader + KB table tests: no network, synthetic fixtures."""
import sqlite3

import pandas as pd

from src.storage.dataset_db import DatasetStore


def _row(**over):
    base = {
        "ticker": "ACME", "issuer_cik": "0000012345", "insider_cik": "0000099999",
        "insider_name": "DOE JANE", "is_officer": 1, "is_director": 0,
        "is_ten_pct": 0, "officer_title": "CFO", "txn_code": "P",
        "txn_date": "2024-03-05", "filing_date": "2024-03-06",
        "shares": 1000.0, "price": 12.5, "value": 12500.0,
        "accession": "0000012345-24-000010", "source": "insider_form345",
    }
    base.update(over)
    return base


def test_insider_trades_upsert_idempotent(tmp_path):
    store = DatasetStore(tmp_path / "ref.sqlite")
    df = pd.DataFrame([_row(), _row()])            # exact duplicate rows
    store.upsert_frame("insider_trades", df)
    store.upsert_frame("insider_trades", df)       # re-merge: no growth
    con = sqlite3.connect(tmp_path / "ref.sqlite")
    n = con.execute("SELECT count(*) FROM insider_trades").fetchone()[0]
    row = con.execute(
        "SELECT ticker, txn_code, value FROM insider_trades").fetchone()
    con.close()
    assert n == 1
    assert row == ("ACME", "P", 12500.0)


def test_insider_trades_distinct_insiders_not_collapsed(tmp_path):
    store = DatasetStore(tmp_path / "ref.sqlite")
    df = pd.DataFrame([_row(), _row(insider_cik="0000088888")])
    store.upsert_frame("insider_trades", df)
    con = sqlite3.connect(tmp_path / "ref.sqlite")
    n = con.execute("SELECT count(*) FROM insider_trades").fetchone()[0]
    con.close()
    assert n == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_insider_form345.py -v`
Expected: FAIL (both tests) — `sqlite3.OperationalError: no such table: insider_trades` or upsert_frame KeyError for unknown table.

- [ ] **Step 3: Add the DDL block**

In `src/storage/dataset_db.py`, inside the schema string, directly after the `supply_shortage` CREATE TABLE block, add:

```sql
CREATE TABLE IF NOT EXISTS insider_trades (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    uid           TEXT UNIQUE,
    ticker        TEXT,
    issuer_cik    TEXT,
    insider_cik   TEXT,
    insider_name  TEXT,
    is_officer    INTEGER,
    is_director   INTEGER,
    is_ten_pct    INTEGER,
    officer_title TEXT,
    txn_code      TEXT,
    txn_date      TEXT,
    filing_date   TEXT,
    shares        REAL,
    price         REAL,
    value         REAL,
    accession     TEXT,
    source        TEXT
);
```

- [ ] **Step 4: Add the TABLES registry entry**

In the same file, in the `TABLES` dict directly after the `"supply_shortage"` entry, add:

```python
"insider_trades": {
    "columns": ["uid", "ticker", "issuer_cik", "insider_cik", "insider_name",
                "is_officer", "is_director", "is_ten_pct", "officer_title",
                "txn_code", "txn_date", "filing_date", "shares", "price",
                "value", "accession", "source"],
    "conflict": ["uid"],
    "natural_key": ["accession", "insider_cik", "ticker", "txn_date",
                    "txn_code", "shares", "price"],
},
```

(The natural key includes `accession` because one filing can report several
transactions with identical economics, and `insider_cik` because a joint
filing lists multiple owners on one accession.)

- [ ] **Step 5: Run test to verify it passes**

Run: `python -m pytest tests/test_insider_form345.py -v`
Expected: 2 PASS.

- [ ] **Step 6: Run the existing dataset tests (no regressions)**

Run: `python -m pytest tests/test_dataset.py -q`
Expected: all PASS.

- [ ] **Step 7: Commit**

```bash
git add src/storage/dataset_db.py tests/test_insider_form345.py
git commit -m "feat(dataset): register insider_trades KB table"
```

---

### Task 2: `insider_form345` loader (SEC quarterly flat files → staging)

**Files:**
- Create: `src/dataset/insider_form345.py`
- Test: `tests/test_insider_form345.py` (append to Task 1's file; if Task 1 hasn't landed yet in your worktree, create the file with only your tests — merge is additive)

**Interfaces:**
- Consumes: `src/dataset/base.py` helpers — `LoaderResult`, `paths(cfg)`, `throttle_from_cfg(cfg, key, name=None)`, `user_agent(cfg)`, `write_staging(staging_dir, source, table, df)`.
- Produces: `form345_to_frame(sub, owners, txns) -> pd.DataFrame` (pure, the 16 non-uid columns), `load(cfg, *, limit=None, shard=None) -> LoaderResult`, module constants `SOURCE = "insider_form345"`, `INSIDER_COLS`.

Background you need (SEC "Insider Transactions Data Sets"): quarterly ZIPs of
TSVs pre-parsed from Form 3/4/5 XML. URL pattern:
`https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/{YYYY}q{Q}_form345.zip`
(e.g. `2024q1_form345.zip`). Inside: `SUBMISSION.tsv` (one row per filing:
accession → issuer CIK/ticker, filing date, document type), `REPORTINGOWNER.tsv`
(accession → insider CIK/name/role), `NONDERIV_TRANS.tsv` (open-market
transaction rows: code, date, shares, price). Column names in these files have
varied slightly across vintages, so ALL column access goes through a
candidate-list resolver (same philosophy as `_find_col` in `src/data/quiver.py`).
Role encoding also varies: either 0/1 columns (`ISOFFICER`, `ISDIRECTOR`,
`ISTENPERCENTOWNER`) or a free-text `RPTOWNER_RELATIONSHIP` string containing
"Officer"/"Director"/"TenPercentOwner" — handle both.

- [ ] **Step 1: Write the failing transform tests**

Append to `tests/test_insider_form345.py`:

```python
from src.dataset import insider_form345 as ins


def _sub():
    return pd.DataFrame([
        {"ACCESSION_NUMBER": "A-1", "FILING_DATE": "06-MAR-2024",
         "DOCUMENT_TYPE": "4", "ISSUERCIK": 12345, "ISSUERTRADINGSYMBOL": "ACME"},
        {"ACCESSION_NUMBER": "A-2", "FILING_DATE": "10-MAR-2024",
         "DOCUMENT_TYPE": "4", "ISSUERCIK": 12345, "ISSUERTRADINGSYMBOL": "ACME"},
        {"ACCESSION_NUMBER": "A-3", "FILING_DATE": "12-MAR-2024",
         "DOCUMENT_TYPE": "4/A", "ISSUERCIK": 12345, "ISSUERTRADINGSYMBOL": "ACME"},
        {"ACCESSION_NUMBER": "A-4", "FILING_DATE": "15-MAR-2024",
         "DOCUMENT_TYPE": "4", "ISSUERCIK": 67890, "ISSUERTRADINGSYMBOL": "NONE"},
    ])


def _owners():
    return pd.DataFrame([
        {"ACCESSION_NUMBER": "A-1", "RPTOWNERCIK": 99999, "RPTOWNERNAME": "DOE JANE",
         "RPTOWNER_RELATIONSHIP": "Officer", "RPTOWNER_TITLE": "CFO"},
        {"ACCESSION_NUMBER": "A-2", "RPTOWNERCIK": 88888, "RPTOWNERNAME": "ROE RICHARD",
         "RPTOWNER_RELATIONSHIP": "Director,TenPercentOwner", "RPTOWNER_TITLE": None},
        {"ACCESSION_NUMBER": "A-3", "RPTOWNERCIK": 99999, "RPTOWNERNAME": "DOE JANE",
         "RPTOWNER_RELATIONSHIP": "Officer", "RPTOWNER_TITLE": "CFO"},
        {"ACCESSION_NUMBER": "A-4", "RPTOWNERCIK": 77777, "RPTOWNERNAME": "POE PAT",
         "RPTOWNER_RELATIONSHIP": "Officer", "RPTOWNER_TITLE": "CEO"},
    ])


def _txns():
    return pd.DataFrame([
        # open-market buy -> kept
        {"ACCESSION_NUMBER": "A-1", "TRANS_CODE": "P", "TRANS_DATE": "05-MAR-2024",
         "TRANS_SHARES": 1000, "TRANS_PRICEPERSHARE": 12.5},
        # open-market sale -> kept
        {"ACCESSION_NUMBER": "A-2", "TRANS_CODE": "S", "TRANS_DATE": "08-MAR-2024",
         "TRANS_SHARES": 200, "TRANS_PRICEPERSHARE": 10.0},
        # award -> dropped
        {"ACCESSION_NUMBER": "A-2", "TRANS_CODE": "A", "TRANS_DATE": "08-MAR-2024",
         "TRANS_SHARES": 500, "TRANS_PRICEPERSHARE": 0.0},
        # option exercise -> dropped
        {"ACCESSION_NUMBER": "A-1", "TRANS_CODE": "M", "TRANS_DATE": "05-MAR-2024",
         "TRANS_SHARES": 300, "TRANS_PRICEPERSHARE": 5.0},
        # amendment filing (4/A) -> dropped via DOCUMENT_TYPE
        {"ACCESSION_NUMBER": "A-3", "TRANS_CODE": "P", "TRANS_DATE": "05-MAR-2024",
         "TRANS_SHARES": 1000, "TRANS_PRICEPERSHARE": 12.5},
        # no usable ticker ("NONE") -> dropped
        {"ACCESSION_NUMBER": "A-4", "TRANS_CODE": "P", "TRANS_DATE": "14-MAR-2024",
         "TRANS_SHARES": 100, "TRANS_PRICEPERSHARE": 50.0},
        # zero price -> dropped (cannot value)
        {"ACCESSION_NUMBER": "A-1", "TRANS_CODE": "P", "TRANS_DATE": "05-MAR-2024",
         "TRANS_SHARES": 400, "TRANS_PRICEPERSHARE": 0.0},
    ])


def test_form345_to_frame_filters_and_shapes():
    df = ins.form345_to_frame(_sub(), _owners(), _txns())
    assert list(df.columns) == ins.INSIDER_COLS
    assert len(df) == 2                                  # only the P and S rows
    buy = df[df["txn_code"] == "P"].iloc[0]
    assert buy["ticker"] == "ACME"
    assert buy["insider_cik"] == "99999"
    assert buy["is_officer"] == 1 and buy["is_director"] == 0
    assert buy["officer_title"] == "CFO"
    assert buy["txn_date"] == "2024-03-05"
    assert buy["filing_date"] == "2024-03-06"
    assert buy["value"] == 12500.0
    sell = df[df["txn_code"] == "S"].iloc[0]
    assert sell["is_director"] == 1 and sell["is_ten_pct"] == 1
    assert sell["value"] == 2000.0


def test_form345_to_frame_boolean_flag_columns():
    owners = _owners().drop(columns=["RPTOWNER_RELATIONSHIP"])
    owners["ISOFFICER"] = [1, 0, 1, 1]
    owners["ISDIRECTOR"] = [0, 1, 0, 0]
    owners["ISTENPERCENTOWNER"] = [0, 1, 0, 0]
    df = ins.form345_to_frame(_sub(), owners, _txns())
    buy = df[df["txn_code"] == "P"].iloc[0]
    assert buy["is_officer"] == 1 and buy["is_ten_pct"] == 0


def test_form345_to_frame_empty_inputs():
    empty = pd.DataFrame()
    df = ins.form345_to_frame(empty, empty, empty)
    assert list(df.columns) == ins.INSIDER_COLS and df.empty
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_insider_form345.py -v -k form345`
Expected: FAIL with `ImportError`/`AttributeError` (module doesn't exist).

- [ ] **Step 3: Write the loader**

Create `src/dataset/insider_form345.py`:

```python
"""Loader: SEC insider transactions (Forms 3/4/5) -> `insider_trades`.

Source: SEC "Insider Transactions Data Sets" — quarterly ZIPs of TSVs the SEC
pre-parses from the Form 3/4/5 XML. Free, no key, no XML parsing on our side:
  https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets
This feeds the T4 insider study (docs/superpowers/specs/
2026-07-09-strategy-catalog-and-insider-study-design.md §4): open-market
purchases (code P) and sales (code S) only — awards/exercises/gifts are
compensation plumbing, not discretionary signal, and are dropped at normalize
time. Exact value = shares x price (no congress-style range midpoints).

Column names and role encodings vary slightly across vintages, so all column
access is defensive (candidate lists, like quiver._find_col), and roles accept
either 0/1 flag columns or the free-text RPTOWNER_RELATIONSHIP string.

Each quarter's transformed frame is cached to parquet, so re-runs only download
quarters not yet on disk. The newest quarter 404s until the SEC posts it —
that's a clean stop, not an error.
"""
from __future__ import annotations

import io
import logging
import zipfile
from datetime import date

import pandas as pd

from src.dataset.base import (
    LoaderResult,
    paths,
    throttle_from_cfg,
    user_agent,
    write_staging,
)

log = logging.getLogger("agent.dataset.insider_form345")

SOURCE = "insider_form345"
ZIP_URL = ("https://www.sec.gov/files/structureddata/data/"
           "insider-transactions-data-sets/{q}_form345.zip")
DEFAULT_START = "2021q3"   # spec §4: study window opens 2021-07
KEEP_CODES = ("P", "S")    # open-market purchase / sale only

INSIDER_COLS = ["ticker", "issuer_cik", "insider_cik", "insider_name",
                "is_officer", "is_director", "is_ten_pct", "officer_title",
                "txn_code", "txn_date", "filing_date", "shares", "price",
                "value", "accession", "source"]


def _col(df: pd.DataFrame, *cands: str) -> str | None:
    """First matching column, case-insensitive (flat-file names vary)."""
    if df is None or df.empty:
        return None
    lower = {c.lower(): c for c in df.columns}
    for cand in cands:
        if cand.lower() in lower:
            return lower[cand.lower()]
    return None


def _iso(s: pd.Series) -> pd.Series:
    """SEC dates ('06-MAR-2024', occasionally ISO) -> 'YYYY-MM-DD' or None."""
    dt = pd.to_datetime(s, errors="coerce", format="mixed")
    return dt.dt.strftime("%Y-%m-%d").where(dt.notna(), None)


def _roles(owners: pd.DataFrame) -> pd.DataFrame:
    """Per-owner role flags from either 0/1 columns or the relationship text."""
    out = owners.copy()
    fo, fd, ft = (_col(owners, "ISOFFICER"), _col(owners, "ISDIRECTOR"),
                  _col(owners, "ISTENPERCENTOWNER"))
    rel = _col(owners, "RPTOWNER_RELATIONSHIP", "RPTOWNER_RELATIONSHIP_TXT")
    if fo or fd or ft:
        out["is_officer"] = pd.to_numeric(owners[fo], errors="coerce").fillna(0).astype(int) if fo else 0
        out["is_director"] = pd.to_numeric(owners[fd], errors="coerce").fillna(0).astype(int) if fd else 0
        out["is_ten_pct"] = pd.to_numeric(owners[ft], errors="coerce").fillna(0).astype(int) if ft else 0
    elif rel:
        txt = owners[rel].astype(str).str.lower()
        out["is_officer"] = txt.str.contains("officer").astype(int)
        out["is_director"] = txt.str.contains("director").astype(int)
        out["is_ten_pct"] = txt.str.contains("tenpercent").astype(int)
    else:
        out["is_officer"] = out["is_director"] = out["is_ten_pct"] = 0
    return out


def form345_to_frame(sub: pd.DataFrame, owners: pd.DataFrame,
                     txns: pd.DataFrame) -> pd.DataFrame:
    """SUBMISSION + REPORTINGOWNER + NONDERIV_TRANS -> tidy insider_trades rows.

    Network-free unit-tested core. Keeps DOCUMENT_TYPE == '4' (amendments 4/A
    would double-count originals), TRANS_CODE in {P,S}, price > 0, shares > 0,
    and a real trading symbol. One output row per transaction x reporting owner
    (joint filings fan out; the KB natural key absorbs re-ingest dupes).
    """
    empty = pd.DataFrame(columns=INSIDER_COLS)
    acc_s = _col(sub, "ACCESSION_NUMBER")
    acc_o = _col(owners, "ACCESSION_NUMBER")
    acc_t = _col(txns, "ACCESSION_NUMBER")
    if not (acc_s and acc_o and acc_t):
        return empty

    doc = _col(sub, "DOCUMENT_TYPE")
    s = sub[sub[doc].astype(str).str.strip() == "4"] if doc else sub
    s = pd.DataFrame({
        "accession": s[acc_s].astype(str),
        "ticker": s[_col(s, "ISSUERTRADINGSYMBOL")].astype(str).str.upper().str.strip()
                  if _col(s, "ISSUERTRADINGSYMBOL") else None,
        "issuer_cik": s[_col(s, "ISSUERCIK")].astype(str).str.strip()
                      if _col(s, "ISSUERCIK") else None,
        "filing_date": _iso(s[_col(s, "FILING_DATE")]) if _col(s, "FILING_DATE") else None,
    })
    s = s[s["ticker"].notna() & ~s["ticker"].isin(["", "NONE", "N/A", "NAN"])]

    o = _roles(owners)
    o = pd.DataFrame({
        "accession": o[acc_o].astype(str),
        "insider_cik": o[_col(o, "RPTOWNERCIK")].astype(str).str.strip()
                       if _col(o, "RPTOWNERCIK") else None,
        "insider_name": o[_col(o, "RPTOWNERNAME")].astype(str).str.strip()
                        if _col(o, "RPTOWNERNAME") else None,
        "officer_title": o[_col(o, "RPTOWNER_TITLE")]
                         if _col(o, "RPTOWNER_TITLE") else None,
        "is_officer": o["is_officer"], "is_director": o["is_director"],
        "is_ten_pct": o["is_ten_pct"],
    })

    code = _col(txns, "TRANS_CODE")
    if not code:
        return empty
    t = txns[txns[code].astype(str).str.strip().str.upper().isin(KEEP_CODES)]
    t = pd.DataFrame({
        "accession": t[acc_t].astype(str),
        "txn_code": t[code].astype(str).str.strip().str.upper(),
        "txn_date": _iso(t[_col(t, "TRANS_DATE")]) if _col(t, "TRANS_DATE") else None,
        "shares": pd.to_numeric(t[_col(t, "TRANS_SHARES")], errors="coerce")
                  if _col(t, "TRANS_SHARES") else None,
        "price": pd.to_numeric(t[_col(t, "TRANS_PRICEPERSHARE")], errors="coerce")
                 if _col(t, "TRANS_PRICEPERSHARE") else None,
    })
    t = t[(t["shares"] > 0) & (t["price"] > 0)]

    df = t.merge(s, on="accession", how="inner").merge(o, on="accession", how="inner")
    if df.empty:
        return empty
    df["value"] = df["shares"] * df["price"]
    df["source"] = SOURCE
    df = df.dropna(subset=["ticker", "txn_date", "filing_date", "insider_cik"])
    return df.reindex(columns=INSIDER_COLS).reset_index(drop=True)


def _quarters(start: str, today: date | None = None) -> list[str]:
    """['2021q3', ..., <last fully ended quarter>] inclusive."""
    today = today or date.today()
    y, q = int(start[:4]), int(start[-1])
    endy, endq = today.year, (today.month - 1) // 3  # last COMPLETE quarter
    if endq == 0:
        endy, endq = endy - 1, 4
    out = []
    while (y, q) <= (endy, endq):
        out.append(f"{y}q{q}")
        y, q = (y, q + 1) if q < 4 else (y + 1, 1)
    return out


def _read_tsv(zf: zipfile.ZipFile, name: str) -> pd.DataFrame:
    """Read a member TSV by case-insensitive basename ('SUBMISSION.tsv')."""
    for member in zf.namelist():
        if member.rsplit("/", 1)[-1].lower() == name.lower():
            with zf.open(member) as fh:
                return pd.read_csv(fh, sep="\t", dtype=str, low_memory=False)
    return pd.DataFrame()


def _fetch_quarter(q: str, ua: str, cache_dir) -> pd.DataFrame | None:
    """Download+transform one quarter (parquet-cached). None = not available."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = cache_dir / f"{q}.parquet"
    if cached.exists():
        return pd.read_parquet(cached)
    import requests
    r = requests.get(ZIP_URL.format(q=q), timeout=120, headers={"User-Agent": ua})
    if r.status_code == 404:
        return None                      # quarter not posted yet
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        df = form345_to_frame(_read_tsv(zf, "SUBMISSION.tsv"),
                              _read_tsv(zf, "REPORTINGOWNER.tsv"),
                              _read_tsv(zf, "NONDERIV_TRANS.tsv"))
    df.to_parquet(cached, index=False)
    return df


def load(cfg, *, limit: int | None = None, shard: str | None = None) -> LoaderResult:
    p = paths(cfg)
    res = LoaderResult(source=SOURCE)
    ua = user_agent(cfg)
    th = throttle_from_cfg(cfg, SOURCE, name=SOURCE)

    ds = cfg.section("dataset") if hasattr(cfg, "section") else {}
    start = ((ds.get(SOURCE, {}) or {}).get("start_quarter")) or DEFAULT_START

    frames: list[pd.DataFrame] = []
    fetched = 0
    for q in _quarters(str(start)):
        if limit and fetched >= int(limit):
            res.status = "partial"
            break
        if not th.acquire():
            res.status = "partial"
            break
        try:
            df = _fetch_quarter(q, ua, p["cache"] / "dataset" / SOURCE)
        except Exception as e:            # degrade, never crash (house rule)
            log.warning("%s: quarter %s failed: %s", SOURCE, q, e)
            res.status = "error"
            res.notes = f"quarter {q}: {e}"
            break
        if df is None:
            log.info("%s: quarter %s not posted yet — stopping", SOURCE, q)
            break
        frames.append(df)
        fetched += 1

    out = (pd.concat(frames, ignore_index=True)
           if frames else pd.DataFrame(columns=INSIDER_COLS))
    write_staging(p["staging"], SOURCE, "insider_trades", out)
    res.staged("insider_trades", len(out))
    if res.status == "ok" and out.empty:
        res.status = "empty"
    res.notes = res.notes or (f"{len(out)} P/S rows from {fetched} quarters "
                              f"(start {start})")
    return res
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_insider_form345.py -v`
Expected: all PASS (Task 1's 2 tests too, if landed).

- [ ] **Step 5: Add `_quarters` unit test**

Append to `tests/test_insider_form345.py`:

```python
from datetime import date


def test_quarters_span():
    qs = ins._quarters("2021q3", today=date(2026, 7, 9))
    assert qs[0] == "2021q3" and qs[-1] == "2026q2"
    assert "2024q4" in qs and len(qs) == 20


def test_quarters_january_rolls_back_to_q4():
    qs = ins._quarters("2025q4", today=date(2026, 1, 15))
    assert qs == ["2025q4"]
```

Run: `python -m pytest tests/test_insider_form345.py -v`
Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add src/dataset/insider_form345.py tests/test_insider_form345.py
git commit -m "feat(dataset): SEC Form 4 insider transactions loader"
```

---

### Task 3: Shared event-study helpers (`study_common.py`)

**Files:**
- Create: `src/research/study_common.py`
- Test: `tests/test_study_common.py`

**Interfaces:**
- Consumes: `src/research/metrics.py` (`metrics.sharpe(returns, periods_per_year)`), `src/research/panel.py` (nothing imported — helpers are standalone over wide close panels).
- Produces: the six functions in Shared Interface Contracts. These are generic (sign-aware) so the sell study can adopt them later; nothing insider-specific goes in this file.

Semantics to implement exactly:

- `first_trading_on_or_after(td, when)`: vectorized snap-forward; `pd.NaT`
  when `when` is after the last trading date.
- `event_abnormal(ev, close, horizons, bench)`: `ev` needs `ticker`, `entry`,
  `bench2` (optional — missing/unknown values fall back to `bench`). For each
  horizon h: raw asset return `close[t.entry+h]/close[t.entry] - 1` computed on
  TRADING-ROW offsets (positional shift within the panel index, like
  `panel.forward_return_panel`), minus the same-window benchmark return.
  `abn_{h}` uses `bench`; `abn2_{h}` uses the row's `bench2` column price series
  (falling back to `bench` when the ticker is absent from `close`). NaN when
  the forward window runs past the panel (exclude, never zero-fill).
- `collapse_ticker_week(ev)`: group by (`ticker`, ISO year+week of `entry`);
  keep the row with the EARLIEST `entry` per group; add `n_raw` (group size)
  and replace `value` with the group sum when a `value` column exists.
- `slice_stats(ev, horizons, prefix)`: `{h: {"n": int, "mean": float, "t": float}}`
  over the `f"{prefix}_{h}"` columns, t = mean / (std_ddof1 / sqrt(n)), NaN-safe
  (n<2 or zero std → t NaN). Same math as `signal_eval.congress_event_study.agg`.
- `basket_sim(ev, close, horizon, cost_bps, bench)`: equal-weight EVENT-level
  daily-rebalanced portfolio. Daily asset returns `r = close.pct_change()`.
  An event is active on trading rows `(entry_pos, entry_pos + horizon]`. Each
  day, portfolio return = mean of active events' asset daily returns; charge
  `cost_bps/1e4 * (1/n_active)` on each event's first and last active day.
  Returns `{"equity": pd.Series, "bench_equity": pd.Series, "sharpe": float,
  "excess_return": float, "n_events": int}` where bench_equity compounds the
  benchmark over the same dates and `excess_return` = total return minus
  benchmark total return.
- `era_split(ev, boundary)`: `(ev[entry < boundary], ev[entry >= boundary])`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_study_common.py`:

```python
"""study_common tests: synthetic panels, no network, no DB."""
import numpy as np
import pandas as pd

from src.research import study_common as sc


def _close(days=300, tickers=("AAA", "BBB", "SPY", "XLK")):
    """Deterministic wide close panel: AAA +1%/day, BBB -1%/day, SPY flat,
    XLK +0.5%/day."""
    idx = pd.bdate_range("2024-01-02", periods=days)
    rates = {"AAA": 0.01, "BBB": -0.01, "SPY": 0.0, "XLK": 0.005}
    data = {t: 100.0 * (1.0 + rates[t]) ** np.arange(days) for t in tickers}
    return pd.DataFrame(data, index=idx)


def _events(close, n=30, ticker="AAA", bench2="XLK"):
    entries = close.index[5:5 + n]
    return pd.DataFrame({"ticker": ticker, "entry": entries, "bench2": bench2,
                         "value": 10_000.0})


def test_first_trading_on_or_after_snaps_and_nat():
    close = _close()
    td = pd.DatetimeIndex(close.index)
    got = sc.first_trading_on_or_after(
        td, pd.Series([close.index[0], close.index[0] + pd.Timedelta(days=1000)]))
    assert got.iloc[0] == close.index[0]
    assert pd.isna(got.iloc[1])


def test_event_abnormal_positive_for_winner_vs_spy():
    close = _close()
    ev = sc.event_abnormal(_events(close), close, horizons=(5, 20))
    # AAA compounds +1%/day vs flat SPY: 5d abnormal ~ 1.01^5 - 1
    assert np.allclose(ev["abn_5"], 1.01 ** 5 - 1, atol=1e-9)
    # vs XLK (bench2, +0.5%/day) the abnormal is smaller but still positive
    assert (ev["abn2_5"] < ev["abn_5"]).all() and (ev["abn2_5"] > 0).all()


def test_event_abnormal_nan_when_window_truncated():
    close = _close(days=40)
    ev = pd.DataFrame({"ticker": ["AAA"], "entry": [close.index[-3]],
                       "bench2": ["SPY"]})
    out = sc.event_abnormal(ev, close, horizons=(5, 20))
    assert pd.isna(out["abn_5"].iloc[0]) and pd.isna(out["abn_20"].iloc[0])


def test_event_abnormal_bench2_falls_back_to_spy():
    close = _close(tickers=("AAA", "SPY"))
    ev = pd.DataFrame({"ticker": ["AAA"], "entry": [close.index[5]],
                       "bench2": ["XLQQ"]})           # not in panel
    out = sc.event_abnormal(ev, close, horizons=(5,))
    assert np.isclose(out["abn2_5"].iloc[0], out["abn_5"].iloc[0])


def test_collapse_ticker_week():
    close = _close()
    ev = pd.DataFrame({
        "ticker": ["AAA", "AAA", "AAA", "BBB"],
        "entry": [pd.Timestamp("2024-02-05"), pd.Timestamp("2024-02-07"),
                  pd.Timestamp("2024-02-19"), pd.Timestamp("2024-02-05")],
        "bench2": "SPY", "value": [1.0, 2.0, 4.0, 8.0]})
    got = sc.collapse_ticker_week(ev)
    assert len(got) == 3                                   # AAA wk1, AAA wk3, BBB wk1
    wk1 = got[(got["ticker"] == "AAA") & (got["entry"] == "2024-02-05")]
    assert wk1["value"].iloc[0] == 3.0 and wk1["n_raw"].iloc[0] == 2


def test_slice_stats_t_and_n():
    df = pd.DataFrame({"abn_5": [0.01, 0.02, 0.03, np.nan]})
    got = sc.slice_stats(df, horizons=(5,))
    assert got[5]["n"] == 3
    assert np.isclose(got[5]["mean"], 0.02)
    assert got[5]["t"] > 0


def test_basket_sim_winner_beats_flat_bench():
    close = _close()
    out = sc.basket_sim(_events(close), close, horizon=20, cost_bps=15.0)
    assert out["n_events"] == 30
    assert out["excess_return"] > 0
    assert out["equity"].iloc[-1] > 1.0


def test_basket_sim_costs_reduce_return():
    close = _close()
    cheap = sc.basket_sim(_events(close), close, horizon=20, cost_bps=0.0)
    dear = sc.basket_sim(_events(close), close, horizon=20, cost_bps=100.0)
    assert dear["equity"].iloc[-1] < cheap["equity"].iloc[-1]


def test_era_split():
    ev = pd.DataFrame({"entry": pd.to_datetime(["2023-06-01", "2024-06-01"])})
    a, b = sc.era_split(ev, pd.Timestamp("2024-01-01"))
    assert len(a) == 1 and len(b) == 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_study_common.py -v`
Expected: FAIL with ImportError (module doesn't exist).

- [ ] **Step 3: Implement**

Create `src/research/study_common.py`:

```python
"""Shared event-study machinery for the sliced-event studies (T3/T4/sell).

Generic over the event source: an event frame needs [ticker, entry, bench2].
Everything here is pure pandas over a wide close panel — no network, no DB —
so the study runners stay thin and the sell/buy/insider studies share one
implementation of abnormal returns, ticker-week collapse, and the tradeable
basket simulation. Spec: docs/superpowers/specs/
2026-07-09-strategy-catalog-and-insider-study-design.md §6.
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from src.research import metrics

log = logging.getLogger("agent.research.study_common")

HORIZONS = (5, 20, 60, 125, 250)


def first_trading_on_or_after(td: pd.DatetimeIndex, when: pd.Series) -> pd.Series:
    """Per element: first trading date >= when; NaT when past the panel end."""
    when = pd.to_datetime(pd.Series(when))
    pos = td.searchsorted(when.values, side="left")
    out = pd.Series(pd.NaT, index=when.index, dtype="datetime64[ns]")
    ok = pos < len(td)
    out.loc[ok] = td[pos[ok]]
    return out


def _fwd_return(close: pd.DataFrame, h: int) -> pd.DataFrame:
    """close_{t+h}/close_t - 1 on trading-row offsets (NaN past the end)."""
    return close.shift(-h) / close - 1.0


def event_abnormal(ev: pd.DataFrame, close: pd.DataFrame,
                   horizons=HORIZONS, bench: str = "SPY") -> pd.DataFrame:
    """Add abn_{h} (vs `bench`) and abn2_{h} (vs row bench2, fallback bench).

    Rows whose ticker/entry is missing from the panel, or whose forward window
    is truncated, get NaN — they are excluded from stats, never zero-filled.
    """
    out = ev.copy()
    bench2 = out["bench2"] if "bench2" in out else pd.Series(bench, index=out.index)
    bench2 = bench2.where(bench2.isin(close.columns), bench)
    for h in horizons:
        fwd = _fwd_return(close, h)
        a = np.full(len(out), np.nan)
        b = np.full(len(out), np.nan)
        b2 = np.full(len(out), np.nan)
        for i, (tkr, entry, b2t) in enumerate(zip(out["ticker"], out["entry"], bench2)):
            if pd.isna(entry) or entry not in fwd.index:
                continue
            if tkr in fwd.columns:
                a[i] = fwd.at[entry, tkr]
            if bench in fwd.columns:
                b[i] = fwd.at[entry, bench]
            if b2t in fwd.columns:
                b2[i] = fwd.at[entry, b2t]
        out[f"abn_{h}"] = a - b
        out[f"abn2_{h}"] = a - b2
    return out


def collapse_ticker_week(ev: pd.DataFrame) -> pd.DataFrame:
    """One event per (ticker, ISO week of entry): earliest row kept, value
    summed, n_raw = raw count. Correlated same-week filings otherwise inflate
    naive t-stats (T2 gap; sell-study spec §4)."""
    if ev.empty:
        out = ev.copy()
        out["n_raw"] = pd.Series(dtype=int)
        return out
    iso = ev["entry"].dt.isocalendar()
    key = [ev["ticker"], iso["year"], iso["week"]]
    grouped = ev.assign(_ord=ev["entry"]).sort_values("_ord").groupby(key, sort=False)
    first = grouped.head(1).drop(columns="_ord").copy()
    sizes = grouped.size().reset_index(drop=True)
    first["n_raw"] = sizes.values
    if "value" in ev.columns:
        first["value"] = grouped["value"].sum().values
    return first.reset_index(drop=True)


def slice_stats(ev: pd.DataFrame, horizons=HORIZONS, prefix: str = "abn") -> dict:
    """{h: {n, mean, t}} over the f'{prefix}_{h}' columns; NaN-safe."""
    out = {}
    for h in horizons:
        col = f"{prefix}_{h}"
        x = ev[col].dropna() if col in ev else pd.Series(dtype=float)
        t = (float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x))))
             if len(x) > 1 and x.std(ddof=1) > 0 else float("nan"))
        out[h] = {"n": int(len(x)),
                  "mean": float(x.mean()) if len(x) else float("nan"),
                  "t": t}
    return out


def basket_sim(ev: pd.DataFrame, close: pd.DataFrame, horizon: int,
               cost_bps: float = 15.0, bench: str = "SPY") -> dict:
    """Equal-weight event-level long basket, hold `horizon` trading rows from
    entry, daily rebalanced; per-side cost charged on entry and exit days."""
    td = pd.DatetimeIndex(close.index)
    rets = close.pct_change()
    cost = cost_bps / 1e4
    ok = ev.dropna(subset=["entry"])
    ok = ok[ok["ticker"].isin(close.columns) & ok["entry"].isin(td)]
    if ok.empty:
        return {"equity": pd.Series(dtype=float), "bench_equity": pd.Series(dtype=float),
                "sharpe": float("nan"), "excess_return": float("nan"), "n_events": 0}
    e0 = td.get_indexer(ok["entry"])                       # entry row (position)
    e1 = np.minimum(e0 + horizon, len(td) - 1)             # exit row
    lo, hi = int(e0.min()) + 1, int(e1.max())              # first/last active row
    daily = []
    for pos in range(lo, hi + 1):
        active = (e0 < pos) & (pos <= e1)
        n = int(active.sum())
        if n == 0:
            daily.append(0.0)
            continue
        r = rets.iloc[pos][ok.loc[active, "ticker"]].fillna(0.0).mean()
        charged = ((e0[active] == pos - 1).sum() + (e1[active] == pos).sum())
        daily.append(float(r) - cost * charged / n)
    idx = td[lo:hi + 1]
    port = pd.Series(daily, index=idx)
    equity = (1.0 + port).cumprod()
    bser = rets[bench].reindex(idx).fillna(0.0) if bench in rets.columns else \
        pd.Series(0.0, index=idx)
    bench_eq = (1.0 + bser).cumprod()
    return {"equity": equity, "bench_equity": bench_eq,
            "sharpe": metrics.sharpe(port, periods_per_year=252),
            "excess_return": float(equity.iloc[-1] - bench_eq.iloc[-1]),
            "n_events": int(len(ok))}


def era_split(ev: pd.DataFrame, boundary: pd.Timestamp):
    """(before, on-or-after) by entry date."""
    return ev[ev["entry"] < boundary], ev[ev["entry"] >= boundary]
```

Note: check `src/research/metrics.py` for the exact `sharpe` signature before
running — if it takes `(returns, periods_per_year=52)` keyword-style this code
is already correct; adjust the call if it differs.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_study_common.py -v`
Expected: all PASS. If `event_abnormal`'s row loop is too slow for the fixtures (it isn't at these sizes), do NOT optimize — correctness first.

- [ ] **Step 5: Commit**

```bash
git add src/research/study_common.py tests/test_study_common.py
git commit -m "feat(research): shared event-study helpers (abnormal returns, collapse, basket sim)"
```

---

### Task 4: Insider slice builders (`insider_slices.py`)

**Files:**
- Create: `src/research/insider_slices.py`
- Test: `tests/test_insider_slices.py`

**Interfaces:**
- Consumes: the event-frame contract (Shared Interface Contracts) — plain pandas, no imports from other new modules.
- Produces: `i0_baseline … i5_smallcap` (signatures in Shared Interface Contracts). Every builder is a pure function `event frame -> boolean mask aligned to ev.index`; NaN-eligibility (e.g. missing mktcap) maps to False.

Slice semantics (spec §5):

- **I0**: all rows (the frame passed in is already buys-only).
- **I1 cluster**: event flagged when ≥ `min_insiders` DISTINCT `insider_cik`
  (including the event's own) have a buy in the same ticker with `filing_date`
  in the BACKWARD window `[event.filing_date - window_days, event.filing_date]`.
  Backward-only = point-in-time (the cluster is knowable at entry).
- **I2 officer**: `is_officer == 1`.
- **I3 size**: `value >= min_value`.
- **I4 opportunistic**: EXCLUDE routine buyers. An event is routine when the
  same `insider_cik` has a buy in the SAME CALENDAR MONTH in each of the
  `min_years` immediately preceding years, using only trades with `txn_date`
  year strictly before the event's year (expanding window — later trades must
  not affect earlier events).
- **I5 smallcap**: I1 AND below-median market cap; per event take the latest
  mktcap row for its ticker with `date <= filing_date`; the median is computed
  over the events (with known mktcap) in the SAME CALENDAR YEAR of filing.
  Events with no mktcap → False.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_insider_slices.py`:

```python
"""Insider slice-builder tests: pure functions on synthetic event frames."""
import pandas as pd

from src.research import insider_slices as sl


def _ev(rows):
    df = pd.DataFrame(rows)
    for c in ("txn_date", "filing_date"):
        df[c] = pd.to_datetime(df[c])
    defaults = {"is_officer": 0, "is_director": 0, "is_ten_pct": 0,
                "officer_title": None, "txn_code": "P", "value": 10_000.0,
                "insider_name": "X"}
    for c, v in defaults.items():
        if c not in df:
            df[c] = v
    return df


def test_i1_cluster_two_insiders_within_window():
    ev = _ev([
        {"ticker": "AAA", "insider_cik": "1", "txn_date": "2024-03-01", "filing_date": "2024-03-02"},
        {"ticker": "AAA", "insider_cik": "2", "txn_date": "2024-03-15", "filing_date": "2024-03-16"},
        {"ticker": "AAA", "insider_cik": "3", "txn_date": "2024-06-01", "filing_date": "2024-06-02"},
        {"ticker": "BBB", "insider_cik": "1", "txn_date": "2024-03-15", "filing_date": "2024-03-16"},
    ])
    m = sl.i1_cluster(ev)
    # second AAA buy sees insider 1's filing 14d earlier -> clustered
    assert m.tolist() == [False, True, False, False]


def test_i1_cluster_is_backward_looking_only():
    ev = _ev([
        {"ticker": "AAA", "insider_cik": "1", "txn_date": "2024-03-01", "filing_date": "2024-03-02"},
        {"ticker": "AAA", "insider_cik": "2", "txn_date": "2024-03-05", "filing_date": "2024-03-06"},
    ])
    m = sl.i1_cluster(ev)
    assert m.tolist() == [False, True]     # earlier event can't see the later one


def test_i2_officer_and_i3_size():
    ev = _ev([
        {"ticker": "AAA", "insider_cik": "1", "txn_date": "2024-03-01",
         "filing_date": "2024-03-02", "is_officer": 1, "value": 60_000.0},
        {"ticker": "AAA", "insider_cik": "2", "txn_date": "2024-03-01",
         "filing_date": "2024-03-02", "is_officer": 0, "value": 40_000.0},
    ])
    assert sl.i2_officer(ev).tolist() == [True, False]
    assert sl.i3_size(ev).tolist() == [True, False]


def test_i4_opportunistic_excludes_routine_and_is_point_in_time():
    rows = []
    # insider 9 buys AAA every March 2021-2024 -> 2024 event is routine
    for y in (2021, 2022, 2023, 2024):
        rows.append({"ticker": "AAA", "insider_cik": "9",
                     "txn_date": f"{y}-03-10", "filing_date": f"{y}-03-11"})
    # insider 7 buys once -> opportunistic
    rows.append({"ticker": "BBB", "insider_cik": "7",
                 "txn_date": "2024-03-10", "filing_date": "2024-03-11"})
    ev = _ev(rows)
    m = sl.i4_opportunistic(ev)
    assert m.iloc[4]                       # single buyer kept
    assert not m.iloc[3]                   # 2024 event routine (2021-23 history)
    assert m.iloc[0] and m.iloc[1]         # 2021/2022 events lack 3y history -> kept


def test_i4_leak_free_same_result_without_future_rows():
    rows = [{"ticker": "AAA", "insider_cik": "9",
             "txn_date": f"{y}-03-10", "filing_date": f"{y}-03-11"}
            for y in (2021, 2022, 2023, 2024)]
    full = _ev(rows + [{"ticker": "AAA", "insider_cik": "9",
                        "txn_date": "2025-03-10", "filing_date": "2025-03-11"}])
    part = _ev(rows)
    m_full = sl.i4_opportunistic(full).iloc[:4].tolist()
    m_part = sl.i4_opportunistic(part).tolist()
    assert m_full == m_part


def test_i5_smallcap_median_within_year_and_missing_is_false():
    ev = _ev([
        {"ticker": "AAA", "insider_cik": "1", "txn_date": "2024-03-01", "filing_date": "2024-03-02"},
        {"ticker": "AAA", "insider_cik": "2", "txn_date": "2024-03-10", "filing_date": "2024-03-11"},
        {"ticker": "BBB", "insider_cik": "1", "txn_date": "2024-03-10", "filing_date": "2024-03-11"},
        {"ticker": "BBB", "insider_cik": "2", "txn_date": "2024-03-15", "filing_date": "2024-03-16"},
        {"ticker": "CCC", "insider_cik": "1", "txn_date": "2024-04-01", "filing_date": "2024-04-02"},
        {"ticker": "CCC", "insider_cik": "2", "txn_date": "2024-04-05", "filing_date": "2024-04-06"},
    ])
    mktcap = pd.DataFrame({
        "ticker": ["AAA", "BBB"],
        "date": pd.to_datetime(["2024-01-01", "2024-01-01"]),
        "mktcap": [1e9, 100e9],           # AAA small, BBB big, CCC unknown
    })
    m = sl.i5_smallcap(ev, mktcap)
    assert m.tolist() == [False, True, False, False, False, False]
    # row 0: clustered? no (first filing has no prior) -> False even though small
    # row 1: clustered + below-median -> True; BBB rows big-cap; CCC no mktcap
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_insider_slices.py -v`
Expected: FAIL with ImportError.

- [ ] **Step 3: Implement**

Create `src/research/insider_slices.py`:

```python
"""T4 insider-study slice builders (spec §5) — pure event-frame -> mask.

Every function takes a BUYS-ONLY event frame (see the plan's event-frame
contract) and returns a boolean Series aligned to its index. Point-in-time
discipline: cluster looks backward on filing_date; the routine filter uses
only trades from years strictly before the event; nothing here may read a
full-sample aggregate (that's how leaks happen — see T2 post-mortem).
"""
from __future__ import annotations

import pandas as pd


def i0_baseline(ev: pd.DataFrame) -> pd.Series:
    return pd.Series(True, index=ev.index)


def i1_cluster(ev: pd.DataFrame, window_days: int = 21,
               min_insiders: int = 2) -> pd.Series:
    win = pd.Timedelta(days=window_days)
    out = pd.Series(False, index=ev.index)
    for _, grp in ev.groupby("ticker"):
        g = grp.sort_values("filing_date")
        for idx, row in g.iterrows():
            prior = g[(g["filing_date"] >= row["filing_date"] - win)
                      & (g["filing_date"] <= row["filing_date"])]
            out.at[idx] = prior["insider_cik"].nunique() >= min_insiders
    return out


def i2_officer(ev: pd.DataFrame) -> pd.Series:
    return ev["is_officer"].astype(int) == 1


def i3_size(ev: pd.DataFrame, min_value: float = 50_000.0) -> pd.Series:
    return pd.to_numeric(ev["value"], errors="coerce") >= min_value


def i4_opportunistic(ev: pd.DataFrame, min_years: int = 3) -> pd.Series:
    """True = keep (opportunistic). Routine = same insider bought in the same
    calendar month in each of the min_years immediately preceding years,
    judged on txn_date years strictly before the event's year."""
    months = {(cik, d.year, d.month)
              for cik, d in zip(ev["insider_cik"], ev["txn_date"])}
    keep = []
    for cik, d in zip(ev["insider_cik"], ev["txn_date"]):
        routine = all((cik, d.year - k, d.month) in months
                      for k in range(1, min_years + 1))
        keep.append(not routine)
    return pd.Series(keep, index=ev.index)


def i5_smallcap(ev: pd.DataFrame, mktcap: pd.DataFrame,
                window_days: int = 21, min_insiders: int = 2) -> pd.Series:
    """I1 cluster AND below-median point-in-time market cap; the median is per
    filing-calendar-year over events with known mktcap. Unknown mktcap -> False."""
    clustered = i1_cluster(ev, window_days, min_insiders)
    if mktcap is None or mktcap.empty:
        return pd.Series(False, index=ev.index)
    mc = mktcap.sort_values("date")
    caps = pd.Series(float("nan"), index=ev.index)
    for idx, row in ev.iterrows():
        hist = mc[(mc["ticker"] == row["ticker"]) & (mc["date"] <= row["filing_date"])]
        if not hist.empty:
            caps.at[idx] = float(hist["mktcap"].iloc[-1])
    years = ev["filing_date"].dt.year
    med = caps.groupby(years).transform("median")
    small = caps.notna() & med.notna() & (caps < med)
    return clustered & small
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_insider_slices.py -v`
Expected: all PASS. If `test_i5` fails on the median: note the median is over
EVENTS (not tickers) with known caps in that year — AAA appears twice, BBB
twice, so median of [1,1,100,100]e9 = 50.5e9 and AAA rows are "small".

- [ ] **Step 5: Commit**

```bash
git add src/research/insider_slices.py tests/test_insider_slices.py
git commit -m "feat(research): insider study slice builders I0-I5"
```

---

### Task 5: Wiring — build registry, autopull cadence, config, price extras

**Files:**
- Modify: `src/dataset/build.py` (import + `LOADERS` entry)
- Modify: `src/dataset/autopull.py` (`DEFAULT_CADENCE_DAYS` entry — grep for the dict; add `"insider_form345": 30` mirroring the style of existing entries)
- Modify: `src/dataset/prices.py` (`_universe_tickers` — append configured extras)
- Modify: `config.yaml` (dataset block additions)
- Test: extend `tests/test_insider_form345.py` and `tests/test_dataset.py`-style checks inline (see steps)

**Depends on:** Tasks 1 + 2 merged.

**Interfaces:**
- Consumes: `insider_form345.load` (Task 2).
- Produces: `python -m src.dataset.build --source insider_form345` works end-to-end (stage → merge); `prices` loader fetches the 11 sector ETFs.

- [ ] **Step 1: Write the failing registry test**

Append to `tests/test_insider_form345.py`:

```python
def test_loader_registered_in_build():
    from src.dataset import build
    assert "insider_form345" in build.LOADERS


def test_autopull_cadence_registered():
    from src.dataset import autopull
    assert "insider_form345" in autopull.DEFAULT_CADENCE_DAYS
```

Run: `python -m pytest tests/test_insider_form345.py -v -k registered`
Expected: FAIL (KeyError/assert).

- [ ] **Step 2: Register the loader**

In `src/dataset/build.py`: add `insider_form345` to the import block (it sits
in the alphabetical import list near `fda_drug_shortages`) and add to `LOADERS`:

```python
"insider_form345": insider_form345.load,
```

In `src/dataset/autopull.py`, add to `DEFAULT_CADENCE_DAYS`:

```python
"insider_form345": 30,   # SEC posts quarterly; monthly check is plenty
```

- [ ] **Step 3: Price-universe extras**

In `src/dataset/prices.py`, extend `_universe_tickers` so configured extras are
always included. At the end of the function, before returning the list (adapt
to the actual return variable):

```python
ds = cfg.section("dataset") if hasattr(cfg, "section") else {}
extras = [str(t).upper() for t in (ds.get("prices", {}) or {}).get("extra_tickers", [])]
return sorted(set(tickers) | set(extras))
```

(Read the function first; keep its existing degrade-on-fetch-failure behavior —
extras must be included even when the SEC universe seed fetch fails.)

- [ ] **Step 4: Config block**

In `config.yaml`, inside the existing `dataset:` section (create keys only —
do not reorder existing ones), add:

```yaml
  insider_form345:
    start_quarter: "2021q3"     # T4 study window opens 2021-07 (spec §4)
  prices:
    extra_tickers: [XLK, XLV, XLF, XLE, XLY, XLP, XLI, XLB, XLU, XLRE, XLC]
```

If `dataset.prices` already exists, merge the key into it rather than
duplicating the block.

- [ ] **Step 5: Add a prices-extras test**

Append to `tests/test_insider_form345.py` (uses the same stub-config style as
existing dataset tests — read `tests/test_dataset.py` for the fixture pattern
and reuse its config stub):

```python
def test_prices_universe_includes_extras(monkeypatch):
    from src.dataset import prices

    class _Cfg:
        def section(self, name):
            return {"prices": {"extra_tickers": ["XLK", "XLV"]}} if name == "dataset" else {}

    monkeypatch.setattr(prices, "_seed_universe",
                        lambda cfg, ua: ["AAPL"], raising=False)
    # If _universe_tickers fetches inline rather than via a helper, monkeypatch
    # the fetch it uses (see the function body) so no network is touched.
    got = prices._universe_tickers(_Cfg(), ua="test")
    assert {"XLK", "XLV", "AAPL"} <= set(got)
```

Adjust the monkeypatch target to whatever `_universe_tickers` actually calls
(`seed_frame` import from `universe.py` per the current code) — patch that
symbol inside `prices`, keep the test network-free.

- [ ] **Step 6: Run the full dataset test file**

Run: `python -m pytest tests/test_insider_form345.py tests/test_dataset.py tests/test_autopull.py -q`
Expected: all PASS.

- [ ] **Step 7: Commit**

```bash
git add src/dataset/build.py src/dataset/autopull.py src/dataset/prices.py config.yaml tests/test_insider_form345.py
git commit -m "feat(dataset): wire insider_form345 into build/autopull; sector-ETF price extras"
```

---

### Task 6: Study runner (`insider_study.py`) + CLI entry

**Files:**
- Create: `src/research/insider_study.py`
- Modify: `src/research/run.py` (add `--study insiders`)
- Test: `tests/test_insider_study.py`

**Depends on:** Tasks 3 + 4 merged.

**Interfaces:**
- Consumes: `study_common` (Task 3), `insider_slices` (Task 4), `panel.load_prices` / `panel.price_panel` / `panel.DEFAULT_DB`.
- Produces: `analyze(ev, close, mktcap) -> dict` (pure), `run_study(db) -> str` (writes `data/research/insider_study.md` + `.json`), CLI `python -m src.research.run --study insiders`.

Design decisions locked here:

- **Pre-registered criteria constants** (spec §7) at module top — never tuned.
- **`analyze` is pure** (frames in, results dict out) so tests need no DB.
- **Market cap**: from SEC `companyfacts` (`dei:EntityCommonStockSharesOutstanding` × close price), fetched ONLY for tickers flagged by I1 (bounds the request count), per-CIK JSON cached under `data/cache/research/companyfacts/`. Offline/failed → `mktcap=None` → I5 verdict "SKIPPED (no market-cap data)" (house degrade rule).
- **Sector bench**: KB `securities.sector` uses the RH taxonomy — map below; unmapped/missing → SPY.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_insider_study.py`:

```python
"""Insider study runner tests: pure `analyze` on synthetic frames. No DB/network."""
import numpy as np
import pandas as pd

from src.research import insider_study as st


def _close(days=1100):
    # 1100 business days (~4.3y) so the collapsed ticker-week count clears the
    # pre-registered MIN_N["I0"]=200 floor and both eras clear MIN_ERA_N=20.
    idx = pd.bdate_range("2023-01-02", periods=days)
    rates = {"WIN": 0.004, "LOSE": -0.002, "SPY": 0.0002, "XLK": 0.0003}
    return pd.DataFrame({t: 100 * (1 + r) ** np.arange(days)
                         for t, r in rates.items()}, index=idx)


def _events(close, n=440):
    """n cluster-ish buys on WIN, one pair every 5 trading days (~220 distinct
    ISO weeks): two insiders file together."""
    rows = []
    dates = close.index[::5][:n // 2]
    for d in dates:
        for cik in ("1", "2"):
            rows.append({"ticker": "WIN", "insider_cik": cik,
                         "insider_name": "X", "is_officer": 1, "is_director": 0,
                         "is_ten_pct": 0, "officer_title": "CEO",
                         "txn_code": "P", "txn_date": d, "filing_date": d,
                         "value": 100_000.0})
    ev = pd.DataFrame(rows)
    ev["txn_date"] = pd.to_datetime(ev["txn_date"])
    ev["filing_date"] = pd.to_datetime(ev["filing_date"])
    return ev


def test_analyze_structure_and_slice_pass():
    close = _close()
    res = st.analyze(_events(close), close, mktcap=None)
    assert set(res["slices"]) == {"I0", "I1", "I2", "I3", "I4", "I5"}
    i0 = res["slices"]["I0"]
    assert i0["collapsed"][20]["n"] > 0
    assert "verdict" in i0 and i0["verdict"]["pass"] in (True, False)
    # WIN outruns SPY massively and persistently -> I0 must pass on this fixture
    assert i0["verdict"]["pass"] is True
    assert res["slices"]["I5"]["verdict"]["skipped"] is True   # no mktcap


def test_analyze_sector_bench_mapping():
    ev = _events(_close(), n=8)
    sectors = {"WIN": "Technology Services"}
    ev2 = st.attach_bench2(ev, sectors)
    assert (ev2["bench2"] == "XLK").all()
    ev3 = st.attach_bench2(ev, {"WIN": "Something Unmapped"})
    assert (ev3["bench2"] == "SPY").all()


def test_analyze_era_split_present():
    close = _close()
    res = st.analyze(_events(close), close, mktcap=None)
    v = res["slices"]["I0"]["verdict"]
    assert "era_ok" in v and "n_era_a" in v and "n_era_b" in v


def test_sells_reported_but_not_judged():
    close = _close()
    ev = _events(close)
    sells = ev.copy()
    sells["txn_code"] = "S"
    res = st.analyze(pd.concat([ev, sells], ignore_index=True), close, mktcap=None)
    assert res["n_sells"] == len(sells)
    # slices operate on buys only
    assert res["slices"]["I0"]["n_raw"] == len(ev)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_insider_study.py -v`
Expected: FAIL with ImportError.

- [ ] **Step 3: Implement the runner**

Create `src/research/insider_study.py`:

```python
"""T4 insider-cluster study: do sliced insider open-market buys predict
abnormal returns vs SPY and vs sector?

Spec: docs/superpowers/specs/2026-07-09-strategy-catalog-and-insider-study-design.md
(§5 slices, §6 lenses, §7 pass criteria). Research only — no scorer, no
execution. Events come from the KB `insider_trades` table (insider_form345
loader); machinery from study_common; slices from insider_slices.

Pre-registered criteria live in the constants below; do NOT tune them after
seeing results.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime

import numpy as np
import pandas as pd

from src.config import ROOT
from src.research import insider_slices as sl
from src.research import panel, study_common as sc

log = logging.getLogger("agent.research.insider_study")

OUT_DIR = ROOT / "data" / "research"
CF_CACHE = ROOT / "data" / "cache" / "research" / "companyfacts"

# --- pre-registered criteria (spec §7) — do not tune after seeing results ---
HORIZONS = sc.HORIZONS               # (5, 20, 60, 125, 250)
JUDGED_HORIZONS = (20, 60, 125)      # criterion 1
PASS_T = 2.0                         # criterion 1: SPY leg
SECTOR_T = 1.0                       # criterion 1: sector leg
MIN_N = {"I0": 200, "I3": 200, "I1": 75, "I2": 75, "I4": 75, "I5": 75}
ERA_SPLIT = pd.Timestamp("2024-01-01")   # criterion 3
MIN_ERA_N = 20                       # criterion 3: per-era floor
COST_BPS = 15.0                      # criterion 4: per side

# KB securities.sector (RH taxonomy) -> SPDR sector ETF; unmapped -> SPY.
SECTOR_ETF = {
    "Technology Services": "XLK", "Electronic Technology": "XLK",
    "Health Technology": "XLV", "Health Services": "XLV",
    "Finance": "XLF",
    "Energy Minerals": "XLE", "Industrial Services": "XLE",
    "Consumer Services": "XLY", "Retail Trade": "XLY", "Consumer Durables": "XLY",
    "Consumer Non-Durables": "XLP",
    "Producer Manufacturing": "XLI", "Transportation": "XLI",
    "Commercial Services": "XLI", "Distribution Services": "XLI",
    "Process Industries": "XLB", "Non-Energy Minerals": "XLB",
    "Utilities": "XLU",
    "Communications": "XLC",
}
SECTOR_ETFS = sorted(set(SECTOR_ETF.values()))


# ------------------------------------------------------------------ inputs
def load_insider_events(db=panel.DEFAULT_DB) -> pd.DataFrame:
    """KB insider_trades -> event frame (buys AND sells; analyze() splits)."""
    import sqlite3
    con = sqlite3.connect(str(db))
    try:
        df = pd.read_sql_query(
            "SELECT ticker, insider_cik, insider_name, is_officer, is_director,"
            " is_ten_pct, officer_title, txn_code, txn_date, filing_date, value"
            " FROM insider_trades", con)
    finally:
        con.close()
    if df.empty:
        return df
    df["ticker"] = df["ticker"].astype(str).str.upper().str.strip()
    for c in ("txn_date", "filing_date"):
        df[c] = pd.to_datetime(df[c], errors="coerce")
    return df.dropna(subset=["ticker", "txn_date", "filing_date"]).reset_index(drop=True)


def load_sectors(db=panel.DEFAULT_DB) -> dict[str, str]:
    import sqlite3
    con = sqlite3.connect(str(db))
    try:
        rows = con.execute(
            "SELECT ticker, sector FROM securities WHERE sector IS NOT NULL").fetchall()
    finally:
        con.close()
    return {str(t).upper(): s for t, s in rows}


def attach_bench2(ev: pd.DataFrame, sectors: dict[str, str]) -> pd.DataFrame:
    out = ev.copy()
    out["bench2"] = out["ticker"].map(
        lambda t: SECTOR_ETF.get(sectors.get(t, ""), "SPY"))
    return out


def fetch_mktcap(close: pd.DataFrame,
                 issuer_ciks: dict[str, str]) -> pd.DataFrame | None:
    """[ticker, date, mktcap] from SEC companyfacts shares-outstanding x close.
    Only called for I1-flagged tickers; per-CIK JSON cached; any failure ->
    None (I5 degrades to SKIPPED, never crashes)."""
    import requests
    CF_CACHE.mkdir(parents=True, exist_ok=True)
    rows = []
    try:
        for tkr, cik in issuer_ciks.items():
            cached = CF_CACHE / f"CIK{int(cik):010d}.json"
            if cached.exists():
                facts = json.loads(cached.read_text())
            else:
                r = requests.get(
                    f"https://data.sec.gov/api/xbrl/companyfacts/CIK{int(cik):010d}.json",
                    timeout=30,
                    headers={"User-Agent": "stockMarket-research/1.0 user@example.com"})
                time.sleep(0.15)          # SEC fair-use <=10 req/s
                if r.status_code != 200:
                    continue
                facts = r.json()
                cached.write_text(json.dumps(facts))
            units = (facts.get("facts", {}).get("dei", {})
                     .get("EntityCommonStockSharesOutstanding", {})
                     .get("units", {}).get("shares", []))
            for u in units:
                if not u.get("end") or not u.get("val"):
                    continue
                d = pd.Timestamp(u["end"])
                if tkr in close.columns:
                    px = close.loc[:d, tkr].dropna()
                    if not px.empty:
                        rows.append({"ticker": tkr, "date": d,
                                     "mktcap": float(u["val"]) * float(px.iloc[-1])})
    except Exception as e:
        log.warning("mktcap fetch degraded: %s", e)
        return None
    return pd.DataFrame(rows) if rows else None


# ------------------------------------------------------------------ lenses
SLICES = {
    "I0": lambda ev, mc: sl.i0_baseline(ev),
    "I1": lambda ev, mc: sl.i1_cluster(ev),
    "I2": lambda ev, mc: sl.i2_officer(ev),
    "I3": lambda ev, mc: sl.i3_size(ev),
    "I4": lambda ev, mc: sl.i4_opportunistic(ev),
    "I5": lambda ev, mc: sl.i5_smallcap(ev, mc),
}


def _judge(slice_id: str, collapsed: dict, collapsed2: dict, era_a: dict,
           era_b: dict, baskets: dict, skipped: bool) -> dict:
    """Apply spec §7. Returns the verdict dict for one slice."""
    if skipped:
        return {"pass": False, "skipped": True,
                "reason": "no market-cap data (offline) — slice not evaluable"}
    best_h, c1 = None, False
    for h in JUDGED_HORIZONS:
        spy_ok = (collapsed[h]["t"] == collapsed[h]["t"]
                  and collapsed[h]["t"] >= PASS_T and collapsed[h]["mean"] > 0)
        sec_ok = (collapsed2[h]["t"] == collapsed2[h]["t"]
                  and collapsed2[h]["t"] >= SECTOR_T and collapsed2[h]["mean"] > 0)
        if spy_ok and sec_ok:
            best_h, c1 = h, True
            break
    n = collapsed[JUDGED_HORIZONS[0]]["n"]
    c2 = n >= MIN_N[slice_id]
    era_ok = False
    if best_h is not None:
        a, b = era_a.get(best_h, {}), era_b.get(best_h, {})
        era_ok = (a.get("n", 0) >= MIN_ERA_N and b.get("n", 0) >= MIN_ERA_N
                  and (a.get("mean") or 0) > 0 and (b.get("mean") or 0) > 0)
    c4 = bool(best_h and baskets.get(best_h, {}).get("excess_return", 0) > 0)
    return {"pass": bool(c1 and c2 and era_ok and c4), "skipped": False,
            "best_h": best_h, "c1_stat": c1, "c2_n": c2, "era_ok": era_ok,
            "c4_basket": c4, "n_collapsed": n,
            "n_era_a": era_a.get(best_h or JUDGED_HORIZONS[0], {}).get("n", 0),
            "n_era_b": era_b.get(best_h or JUDGED_HORIZONS[0], {}).get("n", 0)}


def analyze(ev: pd.DataFrame, close: pd.DataFrame,
            mktcap: pd.DataFrame | None) -> dict:
    """Pure lens computation: event frame + close panel -> results dict."""
    buys = ev[ev["txn_code"] == "P"].reset_index(drop=True)
    n_sells = int((ev["txn_code"] == "S").sum())
    td = pd.DatetimeIndex(close.index)
    buys = buys.assign(entry=sc.first_trading_on_or_after(td, buys["filing_date"]))
    if "bench2" not in buys:
        buys["bench2"] = "SPY"
    covered = buys["ticker"].isin(close.columns)
    coverage = float(covered.mean()) if len(buys) else 0.0
    buys = buys[covered & buys["entry"].notna()].reset_index(drop=True)

    results = {"n_buys": int(len(buys)), "n_sells": n_sells,
               "price_coverage": coverage, "slices": {}}
    for sid, fn in SLICES.items():
        skipped = sid == "I5" and (mktcap is None or mktcap.empty)
        mask = fn(buys, mktcap) if not skipped else pd.Series(False, index=buys.index)
        sub = buys[mask].reset_index(drop=True)
        collapsed_ev = sc.collapse_ticker_week(sub)
        abn = sc.event_abnormal(collapsed_ev, close, HORIZONS)
        raw_abn = sc.event_abnormal(sub, close, HORIZONS)
        a, b = sc.era_split(abn, ERA_SPLIT)
        baskets = {h: {k: v for k, v in sc.basket_sim(sub, close, h, COST_BPS).items()
                       if k in ("sharpe", "excess_return", "n_events")}
                   for h in JUDGED_HORIZONS}
        collapsed = sc.slice_stats(abn, HORIZONS, "abn")
        collapsed2 = sc.slice_stats(abn, HORIZONS, "abn2")
        results["slices"][sid] = {
            "n_raw": int(len(sub)),
            "raw": sc.slice_stats(raw_abn, HORIZONS, "abn"),
            "collapsed": collapsed, "collapsed_sector": collapsed2,
            "era_a": sc.slice_stats(a, HORIZONS, "abn"),
            "era_b": sc.slice_stats(b, HORIZONS, "abn"),
            "baskets": baskets,
            "verdict": _judge(sid, collapsed, collapsed2,
                              sc.slice_stats(a, HORIZONS, "abn"),
                              sc.slice_stats(b, HORIZONS, "abn"),
                              baskets, skipped),
        }
    return results


# ------------------------------------------------------------------ report
def _report_md(res: dict) -> str:
    lines = [f"# T4 Insider Study ({datetime.now():%Y-%m-%d %H:%M})", "",
             f"Buys: {res['n_buys']} · sells (reported, not judged): {res['n_sells']}"
             f" · price coverage: {res['price_coverage']*100:.1f}%", "",
             "Multiple-testing note: 6 slices x 3 judged horizons — a lone "
             "marginal pass (t barely 2) is a re-test candidate, NOT a ship "
             "candidate (spec §7.5).", ""]
    for sid, s in res["slices"].items():
        v = s["verdict"]
        head = "SKIPPED" if v.get("skipped") else ("PASS" if v["pass"] else "FAIL")
        lines += [f"## {sid} — **{head}**",
                  f"raw n={s['n_raw']} · collapsed n={v.get('n_collapsed', 0)}", "",
                  "| horizon | collapsed mean | t | vs sector t | basket excess |",
                  "|--:|--:|--:|--:|--:|"]
        for h in HORIZONS:
            c, c2 = s["collapsed"][h], s["collapsed_sector"][h]
            bk = s["baskets"].get(h, {})
            lines.append(
                f"| {h}d | {c['mean']*100:+.2f}% | {c['t']:+.2f} | {c2['t']:+.2f} | "
                f"{(bk.get('excess_return', float('nan')) or float('nan'))*100:+.1f}% |"
                .replace("nan%", "—").replace("+nan", "—"))
        lines.append("")
    return "\n".join(lines)


def run_study(db=panel.DEFAULT_DB) -> str:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ev = load_insider_events(db)
    if ev.empty:
        raise SystemExit("insider_trades is empty — run: "
                         "python -m src.dataset.build --source insider_form345 "
                         "then --source merge")
    ev = attach_bench2(ev, load_sectors(db))
    tickers = sorted(set(ev["ticker"])) + SECTOR_ETFS
    prices = panel.load_prices(db, tickers=tickers)
    close = panel.price_panel(prices, "close")

    # mktcap only for cluster-flagged tickers (bounds the API surface)
    buys = ev[ev["txn_code"] == "P"].reset_index(drop=True)
    flagged = buys[sl.i1_cluster(buys)]["ticker"].unique().tolist()
    import sqlite3
    con = sqlite3.connect(str(db))
    try:
        ciks = dict(con.execute(
            "SELECT DISTINCT ticker, issuer_cik FROM insider_trades"
            " WHERE issuer_cik IS NOT NULL").fetchall())
    finally:
        con.close()
    mktcap = fetch_mktcap(close, {t: ciks[t] for t in flagged if t in ciks})

    res = analyze(ev, close, mktcap)
    (OUT_DIR / "insider_study.json").write_text(
        json.dumps(res, indent=2, default=str))
    path = OUT_DIR / "insider_study.md"
    path.write_text(_report_md(res))
    log.info("wrote %s", path)
    return str(path)
```

- [ ] **Step 4: Add the CLI entry**

In `src/research/run.py` `main()`: make `--iter` optional and add `--study`:

```python
ap.add_argument("--iter", type=int, choices=[1, 2, 3])
ap.add_argument("--study", choices=["insiders"],
                help="sliced-event studies (T4 insiders)")
```

and after the existing dispatch:

```python
if args.study == "insiders":
    from src.research import insider_study
    print(insider_study.run_study(args.db))
    return
if args.iter is None:
    ap.error("one of --iter or --study is required")
```

(Place the `--study` dispatch BEFORE the `--iter` branches and convert the
`required=True` on `--iter` to the two-arg validation above. The in-flight
sell study will add `"sells"` to the same `choices` list — keep the diff
minimal so that rebase is trivial.)

- [ ] **Step 5: Run tests**

Run: `python -m pytest tests/test_insider_study.py tests/test_research.py -v`
Expected: all PASS (test_research.py guards the run.py edit didn't break `--iter`).

- [ ] **Step 6: Commit**

```bash
git add src/research/insider_study.py src/research/run.py tests/test_insider_study.py
git commit -m "feat(research): T4 insider study runner + --study insiders CLI"
```

---

### Task 7: Real-data end-to-end run + report

**Files:**
- Create (generated): `data/research/insider_study.md`, `data/research/insider_study.json`
- No source edits expected; fix-forward anything the real data breaks (with a test if it's a logic fix).

**Depends on:** Tasks 5 + 6. SERIAL — needs network + the real KB.

- [ ] **Step 1: Full test suite green first**

Run: `python -m pytest -q`
Expected: all PASS.

- [ ] **Step 2: Pull the SEC quarters (~20 ZIPs, biggest are ~15–40MB)**

Run: `python -m src.dataset.build --source insider_form345`
Expected: staging parquet written; log line like `insider_trades <- ... (N rows)` with N in the hundreds of thousands (open-market P/S rows across 5 years). If the newest quarter 404s that's fine (not posted yet). If EVERY quarter fails, verify the ZIP URL pattern by opening the data-sets page in a browser and adjust `ZIP_URL` (one-line fix + note in commit).

- [ ] **Step 3: Merge into the KB**

Run: `python -m src.dataset.build --source merge`
Expected: `merge: insider_trades <- ...` summary; then sanity-check:

```bash
python3 -c "
import sqlite3
con = sqlite3.connect('file:data/reference.sqlite?mode=ro', uri=True)
print(con.execute('SELECT txn_code, count(*), min(txn_date), max(txn_date) FROM insider_trades GROUP BY txn_code').fetchall())"
```
Expected: P and S rows spanning ~2021-07 → recent.

- [ ] **Step 4: Price top-up for sector ETFs + missing insider tickers**

Run: `python -m src.dataset.build --source prices` (respects the per-run cap; repeat or shard if the log says it hit the ceiling), then `--source merge` again.
Expected: XLK…XLC present in `security_prices`. Note: full coverage of every insider ticker may take multiple throttled runs — the study reports its own price-coverage %; ≥60% coverage is enough for a first read.

- [ ] **Step 5: Run the study**

Run: `python -m src.research.run --study insiders`
Expected: prints the path to `data/research/insider_study.md`. Read the report; verify n's are plausible (I0 collapsed n in the thousands, I1 smaller, I5 skipped-or-populated depending on companyfacts reachability).

- [ ] **Step 6: Commit the report**

```bash
git add data/research/insider_study.md data/research/insider_study.json
git commit -m "feat(research): T4 insider study first run on 2021q3+ SEC data"
```

- [ ] **Step 7: Relay the verdicts**

Summarize per-slice PASS/FAIL (+ the pre-registered criteria each failed on) back to the user. NO config/scorer changes regardless of outcome — that's a separate decision gated on forward-eval (spec §10).

---

## Plan Self-Review (done at write time)

- **Spec coverage:** §4 data plan → Tasks 1/2/5/7; §5 slices → Task 4; §6 lenses → Task 3/6; §7 criteria → Task 6 constants + `_judge`; §8 layout → file map matches (plus `insider_slices.py`/`study_common.py` split for parallel-agent isolation — spec's "shared-first" note); §9 tests → Tasks 1–6 test steps; §10 out-of-scope → Task 7 step 7.
- **Known deviation:** spec §8 names only `insider_study.py`; this plan splits out `study_common.py` + `insider_slices.py` so Wave-1 agents never touch the same file. Spec's shared-first intent is preserved (sell study adopts `study_common`).
- **Type consistency:** event-frame columns identical across Tasks 2/4/6 (`INSIDER_COLS` staging names == KB columns == `load_insider_events` SELECT); `slice_stats` dict keys (`n/mean/t`) consumed by `_judge`/`_report_md`.
- **External-format risk:** SEC TSV column names are defensively resolved (`_col`); if a vintage renames a column, `form345_to_frame` drops to empty and Task 7 step 2's row-count check catches it loudly.
```
