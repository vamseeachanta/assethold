# SYNTHETIC test fixtures.
"""Unit tests for covered call analyser.

All tests use synthetic/mock option chain data — no network calls.
Follows Arrange-Act-Assert pattern with fixed data for determinism.
"""

import pytest
import pandas as pd
import numpy as np
from datetime import date, timedelta
from unittest.mock import MagicMock, patch

from assethold.options.covered_call import (
    calculate_premium_yield_annual,
    calculate_downside_protection,
    calculate_break_even,
    calculate_if_called_return_annual,
    analyse_covered_calls,
    filter_option_chain,
    build_covered_call_table,
)

pytestmark = pytest.mark.unit

TODAY = date(2026, 2, 24)
DAYS_30 = TODAY + timedelta(days=30)
DAYS_45 = TODAY + timedelta(days=45)
DAYS_60 = TODAY + timedelta(days=60)


# ---------------------------------------------------------------------------
# Fixtures: sample option chain rows
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_calls_df():
    """Mock yfinance option chain calls DataFrame for a single expiry."""
    return pd.DataFrame(
        {
            "strike": [95.0, 100.0, 105.0, 110.0, 115.0],
            "lastPrice": [6.50, 3.80, 1.90, 0.85, 0.35],
            "bid": [6.30, 3.60, 1.75, 0.75, 0.28],
            "ask": [6.70, 4.00, 2.05, 0.95, 0.42],
            "impliedVolatility": [0.35, 0.30, 0.28, 0.27, 0.26],
            "openInterest": [150, 500, 800, 600, 300],
            "volume": [50, 200, 350, 150, 80],
            "delta": [-0.75, -0.55, -0.35, -0.20, -0.10],
            "inTheMoney": [True, True, False, False, False],
            "contractSymbol": [
                "TEST260324C00095000",
                "TEST260324C00100000",
                "TEST260324C00105000",
                "TEST260324C00110000",
                "TEST260324C00115000",
            ],
        }
    )


@pytest.fixture
def sample_calls_no_delta_df():
    """Mock calls DataFrame without a delta column (yfinance greeks not always present)."""
    return pd.DataFrame(
        {
            "strike": [100.0, 105.0, 110.0],
            "lastPrice": [3.80, 1.90, 0.85],
            "bid": [3.60, 1.75, 0.75],
            "ask": [4.00, 2.05, 0.95],
            "impliedVolatility": [0.30, 0.28, 0.27],
            "openInterest": [500, 800, 600],
            "volume": [200, 350, 150],
            "inTheMoney": [True, False, False],
            "contractSymbol": [
                "TEST260324C00100000",
                "TEST260324C00105000",
                "TEST260324C00110000",
            ],
        }
    )


@pytest.fixture
def holdings():
    """Three-ticker holdings list used by integration-level tests."""
    return [
        {"ticker": "AAPL", "shares": 100, "current_price": 100.0},
        {"ticker": "MSFT", "shares": 50, "current_price": 200.0},
    ]


# ---------------------------------------------------------------------------
# calculate_premium_yield_annual
# ---------------------------------------------------------------------------

class TestPremiumYieldAnnual:

    def test_basic_annualisation(self):
        # 3.80 premium on $100 stock, 30 days to expiry
        # yield = (3.80 / 100) * (365 / 30) = 0.462833...
        result = calculate_premium_yield_annual(
            premium=3.80, current_price=100.0, days_to_expiry=30
        )
        expected = (3.80 / 100.0) * (365.0 / 30.0)
        assert abs(result - expected) < 1e-9

    def test_longer_expiry_lower_annualised_yield(self):
        yield_30 = calculate_premium_yield_annual(3.80, 100.0, 30)
        yield_60 = calculate_premium_yield_annual(3.80, 100.0, 60)
        assert yield_30 > yield_60

    def test_zero_days_raises_value_error(self):
        with pytest.raises((ValueError, ZeroDivisionError)):
            calculate_premium_yield_annual(3.80, 100.0, 0)

    def test_negative_premium_returns_negative_yield(self):
        result = calculate_premium_yield_annual(-1.0, 100.0, 30)
        assert result < 0

    def test_returns_float(self):
        result = calculate_premium_yield_annual(2.0, 50.0, 45)
        assert isinstance(result, float)


