"""SYNTHETIC Fidelity exports shared by every portfolio reader (#30)."""

import json
from datetime import date, timedelta

import pandas as pd
import pytest
import yaml

from assethold.analysis.daily_strategy import (
    FidelityLoader,
    MarketSnapshot,
    SignalEngine,
)
from assethold.analysis.daily_strategy import __main__ as daily
from assethold.analysis.daily_strategy.fetcher import MarketDataFetcher
from assethold.modules.portfolio.portfolio import PortfolioWorkflow
from assethold.modules.stocks.portfolio import Portfolio
from assethold.portfolio.ingest import load_all_csvs
from assethold.portfolio.positions import compute_positions
from assethold.portfolio.sector_tracker import SectorTracker

HEADER = (
    "Run Date,Account,Account Number,Action,Symbol,Description,Type,Price ($),"
    "Quantity,Commission ($),Fees ($),Accrued Interest ($),Amount ($),Settlement Date\n"
)
BUYS = [
    "01/01/2026,Left,L,YOU BOUGHT,SYN-A,,Cash,30,2,,,,-60,",
    "01/01/2026,Left,L,YOU BOUGHT,SYN-A,,Cash,20,3,,,,-60,",
]
INCOME = [
    "01/02/2026,Left,L,DIVIDEND RECEIVED,SYN-A,,Cash,,0,,,,20,",
    "01/02/2026,Left,L,REINVESTMENT,SYN-A,,Cash,20,1,,,,-20,",
]
REOPEN = [
    "01/01/2026,Left,L,YOU BOUGHT,SYN-B,,Cash,10,2,,,,-20,",
    "01/02/2026,Left,L,YOU SOLD,SYN-B,,Cash,15,-2,,,,30,",
    "01/03/2026,Left,L,YOU BOUGHT,SYN-B,,Cash,30,2,,,,-60,",
]
SWEEPS = [
    "01/03/2026,Right,R,YOU BOUGHT,SYN-SWEEP,,Cash,1,25,,,,-25,",
    "01/04/2026,Right,R,YOU SOLD,SYN-SWEEP,,Cash,1,-5,,,,5,",
]
OTHER = "01/01/2026,Right,R,YOU BOUGHT,SYN-A,,Cash,20,6,,,,-120,"
CONFIG = {"money_market_symbols": ["SYN-SWEEP"], "skip_tickers": ["SYN-SWEEP"]}
PRICES = {"SYN-A": 10, "SYN-B": 30}
SECTORS = {"SYN-A": "First", "SYN-B": "Second"}


def exports(tmp_path, *files):
    data = tmp_path / "exports"
    data.mkdir()
    for index, rows in enumerate(files):
        (data / f"part{index}.csv").write_text(HEADER + "\n".join(rows) + "\n")
    return data


def workflow(data, **overrides):
    root = data.parent
    targets = {**CONFIG, "target_allocation": {"SYN-A": 0.6, "SYN-B": 0.3, "CASH": 0.1}}
    (root / "targets.yml").write_text(yaml.safe_dump(targets))
    settings = {
        "data_dir": str(data),
        "targets": str(root / "targets.yml"),
        "prices": PRICES,
        "prices_as_of": date.today().isoformat(),
        "sectors": SECTORS,
        "outputs": {
            "positions_csv": str(root / "positions.csv"),
            "allocation_csv": str(root / "allocation.csv"),
        },
        **overrides,
    }
    PortfolioWorkflow().router({"portfolio": settings})
    return json.loads((root / "summary.json").read_text())


def snapshot(symbol):
    # The price is halfway through the range, so the range score is zero.
    price = PRICES[symbol]
    return MarketSnapshot(
        symbol,
        price,
        price + 5,
        price - 5,
        50,
        0,
        None,
        None,
        None,
        None,
        None,
        price_as_of=date.today(),
    )


def test_equal_amounts_and_overlap(tmp_path):
    data = exports(tmp_path, BUYS, BUYS[:1])
    rows = load_all_csvs(data, config=CONFIG)
    # $60 / $30 + $60 / $20 = 2 + 3 = 5. File two repeats the first fill.
    assert rows.quantity.sum() == 5
    assert FidelityLoader(data, CONFIG).load()[0].shares == 5


def test_identical_fills_are_matched_once_per_export(tmp_path):
    data = exports(tmp_path, BUYS[:1] * 2, BUYS[:1] * 2)
    # Two 2-share fills appear twice each. The union holds 2 x 2 = 4.
    assert load_all_csvs(data, config=CONFIG).quantity.sum() == 4


def test_reinvestment(tmp_path):
    data = exports(tmp_path, BUYS[:1] + INCOME)
    holding = compute_positions(load_all_csvs(data, config=CONFIG))["SYN-A"]
    # 2 + 1 = 3 shares. Cost is $60 + $20 = $80. Income is $20 once.
    assert (holding.shares, holding.total_cost, holding.total_dividends) == (3, 80, 20)


