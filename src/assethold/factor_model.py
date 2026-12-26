"""Fama-French factor regression for alpha decomposition and risk attribution.

Ordinary least squares of a return series on factor returns:

``r - RF = alpha + sum_k beta_k f_k + e``

The 3-factor model uses market excess return, size and value
(``Mkt-RF``, ``SMB``, ``HML``; Fama and French, J. Financial Economics 33(1),
1993). The 5-factor model adds profitability and investment (``RMW``,
``CMA``; Fama and French, J. Financial Economics 116(1), 2015). Column names
follow the Kenneth R. French Data Library files, which hold factor returns
as percentages; this module expects decimal returns. :func:`read_french_factors`
reads one of those CSV files (already downloaded by the caller) and divides by
100.

The caller supplies the factor series; nothing is fetched. Standard errors
are the classical OLS errors (homoskedastic, uncorrelated residuals) by
default. ``cov_type="hac"`` gives the Newey-West heteroskedasticity- and
autocorrelation-consistent errors (Newey and West, Econometrica 55(3), 1987,
pp. 703-708) with Bartlett weights ``w_l = 1 - l / (L + 1)``:

``V = (X'X)^-1 S (X'X)^-1``, ``S = sum_t e_t^2 x_t x_t' + sum_{l=1..L} w_l
sum_{t>l} e_t e_{t-l} (x_t x_{t-l}' + x_{t-l} x_t')``.

The lag count ``L`` has no default; the caller chooses it. No small-sample
degrees-of-freedom scaling is applied to ``V`` (some packages multiply it by
``n / (n - p)``); with ``L = 0`` it is White's HC0 estimator.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from os import PathLike
from pathlib import Path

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
    #: ``"ols"`` (classical) or ``"hac"`` (Newey-West) standard errors.
    cov_type: str = "ols"
    #: Newey-West lag count ``L``; ``None`` for classical errors.
    hac_lags: int | None = None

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
    cov_type: str = "ols",
    hac_lags: int | None = None,
) -> FactorModelResult:
    """Regress excess returns on the named factor columns by OLS.

    ``cov_type`` is ``"ols"`` (classical errors) or ``"hac"`` (Newey-West
    errors with ``hac_lags`` lags, an integer from 0 to ``n - 1``, required).

    ``factor_returns`` maps a factor name to its return series (or is a
    DataFrame); ``factors`` selects and orders the columns, all of them by
    default. Series are used by position: every series must have the length
    of ``excess_returns``. More observations than coefficients are needed,
    and the factor columns must not be collinear.
    """
    if cov_type not in ("ols", "hac"):
        raise ValueError(f"cov_type must be 'ols' or 'hac', got {cov_type!r}")
    if cov_type == "ols" and hac_lags is not None:
        raise ValueError("hac_lags applies only with cov_type='hac'")
    if cov_type == "hac" and (
        hac_lags is None or isinstance(hac_lags, bool) or not isinstance(hac_lags, (int, np.integer))
        or hac_lags < 0
    ):
        raise ValueError("cov_type='hac' needs hac_lags, a non-negative integer")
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
    bread = np.linalg.inv(x.T @ x)
    if cov_type == "hac":
        if hac_lags >= n:
            raise ValueError(f"hac_lags must be below the {n} observations")
        xe = x * resid[:, None]
        meat = xe.T @ xe
        for lag in range(1, int(hac_lags) + 1):
            gamma = xe[lag:].T @ xe[:-lag]
            meat += (1.0 - lag / (hac_lags + 1.0)) * (gamma + gamma.T)
        cov = bread @ meat @ bread
    else:
        cov = sigma2 * bread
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
        cov_type=cov_type,
        hac_lags=None if hac_lags is None else int(hac_lags),
    )


def fit_fama_french(
    returns: Sequence[float] | np.ndarray | pd.Series,
    factor_data: pd.DataFrame | Mapping[str, Sequence[float]],
    model: str = "3",
    returns_are_excess: bool = True,
    cov_type: str = "ols",
    hac_lags: int | None = None,
) -> FactorModelResult:
    """Fit the Fama-French 3- or 5-factor model (``model`` ``"3"`` or ``"5"``).

    ``factor_data`` holds the French-library columns in decimal returns. With
    ``returns_are_excess=False`` the ``RF`` column is subtracted from
    ``returns`` first. ``cov_type`` and ``hac_lags`` are passed to
    :func:`fit_factor_model`.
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
    return fit_factor_model(y, factor_data, factors=_MODELS[key], cov_type=cov_type, hac_lags=hac_lags)


