# SYNTHETIC portfolio inputs.
"""Multi-symbol Monte Carlo paths from the covariance matrix (issue #13).

Comparators are closed forms worked by hand or properties of the multivariate
normal model, never values read back from the function under test:

* zero-variance histories give the buy-and-hold value sum_i w_i (1 + r_i)^T and
  the daily-rebalanced value (sum_i w_i (1 + r_i))^T;
* with one symbol the model is the single-series GBM of ``simulate_paths``;
* the one-step log returns of many paths recover the mean vector and the
  sample covariance matrix of the historical log returns;
* two identical symbols (correlation 1, a singular covariance matrix) move
  together on every path.

All series are SYNTHETIC (seeded random draws). No network access.
"""

import math

import numpy as np
import pandas as pd
import pytest

from assethold.projection import (
    project_portfolio_value,
    simulate_paths,
    simulate_portfolio_paths,
)


@pytest.fixture
def two_symbols():
    rng = np.random.default_rng(11)
    z = rng.normal(size=(500, 2))
    # Correlated synthetic daily returns: vol 1 % and 2 %, correlation 0.6.
    a = 0.0004 + 0.01 * z[:, 0]
    b = 0.0002 + 0.02 * (0.6 * z[:, 0] + 0.8 * z[:, 1])
    idx = pd.bdate_range("2020-01-01", periods=500)
    return {"AAA": pd.Series(a, index=idx), "BBB": pd.Series(b, index=idx)}


def _constant(rate, n=40):
    return pd.Series(np.full(n, rate), index=pd.bdate_range("2021-01-01", periods=n))


def test_zero_variance_buy_and_hold_matches_hand_value():
    returns = {"A": _constant(0.001), "B": _constant(-0.0005)}
    out = simulate_portfolio_paths(
        returns, horizon_days=10, n_paths=3, seed=0, start_value=100.0,
        weights={"A": 0.75, "B": 0.25},
    )
    expected = 100.0 * (0.75 * 1.001 ** 10 + 0.25 * 0.9995 ** 10)
    assert out["paths"].shape == (3, 11)
    assert np.allclose(out["paths"][:, -1], expected, rtol=1e-12)
    assert np.allclose(out["paths"][:, 0], 100.0)


def test_zero_variance_daily_rebalance_matches_hand_value():
    returns = {"A": _constant(0.001), "B": _constant(-0.0005)}
    out = simulate_portfolio_paths(
        returns, horizon_days=10, n_paths=2, seed=0, start_value=100.0,
        weights={"A": 0.75, "B": 0.25}, rebalance="daily",
    )
    expected = 100.0 * (0.75 * 1.001 + 0.25 * 0.9995) ** 10
    assert np.allclose(out["paths"][:, -1], expected, rtol=1e-12)


def test_one_symbol_is_the_single_series_gbm(two_symbols):
    single = simulate_paths(two_symbols["AAA"], horizon_days=20, n_paths=50, seed=3, model="gbm")
    multi = simulate_portfolio_paths({"AAA": two_symbols["AAA"]}, horizon_days=20, n_paths=50, seed=3)
    assert np.allclose(multi["paths"], single, rtol=1e-12)


def test_one_step_log_returns_recover_mean_and_covariance(two_symbols):
    out = simulate_portfolio_paths(two_symbols, horizon_days=1, n_paths=200_000, seed=5)
    hist = np.log1p(pd.DataFrame(two_symbols).dropna().values)
    sim = np.log(out["symbol_growth"][:, -1, :])  # (n_paths, n_symbols) one-step log growth
    target_cov = np.cov(hist, rowvar=False, ddof=1)
    assert np.allclose(np.cov(sim, rowvar=False), target_cov, rtol=0.02, atol=2e-7)
    assert np.allclose(sim.mean(axis=0), hist.mean(axis=0), atol=3 * math.sqrt(target_cov[1, 1] / 200_000))
    assert out["symbols"] == ["AAA", "BBB"]
    assert np.allclose(out["log_covariance"], target_cov, rtol=1e-12)


def test_identical_symbols_move_together_with_a_singular_covariance(two_symbols):
    a = two_symbols["AAA"]
    out = simulate_portfolio_paths({"X": a, "Y": a.copy()}, horizon_days=30, n_paths=20, seed=1)
    growth = out["symbol_growth"]
    assert np.allclose(growth[:, :, 0], growth[:, :, 1], rtol=1e-9)


def test_seed_reproducible_and_weights_normalised(two_symbols):
    a = simulate_portfolio_paths(two_symbols, horizon_days=15, n_paths=10, seed=9, weights={"AAA": 3, "BBB": 1})
    b = simulate_portfolio_paths(two_symbols, horizon_days=15, n_paths=10, seed=9, weights={"AAA": 0.75, "BBB": 0.25})
    assert np.array_equal(a["paths"], b["paths"])
    assert a["weights"] == {"AAA": 0.75, "BBB": 0.25}


def test_project_portfolio_value_bands_are_ordered(two_symbols):
    res = project_portfolio_value(two_symbols, horizon_days=252, start_value=1000.0, n_paths=2000, seed=2)
    assert res.terminal[10.0] < res.terminal[50.0] < res.terminal[90.0]
    assert res.model == "mvn_gbm"
    assert res.meta["symbols"] == ["AAA", "BBB"]
    assert res.meta["rebalance"] == "none"
    assert res.sample_paths.shape == (50, 253)


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"weights": {"AAA": -1.0, "BBB": 2.0}}, "must not be negative"),
        ({"weights": {"AAA": 0.0, "BBB": 0.0}}, "positive"),
        ({"rebalance": "monthly"}, "rebalance"),
        ({"horizon_days": 0}, "horizon_days"),
    ],
)
def test_bad_inputs_are_refused(two_symbols, kwargs, message):
    args = {"horizon_days": 5, "n_paths": 4, "seed": 0, **kwargs}
    with pytest.raises(ValueError, match=message):
        simulate_portfolio_paths(two_symbols, **args)


def test_too_few_common_dates_is_refused():
    a = pd.Series([0.01], index=pd.bdate_range("2022-01-03", periods=1))
    b = pd.Series([0.02], index=pd.bdate_range("2022-01-04", periods=1))
    with pytest.raises(ValueError, match="common dated observations"):
        simulate_portfolio_paths({"A": a, "B": b}, horizon_days=5, n_paths=2, seed=0)


def test_outlook_caveat_states_daily_rebalancing(two_symbols):
    from assethold.projection import format_outlook_table

    held = project_portfolio_value(two_symbols, horizon_days=63, start_value=100.0, n_paths=200, seed=4)
    daily = project_portfolio_value(two_symbols, horizon_days=63, start_value=100.0, n_paths=200, seed=4,
                                    rebalance="daily")
    held_text = format_outlook_table({"3-month": held})
    daily_text = format_outlook_table({"3-month": daily})
    assert "- Projection assumes current positions held unchanged\n" in held_text
    assert "held unchanged" not in daily_text
    assert "- Projection rebalances to the starting weights every trading day" in daily_text
