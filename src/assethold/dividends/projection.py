"""Estimate gross dividend income by ex-date, holding share counts constant."""

from __future__ import annotations

from datetime import date

import pandas as pd

from assethold.dividends.ex_date_calendar import ExDateEvent
from assethold.portfolio.positions import Position


def growth_rate_yoy(
    events: dict[str, list[ExDateEvent]], *, as_of: date | None = None
) -> dict[str, float]:
    """Compare per-share dividends over the last two 12-month windows."""
    today = as_of or date.today()
    prior = (pd.Timestamp(today) - pd.DateOffset(years=1)).date()
    start = (pd.Timestamp(today) - pd.DateOffset(years=2)).date()
    rates = {}
    for symbol, rows in events.items():
        current = previous = 0.0
        for row in rows:
            if row.source != "historical" or row.amount_per_share is None:
                continue
            if prior < row.ex_date <= today:
                current += row.amount_per_share
            elif start < row.ex_date <= prior:
                previous += row.amount_per_share
        if previous:
            rates[symbol] = current / previous - 1
    return rates


def project_income(
    positions: dict[str, Position],
    events: dict[str, list[ExDateEvent]],
    horizon: str = "quarterly",
) -> pd.DataFrame:
    """Sum estimated payouts per symbol and calendar period for future events."""
    freq = {"monthly": "M", "quarterly": "Q", "annual": "Y"}[horizon]
    rows = [
        (
            symbol,
            str(pd.Period(event.ex_date, freq)),
            pos.shares * event.amount_per_share,
        )
        for symbol, pos in positions.items()
        if pos.shares > 0
        for event in events.get(symbol, [])
        if event.source != "historical" and event.amount_per_share is not None
    ]
    frame = pd.DataFrame(rows, columns=["symbol", "period", "income"])
    return frame.groupby(["period", "symbol"], as_index=False)["income"].sum()