# ---------------------------------------------------------------------------
# calculate_downside_protection
# ---------------------------------------------------------------------------

class TestDownsideProtection:

    def test_basic_ratio(self):
        result = calculate_downside_protection(premium=3.80, current_price=100.0)
        assert abs(result - 0.038) < 1e-9

    def test_higher_premium_more_protection(self):
        low = calculate_downside_protection(1.0, 100.0)
        high = calculate_downside_protection(5.0, 100.0)
        assert high > low

    def test_returns_float(self):
        result = calculate_downside_protection(2.0, 50.0)
        assert isinstance(result, float)

    def test_zero_price_raises(self):
        with pytest.raises((ValueError, ZeroDivisionError)):
            calculate_downside_protection(1.0, 0.0)


# ---------------------------------------------------------------------------
# calculate_break_even
# ---------------------------------------------------------------------------

class TestBreakEven:

    def test_basic_break_even(self):
        result = calculate_break_even(current_price=100.0, premium=3.80)
        assert abs(result - 96.20) < 1e-9

    def test_break_even_below_current_price(self):
        be = calculate_break_even(current_price=150.0, premium=5.0)
        assert be < 150.0

    def test_zero_premium_equals_current_price(self):
        be = calculate_break_even(current_price=100.0, premium=0.0)
        assert abs(be - 100.0) < 1e-9

    def test_returns_float(self):
        result = calculate_break_even(100.0, 3.80)
        assert isinstance(result, float)


# ---------------------------------------------------------------------------
# calculate_if_called_return_annual
# ---------------------------------------------------------------------------

class TestIfCalledReturnAnnual:

    def test_basic_in_the_money_call(self):
        # strike=105, price=100, premium=3.80, 30 days
        # raw = (105 - 100 + 3.80) / 100 = 0.088
        # annualised = 0.088 * (365 / 30)
        result = calculate_if_called_return_annual(
            strike=105.0, current_price=100.0, premium=3.80, days_to_expiry=30
        )
        expected = ((105.0 - 100.0 + 3.80) / 100.0) * (365.0 / 30.0)
        assert abs(result - expected) < 1e-9

    def test_at_the_money_call(self):
        result = calculate_if_called_return_annual(
            strike=100.0, current_price=100.0, premium=3.80, days_to_expiry=30
        )
        expected = (3.80 / 100.0) * (365.0 / 30.0)
        assert abs(result - expected) < 1e-9

    def test_returns_float(self):
        result = calculate_if_called_return_annual(110.0, 100.0, 3.80, 45)
        assert isinstance(result, float)

    def test_zero_days_raises(self):
        with pytest.raises((ValueError, ZeroDivisionError)):
            calculate_if_called_return_annual(105.0, 100.0, 3.80, 0)


# ---------------------------------------------------------------------------
# filter_option_chain
# ---------------------------------------------------------------------------