def test_closed_lot_is_gone(tmp_path):
    data = exports(tmp_path, list(reversed(REOPEN)))
    loader = FidelityLoader(data, CONFIG)
    # Selling both releases the entire $20. The new basis is $60 / 2 = $30.
    assert loader.load()[0].avg_cost_basis == 30
    holding = loader.load_ledger().by_account["L", "SYN-B"]
    assert [(lot.quantity, lot.price) for lot in holding.lots] == [(2, 30)]


def test_account_local_partial_sale(tmp_path):
    sale = "01/03/2026,Left,L,YOU SOLD,SYN-A,,Cash,25,-2.5,,,,62.5,"
    data = exports(tmp_path, BUYS + [OTHER.replace("Right", "Left"), sale])
    pos = compute_positions(load_all_csvs(data, config=CONFIG))["SYN-A"]
    # Left retains half of $120 and 5 shares. Right keeps all $120 and 6.
    # Combined basis = $60 + $120 = $180 on 2.5 + 6 = 8.5 shares.
    assert (pos.shares, pos.total_cost) == (8.5, 180)
    assert sorted(p.shares for p in FidelityLoader(data, CONFIG).load()) == [2.5, 6]


def test_sweep_and_legacy_amounts(tmp_path):
    data = exports(tmp_path, SWEEPS)
    # $25 swept in less $5 redeemed = $20 cash, with a signed outflow of $20.
    assert "CASH" in compute_positions(load_all_csvs(data, config=CONFIG))
    assert FidelityLoader(data, CONFIG).load_ledger().cash_by_account == {"R": 20}
    assert Portfolio().portfolio_value(str(data / "part0.csv"))["by_account"] == {
        "Right": -20
    }


def test_combined_weight(tmp_path):
    data = exports(tmp_path, BUYS + INCOME + [OTHER])
    positions = FidelityLoader(data, CONFIG).load()
    engine = SignalEngine({"targets": {"SYN-A": {"target_weight": 45}}})
    quote = snapshot("SYN-A")
    quote.rsi_14 = 50
    quote.sma_50 = quote.sma_200 = quote.current_price
    (signal,) = engine.score_batch(positions, {"SYN-A": quote}, 200)
    # Mid-range, neutral RSI and zero gaps give zero regardless of the weight.
    # (6 + 6) x $10 / $200 = 60%, above the 45% target.
    assert signal.score == 0 and signal.signal == "Near recent levels"
    assert signal.weight_status == "60.00% over target 45%"


def test_same_exports_daily_and_workflow(tmp_path, monkeypatch, capsys):
    data = exports(tmp_path, BUYS + INCOME + REOPEN, INCOME + [OTHER] + SWEEPS)
    summary = workflow(data)
    table = pd.read_csv(tmp_path / "positions.csv").set_index("symbol")
    # Left has 2 + 3 + 1 = 6 shares costing $60 + $60 + $20 = $140.
    # Right adds 6 costing $120. B reopens at 2 x $30. Cash = $25 - $5.
    assert table.shares.to_dict() == {"SYN-A": 12, "SYN-B": 2, "CASH": 20}
    assert table.total_cost.to_dict() == {"SYN-A": 260, "SYN-B": 60, "CASH": 20}
    loader = FidelityLoader(data, CONFIG)
    positions = loader.load()
    for symbol in PRICES:
        parts = [p for p in positions if p.ticker == symbol]
        assert sum(p.shares for p in parts) == table.loc[symbol, "shares"]
        assert sum(p.shares * p.avg_cost_basis for p in parts) == pytest.approx(
            table.loc[symbol, "total_cost"]
        )
    assert (
        sum(loader.load_ledger().cash_by_account.values())
        == table.loc["CASH", "shares"]
    )

    cfg = tmp_path / "daily.yml"
    cfg.write_text(yaml.safe_dump({"loader": {**CONFIG, "data_dir": str(data)}}))
    monkeypatch.setattr(daily, "setup_logging", lambda: None)
    monkeypatch.setattr(
        MarketDataFetcher,
        "fetch_batch",
        lambda self, tickers: {t: snapshot(t) for t in tickers},
    )
    monkeypatch.setattr(SectorTracker, "_fetch_sector", lambda self, t: SECTORS[t])
    seen = []
    monkeypatch.setattr(
        SectorTracker,
        "format_table",
        lambda self, breakdown: seen.append(breakdown.sector_values),
    )
    assert daily.main(["--config", str(cfg), "--no-write"]) == 0
    # A = 12 x $10 = $120, B = 2 x $30 = $60. Plus $20 cash = $200.
    assert seen == [summary["details"]["sector_values"]]
    assert seen[0] == {"First": 120, "Second": 60, "Cash": 20}
    assert "Total: $200.00" in capsys.readouterr().out
    assert summary["screening_status"] == "PASS"


