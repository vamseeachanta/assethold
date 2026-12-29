# ABOUTME: Allocation monitor comparing current portfolio weights to target allocation.
# ABOUTME: Detects trim/accumulate signals and calculates new-money deployment splits.

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

import pandas as pd

try:
    import yfinance as yf  # type: ignore[import]
except ImportError:
    yf = None  # type: ignore[assignment]

from assethold.portfolio.ledger import check_freshness, require_price
from assethold.portfolio.positions import Position
from assethold.returns import amount

# Fidelity uses different ticker symbols than Yahoo Finance for some stocks.
YAHOO_TICKER_MAP: dict[str, str] = {
    "BRKB": "BRK-B",
    "BRKA": "BRK-A",
}


@dataclass
class AllocationRow:
    """One row in the allocation comparison table."""

    symbol: str
    shares: float
    price: float | None
    market_value: float | None
    current_pct: float | None
    target_pct: float
    delta_pct: float | None
    signal: str  # An unavailable allocation carries the reason here.


@dataclass
class NewMoneySplit:
    """How to deploy a given dollar amount across target symbols."""

    total_usd: float
    allocations: list[tuple[str, float, int | None]]  # (symbol, dollars, shares)


def valid_price(price: float | None) -> bool:
    try:
        require_price(price)
    except ValueError:
        return False
    return True


def quote_issue(quoted: date, as_of: date) -> str | None:
    """Check two calendar dates against the ledger's quote age limit."""
    if type(quoted) is not date or type(as_of) is not date:
        return "invalid quote date"
    if quoted > as_of:
        return "future quote"
    try:
        check_freshness(quoted, as_of, "quote")
    except ValueError:
        return "stale quote"
    return None


def fetch_prices(symbols: list[str]) -> dict[str, float]:
    """Fetch positive, finite closes for a list of nonblank ticker strings.

    Compare dates in the bar's time zone, using local time for naive bars.
    Omit symbols with missing, stale, future or invalid quotes.
    """
    if not isinstance(symbols, list) or any(
        not isinstance(sym, str) or not sym.strip() for sym in symbols
    ):
        raise ValueError("not available: invalid ticker list")
    if yf is None:
        raise ImportError("yfinance is required for live price fetching")

    prices: dict[str, float] = {}
    for sym in symbols:
        if sym == "CASH":
            prices[sym] = 1.0
            continue
        try:
            yf_sym = YAHOO_TICKER_MAP.get(sym, sym)
            ticker = yf.Ticker(yf_sym)
            hist = ticker.history(period="5d")
            if hist.empty:
                continue
            bar = hist.index[-1]
            if not quote_issue(bar.date(), datetime.now(bar.tzinfo).date()):
                prices[sym] = require_price(amount(hist["Close"].iloc[-1], "close"))
        except Exception:
            pass
    return prices


def compute_allocation(
    positions: dict[str, Position],
    target_allocation: dict[str, float],
    prices: Optional[dict[str, float]] = None,
    trim_threshold_pct: float = 5.0,
    *,
    price_issue: str | None = None,
) -> list[AllocationRow]:
    """Compare current portfolio allocation to targets.

    Args:
        positions: Current positions keyed by symbol.
        target_allocation: Target weights from config (symbol -> fraction).
        prices: Current prices (symbol -> price).  If None, fetches live.
        trim_threshold_pct: Flag positions this many pct points over target.
        price_issue: Reason the supplied price snapshot is unusable.

    Returns:
        List of AllocationRow sorted by delta (most over-weight first).
    """
    # Only consider symbols that are in either positions or targets.
    all_symbols = sorted(
        set(positions.keys()) | set(target_allocation.keys()) - {"CASH"}
    )

    if prices is None:
        prices = fetch_prices(all_symbols)

    rows = []
    missing = []
    for sym in all_symbols:
        pos = positions.get(sym)
        shares = pos.shares if pos else 0.0
        price = 1.0 if sym == "CASH" else prices.get(sym)
        if not valid_price(price):
            price = None
            if shares:
                missing.append(sym)
        rows.append((sym, shares, price))

    if missing and not price_issue:
        price_issue = "missing, invalid or stale quote for " + ", ".join(missing)
    if price_issue:
        # Even a priced holding has no known weight without the denominator.
        return [
            AllocationRow(sym, shares, None, None, None, target_allocation.get(sym, 0.0) * 100,
                          None, f"not available: {price_issue}")
            for sym, shares, _ in rows
        ]

    total_value = math.fsum(shares * price for _, shares, price in rows if price is not None)
    if total_value <= 0:
        return []

    result = []
    for sym, shares, price in rows:
        mv = shares * price if price is not None else 0.0
        current_pct = (mv / total_value) * 100
        target_pct = target_allocation.get(sym, 0.0) * 100
        delta = current_pct - target_pct

        if delta > trim_threshold_pct:
            signal = "trim"
        elif delta < -trim_threshold_pct:
            signal = "accumulate"
        else:
            signal = "hold"

        result.append(AllocationRow(
            symbol=sym,
            shares=shares,
            price=round(price, 2) if price is not None else None,
            market_value=round(mv, 2),
            current_pct=round(current_pct, 2),
            target_pct=round(target_pct, 2),
            delta_pct=round(delta, 2),
            signal=signal,
        ))

    result.sort(key=lambda r: r.delta_pct if r.delta_pct is not None else -math.inf, reverse=True)
    return result


def new_money_split(
    amount_usd: float,
    split_config: dict[str, float],
    prices: Optional[dict[str, float]] = None,
) -> NewMoneySplit:
    """Calculate how to split new money across target symbols.

    Args:
        amount_usd: Total dollars to deploy.
        split_config: Weight dict from config (e.g. {VOO: 0.55, BRKB: 0.45}).
        prices: Current prices.  Fetched live if None.

    Returns:
        NewMoneySplit with per-symbol dollar amounts and whole share counts.
    """
    symbols = list(split_config.keys())
    if prices is None:
        prices = fetch_prices(symbols)

    allocations = []
    for sym, weight in split_config.items():
        dollars = amount_usd * weight
        price = prices.get(sym)
        shares = int(dollars // price) if price is not None and valid_price(price) else None
        allocations.append((sym, round(dollars, 2), shares))

    return NewMoneySplit(total_usd=amount_usd, allocations=allocations)


def allocation_to_dataframe(rows: list[AllocationRow]) -> pd.DataFrame:
    """Convert allocation rows to a DataFrame for display."""
    if not rows:
        return pd.DataFrame()
    data = [
        {
            "Symbol": r.symbol,
            "Shares": r.shares,
            "Price": r.price,
            "Market Value": r.market_value,
            "Current %": r.current_pct,
            "Target %": r.target_pct,
            "Delta %": r.delta_pct,
            "Signal": r.signal,
        }
        for r in rows
    ]
    return pd.DataFrame(data)
