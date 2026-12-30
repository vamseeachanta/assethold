"""Covered call analyser: option chain ingestion and premium yield calculator.

Ingests option chains via yfinance, calculates key covered-call metrics for
each strike, filters by user criteria, and returns a ranked DataFrame.

Public API
----------
calculate_premium_yield_annual  -- annualised premium / current_price
calculate_downside_protection   -- absolute premium / current_price
calculate_break_even            -- current_price - premium
calculate_if_called_return_annual -- annualised (strike - price + premium) / price
filter_option_chain             -- apply DTE / premium / delta filters
build_covered_call_table        -- build per-strike metrics DataFrame
analyse_covered_calls           -- top-level entry: holdings → ranked table
"""

# Standard library
import logging
from datetime import date
from decimal import Decimal
from math import isfinite, nan
from typing import Any, Dict, List, Optional

# Third-party
import pandas as pd
import yfinance as yf

# Local
from assethold.returns import amount

logger = logging.getLogger(__name__)

_DAYS_PER_YEAR: float = 365.0


# ---------------------------------------------------------------------------
# Core scalar calculators
# ---------------------------------------------------------------------------

def calculate_premium_yield_annual(
    premium: float,
    current_price: float,
    days_to_expiry: int,
) -> float:
    """Return annualised premium yield as a decimal.

    Formula: (premium / current_price) * (365 / days_to_expiry)

    Raises
    ------
    ValueError
        When days_to_expiry is zero.
    ZeroDivisionError
        When current_price is zero.
    """
    if days_to_expiry == 0:
        raise ValueError("days_to_expiry must be non-zero")
    return (premium / current_price) * (_DAYS_PER_YEAR / days_to_expiry)


def calculate_downside_protection(
    premium: float,
    current_price: float,
) -> float:
    """Return absolute downside protection as a decimal fraction.

    Formula: premium / current_price

    Raises
    ------
    ZeroDivisionError
        When current_price is zero.
    ValueError
        When current_price is zero (explicit guard).
    """
    if current_price == 0:
        raise ValueError("current_price must be non-zero")
    return premium / current_price


def calculate_break_even(current_price: float, premium: float) -> float:
    """Return break-even price after receiving the premium.

    Formula: current_price - premium
    """
    return float(current_price - premium)


def calculate_if_called_return_annual(
    strike: float,
    current_price: float,
    premium: float,
    days_to_expiry: int,
) -> float:
    """Return annualised if-called return as a decimal.

    Formula: ((strike - current_price + premium) / current_price)
              * (365 / days_to_expiry)

    Raises
    ------
    ValueError
        When days_to_expiry is zero.
    """
    if days_to_expiry == 0:
        raise ValueError("days_to_expiry must be non-zero")
    raw = (strike - current_price + premium) / current_price
    return raw * (_DAYS_PER_YEAR / days_to_expiry)


# ---------------------------------------------------------------------------
# Filter helper
# ---------------------------------------------------------------------------

def has_shares(shares: Any) -> bool:
    """Require a positive holding before screening per-share quotes."""
    try:
        count = float(shares)
        return isfinite(count) and count > 0
    except (ValueError, TypeError):
        return False


def _cell(value: Any) -> float:
    """Read one quote: a finite real number, or numeric text; NaN otherwise."""
    if isinstance(value, str):
        value = pd.to_numeric(value.strip(), errors="coerce")
    try:
        return amount(value, "quote")
    except ValueError:
        return nan


def _numeric(calls: pd.DataFrame, column: str) -> pd.Series:
    """Return *column* as finite floats; refused or missing entries are NaN.

    Booleans, complex, datetime and timedelta values, masked entries and
    malformed text are refused, as are infinities.
    """
    if column not in calls:
        return pd.Series(index=calls.index, dtype=float)
    values = calls[column]
    if values.dtype.kind in "iuf":
        values = values.astype(float)
    else:
        values = values.map(_cell).astype(float)
    return values.where(values.abs() < float("inf"))


def _premium_per_share(calls: pd.DataFrame) -> pd.Series:
    """Use the same per-share quote for both filtering and reporting."""
    bid, ask = _numeric(calls, "bid"), _numeric(calls, "ask")
    last = _numeric(calls, "lastPrice")
    midpoint = (bid + ask) / 2
    return midpoint.where((bid > 0) & (ask > 0), last.where(last > 0))


def _meets_floor(calls: pd.DataFrame, min_premium: float) -> pd.Series:
    """Test each premium against the floor without binary rounding.

    A midpoint passes when bid + ask >= 2 x floor in decimal, so a quote
    exactly on the floor (0.67 / 0.69 against 0.68) is kept. The last
    trade fallback is one parsed number and is compared directly.
    """
    bid, ask = _numeric(calls, "bid"), _numeric(calls, "ask")
    last = _numeric(calls, "lastPrice")
    two_floor = 2 * Decimal(str(min_premium))

    def row(b: float, a: float, l: float) -> bool:
        if b > 0 and a > 0:
            return Decimal(str(b)) + Decimal(str(a)) >= two_floor
        return bool(l > 0 and l >= min_premium)

    return pd.Series(
        [row(b, a, l) for b, a, l in zip(bid, ask, last)],
        index=calls.index, dtype=bool,
    )


