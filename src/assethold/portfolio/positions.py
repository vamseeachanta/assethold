# ABOUTME: Net position and cost-basis calculator from Fidelity transaction history.
# ABOUTME: Computes shares held, average cost, total invested, and dividend income per symbol.

from __future__ import annotations

import pandas as pd

from assethold.portfolio.ledger import Ledger, Position


def compute_positions(transactions: pd.DataFrame) -> dict[str, Position]:
    """Return the ledger's combined average-cost positions."""
    return Ledger(transactions, strict=False).positions()


def positions_to_dataframe(positions: dict[str, Position]) -> pd.DataFrame:
    """Convert positions dict to a summary DataFrame."""
    rows = []
    for pos in positions.values():
        rows.append({
            "symbol": pos.symbol,
            "shares": pos.shares,
            "avg_cost": pos.avg_cost,
            "total_cost": pos.total_cost,
            "total_dividends": pos.total_dividends,
            "buy_count": pos.buy_count,
            "sell_count": pos.sell_count,
            "last_buy_date": pos.last_buy_date,
        })
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values("total_cost", ascending=False).reset_index(drop=True)
    return df


def buying_cadence(
    transactions: pd.DataFrame, symbol: str
) -> pd.DataFrame:
    """Return buy-date history and inter-purchase gaps for a symbol.

    Returns DataFrame with columns: run_date, quantity, amount, days_since_last.
    """
    buys = transactions[
        (transactions["symbol"] == symbol) & (transactions["action_type"] == "buy")
    ].sort_values("run_date").copy()

    if buys.empty:
        return buys

    buys["days_since_last"] = buys["run_date"].diff().dt.days
    return buys[["run_date", "quantity", "amount", "days_since_last"]].reset_index(
        drop=True
    )


def dividend_summary(transactions: pd.DataFrame) -> pd.DataFrame:
    """Summarize dividend income by symbol and year."""
    divs = transactions[transactions["action_type"] == "dividend"].copy()
    if divs.empty:
        return pd.DataFrame(columns=["symbol", "year", "total_dividends"])

    divs["year"] = divs["run_date"].dt.year
    summary = (
        divs.groupby(["symbol", "year"])["amount"]
        .sum()
        .abs()
        .reset_index()
        .rename(columns={"amount": "total_dividends"})
        .sort_values(["year", "total_dividends"], ascending=[True, False])
        .reset_index(drop=True)
    )
    return summary