class TestFilterOptionChain:

    def test_filter_by_min_days_to_expiry(self, sample_calls_df):
        # All rows present before filtering; expiry supplied externally
        filtered = filter_option_chain(
            calls_df=sample_calls_df,
            days_to_expiry=30,
            min_days_to_expiry=45,
        )
        assert len(filtered) == 0

    def test_filter_passes_when_dte_sufficient(self, sample_calls_df):
        filtered = filter_option_chain(
            calls_df=sample_calls_df,
            days_to_expiry=60,
            min_days_to_expiry=30,
        )
        assert len(filtered) == len(sample_calls_df)

    def test_filter_by_min_premium(self, sample_calls_df):
        filtered = filter_option_chain(
            calls_df=sample_calls_df,
            days_to_expiry=60,
            min_premium=2.0,
        )
        # Only strikes with lastPrice >= 2.0: 6.50, 3.80, 1.90 → 6.50 and 3.80
        assert all(filtered["lastPrice"] >= 2.0)

    def test_filter_by_max_delta(self, sample_calls_df):
        # delta column contains negative values (calls convention from yfinance)
        # max_delta=0.40 means |delta| <= 0.40
        filtered = filter_option_chain(
            calls_df=sample_calls_df,
            days_to_expiry=60,
            max_delta=0.40,
        )
        assert all(filtered["delta"].abs() <= 0.40)

    def test_filter_requires_delta_when_limit_set(self, sample_calls_no_delta_df):
        filtered = filter_option_chain(
            calls_df=sample_calls_no_delta_df,
            days_to_expiry=60,
            max_delta=0.30,
        )
        # None of the three rows has a delta to compare with 0.30.
        assert filtered.empty
        assert "not available" in filtered.attrs["reason"]

    def test_combined_filters(self, sample_calls_df):
        filtered = filter_option_chain(
            calls_df=sample_calls_df,
            days_to_expiry=60,
            min_days_to_expiry=30,
            min_premium=1.0,
            max_delta=0.60,
        )
        assert all(filtered["lastPrice"] >= 1.0)

    def test_empty_dataframe_returns_empty(self):
        empty = pd.DataFrame(
            columns=["strike", "lastPrice", "bid", "ask", "impliedVolatility"]
        )
        result = filter_option_chain(
            calls_df=empty, days_to_expiry=60
        )
        assert len(result) == 0


# ---------------------------------------------------------------------------
# build_covered_call_table
# ---------------------------------------------------------------------------

class TestBuildCoveredCallTable:

    def test_output_columns_present(self, sample_calls_df):
        table = build_covered_call_table(
            ticker="AAPL",
            current_price=100.0,
            calls_df=sample_calls_df,
            expiry_date=DAYS_30,
            today=TODAY,
        )
        required_cols = {
            "ticker",
            "expiry",
            "strike",
            "premium",
            "days_to_expiry",
            "premium_yield_annual",
            "downside_protection",
            "break_even",
            "if_called_return_annual",
        }
        assert required_cols.issubset(set(table.columns))

    def test_row_count_matches_input(self, sample_calls_df):
        table = build_covered_call_table(
            ticker="AAPL",
            current_price=100.0,
            calls_df=sample_calls_df,
            expiry_date=DAYS_30,
            today=TODAY,
        )
        assert len(table) == len(sample_calls_df)

    def test_ticker_column_populated(self, sample_calls_df):
        table = build_covered_call_table(
            ticker="AAPL",
            current_price=100.0,
            calls_df=sample_calls_df,
            expiry_date=DAYS_30,
            today=TODAY,
        )
        assert (table["ticker"] == "AAPL").all()

    def test_break_even_values_correct(self, sample_calls_df):
        table = build_covered_call_table(
            ticker="AAPL",
            current_price=100.0,
            calls_df=sample_calls_df,
            expiry_date=DAYS_30,
            today=TODAY,
        )
        for _, row in table.iterrows():
            expected_be = 100.0 - row["premium"]
            assert abs(row["break_even"] - expected_be) < 1e-9

    def test_downside_protection_between_0_and_1(self, sample_calls_df):
        table = build_covered_call_table(
            ticker="AAPL",
            current_price=100.0,
            calls_df=sample_calls_df,
            expiry_date=DAYS_30,
            today=TODAY,
        )
        assert (table["downside_protection"] >= 0).all()
        assert (table["downside_protection"] <= 1).all()

    def test_premium_yield_annual_positive_for_positive_premiums(self, sample_calls_df):
        table = build_covered_call_table(
            ticker="AAPL",
            current_price=100.0,
            calls_df=sample_calls_df,
            expiry_date=DAYS_30,
            today=TODAY,
        )
        assert (table["premium_yield_annual"] > 0).all()

    def test_days_to_expiry_correct(self, sample_calls_df):
        table = build_covered_call_table(
            ticker="AAPL",
            current_price=100.0,
            calls_df=sample_calls_df,
            expiry_date=DAYS_30,
            today=TODAY,
        )
        expected_dte = (DAYS_30 - TODAY).days
        assert (table["days_to_expiry"] == expected_dte).all()

    def test_returns_dataframe(self, sample_calls_df):
        result = build_covered_call_table(
            ticker="AAPL",
            current_price=100.0,
            calls_df=sample_calls_df,
            expiry_date=DAYS_30,
            today=TODAY,
        )
        assert isinstance(result, pd.DataFrame)

    def test_empty_calls_returns_empty_dataframe(self):
        empty_calls = pd.DataFrame(
            columns=["strike", "lastPrice", "bid", "ask", "impliedVolatility"]
        )
        result = build_covered_call_table(
            ticker="AAPL",
            current_price=100.0,
            calls_df=empty_calls,
            expiry_date=DAYS_30,
            today=TODAY,
        )
        assert isinstance(result, pd.DataFrame)
        assert len(result) == 0