def _limit(value: Any, label: str, whole: bool = False) -> Optional[float]:
    """Return a finite, nonnegative limit, or None when it is refused."""
    try:
        number = amount(value, label)
    except ValueError:
        return None
    if number < 0 or (whole and not number.is_integer()):
        return None
    return number


def filter_option_chain(
    calls_df: pd.DataFrame,
    days_to_expiry: int,
    min_days_to_expiry: int = 0,
    min_premium: float = 0.0,
    max_delta: Optional[float] = None,
) -> pd.DataFrame:
    """Return a filtered copy of *calls_df* applying user-specified gates.

    Parameters
    ----------
    calls_df:
        Raw calls DataFrame from yfinance option_chain().calls.
    days_to_expiry:
        Calendar days until this expiry date.
    min_days_to_expiry:
        Minimum acceptable DTE.  Rows are dropped when
        days_to_expiry < min_days_to_expiry.
    min_premium:
        Minimum premium per share, using the reported midpoint or last trade.
        A midpoint exactly on the floor is kept (compared in decimal).
    max_delta:
        Maximum absolute delta. Missing deltas cannot satisfy the limit.

    Accepted inputs: ``calls_df`` is a DataFrame (else TypeError).
    ``days_to_expiry`` is a finite whole real number; ``min_days_to_expiry``,
    ``min_premium`` and ``max_delta`` are finite, nonnegative real numbers
    (``min_days_to_expiry`` whole; ``max_delta`` may be None). Booleans,
    None, NaN, infinities, complex, datetime, timedelta, masked and text
    values are refused: the result is empty with a "not available: invalid
    ..." reason. Quote cells that are refused count as missing.
    """
    if not isinstance(calls_df, pd.DataFrame):
        raise TypeError("calls_df must be a pandas DataFrame")
    invalid = []
    try:
        days = amount(days_to_expiry, "days_to_expiry")
    except ValueError:
        days = None
    if days is None or not days.is_integer():
        invalid.append("days_to_expiry")
    floor = _limit(min_premium, "min_premium")
    min_days = _limit(min_days_to_expiry, "min_days_to_expiry", whole=True)
    if min_days is None:
        invalid.append("min_days_to_expiry")
    if floor is None:
        invalid.append("min_premium")
    delta_limit = None
    if max_delta is not None:
        delta_limit = _limit(max_delta, "max_delta")
        if delta_limit is None:
            invalid.append("max_delta")
    if invalid or days is None or floor is None or min_days is None:
        refused = calls_df.iloc[:0].copy()
        refused.attrs["reason"] = "not available: invalid " + ", ".join(invalid)
        return refused
    if days <= 0:
        expired = calls_df.iloc[:0].copy()
        expired.attrs["reason"] = "not available: expired option chain"
        return expired
    if days < min_days:
        return calls_df.iloc[:0].copy()

    premium = _premium_per_share(calls_df)
    mask = _meets_floor(calls_df, floor)
    reasons = []
    if calls_df.empty:
        reasons.append("empty option chain")
    if premium.isna().any():
        reasons.append("missing premium per share")
    if delta_limit is not None:
        delta = _numeric(calls_df, "delta")
        if delta.isna().any():
            reasons.append("missing delta for max_delta limit")
        mask &= delta.abs() <= delta_limit

    filtered = calls_df.loc[mask].copy()
    if reasons:
        filtered.attrs["reason"] = "not available: " + ", ".join(reasons)
    return filtered


# ---------------------------------------------------------------------------
# Per-expiry table builder
# ---------------------------------------------------------------------------

