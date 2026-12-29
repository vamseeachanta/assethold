# SYNTHETIC test fixtures.
"""
Unit tests for SignalEngine.

All inputs are synthetic — no real market data or network calls.
"""

from datetime import date
from typing import Optional

import pytest

from assethold.analysis.daily_strategy.fetcher import MarketSnapshot
from assethold.analysis.daily_strategy.loader import Position
from assethold.analysis.daily_strategy.signals import SignalEngine, _score_to_signal


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _position(
    ticker: str = "BRKB",
    shares: float = 50.0,
    tradeable: bool = True,
    account: str = "Individual - TOD",
    avg_cost: Optional[float] = 300.0,
) -> Position:
    return Position(
        account=account,
        account_number="X00000001",
        ticker=ticker,
        shares=shares,
        tradeable=tradeable,
        avg_cost_basis=avg_cost,
    )


def _snapshot(
    ticker: str = "BRKB",
    current_price: float = 300.0,
    week52_high: float = 360.0,
    week52_low: float = 240.0,
    pct_from_52w_low: float = 50.0,
    pct_from_52w_high: float = 16.7,
    rsi_14: Optional[float] = 50.0,
    sma_50: Optional[float] = 295.0,
    sma_200: Optional[float] = 280.0,
    pe_ratio: Optional[float] = 20.0,
    price_to_book: Optional[float] = 1.5,
) -> MarketSnapshot:
    return MarketSnapshot(
        ticker=ticker,
        current_price=current_price,
        price_as_of=date.today(),
        week52_high=week52_high,
        week52_low=week52_low,
        pct_from_52w_low=pct_from_52w_low,
        pct_from_52w_high=pct_from_52w_high,
        rsi_14=rsi_14,
        sma_50=sma_50,
        sma_200=sma_200,
        pe_ratio=pe_ratio,
        price_to_book=price_to_book,
    )


def _engine(extra_config: Optional[dict] = None) -> SignalEngine:
    cfg = {
        "scoring": {"rsi_oversold": 30, "rsi_overbought": 70},
        "targets": {
            "BRKB": {"mode": "managed", "target_weight": 25.0},
            "VOO": {"mode": "managed", "target_weight": 25.0},
            "XOM": {"mode": "trim_only", "max_weight": 15.0},
            "RIG": {"mode": "trim_only", "max_weight": 10.0},
        },
    }
    if extra_config:
        cfg.update(extra_config)
    return SignalEngine(cfg)


# ---------------------------------------------------------------------------
# Score-to-signal label mapping
# ---------------------------------------------------------------------------


class TestScoreToSignal:
    @pytest.mark.parametrize(
        "score,expected",
        [
            (0.51, "Far below recent levels"),
            (0.50, "Far below recent levels"),
            (0.35, "Below recent levels"),
            (0.20, "Below recent levels"),
            (0.10, "Near recent levels"),
            (0.00, "Near recent levels"),
            (-0.10, "Near recent levels"),
            (-0.20, "Near recent levels"),
            (-0.35, "Above recent levels"),
            (-0.50, "Above recent levels"),
            (-0.51, "Far above recent levels"),
            (-1.00, "Far above recent levels"),
        ],
    )
    # The lower bound belongs to each band, e.g. +0.50 is the highest band.
    def test_thresholds(self, score, expected):
        assert _score_to_signal(score) == expected


# ---------------------------------------------------------------------------
# RSI sub-signal
# ---------------------------------------------------------------------------


class TestRsiSignal:
    @pytest.mark.parametrize("rsi,expected", [(20, 0.312), (80, -0.312), (50, 0)])
    def test_isolated_rsi(self, rsi, expected):
        # Both averages equal price and range is half full. ±25/80 = ±0.3125.
        snap = _snapshot(rsi_14=rsi, sma_50=300, sma_200=300)
        assert _engine().score(_position(), snap).score == pytest.approx(
            expected, abs=0.001
        )

    def test_missing_rsi(self):
        # Three of four inputs cannot produce a price score.
        sig = _engine().score(_position(), _snapshot(rsi_14=None))
        assert sig.score is None and "RSI" in sig.rationale[0]

    def test_rsi_boundary_exactly_oversold(self):
        eng = _engine()
        rsi_score = eng._rsi_signal(30.0)
        assert rsi_score == pytest.approx(1.0)

    def test_rsi_boundary_exactly_overbought(self):
        eng = _engine()
        rsi_score = eng._rsi_signal(70.0)
        assert rsi_score == pytest.approx(-1.0)


