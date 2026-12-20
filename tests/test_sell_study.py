"""Sell-side edge study tests: no network, no DB (synthetic fixtures)."""
import numpy as np
import pandas as pd

from src.research import data_sources, sell_study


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


def test_merge_events_normalizes_date_dtypes():
    # KB-sourced frames (real data) carry txn_date/report_date as plain
    # strings, not datetime64 like the synthetic fixtures elsewhere in this
    # file. merge_events must coerce both columns so downstream datetime
    # arithmetic (slice_cluster) and .dt accessors (collapse_ticker_week)
    # don't blow up on dtype=object.
    kb = pd.DataFrame([{
        "bioguide_id": "P000197", "ticker": "AAPL", "txn_type": "sell",
        "txn_date": "2025-08-01", "report_date": "2025-08-20",
        "value": -8000.0, "amount_mid": 8000.0, "disclosure_lag_days": 19,
    }])
    sw = pd.DataFrame([
        {   # unique SW-era row, name bridged to bioguide
            "member_name": "Thomas R. Carper", "ticker": "MSFT", "txn_type": "sell",
            "txn_date": pd.Timestamp("2022-04-01"), "report_date": pd.Timestamp("2022-04-10"),
            "value": -30000.0, "amount_mid": 30000.0, "disclosure_lag_days": 9,
        },
    ])
    bridge = {"Thomas R. Carper": "C000174"}
    ev = sell_study.merge_events(kb, sw, bridge)
    assert pd.api.types.is_datetime64_any_dtype(ev["txn_date"])
    assert pd.api.types.is_datetime64_any_dtype(ev["report_date"])


def test_merge_events_keeps_distinct_members_same_bucket():
    # Two different members, same ticker/date/type/amount bucket: both real,
    # neither should be dropped just because the disclosure amount bucket
    # (a standard range) happens to coincide.
    kb = pd.DataFrame([{
        "bioguide_id": "P000197", "ticker": "AAPL", "txn_type": "sell",
        "txn_date": pd.Timestamp("2025-08-01"), "report_date": pd.Timestamp("2025-08-20"),
        "value": -8000.0, "amount_mid": 8000.0, "disclosure_lag_days": 19,
    }])
    sw = pd.DataFrame([{
        "member_name": "Thomas R. Carper", "ticker": "AAPL", "txn_type": "sell",
        "txn_date": pd.Timestamp("2025-08-01"), "report_date": pd.Timestamp("2025-08-20"),
        "value": -8000.0, "amount_mid": 8000.0, "disclosure_lag_days": 19,
    }])
    bridge = {"Thomas R. Carper": "C000174"}
    ev = sell_study.merge_events(kb, sw, bridge)
    assert len(ev) == 2
    assert set(ev["bioguide_id"]) == {"P000197", "C000174"}


def test_merge_events_nan_amounts_not_cross_member_merged():
    # Two different members, unknown amount (NaN), same ticker/date/type,
    # empty bridge: must not collapse into one row just because both amounts
    # are unknown.
    kb = pd.DataFrame(columns=sell_study.EVENT_COLS)
    sw = pd.DataFrame([
        {
            "member_name": "Hon. Nancy Pelosi", "ticker": "AAPL", "txn_type": "sell",
            "txn_date": pd.Timestamp("2022-03-01"), "report_date": pd.Timestamp("2022-03-20"),
            "value": np.nan, "amount_mid": None, "disclosure_lag_days": 19,
        },
        {
            "member_name": "Thomas R. Carper", "ticker": "AAPL", "txn_type": "sell",
            "txn_date": pd.Timestamp("2022-03-01"), "report_date": pd.Timestamp("2022-03-20"),
            "value": np.nan, "amount_mid": None, "disclosure_lag_days": 19,
        },
    ])
    ev = sell_study.merge_events(kb, sw, {})
    assert len(ev) == 2
    assert set(ev["member_name"]) == {"Hon. Nancy Pelosi", "Thomas R. Carper"}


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


def test_event_abn_nan_value_no_fabricated_abn():
    # merge_events can emit value=NaN when amount_mid is missing; NaN must
    # not be treated as truthy (which would fabricate a "sell" abn).
    close = _close_panel(aaa_break=40)
    row = _sell("AAA", close.index[40])
    row["value"] = float("nan")
    ev = pd.DataFrame([row])
    out = sell_study.event_abn(ev, close, horizon=20)
    assert pd.isna(out.loc[0, "abn"])
    assert out.loc[0, "entry_date"] == close.index[40]


def test_event_abn_known_by_nat_past_panel_end():
    close = _close_panel()
    # Reported 5 rows from panel end; +20 horizon runs off the end of the
    # panel, so known_by is unavailable and abn can't be computed either.
    ev = pd.DataFrame([_sell("AAA", close.index[-5])])
    out = sell_study.event_abn(ev, close, horizon=20)
    assert out.loc[0, "entry_date"] == close.index[-5]
    assert pd.isna(out.loc[0, "known_by"])
    assert pd.isna(out.loc[0, "abn"])


def test_event_abn_ticker_missing_from_panel():
    close = _close_panel()
    ev = pd.DataFrame([_sell("ZZZ", close.index[40])])
    out = sell_study.event_abn(ev, close, horizon=20)
    assert out.loc[0, "entry_date"] == close.index[40]
    assert pd.isna(out.loc[0, "abn"])


def test_event_abn_entry_snaps_forward_from_weekend():
    close = _close_panel()
    friday = close.index[40]
    assert friday.day_name() == "Friday"
    saturday = friday + pd.Timedelta(days=1)          # genuine non-trading day
    ev = pd.DataFrame([_sell("AAA", saturday)])
    out = sell_study.event_abn(ev, close, horizon=20)
    assert out.loc[0, "entry_date"] == close.index[41]  # snaps to next trading day


def test_event_abn_empty_frame():
    close = _close_panel()
    out = sell_study.event_abn(pd.DataFrame(columns=sell_study.EVENT_COLS), close)
    assert out.empty
    assert {"entry_date", "abn", "known_by"} <= set(out.columns)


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


def test_judge_nan_era_mean_fails_criterion_3():
    # NaN era means must fail criterion 3, not sneak past as PASS.
    era_nan = {"n": 60, "mean_abn_20": float("nan")}
    sims = {20: {"total_return": 0.04}, 60: {"total_return": 0.0}}
    out = sell_study.judge(_overall(), era_nan, era_nan, sims, 100)
    assert out["verdict"] == "FAIL"


def test_judge_nan_basket_return_fails_criterion_4():
    # NaN basket total_return must fail criterion 4, not sneak past as PASS.
    era_ok = {"n": 60, "mean_abn_20": 0.005}
    sims = {20: {"total_return": float("nan")}, 60: {"total_return": float("nan")}}
    out = sell_study.judge(_overall(), era_ok, era_ok, sims, 100)
    assert out["verdict"] == "FAIL"