def build_covered_call_table(
    ticker: str,
    current_price: float | None,
    calls_df: pd.DataFrame,
    expiry_date: date,
    today: date,
) -> pd.DataFrame:
    """Build a per-strike metrics DataFrame for a single expiry.

    Uses mid-price (bid + ask) / 2 as the per-share premium when both sides are
    positive and finite. Falls back to ``lastPrice`` otherwise.

    Parameters
    ----------
    ticker:
        Equity ticker symbol.
    current_price:
        Current underlying price.
    calls_df:
        Calls slice (already filtered if desired).
    expiry_date:
        Option expiry date.
    today:
        Reference date for DTE calculation (injectable for testing).

    Returns
    -------
    pd.DataFrame with columns:
        ticker, expiry, strike, premium (also premium_per_share), days_to_expiry,
        premium_yield_annual, downside_protection, break_even,
        if_called_return_annual
    """
    columns = [
        "ticker", "expiry", "strike", "premium", "premium_per_share", "days_to_expiry",
        "premium_yield_annual", "downside_protection", "break_even", "if_called_return_annual",
    ]
    dte = (expiry_date - today).days
    if current_price is None or not isfinite(current_price) or current_price <= 0 or dte <= 0:
        empty = pd.DataFrame(columns=columns)
        reason = "expired option chain" if dte <= 0 else "missing or invalid current_price"
        empty.attrs["reason"] = f"not available: {reason}"
        return empty

    rows: List[Dict[str, Any]] = []
    premiums = _premium_per_share(calls_df)
    for (_, opt), premium in zip(calls_df.iterrows(), premiums):
        if pd.isna(premium):
            continue
        strike = float(opt["strike"])

        rows.append(
            {
                "ticker": ticker,
                "expiry": expiry_date,
                "strike": strike,
                "premium": premium,
                "premium_per_share": premium,
                "days_to_expiry": dte,
                "premium_yield_annual": calculate_premium_yield_annual(
                    premium, current_price, dte
                ),
                "downside_protection": calculate_downside_protection(
                    premium, current_price
                ),
                "break_even": calculate_break_even(current_price, premium),
                "if_called_return_annual": calculate_if_called_return_annual(
                    strike, current_price, premium, dte
                ),
            }
        )

    result = pd.DataFrame(rows, columns=columns)
    result.attrs.update(calls_df.attrs)
    if result.empty and not calls_df.empty:
        result.attrs["reason"] = "not available: missing premium per share"
    return result


# ---------------------------------------------------------------------------
# Top-level entry point
# ---------------------------------------------------------------------------

def analyse_covered_calls(
    holdings: List[Dict[str, Any]],
    today: Optional[date] = None,
    min_days_to_expiry: int = 0,
    min_premium: float = 0.0,
    max_delta: Optional[float] = None,
) -> pd.DataFrame:
    """Fetch option chains and return a ranked covered-call opportunities table.

    Parameters
    ----------
    holdings:
        List of dicts, each with keys:
          ``ticker``        -- equity ticker symbol (str)
          ``shares``        -- number of shares held (int)
          ``current_price`` -- current price used as fallback (float)
    today:
        Reference date; defaults to ``date.today()`` when None.
    min_days_to_expiry:
        Filter: drop expiries with fewer days than this threshold.
    min_premium:
        Minimum reported premium per share.
    max_delta:
        Filter: drop option rows where |delta| exceeds this value.
        Rows without a delta are excluded when this limit is set.

    Returns
    -------
    pd.DataFrame
        Ranked by ``premium_yield_annual`` descending.  Empty DataFrame when
        no holdings or no suitable options are found.
    """
    if today is None:
        today = date.today()

    if not holdings:
        return pd.DataFrame()

    all_tables: List[pd.DataFrame] = []
    reasons = []

    for holding in holdings:
        if not has_shares(holding.get("shares")):
            reasons.append("not available: missing or nonpositive shares")
            continue
        ticker_symbol: str = holding["ticker"]

        try:
            yf_ticker = yf.Ticker(ticker_symbol)
            info = yf_ticker.info or {}
            price = info.get("regularMarketPrice") or holding.get("current_price")
            current_price = float(price) if price is not None else None
            expiry_dates = tuple(yf_ticker.options)
        except Exception as exc:
            logger.warning(
                "Failed to fetch data for %s: %s", ticker_symbol, exc
            )
            continue

        if not expiry_dates:
            logger.info("No option expiries for %s — skipping", ticker_symbol)
            continue

        for expiry_str in expiry_dates:
            try:
                expiry_date = date.fromisoformat(expiry_str)
            except ValueError:
                logger.warning(
                    "Unrecognised expiry format '%s' for %s",
                    expiry_str,
                    ticker_symbol,
                )
                continue

            dte = (expiry_date - today).days

            try:
                chain = yf_ticker.option_chain(expiry_str)
                calls_df = chain.calls
            except Exception as exc:
                logger.warning(
                    "Could not fetch chain for %s %s: %s",
                    ticker_symbol,
                    expiry_str,
                    exc,
                )
                continue

            filtered = filter_option_chain(
                calls_df=calls_df,
                days_to_expiry=dte,
                min_days_to_expiry=min_days_to_expiry,
                min_premium=min_premium,
                max_delta=max_delta,
            )

            table = build_covered_call_table(
                ticker=ticker_symbol,
                current_price=current_price,
                calls_df=filtered,
                expiry_date=expiry_date,
                today=today,
            )

            if not table.empty:
                all_tables.append(table)
            if "reason" in table.attrs:
                reasons.append(table.attrs["reason"])

    result = pd.DataFrame()
    if all_tables:
        result = pd.concat(all_tables, ignore_index=True).sort_values(
            "premium_yield_annual", ascending=False, ignore_index=True
        )
    if reasons:
        result.attrs["reason"] = ". ".join(dict.fromkeys(reasons))
    return result
