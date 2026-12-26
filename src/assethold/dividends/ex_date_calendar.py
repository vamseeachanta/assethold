"""Combine yfinance ex-dates with estimates from a regular dividend history."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from math import isfinite
from pathlib import Path
from time import time
from typing import Literal
from urllib.parse import quote

import pandas as pd
import yfinance as yf

from assethold.dividend_forecast import infer_cadence
from assethold.portfolio.allocation import YAHOO_TICKER_MAP


@dataclass(frozen=True)
class ExDateEvent:
    symbol: str
    ex_date: date
    amount_per_share: float | None
    source: Literal["historical", "calendar", "estimated"]


def _observations(symbol: str) -> tuple[list[tuple[date, float]], date | None]:
    """Cache raw observations for 24 hours, never holdings or computed forecasts."""
    path = Path("data/cache/dividends") / f"{quote(symbol, safe='')}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if 0 <= time() - data["fetched"] < 86400:
            history = [(date.fromisoformat(d), float(v)) for d, v in data["history"]]
            announced = data["announced"]
            return history, date.fromisoformat(announced) if announced else None
    except (OSError, ValueError, TypeError, KeyError):
        pass

    try:
        ticker = yf.Ticker(YAHOO_TICKER_MAP.get(symbol, symbol))
    except Exception:
        return [], None
    try:
        history = sorted(
            (stamp.date(), float(value))
            for stamp, value in ticker.dividends.items()
            if isfinite(value) and value > 0
        )
    except Exception:
        history = []
    try:
        raw = ticker.calendar.get("Ex-Dividend Date")
        announced = (
            pd.Timestamp(raw).date()
            if isinstance(raw, date) and pd.notna(raw)
            else None
        )
    except Exception:
        announced = None

    if history or announced:
        data = {"fetched": time(), "history": history, "announced": announced}
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, default=str), encoding="utf-8")
        except OSError:
            pass  # A read-only cache must not prevent a report.
    return history, announced


def _events(symbol: str, today: date, end: date) -> list[ExDateEvent]:
    history, announced = _observations(symbol)
    history = [(d, v) for d, v in history if d <= today]
    events = [ExDateEvent(symbol, d, v, "historical") for d, v in history]
    amount = history[-1][1] if history else None
    if announced and announced > today:
        if announced > end:
            return events
        events.append(ExDateEvent(symbol, announced, amount, "calendar"))

    dates = sorted({d for d, _ in history})
    if len(dates) < 2:
        return events
    frequency = infer_cadence(dates).periods_per_year
    if not frequency:
        return events

    # Anchor to the announced date when available. Calendar months avoid
    # drifting into an extra annual payment for regular monthly payers.
    # The calendar can roll past an ex-date before history records it.
    anchor = max(dates[-1], announced) if announced else dates[-1]
    months = 12 // frequency
    step = months
    while True:
        projected = (pd.Timestamp(anchor) + pd.DateOffset(months=step)).date()
        if projected <= today or projected > end:
            break  # No extrapolation past a missed payment.
        events.append(ExDateEvent(symbol, projected, amount, "estimated"))
        step += months
    return events


def fetch_ex_dates(
    symbols: list[str], lookahead_days: int = 180, *, as_of: date | None = None
) -> dict[str, list[ExDateEvent]]:
    """Return history and future events. Future amounts use the latest payout."""
    today = as_of or date.today()
    end = today + timedelta(days=lookahead_days)
    return {symbol: _events(symbol, today, end) for symbol in symbols}