# ---------------------------------------------------------------------------
# 52-week position sub-signal
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("price,expected", [(246, 0.225), (354, -0.225)])
def test_range_only(price, expected):
    # (246 - 240)/120 = 5%, so 20*(1 - 2*.05)/80 = .225. At 95% reverse sign.
    snap = _snapshot(
        current_price=price,
        sma_50=price,
        sma_200=price,
        pct_from_52w_low=5 if price == 246 else 95,
    )
    assert _engine().score(_position(), snap).score == expected


@pytest.mark.parametrize("short,long,expected", [(375, 300, 0.125), (300, 250, -0.094)])
def test_average_only(short, long, expected):
    # At 300 the gaps are ±20%, capped to ±.5. 10/80=.125, -7.5/80=-.09375.
    snap = _snapshot(sma_50=short, sma_200=long)
    assert _engine().score(_position(), snap).score == expected


@pytest.mark.parametrize("mode", ["managed", "trim_only"])
@pytest.mark.parametrize("price,expected", [(240, 0.828), (360, -0.781)])
def test_weight_rule_across_accounts(mode, price, expected):
    # 2 shares at 240 or 360 out of 1000 = 48% or 72%, both above both limits.
    # Low score (25+20+10+11.25)/80=.828125. High (-25-20-10-7.5)/80=-.78125.
    cfg = {"targets": {"SYN": {"mode": mode, "target_weight": 30, "max_weight": 40}}}
    pos = [_position("SYN", 1, account=a) for a in ("first", "second")]
    snap = _snapshot(
        "SYN",
        current_price=price,
        sma_50=300,
        sma_200=300,
        rsi_14=20 if price == 240 else 80,
        pct_from_52w_low=0 if price == 240 else 100,
    )
    for sig in _engine(cfg).score_batch(pos, {"SYN": snap}, 1000):
        assert sig.score == expected
        assert (
            "over target" in sig.weight_status and "over maximum" in sig.weight_status
        )


def test_weight_without_total_and_under_target():
    # 1*300/2000 = 15%, below 25%. Without the denominator no weight exists.
    engine = _engine({"targets": {"SYN": {"target_weight": 25}}})
    pos, snap = _position("SYN", 1), _snapshot("SYN")
    assert "under target" in engine.score(pos, snap, 2000).weight_status
    assert "not available" in engine.score(pos, snap).weight_status


# Rationale content
# ---------------------------------------------------------------------------


class TestRationale:
    def test_rationale_is_non_empty(self):
        eng = _engine()
        sig = eng.score(_position(), _snapshot(), portfolio_value=0)
        assert len(sig.rationale) > 0

    def test_rationale_contains_rsi_note(self):
        eng = _engine()
        sig = eng.score(_position(), _snapshot(rsi_14=65.0), portfolio_value=0)
        assert any("RSI" in note for note in sig.rationale)

    def test_rationale_contains_52w_note(self):
        eng = _engine()
        sig = eng.score(_position(), _snapshot(), portfolio_value=0)
        assert any("52-week" in note for note in sig.rationale)


# ---------------------------------------------------------------------------
# Batch scoring
# ---------------------------------------------------------------------------


class TestBatchScoring:
    def test_batch_scores_all_tradeable_positions(self):
        eng = _engine()
        positions = [_position("BRKB"), _position("XOM")]
        snapshots = {
            "BRKB": _snapshot("BRKB"),
            "XOM": _snapshot("XOM"),
        }
        results = eng.score_batch(positions, snapshots, portfolio_value=100_000)
        assert len(results) == 2

    @pytest.mark.parametrize(
        "tradeable,reason", [(False, "Non-tradeable"), (True, "missing")]
    )
    def test_unscored(self, tradeable, reason):
        # No snapshot means no price observations.
        (sig,) = _engine().score_batch([_position("SYN", tradeable=tradeable)], {})
        assert sig.signal == "not available" and sig.score is None
        assert reason in sig.rationale[0]
