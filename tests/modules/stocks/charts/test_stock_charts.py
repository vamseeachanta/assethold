# SYNTHETIC test fixtures.
"""Stock chart builders on synthetic data, with the real plotly package (#14).

``tests/conftest.py`` replaces plotly with a mock for the whole session, so
the ``charts`` fixture loads the installed plotly and a fresh copy of
``assethold.modules.stocks.charts`` for each test and restores the mocked
modules afterwards. Every frame below is SYNTHETIC: made-up tickers, dates,
prices and share counts.
"""

import importlib
import json
import sys

import pandas as pd
import pytest

_RELOADED = ("plotly", "_plotly_utils", "assethold.modules.stocks.charts")


@pytest.fixture
def charts():
    saved = dict(sys.modules)
    for name in list(sys.modules):
        if name.startswith(_RELOADED):
            del sys.modules[name]
    try:
        go = importlib.import_module("plotly.graph_objects")
        if not hasattr(go.Figure, "to_plotly_json"):
            pytest.skip("plotly is not installed")
        yield importlib.import_module("assethold.modules.stocks.charts")
    finally:
        for name in list(sys.modules):
            if name.startswith(_RELOADED):
                del sys.modules[name]
        sys.modules.update({k: v for k, v in saved.items() if k.startswith(_RELOADED)})


TICKER = "SYN"


def _ta():
    return pd.DataFrame(
        {
            "Date": pd.date_range("2024-01-01", periods=4, freq="D"),
            "Close": [10.0, 11.0, 12.0, 11.5],
            "50_day_rolling": [9.0, 9.5, 10.0, 10.5],
            "volume_obv": [100.0, 250.0, 175.0, 300.0],
            "volume_cmf": [0.1, -0.2, 0.05, 0.3],
        }
    )


def _insider_frames():
    buy = pd.DataFrame(
        {
            "Date": pd.to_datetime(["2024-01-02"]),
            "Cost": [11.0],
            "#Shares": [500],
            "#Shares Total": [1500],
        }
    )
    sell = pd.DataFrame(
        {
            "Date": pd.to_datetime(["2024-01-03"]),
            "Cost": [12.0],
            "#Shares": [200],
            "start_shares": [800],
        }
    )
    return buy, sell


def test_price_chart_returns_json_with_the_present_columns(charts):
    fig = json.loads(charts.PriceCharts.create_price_chart({"ta": _ta(), "ticker": TICKER}))
    assert [t["name"] for t in fig["data"]] == ["Close", "50 day avg."]
    assert fig["data"][0]["y"] == [10.0, 11.0, 12.0, 11.5]
    assert fig["data"][0]["x"][0].startswith("2024-01-01")
    assert fig["layout"]["title"]["text"] == "Stock Price Timeline: SYN"


@pytest.mark.parametrize(
    "method", ["create_volume_on_balance", "create_ob_volume_chart"]
)
def test_on_balance_volume_charts_plot_the_obv_column(charts, method):
    fig = json.loads(getattr(charts.PriceCharts, method)({"ta": _ta(), "ticker": TICKER}))
    assert fig["data"][0]["name"] == "On Balance Volume"
    assert fig["data"][0]["x"] == [0, 1, 2, 3]
    assert fig["data"][0]["y"] == [100.0, 250.0, 175.0, 300.0]


def test_volume_all_chart_skips_absent_indicator_columns(charts):
    fig = json.loads(charts.PriceCharts.create_volume_all_chart({"ta": _ta(), "ticker": TICKER}))
    assert fig["data"] == []
    assert fig["layout"]["title"]["text"] == "Volume Indicators: SYN"


def test_money_flow_chart_plots_the_cmf_column(charts):
    fig = json.loads(charts.TechnicalCharts.create_cfm_chart({"ta": _ta(), "ticker": TICKER}))
    assert [t["name"] for t in fig["data"]] == ["Chaikin Money Flow"]
    assert fig["data"][0]["y"] == [0.1, -0.2, 0.05, 0.3]
    assert fig["layout"]["title"]["text"] == "Money Flow : SYN"


def test_call_analysis_chart_groups_bars_by_strike(charts):
    calls = pd.DataFrame(
        {
            "expirationDate": ["2025-01-17", "2025-02-21", "2025-01-17"],
            "effectiveValuePerShare": [1.5, 2.0, 0.75],
            "strike": [100.0, 100.0, 110.0],
        }
    )
    fig = json.loads(
        charts.TechnicalCharts.create_call_analysis_chart(
            {"ticker": TICKER, "df_call_analysis": calls}
        )
    )
    assert [t["name"] for t in fig["data"]] == ["100.0", "110.0"]
    assert fig["data"][0]["y"] == [1.5, 2.0]
    assert fig["data"][1]["x"] == ["2025-01-17"]
    assert fig["layout"]["barmode"] == "group"


def test_institution_volume_chart_scales_bubbles_to_the_largest_holding(charts):
    holders = pd.DataFrame(
        {
            "end_date": pd.to_datetime(["2024-03-31", "2024-06-30"]),
            "Shares": [1000, 4000],
            "Holder": ["Fund A", "Fund B"],
        }
    )
    fig = json.loads(
        charts.InstitutionalCharts.create_institution_volume_chart(
            {"ticker": TICKER, "df_institutional_holders": holders}
        )
    )
    marker = fig["data"][0]["marker"]
    assert marker["size"] == [1000, 4000]
    # sizeref = 2 * max / sizemax**2 with sizemax 40 px: 2 * 4000 / 1600 = 5.0
    assert marker["sizeref"] == pytest.approx(5.0)
    assert fig["data"][0]["text"] == ["Fund A", "Fund B"]


def test_insider_chart_combines_buy_sell_and_price_from_the_first_trade(charts):
    buy, sell = _insider_frames()
    fig = json.loads(
        charts.InsiderCharts.create_insider_chart(
            {"ticker": TICKER, "ta": _ta(), "df_insider_buy": buy, "df_insider_sell": sell}
        )
    )
    price = fig["data"][-1]
    assert price["name"] == "Share Price, Close"
    # The price line starts at the first insider trade, 2024-01-02.
    assert price["y"] == [11.0, 12.0, 11.5]
    assert len(fig["data"]) == 3


def test_insider_by_relation_chart_returns_a_dict_with_the_ratio_line(charts):
    df = pd.DataFrame({"Relationship": ["Director", "Officer"], "Share Holding Ratio": [1.2, 0.8]})
    fig = charts.InsiderCharts.create_insider_by_relation_chart(
        {"ticker": TICKER, "df_insider_by_relation": df}
    )
    assert list(fig["data"][0]["y"]) == [1.2, 0.8]
    assert fig["layout"]["shapes"][0]["y0"] == 1
