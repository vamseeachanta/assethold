"""Describe recent price levels and independently compare position weights."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date
from math import fsum, isclose, isfinite
from typing import Any, NamedTuple

from assethold.analysis.daily_strategy.fetcher import MarketSnapshot
from assethold.analysis.daily_strategy.loader import Position

UNAVAILABLE = "not available"
DISCLOSURE = "No forecasting value has been shown for these price labels."
METHOD = (
    "The price score combines RSI, position in the 52-week range and distance "
    "from the 50- and 200-day averages in the ratio 25/20/20/15. "
    "Positive scores indicate lower recent price levels. Weight limits are separate."
)
LEGACY_LABELS = {
    "STRONG BUILD": "Far below recent levels",
    "BUILD": "Below recent levels",
    "HOLD": "Near recent levels",
    "TRIM": "Above recent levels",
    "STRONG TRIM": "Far above recent levels",
}
LABELS = tuple(LEGACY_LABELS.values())
SIGNAL_ORDER = {label: i for i, label in enumerate(LABELS)}


def neutral_label(label: str) -> str:
    return LEGACY_LABELS.get(label, label)


def _score_to_signal(score: float) -> str:
    for threshold, label in zip((0.50, 0.20, -0.20, -0.50), LABELS):
        if score >= threshold:
            return label
    return LABELS[-1]


@dataclass
class PositionSignal:
    """A missing score has a reason in rationale and can still have a weight."""

    position: Position
    snapshot: MarketSnapshot | None
    score: float | None
    signal: str
    rationale: list[str] = field(default_factory=list)
    accounts: tuple[Position, ...] = ()
    weight_status: str = "not available (no weight limits configured)"

    def __post_init__(self) -> None:
        self.signal = neutral_label(self.signal)


def account_signals(signals: list[PositionSignal]) -> dict[str, list[PositionSignal]]:
    """Show each account's own quantity with the single portfolio-wide score."""
    grouped: dict[str, list[PositionSignal]] = defaultdict(list)
    for signal in signals:
        for pos in signal.accounts or (signal.position,):
            grouped[pos.account].append(replace(signal, position=pos))
    return grouped


def _combine(parts: list[Position]) -> Position:
    if len(parts) == 1:
        return parts[0]
    shares = fsum(p.shares for p in parts)
    basis = None
    costs = [p.shares * p.avg_cost_basis for p in parts if p.avg_cost_basis is not None]
    if shares and len(costs) == len(parts):
        basis = fsum(costs) / shares
    return Position("Combined", "", parts[0].ticker, shares, True, basis)


def portfolio_total(signals: list[PositionSignal], cash: float = 0.0) -> float | None:
    """A partial sum cannot serve as a denominator."""
    held = [s for s in signals if s.position.tradeable and s.position.shares > 0]
    values = [cash]
    for sig in held:
        if sig.snapshot is None:
            return None
        values.append(sig.position.shares * sig.snapshot.current_price)
    total = fsum(values)
    return total if total > 0 else None


class PriceInputs(NamedTuple):
    rsi: float
    range_pct: float
    sma_50: float
    sma_200: float


def price_inputs(snap: MarketSnapshot) -> PriceInputs | str:
    """Return all four score inputs together or the reason a score is unavailable."""
    low, high = snap.week52_low, snap.week52_high
    if (
        low is None
        or high is None
        or not 0 < low < high
        or not isfinite(high)
        or not low <= snap.current_price <= high
        or snap.pct_from_52w_low is None
        or not 0 <= snap.pct_from_52w_low <= 100
    ):
        return "missing or invalid 52-week low or high"
    if snap.sma_200 is None or not isfinite(snap.sma_200) or snap.sma_200 <= 0:
        return "insufficient history for 200-day average"
    if snap.sma_50 is None or not isfinite(snap.sma_50) or snap.sma_50 <= 0:
        return "insufficient history for 50-day average"
    if snap.rsi_14 is None or not 0 <= snap.rsi_14 <= 100:
        return "missing or invalid RSI"
    return PriceInputs(snap.rsi_14, snap.pct_from_52w_low, snap.sma_50, snap.sma_200)


