"""Newey-West (HAC) standard errors for the factor regression (#6). SYNTHETIC data.

Comparators are independent of the code under test: a hand-worked
intercept-only case, a scalar loop for the Bartlett long-run variance of a
mean, and an explicit per-observation loop for White's HC0 at zero lags.
"""
from __future__ import annotations

import math

import numpy as np
import pytest

from assethold.factor_model import fit_factor_model


def test_hand_worked_intercept_only_case():
    # Residuals of y on (1, f) with f = [1, -1, 0, -1, 1]: f is orthogonal to
    # both 1 and y - 3, so the slope is 0 and e = [-2, -1, 0, 1, 2].
    y = [1.0, 2.0, 3.0, 4.0, 5.0]
    f = {"F": [1.0, -1.0, 0.0, -1.0, 1.0]}
    res = fit_factor_model(y, f, cov_type="hac", hac_lags=1)
    assert res.alpha == pytest.approx(3.0)
    assert res.betas["F"] == pytest.approx(0.0, abs=1e-12)
    # Hand: sum e^2 = 10, sum e_t e_(t-1) = 4, Bartlett w_1 = 1/2,
    # S_00 = 10 + 2 * 0.5 * 4 = 14; X'X is diag(5, 4); var(alpha) = 14 / 25.
    assert res.alpha_std_error == pytest.approx(math.sqrt(0.56), rel=1e-12)
    assert res.cov_type == "hac"
    assert res.hac_lags == 1


def _data(n=300, seed=11):
    rng = np.random.default_rng(seed)
    f = rng.normal(0.0, 0.04, n)
    # AR(1) errors so the lag terms matter.
    e = np.zeros(n)
    shocks = rng.normal(0.0, 0.01, n)
    for t in range(1, n):
        e[t] = 0.6 * e[t - 1] + shocks[t]
    y = 0.002 + 0.9 * f + e
    return y, {"Mkt-RF": f}


def _loop_cov(x, e, lags):
    n, p = x.shape
    s = np.zeros((p, p))
    for t in range(n):
        s += e[t] ** 2 * np.outer(x[t], x[t])
    for lag in range(1, lags + 1):
        w = 1.0 - lag / (lags + 1.0)
        for t in range(lag, n):
            g = e[t] * e[t - lag] * np.outer(x[t], x[t - lag])
            s += w * (g + g.T)
    bread = np.linalg.inv(x.T @ x)
    return bread @ s @ bread


@pytest.mark.parametrize("lags", [0, 1, 6])
def test_matches_explicit_loop(lags):
    y, f = _data()
    res = fit_factor_model(y, f, cov_type="hac", hac_lags=lags)
    x = np.column_stack([np.ones(len(y)), f["Mkt-RF"]])
    e = y - x @ np.array([res.alpha, res.betas["Mkt-RF"]])
    cov = _loop_cov(x, e, lags)
    assert res.alpha_std_error == pytest.approx(math.sqrt(cov[0, 0]), rel=1e-10)
    assert res.std_errors["Mkt-RF"] == pytest.approx(math.sqrt(cov[1, 1]), rel=1e-10)
    assert res.t_stats["Mkt-RF"] == pytest.approx(res.betas["Mkt-RF"] / math.sqrt(cov[1, 1]), rel=1e-10)


def test_positive_autocorrelation_widens_alpha_error():
    y, f = _data()
    ols = fit_factor_model(y, f)
    hac = fit_factor_model(y, f, cov_type="hac", hac_lags=6)
    assert ols.cov_type == "ols" and ols.hac_lags is None
    assert hac.alpha == ols.alpha and hac.betas == ols.betas
    assert hac.alpha_std_error > ols.alpha_std_error


@pytest.mark.parametrize(
    "kwargs",
    [
        {"cov_type": "hac"},
        {"cov_type": "hac", "hac_lags": -1},
        {"cov_type": "hac", "hac_lags": 1.5},
        {"cov_type": "hac", "hac_lags": 300},
        {"cov_type": "ols", "hac_lags": 2},
        {"cov_type": "hc3"},
    ],
)
def test_rejects_bad_settings(kwargs):
    y, f = _data()
    with pytest.raises(ValueError):
        fit_factor_model(y, f, **kwargs)


def test_fama_french_passes_the_settings_through():
    from assethold.factor_model import fit_fama_french

    y, f = _data()
    rng = np.random.default_rng(3)
    frame = {"Mkt-RF": f["Mkt-RF"], "SMB": rng.normal(0, 0.03, len(y)), "HML": rng.normal(0, 0.03, len(y))}
    direct = fit_factor_model(y, frame, cov_type="hac", hac_lags=4)
    via = fit_fama_french(y, frame, model="3", cov_type="hac", hac_lags=4)
    assert via.std_errors == direct.std_errors
    assert via.hac_lags == 4
