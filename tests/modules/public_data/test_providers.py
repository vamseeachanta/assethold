"""Offline tests for the free public data providers (issue #42).

Every fixture below is SYNTHETIC: it copies the column layout of the public
CSV endpoints, but its numbers are made up for the test. No test reaches the
network; each provider takes an injected ``fetch_text`` callable.
"""

from __future__ import annotations

import math

import pandas as pd
import pytest

from assethold.modules.public_data import (
    FixturePriceProvider,
    FixtureSeriesProvider,
    FredSeriesProvider,
    PriceProvider,
    SeriesProvider,
    StooqPriceProvider,
    cached_prices,
    cached_series,
    parse_fred_csv,
    parse_stooq_csv,
)

# SYNTHETIC: FRED fredgraph.csv layout (current header) with one missing value.
FRED_CSV = """observation_date,CPIAUCSL
2020-01-01,100.0
2020-02-01,.
2020-03-01,102.5
"""

# SYNTHETIC: older FRED header, "DATE".
FRED_CSV_OLD_HEADER = """DATE,DGS10
2021-06-01,1.50
2021-06-02,1.55
"""

# SYNTHETIC: Stooq daily CSV layout.
STOOQ_CSV = """Date,Open,High,Low,Close,Volume
2024-01-02,10.0,11.0,9.5,10.5,1000
2024-01-03,10.5,11.5,10.0,11.0,1100
"""


class TestParseFred:
    def test_values_and_index(self):
        s = parse_fred_csv(FRED_CSV, "CPIAUCSL")
        assert list(s.index) == list(pd.to_datetime(["2020-01-01", "2020-02-01", "2020-03-01"]))
        assert s.iloc[0] == 100.0
        assert math.isnan(s.iloc[1])  # FRED writes "." for a missing value
        assert s.iloc[2] == 102.5
        assert s.name == "CPIAUCSL"

    def test_old_date_header(self):
        s = parse_fred_csv(FRED_CSV_OLD_HEADER, "DGS10")
        assert s.loc["2021-06-02"] == 1.55

    def test_wrong_series_column_is_refused(self):
        with pytest.raises(ValueError, match="DGS10"):
            parse_fred_csv(FRED_CSV, "DGS10")

    def test_html_reply_is_refused(self):
        with pytest.raises(ValueError):
            parse_fred_csv("<html>error</html>", "CPIAUCSL")


class TestParseStooq:
    def test_ohlcv_frame(self):
        df = parse_stooq_csv(STOOQ_CSV)
        assert list(df.columns) == ["Date", "Open", "High", "Low", "Close", "Volume"]
        assert df["Close"].tolist() == [10.5, 11.0]
        assert df["Date"].iloc[0] == pd.Timestamp("2024-01-02")

    def test_no_data_reply_is_refused(self):
        with pytest.raises(ValueError, match="no data"):
            parse_stooq_csv("No data")


class TestFredProvider:
    def test_builds_no_key_url_and_filters_dates(self):
        seen = []

        def fetch(url: str) -> str:
            seen.append(url)
            return FRED_CSV

        p = FredSeriesProvider(fetch_text=fetch)
        s = p.get_series("CPIAUCSL", start="2020-02-01")
        assert seen == ["https://fred.stlouisfed.org/graph/fredgraph.csv?id=CPIAUCSL"]
        assert "api_key" not in seen[0]
        assert list(s.index) == list(pd.to_datetime(["2020-02-01", "2020-03-01"]))
        assert isinstance(p, SeriesProvider)

    def test_series_id_is_validated(self):
        p = FredSeriesProvider(fetch_text=lambda url: FRED_CSV)
        with pytest.raises(ValueError):
            p.get_series("CPI&x=1")


class TestStooqProvider:
    def test_builds_url_and_filters_dates(self):
        seen = []

        def fetch(url: str) -> str:
            seen.append(url)
            return STOOQ_CSV

        p = StooqPriceProvider(fetch_text=fetch)
        df = p.get_daily_prices("SPY.US", end="2024-01-02")
        assert seen == ["https://stooq.com/q/d/l/?s=spy.us&i=d"]
        assert df["Close"].tolist() == [10.5]
        assert isinstance(p, PriceProvider)


class TestFixtureProviders:
    def test_fixture_series_and_missing(self):
        s = pd.Series([1.0, 2.0], index=pd.to_datetime(["2020-01-01", "2021-01-01"]))
        p = FixtureSeriesProvider({"X": s})
        assert p.get_series("X", end="2020-06-30").tolist() == [1.0]
        with pytest.raises(KeyError):
            p.get_series("Y")

    def test_fixture_prices(self):
        p = FixturePriceProvider({"ABC": parse_stooq_csv(STOOQ_CSV)})
        assert p.get_daily_prices("abc")["Close"].iloc[-1] == 11.0


class _FakeCache:
    def __init__(self):
        self.store = {}

    def get(self, key, default=None):
        return self.store.get(key, default)

    def set(self, key, value, expire=None):
        self.store[key] = value


class TestCacheFallback:
    """The cache-fallback behaviour of the stock path, kept on the new providers."""

    def test_series_cache_hit_skips_fetch(self, monkeypatch):
        cache = _FakeCache()
        monkeypatch.setattr("assethold.modules.stocks.cache.get_cache", lambda: cache)
        calls = []

        def fetch(url):
            calls.append(url)
            return FRED_CSV

        p = FredSeriesProvider(fetch_text=fetch)
        first = cached_series(p, "CPIAUCSL")
        second = cached_series(p, "CPIAUCSL")
        assert len(calls) == 1
        pd.testing.assert_series_equal(first, second)

    def test_series_falls_back_when_primary_fails(self, monkeypatch):
        monkeypatch.setattr("assethold.modules.stocks.cache.get_cache", lambda: None)

        def broken(url):
            raise OSError("network refused")

        fallback = FixtureSeriesProvider(
            {"CPIAUCSL": pd.Series([5.0], index=pd.to_datetime(["2020-01-01"]))}
        )
        s = cached_series(FredSeriesProvider(fetch_text=broken), "CPIAUCSL", fallback=fallback)
        assert s.tolist() == [5.0]

    def test_prices_raise_when_all_fail(self, monkeypatch):
        monkeypatch.setattr("assethold.modules.stocks.cache.get_cache", lambda: None)

        def broken(url):
            raise OSError("network refused")

        with pytest.raises(OSError):
            cached_prices(StooqPriceProvider(fetch_text=broken), "SPY.US")


def test_default_fetcher_sends_a_product_version_user_agent(monkeypatch):
    # FRED drops requests whose User-Agent is a bare token such as
    # "assethold-public-data" (read timeout, 25 Dec 2026) and answers
    # "product/version (+url)". The default fetcher must send that form.
    import re
    import urllib.request

    from assethold.modules.public_data import providers

    seen = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"observation_date,X\n2000-01-01,1\n"

    def fake_urlopen(req, timeout):
        seen["ua"] = req.get_header("User-agent")
        return _Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    providers.urllib_fetch_text("https://fred.stlouisfed.org/graph/fredgraph.csv?id=X")
    assert re.match(r"^assethold/\d+\.\d+(\.\d+)? \(\+https://\S+\)$", seen["ua"])
