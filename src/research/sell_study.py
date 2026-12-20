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


# ------------------------------------------------------------- event frame
EVENT_COLS = ["bioguide_id", "member_name", "ticker", "txn_type", "txn_date",
              "report_date", "value", "amount_mid", "disclosure_lag_days", "source"]


def merge_events(kb: pd.DataFrame, sw: pd.DataFrame, bridge: dict) -> pd.DataFrame:
    """KB + Stock Watcher trades, deduped on (bioguide/name-key, ticker,
    txn_date, txn_type, amount rounded to $1k), KB row preferred. SW names
    bridged to bioguide."""
    kb = kb.copy()
    kb["source"] = "kb"
    sw = sw.copy()
    if not sw.empty:
        sw["bioguide_id"] = sw["member_name"].map(bridge)
        sw["source"] = "sw"
    both = pd.concat([kb.reindex(columns=EVENT_COLS), sw.reindex(columns=EVENT_COLS)],
                     ignore_index=True)
    both["_amt"] = pd.to_numeric(both["amount_mid"], errors="coerce").round(-3)
    both["_mk"] = both["bioguide_id"].where(both["bioguide_id"].notna(), both["member_name"])
    both = both.drop_duplicates(subset=["_mk", "ticker", "txn_date", "txn_type", "_amt"],
                                keep="first")
    both = both.drop(columns=["_mk", "_amt"])
    for c in ("txn_date", "report_date"):
        both[c] = pd.to_datetime(both[c], errors="coerce")
    return both.dropna(subset=["ticker", "txn_date"]).reset_index(drop=True)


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
        if (entry in assets.index and tkr in assets.columns
                and pd.notna(e["value"]) and e["value"] != 0):
            ar, br = assets.loc[entry, tkr], bench.loc[entry]
            if pd.notna(ar) and pd.notna(br):
                sign = 1.0 if e["value"] > 0 else -1.0
                out.at[i, "abn"] = sign * (ar - br)
    return out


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
        em, lm = early.get(f"mean_abn_{h}"), late.get(f"mean_abn_{h}")
        if em is None or lm is None or not (em > 0) or not (lm > 0):
            reasons.append(f"criterion 3 @{h}d: direction not stable across eras")
            continue
        tr = (sims.get(h) or {}).get("total_return")
        if tr is None or not (tr > 0):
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

    committee_sectors = (load_config().external or {}).get("committee_sectors") or {}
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

    def fmt(v, pct=False):
        if v is None or (isinstance(v, float) and v != v):
            return "—"
        return f"{v*100:+.2f}%" if pct else f"{v:+.2f}"

    era_evaluable = (sw_status == "ok") and bool(
        (collapse_ticker_week(sells)["report_date"] < ERA_SPLIT).any())

    (OUT_DIR / "sell_study.json").write_text(
        json.dumps({"generated": datetime.now().isoformat(),
                    "stock_watcher": sw_status, "n_events": int(len(ev)),
                    "n_sells": int(len(sells)), "era_evaluable": era_evaluable,
                    "results": results},
                   indent=2, default=str))

    lines = [
        f"# Sell-Side Edge Study ({datetime.now():%Y-%m-%d %H:%M})", "",
        f"- Events: {len(ev)} ({len(sells)} sells); Stock Watcher: {sw_status}.",
        *(["- **NOTE: criterion 3 (era split) unevaluable on this window — PASS is",
           "  unreachable this run; FAIL verdicts reflect criteria 1-2 only.**"]
          if not era_evaluable else []),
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