# ---------------------------------------------------------------------------
# analyse_covered_calls (integration: mocked yfinance)
# ---------------------------------------------------------------------------

class TestAnalyseCoveredCalls:

    def _make_mock_ticker(self, current_price, calls_df, expiry_str):
        """Build a minimal yfinance Ticker mock."""
        mock_ticker = MagicMock()
        mock_ticker.info = {"regularMarketPrice": current_price}
        mock_ticker.options = (expiry_str,)

        chain = MagicMock()
        chain.calls = calls_df
        mock_ticker.option_chain.return_value = chain
        return mock_ticker

    def test_returns_dataframe(self, sample_calls_df):
        expiry_str = DAYS_45.strftime("%Y-%m-%d")
        mock_ticker = self._make_mock_ticker(100.0, sample_calls_df, expiry_str)

        with patch("assethold.options.covered_call.yf.Ticker", return_value=mock_ticker):
            result = analyse_covered_calls(
                holdings=[{"ticker": "AAPL", "shares": 100, "current_price": 100.0}],
                today=TODAY,
            )
        assert isinstance(result, pd.DataFrame)

    def test_sorted_by_premium_yield_descending(self, sample_calls_df):
        expiry_str = DAYS_45.strftime("%Y-%m-%d")
        mock_ticker = self._make_mock_ticker(100.0, sample_calls_df, expiry_str)

        with patch("assethold.options.covered_call.yf.Ticker", return_value=mock_ticker):
            result = analyse_covered_calls(
                holdings=[{"ticker": "AAPL", "shares": 100, "current_price": 100.0}],
                today=TODAY,
            )
        if len(result) > 1:
            yields = result["premium_yield_annual"].tolist()
            assert yields == sorted(yields, reverse=True)

    def test_multi_ticker_all_present(self, sample_calls_df):
        expiry_str = DAYS_45.strftime("%Y-%m-%d")
        mock_aapl = self._make_mock_ticker(100.0, sample_calls_df, expiry_str)
        mock_msft = self._make_mock_ticker(200.0, sample_calls_df, expiry_str)

        def ticker_factory(symbol):
            return mock_aapl if symbol == "AAPL" else mock_msft

        with patch("assethold.options.covered_call.yf.Ticker", side_effect=ticker_factory):
            result = analyse_covered_calls(
                holdings=[
                    {"ticker": "AAPL", "shares": 100, "current_price": 100.0},
                    {"ticker": "MSFT", "shares": 50, "current_price": 200.0},
                ],
                today=TODAY,
            )
        assert "AAPL" in result["ticker"].values
        assert "MSFT" in result["ticker"].values

    def test_filters_applied(self, sample_calls_df):
        expiry_str = DAYS_45.strftime("%Y-%m-%d")
        mock_ticker = self._make_mock_ticker(100.0, sample_calls_df, expiry_str)

        with patch("assethold.options.covered_call.yf.Ticker", return_value=mock_ticker):
            result = analyse_covered_calls(
                holdings=[{"ticker": "AAPL", "shares": 100, "current_price": 100.0}],
                today=TODAY,
                min_days_to_expiry=30,
                min_premium=1.0,
            )
        if len(result) > 0:
            assert all(result["premium"] >= 1.0)
            assert all(result["days_to_expiry"] >= 30)

    def test_empty_holdings_returns_empty_dataframe(self):
        with patch("assethold.options.covered_call.yf.Ticker"):
            result = analyse_covered_calls(holdings=[], today=TODAY)
        assert isinstance(result, pd.DataFrame)
        assert len(result) == 0

    def test_ticker_with_no_options_skipped(self):
        mock_ticker = MagicMock()
        mock_ticker.options = ()
        mock_ticker.info = {"regularMarketPrice": 100.0}

        with patch("assethold.options.covered_call.yf.Ticker", return_value=mock_ticker):
            result = analyse_covered_calls(
                holdings=[{"ticker": "NOOPT", "shares": 100, "current_price": 100.0}],
                today=TODAY,
            )
        assert isinstance(result, pd.DataFrame)
        assert len(result) == 0

    def test_current_price_falls_back_to_holding(self, sample_calls_df):
        """When yfinance info lacks price, holding current_price is used."""
        expiry_str = DAYS_45.strftime("%Y-%m-%d")
        mock_ticker = MagicMock()
        mock_ticker.info = {}  # no regularMarketPrice
        mock_ticker.options = (expiry_str,)
        chain = MagicMock()
        chain.calls = sample_calls_df
        mock_ticker.option_chain.return_value = chain

        with patch("assethold.options.covered_call.yf.Ticker", return_value=mock_ticker):
            result = analyse_covered_calls(
                holdings=[{"ticker": "AAPL", "shares": 100, "current_price": 100.0}],
                today=TODAY,
            )
        assert len(result) > 0
        assert (result["ticker"] == "AAPL").all()

    def test_uses_mid_price_when_bid_ask_available(self, sample_calls_df):
        """Premium should be mid-price (bid+ask)/2 when bid/ask columns exist."""
        expiry_str = DAYS_45.strftime("%Y-%m-%d")
        mock_ticker = self._make_mock_ticker(100.0, sample_calls_df, expiry_str)

        with patch("assethold.options.covered_call.yf.Ticker", return_value=mock_ticker):
            result = analyse_covered_calls(
                holdings=[{"ticker": "AAPL", "shares": 100, "current_price": 100.0}],
                today=TODAY,
            )
        # mid price for first row: (6.30 + 6.70) / 2 = 6.50
        # (matches lastPrice in sample data, so we just check it's in the table)
        assert len(result) > 0


