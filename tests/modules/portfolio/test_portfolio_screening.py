"""portfolio writes a screening_status summary (issue #29).

Synthetic positions and prices; no real holdings.
"""

import json
from datetime import date, datetime, timedelta

import numpy as np
import pytest

from assethold.modules.portfolio.portfolio import PortfolioWorkflow, screen
from assethold.portfolio.allocation import AllocationRow

TRANSACTIONS = (
    "Run Date,Account,Account Number,Action,Symbol,Description,Type,Price ($),Quantity,"
    "Commission ($),Fees ($),Accrued Interest ($),Amount ($),Settlement Date\n"
    "01/05/2026,Individual,X0001,YOU BOUGHT AAA (Cash),AAA,AAA FUND,Cash,10.00,60,,,,-600.00,01/06/2026\n"
    "01/06/2026,Individual,X0001,YOU BOUGHT BBB (Cash),BBB,BBB FUND,Cash,10.00,40,,,,-400.00,01/07/2026\n"
)


def _row(symbol, delta):
    return AllocationRow(
        symbol=symbol, shares=1.0, price=1.0, market_value=1.0,
        current_pct=50.0 + delta, target_pct=50.0, delta_pct=delta, signal="hold",
    )


def _cfg(tmp_path, targets, screening=None, prices=None):
    data = tmp_path / "data"
    data.mkdir()
    (data / "transactions.csv").write_text(TRANSACTIONS, encoding="utf-8")
    lines = ["target_allocation:"] + [f"  {k}: {v}" for k, v in targets.items()]
    (tmp_path / "targets.yml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    settings = {
        "data_dir": str(data),
        "targets": str(tmp_path / "targets.yml"),
        "as_of": "2026-01-06",
        "prices_as_of": "2026-01-06",
        "prices": prices or {"AAA": 10.0, "BBB": 10.0},
        "outputs": {
            "positions_csv": str(tmp_path / "out" / "positions.csv"),
            "allocation_csv": str(tmp_path / "out" / "allocation.csv"),
        },
    }
    if screening is not None:
        settings["screening"] = screening
    return {"basename": "portfolio", "portfolio": settings}


def _summary(tmp_path):
    return json.loads((tmp_path / "out" / "summary.json").read_text(encoding="utf-8"))


def test_screen_passes_within_default_tolerance():
    status, details = screen([_row("AAA", 4.99), _row("BBB", -4.99)], {"AAA": 0.5, "BBB": 0.5})
    assert status == "PASS"
    assert details["thresholds"] == {"allocation_tolerance_pct": 5.0}
    assert details["reasons"] == []
    assert details["max_abs_drift_pct"] == pytest.approx(4.99)


def test_screen_flags_drift_beyond_tolerance_in_either_direction():
    status, details = screen([_row("AAA", 1.0), _row("BBB", -6.0)], {"AAA": 0.5, "BBB": 0.5})
    assert status == "FLAG"
    assert details["reasons"] == ["BBB drifts -6.0 pct points from target (tolerance 5.0)"]


def test_screen_fails_when_target_weights_do_not_sum_to_one():
    status, details = screen([_row("AAA", 0.0)], {"AAA": 0.5, "BBB": 0.4})
    assert status == "FAIL"
    assert details["reasons"] == ["target weights sum to 0.9, not 1"]


def test_screen_fails_when_no_position_is_priced():
    # No priced capital gives an undefined 0 / 0 weight.
    status, details = screen([], {"AAA": 1.0})
    assert status == "FAIL"
    assert details["reasons"] == ["not available: no priced position"]


def test_router_writes_pass_summary_and_records_it(tmp_path):
    # 60 x 10 and 40 x 10: current 60 % / 40 % against 60 % / 40 % targets.
    result = PortfolioWorkflow().router(_cfg(tmp_path, {"AAA": 0.6, "BBB": 0.4}))
    summary = _summary(tmp_path)
    assert summary["screening_status"] == "PASS"
    assert summary["generated_by"] == "assethold"
    assert str(tmp_path / "out" / "summary.json") in result["outputs"]["portfolio"]


def test_router_flags_with_declared_tolerance(tmp_path):
    # Current 60 % / 40 % against 50 % / 50 %: drift 10 pct points.
    PortfolioWorkflow().router(
        _cfg(tmp_path, {"AAA": 0.5, "BBB": 0.5}, {"allocation_tolerance_pct": 9.0})
    )
    summary = _summary(tmp_path)
    assert summary["screening_status"] == "FLAG"
    assert summary["details"]["max_abs_drift_pct"] == pytest.approx(10.0)


def test_router_summary_path_can_be_declared(tmp_path):
    cfg = _cfg(tmp_path, {"AAA": 0.6, "BBB": 0.4})
    target = tmp_path / "elsewhere" / "verdict.json"
    cfg["portfolio"]["outputs"]["summary_json"] = str(target)
    result = PortfolioWorkflow().router(cfg)
    assert target.is_file()
    assert str(target) in result["outputs"]["portfolio"]


