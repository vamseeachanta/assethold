"""Unit tests for ``modules/stocks/investment_value.py`` (part of #14).

All prices are synthetic fixtures. No value here is a market observation.
"""

from __future__ import annotations

import math

import pandas as pd
import pytest

from assethold.modules.stocks.investment_value import InvestmentValue


def _prices(dates, closes):
    return pd.DataFrame({"Date": pd.to_datetime(dates), "Close": closes})


def test_monthly_table_holds_month_end_returns_by_year():
    # Month-end closes 100 (Jan), 110 (Feb), 99 (Mar) ... over a full year.
    dates = pd.date_range("2020-01-31", periods=12, freq="ME")
    closes = [100.0, 110.0, 99.0] + [99.0] * 9
    table = InvestmentValue().multiple_investment(_prices(dates, closes))
    assert table.columns.tolist() == ["Year", "Jan", "Feb", "Mar", "Apr", "May",
                                      "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    row = table.iloc[0]
    assert row["Year"] == 2020
    assert math.isnan(row["Jan"])  # no earlier month to compare with
    assert row["Feb"] == pytest.approx(0.10)
    assert row["Mar"] == pytest.approx(-0.10)
    assert row["Dec"] == pytest.approx(0.0)


def test_monthly_table_uses_last_close_of_each_month():
    dates = ["2021-01-05", "2021-01-29", "2021-02-10", "2021-02-26"]
    table = InvestmentValue().multiple_investment(_prices(dates, [50.0, 100.0, 80.0, 120.0]))
    assert table.iloc[0]["Feb"] == pytest.approx(0.20)


def test_monthly_table_covers_a_part_year():
    # Three months of data: the months without data are empty, not an error.
    dates = pd.date_range("2022-03-31", periods=3, freq="ME")
    table = InvestmentValue().multiple_investment(_prices(dates, [100.0, 105.0, 84.0]))
    assert table.columns.tolist()[1:] == ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                                          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    row = table.iloc[0]
    assert row["Apr"] == pytest.approx(0.05)
    assert row["May"] == pytest.approx(-0.20)
    assert math.isnan(row["Jan"]) and math.isnan(row["Dec"])


def test_monthly_table_spans_years_in_order():
    dates = pd.date_range("2020-11-30", periods=4, freq="ME")
    table = InvestmentValue().multiple_investment(_prices(dates, [100.0, 110.0, 121.0, 121.0]))
    assert table["Year"].tolist() == [2020, 2021]
    assert table.iloc[0]["Dec"] == pytest.approx(0.10)
    assert table.iloc[1]["Jan"] == pytest.approx(0.10)
    assert table.iloc[1]["Feb"] == pytest.approx(0.0)


def test_calculate_interest_simple_and_compound_at_five_percent():
    prices = _prices(["2020-01-01", "2021-12-31"], [1.0, 1.0])
    years = 730 / 365
    simple, compound = InvestmentValue().calculate_interest({}, prices, 1000.0)
    assert simple == pytest.approx(1000.0 * 0.05 * years)
    assert compound == pytest.approx(1000.0 * (1.05**years - 1))


def test_single_investment_average_annual_investment_accumulates_by_days():
    cfg = {"investment_settings": {"single": {"investment": 365.0}}}
    prices = _prices(["2020-01-01", "2020-01-11", "2020-01-31"], [10.0, 20.0, 40.0])
    out = InvestmentValue().single_investment(cfg, prices)
    # 365 invested: 10 days add 10, 20 more days add 20.
    assert out["average_annual_investment"].tolist() == pytest.approx([0.0, 10.0, 30.0])
    assert out["Units Bought"].tolist() == pytest.approx([36.5, 18.25, 9.125])
    assert out["daily_returns"].iloc[1:].tolist() == pytest.approx([1.0, 1.0])
    assert out["average_days"].tolist() == pytest.approx([0.0, 3650.0, 10950.0])
    assert "investment" not in prices.columns  # input is not changed


def test_save_results_skips_without_analysis_folder(tmp_path, caplog):
    prices = _prices(["2020-01-01"], [1.0])
    InvestmentValue().save_results({}, prices, "x.csv")
    assert "Skipping save_results" in caplog.text
    assert list(tmp_path.iterdir()) == []


def test_save_results_writes_csv(tmp_path):
    prices = _prices(["2020-01-01", "2020-01-02"], [1.0, 2.0])
    cfg = {"Analysis": {"analysis_root_folder": str(tmp_path)}}
    InvestmentValue().save_results(cfg, prices, "single.csv")
    back = pd.read_csv(tmp_path / "single.csv")
    assert back["Close"].tolist() == [1.0, 2.0]
