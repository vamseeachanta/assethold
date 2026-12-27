"""Regime-aware sampling in the multi-symbol projection: one shared window per path (#13).

With ``window_days`` each simulated path first draws one contiguous window of
the common dated history, and the mean vector and covariance matrix of that
path come from that window only. The window is shared across the symbols, so a
crash day reaches every symbol of the paths whose window holds it.

Comparators are properties worked by hand, not values read back from the
function under test:

* a one-day window has zero covariance, so every step of a path repeats the
  log returns of one dated row, the same row for every symbol;
* a window as long as the history is the plain model with the same draws;
* with one symbol the model is the windowed single-series GBM of
  ``simulate_paths``.

All series are SYNTHETIC (seeded random draws). No network access.
"""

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
    rng = np.random.default_rng(21)
    z = rng.normal(size=(120, 2))
    a = 0.0004 + 0.01 * z[:, 0]
    b = 0.0002 + 0.02 * (0.6 * z[:, 0] + 0.8 * z[:, 1])
    idx = pd.bdate_range("2020-01-01", periods=120)
    return {"AAA": pd.Series(a, index=idx), "BBB": pd.Series(b, index=idx)}


def test_one_day_window_repeats_one_shared_dated_row(two_symbols):
    out = simulate_portfolio_paths(two_symbols, horizon_days=6, n_paths=40, seed=4,
                                   window_days=1)
    history = np.log1p(np.column_stack([two_symbols["AAA"].values, two_symbols["BBB"].values]))
    step_log = np.diff(np.log(out["symbol_growth"]), axis=1)   # (paths, steps, symbols)
    for path in step_log:
        # Every step repeats the first: zero covariance in a one-row window.
        assert np.allclose(path, path[0], rtol=0, atol=1e-12)
        # Both symbols take the same dated row.
        rows = np.flatnonzero(np.all(np.isclose(history, path[0], rtol=0, atol=1e-12), axis=1))
        assert rows.size == 1
    assert out["window_days"] == 1
    assert out["window_first"].shape == (40,)


def test_window_over_whole_history_matches_no_window(two_symbols):
    plain = simulate_portfolio_paths(two_symbols, horizon_days=5, n_paths=7, seed=9)
    whole = simulate_portfolio_paths(two_symbols, horizon_days=5, n_paths=7, seed=9,
                                     window_days=120)
    assert np.array_equal(plain["paths"], whole["paths"])
    assert whole["window_days"] is None and whole["window_first"] is None


def test_one_symbol_window_matches_single_series_gbm(two_symbols):
    single = {"AAA": two_symbols["AAA"]}
    multi = simulate_portfolio_paths(single, horizon_days=8, n_paths=25, seed=13,
                                     start_value=100.0, window_days=30)
    gbm = simulate_paths(two_symbols["AAA"].values, horizon_days=8, n_paths=25, model="gbm",
                         seed=13, start_value=100.0, window_days=30)
    assert np.allclose(multi["paths"], gbm, rtol=1e-12)


def test_window_stays_inside_the_common_history(two_symbols):
    out = simulate_portfolio_paths(two_symbols, horizon_days=2, n_paths=500, seed=2,
                                   window_days=100)
    first = out["window_first"]
    assert first.min() >= 0 and first.max() <= 120 - 100


@pytest.mark.parametrize("bad", [0, 121, 2.5, True])
def test_bad_window_is_refused(two_symbols, bad):
    with pytest.raises(ValueError):
        simulate_portfolio_paths(two_symbols, horizon_days=2, n_paths=2, seed=0,
                                 window_days=bad)


def test_project_portfolio_value_passes_the_window(two_symbols):
    result = project_portfolio_value(two_symbols, horizon_days=4, n_paths=50, seed=1,
                                     window_days=60)
    direct = simulate_portfolio_paths(two_symbols, horizon_days=4, n_paths=50, seed=1,
                                      window_days=60)
    assert np.allclose(result.sample_paths, direct["paths"][:50])
    assert result.meta["window_days"] == 60


def test_window_takes_consecutive_dates_on_a_shuffled_index(two_symbols):
    # Comparator: the same history in date order. A window is consecutive
    # dates, so the input row order must not change the paths.
    order = np.random.default_rng(5).permutation(120)
    shuffled = {sym: s.iloc[order] for sym, s in two_symbols.items()}
    assert not shuffled["AAA"].index.is_monotonic_increasing
    kw = dict(horizon_days=6, n_paths=40, seed=9, window_days=20)
    a = simulate_portfolio_paths(shuffled, **kw)
    b = simulate_portfolio_paths(two_symbols, **kw)
    assert np.array_equal(a["window_first"], b["window_first"])
    assert np.allclose(a["paths"], b["paths"], rtol=1e-12)
