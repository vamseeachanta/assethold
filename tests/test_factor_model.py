"""Fama-French 3- and 5-factor regression (#6). Synthetic data only (SYNTHETIC).

Comparators are independent of the code under test: exact recovery of known
coefficients from noiseless data, scipy.stats.linregress for the one-factor
standard errors, and the existing CAPM ``calculate_beta`` for alpha and beta.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from assethold.factor_model import (
    FF3_FACTORS,
    FF5_FACTORS,
    fit_factor_model,
    fit_fama_french,
)
from assethold.risk_metrics import calculate_beta


def _factors(n=240, seed=7):
    rng = np.random.default_rng(seed)
    data = rng.normal(0.0, [0.045, 0.03, 0.03, 0.02, 0.02], size=(n, 5))
    df = pd.DataFrame(data, columns=list(FF5_FACTORS))
    df["RF"] = 0.003
    return df


def test_factor_names_follow_the_french_library_columns():
    assert FF3_FACTORS == ("Mkt-RF", "SMB", "HML")
    assert FF5_FACTORS == ("Mkt-RF", "SMB", "HML", "RMW", "CMA")


@pytest.mark.parametrize("model,names", [("3", FF3_FACTORS), ("5", FF5_FACTORS)])
def test_noiseless_returns_recover_alpha_and_loadings(model, names):
    f = _factors()
    loadings = dict(zip(FF5_FACTORS, (1.1, 0.4, -0.3, 0.2, 0.15)))
    excess = 0.001 + sum(loadings[k] * f[k] for k in names)
    r = fit_fama_french(excess, f, model=model)
    assert r.factors == names
    assert r.alpha == pytest.approx(0.001, abs=1e-12)
    for k in names:
        assert r.betas[k] == pytest.approx(loadings[k], abs=1e-10)
    assert r.r_squared == pytest.approx(1.0, abs=1e-12)
    assert r.n_obs == 240


def test_raw_returns_are_converted_with_rf():
    f = _factors()
    excess = 0.002 + 0.9 * f["Mkt-RF"] + 0.5 * f["SMB"] - 0.2 * f["HML"]
    raw = excess + f["RF"]
    a = fit_fama_french(raw, f, model="3", returns_are_excess=False)
    b = fit_fama_french(excess, f, model="3")
    assert a.alpha == pytest.approx(b.alpha, abs=1e-14)
    assert a.betas == pytest.approx(b.betas, abs=1e-12)


def test_one_factor_matches_capm_beta_and_linregress_errors():
    from scipy.stats import linregress

    rng = np.random.default_rng(3)
    x = rng.normal(0, 0.04, 120)
    y = 0.001 + 1.3 * x + rng.normal(0, 0.02, 120)
    r = fit_factor_model(y, {"Mkt-RF": x})
    capm = calculate_beta(y, x)
    lr = linregress(x, y)
    assert r.betas["Mkt-RF"] == pytest.approx(capm.beta, rel=1e-10)
    assert r.alpha == pytest.approx(capm.alpha, abs=1e-12)
    assert r.r_squared == pytest.approx(lr.rvalue**2, rel=1e-10)
    assert r.std_errors["Mkt-RF"] == pytest.approx(lr.stderr, rel=1e-10)
    assert r.alpha_std_error == pytest.approx(lr.intercept_stderr, rel=1e-10)
    assert r.t_stats["Mkt-RF"] == pytest.approx(lr.slope / lr.stderr, rel=1e-10)
    assert r.alpha_t_stat == pytest.approx(lr.intercept / lr.intercept_stderr, rel=1e-10)


def test_attribution_sums_to_the_mean_excess_return():
    f = _factors()
    rng = np.random.default_rng(11)
    excess = 0.0005 + 1.0 * f["Mkt-RF"] - 0.2 * f["CMA"] + rng.normal(0, 0.01, len(f))
    r = fit_fama_french(excess, f, model="5")
    total = r.alpha + sum(r.contributions.values())
    assert total == pytest.approx(float(np.mean(excess)), abs=1e-14)
    assert r.contributions["Mkt-RF"] == pytest.approx(r.betas["Mkt-RF"] * f["Mkt-RF"].mean())
    n, k = len(f), 5
    assert r.adj_r_squared == pytest.approx(1 - (1 - r.r_squared) * (n - 1) / (n - k - 1))


def test_annualised_alpha_compounds_the_period_alpha():
    f = _factors()
    excess = 0.001 + f["Mkt-RF"]
    r = fit_fama_french(excess, f, model="3")
    assert r.annualised_alpha(12) == pytest.approx((1.001) ** 12 - 1, rel=1e-9)


@pytest.mark.parametrize("bad", ["mismatch", "nan", "short", "collinear", "model", "missing"])
def test_bad_inputs_are_refused(bad):
    f = _factors(n=40)
    y = f["Mkt-RF"].to_numpy() * 1.0
    with pytest.raises(ValueError):
        if bad == "mismatch":
            fit_factor_model(y[:-1], {"Mkt-RF": f["Mkt-RF"]})
        elif bad == "nan":
            y2 = y.copy(); y2[3] = math.nan
            fit_factor_model(y2, {"Mkt-RF": f["Mkt-RF"]})
        elif bad == "short":
            fit_factor_model(y[:3], {"a": y[:3], "b": y[:3] ** 2})
        elif bad == "collinear":
            fit_factor_model(y, {"a": f["SMB"], "b": 2.0 * f["SMB"]})
        elif bad == "model":
            fit_fama_french(y, f, model="4")
        elif bad == "missing":
            fit_fama_french(y, f.drop(columns=["CMA"]), model="5")
