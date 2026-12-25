"""Synthetic examples only."""
from dataclasses import replace
from datetime import date

import pytest

from assethold.portfolio.holding_review import Holding, compare

DAY = date(2026, 1, 1)
BASE = Holding("Field", "land", "USD", DAY, "sample", 30, 100, 0, 4, 109, 90)


def test_cash_flows():
    building = replace(BASE, label="Unit", kind="building", income=10, upfront=5)
    equity = replace(BASE, label="Basket", kind="equity", income=2, costs=0, days_to_cash=2)
    a, b, c = compare([BASE, building, equity], today=DAY, years=2, rate=0)
    assert (a["annual_carry"], a["npv"], b["npv"], c["npv"]) == (-4, 1, 16, 13)
    assert c["npv_per_unit"] == 0.13
    assert compare([BASE], today=DAY, years=1, rate=0.05)[0]["npv"] == 0


@pytest.mark.parametrize("changes", [
    {"as_of": date(2025, 1, 1)}, {"as_of": date(2027, 1, 1)}, {"income": None},
    {"net_exit": None}, {"source": " "}, {"days_to_cash": None}, {"equity_today": 0},
    {"kind": "development", "land_control_verified": True},
    {"kind": "development", "approvals_verified": True},
])
def test_unresolved(changes):
    row = compare([replace(BASE, **changes)], today=DAY, years=1, rate=0)[0]
    assert row["issues"] and row["npv"] is None


def test_verified_scenario():
    row = replace(BASE, kind="development", land_control_verified=True,
                  approvals_verified=True, upfront=4)
    assert compare([row], today=DAY, years=1, rate=0)[0]["npv"] == 1


def test_reject_mixed_currencies():
    with pytest.raises(ValueError):
        compare([BASE, replace(BASE, label="Lot", currency="INR")], today=DAY, years=1, rate=0)


@pytest.mark.parametrize("value", [-1, float("nan"), float("inf")])
def test_bad_cost(value):
    with pytest.raises(ValueError):
        compare([replace(BASE, costs=value)], today=DAY, years=1, rate=0)
