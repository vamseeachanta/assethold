"""SYNTHETIC ex-dates, positions and calendar responses for issue #12."""

from datetime import date, datetime, timedelta
from unittest.mock import Mock

import pandas as pd
import pytest

from assethold.portfolio import reports
from assethold.portfolio.positions import compute_positions

TODAY = date(2026, 1, 2)
EX_DATE = date(2026, 1, 5)


@pytest.fixture
def ticker(monkeypatch, tmp_path):
    import yfinance as yf

    monkeypatch.chdir(tmp_path)
    factory = Mock()
    monkeypatch.setattr(yf, "Ticker", factory)
    factory.return_value.calendar = {"Ex-Dividend Date": EX_DATE}
    factory.return_value.dividends = pd.Series(
        [1.0] * 4 + [1.40] * 4,
        index=pd.date_range("2024-01-08", periods=8, freq="3MS", tz="America/New_York"),
    )
    return factory


@pytest.fixture
def transactions():
    txns = pd.DataFrame(
        [
            ("AAA", "buy", 99.5, -995, "2025-12-27"),
            ("AAA", "reinvestment", 0.5, -5, "2025-12-30"),
            ("OLD", "dividend", 0, 20, "2025-12-31"),
            ("BBB", "buy", 1, -10, "2026-01-02"),
        ],
        columns=["symbol", "action_type", "quantity", "amount", "run_date"],
    )
    txns["run_date"] = pd.to_datetime(txns["run_date"])
    return txns


def test_reinvested_shares_count_without_resetting_dca(transactions):
    pos = compute_positions(transactions)["AAA"]
    assert pos.shares == 100
    assert pos.total_cost == 1000
    assert pos.buy_count == 1
    assert pos.last_buy_date == pd.Timestamp("2025-12-27")


def test_daily_report_uses_held_symbols_and_survives_missing_data(
    ticker, transactions, monkeypatch, tmp_path
):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 2, tzinfo=tz)

    monkeypatch.setattr(reports, "datetime", Clock)
    config = {"dca_cadence": {"AAA": {"interval_days": 14}}}
    monkeypatch.setattr(reports, "load_config", lambda path: config)
    monkeypatch.setattr(reports, "load_all_csvs", lambda *a, **kw: transactions)
    monkeypatch.setattr(reports, "fetch_prices", lambda symbols: {"AAA": 10, "BBB": 10})
    ticker.side_effect = [ticker.return_value, OSError("offline")]
    report = reports.generate_report(tmp_path)
    assert "DIVIDEND CALENDAR" in report
    assert [c.args[0] for c in ticker.call_args_list] == ["AAA", "BBB"]
    assert "2026-01-05 (calendar)" in report
    assert "Buy before 2026-01-05" in report
    assert "YoY +40.00%" in report
    assert "Next quarter (2026Q2) $140.00" in report
    assert "BBB  calendar unavailable" in report


def test_cache_expires_after_24_hours_and_reapplies_lookahead(ticker, monkeypatch):
    from assethold.dividends import ex_date_calendar as cal

    now = datetime.now().timestamp()
    monkeypatch.setattr(cal, "time", lambda: now)
    events = cal.fetch_ex_dates(["AAA"], lookahead_days=1, as_of=TODAY)["AAA"]
    assert len([e for e in events if e.ex_date.year == 2025]) == 4
    assert all(e.source == "historical" for e in events)
    now += 86399
    events = cal.fetch_ex_dates(["AAA"], as_of=TODAY)["AAA"]
    assert events[8].ex_date == EX_DATE
    assert events[8].source == "calendar"
    ticker.assert_called_once_with("AAA")
    now += 1
    cal.fetch_ex_dates(["AAA"], as_of=TODAY)
    assert ticker.call_count == 2


def test_projected_income_and_growth(ticker, transactions):
    from assethold.dividends.ex_date_calendar import fetch_ex_dates
    from assethold.dividends.projection import growth_rate_yoy, project_income

    events = fetch_ex_dates(["AAA"], lookahead_days=365, as_of=TODAY)
    positions = compute_positions(transactions)
    assert growth_rate_yoy(events, as_of=TODAY)["AAA"] == pytest.approx(0.4)
    monthly = project_income(positions, events, "monthly")
    assert monthly["period"].tolist() == ["2026-01", "2026-04", "2026-07", "2026-10"]
    assert monthly["income"].tolist() == [140] * 4
    assert (
        project_income(positions, events, "quarterly")["income"].tolist() == [140] * 4
    )
    assert project_income(positions, events, "annual")["income"].tolist() == [560]


@pytest.mark.parametrize("days,alert", [(8, True), (3, True), (2, False), (-1, False)])
def test_dca_window(ticker, days, alert):
    from assethold.dividends.ex_date_calendar import fetch_ex_dates
    from assethold.dividends.dca_alert import dca_capture_alert

    events = fetch_ex_dates(["AAA"], as_of=TODAY)["AAA"]
    due = TODAY + timedelta(days=days)
    result = dca_capture_alert(events, due, as_of=TODAY)
    assert (result is not None) == alert


def test_missing_calendar_uses_history_but_stale_history_stops(ticker):
    from assethold.dividends.ex_date_calendar import fetch_ex_dates

    ticker.return_value.calendar = {}
    events = fetch_ex_dates(["AAA"], as_of=TODAY)["AAA"]
    assert events[8].source == "estimated"
    assert events[8].ex_date == date(2026, 2, 1)
    stale = fetch_ex_dates(["AAA"], as_of=date(2027, 1, 1))["AAA"]
    assert all(e.source == "historical" for e in stale)


def test_calendar_without_amount_does_not_invent_income(ticker, transactions):
    ticker.return_value.dividends = pd.Series(dtype=float)
    text = "\n".join(
        reports._dividend_calendar(compute_positions(transactions), {}, TODAY)
    )
    assert "2026-01-05 (calendar)  amount unavailable" in text
    assert "No dividend income estimate available" in text
    assert "YoY" not in text


def test_estimated_monthly_date_has_no_unqualified_buy_alert(ticker, transactions):
    ticker.return_value.calendar = {}
    ticker.return_value.dividends = pd.Series(
        [0.5, 0.5], index=pd.to_datetime(["2025-11-05", "2025-12-05"])
    )
    pos = compute_positions(transactions)["AAA"]
    text = "\n".join(
        reports._dividend_calendar({"AAA": pos}, {"AAA": {"interval_days": 14}}, TODAY)
    )
    assert "2026-01-05 (estimated)" in text
    assert "Verify" in text
    assert "Next month (2026-02) $50.00" in text
    assert "Next quarter (2026Q2) $150.00" in text
    assert "Next 12 months $600.00" in text


def test_calendar_today_is_too_late_and_is_not_projected(ticker):
    from assethold.dividends.ex_date_calendar import fetch_ex_dates

    ticker.return_value.calendar = {"Ex-Dividend Date": TODAY}
    events = fetch_ex_dates(["AAA"], as_of=TODAY)["AAA"]
    assert events[8].ex_date == date(2026, 4, 2)
    assert events[8].source == "estimated"