def _weight_status(
    shares: float, price: float, total: float | None, limits: dict
) -> str:
    if not shares or not isfinite(shares) or shares < 0:
        return "not available (no shares)"
    if not total or not isfinite(total) or total <= 0:
        return "not available (missing portfolio value)"
    actual = shares * price * 100 / total
    notes = []
    for key, name in (("target_weight", "target"), ("max_weight", "maximum")):
        if key not in limits:
            continue
        try:
            limit = float(limits[key])
        except (TypeError, ValueError):
            limit = float("nan")
        if not 0 <= limit <= 100:
            notes.append(f"not available (invalid {name})")
            continue
        relation = "over" if actual > limit else "under"
        if isclose(actual, limit, rel_tol=1e-14):
            relation = "at"
        notes.append(f"{relation} {name} {limit:g}%")
    if not notes:
        return "not available (no weight limits configured)"
    return f"{actual:.2f}% " + ", ".join(notes)


class SignalEngine:
    """Use the same four price inputs for live reports and historical replay."""

    def __init__(self, config: dict[str, Any] | None = None):
        cfg = config or {}
        scoring = cfg.get("scoring", {})
        self._rsi_oversold = float(scoring.get("rsi_oversold", 30))
        self._rsi_overbought = float(scoring.get("rsi_overbought", 70))
        self._targets = {k.upper(): v for k, v in cfg.get("targets", {}).items()}

    def score(
        self,
        position: Position,
        snapshot: MarketSnapshot | None,
        portfolio_value: float | None = None,
        *,
        as_of: date | None = None,
    ) -> PositionSignal:
        reason = snapshot.price_issue(as_of or date.today()) if snapshot else None
        if not position.tradeable:
            reason = "Non-tradeable position"
        if snapshot is None or reason:
            reason = reason or "missing price snapshot"
            return PositionSignal(
                position, None, None, UNAVAILABLE, [reason], weight_status=f"not available ({reason})"
            )

        snap = snapshot
        weight = _weight_status(
            position.shares,
            snap.current_price,
            portfolio_value,
            self._targets.get(position.ticker.upper()) or {},
        )
        inputs = price_inputs(snap)
        if isinstance(inputs, str):
            return PositionSignal(position, snap, None, UNAVAILABLE, [inputs], weight_status=weight)

        rsi = self._rsi_signal(inputs.rsi)
        location = round(1 - 2 * (inputs.range_pct / 100), 3)
        gap50 = (inputs.sma_50 - snap.current_price) / inputs.sma_50
        gap200 = (inputs.sma_200 - snap.current_price) / inputs.sma_200
        short = max(-0.5, min(0.5, 5 * gap50))
        long = max(-0.5, min(0.75, 5 * gap200))
        score = (25 * rsi + 20 * location + 20 * short + 15 * long) / 80
        notes = [
            f"RSI {inputs.rsi:.1f}",
            f"Price at {inputs.range_pct:.1f}% of the 52-week range",
            f"Price relative to 50-day SMA {-gap50:+.1%}",
            f"Price relative to 200-day SMA {-gap200:+.1%}",
        ]
        return PositionSignal(
            position, snap, round(score, 3), _score_to_signal(score), notes, weight_status=weight
        )

    def score_batch(
        self,
        positions: list[Position],
        snapshots: dict[str, MarketSnapshot | None],
        portfolio_value: float | None = None,
    ) -> list[PositionSignal]:
        """Score each ticker once while keeping the account quantities for reports."""
        today = date.today()
        groups: dict[str, list[Position]] = defaultdict(list)
        results = []
        for pos in positions:
            if not pos.tradeable:
                results.append(self.score(pos, None, as_of=today))
                continue
            groups[pos.ticker].append(pos)
            if pos.shares and snapshots.get(pos.ticker) is None:
                portfolio_value = None

        for ticker, parts in groups.items():
            combined = _combine(parts)
            snap = snapshots.get(ticker)
            if combined.shares and snap is not None:
                issue = snap.price_issue(today)
                if issue:
                    raise ValueError(f"not available: {ticker} {issue}")
            signal = self.score(combined, snap, portfolio_value, as_of=today)
            signal.accounts = tuple(parts)
            results.append(signal)
        return results

    def _rsi_signal(self, rsi: float) -> float:
        if rsi <= self._rsi_oversold:
            return 1.0
        if rsi >= self._rsi_overbought:
            return -1.0
        mid = (self._rsi_oversold + self._rsi_overbought) / 2
        half_range = (self._rsi_overbought - self._rsi_oversold) / 2
        return round((mid - rsi) / half_range, 3)
