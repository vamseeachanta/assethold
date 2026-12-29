# ABOUTME: Monte Carlo portfolio outlook — P10/P50/P90 projection bands + fan-chart spec (#28)
# ABOUTME: Pure-compute, seedable simulation of future value paths from historical daily returns
"""
Monte Carlo projection module for assethold.

Projects the probable future value range of a holding or weighted
portfolio over multiple horizons (3 months -- 10 years) by simulating
future return paths from a historical daily-return distribution, then
extracting percentile bands (P10 / P50 / P90 by default).

Two simulation models are supported:

* ``"gbm"`` (default) -- Geometric Brownian Motion.  Estimates drift
  (mean) and volatility (std) of historical *log* returns and draws
  i.i.d. normal shocks.  Smooth, parametric, fully reproducible.
* ``"bootstrap"`` -- Historical bootstrap.  Resamples observed daily
  simple returns with replacement.  Non-parametric; preserves fat tails
  and skew of the empirical distribution.
* ``"block_bootstrap"`` -- Moving-block bootstrap (Kunsch, 1989, Annals
  of Statistics 17(3), 1217-1241).  Resamples contiguous blocks of
  ``block_length`` observed daily returns, so the serial dependence
  (autocorrelation, volatility clustering) inside a block is kept.
  ``block_length`` has no default; the caller chooses it (for example
  126 trading days for 6-month blocks).

Cash flows (issue #13) are caller inputs and off by default:
``contribution`` adds a fixed cash amount (DCA) at the end of every
``contribution_every_days`` steps, and ``dividend_yield`` (annual fraction)
is reinvested every ``dividend_every_days`` steps as a payment of
``dividend_yield * dividend_every_days / 252`` of the value. Pass a
dividend yield only with explicit ``return_basis="price_only"``; total-return (adjusted)
histories already hold the dividends.

All randomness flows through an explicit ``numpy`` ``Generator`` seeded
by the ``seed`` argument, so results are deterministic for a given seed.

No network access. Historical data is read from the local OHLCV cache
CSVs (``data/stocks/cache/<TICKER>_ohlcv.csv``) via :func:`load_cached_returns`.

Public API
----------
load_cached_prices      -- Read a cached OHLCV CSV -> close-price Series
load_cached_returns     -- Cached CSV -> daily simple-return Series
daily_log_returns       -- Simple-return Series -> daily log returns
portfolio_returns       -- Weighted blend of per-symbol return Series
simulate_paths          -- Core Monte Carlo path simulator (N x steps)
project_value           -- High-level projection -> ProjectionResult
project_horizons        -- Multi-horizon outlook table
simulate_portfolio_paths -- Correlated multi-symbol paths from the covariance matrix
project_portfolio_value -- Multi-symbol projection -> ProjectionResult
fan_chart_spec          -- Structured spec the plotting layer consumes
fan_chart_figure        -- Plotly figure of a fan-chart spec
write_fan_chart         -- Write the fan chart as HTML or PNG
format_outlook_table    -- Terminal outlook table with the caveats
return_covariance       -- Sample covariance matrix of the per-symbol returns
variance_drivers        -- Per-symbol contribution to the portfolio variance
format_variance_drivers_table -- Terminal table of the variance drivers
OUTLOOK_CAVEATS         -- Caveats printed under every outlook table
HORIZON_TRADING_DAYS    -- Standard horizon -> trading-day mapping
ProjectionResult        -- Dataclass with bands, terminal pcts, sample paths
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Sequence

import numpy as np
import pandas as pd


# Approx. 252 trading days per year.
TRADING_DAYS_PER_YEAR = 252

# Standard projection horizons -> trading days (issue #28 horizon table).
HORIZON_TRADING_DAYS: dict[str, int] = {
    "3-month": 63,
    "6-month": 126,
    "1-year": 252,
    "3-year": 756,
    "5-year": 1260,
    "10-year": 2520,
}

# Default percentile bands. P10 (bear) / P50 (median) / P90 (bull).
DEFAULT_PERCENTILES: tuple[float, ...] = (10.0, 50.0, 90.0)

# Caveats printed under every outlook table (issue #13, "Caveats to display").
OUTLOOK_CAVEATS: tuple[str, ...] = (
    "Past performance does not predict future results",
    "Projection assumes current positions held unchanged",
    "Does not account for taxes, inflation, or life events",
    "10-year projections have wide uncertainty; use for directional guidance, not precise planning",
    "Tail risk (above P90 or below P10) is possible but not shown",
)

# The caveat that :func:`format_outlook_table` qualifies when cash flows are modelled.
_HELD_UNCHANGED = OUTLOOK_CAVEATS[1]
# Replaces the held-unchanged caveat for project_portfolio_value(..., rebalance="daily").
_DAILY_REBALANCE = "Projection rebalances to the starting weights every trading day"

# Column labels for the default percentiles.
_PERCENTILE_NAMES: dict[float, str] = {10.0: "bear", 50.0: "median", 90.0: "bull"}

# Repo-root-relative default cache location.
_DEFAULT_CACHE_DIR = os.path.join("data", "stocks", "cache")


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class ProjectionResult:
    """Result of a Monte Carlo projection over a single horizon.

    Attributes
    ----------
    start_value:
        Portfolio / holding value at the projection origin (t=0).
    horizon_days:
        Number of trading-day steps simulated.
    percentiles:
        The requested percentile levels (e.g. (10, 50, 90)).
    terminal:
        Mapping percentile -> terminal value at the final step.
    bands:
        Mapping percentile -> np.ndarray of length ``horizon_days + 1``
        giving the value at each step (index 0 == ``start_value``).
    steps:
        Integer step axis ``0 .. horizon_days`` (length horizon_days+1).
    sample_paths:
        2-D array (n_sample_paths x horizon_days+1) of individual
        simulated trajectories for plotting translucent MC lines.
    model:
        Simulation model used ("gbm", "bootstrap" or "block_bootstrap").
    seed:
        Seed used for the RNG (None if unseeded).
    """

    start_value: float
    horizon_days: int
    percentiles: tuple[float, ...]
    terminal: dict[float, float]
    bands: dict[float, np.ndarray]
    steps: np.ndarray
    sample_paths: np.ndarray
    model: str
    seed: Optional[int] = None
    meta: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Local data loading (cache CSVs only -- NO network)
# ---------------------------------------------------------------------------

def load_cached_prices(
    ticker: str,
    cache_dir: str = _DEFAULT_CACHE_DIR,
) -> pd.Series:
    """Load close prices from a local cached OHLCV CSV.

    The CSV is expected to have columns ``date,open,high,low,close,volume``
    (the flat-file cache format under ``data/stocks/cache/``).

    Returns a float Series indexed by parsed dates, sorted ascending.
    Raises FileNotFoundError if the cache file is absent (never fetches).
    """
    path = os.path.join(cache_dir, f"{ticker}_ohlcv.csv")
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"No cached OHLCV CSV for {ticker!r} at {path!r}. "
            "Projection is offline-only; populate the cache first."
        )
    df = pd.read_csv(path)
    cols = {c.lower(): c for c in df.columns}
    if "close" not in cols or "date" not in cols:
        raise ValueError(
            f"Cache CSV {path!r} missing 'date'/'close' columns; got {list(df.columns)}"
        )
    s = pd.Series(
        df[cols["close"]].astype(float).values,
        index=pd.to_datetime(df[cols["date"]]),
        name=ticker,
    )
    return s.sort_index()


def load_cached_returns(
    ticker: str,
    cache_dir: str = _DEFAULT_CACHE_DIR,
) -> pd.Series:
    """Daily *simple* returns from a cached OHLCV CSV.

    Simple return r_t = P_t / P_{t-1} - 1. Leading NaN is dropped.
    """
    prices = load_cached_prices(ticker, cache_dir=cache_dir)
    return prices.pct_change().dropna()


def daily_log_returns(simple_returns: pd.Series | np.ndarray | Sequence[float]) -> np.ndarray:
    """Convert simple returns to log returns: ln(1 + r)."""
    r = np.asarray(simple_returns, dtype=float)
    log_r: np.ndarray = np.log1p(r)
    return log_r


def portfolio_returns(
    returns_by_symbol: Mapping[str, pd.Series],
    weights: Optional[Mapping[str, float]] = None,
) -> pd.Series:
    """Blend per-symbol simple-return Series into a portfolio return Series.

    Returns are aligned on their common dates (inner join). ``weights``
    default to equal weight and are normalised to sum to 1.
    """
    if not returns_by_symbol:
        raise ValueError("returns_by_symbol must be non-empty")

    frame = pd.DataFrame(dict(returns_by_symbol)).dropna()
    symbols = list(frame.columns)

    if weights is None:
        w = np.full(len(symbols), 1.0 / len(symbols))
    else:
        w = np.array([float(weights.get(sym, 0.0)) for sym in symbols], dtype=float)
        total = w.sum()
        if total <= 0:
            raise ValueError("weights must sum to a positive number")
        w = w / total

    blended = frame.values @ w
    return pd.Series(blended, index=frame.index, name="portfolio")


# ---------------------------------------------------------------------------
# Core Monte Carlo simulation
# ---------------------------------------------------------------------------

def simulate_paths(
    historical_returns: pd.Series | np.ndarray | Sequence[float],
    horizon_days: int,
    n_paths: int = 1000,
    model: str = "gbm",
    seed: Optional[int] = None,
    start_value: float = 1.0,
    block_length: Optional[int] = None,
    contribution: float = 0.0,
    contribution_every_days: Optional[int] = None,
    dividend_yield: float = 0.0,
    dividend_every_days: int = 63,
    window_days: Optional[int] = None,
    return_basis: Optional[str] = None,
) -> np.ndarray:
    """Simulate Monte Carlo value paths from historical daily returns.

    Parameters
    ----------
    historical_returns:
        Daily *simple* returns (e.g. from :func:`load_cached_returns`).
    horizon_days:
        Number of forward trading-day steps to simulate (>= 1).
    n_paths:
        Number of simulated paths (>= 1).
    model:
        ``"gbm"`` -- normal log-return shocks with drift mu and vol sigma
        estimated from the history. ``"bootstrap"`` -- resample observed
        simple returns with replacement. ``"block_bootstrap"`` -- resample
        contiguous blocks of ``block_length`` observed simple returns
        (moving-block bootstrap) and join them, cut to ``horizon_days``.
    seed:
        RNG seed for reproducibility.
    start_value:
        Value at t=0 (column 0 of the output equals this exactly).
    block_length:
        Trading days per block for ``"block_bootstrap"`` (required there,
        1 <= block_length <= number of finite observations). Refused for
        the other models.
    contribution:
        Cash added at the end of every ``contribution_every_days`` steps
        (DCA). Default 0: no contributions.
    contribution_every_days:
        Steps between contributions; required when ``contribution`` > 0.
    dividend_yield:
        Annual dividend yield as a fraction (0.03 for 3 %), reinvested.
        Default 0. A positive yield requires explicit price-only returns.
    return_basis:
        "price_only", "total_return" or unspecified. Total returns include dividends.
    dividend_every_days:
        Steps between dividend payments (63, about quarterly, by default).
    window_days:
        Regime-aware sampling (#13). Each path first draws one contiguous
        window of ``window_days`` finite observations, uniformly over the
        history, and its model then uses that window only: ``"gbm"`` takes mu
        and sigma from the window, ``"bootstrap"`` resamples inside it and
        ``"block_bootstrap"`` draws its blocks inside it. A crash then reaches
        only the paths whose window holds it, instead of every path. ``None``
        (default) or a window as long as the history samples the whole
        history. 756 trading days is the issue's 3-year window.

    Returns
    -------
    np.ndarray of shape ``(n_paths, horizon_days + 1)``. Column 0 is
    ``start_value`` for every path; subsequent columns are cumulative
    value along each simulated trajectory.
    """
    if horizon_days < 1:
        raise ValueError("horizon_days must be >= 1")
    if n_paths < 1:
        raise ValueError("n_paths must be >= 1")

    r = np.asarray(historical_returns, dtype=float)
    if not r.size or not np.isfinite(r).all():
        raise ValueError("not available: historical_returns missing or non-finite")

    if block_length is not None and model != "block_bootstrap":
        raise ValueError("block_length only applies to model 'block_bootstrap'")
    _check_cash_flows(contribution, contribution_every_days, dividend_yield, dividend_every_days)
    if return_basis not in (None, "price_only", "total_return"):
        raise ValueError("not available: unknown return_basis")
    if dividend_yield and return_basis != "price_only":
        raise ValueError("not available: dividend_yield requires return_basis='price_only' "
                         "because total returns already include dividends")
    window = _check_window(window_days, r.size)

    rng = np.random.default_rng(seed)

    if window is not None and model in ("gbm", "bootstrap", "block_bootstrap"):
        length = 0
        if model == "block_bootstrap":
            length = _check_block_length(block_length, r.size)
            if length > window:
                raise ValueError(f"block_length {length} exceeds window_days {window}")
        # One window start per path; the model samples inside its window.
        first = rng.integers(0, r.size - window + 1, size=n_paths)
        if model == "gbm":
            windows = np.lib.stride_tricks.sliding_window_view(np.log1p(r), window)[first]
            w_mu = windows.mean(axis=1)
            w_sigma = windows.std(axis=1, ddof=1) if window > 1 else np.zeros(n_paths)
            step_growth = np.exp(rng.normal(w_mu[:, None], w_sigma[:, None],
                                            size=(n_paths, horizon_days)))
        elif model == "bootstrap":
            offsets = rng.integers(0, window, size=(n_paths, horizon_days))
            step_growth = 1.0 + r[first[:, None] + offsets]
        else:
            n_blocks = -(-horizon_days // length)
            starts = first[:, None] + rng.integers(0, window - length + 1,
                                                   size=(n_paths, n_blocks))
            index = (starts[:, :, None] + np.arange(length)).reshape(n_paths, -1)
            step_growth = 1.0 + r[index[:, :horizon_days]]
    elif model == "gbm":
        log_r = np.log1p(r)
        mu = float(np.mean(log_r))
        # ddof=1 for an unbiased sample std; with a single observation
        # std is 0 -> deterministic path (degenerate but well-defined).
        sigma = float(np.std(log_r, ddof=1)) if log_r.size > 1 else 0.0
        shocks = rng.normal(mu, sigma, size=(n_paths, horizon_days))
        step_growth = np.exp(shocks)  # per-step gross multiplier
    elif model == "bootstrap":
        sampled = rng.choice(r, size=(n_paths, horizon_days), replace=True)
        step_growth = 1.0 + sampled
    elif model == "block_bootstrap":
        block_length = _check_block_length(block_length, r.size)
        n_blocks = -(-horizon_days // block_length)  # ceiling division
        starts = rng.integers(0, r.size - block_length + 1, size=(n_paths, n_blocks))
        index = (starts[:, :, None] + np.arange(block_length)).reshape(n_paths, -1)
        step_growth = 1.0 + r[index[:, :horizon_days]]
    else:
        raise ValueError(
            f"unknown model {model!r}; use 'gbm', 'bootstrap' or 'block_bootstrap'"
        )

    if dividend_yield > 0:
        payment = dividend_yield * dividend_every_days / TRADING_DAYS_PER_YEAR
        paid = np.arange(1, horizon_days + 1) % dividend_every_days == 0
        step_growth = step_growth * np.where(paid, 1.0 + payment, 1.0)

    paths = np.empty((n_paths, horizon_days + 1), dtype=float)
    paths[:, 0] = start_value
    if contribution > 0 and contribution_every_days is not None:
        # V_t = V_{t-1} * g_t + c_t, stepped so each payment grows with its own path.
        cash = np.where(np.arange(1, horizon_days + 1) % int(contribution_every_days) == 0,
                        float(contribution), 0.0)
        value = np.full(n_paths, float(start_value))
        for t in range(horizon_days):
            value = value * step_growth[:, t] + cash[t]
            paths[:, t + 1] = value
    else:
        paths[:, 1:] = start_value * np.cumprod(step_growth, axis=1)
    return paths


def _check_block_length(block_length: Optional[int], n_obs: int) -> int:
    if block_length is None:
        raise ValueError("block_length is required for model 'block_bootstrap'")
    length = int(block_length)
    if length < 1:
        raise ValueError("block_length must be >= 1")
    if length > n_obs:
        raise ValueError(f"block_length {length} exceeds the {n_obs} historical observations")
    return length


def _check_window(window_days: Optional[int], n_obs: int) -> Optional[int]:
    """Return the window length, or None when the whole history is sampled."""
    if window_days is None:
        return None
    if isinstance(window_days, (bool, np.bool_)) or not isinstance(window_days,
                                                                     (int, np.integer)):
        raise ValueError(f"window_days must be an integer, got {window_days!r}")
    window = int(window_days)
    if window < 1:
        raise ValueError("window_days must be >= 1")
    if window > n_obs:
        raise ValueError(f"window_days {window} exceeds the {n_obs} historical observations")
    # A window as long as the history is the plain model, with the same draws.
    return None if window == n_obs else window


def _check_cash_flows(
    contribution: float,
    contribution_every_days: Optional[int],
    dividend_yield: float,
    dividend_every_days: int,
) -> None:
    if not (math.isfinite(contribution) and contribution >= 0):
        raise ValueError(f"contribution must be a finite amount >= 0, got {contribution!r}")
    if contribution > 0:
        if contribution_every_days is None:
            raise ValueError("contribution_every_days is required when contribution > 0")
        if int(contribution_every_days) < 1:
            raise ValueError("contribution_every_days must be >= 1")
    if not (math.isfinite(dividend_yield) and 0 <= dividend_yield < 1):
        raise ValueError(f"dividend_yield must be a fraction in [0, 1), got {dividend_yield!r}")
    if int(dividend_every_days) < 1:
        raise ValueError("dividend_every_days must be >= 1")


# ---------------------------------------------------------------------------
# High-level projection
# ---------------------------------------------------------------------------

def project_value(
    historical_returns: pd.Series | np.ndarray | Sequence[float],
    horizon_days: int,
    start_value: float = 1.0,
    n_paths: int = 1000,
    percentiles: Sequence[float] = DEFAULT_PERCENTILES,
    model: str = "gbm",
    seed: Optional[int] = None,
    n_sample_paths: int = 50,
    block_length: Optional[int] = None,
    contribution: float = 0.0,
    contribution_every_days: Optional[int] = None,
    dividend_yield: float = 0.0,
    dividend_every_days: int = 63,
    window_days: Optional[int] = None,
    return_basis: Optional[str] = None,
) -> ProjectionResult:
    """Project future value with percentile bands over one horizon.

    Returns a :class:`ProjectionResult` carrying, for each requested
    percentile, the terminal value and the per-step band, plus a handful
    of individual sample paths for fan-chart plotting.
    """
    pcts = tuple(float(p) for p in percentiles)

    paths = simulate_paths(
        historical_returns,
        horizon_days=horizon_days,
        n_paths=n_paths,
        model=model,
        seed=seed,
        start_value=start_value,
        block_length=block_length,
        contribution=contribution,
        contribution_every_days=contribution_every_days,
        return_basis=return_basis,
        dividend_yield=dividend_yield,
        dividend_every_days=dividend_every_days,
        window_days=window_days,
    )
    n_payments = (
        horizon_days // int(contribution_every_days)
        if contribution > 0 and contribution_every_days is not None
        else 0
    )

    # Percentile across paths at every step -> shape (len(pcts), steps).
    band_matrix = np.percentile(paths, pcts, axis=0)
    bands = {p: band_matrix[i] for i, p in enumerate(pcts)}
    terminal = {p: float(band_matrix[i, -1]) for i, p in enumerate(pcts)}

    steps = np.arange(horizon_days + 1)
    n_show = min(n_sample_paths, paths.shape[0])
    sample_paths = paths[:n_show].copy()

    return ProjectionResult(
        start_value=float(start_value),
        horizon_days=int(horizon_days),
        percentiles=pcts,
        terminal=terminal,
        bands=bands,
        steps=steps,
        sample_paths=sample_paths,
        model=model,
        seed=seed,
        meta={
            "n_paths": int(n_paths),
            "block_length": block_length,
            "contribution": float(contribution),
            "contribution_every_days": contribution_every_days,
            "total_contributed": float(contribution) * n_payments,
            "return_basis": return_basis,
            "dividend_yield": float(dividend_yield),
            "dividend_every_days": int(dividend_every_days),
            "window_days": None if window_days is None else int(window_days),
        },
    )


def project_horizons(
    historical_returns: pd.Series | np.ndarray | Sequence[float],
    start_value: float = 1.0,
    horizons: Optional[Mapping[str, int]] = None,
    n_paths: int = 1000,
    percentiles: Sequence[float] = DEFAULT_PERCENTILES,
    model: str = "gbm",
    seed: Optional[int] = None,
    block_length: Optional[int] = None,
    contribution: float = 0.0,
    contribution_every_days: Optional[int] = None,
    dividend_yield: float = 0.0,
    dividend_every_days: int = 63,
    window_days: Optional[int] = None,
    return_basis: Optional[str] = None,
) -> dict[str, ProjectionResult]:
    """Project across several named horizons (issue #28 outlook table).

    Each horizon uses a fresh RNG seeded with ``seed`` so results are
    reproducible and independent of dict iteration order.
    """
    horizons = dict(horizons) if horizons is not None else dict(HORIZON_TRADING_DAYS)
    out: dict[str, ProjectionResult] = {}
    for label, days in horizons.items():
        out[label] = project_value(
            historical_returns,
            horizon_days=days,
            start_value=start_value,
            n_paths=n_paths,
            percentiles=percentiles,
            model=model,
            seed=seed,
            block_length=block_length,
            contribution=contribution,
            contribution_every_days=contribution_every_days,
            return_basis=return_basis,
            dividend_yield=dividend_yield,
            dividend_every_days=dividend_every_days,
            window_days=window_days,
        )
    return out


# ---------------------------------------------------------------------------
# Multi-symbol paths from the covariance matrix (issue #13)
# ---------------------------------------------------------------------------

_REBALANCE_MODES = ("none", "daily")


def _psd_factor(cov: np.ndarray) -> np.ndarray:
    """Matrix ``F`` with ``F @ F.T == cov`` for a symmetric positive semi-definite ``cov``.

    An eigen-decomposition is used instead of a Cholesky factor so that a
    singular matrix (a symbol with zero variance, or two perfectly
    correlated symbols) is accepted. Eigenvalues within rounding of zero
    are set to zero; a clearly negative eigenvalue is refused.
    """
    values, vectors = np.linalg.eigh(cov)
    scale = max(float(np.max(np.abs(values))), 0.0)
    if values.min() < -1e-12 * max(scale, 1e-300):
        raise ValueError("the return covariance matrix is not positive semi-definite")
    values = np.clip(values, 0.0, None)
    factor: np.ndarray = vectors * np.sqrt(values)
    return factor


def simulate_portfolio_paths(
    returns_by_symbol: Mapping[str, pd.Series],
    horizon_days: int,
    n_paths: int = 1000,
    weights: Optional[Mapping[str, float]] = None,
    seed: Optional[int] = None,
    start_value: float = 1.0,
    rebalance: str = "none",
    min_observations: int = 2,
    window_days: Optional[int] = None,
) -> dict[str, Any]:
    """Simulate correlated per-symbol paths and the portfolio value (issue #13).

    The daily *log* returns of the symbols, aligned on their common dates
    (inner join, as :func:`return_covariance` does), give a mean vector
    ``mu`` and a sample covariance matrix ``S`` (ddof=1). Each simulated
    day draws ``x = mu + F z`` with ``z`` standard normal and ``F F' = S``,
    so the symbols keep the historical correlation. This is the
    multivariate form of the ``"gbm"`` model of :func:`simulate_paths`; with
    one symbol and the same seed it gives the same paths.

    ``rebalance="none"`` (default) holds the starting weights as units:
    ``V_t = V_0 sum_i w_i G_i(t)``, with ``G_i(t)`` the cumulative gross
    growth of symbol ``i``. ``rebalance="daily"`` resets to the weights
    every day: ``V_t = V_{t-1} sum_i w_i g_i(t)``, the path a blended
    return series (:func:`portfolio_returns`) describes.

    ``window_days`` is the regime-aware sampling of :func:`simulate_paths`
    for several symbols: each path first draws one contiguous window of
    ``window_days`` consecutive common dates (rows sorted by date),
    uniformly over the history, and takes
    ``mu`` and ``S`` from that window only. The window is shared across the
    symbols, so a crash reaches every symbol of the paths whose window holds
    it, and none of the others. A one-row window has ``S = 0``. ``None``
    (default) or a window as long as the common history samples the whole
    history with the same draws. With one symbol and the same seed the paths
    equal the windowed ``"gbm"`` paths of :func:`simulate_paths`.

    Returns a dict: ``paths`` (n_paths x horizon_days+1) portfolio values,
    ``symbol_growth`` (n_paths x horizon_days+1 x n_symbols) cumulative
    gross growth per symbol starting at 1, ``symbols``, ``weights``,
    ``log_mean`` and ``log_covariance`` (daily, of the whole common
    history), ``n_observations``, ``rebalance``, ``window_days`` (``None``
    when the whole history is sampled) and ``window_first`` (the first row of
    each path's window in the common history, or ``None``).
    """
    if horizon_days < 1:
        raise ValueError("horizon_days must be >= 1")
    if n_paths < 1:
        raise ValueError("n_paths must be >= 1")
    if rebalance not in _REBALANCE_MODES:
        raise ValueError(f"rebalance must be one of {_REBALANCE_MODES}, got {rebalance!r}")
    if not returns_by_symbol:
        raise ValueError("returns_by_symbol must be non-empty")

    # Date order, so a window holds consecutive dates whatever the input row order.
    frame = pd.DataFrame(dict(returns_by_symbol)).dropna().sort_index()
    if len(frame) < min_observations:
        raise ValueError(
            f"{len(frame)} common dated observations across "
            f"{list(returns_by_symbol)}; at least {min_observations} are needed"
        )
    symbols = [str(s) for s in frame.columns]
    if weights is None:
        w = np.full(len(symbols), 1.0 / len(symbols))
    else:
        w = np.array([float(weights.get(sym, 0.0)) for sym in frame.columns], dtype=float)
        if np.any(w < 0):
            raise ValueError("weights must not be negative")
        if w.sum() <= 0:
            raise ValueError("weights must sum to a positive number")
        w = w / w.sum()

    log_r = np.log1p(frame.values.astype(float))
    mu = log_r.mean(axis=0)
    cov = np.atleast_2d(np.cov(log_r, rowvar=False, ddof=1))
    window = _check_window(window_days, len(frame))

    rng = np.random.default_rng(seed)
    first = None
    if window is None:
        factor = _psd_factor(cov)
        z = rng.standard_normal(size=(n_paths, horizon_days, len(symbols)))
        step_log = mu + z @ factor.T                 # (n_paths, horizon_days, n_symbols)
    else:
        # One window start per path, shared by every symbol (same draw order
        # as the windowed "gbm" model of simulate_paths).
        first = rng.integers(0, len(frame) - window + 1, size=n_paths)
        windows = log_r[first[:, None] + np.arange(window)]   # (n_paths, window, n_symbols)
        w_mu = windows.mean(axis=1)
        centred = windows - w_mu[:, None, :]
        if window > 1:
            w_cov = np.einsum("pti,ptj->pij", centred, centred) / (window - 1)
        else:
            w_cov = np.zeros((n_paths, len(symbols), len(symbols)))
        factors = np.stack([_psd_factor(c) for c in w_cov])
        z = rng.standard_normal(size=(n_paths, horizon_days, len(symbols)))
        step_log = w_mu[:, None, :] + z @ factors.transpose(0, 2, 1)

    symbol_growth = np.ones((n_paths, horizon_days + 1, len(symbols)))
    symbol_growth[:, 1:, :] = np.exp(np.cumsum(step_log, axis=1))

    paths = np.empty((n_paths, horizon_days + 1))
    if rebalance == "none":
        paths[:] = float(start_value) * (symbol_growth @ w)
    else:
        paths[:, 0] = float(start_value)
        paths[:, 1:] = float(start_value) * np.cumprod(np.exp(step_log) @ w, axis=1)

    return {
        "paths": paths,
        "symbol_growth": symbol_growth,
        "symbols": symbols,
        "weights": {sym: float(w[i]) for i, sym in enumerate(symbols)},
        "log_mean": mu,
        "log_covariance": cov,
        "n_observations": int(len(frame)),
        "rebalance": rebalance,
        "window_days": window,
        "window_first": first,
    }


def project_portfolio_value(
    returns_by_symbol: Mapping[str, pd.Series],
    horizon_days: int,
    start_value: float = 1.0,
    n_paths: int = 1000,
    weights: Optional[Mapping[str, float]] = None,
    percentiles: Sequence[float] = DEFAULT_PERCENTILES,
    seed: Optional[int] = None,
    n_sample_paths: int = 50,
    rebalance: str = "none",
    window_days: Optional[int] = None,
) -> ProjectionResult:
    """Percentile bands of a multi-symbol portfolio from correlated paths.

    The paths come from :func:`simulate_portfolio_paths`; the result has the
    form of :func:`project_value` (model ``"mvn_gbm"``), so
    :func:`fan_chart_spec` and :func:`format_outlook_table` take it.
    Cash flows are not modelled here.
    """
    pcts = tuple(float(p) for p in percentiles)
    sim = simulate_portfolio_paths(
        returns_by_symbol, horizon_days=horizon_days, n_paths=n_paths, weights=weights,
        seed=seed, start_value=start_value, rebalance=rebalance, window_days=window_days,
    )
    paths = sim["paths"]
    band_matrix = np.percentile(paths, pcts, axis=0)
    return ProjectionResult(
        start_value=float(start_value),
        horizon_days=int(horizon_days),
        percentiles=pcts,
        terminal={p: float(band_matrix[i, -1]) for i, p in enumerate(pcts)},
        bands={p: band_matrix[i] for i, p in enumerate(pcts)},
        steps=np.arange(horizon_days + 1),
        sample_paths=paths[: min(n_sample_paths, paths.shape[0])].copy(),
        model="mvn_gbm",
        seed=seed,
        meta={
            "n_paths": int(n_paths),
            "symbols": sim["symbols"],
            "weights": sim["weights"],
            "rebalance": rebalance,
            "n_observations": sim["n_observations"],
            "window_days": sim["window_days"],
            "block_length": None,
            "contribution": 0.0,
            "contribution_every_days": None,
            "total_contributed": 0.0,
            "dividend_yield": 0.0,
            "dividend_every_days": 63,
        },
    )


# ---------------------------------------------------------------------------
# Fan-chart spec (structured data for the plotting layer)
# ---------------------------------------------------------------------------

def fan_chart_spec(
    result: ProjectionResult,
    historical_values: Optional[Sequence[float]] = None,
    milestones: Optional[Sequence[float]] = None,
    title: str = "Portfolio Future Outlook",
) -> dict[str, Any]:
    """Build a plotting-layer-agnostic fan-chart spec from a result.

    The spec is plain JSON-able Python (lists/floats/strings) describing
    the elements the issue's Plotly fan chart needs: shaded P10-P90 band,
    median line, translucent sample paths, the current-value marker, an
    optional trailing-history segment, and milestone lines.

    Step axes are returned as plain int lists; value series as float lists.
    """
    steps = result.steps.tolist()

    # Shaded bands: pair the lowest with the highest available percentile.
    pcts_sorted = sorted(result.percentiles)
    band_specs = []
    if len(pcts_sorted) >= 2:
        lo, hi = pcts_sorted[0], pcts_sorted[-1]
        band_specs.append({
            "label": f"P{int(lo)}-P{int(hi)}",
            "lower_percentile": lo,
            "upper_percentile": hi,
            "lower": result.bands[lo].tolist(),
            "upper": result.bands[hi].tolist(),
            "fill": "light",
        })

    # Median line (P50 if present, else the central requested percentile).
    if 50.0 in result.bands:
        median_p = 50.0
    else:
        median_p = pcts_sorted[len(pcts_sorted) // 2]
    median_line = {
        "label": f"P{int(median_p)} (median)",
        "percentile": median_p,
        "values": result.bands[median_p].tolist(),
    }

    sample_lines = [row.tolist() for row in result.sample_paths]

    spec: dict[str, Any] = {
        "title": title,
        "model": result.model,
        "seed": result.seed,
        "horizon_days": result.horizon_days,
        "start_value": result.start_value,
        "x": {"steps": steps, "unit": "trading_days"},
        "bands": band_specs,
        "median": median_line,
        "sample_paths": sample_lines,
        "current_value_marker": {"step": 0, "value": result.start_value},
        "percentile_terminal": {
            f"P{int(p)}": result.terminal[p] for p in result.percentiles
        },
    }

    if historical_values is not None:
        hist = [float(v) for v in historical_values]
        # History flows in on negative steps ending at -1, transitioning to step 0.
        spec["history"] = {
            "steps": list(range(-len(hist), 0)),
            "values": hist,
        }

    if milestones is not None:
        spec["milestones"] = [float(m) for m in milestones]

    return spec


def fan_chart_figure(spec: Mapping[str, Any]) -> Any:
    """Plotly figure of a :func:`fan_chart_spec` spec.

    Traces in order: each shaded band as a lower and an upper line (the upper
    filled down to the lower, ``tonexty``), translucent sample paths, the
    median line, the trailing history when the spec has one, and the
    current-value marker. Milestones are dashed horizontal lines. The x axis
    is trading days from the projection origin.
    """
    import plotly.graph_objects as go

    x = spec["x"]["steps"]
    fig = go.Figure()
    for band in spec["bands"]:
        fig.add_trace(go.Scatter(x=x, y=band["lower"], name=band["label"], mode="lines",
                                 line={"width": 0}, showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=x, y=band["upper"], name=band["label"], mode="lines",
                                 line={"width": 0}, fill="tonexty",
                                 fillcolor="rgba(31, 119, 180, 0.2)"))
    for index, path in enumerate(spec["sample_paths"]):
        fig.add_trace(go.Scatter(x=x, y=path, name="Sample paths", mode="lines",
                                 line={"width": 1, "color": "rgba(100, 100, 100, 0.25)"},
                                 legendgroup="samples", showlegend=index == 0,
                                 hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=x, y=spec["median"]["values"], name=spec["median"]["label"],
                             mode="lines", line={"width": 2, "color": "rgb(31, 119, 180)"}))
    if "history" in spec:
        history = spec["history"]
        fig.add_trace(go.Scatter(x=history["steps"], y=history["values"], name="History",
                                 mode="lines", line={"width": 2, "color": "rgb(60, 60, 60)"}))
    marker = spec["current_value_marker"]
    fig.add_trace(go.Scatter(x=[marker["step"]], y=[marker["value"]], name="Current value",
                             mode="markers", marker={"size": 9, "color": "rgb(0, 0, 0)"}))
    for level in spec.get("milestones", []):
        fig.add_hline(y=level, line_dash="dash", line_width=1)
    seed = "unseeded" if spec["seed"] is None else f"seed {spec['seed']}"
    fig.update_layout(title=spec["title"], xaxis_title="Trading days from today",
                      yaxis_title="Value",
                      annotations=[{"text": f"Model: {spec['model']}, {seed}",
                                    "xref": "paper", "yref": "paper", "x": 0, "y": -0.15,
                                    "showarrow": False}])
    return fig


def write_fan_chart(spec: Mapping[str, Any], *paths: str | os.PathLike[str]) -> list[Any]:
    """Write the :func:`fan_chart_figure` of ``spec`` to each path, ``.html`` or ``.png``.

    HTML embeds plotly.js, so the file opens offline. PNG needs the optional
    ``kaleido`` package. Returns the paths written, as :class:`pathlib.Path`.
    """
    from pathlib import Path

    targets = [Path(p) for p in paths]
    bad = [str(p) for p in targets if p.suffix.lower() not in (".html", ".png")]
    if bad:
        raise ValueError(f"fan chart paths must end in .html or .png, got {bad}")
    fig = fan_chart_figure(spec)
    for target in targets:
        if target.suffix.lower() == ".html":
            fig.write_html(str(target), include_plotlyjs=True, full_html=True)
        else:
            fig.write_image(str(target))
    return targets


# ---------------------------------------------------------------------------
# Terminal outlook table
# ---------------------------------------------------------------------------

def _cash_flow_line(meta: Mapping[str, Any], money: Any) -> str:
    """One line naming the modelled cash flows, or "" when there are none."""
    parts = []
    if meta.get("contribution", 0.0) > 0:
        parts.append(
            f"contribution {money(meta['contribution'])} every "
            f"{meta['contribution_every_days']} trading days"
        )
    if meta.get("dividend_yield", 0.0) > 0:
        parts.append(
            f"dividends {meta['dividend_yield'] * 100:g} % a year reinvested every "
            f"{meta['dividend_every_days']} trading days"
        )
    return ("Cash flows (values above include them): " + "; ".join(parts)) if parts else ""


def format_outlook_table(
    results: Mapping[str, ProjectionResult],
    as_of: Optional[str] = None,
    percentiles: Sequence[float] = DEFAULT_PERCENTILES,
    currency: str = "$",
    title: str = "Portfolio Future Outlook",
) -> str:
    """Render :func:`project_horizons` output as the terminal outlook table.

    One row per horizon, in the order of ``results``, with the terminal
    value at each requested percentile rounded to whole currency units.
    The model and seed line and :data:`OUTLOOK_CAVEATS` follow the table.
    When the result models cash flows (contributions or reinvested
    dividends), the held-unchanged caveat names them as the exception.
    A daily-rebalanced multi-symbol result (:func:`project_portfolio_value`)
    states the daily rebalancing in place of that caveat.

    Raises ``ValueError`` when ``results`` is empty, when the horizons do
    not share one start value, or when a requested percentile is missing
    from a result.
    """
    if not results:
        raise ValueError("results is empty")
    pcts = tuple(float(p) for p in percentiles)
    items = list(results.items())
    start = items[0][1].start_value
    for label, res in items:
        if not np.isclose(res.start_value, start):
            raise ValueError(f"horizon {label!r} has start value {res.start_value}, expected {start}")
        missing = [p for p in pcts if p not in res.terminal]
        if missing:
            raise ValueError(f"horizon {label!r} has no percentile {missing}")

    def money(value: float) -> str:
        return f"{currency}{value:,.0f}"

    label_width = max(len(label) for label, _ in items) + 1
    cells = [[money(res.terminal[p]) for p in pcts] for _, res in items]
    heads = [f"P{p:g} ({_PERCENTILE_NAMES[p]})" if p in _PERCENTILE_NAMES else f"P{p:g}" for p in pcts]
    width = max(len(c) for c in [*heads, *(c for row in cells for c in row)]) + 2

    first = items[0][1]
    lines = [f"{title} (as of {as_of})" if as_of else title, f"Current value: {money(start)}", ""]
    lines.append(" " * label_width + "".join(h.rjust(width) for h in heads))
    for (label, _), row in zip(items, cells):
        lines.append(f"{label}:".ljust(label_width) + "".join(c.rjust(width) for c in row))
    seed = "unseeded" if first.seed is None else f"seed {first.seed}"
    lines += ["", f"Model: {first.model}, {seed}"]
    flows = _cash_flow_line(first.meta, money)
    if flows:
        lines.append(flows)
    lines += ["", "Caveats:"]
    for c in OUTLOOK_CAVEATS:
        if c == _HELD_UNCHANGED and first.meta.get("rebalance") == "daily":
            c = _DAILY_REBALANCE
        elif c == _HELD_UNCHANGED and flows:
            c = f"{_HELD_UNCHANGED} apart from the cash flows stated above"
        lines.append(f"- {c}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Per-symbol variance drivers (issue #13)
# ---------------------------------------------------------------------------

# Caveats printed under every variance-driver table (issue #13).
VARIANCE_DRIVER_CAVEATS: tuple[str, ...] = (
    "Shares are historical risk contributions, not forecasts of which holding will move",
    "Covariance is estimated from the dates every symbol has, so a short common history "
    "dominates the estimate",
    "A negative share means the holding offset the rest of the portfolio over this history",
    "The annual range is a volatility multiple, not a probability interval; returns are not normal",
    "Weights are the caller's and are held constant; transactions and dividends are not modelled",
)


def return_covariance(
    returns_by_symbol: Mapping[str, pd.Series],
    min_observations: int = 2,
) -> pd.DataFrame:
    """Sample covariance matrix (ddof=1) of daily simple returns.

    Symbols are aligned on the dates every one of them has (inner join),
    as :func:`portfolio_returns` does, and the column order follows
    ``returns_by_symbol``.

    Raises ``ValueError`` when the mapping is empty or when fewer than
    ``min_observations`` common dates remain.
    """
    if not returns_by_symbol:
        raise ValueError("returns_by_symbol must be non-empty")
    frame = pd.DataFrame(dict(returns_by_symbol)).dropna()
    if len(frame) < min_observations:
        raise ValueError(
            f"{len(frame)} common dated observations across "
            f"{list(returns_by_symbol)}; at least {min_observations} are needed"
        )
    return frame.cov(ddof=1)


def variance_drivers(
    returns_by_symbol: Mapping[str, pd.Series],
    weights: Optional[Mapping[str, float]] = None,
    top_n: Optional[int] = None,
    range_z: float = 1.0,
    trading_days_per_year: int = TRADING_DAYS_PER_YEAR,
) -> dict[str, Any]:
    """Break the portfolio variance down by symbol (issue #13 variance drivers).

    Uses the standard risk-contribution decomposition of a linear
    portfolio: with weights ``w`` and covariance matrix ``S``, the
    portfolio variance is ``w' S w`` and symbol ``i`` contributes
    ``w_i (S w)_i``, that is its weight times its covariance with the
    portfolio. The contributions sum to the portfolio variance exactly,
    so the shares sum to 1. A symbol that moved against the rest of the
    portfolio takes a negative share.

    Parameters
    ----------
    returns_by_symbol:
        Daily *simple* returns per symbol, aligned on their common dates.
    weights:
        Portfolio weights; equal weight by default, normalised to sum to 1.
    top_n:
        Keep only the ``top_n`` largest shares in ``drivers``; the
        portfolio figures still describe the whole portfolio.
    range_z:
        Volatility multiple behind ``annual_range_pct`` (1.0 gives one
        annualised standard deviation).
    trading_days_per_year:
        Annualisation factor for daily volatility.

    Returns a dict with the portfolio variance and annualised volatility,
    the weights used, the number of common observations, and ``drivers``:
    one entry per symbol with its weight, annualised volatility, annual
    range in percent, correlation with the portfolio, variance
    contribution and share, ranked by share.
    """
    symbols_in = list(returns_by_symbol)
    if len(symbols_in) < 2:
        raise ValueError(
            "variance_drivers needs at least two symbols; "
            f"got {len(symbols_in)}"
        )
    if top_n is not None and int(top_n) < 1:
        raise ValueError("top_n must be >= 1")
    if not float(range_z) > 0:
        raise ValueError("range_z must be positive")
    if int(trading_days_per_year) < 1:
        raise ValueError("trading_days_per_year must be >= 1")

    cov = return_covariance(returns_by_symbol)
    symbols = list(cov.columns)

    if weights is None:
        w = np.full(len(symbols), 1.0 / len(symbols))
    else:
        w = np.array([float(weights.get(sym, 0.0)) for sym in symbols], dtype=float)
        if np.any(w < 0):
            raise ValueError("weights must not be negative")
        total = w.sum()
        if total <= 0:
            raise ValueError("weights must sum to a positive number")
        w = w / total

    cov_values = cov.values
    cov_with_portfolio = cov_values @ w          # (S w)_i
    contributions = w * cov_with_portfolio       # w_i (S w)_i
    portfolio_variance = float(w @ cov_with_portfolio)
    if portfolio_variance <= 0:
        raise ValueError(
            "portfolio variance is zero over the common history; "
            "variance shares are not defined"
        )
    portfolio_sigma_daily = math.sqrt(portfolio_variance)
    annual = math.sqrt(int(trading_days_per_year))

    drivers: list[dict[str, Any]] = []
    for i, symbol in enumerate(symbols):
        sigma_daily = math.sqrt(max(float(cov_values[i, i]), 0.0))
        sigma_annual = sigma_daily * annual
        corr = (
            float(cov_with_portfolio[i]) / (sigma_daily * portfolio_sigma_daily)
            if sigma_daily > 0
            else 0.0
        )
        drivers.append({
            "symbol": symbol,
            "weight": float(w[i]),
            "volatility_daily": sigma_daily,
            "volatility_annual": sigma_annual,
            "annual_range_pct": 100.0 * float(range_z) * sigma_annual,
            "correlation_with_portfolio": corr,
            "variance_contribution": float(contributions[i]),
            "variance_share": float(contributions[i]) / portfolio_variance,
        })

    drivers.sort(key=lambda d: d["variance_share"], reverse=True)
    for rank, driver in enumerate(drivers, 1):
        driver["rank"] = rank
    kept = drivers if top_n is None else drivers[: int(top_n)]

    return {
        "symbols": symbols,
        "weights": {sym: float(w[i]) for i, sym in enumerate(symbols)},
        "observations": int(len(pd.DataFrame(dict(returns_by_symbol)).dropna())),
        "portfolio_variance_daily": portfolio_variance,
        "portfolio_volatility_daily": portfolio_sigma_daily,
        "portfolio_volatility_annual": portfolio_sigma_daily * annual,
        "range_z": float(range_z),
        "trading_days_per_year": int(trading_days_per_year),
        "drivers": kept,
        "symbols_omitted": len(drivers) - len(kept),
        "method": (
            "risk contribution w_i (S w)_i of the sample covariance matrix S (ddof=1); "
            "contributions sum to the portfolio variance w' S w"
        ),
        "caveats": list(VARIANCE_DRIVER_CAVEATS),
    }


def format_variance_drivers_table(
    drivers: Mapping[str, Any],
    title: str = "Biggest variance drivers",
) -> str:
    """Render :func:`variance_drivers` output as a terminal table."""
    rows = list(drivers["drivers"])
    if not rows:
        raise ValueError("no drivers to render")
    z = float(drivers["range_z"])
    width = max(len(str(r["symbol"])) for r in rows)
    lines = [
        f"{title} (over {drivers['observations']} common dated observations)",
        "",
        f"{'Symbol'.ljust(width)}  {'Weight':>7}  {'Share':>7}  "
        f"{'Annual range':>13}  {'Corr':>6}",
    ]
    for r in rows:
        lines.append(
            f"{str(r['symbol']).ljust(width)}  {r['weight'] * 100:6.1f}%  "
            f"{r['variance_share'] * 100:6.1f}%  "
            f"{'+/-' + format(r['annual_range_pct'], '.1f') + '%':>13}  "
            f"{r['correlation_with_portfolio']:6.2f}"
        )
    if drivers.get("symbols_omitted"):
        lines.append(f"({drivers['symbols_omitted']} further symbol(s) not shown)")
    lines += [
        "",
        f"Portfolio volatility: {drivers['portfolio_volatility_annual'] * 100:.1f}% annualised; "
        f"annual range at z = {z:g}",
        "",
        "Caveats:",
    ]
    lines += [f"- {c}" for c in VARIANCE_DRIVER_CAVEATS]
    return "\n".join(lines)
