"""Legacy annual cash-flow tables from the shared Fidelity transactions."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pandas as pd

from assethold.portfolio.ledger import Ledger


class Portfolio:
    def router(self, cfg: dict[str, Any]) -> dict[str, Any]:
        self.cfg = cfg
        results_path = Path(
            r"src\assethold\tests\test_data\analysis\Portfolio\results\Data"
        )
        results_path.mkdir(parents=True, exist_ok=True)
        rows = self._transactions([Path(path) for path in cfg["portfolio"].values()])
        totals = {
            year: self._totals(group)
            for year, group in rows.groupby(rows.run_date.dt.year)
        }
        for name in ("by_account", "by_symbol"):
            table = pd.DataFrame.from_dict(
                {year: data[name] for year, data in totals.items()}, orient="index"
            )
            table.to_csv(results_path / f"{name}.csv")
        return cfg

    def portfolio_value(self, file_path: str) -> dict[str, Any]:
        return self._totals(self._transactions([Path(file_path)]))

    @staticmethod
    def _transactions(paths: list[Path]) -> pd.DataFrame:
        plan = os.environ.get("ASSETHOLD_EMPLOYER_PLAN_ACCOUNT", "EMPLOYEE")
        rows = Ledger.load(paths, {"employee_account_patterns": [plan]}).transactions
        # Keep the familiar label where unique. For repeated labels assign
        # distinct columns without exposing account numbers in the output.
        labels = rows.groupby("account_id").account.last()
        repeats = labels.duplicated(keep=False)
        suffix = labels.groupby(labels).cumcount().add(1).astype(str)
        labels = labels.mask(repeats, labels + " (" + suffix + ")")
        return rows.assign(account=rows.account_id.map(labels))

    @staticmethod
    def _totals(rows: pd.DataFrame) -> dict[str, Any]:
        symbols = rows.symbol.mask(
            rows.symbol.eq("") & rows.action.str.contains("cash", case=False), "cash"
        )
        rows = rows.assign(symbol=symbols)
        accounts = rows.groupby("account")
        return {
            "by_account": accounts.amount.sum().to_dict(),
            "by_symbol": {
                account: group.groupby("symbol").amount.sum().to_dict()
                for account, group in accounts
            },
        }
