"""Compare dated cash flows for land, buildings and equities, without network I/O.

Use one currency, valuation date and horizon per comparison. Never infer zero
from a missing input. Local inputs are private. See docs/guides/holding-review.md.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from math import isfinite


@dataclass(frozen=True)
class Holding:
    label: str
    kind: str
    currency: str
    as_of: date
    source: str
    max_age_days: int
    equity_today: float | None
    income: float | None
    costs: float | None
    net_exit: float | None
    days_to_cash: int | None
    upfront: float = 0
    land_control_verified: bool = False
    approvals_verified: bool = False


def evidence_is_current(age_days: int, max_age_days: int) -> bool:
    return 0 <= age_days <= max_age_days


def check_currency(currency: str) -> None:
    if len(currency) != 3 or not currency.isalpha() or not currency.isupper():
        raise ValueError("Use an uppercase currency code")


def compare(rows: list[Holding], *, today: date, years: int, rate: float) -> list[dict]:
    """Return annual cash carry and incremental NPV versus selling today.

    Constant year-end cash flow. Net exit is at horizon, after costs and debt.
    Output follows input order and never selects a trade or authorizes development.
    """
    if type(years) is not int or not 1 <= years <= 100 or not isfinite(rate) or rate <= -1:
        raise ValueError("Provide 1 to 100 full years and a finite discount rate above -1")
    if len({r.currency for r in rows}) > 1:
        raise ValueError("Compare separately by currency or convert at a documented rate")
    if len({r.label for r in rows}) != len(rows):
        raise ValueError("Use unique labels for distinct scenarios")
    factor = sum((1 + rate) ** -t for t in range(1, years + 1))
    result = []
    for row in rows:
        if row.kind not in {"land", "building", "equity", "development"}:
            raise ValueError("Unknown asset or scenario type")
        check_currency(row.currency)
        issues = []
        age = (today - row.as_of).days
        if not evidence_is_current(age, row.max_age_days) or not row.source.strip():
            issues.append("refresh evidence")
        if row.kind == "development" and not (
            row.land_control_verified is True and row.approvals_verified is True
        ):
            issues.append("verify rights and approvals")
        for key in ("equity_today", "income", "costs", "net_exit", "upfront", "days_to_cash"):
            value = getattr(row, key)
            if value is None:
                issues.append("missing " + key)
            elif isinstance(value, bool) or not isfinite(value) or (key != "net_exit" and value < 0):
                raise ValueError("Invalid " + key)
        if row.equity_today == 0:
            issues.append("check capital at risk")
        item = dict(label=row.label, kind=row.kind, currency=row.currency,
                    as_of=row.as_of.isoformat(), age_days=age, source=row.source,
                    days_to_cash=row.days_to_cash, issues=issues, annual_carry=None,
                    initial_capital=None, npv=None, npv_per_unit=None)
        # An empty issue list means no input is missing; the explicit checks
        # narrow the optional fields for the type checker.
        if (not issues and row.income is not None and row.costs is not None
                and row.equity_today is not None and row.upfront is not None
                and row.net_exit is not None):
            carry = row.income - row.costs
            capital = row.equity_today + row.upfront
            npv = carry * factor + row.net_exit / (1 + rate) ** years - capital
            item.update(annual_carry=carry, initial_capital=capital,
                        npv=round(npv, 2), npv_per_unit=round(npv / capital, 6))
        result.append(item)
    return result
