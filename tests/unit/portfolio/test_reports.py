"""Direct unit tests for ``assethold.portfolio.reports`` (#14).

Every transaction below is SYNTHETIC: invented dates, quantities, prices and
account numbers in the newer Fidelity export layout. Prices are stubbed, so
no network call is made.
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml

from assethold.portfolio import reports

HEADER = (
    "Run Date,Account,Account Number,Action,Symbol,Description,Type,Price ($),"
    "Quantity,Commission ($),Fees ($),Accrued Interest ($),Amount ($),Settlement Date"
)

TARGETS = {
    "target_allocation": {"VOO": 0.50, "MSFT": 0.30, "OLDCO": 0.10, "LOSSCO": 0.10},
    "new_money_split": {"VOO": 0.60, "MSFT": 0.40},
    "trim_rules": {"threshold_pct": 5.0},
    "dca_cadence": {
        "VOO": {"interval_days": 7, "lot_size_usd": 1000},
        "MSFT": {"interval_days": 14, "lot_size_usd": 500},
        "XOM": {"interval_days": 30, "lot_size_usd": 100},
    },
    "money_market_symbols": ["SPAXX"],
    "legacy_positions": {
        "OLDCO": {"action": "reduce", "exit_above": 5.00},
        "LOSSCO": {"action": "tax_loss_harvest"},
        "GONECO": {"action": "reduce", "exit_above": 1.00},
    },
}

PRICES = {"VOO": 120.0, "MSFT": 50.0, "OLDCO": 6.0, "LOSSCO": 8.0}


def _row(day: date, action: str, symbol: str, price: str, qty: str, amount: str) -> str:
    d = day.strftime("%m/%d/%Y")
    return (f'{d},"Individual","X00000001","{action} ({symbol}) (Cash)",{symbol},'
            f'"{symbol} SYNTHETIC",Cash,{price},{qty},,,,{amount},{d}')


@pytest.fixture
def report_inputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    today = date.today()
    rows = [
        # VOO: two buys 7 days apart, the last 2 days ago (on track).
        _row(today - timedelta(days=9), "YOU BOUGHT", "VOO", "100.00", "10", "-1000.00"),
        _row(today - timedelta(days=2), "YOU BOUGHT", "VOO", "100.00", "10", "-1000.00"),
        # MSFT: one buy 60 days ago (overdue against 14 days).
        _row(today - timedelta(days=60), "YOU BOUGHT", "MSFT", "40.00", "20", "-800.00"),
        _row(today - timedelta(days=50), "YOU BOUGHT", "OLDCO", "4.00", "100", "-400.00"),
        _row(today - timedelta(days=40), "YOU BOUGHT", "LOSSCO", "10.00", "50", "-500.00"),
        _row(today - timedelta(days=30), "DIVIDEND RECEIVED", "VOO", "", "0.000", "25.00"),
    ]
    data_dir = tmp_path / "exports"
    data_dir.mkdir()
    (data_dir / "synthetic.csv").write_text("\n".join(["", HEADER, *rows, ""]),
                                            encoding="utf-8")
    config_path = tmp_path / "targets.yaml"
    config_path.write_text(yaml.safe_dump(TARGETS), encoding="utf-8")

    def fake_prices(symbols: list[str]) -> dict[str, float]:
        return {s: PRICES[s] for s in symbols if s in PRICES}

    monkeypatch.setattr(reports, "fetch_prices", fake_prices)
    return data_dir, config_path


def _line(report: str, start: str) -> str:
    matches = [ln for ln in report.splitlines() if ln.strip().startswith(start)]
    assert len(matches) == 1, (start, matches)
    return matches[0]


def test_format_helpers() -> None:
    assert reports._format_currency(1234.5) == "$1,234.50"
    assert reports._format_pct(2.345) == "+2.35%"
    assert reports._format_pct(-1.0) == "-1.00%"
    assert reports._header("X").splitlines()[2] == "  X"


def test_positions_and_totals(report_inputs: tuple[Path, Path]) -> None:
    data_dir, config_path = report_inputs
    report = reports.generate_report(data_dir, config_path)
    assert "Data: 6 transactions from exports/" in report
    # VOO: 20 sh at 120 = 2,400 on a 2,000 cost basis.
    section = report.split("CURRENT POSITIONS")[1].split("ALLOCATION vs TARGET")[0]
    voo = _line(section, "VOO")
    assert "20.00 sh" in voo and "$2,400.00" in voo and "+20.00%" in voo
    # Totals: value 2400 + 1000 + 600 + 400 = 4400; cost 2000 + 800 + 400 + 500 = 3700.
    assert "Total Portfolio Value: $4,400.00" in report
    assert "Total Cost Basis:     $3,700.00" in report
    assert "Total Gain/Loss:      $700.00 (+18.92%)" in report


def test_allocation_signals(report_inputs: tuple[Path, Path]) -> None:
    data_dir, config_path = report_inputs
    report = reports.generate_report(data_dir, config_path)
    section = report.split("ALLOCATION vs TARGET")[1].split("LEGACY POSITION ALERTS")[0]
    # OLDCO 600 / 4400 = 13.64 % against 10 %: within the 5-point band.
    oldco = _line(section, "OLDCO")
    assert "current  13.64%" in oldco and "TRIM" not in oldco and "ACCUMULATE" not in oldco
    # MSFT 1000 / 4400 = 22.73 % against 30 %: 7.27 points under, accumulate.
    msft = _line(section, "MSFT")
    assert "delta   -7.27%" in msft and msft.endswith(">> ACCUMULATE")


def test_legacy_alerts(report_inputs: tuple[Path, Path]) -> None:
    data_dir, config_path = report_inputs
    report = reports.generate_report(data_dir, config_path)
    section = report.split("LEGACY POSITION ALERTS")[1].split("DCA CADENCE CHECK")[0]
    assert _line(section, "OLDCO").endswith("100 sh @ $6.00  exit above $5.00  → SELL SIGNAL")
    assert _line(section, "LOSSCO").endswith("avg cost $10.00  → HARVEST LOSS")
    # A legacy entry with no position held is left out.
    assert "GONECO" not in report


def test_dca_cadence(report_inputs: tuple[Path, Path]) -> None:
    data_dir, config_path = report_inputs
    report = reports.generate_report(data_dir, config_path)
    section = report.split("DCA CADENCE CHECK")[1].split("DIVIDEND SUMMARY")[0]
    voo = _line(section, "VOO")
    assert "avg gap 7.0d (target 7d)" in voo and "last buy 2d ago" in voo
    assert voo.endswith("→ on track")
    msft = _line(section, "MSFT")
    assert msft.endswith("→ OVERDUE") and "last buy 60d ago" in msft
    assert _line(section, "XOM") == "  XOM     No buy history"


def test_dca_cadence_single_buy_has_no_average_gap(report_inputs: tuple[Path, Path]) -> None:
    """One buy gives no gap to average: the report says so instead of printing NaN."""
    data_dir, config_path = report_inputs
    report = reports.generate_report(data_dir, config_path)
    msft = _line(report.split("DCA CADENCE CHECK")[1], "MSFT")
    assert "avg gap n/a (one buy) (target 14d)" in msft
    assert "nan" not in msft


def test_dividends_and_new_money(report_inputs: tuple[Path, Path]) -> None:
    data_dir, config_path = report_inputs
    report = reports.generate_report(data_dir, config_path, new_money=1000.0)
    assert "All-time dividends received: $25.00" in report
    section = report.split("NEW MONEY SPLIT — $1,000.00")[1]
    assert "→ 5 shares @ $120.00" in _line(section, "VOO")   # 600 // 120
    assert "→ 8 shares @ $50.00" in _line(section, "MSFT")   # 400 // 50


def test_no_new_money_section_by_default(report_inputs: tuple[Path, Path]) -> None:
    data_dir, config_path = report_inputs
    assert "NEW MONEY SPLIT" not in reports.generate_report(data_dir, config_path)


def test_main_prints_report(report_inputs: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch,
                            capsys: pytest.CaptureFixture[str]) -> None:
    data_dir, config_path = report_inputs
    monkeypatch.setattr(reports, "setup_logging", lambda: None)
    monkeypatch.setattr(sys, "argv", ["reports", str(data_dir), "--config", str(config_path),
                                      "--new-money", "500"])
    reports.main()
    out = capsys.readouterr().out
    assert "CURRENT POSITIONS" in out and "NEW MONEY SPLIT — $500.00" in out


def test_missing_quote_suppresses_totals_and_alerts(report_inputs, monkeypatch):
    # SYNTHETIC 50 × unknown minus 500 is unknown, as is the 4000 + 50 × unknown total.
    monkeypatch.setattr(reports, "fetch_prices",
                        lambda symbols: {k: v for k, v in PRICES.items() if k != "LOSSCO"})
    text = reports.generate_report(*report_inputs)
    assert "-100.00%" not in text and "HARVEST LOSS" not in text
    for label in ("Total Portfolio Value", "Total Gain/Loss"):
        assert "not available" in _line(text, label) and "LOSSCO" in _line(text, label)
    assert "current " not in text.split("ALLOCATION vs TARGET")[1].split("LEGACY")[0]


def test_stale_live_quote_is_unavailable(monkeypatch):
    # SYNTHETIC 10 days old > the 5-day fetch window. No current price.
    import pandas as pd
    from unittest.mock import Mock
    from assethold.portfolio import allocation

    provider = Mock()
    provider.Ticker.return_value.history.return_value = pd.DataFrame(
        {"Close": [10]}, index=[pd.Timestamp.today() - pd.Timedelta(days=10)])
    monkeypatch.setattr(allocation, "yf", provider)
    assert "SYN" not in allocation.fetch_prices(["SYN"])


def test_missing_split_price_has_no_share_count():
    # SYNTHETIC 100 / unknown is undefined, even for a 100% split.
    split = reports.new_money_split(100, {"SYN": 1}, {})
    assert split.allocations == [("SYN", 100, None)]


def test_live_quote_uses_exchange_day_and_ledger_freshness(monkeypatch):
    from datetime import datetime, timezone
    from unittest.mock import Mock

    import numpy as np
    import pandas as pd
    from assethold.portfolio import allocation

    # SYNTHETIC Jan 5 at 16:00 UTC is Jan 6 at 02:00 on this exchange.
    now = datetime(2024, 1, 5, 16, tzinfo=timezone.utc)
    exchange = timezone(timedelta(hours=10))
    clock = Mock()
    clock.now.side_effect = lambda tz: now.astimezone(tz)
    monkeypatch.setattr(allocation, "datetime", clock, raising=False)
    provider = Mock()
    monkeypatch.setattr(allocation, "yf", provider)
    for day, expected in ((6, {"SYN": 10}), (7, {}), (2, {"SYN": 10}), (1, {})):
        stamp = pd.Timestamp(2024, 1, day, tz=exchange)
        provider.Ticker.return_value.history.return_value = pd.DataFrame(
            {"Close": [np.int32(10)]}, index=[stamp])
        assert allocation.fetch_prices(["SYN"]) == expected
    for bad in (True, np.bool_(True), np.ma.masked, np.nan, None, np.inf,
                timedelta(days=1), np.timedelta64(1, "ns"), now,
                np.datetime64("2021-01-01"), 1j, np.complex128(1), " "):
        provider.Ticker.return_value.history.return_value = pd.DataFrame(
            {"Close": [bad]}, index=[pd.Timestamp(2024, 1, 6, tz=exchange)],
            dtype=object,
        )
        assert allocation.fetch_prices(["SYN"]) == {}
        assert allocation.quote_issue(bad, now.date())
        assert allocation.quote_issue(now.date(), bad)
        with pytest.raises(ValueError):
            allocation.fetch_prices([bad])
