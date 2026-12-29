"""Tests for assethold.modules.stocks.portfolio.Portfolio.portfolio_value (#14).

The CSV is SYNTHETIC: invented accounts, symbols and amounts, in the column
layout the parser expects. No real account names or numbers.
"""

from __future__ import annotations

import pytest

from assethold.modules.stocks.portfolio import Portfolio

HEADER = (
    "Run Date,Account,Action,Symbol,Description,Type,Quantity,Price ($),"
    "Commission ($),Fees ($),Accrued Interest ($),Amount ($),Settlement Date\n"
)
ROWS = [
    "01/02/2024, Individual - SYNTHETIC,YOU BOUGHT,AAA ,AAA CORP,Cash,10,10,0,0,,-100,01/03/2024",
    "01/05/2024,Individual - SYNTHETIC,DIVIDEND RECEIVED,AAA,AAA CORP,Cash,,,,,,2.5,",
    "01/06/2024,Individual - SYNTHETIC,CASH CONTRIBUTION,,NO DESCRIPTION,Cash,,,,,,500,",
    "01/07/2024,Traditional IRA SYNTHETIC,Cash interest,,NO DESCRIPTION,Cash,,,,,,1.25,",
    "01/08/2024,SYNTHETIC PLAN,CONTRIBUTION,,TARGET FUND X,Cash,,,,,,300,",
    "01/09/2024,Individual - SYNTHETIC,FEE,BBB,BBB INC,Cash,,,,,,-1,",
]


@pytest.fixture
def csv_path(tmp_path):
    path = tmp_path / "2024.csv"
    path.write_text(HEADER + "\n".join(ROWS) + "\n", encoding="utf-8")
    return str(path)


def test_totals_by_account(csv_path, monkeypatch):
    monkeypatch.setenv("ASSETHOLD_EMPLOYER_PLAN_ACCOUNT", "SYNTHETIC PLAN")
    by_account = Portfolio().portfolio_value(csv_path)["by_account"]
    # -100 + 2.50 + 500 - 1 = 401.50. The other accounts have one entry each.
    assert by_account == pytest.approx(
        {"Individual - SYNTHETIC": 401.5, "Traditional IRA SYNTHETIC": 1.25, "SYNTHETIC PLAN": 300.0}
    )


def test_cash_rows_and_plan_funds_get_a_symbol(csv_path, monkeypatch):
    monkeypatch.setenv("ASSETHOLD_EMPLOYER_PLAN_ACCOUNT", "SYNTHETIC PLAN")
    by_symbol = Portfolio().portfolio_value(csv_path)["by_symbol"]
    individual = by_symbol["Individual - SYNTHETIC"]
    # -100 + 2.50 = -97.50. The cash deposit is 500 and the fee is -1.
    assert individual == pytest.approx({"AAA": -97.5, "cash": 500.0, "BBB": -1.0})
    assert by_symbol["Traditional IRA SYNTHETIC"] == pytest.approx({"cash": 1.25})
    assert by_symbol["SYNTHETIC PLAN"] == pytest.approx({"TARGET FUND X": 300.0})


def test_plan_rows_keep_no_symbol_when_the_plan_name_is_not_set(csv_path, monkeypatch):
    monkeypatch.delenv("ASSETHOLD_EMPLOYER_PLAN_ACCOUNT", raising=False)
    plan = Portfolio().portfolio_value(csv_path)["by_symbol"]["SYNTHETIC PLAN"]
    assert "TARGET FUND X" not in plan
