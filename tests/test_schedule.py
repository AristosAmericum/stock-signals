"""Pure day planner (src/conductor/schedule.py): T from duration history,
trading-day / weekend / holiday timelines. No I/O, no clock."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from src.conductor.schedule import Slot, Timeline, ema, estimate_t, plan_day

ET = ZoneInfo("America/New_York")
PT = ZoneInfo("America/Los_Angeles")
CFG = {
    "premarket_safety_factor": 1.3, "premarket_pad_min": 10,
    "premarket_earliest_local": "03:00", "local_tz": "America/Los_Angeles",
    "cycle_after_open_min": 5, "risk_check_interval_min": 15, "post_close_min": 15,
    "fallback_duration_s": 3420,
    "weekend": {"heavy_loaders": ["prices_full", "insider_form345"],
                "heavy_day": "sat", "eval_day": "sun", "start_local": "06:00"},
    "holiday_collect_local": "06:00",
}


def test_ema_newest_first():
    assert ema([]) is None
    assert ema([100.0]) == 100.0
    # samples are newest-first; the newest observation carries the most weight
    v = ema([100.0, 200.0], alpha=0.5)
    assert 100.0 < v < 200.0
    assert ema([100.0, 200.0], alpha=0.9) < ema([100.0, 200.0], alpha=0.1)


def test_estimate_t_sums_due_jobs_with_factor_and_pad():
    durs = {"trades": [60.0], "prices": [600.0, 500.0]}
    t = estimate_t(durs, ["trades", "prices", "merge"], factor=1.3, pad_s=600, fallback_s=3420)
    # merge has no history -> fallback; prices EMA sits between 500 and 600
    assert (60 + 500 + 3420) * 1.3 + 600 < t < (60 + 600 + 3420) * 1.3 + 600 + 1e-6
    assert estimate_t({}, [], factor=1.3, pad_s=600, fallback_s=3420) == 600


def test_trading_day_timeline():
    day = date(2026, 9, 8)  # Tuesday
    tl = plan_day(day, {"trades": [60.0], "merge": [120.0]}, ["trades"], CFG)
    assert isinstance(tl, Timeline) and tl.kind == "trading"
    jobs = [s.job for s in tl.slots]
    assert jobs[0] == "premarket_collect"
    assert "trading_cycle" in jobs and jobs[-1] == "post_close_snapshot"
    assert jobs.count("risk_check") == 25            # 09:45 .. 15:45 ET every 15 min
    open_et = datetime(2026, 9, 8, 9, 30, tzinfo=ET)
    assert tl.premarket_start < open_et
    assert abs((open_et - tl.premarket_start).total_seconds() - tl.t_seconds) < 1e-6
    assert tl.t_seconds == (60 + 120) * 1.3 + 600
    cyc = next(s for s in tl.slots if s.job == "trading_cycle")
    assert cyc.at == datetime(2026, 9, 8, 9, 35, tzinfo=ET)
    assert tl.slots[-1].at == datetime(2026, 9, 8, 16, 15, tzinfo=ET)
    assert tl.slots == sorted(tl.slots, key=lambda s: s.at)
    assert tl.slots[0].args == {"due": ["trades"]}
    assert all(s.at.tzinfo is not None for s in tl.slots)


def test_premarket_clamped_to_earliest_local():
    day = date(2026, 9, 8)
    tl = plan_day(day, {"prices": [8 * 3600.0]}, ["prices"], CFG)
    assert tl.premarket_start == datetime(2026, 9, 8, 3, 0, tzinfo=PT)
    open_et = datetime(2026, 9, 8, 9, 30, tzinfo=ET)
    assert tl.t_seconds == (open_et - tl.premarket_start).total_seconds()


def test_weekend_and_holiday():
    sat = plan_day(date(2026, 9, 5), {}, [], CFG)
    assert sat.kind == "weekend" and sat.premarket_start is None
    assert [s.job for s in sat.slots] == ["weekend_heavy"]
    assert sat.slots[0].args == {"force": ["prices_full", "insider_form345"]}
    assert sat.slots[0].at == datetime(2026, 9, 5, 6, 0, tzinfo=PT)
    sun = plan_day(date(2026, 9, 6), {}, [], CFG)
    assert [s.job for s in sun.slots] == ["weekend_eval"]
    labor = plan_day(date(2026, 9, 7), {}, ["trades"], CFG)   # NYSE holiday (Mon)
    assert labor.kind == "holiday"
    assert [s.job for s in labor.slots] == ["holiday_collect"]
    assert labor.slots[0].args == {"due": ["trades"]}
    assert labor.slots[0].at == datetime(2026, 9, 7, 6, 0, tzinfo=PT)


def test_slot_is_frozen_and_hashable():
    s = Slot(datetime(2026, 9, 8, 9, 35, tzinfo=ET), "trading_cycle")
    assert hash(s)
    assert s.args == {}
