# SYNTHETIC test fixtures.
"""Per-symbol variance drivers of a projected portfolio (issue #13).

Covers: the covariance matrix against pandas, risk contributions that sum
to the portfolio variance, the closed form for uncorrelated symbols, the
effect of correlation, annualised ranges, ranking, the rendered table and
the refusals. All synthetic returns; no real holdings and no network.
"""

import numpy as np
import pandas as pd
import pytest

from assethold.projection import (
    TRADING_DAYS_PER_YEAR,
    format_variance_drivers_table,
    return_covariance,
    variance_drivers,
)


def _series(values, start="2026-01-01"):
    idx = pd.date_range(start, periods=len(values), freq="D")
    return pd.Series(values, index=idx, dtype=float)


def _two_symbols(n=400, seed=7):
    rng = np.random.default_rng(seed)
    return {
        "AAA": _series(rng.normal(0.0004, 0.02, n)),
        "BBB": _series(rng.normal(0.0002, 0.005, n)),
    }


def test_return_covariance_matches_pandas_on_the_common_dates():
    data = _two_symbols()
    cov = return_covariance(data)
    expected = pd.DataFrame(data).dropna().cov(ddof=1)
    assert list(cov.index) == ["AAA", "BBB"]
    assert np.allclose(cov.values, expected.values, rtol=1e-12, atol=0.0)


def test_covariance_uses_only_dates_every_symbol_has():
    a = _series([0.01, -0.02, 0.03, 0.00, 0.01])
    b = _series([0.00, 0.01, -0.01], start="2026-01-03")
    cov = return_covariance({"AAA": a, "BBB": b})
    expected = pd.DataFrame({"AAA": a, "BBB": b}).dropna().cov(ddof=1)
    assert cov.loc["AAA", "AAA"] == pytest.approx(expected.loc["AAA", "AAA"], rel=1e-12)
    assert cov.shape == (2, 2)


def test_contributions_sum_to_the_portfolio_variance_and_to_one():
    data = _two_symbols()
    weights = {"AAA": 0.3, "BBB": 0.7}
    out = variance_drivers(data, weights=weights)
    total = sum(d["variance_contribution"] for d in out["drivers"])
    assert total == pytest.approx(out["portfolio_variance_daily"], rel=1e-12)
    assert sum(d["variance_share"] for d in out["drivers"]) == pytest.approx(1.0, rel=1e-12)
    assert out["weights"] == {"AAA": 0.3, "BBB": 0.7}


def test_portfolio_variance_matches_the_blended_return_series():
    data = _two_symbols()
    weights = {"AAA": 0.25, "BBB": 0.75}
    out = variance_drivers(data, weights=weights)
    frame = pd.DataFrame(data).dropna()
    blended = frame.values @ np.array([0.25, 0.75])
    assert out["portfolio_variance_daily"] == pytest.approx(np.var(blended, ddof=1), rel=1e-12)
    assert out["portfolio_volatility_annual"] == pytest.approx(
        np.std(blended, ddof=1) * np.sqrt(TRADING_DAYS_PER_YEAR), rel=1e-12
    )


def test_uncorrelated_symbols_match_the_closed_form_shares():
    # Two exactly uncorrelated patterns: cov = 0 by construction.
    a = _series([0.02, -0.02, 0.02, -0.02])
    b = _series([0.01, 0.01, -0.01, -0.01])
    cov = return_covariance({"AAA": a, "BBB": b})
    assert cov.loc["AAA", "BBB"] == pytest.approx(0.0, abs=1e-18)
    w = {"AAA": 0.5, "BBB": 0.5}
    out = variance_drivers({"AAA": a, "BBB": b}, weights=w)
    va, vb = cov.loc["AAA", "AAA"], cov.loc["BBB", "BBB"]
    share_a = 0.25 * va / (0.25 * va + 0.25 * vb)
    shares = {d["symbol"]: d["variance_share"] for d in out["drivers"]}
    assert shares["AAA"] == pytest.approx(share_a, rel=1e-12)
    assert shares["BBB"] == pytest.approx(1.0 - share_a, rel=1e-12)


def test_a_perfectly_correlated_pair_splits_by_weight_times_volatility():
    a = _series([0.01, -0.01, 0.02, -0.02])
    b = _series([0.02, -0.02, 0.04, -0.04])  # exactly 2 x AAA
    out = variance_drivers({"AAA": a, "BBB": b}, weights={"AAA": 0.5, "BBB": 0.5})
    shares = {d["symbol"]: d["variance_share"] for d in out["drivers"]}
    # With r_B = 2 r_A, the portfolio is 1.5 r_A: shares are 0.5/1.5 and 1.0/1.5.
    assert shares["AAA"] == pytest.approx(1.0 / 3.0, rel=1e-12)
    assert shares["BBB"] == pytest.approx(2.0 / 3.0, rel=1e-12)


