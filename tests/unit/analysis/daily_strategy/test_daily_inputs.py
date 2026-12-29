"""SYNTHETIC daily prices. No account data or network access."""

from datetime import date, timedelta

import pandas as pd
import pytest

from assethold.analysis.daily_strategy import (
    DailyStrategyHtmlReport,
    DailyStrategyReport,
    FidelityLoader,
    HistoryStore,
    MarketDataFetcher,
    Position,
    SignalEngine,
)
from assethold.analysis.daily_strategy.__main__ import main


@pytest.fixture
def price_input(tmp_path, monkeypatch):
    fetcher = MarketDataFetcher(cache_dir=tmp_path)
    monkeypatch.setattr(fetcher._insider, "fetch", lambda _: None)
    pos = Position("SYNTHETIC", "", "SYN", 2, True, None)

    def make(low=100, high=400, age=0, days=200):
        frame = pd.DataFrame(
            {
                "date": pd.bdate_range(
                    end=date.today() - timedelta(days=age), periods=days
                ),
                "close": range(100, 100 + days),
            }
        )
        monkeypatch.setattr(fetcher, "_fetch_ohlcv", lambda _: frame)
        monkeypatch.setattr(
            fetcher,
            "_fetch_info",
            lambda _: {
                "fiftyTwoWeekLow": low,
                "fiftyTwoWeekHigh": high,
            },
        )
        snap = fetcher.fetch("SYN")
        return pos, snap

    return make


def test_first_fetch_covers_weekends_and_holidays(tmp_path, monkeypatch):
    fetcher = MarketDataFetcher(cache_dir=tmp_path)

    def history(ticker, start, end, use_cache):
        # The end date is exclusive. Remove one synthetic holiday per 25 weekdays.
        days = pd.bdate_range(start, end, inclusive="left")
        sessions = days.delete(range(0, len(days), 25))
        return pd.DataFrame({"date": sessions, "close": range(100, 100 + len(sessions))})

    monkeypatch.setattr(fetcher._source, "fetch", history)
    monkeypatch.setattr(fetcher._insider, "fetch", lambda _: None)
    monkeypatch.setattr(
        fetcher,
        "_fetch_info",
        lambda _: {"fiftyTwoWeekLow": 100, "fiftyTwoWeekHigh": 500},
    )
    snap = fetcher.fetch("SYN")
    # The last 200 consecutive closes average (last + last - 199) / 2.
    assert snap.sma_200 == pytest.approx(snap.current_price - 99.5)
    pos = Position("SYNTHETIC", "", "SYN", 1, True, None)
    assert SignalEngine().score(pos, snap).score is not None


def test_missing_snapshot_cannot_reuse_a_score(price_input, capsys, tmp_path):
    pos, snap = price_input()
    sig = SignalEngine().score(pos, snap)
    sig.snapshot = None
    reporter = DailyStrategyReport()
    reporter.print_summary([sig], 598)
    for text in (
        capsys.readouterr().out,
        reporter.render([sig]),
        DailyStrategyHtmlReport().generate([sig]),
        DailyStrategyHtmlReport().generate([sig], comparison_mode=True),
    ):
        assert "missing price snapshot" in text and sig.signal not in text
    store = HistoryStore(tmp_path)
    store.record([sig], date(2020, 1, 1))
    assert not store.previous()


@pytest.mark.parametrize(
    "options,reason",
    [
        ({"low": None}, "52-week"),
        ({"high": None}, "52-week"),
        ({"low": 400}, "52-week"),
        ({"days": 199}, "200"),
        ({"age": 5}, "stale"),
    ],
)
def test_bad_inputs_reach_every_report(options, reason, price_input, capsys, tmp_path):
    # 199 < 200 closes, 5 > 4 days, or no positive range. None has a score.
    pos, snap = price_input(**options)
    sig = SignalEngine({"targets": {"SYN": {"max_weight": 50}}}).score(pos, snap, 1000)
    assert sig.signal == "not available" and sig.score is None
    reporter = DailyStrategyReport()
    reporter.print_summary([sig], 1000)
    for text in (
        capsys.readouterr().out,
        reporter.render([sig]),
        DailyStrategyHtmlReport().generate([sig], comparison_mode=True),
    ):
        assert "not available" in text and reason in text
        if reason == "stale":
            assert "299.00" not in text and "598.00" not in text
        else:
            # 2 * 298 or 299 / 1000 > 50% even with no score.
            assert "over maximum" in text
    store = HistoryStore(tmp_path)
    store.record([sig], date(2020, 1, 1))
    assert not store.previous()