@pytest.mark.parametrize("field", ["quantity", "amount"])
def test_incomplete_export(tmp_path, field):
    # Removing either input makes the $60 lot or its share count unknowable.
    row = (
        BUYS[0].replace(",2,", ",,")
        if field == "quantity"
        else BUYS[0].replace("-60", "")
    )
    data = exports(tmp_path, [row])
    with pytest.raises(ValueError, match=f"not available.*{field}"):
        FidelityLoader(data, CONFIG).load()
    result = workflow(data)
    assert result["screening_status"] == "FAIL"
    assert "not available" in result["details"]["reasons"][0]
    assert field in result["details"]["reasons"][0]


@pytest.mark.parametrize("problem", ["missing", "stale"])
def test_no_partial_valuation(tmp_path, problem):
    data = exports(tmp_path, BUYS + REOPEN)
    # No current quote for B means neither its $60 nor the total can be used.
    overrides = (
        {"prices": {"SYN-A": 10}}
        if problem == "missing"
        else {"prices_as_of": (date.today() - timedelta(days=10)).isoformat()}
    )
    result = workflow(data, **overrides)
    assert result["screening_status"] == "FAIL"
    assert "not available" in result["details"]["reasons"][0]
    assert problem in result["details"]["reasons"][0]
    assert "Market Value" not in (tmp_path / "allocation.csv").read_text()


def test_legacy_reader_handles_new_layout(tmp_path):
    data = exports(tmp_path, BUYS + INCOME)
    # Two -$60 payments plus $20 income and -$20 reinvestment = -$120.
    result = Portfolio().portfolio_value(str(data / "part0.csv"))
    assert result["by_account"] == {"Left": -120}
    assert result["by_symbol"] == {"Left": {"SYN-A": -120}}


def test_invalid_cash_amount(tmp_path):
    # Neither the fee nor the account total is known when its amount is invalid.
    fee = "01/01/2026,Left,L,FEE,SYN-A,,Cash,,,,,,invalid,"
    data = exports(tmp_path, [fee])
    with pytest.raises(ValueError, match="not available.*amount"):
        Portfolio().portfolio_value(str(data / "part0.csv"))


def test_stale_export(tmp_path):
    # A download ten days before valuation cannot confirm the current balance.
    downloaded = (date.today() - timedelta(days=10)).strftime("%m/%d/%Y")
    data = exports(tmp_path, BUYS + [f"Date downloaded {downloaded}"])
    with pytest.raises(ValueError, match="not available.*stale"):
        FidelityLoader(data, CONFIG).load()
    assert "stale" in workflow(data)["details"]["reasons"][0]


def test_unpriced_daily_holding(tmp_path, monkeypatch, capsys):
    # With 2 shares but no current price, 2 x unknown is unavailable.
    data = exports(tmp_path, BUYS[:1])
    cfg = tmp_path / "daily.yml"
    cfg.write_text(yaml.safe_dump({"loader": {"data_dir": str(data)}}))
    monkeypatch.setattr(daily, "setup_logging", lambda: None)
    monkeypatch.setattr(MarketDataFetcher, "fetch_batch", lambda self, tickers: {})
    assert daily.main(["--config", str(cfg), "--no-write"]) == 1
    assert "not available" in capsys.readouterr().err


def test_stale_daily_quote(tmp_path):
    data = exports(tmp_path, BUYS)
    quote = snapshot("SYN-A")
    quote.price_as_of = date.today() - timedelta(days=10)
    # Five shares times a price from ten days ago gives no current value.
    with pytest.raises(ValueError, match="not available.*stale"):
        SignalEngine().score_batch(
            FidelityLoader(data, CONFIG).load(), {"SYN-A": quote}, 200
        )


def test_core_sweep_keeps_cash_once(tmp_path):
    rows = [
        "01/03/2026,Right,R,CASH CONTRIBUTION,,,Cash,,,,,,25,",
        "01/03/2026,Right,R,PURCHASE INTO CORE ACCOUNT,SYN-SWEEP,,Cash,1,25,,,,-25,",
        "01/04/2026,Right,R,REDEMPTION FROM CORE ACCOUNT,SYN-SWEEP,,Cash,1,-5,,,,5,",
    ]
    # The $25 deposit funds the $25 sweep. $25 - $5 redeemed leaves $20 swept.
    ledger = FidelityLoader(exports(tmp_path, rows), CONFIG).load_ledger()
    assert ledger.cash_by_account == {"R": 20}


def test_missing_execution_price(tmp_path):
    # The $60 debit can include fees and does not establish the execution price.
    data = exports(tmp_path, [BUYS[0].replace(",30,2,", ",,2,")])
    with pytest.raises(ValueError, match="not available.*price"):
        FidelityLoader(data, CONFIG).load()