def test_a_hedge_can_take_a_negative_share():
    a = _series([0.02, -0.02, 0.02, -0.02])
    b = _series([-0.02, 0.02, -0.02, 0.02])  # exact opposite of AAA
    out = variance_drivers({"AAA": a, "BBB": b}, weights={"AAA": 0.75, "BBB": 0.25})
    shares = {d["symbol"]: d["variance_share"] for d in out["drivers"]}
    assert shares["BBB"] < 0.0
    assert shares["AAA"] + shares["BBB"] == pytest.approx(1.0, rel=1e-12)


def test_annual_range_is_the_z_multiple_of_the_annualised_volatility():
    data = _two_symbols()
    out = variance_drivers(data, weights={"AAA": 0.5, "BBB": 0.5}, range_z=1.0)
    frame = pd.DataFrame(data).dropna()
    for d in out["drivers"]:
        sigma_annual = frame[d["symbol"]].std(ddof=1) * np.sqrt(TRADING_DAYS_PER_YEAR)
        assert d["volatility_annual"] == pytest.approx(sigma_annual, rel=1e-12)
        assert d["annual_range_pct"] == pytest.approx(100.0 * sigma_annual, rel=1e-12)


def test_drivers_are_ranked_by_share_and_limited_by_top_n():
    rng = np.random.default_rng(3)
    data = {
        "LOW": _series(rng.normal(0.0, 0.002, 300)),
        "MID": _series(rng.normal(0.0, 0.010, 300)),
        "HIGH": _series(rng.normal(0.0, 0.040, 300)),
    }
    out = variance_drivers(data)
    order = [d["symbol"] for d in out["drivers"]]
    assert order == ["HIGH", "MID", "LOW"]
    assert [d["rank"] for d in out["drivers"]] == [1, 2, 3]
    top = variance_drivers(data, top_n=2)
    assert [d["symbol"] for d in top["drivers"]] == ["HIGH", "MID"]
    assert top["symbols_omitted"] == 1
    # Shares still describe the whole portfolio, so they no longer sum to 1.
    assert top["portfolio_variance_daily"] == pytest.approx(out["portfolio_variance_daily"],
                                                            rel=1e-12)


def test_equal_weights_are_the_default_and_weights_are_normalised():
    data = _two_symbols()
    assert variance_drivers(data)["weights"] == {"AAA": 0.5, "BBB": 0.5}
    out = variance_drivers(data, weights={"AAA": 2.0, "BBB": 2.0})
    assert out["weights"] == {"AAA": 0.5, "BBB": 0.5}


def test_a_zero_weight_symbol_contributes_nothing():
    data = _two_symbols()
    out = variance_drivers(data, weights={"AAA": 1.0, "BBB": 0.0})
    shares = {d["symbol"]: d["variance_share"] for d in out["drivers"]}
    assert shares["BBB"] == pytest.approx(0.0, abs=1e-15)
    assert shares["AAA"] == pytest.approx(1.0, rel=1e-12)


def test_table_lists_each_driver_with_its_range_and_the_caveats():
    data = _two_symbols()
    out = variance_drivers(data, weights={"AAA": 0.3, "BBB": 0.7})
    text = format_variance_drivers_table(out)
    assert "Biggest variance drivers" in text
    for d in out["drivers"]:
        assert d["symbol"] in text
    assert "%" in text
    assert "Caveats:" in text
    assert str(out["observations"]) in text


@pytest.mark.parametrize("bad", [
    {},
    {"AAA": _series([0.01, 0.02])},
])
def test_two_symbols_are_needed_for_a_driver_breakdown(bad):
    with pytest.raises(ValueError):
        variance_drivers(bad)


def test_no_common_dates_is_refused():
    a = _series([0.01, 0.02, 0.03])
    b = _series([0.01, 0.02, 0.03], start="2030-01-01")
    with pytest.raises(ValueError):
        variance_drivers({"AAA": a, "BBB": b})


def test_a_zero_variance_portfolio_is_refused():
    a = _series([0.01, 0.01, 0.01, 0.01])
    b = _series([0.02, 0.02, 0.02, 0.02])
    with pytest.raises(ValueError):
        variance_drivers({"AAA": a, "BBB": b})


@pytest.mark.parametrize("kwargs", [
    {"weights": {"AAA": 0.0, "BBB": 0.0}},
    {"weights": {"AAA": -1.0, "BBB": 1.0}},
    {"top_n": 0},
    {"range_z": 0.0},
    {"range_z": -1.0},
    {"trading_days_per_year": 0},
])
def test_bad_arguments_are_refused(kwargs):
    with pytest.raises(ValueError):
        variance_drivers(_two_symbols(), **kwargs)