def test_incomplete_portfolio(price_input):
    # The denominator lacks one holding. Even the known 2 * 299 is not 100%.
    pos, snap = price_input()
    other = Position("SYNTHETIC", "", "MISSING", 1, True, None)
    engine = SignalEngine({"targets": {"SYN": {"max_weight": 50}}})
    signals = engine.score_batch([pos, other], {"SYN": snap}, 598)
    assert "not available" in signals[0].weight_status
    for text in (
        DailyStrategyReport().render(signals),
        DailyStrategyHtmlReport().generate(signals),
    ):
        assert "100.0%" not in text and "missing price" in text


def test_missing_watchlist_quote_keeps_cash_total(capsys):
    # The unpriced comparison has zero shares. Only cash contributes to the total.
    watch = Position("Watchlist", "", "SYN", 0, True, None)
    signals = SignalEngine().score_batch([watch], {"SYN": None}, 20)
    reporter = DailyStrategyReport()
    reporter.print_summary(signals, 20)
    for text in (
        capsys.readouterr().out,
        reporter.render(signals, cash=20),
        DailyStrategyHtmlReport().generate(signals, cash=20, comparison_mode=True),
    ):
        assert "$20.00" in text and "missing price snapshot" in text


def test_reject_past_date_before_loading(monkeypatch, capsys):
    # Yesterday is one day before the only valid live date. Zero loads or writes.
    monkeypatch.setattr(
        FidelityLoader, "load", lambda _: pytest.fail("loaded today's data")
    )
    assert main(["--date", (date.today() - timedelta(days=1)).isoformat()]) == 1
    assert "not available" in capsys.readouterr().err


def test_legacy_csv_and_disclosure(price_input, tmp_path, capsys):
    # Rising 100..299: RSI=100, range at high, SMA50 = (250+299)/2 = 274.5.
    # (-25-20-20*5*24.5/274.5-7.5)/80 rounds to -.768. The old lowest band maps to the same label.
    pos, snap = price_input(high=299)
    sig = SignalEngine({"targets": {"SYN": {"target_weight": 50}}}).score(
        pos, snap, 1000
    )
    assert sig.score == -0.768
    (tmp_path / "signals.csv").write_text(
        "date,ticker,signal,score\n2020-01-01,SYN,STRONG TRIM,-0.768\n"
    )
    assert HistoryStore(tmp_path).changes([sig]) == []
    reporter = DailyStrategyReport()
    reporter.print_summary([sig], 1000)
    for text in (
        capsys.readouterr().out,
        reporter.render([sig]),
        DailyStrategyHtmlReport().generate([sig]),
    ):
        assert "Far above recent levels" in text and "over target" in text
        assert "No forecasting value has been shown" in text and "TRIM" not in text


def test_missing_low_cannot_be_a_perfect_score(price_input):
    # On one close, the old fallback made the low equal the price and
    # (1 - 2*0) * .20 / .20 = +1. Neither endpoint nor history is sufficient.
    pos, snap = price_input(low=None, days=1)
    assert snap.week52_low is None and snap.pct_from_52w_low is None
    assert SignalEngine().score(pos, snap).score is None


@pytest.mark.parametrize(
    "age,reason", [(None, "missing price date"), (-1, "future"), (5, "stale")]
)
def test_dated_price_guard(price_input, age, reason):
    # Valid age is 0..4 inclusive. Day 5 is one day too old.
    pos, snap = price_input()
    snap.price_as_of = date.today() - timedelta(days=age) if age is not None else None
    sig = SignalEngine().score(pos, snap)
    assert sig.score is None and reason in sig.rationale[0]


def test_weight_at_limit(price_input):
    # 29*100/10000 is exactly 29%, even when floating point rounds it down.
    pos, snap = price_input()
    pos.shares = 29
    snap.current_price = 100
    sig = SignalEngine({"targets": {"SYN": {"max_weight": 29}}}).score(pos, snap, 10000)
    assert "at maximum" in sig.weight_status


def test_documented_daily_buffer():
    from pathlib import Path

    # 4 calendar days = 96 hours, not the source's 4-hour setting.
    root = Path(__file__).resolve().parents[4]
    text = (root / "README.md").read_text()
    assert "4 calendar days" in text and "for 4 hours" not in text
    assert "No forecasting value has been shown" in text
    for path in (
        "docs/data-formats/daily-strategy-yaml.md",
        "config/daily_strategy.example.yaml",
    ):
        assert "does not change the price score" in (root / path).read_text()


def test_insider_activity_is_separate(price_input):
    from assethold.analysis.daily_strategy.insider import InsiderTrend

    # At the high the four price terms total -61.426.../80, or -.768.
    # Reported transactions must leave that number unchanged.
    pos, snap = price_input(high=299)
    snap.insider_trend = InsiderTrend("SYN", 2, 0, 100, "BULLISH", 1, "SYNTHETIC")
    assert SignalEngine().score(pos, snap).score == -0.768