def test_failed_refresh_replaces_success(tmp_path):
    data = exports(tmp_path, BUYS + INCOME + REOPEN + [OTHER] + SWEEPS)
    # 120/200, 60/200 and 20/200 match the 60%, 30% and 10% targets.
    assert workflow(data)["screening_status"] == "PASS"
    # No price date means none of that earlier valuation can survive a rerun.
    result = workflow(data, prices_as_of=None)
    assert result["screening_status"] == "FAIL"
    assert "not available" in result["details"]["reasons"][0]
    for name in ("positions.csv", "allocation.csv"):
        assert "not available" in (tmp_path / name).read_text()


def test_missing_daily_config(tmp_path):
    # Without the selected configuration there is no known account scope.
    with pytest.raises(ValueError, match="not available.*config"):
        FidelityLoader(tmp_path, config_path=tmp_path / "missing.yml")


def test_combined_reports_preserve_accounts(tmp_path):
    from assethold.analysis.daily_strategy.html_report import DailyStrategyHtmlReport
    from assethold.analysis.daily_strategy.report import DailyStrategyReport

    data = exports(tmp_path, BUYS + INCOME + [OTHER] + SWEEPS)
    loader = FidelityLoader(data, CONFIG)
    signals = SignalEngine().score_batch(
        loader.load(), {"SYN-A": snapshot("SYN-A")}, 140
    )
    # Both accounts hold six shares. (6 + 6) x $10 + $20 in cash = $140.
    cash = sum(loader.load_ledger().cash_by_account.values())
    markdown = DailyStrategyReport().render(signals, cash=cash)
    html = DailyStrategyHtmlReport().generate(signals, cash=cash)
    for report in (markdown, html):
        assert "Left" in report and "Right" in report
        assert report.count("6.000") == 2
        assert "$140.00" in report


def test_terminal_report_uses_ledger_cash(tmp_path, monkeypatch):
    from assethold.portfolio import reports

    data = exports(tmp_path, BUYS + SWEEPS)
    targets = tmp_path / "targets.yml"
    targets.write_text(yaml.safe_dump({**CONFIG, "target_allocation": {"SYN-A": 1}}))
    monkeypatch.setattr(reports, "fetch_prices", lambda symbols: PRICES.copy())
    # 5 x $10 plus $25 - $5 of cash = $70. No quote is needed for cash.
    assert "Total Portfolio Value: $70.00" in reports.generate_report(data, targets)


def test_missing_legacy_quantity(tmp_path):
    # A signed $60 amount alone cannot establish the number of shares.
    data = exports(tmp_path, [BUYS[0].replace(",2,", ",,")])
    with pytest.raises(ValueError, match="not available.*quantity"):
        Portfolio().portfolio_value(str(data / "part0.csv"))


def test_mixed_formats_overlap(tmp_path):
    data = exports(tmp_path, [row.replace(",L,", ",00000,") for row in BUYS])
    old_header = HEADER.replace("Account Number,", "").replace(
        "Price ($),Quantity", "Quantity,Price ($)"
    )
    (data / "old.csv").write_text(
        old_header + "01/01/2026,Left 00000,YOU BOUGHT,SYN-A,,Cash,2,30,,,,-60,\n"
    )
    # The old file repeats the 2-share trade. Keep 2 + 3 = 5 in one account.
    (pos,) = FidelityLoader(data, CONFIG).load()
    assert (pos.account, pos.shares) == ("Left", 5)


def test_undated_quote(tmp_path):
    data = exports(tmp_path, BUYS)
    quote = snapshot("SYN-A")
    quote.price_as_of = None
    # With no quote date, the current value of the five shares is unknown.
    with pytest.raises(ValueError, match="not available.*price date"):
        SignalEngine().score_batch(
            FidelityLoader(data, CONFIG).load(), {"SYN-A": quote}, 200
        )


def test_legacy_workflow_combines_overlaps_by_year(tmp_path, monkeypatch):
    data = exports(tmp_path, BUYS, BUYS[:1])
    monkeypatch.chdir(tmp_path)
    Portfolio().router(
        {
            "portfolio": {
                "first": str(data / "part0.csv"),
                "second": str(data / "part1.csv"),
            }
        }
    )
    table = pd.read_csv(next(tmp_path.rglob("by_account.csv")), index_col=0)
    # Both $60 debits belong to the same year. The overlap adds no debit.
    assert table.loc[2026, "Left"] == -120


def test_duplicate_labels_keep_accounts_separate(tmp_path):
    data = exports(tmp_path, [BUYS[0], OTHER.replace("Right", "Left")])
    result = Portfolio().portfolio_value(str(data / "part0.csv"))
    # The same display label refers to two different accounts, -$60 and -$120.
    assert sorted(result["by_account"].values()) == [-120, -60]
