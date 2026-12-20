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
    n_buys_raw = int(len(buys))          # raw KB count, before price coverage filter
    n_sells = int((ev["txn_code"] == "S").sum())
    td = pd.DatetimeIndex(close.index)
    buys = buys.assign(entry=sc.first_trading_on_or_after(td, buys["filing_date"]))
    if "bench2" not in buys:
        buys["bench2"] = "SPY"
    covered = buys["ticker"].isin(close.columns)
    coverage = float(covered.mean()) if len(buys) else 0.0
    buys = buys[covered & buys["entry"].notna()].reset_index(drop=True)

    results = {"n_buys": int(len(buys)), "n_buys_raw": n_buys_raw, "n_sells": n_sells,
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
def _is_nan(x) -> bool:
    return x is None or (isinstance(x, float) and x != x)


def _fmt(x, decimals: int, pct: bool = True) -> str:
    """Format a stat cell, or `—` for NaN/None — computed BEFORE string
    interpolation so no "nan" substring ever lands in the row (the prior
    .replace("nan%", "—").replace("+nan", "—") chain left a stray "+—" behind
    because the first replace already consumed the "nan%" the second was
    looking for)."""
    if _is_nan(x):
        return "—"
    val = x * 100 if pct else x
    return f"{val:+.{decimals}f}{'%' if pct else ''}"


READ_FIRST = """## Read this first — known inflation channels (pre-registered criteria unchanged)

The pass/fail criteria below (`PASS_T`, `JUDGED_HORIZONS`, `MIN_N`, `ERA_SPLIT`,
`MIN_ERA_N`, `COST_BPS`, `SECTOR_T`) are pre-registered and unchanged. The
known channels below can each inflate the reported abnormal returns by an
unquantified amount, so every verdict is **"PASS under pre-registered
criteria, pending survivorship-robust re-test"** rather than a standalone
claim of edge:

- **Survivorship.** The price panel is survivor-only — every ticker's history
  in `security_prices` ends at present, so delisted/acquired names are
  under-represented. Buy-event price coverage rises from 59.4% (2021) to
  91.2% (2026); the uncovered ~27% skews toward delistings, which mechanically
  inflates mean abnormal returns by an unquantified positive amount.
- **t-stat independence.** Ticker-week collapse removes same-week duplicate
  filings only. Overlapping 20d/60d/125d/250d windows and cross-sectional
  correlation across concurrent events are NOT accounted for, so the naive
  t-statistics reported here are overstated relative to a clustered-SE
  estimate. A clustered-SE re-test is deferred to a follow-up study (T4b).
- **Entry timing.** Entry is the first trading day on/after `filing_date`.
  Form 4s filed after market close make that same-day close untradeable in
  practice; a next-day-entry re-test is deferred to T4b (pre-registered
  separately).
- **Prices.** Splits are adjusted; dividends are NOT (the SPY benchmark leg
  is understated by roughly 1.3%/yr, a small positive tilt toward passing).
  This run's corrupt-bar filter nullifies zero closes and >50x day-over-day
  jumps on sub-$1 closes (see `panel.load_prices`), but does not adjust for
  dividends.
- **125d/250d rows** should be read with extra suspicion — the long windows
  give more room for residual data artifacts (delistings, corporate actions,
  stale/corrupt bars) to accumulate before being caught.
"""


def _report_md(res: dict) -> str:
    n_buys_raw = res.get("n_buys_raw", res["n_buys"])
    lines = [f"# T4 Insider Study ({datetime.now():%Y-%m-%d %H:%M})", "",
             f"Buys in KB (raw): {n_buys_raw} · covered buys (analysis set, "
             f"post price-coverage filter): {res['n_buys']}"
             f" ({res['price_coverage']*100:.1f}% coverage)"
             f" · sells in KB (raw, reported not judged): {res['n_sells']}", "",
             READ_FIRST,
             "Multiple-testing note: 6 slices x 3 judged horizons (5 horizons "
             "reported per slice) ~= 18 judged looks across the study — a lone "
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
                f"| {h}d | {_fmt(c['mean'], 2)} | {_fmt(c['t'], 2, pct=False)} | "
                f"{_fmt(c2['t'], 2, pct=False)} | "
                f"{_fmt(bk.get('excess_return'), 1)} |")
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
