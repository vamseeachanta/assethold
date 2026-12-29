"""Offline replay of descriptive price labels on user-supplied trading sessions."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from assethold.analysis.daily_strategy.fetcher import (
    MarketSnapshot,
    price_indicators,
    range_percentages,
)
from assethold.analysis.daily_strategy.loader import Position
from assethold.analysis.daily_strategy.signals import LABELS, UNAVAILABLE, SignalEngine

HORIZONS = (21, 63, 252)


@dataclass
class Replay:
    daily: pd.DataFrame
    summary: pd.DataFrame
    comparison: pd.DataFrame


def _score_prices(prices: pd.DataFrame, engine: SignalEngine) -> pd.DataFrame:
    """Use only trailing windows. No return column exists during scoring."""
    parts = []
    for ticker, group in prices.groupby("ticker"):
        if len(group) < 252:
            raise ValueError(f"not available for {ticker} (need 252 closes)")
        position = Position("SYNTHETIC", "", ticker, 0, True, None)
        frame = price_indicators(group)
        window = frame.close.rolling(252)
        frame["low"] = window.min()
        frame["high"] = window.max()
        frame = frame.iloc[251:].copy()
        scores, labels, reasons = [], [], []
        for row in frame.itertuples():
            day = row.date.date()
            pct_low, pct_high = range_percentages(row.close, row.low, row.high)
            snap = MarketSnapshot(
                ticker=ticker,
                price_as_of=day,
                current_price=row.close,
                week52_low=row.low,
                week52_high=row.high,
                pct_from_52w_low=pct_low,
                pct_from_52w_high=pct_high,
                rsi_14=row.rsi_14,
                sma_50=row.sma_50,
                sma_200=row.sma_200,
                pe_ratio=None,
                price_to_book=None,
            )
            result = engine.score(position, snap, as_of=day)
            scores.append(result.score)
            labels.append(result.signal)
            reasons.append(result.rationale[0] if result.score is None else "")
        frame["score"], frame["label"], frame["reason"] = scores, labels, reasons
        parts.append(frame)
    return pd.concat(parts, ignore_index=True)


def _year_range(excess: pd.Series, draws: int, seed: int) -> tuple[float, float]:
    """Resample calendar years jointly across funds, preserving observation weights."""
    blocks = excess.groupby(level=0).agg(["sum", "count"])
    rng = np.random.default_rng(seed)
    sample = rng.integers(len(blocks), size=(draws, len(blocks)))
    totals = blocks["sum"].to_numpy()[sample].sum(axis=1)
    counts = blocks["count"].to_numpy()[sample].sum(axis=1)
    return tuple(np.quantile(totals / counts, [0.05, 0.95]))


def _summarize(frame: pd.DataFrame, period: str, draws: int, seed: int):
    """Calculate matched returns inside each sample, never across its boundary."""
    for h in HORIZONS:
        returns = frame.groupby("ticker").close.shift(-h) / frame.close - 1
        returns = returns.where(frame.label != UNAVAILABLE)
        baseline = returns.groupby(frame.ticker).transform("mean")
        for label in LABELS:
            mask = (frame.label == label) & returns.notna()
            result = dict(
                period=period,
                horizon=h,
                label=label,
                observations=int(mask.sum()),
                mean_return=None,
                fund_mean=None,
                excess=None,
                p05=None,
                p95=None,
            )
            if not mask.any():
                reason = f"not available (no complete {h}-day returns for label)"
                yield dict(result, status=reason, range_status=reason)
                continue
            excess = returns[mask] - baseline[mask]
            excess.index = frame.loc[mask, "date"].dt.year
            result.update(
                mean_return=returns[mask].mean(),
                fund_mean=baseline[mask].mean(),
                excess=excess.mean(),
                status="available",
            )
            if excess.index.nunique() < 2:
                result.update(
                    range_status="not available (need at least two signal years)"
                )
            else:
                lo, hi = _year_range(excess, draws, seed)
                result.update(p05=lo, p95=hi, range_status="available")
            yield result


def _compare(frame: pd.DataFrame, period: str, cost: float, tickers: list[str]):
    """One independent exposure path per label. Cash earns zero between runs."""
    for ticker in tickers:
        group = frame[frame.ticker == ticker]
        prices = group.close.to_numpy()
        # At t+1 close we can first act on t. Last possible exit is the final close.
        labels = group.label.to_numpy()[:-2]
        for label in LABELS:
            result = dict(
                period=period,
                ticker=ticker,
                label=label,
                trades=None,
                buy_hold=None,
                net_return=None,
                difference=None,
            )
            active = labels == label
            if UNAVAILABLE in labels:
                yield dict(result, status="not available (missing price score)")
            elif not active.any():
                yield dict(
                    result, status="not available (no next-close interval for label)"
                )
            else:
                trades = int(np.count_nonzero(np.diff(np.r_[False, active, False])))
                gross = np.prod((prices[2:] / prices[1:-1])[active])
                net = gross * (1 - cost) ** trades - 1
                benchmark = prices[-1] / prices[1] * (1 - cost) ** 2 - 1
                result.update(
                    trades=trades,
                    buy_hold=benchmark,
                    net_return=net,
                    difference=net - benchmark,
                    status="available",
                )
                yield result


def replay(
    prices: pd.DataFrame,
    *,
    cost_bps: float,
    draws: int = 1000,
    seed: int = 0,
    config: dict | None = None,
) -> Replay:
    """Replay a long table of ticker, date and adjusted close (one row per session).

    Returns are fractions. Summary rows pool observations after centering each
    ticker within its horizon and period. The separate comparison charges basis
    points on every entry and exit. No data is downloaded or persisted.
    """
    if (
        not isinstance(prices, pd.DataFrame)
        or prices.empty
        or not {"ticker", "date", "close"}.issubset(prices)
    ):
        raise ValueError("not available (need ticker, date and close)")
    if (
        not isinstance(cost_bps, (int, float))
        or not 0 <= cost_bps < 10000
        or not isinstance(draws, int)
        or draws < 1
    ):
        raise ValueError("not available (invalid cost or draw count)")
    data = prices[["ticker", "date", "close"]].copy()
    data["date"] = pd.to_datetime(data.date, errors="coerce").dt.normalize()
    data["close"] = pd.to_numeric(data.close, errors="coerce")
    if (
        data.isna().any().any()
        or not np.isfinite(data.close).all()
        or (data.close <= 0).any()
        or data.duplicated(["ticker", "date"]).any()
        or data.ticker.eq("").any()
    ):
        raise ValueError(
            "not available (need unique dated sessions and positive finite closes)"
        )
    daily = _score_prices(data.sort_values(["ticker", "date"]), SignalEngine(config))
    for h in HORIZONS:
        future = daily.groupby("ticker").close.shift(-h)
        daily[f"return_{h}"] = future / daily.close - 1
        daily[f"status_{h}"] = np.where(
            future.isna(), f"not available (incomplete {h}-day window)", "available"
        )
    dates = daily.date.drop_duplicates().sort_values()
    midpoint = dates.iloc[len(dates) // 2]
    tickers = daily.ticker.unique().tolist()
    summary, comparison = [], []
    for period, frame in (
        ("all", daily),
        ("first", daily[daily.date < midpoint]),
        ("second", daily[daily.date >= midpoint]),
    ):
        summary.extend(_summarize(frame, period, draws, seed))
        comparison.extend(_compare(frame, period, cost_bps / 10000, tickers))
    return Replay(
        daily,
        pd.DataFrame(summary).set_index(["period", "horizon", "label"]),
        pd.DataFrame(comparison).set_index(["period", "ticker", "label"]),
    )
