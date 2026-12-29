# SYNTHETIC test fixtures.
"""Unit tests for assethold.signals.dashboard (synthetic price data only)."""

import sys

import numpy as np
import pandas as pd
import pytest

from assethold.signals import dashboard


@pytest.fixture
def real_go(monkeypatch):
    """Real plotly for one test; tests/conftest.py mocks plotly for the suite.

    The mocked entries are removed for the test and restored afterwards,
    and every plotly module imported here is dropped again.
    """
    before = set(sys.modules)
    for name in list(sys.modules):
        if name == "plotly" or name.startswith("plotly."):
            monkeypatch.delitem(sys.modules, name)
    go = pytest.importorskip("plotly.graph_objects")
    monkeypatch.setattr(dashboard, "_require_plotly", lambda: go)
    yield go
    for name in list(sys.modules):
        if (name == "plotly" or name.startswith("plotly.")) and name not in before:
            del sys.modules[name]


@pytest.fixture
def prices(real_go) -> pd.DataFrame:
    """Five synthetic daily bars with indicator columns."""
    return pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=5, freq="D"),
            "open": [10.0, 11.0, 12.0, 11.5, 12.5],
            "high": [11.0, 12.0, 13.0, 12.5, 13.5],
            "low": [9.5, 10.5, 11.5, 11.0, 12.0],
            "close": [10.5, 11.5, 12.5, 12.0, 13.0],
            "sma_20": [10.0, 10.5, 11.0, 11.3, 11.7],
            "rsi_14": [45.0, 55.0, 72.0, 65.0, 28.0],
            "macd": [0.1, 0.2, 0.3, 0.1, -0.1],
            "macd_signal": [0.05, 0.1, 0.2, 0.2, 0.1],
            "macd_histogram": [0.05, 0.1, 0.1, -0.1, np.nan],
        }
    )


class TestPriceChart:
    def test_candlestick_and_present_ma_only(self, prices):
        fig = dashboard.build_price_chart(prices, "SYN", ["sma_20", "ema_50"])
        assert [t.type for t in fig.data] == ["candlestick", "scatter"]
        assert fig.data[1].name == "SMA_20"
        assert list(fig.data[0].close) == [10.5, 11.5, 12.5, 12.0, 13.0]
        assert fig.layout.title.text == "SYN — Price with MA Overlays"
        assert fig.layout.xaxis.rangeslider.visible is False

    def test_no_ma_columns(self, prices):
        fig = dashboard.build_price_chart(prices, "SYN")
        assert len(fig.data) == 1


class TestRsiChart:
    def test_rsi_trace_and_reference_lines(self, prices):
        fig = dashboard.build_rsi_chart(prices, "SYN")
        assert len(fig.data) == 1
        assert fig.data[0].name == "RSI (14)"
        assert [s.y0 for s in fig.layout.shapes] == [70, 30, 50]
        assert list(fig.layout.yaxis.range) == [0, 100]

    def test_missing_rsi_column_keeps_reference_lines(self, prices):
        fig = dashboard.build_rsi_chart(prices, "SYN", rsi_period=9)
        assert len(fig.data) == 0
        assert len(fig.layout.shapes) == 3
        assert fig.layout.title.text == "SYN — RSI (9)"


class TestMacdChart:
    def test_three_traces_and_histogram_colours(self, prices):
        fig = dashboard.build_macd_chart(prices, "SYN")
        assert [t.name for t in fig.data] == ["MACD", "Signal", "Histogram"]
        bar = fig.data[2]
        assert bar.type == "bar"
        assert list(bar.marker.color[:4]) == ["green", "green", "green", "red"]

    def test_missing_histogram_value_is_not_coloured_as_positive(self, prices):
        bar = dashboard.build_macd_chart(prices, "SYN").data[2]
        assert bar.marker.color[4] == "gray"

    def test_no_macd_columns(self, prices):
        fig = dashboard.build_macd_chart(prices[["date", "close"]], "SYN")
        assert len(fig.data) == 0


class TestInsiderTimeline:
    def test_empty_frame(self, real_go):
        fig = dashboard.build_insider_timeline(pd.DataFrame(), "SYN")
        assert len(fig.data) == 0
        assert fig.layout.title.text == "SYN — Insider Activity (no data)"

    def test_buys_and_sells_split(self, real_go):
        df = pd.DataFrame(
            {
                "transaction_date": ["2024-01-02", "2024-01-03", "2024-01-04"],
                "shares": [100, 250, 40],
                "acquired_or_disposed": ["A", "D", "A"],
                "owner_name": ["Synthetic A", "Synthetic B", "Synthetic C"],
            }
        )
        fig = dashboard.build_insider_timeline(df, "SYN")
        assert [t.name for t in fig.data] == ["Buys", "Sells"]
        assert list(fig.data[0].y) == [100, 40]
        assert list(fig.data[1].y) == [250]

    def test_sells_only(self, real_go):
        df = pd.DataFrame(
            {
                "transaction_date": ["2024-01-03"],
                "shares": [250],
                "acquired_or_disposed": ["D"],
                "owner_name": ["Synthetic B"],
            }
        )
        fig = dashboard.build_insider_timeline(df, "SYN")
        assert [t.name for t in fig.data] == ["Sells"]


class TestSaveChart:
    def test_html_written(self, prices, tmp_path):
        out = tmp_path / "sub" / "chart.html"
        dashboard.save_chart(dashboard.build_price_chart(prices, "SYN"), out)
        assert out.exists()
        assert "plotly" in out.read_text(encoding="utf-8").lower()

    def test_unsupported_format_raises_without_creating_folder(self, prices, tmp_path):
        out = tmp_path / "never" / "chart.pdf"
        with pytest.raises(ValueError, match="Unsupported format"):
            dashboard.save_chart(
                dashboard.build_price_chart(prices, "SYN"), out, fmt="pdf"
            )
        assert not out.parent.exists()


def test_require_plotly_hint(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("plotly"):
            raise ImportError("no plotly")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(ImportError, match="pip install plotly"):
        dashboard._require_plotly()