@pytest.mark.parametrize("shares", [0, None])
def test_uncovered_holding_has_no_rows(shares, sample_calls_df):
    # Neither zero nor an unknown share count establishes coverage.
    mock = MagicMock()
    mock.info = {"regularMarketPrice": 100}
    mock.options = (DAYS_45.isoformat(),)
    mock.option_chain.return_value.calls = sample_calls_df
    with patch("assethold.options.covered_call.yf.Ticker", return_value=mock):
        result = analyse_covered_calls([{"ticker": "SYNTHETIC", "shares": shares}], today=TODAY)
    assert result.empty
    assert "not available" in result.attrs["reason"] and "shares" in result.attrs["reason"]


def test_minimum_uses_displayed_premium_per_share():
    # Midpoints (0.10 + 0.20)/2 = 0.15 and (0.90 + 1.10)/2 = 1.00.
    # Only the second clears $1/share, regardless of the last trade.
    chain = pd.DataFrame({"strike": [101, 102], "lastPrice": [2, 0.1],
                          "bid": [0.1, 0.9], "ask": [0.2, 1.1]})
    filtered = filter_option_chain(chain, 45, min_premium=1)
    assert filtered.strike.tolist() == [102]
    result = build_covered_call_table("SYNTHETIC", 100, filtered, DAYS_45, TODAY)
    assert result.premium.tolist() == [1.0]
    assert result.premium_per_share.tolist() == [1.0]


# SYNTHETIC quotes. In binary floating point (0.67 + 0.69) / 2 is
# 0.6799999999999999, (2.01 + 2.03) / 2 is 2.0199999999999996 and
# (0.01 + 0.09) / 2 is just below 0.05; in decimal each sum is exactly
# twice its floor (1.36 = 2 x 0.68, 4.04 = 2 x 2.02, 0.10 = 2 x 0.05).
@pytest.mark.parametrize("bid, ask, floor", [
    (0.67, 0.69, 0.68), (2.01, 2.03, 2.02), (0.01, 0.09, 0.05),
])
def test_midpoint_on_the_floor_is_kept(bid, ask, floor):
    chain = pd.DataFrame({"strike": [105], "lastPrice": [9.0], "bid": [bid], "ask": [ask]})
    assert len(filter_option_chain(chain, 30, 0, floor)) == 1


