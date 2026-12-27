# ABOUTME: Unit tests for the StockAnalysis router, 200-day trend months, 52-week checks and plot helpers (#14).
# ABOUTME: SYNTHETIC prices only: straight-line daily closes ending today, no network and no files kept.

from __future__ import annotations

import os
from unittest.mock import Mock

import matplotlib

matplotlib.use("Agg")

import pandas as pd  # noqa: E402
import pytest  # noqa: E402

from assethold.modules.stocks import stock_analysis as sa_module  # noqa: E402
from assethold.modules.stocks.stock_analysis import StockAnalysis  # noqa: E402


def _prices(start: float, stop: float, days: int = 400) -> pd.DataFrame:
    """SYNTHETIC daily closes on a straight line from start to stop, the last row today."""
    end = pd.Timestamp.now().normalize()
    dates = pd.date_range(end=end, periods=days, freq="D")
    step = (stop - start) / (days - 1)
    close = [start + step * i for i in range(days)]
    df = pd.DataFrame({"Date": dates, "Close": close})
    for window in (50, 150, 200):
        df[f"{window}_day_rolling"] = df["Close"].rolling(window).mean()
    return df


@pytest.fixture
def analysis():
    return StockAnalysis(cfg={}, portfolio=Mock(), investment_value=Mock(), investment_value_ffn=Mock())


@pytest.fixture
def rising():
    return _prices(100.0, 200.0)


@pytest.fixture
def falling():
    return _prices(200.0, 100.0)


class TestRouter:
    def test_portfolio_branch_delegates_and_records_status(self, analysis):
        cfg = {"basename": "case", "analysis": {"portfolio": True}}
        analysis.portfolio.router.return_value = cfg
        out_cfg, out = analysis.router(cfg, data={})
        analysis.portfolio.router.assert_called_once_with(cfg)
        assert out == {}
        assert out_cfg["case"]["analysis"]["status"] == {}

    @pytest.mark.parametrize("key, attr", [("investment", "iv"), ("ffn", "ivf")])
    def test_value_branches_get_the_daily_data(self, analysis, rising, key, attr):
        cfg = {"basename": "case", "analysis": {key: True}}
        getattr(analysis, attr).router.return_value = cfg
        analysis.router(cfg, data={"daily": {"data": rising}})
        args = getattr(analysis, attr).router.call_args.args
        assert args[0] is cfg and args[1] is rising

    def test_no_analysis_requested_raises(self, analysis):
        with pytest.raises(Exception, match="Analysis not requested"):
            analysis.router({"basename": "case", "analysis": {}}, data={})

    def test_breakout_branch_filters_by_period_and_returns_seven_checks(self, analysis, rising, monkeypatch):
        seen = {}

        def fake_breakout(cfg, daily_data):
            seen["rows"] = len(daily_data)
            return cfg, {"data": [], "status": True}

        monkeypatch.setattr(analysis, "breakout_trend_analysis", fake_breakout)
        cfg = {"basename": "case", "analysis": {"breakout": True}, "data": {"period": "30d"}}
        out_cfg, out = analysis.router(cfg, data={"daily": {"data": rising.copy()}})
        # Dates strictly later than now - 30 days: the last 29 or 30 daily rows.
        assert 29 <= seen["rows"] <= 30
        assert out["data"]["breakout_trend"]["status"] is True
        assert out_cfg["case"]["analysis"]["status"] == {"breakout_trend": True}


class TestTrendMonths:
    def test_steady_rise_counts_the_full_window(self, analysis, rising):
        # 400 days of rise: every half-month window up to 10 half months has a rising 200-day avg.
        assert analysis.get_200_moving_up_for_n_mo(rising) == 4.5
        assert analysis.check_if_200_moving_up_for_1mo(rising) == [
            "200 day avg. uptrend for 1 mo [n mo.]", "True [4.5 mo.]"]

    def test_fall_gives_zero_months(self, analysis, falling):
        assert analysis.get_200_moving_up_for_n_mo(falling) == 0.0
        assert analysis.check_if_200_moving_up_for_1mo(falling)[1] == "False [0.0 mo.]"

    def test_short_history_stops_at_the_first_row(self, analysis):
        short = _prices(100.0, 110.0, days=20)
        # The first half-month window starts before the first row, so the count is 0.
        assert analysis.get_200_moving_up_for_n_mo(short) == 0.0


