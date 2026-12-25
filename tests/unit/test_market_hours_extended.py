"""ABOUTME: Unit tests for extended-hours and bell-buffer options of utils.market_hours (#20).
ABOUTME: Extended windows follow the pandas_market_calendars NYSE calendar: pre 04:00, post 20:00 ET."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from assethold.utils.market_hours import is_market_open, next_close, next_open

ET = ZoneInfo("America/New_York")


def _et(year, month, day, hour=12, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=ET)


# Tue 21 Apr 2026 is a regular NYSE session day.
def test_pre_market_open_only_in_extended_mode():
    assert is_market_open(_et(2026, 4, 21, 8, 0)) is False
    assert is_market_open(_et(2026, 4, 21, 8, 0), include_extended=True) is True


def test_after_hours_open_only_in_extended_mode():
    assert is_market_open(_et(2026, 4, 21, 17, 0)) is False
    assert is_market_open(_et(2026, 4, 21, 17, 0), include_extended=True) is True


def test_extended_window_bounds():
    assert is_market_open(_et(2026, 4, 21, 3, 59), include_extended=True) is False
    assert is_market_open(_et(2026, 4, 21, 4, 0), include_extended=True) is True
    assert is_market_open(_et(2026, 4, 21, 19, 59), include_extended=True) is True
    assert is_market_open(_et(2026, 4, 21, 20, 0), include_extended=True) is False


def test_holiday_closed_in_extended_mode():
    """Fri 25 Dec 2026 is a full NYSE closure."""
    assert is_market_open(_et(2026, 12, 25, 10, 0), include_extended=True) is False


def test_bell_buffer_widens_regular_session_each_side():
    assert is_market_open(_et(2026, 4, 21, 9, 25)) is False
    assert is_market_open(_et(2026, 4, 21, 9, 25), bell_buffer_minutes=15) is True
    assert is_market_open(_et(2026, 4, 21, 9, 14), bell_buffer_minutes=15) is False
    assert is_market_open(_et(2026, 4, 21, 16, 10), bell_buffer_minutes=15) is True
    assert is_market_open(_et(2026, 4, 21, 16, 15), bell_buffer_minutes=15) is False


def test_negative_bell_buffer_is_refused():
    with pytest.raises(ValueError, match="bell_buffer_minutes"):
        is_market_open(_et(2026, 4, 21, 10, 0), bell_buffer_minutes=-1)


def test_next_open_and_close_in_extended_mode():
    assert next_open(_et(2026, 4, 21, 3, 0), include_extended=True) == _et(2026, 4, 21, 4, 0)
    assert next_close(_et(2026, 4, 21, 17, 0), include_extended=True) == _et(2026, 4, 21, 20, 0)


def test_next_open_and_close_with_bell_buffer():
    assert next_open(_et(2026, 4, 21, 9, 0), bell_buffer_minutes=15) == _et(2026, 4, 21, 9, 15)
    assert next_close(_et(2026, 4, 21, 15, 0), bell_buffer_minutes=15) == _et(2026, 4, 21, 16, 15)


def test_defaults_unchanged():
    assert next_open(_et(2026, 4, 21, 3, 0)) == _et(2026, 4, 21, 9, 30)
    assert next_close(_et(2026, 4, 21, 15, 0)) == _et(2026, 4, 21, 16, 0)