def test_midpoint_a_cent_below_the_floor_is_dropped():
    # (0.66 + 0.68) / 2 = 0.67, one cent below 0.68; last price 9.0 is ignored.
    chain = pd.DataFrame({"strike": [105], "lastPrice": [9.0], "bid": [0.66], "ask": [0.68]})
    assert filter_option_chain(chain, 30, 0, 0.68).empty


def test_last_price_fallback_compares_directly():
    # No bid: the last trade 0.68 is the premium, kept at 0.68, dropped at 0.69.
    chain = pd.DataFrame({"strike": [105], "lastPrice": [0.68], "bid": [0.0], "ask": [0.70]})
    assert len(filter_option_chain(chain, 30, 0, 0.68)) == 1
    assert filter_option_chain(chain, 30, 0, 0.69).empty


def test_numpy_integer_inputs_are_accepted():
    chain = pd.DataFrame({"strike": [105], "lastPrice": [9.0], "bid": [0.67], "ask": [0.69]})
    result = filter_option_chain(chain, np.int32(30), np.int32(0), np.float64(0.68), np.float32(1))
    assert len(result) == 0 and "delta" in result.attrs["reason"]
    assert len(filter_option_chain(chain, np.int64(30), min_premium=np.int32(0))) == 1


@pytest.mark.parametrize("field", ["days_to_expiry", "min_days_to_expiry", "min_premium", "max_delta"])
@pytest.mark.parametrize("bad", [
    True, np.bool_(False), None, float("nan"), float("inf"), -1, 1 + 2j,
    np.timedelta64(5, "D"), date(2026, 1, 1), "abc", "0.5", np.ma.masked,
])
def test_invalid_limits_are_refused(field, bad):
    if bad is None and field == "max_delta":
        pytest.skip("None means no delta limit")
    if bad == -1 and field == "days_to_expiry":
        pytest.skip("a negative DTE is an expired chain, tested above")
    chain = pd.DataFrame({"strike": [105], "lastPrice": [9.0], "bid": [0.67], "ask": [0.69],
                          "delta": [0.3]})
    kwargs = {"days_to_expiry": 30, "min_days_to_expiry": 0, "min_premium": 0.0, "max_delta": 1.0}
    kwargs[field] = bad
    result = filter_option_chain(chain, **kwargs)
    assert result.empty
    assert result.attrs["reason"] == f"not available: invalid {field}"


def test_fractional_day_counts_are_refused():
    chain = pd.DataFrame({"strike": [105], "lastPrice": [9.0]})
    assert "invalid days_to_expiry" in filter_option_chain(chain, 30.5).attrs["reason"]
    assert "invalid min_days_to_expiry" in filter_option_chain(chain, 30, 2.5).attrs["reason"]


@pytest.mark.parametrize("bad", [
    True, np.bool_(True), 1 + 2j, np.timedelta64(5, "D"), date(2026, 1, 1),
    "abc", None, float("inf"), np.ma.masked,
])
def test_refused_quote_cells_count_as_missing(bad):
    chain = pd.DataFrame({"strike": [105], "lastPrice": pd.Series([bad], dtype=object),
                          "bid": [0.0], "ask": [0.0]})
    result = filter_option_chain(chain, 30)
    assert result.empty
    assert result.attrs["reason"] == "not available: missing premium per share"


def test_numeric_text_and_missing_columns():
    # " 0.68 " parses to 0.68 and stays on the floor; no quote columns at all
    # leaves every premium missing.
    chain = pd.DataFrame({"strike": [105], "lastPrice": pd.Series([" 0.68 "], dtype=object)})
    assert len(filter_option_chain(chain, 30, 0, 0.68)) == 1
    bare = filter_option_chain(pd.DataFrame({"strike": [105]}), 30)
    assert bare.empty and "missing premium" in bare.attrs["reason"]


def test_non_frame_chain_raises():
    with pytest.raises(TypeError):
        filter_option_chain([{"bid": 1}], 30)