class TestSingleRowChecks:
    def test_single_row_variants_match_the_last_row(self, analysis, rising):
        row = rising.iloc[-1]
        assert analysis.check_if_price_above_150_and_200_moving(row, is_single_row=True)[1]
        assert analysis.check_if_150_moving_above_200_moving(row, is_single_row=True)[1]
        assert analysis.check_if_50_day_above_150_and_200_moving(row, is_single_row=True)[1]
        description, value = analysis.check_if_price_above_50_moving(row, is_single_row=True)
        expected = round(row["Close"] - row["50_day_rolling"], 1)
        assert description == "Price Above 50 day avg. [x; y %]"
        assert value == f"True [{expected}; {round((row['Close'] - row['50_day_rolling']) / row['50_day_rolling'] * 100, 0)}%]"

    def test_missing_averages_count_as_pass_and_zero(self, analysis):
        row = pd.Series({"Close": 10.0, "50_day_rolling": float("nan"),
                         "150_day_rolling": float("nan"), "200_day_rolling": float("nan")})
        assert analysis.check_if_price_above_150_and_200_moving(row, is_single_row=True)[1] is True
        assert analysis.check_if_150_moving_above_200_moving(row, is_single_row=True)[1] is True
        assert analysis.check_if_50_day_above_150_and_200_moving(row, is_single_row=True)[1] is True
        assert analysis.check_if_price_above_50_moving(row, is_single_row=True)[1] == "False [0; 0%]"


class TestFiftyTwoWeek:
    def test_rise_is_far_above_the_low_and_at_the_high(self, analysis, rising):
        low = rising[rising["Date"] > pd.Timestamp.now() - pd.Timedelta(days=365)]["Close"].min()
        pct = round((200.0 / low - 1) * 100, 0)
        assert analysis.check_if_price_above_1p3_52wk_low(rising) == [
            "Price 30% Above 52 wk low [% Above]", f"True [{pct} %]"]
        assert analysis.check_if_price_near_52wk_high_range(rising) == [
            "Price within 25% of 52 wk high range [% value]", "True [0.0 %]"]

    def test_fall_is_at_the_low_and_far_below_the_high(self, analysis, falling):
        assert analysis.check_if_price_above_1p3_52wk_low(falling)[1] == "False [0.0 %]"
        high = falling[falling["Date"] > pd.Timestamp.now() - pd.Timedelta(days=365)]["Close"].max()
        pct = round((100.0 / high - 1) * 100, 0)
        assert analysis.check_if_price_near_52wk_high_range(falling)[1] == f"False [{pct} %]"


class TestPlotHelpers:
    def test_trend_helper_at_the_last_and_out_of_range_index(self, analysis, rising):
        last = len(rising) - 1
        assert analysis.breakout_plot_helper(rising, last) == ["200 day avg. uptrend for 1 mo [n mo.]", True]
        assert analysis.breakout_plot_helper(rising, len(rising))[1] is False

    def test_52_week_helpers_at_the_last_index(self, analysis, rising, falling):
        last = len(rising) - 1
        assert analysis.breakout_plot_helper_2(rising, last)[1]
        assert not analysis.breakout_plot_helper_2(falling, last)[1]
        assert analysis.breakout_plot_helper_3(rising, last)[1]
        assert not analysis.breakout_plot_helper_3(falling, last)[1]

    def test_plot_name_path(self, analysis):
        cfg = {"Analysis": {"file_name": "case.png", "result_folder": "results"}}
        assert analysis.get_plot_name_path(cfg) == [os.path.join("results", "Plot", "case.png")]


def test_breakout_trend_analysis_builds_seven_rows_and_saves_one_plot(analysis, rising, monkeypatch, tmp_path):
    saved = []
    monkeypatch.setattr(sa_module.plt, "savefig", lambda path, dpi: saved.append((path, dpi)))
    # plot_breakout_trend writes its CSV under the run's result folder, in Data/ next to Plot/,
    # and creates that folder; nothing is written under tests/ (#14).
    monkeypatch.chdir(tmp_path)
    csv_dir = tmp_path / "results" / "Data"
    cfg = {"Analysis": {"file_name": "case.png", "result_folder": "results"}, "input": {"ticker": "SYNTH"}}
    _, trend = analysis.breakout_trend_analysis(cfg, rising.tail(250).reset_index(drop=True))
    assert trend["status"] is True
    assert [row["Description"] for row in trend["data"]] == [
        "Price Above 150 & 200 day avgs.",
        "150 day avg. above 200 day avg.",
        "200 day avg. uptrend for 1 mo [n mo.]",
        "50 day avg. Above 150 & 200 day avgs.",
        "Price Above 50 day avg. [x; y %]",
        "Price 30% Above 52 wk low [% Above]",
        "Price within 25% of 52 wk high range [% value]",
    ]
    assert saved == [(os.path.join("results", "Plot", "case.png"), 800)]
    assert not (tmp_path / "tests").exists()
    trend_csv = pd.read_csv(csv_dir / "breakout_trend_SYNTH.csv")
    assert len(trend_csv) == 250
    # The last row of a steady 400-day rise passes all seven checks.
    assert trend_csv["no_of_fails"].iloc[-1] == 0
    assert trend_csv["plot_color"].iloc[-1] == "green"
