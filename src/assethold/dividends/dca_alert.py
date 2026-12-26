"""Compare a scheduled purchase with the next ex-dividend date."""

from datetime import date

from assethold.dividends.ex_date_calendar import ExDateEvent


def dca_capture_alert(
    events: list[ExDateEvent], next_due: date, *, as_of: date | None = None
) -> ExDateEvent | None:
    """A purchase on the ex-date itself is already too late."""
    today = as_of or date.today()
    return min(
        (event for event in events if today < event.ex_date <= next_due),
        key=lambda event: event.ex_date,
        default=None,
    )
