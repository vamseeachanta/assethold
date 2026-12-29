"""One account-level ledger for Fidelity activity, positions and cash sweeps."""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from math import fsum, isclose, isfinite
from pathlib import Path
from typing import Optional

import pandas as pd

from assethold.portfolio.ingest import load_all_csvs, load_exports

# Same weekend/holiday allowance as the daily OHLCV reader.
MAX_AGE_DAYS = 4


def check_freshness(stamp: date, as_of: date, source: str) -> None:
    if pd.isna(stamp):
        raise ValueError(f"not available: missing {source} date")
    if (as_of - stamp).days > MAX_AGE_DAYS:
        raise ValueError(f"not available: stale {source}")


def require_price(value: Optional[float]) -> float:
    if value is None or not isfinite(value) or value <= 0:
        raise ValueError("not available: missing or invalid market price")
    return value


@dataclass
class Lot:
    """Remaining fraction of a purchase under proportional average-cost sales."""

    date: pd.Timestamp
    quantity: float
    price: float
    unit_cost: float


@dataclass
class Holding:
    account: str
    account_number: str
    symbol: str
    employee: bool
    lots: list[Lot] = field(default_factory=list)
    total_dividends: float = 0.0
    buy_count: int = 0
    sell_count: int = 0
    last_buy_date: Optional[pd.Timestamp] = None
    last_sell_date: Optional[pd.Timestamp] = None

    @property
    def shares(self) -> float:
        return fsum(lot.quantity for lot in self.lots)

    @property
    def total_cost(self) -> float:
        return fsum(lot.quantity * lot.unit_cost for lot in self.lots)

    def sell(self, quantity: float, when: pd.Timestamp, *, strict: bool) -> None:
        before = self.shares
        if isclose(quantity, before, rel_tol=1e-12):
            self.lots.clear()
        elif quantity > before:
            if strict:
                raise ValueError(
                    "not available: sale exceeds recorded purchase history"
                )
            # Preserve the historical compute_positions over-sale clamp.
            logging.getLogger(__name__).warning("Over-sell: clamping to 0")
            self.lots.clear()
        else:
            fraction = (before - quantity) / before
            for lot in self.lots:
                lot.quantity *= fraction
        self.sell_count += 1
        self.last_sell_date = when


@dataclass
class Position:
    """Combined snapshot for a single symbol."""

    symbol: str
    shares: float
    avg_cost: float
    total_cost: float
    total_dividends: float
    buy_count: int
    sell_count: int
    last_buy_date: Optional[pd.Timestamp]
    last_sell_date: Optional[pd.Timestamp]


class Ledger:
    """Replay normalized rows by account before combining any symbols."""

    def __init__(self, transactions: pd.DataFrame, *, strict: bool = True):
        self.transactions = transactions.sort_values("run_date", kind="stable")
        self.by_account: dict[tuple[str, str], Holding] = {}
        self.cash_by_account: dict[str, float] = {}
        cash_flows: dict[str, float] = defaultdict(float)
        if transactions.empty:
            raise ValueError("not available: empty transaction history")
        for row in self.transactions.itertuples(index=False):
            account = getattr(row, "account", "")
            number = getattr(row, "account_number", "")
            key = number or account
            action = row.action_type
            amount = row.amount
            if pd.isna(amount) or not isfinite(amount):
                raise ValueError("not available: missing or invalid amount")
            if getattr(row, "sweep", False):
                # The signed trade amount is the other side of a sweep. A
                # dividend paired with reinvestment creates cash only once.
                if action != "dividend":
                    change = (
                        -amount if action in ("buy", "sell", "reinvestment") else amount
                    )
                    self.cash_by_account[key] = (
                        self.cash_by_account.get(key, 0.0) + change
                    )
                continue
            if pd.isna(row.symbol) or not row.symbol:
                if action in ("buy", "sell", "reinvestment"):
                    raise ValueError("not available: missing trade symbol")
                if action in ("transfer", "interest") or "CASH" in row.action.upper():
                    cash_flows[key] += amount
                continue
            if action not in ("buy", "reinvestment", "sell", "dividend"):
                continue
            holding = self.by_account.setdefault(
                (key, row.symbol),
                Holding(account, number, row.symbol, getattr(row, "employee", False)),
            )
            if action == "dividend":
                holding.total_dividends += abs(amount)
                continue
            if pd.isna(row.quantity) or not isfinite(row.quantity) or row.quantity == 0:
                raise ValueError("not available: missing or invalid quantity")
            if pd.isna(row.price) or not isfinite(row.price):
                raise ValueError("not available: missing or invalid execution price")
            qty = abs(row.quantity)
            if action == "sell":
                holding.sell(qty, row.run_date, strict=strict)
            else:
                holding.lots.append(
                    Lot(row.run_date, qty, row.price, abs(amount) / qty)
                )
                holding.buy_count += 1
                holding.last_buy_date = row.run_date

        # Funds transferred into a sweep are already represented by its units.
        # Keep explicit cash flows for accounts with no sweep activity.
        for key, flow in cash_flows.items():
            self.cash_by_account.setdefault(key, flow)
        if strict and any(balance < 0 for balance in self.cash_by_account.values()):
            raise ValueError("not available: incomplete cash history")

    @classmethod
    def load(
        cls, source: Path | list[Path], config: dict, *, as_of: Optional[date] = None
    ) -> Ledger:
        """Read a directory or the explicit file list in the annual workflow."""
        if isinstance(source, list):
            transactions = load_exports(source, config=config)
        else:
            transactions = load_all_csvs(
                source, config=config, exclude_money_market=False
            )
        day = as_of or date.today()
        check_freshness(transactions.export_date.min(), day, "Fidelity export")
        return cls(transactions[transactions.run_date.dt.date <= day])

    def positions(self) -> dict[str, Position]:
        """Combine surviving lots, never charging a sale to another account."""
        grouped: dict[str, list[Holding]] = defaultdict(list)
        for holding in self.by_account.values():
            grouped[holding.symbol].append(holding)
        result = {}
        for symbol, parts in grouped.items():
            shares = fsum(h.shares for h in parts)
            cost = fsum(h.total_cost for h in parts)
            dividends = fsum(h.total_dividends for h in parts)
            if not shares and not dividends:
                continue
            result[symbol] = Position(
                symbol,
                shares,
                cost / shares if shares else 0.0,
                round(cost, 2),
                round(dividends, 2),
                sum(h.buy_count for h in parts),
                sum(h.sell_count for h in parts),
                max(
                    (h.last_buy_date for h in parts if h.last_buy_date is not None),
                    default=None,
                ),
                max(
                    (h.last_sell_date for h in parts if h.last_sell_date is not None),
                    default=None,
                ),
            )
        if self.cash_by_account:
            cash = round(fsum(self.cash_by_account.values()), 2)
            result["CASH"] = Position("CASH", cash, 1.0, cash, 0.0, 0, 0, None, None)
        return result
