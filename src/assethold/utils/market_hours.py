"""ABOUTME: NYSE regular-session calendar wrapping pandas_market_calendars.
ABOUTME: Provides is_market_open / next_open / next_close with naive-as-UTC contract.

Optional keywords (#20): ``include_extended`` uses the pre-market and
after-hours window of the pandas_market_calendars ``NYSE`` calendar (pre
04:00, post 20:00 ET); ``bell_buffer_minutes`` widens the window in use by N
minutes on each side. The defaults keep the regular-session behaviour."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

import pandas as pd


_CALENDAR = None
_EXTENDED_CALENDAR = None


def _get_calendar() -> Any:
    """Lazy-load the NYSE calendar singleton."""
    global _CALENDAR
    if _CALENDAR is None:
        import pandas_market_calendars as mcal
        _CALENDAR = mcal.get_calendar("XNYS")
    return _CALENDAR


def _get_extended_calendar() -> Any:
    """Lazy-load the NYSE calendar that carries 'pre' and 'post' market times.

    The XNYS calendar of the regular session has no pre/post times, so the
    extended window uses pandas_market_calendars' own NYSE calendar.
    """
    global _EXTENDED_CALENDAR
    if _EXTENDED_CALENDAR is None:
        import pandas_market_calendars as mcal
        _EXTENDED_CALENDAR = mcal.get_calendar("NYSE")
    return _EXTENDED_CALENDAR


def _window(
    start_date: Any, end_date: Any, include_extended: bool, bell_buffer_minutes: int
) -> pd.DataFrame:
    """Schedule with 'open' and 'close' columns for the chosen window, buffer applied."""
    if isinstance(bell_buffer_minutes, bool) or not isinstance(bell_buffer_minutes, int):
        raise ValueError(f"bell_buffer_minutes must be an int, got {bell_buffer_minutes!r}")
    if bell_buffer_minutes < 0:
        raise ValueError(f"bell_buffer_minutes must be >= 0, got {bell_buffer_minutes}")
    if include_extended:
        schedule = _get_extended_calendar().schedule(
            start_date=start_date, end_date=end_date, start="pre", end="post")
        columns = {"pre": "open", "post": "close"}
    else:
        schedule = _get_calendar().schedule(start_date=start_date, end_date=end_date)
        columns = {"market_open": "open", "market_close": "close"}
    window = schedule[list(columns)].rename(columns=columns)
    buffer = pd.Timedelta(minutes=bell_buffer_minutes)
    window["open"] = window["open"] - buffer
    window["close"] = window["close"] + buffer
    return window


def _normalize(ts: Optional[datetime]) -> pd.Timestamp:
    """Return a TZ-aware ET pd.Timestamp.

    Naive ts is treated as UTC. None becomes 'now in UTC'.
    """
    if ts is None:
        ts = datetime.now(timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return pd.Timestamp(ts).tz_convert("America/New_York")


def is_market_open(
    ts: Optional[datetime] = None,
    include_extended: bool = False,
    bell_buffer_minutes: int = 0,
) -> bool:
    """Return True iff NYSE regular session is open at `ts`.

    Regular session = 9:30am–16:00 ET, weekdays, excluding NYSE holidays.
    Half-day closes are honored via the calendar's per-day schedule
    (e.g. Black Friday and Christmas Eve typically close at 13:00 ET).

    Parameters
    ----------
    ts : datetime, optional
        Timestamp to check. May be timezone-aware (any zone) or naive.
        If naive, interpreted as UTC. If None, uses datetime.now(timezone.utc).
    include_extended : bool, default False
        If True, check the pre-market to after-hours window (04:00-20:00 ET
        on a regular day) instead of the regular session.
    bell_buffer_minutes : int, default 0
        Minutes added before the open and after the close of the window in
        use. Must be a non-negative int.

    Returns
    -------
    bool
    """
    et = _normalize(ts)
    schedule = _window(et.date(), et.date(), include_extended, bell_buffer_minutes)
    if schedule.empty:
        return False
    open_ts = schedule.iloc[0]["open"]
    close_ts = schedule.iloc[0]["close"]
    return bool(open_ts <= et < close_ts)


def _next_event(
    ts: Optional[datetime],
    column: str,
    label: str,
    include_extended: bool = False,
    bell_buffer_minutes: int = 0,
) -> datetime:
    """Return the next `column` ('market_open' or 'market_close') strictly after ts.

    Shared body of next_open and next_close. 14-day forward search; raises
    ValueError (with the human-readable `label`) if no matching event is found.
    The `label` argument preserves original error text byte-identical across
    the two public wrappers.
    """
    if column not in ("market_open", "market_close"):
        raise ValueError(
            f"Invalid column {column!r}; expected 'market_open' or 'market_close'"
        )
    et = _normalize(ts)
    schedule = _window(et.date(), (et + pd.Timedelta(days=14)).date(), include_extended, bell_buffer_minutes)
    key = "open" if column == "market_open" else "close"
    for _, row in schedule.iterrows():
        if row[key] > et:
            boundary: datetime = row[key].tz_convert("America/New_York").to_pydatetime()
            return boundary
    raise ValueError(f"No NYSE {label} found within 14 days of {ts}")


def next_open(
    ts: Optional[datetime] = None,
    include_extended: bool = False,
    bell_buffer_minutes: int = 0,
) -> datetime:
    """Return the next NYSE regular-session opening strictly after `ts`.

    Returns a TZ-aware datetime in America/New_York. Searches up to 14 days
    forward; raises ValueError if no opening is found in that window.
    ``include_extended`` returns the next pre-market opening (04:00 ET);
    ``bell_buffer_minutes`` moves the opening earlier by that many minutes.
    """
    return _next_event(ts, "market_open", "market open", include_extended, bell_buffer_minutes)


def next_close(
    ts: Optional[datetime] = None,
    include_extended: bool = False,
    bell_buffer_minutes: int = 0,
) -> datetime:
    """Return the next NYSE regular-session close strictly after `ts`.

    Returns a TZ-aware datetime in America/New_York. Searches up to 14 days
    forward; raises ValueError if no close is found in that window.
    ``include_extended`` returns the next after-hours close (20:00 ET);
    ``bell_buffer_minutes`` moves the close later by that many minutes.
    """
    return _next_event(ts, "market_close", "market close", include_extended, bell_buffer_minutes)