_FRENCH_TABLES = ("first", "annual")


def _french_index(keys: list[str], line_numbers: list[int]) -> pd.Index:
    widths = {len(k) for k in keys}
    if widths == {6}:
        return pd.PeriodIndex([f"{k[:4]}-{k[4:]}" for k in keys], freq="M")
    if widths == {4}:
        return pd.PeriodIndex(keys, freq="Y")
    if widths == {8}:
        return pd.DatetimeIndex(pd.to_datetime(keys, format="%Y%m%d"))
    raise ValueError(
        "date keys must all be yyyymm, yyyy or yyyymmdd "
        f"(lines {line_numbers[0]}-{line_numbers[-1]})"
    )


def read_french_factors(
    source: str | PathLike[str],
    table: str = "first",
) -> pd.DataFrame:
    """Read a Kenneth R. French Data Library factor CSV into decimal returns.

    ``source`` is the text of the unzipped CSV, or a path to it (a string
    without a line break is taken as a path); nothing is downloaded. The files hold a text preamble, then tables, each opened by a
    header row that starts with a comma (``,Mkt-RF,SMB,HML,RF``) and closed
    by a blank line, then a copyright line. ``table="first"`` returns the
    first table (monthly or daily, by file); ``table="annual"`` returns the
    table under the ``Annual Factors`` heading. Values are divided by 100.
    The index is a monthly or yearly :class:`pandas.PeriodIndex` for
    ``yyyymm`` or ``yyyy`` keys and a :class:`pandas.DatetimeIndex` for
    ``yyyymmdd`` keys. A row that does not parse raises ``ValueError`` with
    its line number; no value is filled or dropped.
    """
    if table not in _FRENCH_TABLES:
        raise ValueError(f"table must be one of {_FRENCH_TABLES}, got {table!r}")
    if isinstance(source, PathLike) or "\n" not in str(source):
        text = Path(source).read_text(encoding="utf-8", errors="strict")
    else:
        text = str(source)
    lines = text.splitlines()

    tables: list[tuple[str, int]] = []  # (heading above the header row, header line index)
    for i, line in enumerate(lines):
        if line.startswith(","):
            heading = ""
            for j in range(i - 1, -1, -1):
                if lines[j].strip():
                    heading = lines[j].strip()
                    break
            tables.append((heading, i))
    if not tables:
        raise ValueError("no header row (a line starting with ',') found")

    if table == "first":
        header_at = tables[0][1]
    else:
        annual = [i for heading, i in tables if heading.lower().startswith("annual")]
        if not annual:
            raise ValueError("no annual table (heading 'Annual Factors') in this file")
        header_at = annual[0]

    columns = [c.strip() for c in lines[header_at].split(",")[1:]]
    keys: list[str] = []
    rows: list[list[float]] = []
    numbers: list[int] = []
    for i in range(header_at + 1, len(lines)):
        line = lines[i]
        if not line.strip():
            break
        fields = [f.strip() for f in line.split(",")]
        lineno = i + 1
        if len(fields) != len(columns) + 1 or not fields[0].isdigit():
            raise ValueError(f"line {lineno}: expected a date key and {len(columns)} values")
        try:
            values = [float(f) / 100.0 for f in fields[1:]]
        except ValueError as exc:
            raise ValueError(f"line {lineno}: non-numeric value") from exc
        keys.append(fields[0])
        rows.append(values)
        numbers.append(lineno)
    if not rows:
        raise ValueError(f"line {header_at + 1}: header row has no data rows")
    return pd.DataFrame(rows, index=_french_index(keys, numbers), columns=columns)
