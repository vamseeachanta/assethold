"""Describe recent price levels and independently compare position weights."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from math import isclose, isfinite
from typing import Any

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
    weight_status: str = "not available (no weight limits configured)"

    def __post_init__(self):
        self.signal = neutral_label(self.signal)


def price_issue(snapshot: MarketSnapshot | None, as_of: date) -> str | None:
    return "missing price snapshot" if snapshot is None else snapshot.price_issue(as_of)


def portfolio_total(signals: list[PositionSignal]) -> float | None:
    """A partial sum cannot serve as a denominator."""
    held = [s for s in signals if s.position.tradeable and s.position.shares > 0]
    if not held or any(s.snapshot is None for s in held):
        return None
    return sum(s.position.shares * s.snapshot.current_price for s in held)


def _indicator_issue(snap: MarketSnapshot) -> str | None:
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
    for window, value in ((200, snap.sma_200), (50, snap.sma_50)):
        if value is None or not isfinite(value) or value <= 0:
            return f"insufficient history for {window}-day average"
    if snap.rsi_14 is None or not 0 <= snap.rsi_14 <= 100:
        return "missing or invalid RSI"
    return None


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
        combined_shares: float | None = None,
    ) -> PositionSignal:
        reason = price_issue(snapshot, as_of or date.today())
        if not position.tradeable:
            reason = "Non-tradeable position"
        if reason:
            return PositionSignal(
                position, None, None, UNAVAILABLE, [reason], f"not available ({reason})"
            )

        assert snapshot is not None  # price_issue checked this above
        snap = snapshot
        weight = _weight_status(
            position.shares if combined_shares is None else combined_shares,
            snap.current_price,
            portfolio_value,
            self._targets.get(position.ticker.upper()) or {},
        )
        reason = _indicator_issue(snap)
        if reason:
            return PositionSignal(position, snap, None, UNAVAILABLE, [reason], weight)

        rsi = self._rsi_signal(snap.rsi_14)
        location = round(1 - 2 * (snap.pct_from_52w_low / 100), 3)
        gap50 = (snap.sma_50 - snap.current_price) / snap.sma_50
        gap200 = (snap.sma_200 - snap.current_price) / snap.sma_200
        short = max(-0.5, min(0.5, 5 * gap50))
        long = max(-0.5, min(0.75, 5 * gap200))
        score = (25 * rsi + 20 * location + 20 * short + 15 * long) / 80
        notes = [
            f"RSI {snap.rsi_14:.1f}",
            f"Price at {snap.pct_from_52w_low:.1f}% of the 52-week range",
            f"Price relative to 50-day SMA {-gap50:+.1%}",
            f"Price relative to 200-day SMA {-gap200:+.1%}",
        ]
        return PositionSignal(
            position, snap, round(score, 3), _score_to_signal(score), notes, weight
        )

    def score_batch(
        self,
        positions: list[Position],
        snapshots: dict[str, MarketSnapshot | None],
        portfolio_value: float | None = None,
    ) -> list[PositionSignal]:
        today = date.today()
        shares = defaultdict(float)
        for pos in positions:
            if pos.tradeable and pos.shares > 0:
                shares[pos.ticker] += pos.shares
                if price_issue(snapshots.get(pos.ticker), today):
                    portfolio_value = None
        return [
            self.score(
                pos,
                snapshots.get(pos.ticker),
                portfolio_value,
                as_of=today,
                combined_shares=shares[pos.ticker],
            )
            for pos in positions
        ]

    def _rsi_signal(self, rsi: float) -> float:
        if rsi <= self._rsi_oversold:
            return 1.0
        if rsi >= self._rsi_overbought:
            return -1.0
        mid = (self._rsi_oversold + self._rsi_overbought) / 2
        half_range = (self._rsi_overbought - self._rsi_oversold) / 2
        return round((mid - rsi) / half_range, 3)
