"""Fama-French factor regression for alpha decomposition and risk attribution.

Ordinary least squares of a return series on factor returns:

``r - RF = alpha + sum_k beta_k f_k + e``

The 3-factor model uses market excess return, size and value
(``Mkt-RF``, ``SMB``, ``HML``; Fama and French, J. Financial Economics 33(1),
1993). The 5-factor model adds profitability and investment (``RMW``,
``CMA``; Fama and French, J. Financial Economics 116(1), 2015). Column names
follow the Kenneth R. French Data Library files, which hold factor returns
as percentages; this module expects decimal returns, so divide those files
by 100 before calling.

The caller supplies the factor series; nothing is fetched. Standard errors
are the classical OLS errors (homoskedastic, uncorrelated residuals);
heteroskedasticity- or autocorrelation-robust errors are not provided.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

FF3_FACTORS: tuple[str, ...] = ("Mkt-RF", "SMB", "HML")
FF5_FACTORS: tuple[str, ...] = ("Mkt-RF", "SMB", "HML", "RMW", "CMA")
RISK_FREE_COLUMN = "RF"
_MODELS = {"3": FF3_FACTORS, "5": FF5_FACTORS}


@dataclass(frozen=True)
class FactorModelResult:
    """OLS factor regression of one excess-return series (per-period units)."""

    factors: tuple[str, ...]
    alpha: float
    alpha_std_error: float
    alpha_t_stat: float
    betas: dict[str, float]
    std_errors: dict[str, float]
    t_stats: dict[str, float]
    r_squared: float
    adj_r_squared: float
    residual_std: float
    n_obs: int
    #: ``beta_k * mean(f_k)``: share of the mean excess return per factor;
    #: ``alpha + sum(contributions)`` equals the mean excess return.
    contributions: dict[str, float]
    mean_excess_return: float

    def annualised_alpha(self, periods_per_year: int) -> float:
        """Compound the per-period alpha over ``periods_per_year`` periods."""
        if periods_per_year <= 0:
            raise ValueError("periods_per_year must be positive")
        return (1.0 + self.alpha) ** periods_per_year - 1.0


def _column(name: str, values) -> np.ndarray:
    arr = np.asarray(values, dtype=float).reshape(-1)
    if not np.all(np.isfinite(arr)):
        raise ValueError(f"{name} contains NaN or infinite values")
    return arr


def fit_factor_model(
    excess_returns: Sequence[float] | np.ndarray | pd.Series,
    factor_returns: Mapping[str, Sequence[float] | np.ndarray | pd.Series] | pd.DataFrame,
    factors: Sequence[str] | None = None,
) -> FactorModelResult:
    """Regress excess returns on the named factor columns by OLS.

    ``factor_returns`` maps a factor name to its return series (or is a
    DataFrame); ``factors`` selects and orders the columns, all of them by
    default. Series are used by position: every series must have the length
    of ``excess_returns``. More observations than coefficients are needed,
    and the factor columns must not be collinear.
    """
    y = _column("excess_returns", excess_returns)
    names = tuple(factors) if factors is not None else tuple(factor_returns.keys())
    if not names:
        raise ValueError("at least one factor is required")
    missing = [k for k in names if k not in factor_returns]
    if missing:
        raise ValueError(f"factor columns missing: {missing}")
    cols = [_column(k, factor_returns[k]) for k in names]
    n, p = len(y), len(names) + 1
    if any(len(c) != n for c in cols):
        raise ValueError("every factor series must have the length of excess_returns")
    if n <= p:
        raise ValueError(f"{n} observations do not exceed the {p} coefficients")
    x = np.column_stack([np.ones(n), *cols])
    if np.linalg.matrix_rank(x) < p:
        raise ValueError("factor columns (with the intercept) are collinear")

    coef, *_ = np.linalg.lstsq(x, y, rcond=None)
    resid = y - x @ coef
    dof = n - p
    sigma2 = float(resid @ resid) / dof
    cov = sigma2 * np.linalg.inv(x.T @ x)
    se = np.sqrt(np.diag(cov))
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    ss_res = float(resid @ resid)
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    adj = 1.0 - (1.0 - r2) * (n - 1) / dof

    def t(c, s):
        return float(c / s) if s > 0 else math.copysign(math.inf, c) if c else 0.0

    betas = {k: float(coef[i + 1]) for i, k in enumerate(names)}
    return FactorModelResult(
        factors=names,
        alpha=float(coef[0]),
        alpha_std_error=float(se[0]),
        alpha_t_stat=t(coef[0], se[0]),
        betas=betas,
        std_errors={k: float(se[i + 1]) for i, k in enumerate(names)},
        t_stats={k: t(coef[i + 1], se[i + 1]) for i, k in enumerate(names)},
        r_squared=r2,
        adj_r_squared=adj,
        residual_std=math.sqrt(sigma2),
        n_obs=n,
        contributions={k: betas[k] * float(cols[i].mean()) for i, k in enumerate(names)},
        mean_excess_return=float(y.mean()),
    )


def fit_fama_french(
    returns: Sequence[float] | np.ndarray | pd.Series,
    factor_data: pd.DataFrame | Mapping[str, Sequence[float]],
    model: str = "3",
    returns_are_excess: bool = True,
) -> FactorModelResult:
    """Fit the Fama-French 3- or 5-factor model (``model`` ``"3"`` or ``"5"``).

    ``factor_data`` holds the French-library columns in decimal returns. With
    ``returns_are_excess=False`` the ``RF`` column is subtracted from
    ``returns`` first.
    """
    key = str(model)
    if key not in _MODELS:
        raise ValueError(f"model must be '3' or '5', got {model!r}")
    y = _column("returns", returns)
    if not returns_are_excess:
        if RISK_FREE_COLUMN not in factor_data:
            raise ValueError("returns_are_excess=False needs an 'RF' column")
        rf = _column(RISK_FREE_COLUMN, factor_data[RISK_FREE_COLUMN])
        if len(rf) != len(y):
            raise ValueError("RF must have the length of returns")
        y = y - rf
    return fit_factor_model(y, factor_data, factors=_MODELS[key])
