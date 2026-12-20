"""Minimal US-equity market-day calendar for the scheduled daily run.

The launchd job fires every weekday, but markets close on holidays; a run on a
closed day would snapshot stale prices and mark the paper book on no new data.
`is_trading_day` filters weekends + a static NYSE holiday list (full closures;
half-days still trade so they count). Pure + offline — no network, no deps.

Extend NYSE_HOLIDAYS yearly (or swap in `pandas_market_calendars` if a dep is
acceptable later). Unknown future years fall back to weekday-only, which is safe:
worst case is one stale-data run that the next valid day overwrites.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

# NYSE full-closure dates (YYYY-MM-DD). New Year, MLK, Presidents, Good Friday,
# Memorial, Juneteenth, Independence, Labor, Thanksgiving, Christmas (observed).
NYSE_HOLIDAYS = {
    # 2025
    "2025-01-01", "2025-01-20", "2025-02-17", "2025-04-18", "2025-05-26",
    "2025-06-19", "2025-07-04", "2025-09-01", "2025-11-27", "2025-12-25",
    # 2026
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25",
    "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
    # 2027
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31",
    "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
}


def is_trading_day(d: date | datetime | None = None) -> bool:
    """True if `d` (default today) is a US-equity trading day."""
    d = d or datetime.now()
    if isinstance(d, datetime):
        d = d.date()
    if d.weekday() >= 5:  # Sat/Sun
        return False
    return d.strftime("%Y-%m-%d") not in NYSE_HOLIDAYS


def is_market_hours(now: datetime | None = None) -> bool:
    """True during regular US equity hours: 9:30-16:00 America/New_York,
    Mon-Fri. Holiday handling is is_trading_day()'s job — callers combine both."""
    from zoneinfo import ZoneInfo
    et = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/New_York"))
    if et.weekday() >= 5:
        return False
    minutes = et.hour * 60 + et.minute
    return 9 * 60 + 30 <= minutes < 16 * 60


def market_open_et(d: date) -> datetime:
    """09:30 America/New_York on `d` (aware). Regular-session open."""
    from zoneinfo import ZoneInfo
    return datetime(d.year, d.month, d.day, 9, 30, tzinfo=ZoneInfo("America/New_York"))


def market_close_et(d: date) -> datetime:
    """16:00 America/New_York on `d` (aware). Regular-session close."""
    from zoneinfo import ZoneInfo
    return datetime(d.year, d.month, d.day, 16, 0, tzinfo=ZoneInfo("America/New_York"))
