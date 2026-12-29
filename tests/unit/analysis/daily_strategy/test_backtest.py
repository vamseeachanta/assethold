"""SYNTHETIC trading sessions, with hand calculations."""

import pandas as pd
import pytest

from assethold.analysis.daily_strategy.signals import SignalEngine


def prices(n=504):
    return pd.DataFrame(
        {
            "ticker": "SYN",
            "date": pd.bdate_range("2019-01-01", periods=n),
            "close": range(100, 100 + n),
        }
    )


def test_forward_horizons_and_halves(monkeypatch):
    from assethold.analysis.daily_strategy.backtest import replay

    calls = []
    original = SignalEngine.score

    def observe(self, position, snapshot, **kwargs):
        calls.append((snapshot.price_as_of, snapshot.week52_high))
        return original(self, position, snapshot, **kwargs)

    monkeypatch.setattr(SignalEngine, "score", observe)
    out = replay(prices(), cost_bps=0)
    # First complete range ends at 351. Next 21, 63, 252 gains are h/351.
    assert calls[0] == (prices().date.iloc[251].date(), 351)
    first = out.daily.iloc[0]
    assert first.label == "Far above recent levels"
    for h in (21, 63, 252):
        assert first[f"return_{h}"] == pytest.approx(h / 351)
        row = out.summary.loc["all", h, first.label]
        # 504 - 251 warmup - horizon. One label, so excess is exactly zero.
        assert row.observations == 253 - h
        assert row.excess == pytest.approx(0)
    # 253 origins split 126 + 127. No forward return can cross the split.
    assert out.summary.loc["first", 21, first.label].observations == 105
    assert out.summary.loc["second", 21, first.label].observations == 106
    assert "not available" in out.summary.loc["first", 252, first.label].status
    assert "not available" in out.summary.loc["all", 252, first.label].range_status


def test_future_change_does_not_change_scores():
    from assethold.analysis.daily_strategy.backtest import replay

    table = prices(300)
    original = replay(table, cost_bps=0).daily
    table.loc[299, "close"] = 1
    changed = replay(table, cost_bps=0).daily
    # Of 300 - 251 = 49 scores only the last can change.
    assert original.score.iloc[:-1].equals(changed.score.iloc[:-1])
    assert original.score.iloc[-1] != changed.score.iloc[-1]


def test_own_mean_before_pooling():
    from assethold.analysis.daily_strategy.backtest import replay

    a = prices(274)
    b = a.assign(ticker="SYN2")
    a.loc[[252, 272, 273], "close"] = [100, 702, 100]
    b.loc[[272, 273], "close"] = [351, 352]
    out = replay(pd.concat([a, b]), cost_bps=0)
    # SYN's two returns are 100% and 0%, SYN2's are both 0%. Three high
    # observations have mean 1/3 and excess (.5 + 0 + 0)/3 = 1/6.
    row = out.summary.loc["all", 21, "Far above recent levels"]
    assert row.mean_return == pytest.approx(1 / 3)
    assert row.excess == pytest.approx(1 / 6)


def test_next_close_costs_and_buy_and_hold():
    from assethold.analysis.daily_strategy.backtest import replay

    table = prices(255)
    table.loc[[252, 253, 254], "close"] = [100, 110, 121]
    out = replay(table, cost_bps=100)
    # Day 251's high label takes effect at 252 (100). Day 252's low exits
    # it at 253 (110). Two 1% fees. The benchmark stays through 254 (121).
    row = out.comparison.loc["all", "SYN", "Far above recent levels"]
    assert row.trades == 2
    assert row.net_return == pytest.approx(1.1 * 0.99**2 - 1)
    assert row.buy_hold == pytest.approx(1.21 * 0.99**2 - 1)
    assert row.difference == pytest.approx(-0.11 * 0.99**2)


def test_year_blocks_keep_all_funds_together():
    from assethold.analysis.daily_strategy.backtest import _year_range

    # Two draws from two years. Drawing the same year twice gives 0 or
    # (1+3)/2=2. Drawing both gives 4/3. Individual rows could give 3.
    excess = pd.Series([0.0, 1.0, 3.0], index=[2019, 2020, 2020])
    assert _year_range(excess, draws=1000, seed=7) == pytest.approx((0, 2))


def test_no_history_or_missing_close():
    from assethold.analysis.daily_strategy.backtest import replay

    # One row short of the 252-close range. Missing rows must not collapse time.
    with pytest.raises(ValueError, match="not available.*252"):
        replay(prices(251), cost_bps=0)
    broken = prices()
    broken.loc[300, "close"] = None
    with pytest.raises(ValueError, match="not available.*close"):
        replay(broken, cost_bps=0)


def test_flat_range_and_unfinished_forward_window():
    from assethold.analysis.daily_strategy.backtest import replay

    # 253 identical closes give two zero-width ranges and no 21-day exits.
    out = replay(prices(253).assign(close=100), cost_bps=10)
    assert out.daily.score.isna().all() and out.daily.label.eq("not available").all()
    assert out.daily.reason.str.contains("52-week").all()
    assert out.daily.status_21.str.contains("not available.*21").all()
    assert out.comparison.status.str.contains("not available").all()
    assert out.summary.excess.isna().all()


def test_continuous_exposure_pays_only_two_fees():
    from assethold.analysis.daily_strategy.backtest import replay

    # 256 - 251 = 5 closes in the same band. Exposure at 352 through 355
    # costs one entry and one exit, so both paths earn 355 / 352 * .999² - 1.
    out = replay(prices(256), cost_bps=10)
    row = out.comparison.loc["all", "SYN", "Far above recent levels"]
    assert row.trades == 2 and row.difference == pytest.approx(0)
    assert row.net_return == pytest.approx(355 / 352 * 0.999**2 - 1)
    # Two observations in the first half leave no interval after the next close.
    assert "not available" in out.comparison.loc["first", "SYN", row.name[2]].status
