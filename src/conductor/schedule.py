"""Pure day planner for the conductor daemon.

Turns (job-duration history, the autopull due-set, the market calendar) into a
Timeline of Slots for one calendar day. No I/O, no clock: the daemon supplies
`durations` (Store.job_durations) and `due_jobs` (autopull.due_jobs) and reads
the result.

Trading day: pre-market collection starts at open - T, where
    T = factor * sum(EMA duration of each due job + merge) + pad
clamped to no earlier than `premarket_earliest_local`; then the trading cycle
(open + N min), intraday risk checks every M min until the close, and a
post-close snapshot. The due-set changes daily, so T does too — that is the
"variable start time" the operator asked for.
Weekend: heavy loaders forced on `heavy_day` (Sat), merge + scores +
forward-eval on `eval_day` (Sun). Weekday holiday: collection only.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from src.agent.market_calendar import is_trading_day, market_close_et, market_open_et

MERGE_JOB = "merge"
DAY_NAMES = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


@dataclass(frozen=True)
class Slot:
    at: datetime                 # timezone-aware
    job: str
    args: dict = field(default_factory=dict, compare=False, hash=False)


@dataclass
class Timeline:
    day: date
    kind: str                    # trading | holiday | weekend
    t_seconds: float             # pre-market lead actually used (0 off-days)
    premarket_start: datetime | None
    slots: list[Slot]


def ema(samples: list[float], alpha: float = 0.3) -> float | None:
    """EMA over `samples` given NEWEST FIRST; walks oldest -> newest so the most
    recent observation carries the most weight. None when there is no history."""
    if not samples:
        return None
    val = float(samples[-1])
    for s in reversed(samples[:-1]):
        val = alpha * float(s) + (1 - alpha) * val
    return val


def estimate_t(durations: dict[str, list[float]], jobs: list[str], factor: float,
               pad_s: float, fallback_s: float) -> float:
    """Seconds of pre-market lead. Jobs run serially in autopull, so their EMAs
    are summed; a job with no history costs `fallback_s` (the observed heavy
    night) so an unknown never under-books the morning."""
    total = 0.0
    for j in jobs:
        e = ema(durations.get(j) or [])
        total += fallback_s if e is None else e
    return factor * total + pad_s


def _local_dt(day: date, hhmm: str, tz: str) -> datetime:
    h, m = (int(x) for x in str(hhmm).split(":"))
    return datetime.combine(day, time(h, m), tzinfo=ZoneInfo(tz))


def research_slots(day: date, rcfg: dict | None, tz: str) -> list[Slot]:
    """`study_cycle` every research.interval_min inside research.window_local
    (both ends local), any day of the week; empty when research is disabled."""
    rcfg = rcfg or {}
    if not rcfg.get("enabled", False):
        return []
    every = int(rcfg.get("interval_min", 15))
    window = rcfg.get("window_local") or ["06:00", "20:00"]
    start, end = _local_dt(day, window[0], tz), _local_dt(day, window[1], tz)
    out: list[Slot] = []
    at = start
    while at < end:
        out.append(Slot(at, "study_cycle"))
        at += timedelta(minutes=every)
    return out


def plan_day(day: date, durations: dict[str, list[float]], due_jobs: list[str],
             ccfg: dict, rcfg: dict | None = None) -> Timeline:
    ccfg = ccfg or {}
    tz = str(ccfg.get("local_tz", "America/Los_Angeles"))
    wk = ccfg.get("weekend") or {}
    heavy_day = DAY_NAMES.get(str(wk.get("heavy_day", "sat")).lower(), 5)
    eval_day = DAY_NAMES.get(str(wk.get("eval_day", "sun")).lower(), 6)

    if day.weekday() >= 5:
        at = _local_dt(day, wk.get("start_local", "06:00"), tz)
        slots: list[Slot] = []
        if day.weekday() == heavy_day:
            slots.append(Slot(at, "weekend_heavy",
                              {"force": list(wk.get("heavy_loaders") or [])}))
        if day.weekday() == eval_day:
            slots.append(Slot(at, "weekend_eval"))
        slots += research_slots(day, rcfg, tz)
        slots.sort(key=lambda s: s.at)
        return Timeline(day, "weekend", 0.0, None, slots)

    if not is_trading_day(day):
        at = _local_dt(day, ccfg.get("holiday_collect_local", "06:00"), tz)
        slots = [Slot(at, "holiday_collect", {"due": list(due_jobs)})] + research_slots(day, rcfg, tz)
        slots.sort(key=lambda s: s.at)
        return Timeline(day, "holiday", 0.0, None, slots)

    open_et, close_et = market_open_et(day), market_close_et(day)
    t_s = estimate_t(durations, list(due_jobs) + [MERGE_JOB],
                     float(ccfg.get("premarket_safety_factor", 1.3)),
                     float(ccfg.get("premarket_pad_min", 10)) * 60.0,
                     float(ccfg.get("fallback_duration_s", 3420)))
    start = open_et - timedelta(seconds=t_s)
    earliest = _local_dt(day, ccfg.get("premarket_earliest_local", "03:00"), tz)
    if start < earliest:
        start = earliest
        t_s = (open_et - start).total_seconds()

    slots = [Slot(start, "premarket_collect", {"due": list(due_jobs)})]
    slots.append(Slot(open_et + timedelta(minutes=int(ccfg.get("cycle_after_open_min", 5))),
                      "trading_cycle"))
    every = int(ccfg.get("risk_check_interval_min", 15))
    at = open_et + timedelta(minutes=every)
    while at < close_et:
        slots.append(Slot(at, "risk_check"))
        at += timedelta(minutes=every)
    slots.append(Slot(close_et + timedelta(minutes=int(ccfg.get("post_close_min", 15))),
                      "post_close_snapshot"))
    slots += research_slots(day, rcfg, tz)
    slots.sort(key=lambda s: s.at)
    return Timeline(day, "trading", t_s, start, slots)
