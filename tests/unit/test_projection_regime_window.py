"""Regime-aware sampling: each path draws from one rolling window (#13).

The issue asks that one crash should not bias every long path. With
``window_days`` each simulated path first draws one contiguous window of the
history, then samples only inside it. All return series are SYNTHETIC.
"""

from __future__ import annotations

import numpy as np
import pytest

from assethold.projection import project_horizons, project_value, simulate_paths

# Distinct returns, so a sampled step can be traced back to its index.
HISTORY = np.arange(1, 201) * 1e-5


def _indices(paths: np.ndarray) -> np.ndarray:
    returns = paths[:, 1:] / paths[:, :-1] - 1.0
    return np.rint(returns / 1e-5).astype(int) - 1


def test_bootstrap_window_keeps_each_path_inside_one_window() -> None:
    paths = simulate_paths(HISTORY, horizon_days=300, n_paths=200, model="bootstrap",
                           seed=3, window_days=30)
    idx = _indices(paths)
    assert idx.min() >= 0 and idx.max() < HISTORY.size
    spread = idx.max(axis=1) - idx.min(axis=1)
    assert spread.max() < 30
    # Different paths land in different parts of the history.
    assert np.ptp(idx.min(axis=1)) > 100


def test_block_bootstrap_window_keeps_blocks_inside_the_window() -> None:
    paths = simulate_paths(HISTORY, horizon_days=120, n_paths=100, model="block_bootstrap",
                           block_length=10, seed=5, window_days=40)
    idx = _indices(paths)
    assert (idx.max(axis=1) - idx.min(axis=1)).max() < 40
    # Within a block the indices still run on by one.
    assert np.all(np.diff(idx[:, :10], axis=1) == 1)


def test_gbm_window_of_one_day_gives_each_path_one_constant_return() -> None:
    # One observation per window: sigma 0 and mu = log(1 + r_j).
    paths = simulate_paths(HISTORY, horizon_days=20, n_paths=50, model="gbm",
                           seed=11, window_days=1)
    idx = _indices(paths)
    assert np.all(idx == idx[:, :1])
    j = idx[:, 0]
    np.testing.assert_allclose(paths[:, -1], (1.0 + HISTORY[j]) ** 20, rtol=1e-12)


def test_window_over_the_whole_history_matches_no_window() -> None:
    a = simulate_paths(HISTORY, horizon_days=50, n_paths=40, model="bootstrap", seed=2)
    b = simulate_paths(HISTORY, horizon_days=50, n_paths=40, model="bootstrap", seed=2,
                       window_days=HISTORY.size)
    np.testing.assert_array_equal(a, b)


def test_crash_reaches_only_the_paths_whose_window_holds_it() -> None:
    calm = np.full(300, 0.0004)
    history = np.concatenate([calm, np.full(20, -0.03), calm])
    whole = simulate_paths(history, horizon_days=756, n_paths=400, model="bootstrap", seed=7)
    windowed = simulate_paths(history, horizon_days=756, n_paths=400, model="bootstrap",
                              seed=7, window_days=60)
    calm_end = (1.0004) ** 756
    # Without a window every path meets the crash days; with a 60-day window
    # most windows hold none of them and grow at the calm rate exactly.
    assert np.mean(np.isclose(whole[:, -1], calm_end)) == 0.0
    assert np.mean(np.isclose(windowed[:, -1], calm_end)) > 0.5


def test_project_value_records_window_and_horizons_pass_it_on() -> None:
    result = project_value(HISTORY, horizon_days=30, n_paths=20, model="bootstrap",
                           seed=1, window_days=25)
    assert result.meta["window_days"] == 25
    out = project_horizons(HISTORY, horizons={"1m": 21}, n_paths=20, model="bootstrap",
                           seed=1, window_days=25)
    assert out["1m"].meta["window_days"] == 25
    assert project_value(HISTORY, horizon_days=5, n_paths=5, seed=1).meta["window_days"] is None


@pytest.mark.parametrize("kwargs, message", [
    ({"window_days": 0}, "window_days must be >= 1"),
    ({"window_days": 201}, "exceeds the 200"),
    ({"window_days": 5, "model": "block_bootstrap", "block_length": 10},
     "block_length 10 exceeds window_days 5"),
    ({"window_days": True}, "window_days must be an integer"),
    ({"window_days": 2.5}, "window_days must be an integer"),
])
def test_window_refusals(kwargs: dict, message: str) -> None:
    kwargs = {"model": "bootstrap", **kwargs}
    with pytest.raises(ValueError, match=message):
        simulate_paths(HISTORY, horizon_days=10, n_paths=2, seed=0, **kwargs)