@pytest.mark.parametrize("quote", [{}, {"BBB": 0}, {"BBB": float("nan")}, {"BBB": None}, {"BBB": ""}])
def test_partial_quotes_cannot_pass(tmp_path, quote):
    # SYNTHETIC 600 / (600 + 40 × unknown) cannot establish a 100% weight.
    cfg = _cfg(tmp_path, {"AAA": 1.0}, prices={"AAA": 10, **quote})
    cfg["portfolio"]["sectors"] = {"AAA": "First", "BBB": "Second"}
    PortfolioWorkflow().router(cfg)
    summary = _summary(tmp_path)
    assert summary["screening_status"] == "FAIL"
    reason = summary["details"]["reasons"][0]
    assert "not available" in reason and "BBB" in reason
    assert summary["details"]["max_abs_drift_pct"] is None
    assert "sector_values" not in summary["details"]
    csv = (tmp_path / "out" / "allocation.csv").read_text(encoding="utf-8")
    assert "not available" in csv and "Market Value" not in csv


def test_router_validates_quotes_before_conversion(tmp_path):
    # SYNTHETIC: 60 and 40 shares at the same price give 60% and 40%.
    prices = {"AAA": np.int32(1), "BBB": np.int32(1)}
    cfg = _cfg(tmp_path, {"AAA": 0.6, "BBB": 0.4}, prices=prices)
    PortfolioWorkflow().router(cfg)
    assert _summary(tmp_path)["screening_status"] == "PASS"
    for invalid in (True, np.bool_(True), np.ma.masked, np.nan, np.inf, None,
                    timedelta(days=1), np.timedelta64(1, "ns"), datetime(2021, 1, 5),
                    np.datetime64("2021-01-05"), 1j, np.complex128(1), "bad", "1"):
        prices["BBB"] = invalid
        PortfolioWorkflow().router(cfg)
        summary = _summary(tmp_path)
        assert summary["screening_status"] == "FAIL"
        assert "BBB" in summary["details"]["reasons"][0]


def test_router_rejects_coerced_dates_and_thresholds(tmp_path):
    cfg = _cfg(tmp_path, {"AAA": 0.6, "BBB": 0.4})
    settings = cfg["portfolio"]
    for changes in ({"as_of": 20260106}, {"prices_as_of": np.datetime64("2026-01-06")},
                    {"screening": {"allocation_tolerance_pct": True}}):
        PortfolioWorkflow().router({**cfg, "portfolio": {**settings, **changes}})
        assert _summary(tmp_path)["screening_status"] == "FAIL"
    with (tmp_path / "targets.yml").open("a", encoding="utf-8") as targets:
        targets.write("trim_rules: {threshold_pct: true}\n")
    PortfolioWorkflow().router(cfg)
    assert _summary(tmp_path)["screening_status"] == "FAIL"


def test_stale_offline_quotes_cannot_pass(tmp_path):
    # SYNTHETIC prices must be fresh on the valuation date, after both buys.
    cfg = _cfg(tmp_path, {"AAA": 0.6, "BBB": 0.4})
    cfg["portfolio"]["prices_as_of"] = "2025-12-07"
    PortfolioWorkflow().router(cfg)
    summary = _summary(tmp_path)
    assert summary["screening_status"] == "FAIL"
    assert "stale" in summary["details"]["reasons"][0]


def test_allocation_uses_validated_positions_targets_and_quotes(monkeypatch):
    from assethold.portfolio import allocation
    from assethold.portfolio.ledger import Position

    # SYNTHETIC two shares at 10 make up the entire 20 portfolio.
    position = Position("AAA", np.int32(2), 10, 20, 0, 1, 0, None, None)
    positions = {"AAA": position}
    targets = {"AAA": np.int32(1)}
    prices = {"AAA": np.int32(10)}
    monkeypatch.setattr(allocation, "fetch_prices", lambda symbols: prices)
    compute = allocation.compute_allocation
    row, = compute(positions, targets, trim_threshold_pct=np.int32(5))
    assert (row.market_value, row.current_pct, row.signal) == (20, 100, "hold")

    for bad in (True, np.bool_(False), np.ma.masked, np.nan, np.inf, None,
                timedelta(days=1), np.timedelta64(1, "ns"), date(2021, 1, 5),
                datetime(2021, 1, 5), np.datetime64("2021-01-05"),
                1j, np.complex128(1), "bad"):
        rows = compute(positions, targets, {"AAA": bad})
        assert rows[0].current_pct is None and screen(rows, targets)[0] == "FAIL"
        assert "AAA" in rows[0].signal
        for args in ((bad, targets, prices), (positions, bad, prices),
                     (positions, targets, bad), (positions, targets, prices, bad),
                     ({"AAA": bad}, targets, prices),
                     (positions, {"AAA": bad}, prices)):
            with pytest.raises(ValueError, match="not available"):
                compute(*args)
        position.shares = bad
        with pytest.raises(ValueError, match="not available"):
            compute(positions, targets, prices)
        position.shares = np.int32(2)
