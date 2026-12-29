"""risk_metrics writes a screening_status summary (issue #29)."""

from datetime import datetime, timedelta
import json

import numpy as np
import pandas as pd

from assethold.modules.risk_metrics.risk_metrics import RiskMetricsWorkflow
from assethold.modules.workflow_io import SCREENING_STATUSES

# Synthetic daily returns: A rises every day; B falls 30 % in one step and recovers.
RETURNS = {
    "date": pd.date_range("2024-01-01", periods=6, freq="D").strftime("%Y-%m-%d"),
    "A": [0.01, 0.02, 0.01, 0.02, 0.01, 0.02],
    "B": [0.01, -0.30, 0.02, 0.02, 0.02, 0.02],
}


def _cfg(tmp_path, weights, screening=None):
    csv = tmp_path / "returns.csv"
    pd.DataFrame(RETURNS).to_csv(csv, index=False)
    settings = {
        "returns_csv": str(csv),
        "weights": weights,
        "risk_free_rate": 0.0,
        "outputs": {
            "metrics_csv": str(tmp_path / "out" / "metrics.csv"),
            "report_txt": str(tmp_path / "out" / "report.txt"),
        },
    }
    if screening is not None:
        settings["screening"] = screening
    return {"basename": "risk_metrics", "risk_metrics": settings}


def _summary(tmp_path):
    return json.loads((tmp_path / "out" / "summary.json").read_text(encoding="utf-8"))


def test_steady_portfolio_passes_with_default_thresholds(tmp_path):
    RiskMetricsWorkflow().router(_cfg(tmp_path, {"A": 1.0}))
    summary = _summary(tmp_path)
    assert summary["screening_status"] == "PASS"
    assert summary["screening_status"] in SCREENING_STATUSES
    assert summary["details"]["max_drawdown"] == 0.0
    assert summary["details"]["thresholds"] == {"min_sharpe": 0.0, "max_drawdown": -0.5}
    assert summary["details"]["reasons"] == []


def test_drawdown_beyond_threshold_flags(tmp_path):
    # B alone: peak 1.01, trough 1.01 * 0.70, drawdown exactly -0.30.
    RiskMetricsWorkflow().router(
        _cfg(tmp_path, {"B": 1.0}, {"max_drawdown": -0.2, "min_sharpe": -1000.0})
    )
    summary = _summary(tmp_path)
    assert summary["screening_status"] == "FLAG"
    assert abs(summary["details"]["max_drawdown"] - (-0.30)) < 1e-12
    assert summary["details"]["reasons"] == ["max_drawdown below -0.2"]


def test_sharpe_below_threshold_flags(tmp_path):
    RiskMetricsWorkflow().router(_cfg(tmp_path, {"B": 1.0}, {"min_sharpe": 1000.0}))
    summary = _summary(tmp_path)
    assert summary["screening_status"] == "FLAG"
    assert summary["details"]["reasons"] == ["sharpe below 1000.0"]


def test_summary_path_is_recorded_and_can_be_declared(tmp_path):
    cfg = _cfg(tmp_path, {"A": 1.0})
    target = tmp_path / "elsewhere" / "verdict.json"
    cfg["risk_metrics"]["outputs"]["summary_json"] = str(target)
    result = RiskMetricsWorkflow().router(cfg)
    assert target.is_file()
    assert str(target) in result["outputs"]["risk_metrics"]


def test_opening_loss_flags_even_after_rebound(tmp_path):
    # SYNTHETIC 100 -> 40 -> 68. 40/100 - 1 = -60%, below -50% despite positive mean.
    cfg = _cfg(tmp_path, {"A": 1.0})
    (tmp_path / "returns.csv").write_text("A\n-0.6\n0.7\n")
    RiskMetricsWorkflow().router(cfg)
    summary = _summary(tmp_path)
    assert summary["screening_status"] == "FLAG"
    assert summary["details"]["max_drawdown"] == -0.6


def test_missing_risk_input_cannot_pass(tmp_path):
    # SYNTHETIC 100 -> unknown -> unknown. No peak/trough ratio is available.
    cfg = _cfg(tmp_path, {"A": 1.0})
    (tmp_path / "returns.csv").write_text("A\nNaN\n0.7\n")
    RiskMetricsWorkflow().router(cfg)
    summary = _summary(tmp_path)
    assert summary["screening_status"] == "FAIL"
    assert "not available" in summary["details"]["reasons"][0]
    assert summary["details"]["max_drawdown"] is None


def test_undefined_metric_cannot_pass():
    from assethold.modules.risk_metrics.risk_metrics import screen

    # A single observation gives n - 1 = 0 degrees of freedom for sample volatility.
    status, details = screen({"sharpe": float("nan"), "max_drawdown": 0.0})
    assert status == "FAIL"
    assert "not available" in details["reasons"][0]


def test_missing_weighted_series_is_unavailable(tmp_path):
    # SYNTHETIC 0.5 × A + 0.5 × missing cannot establish the portfolio return.
    cfg = _cfg(tmp_path, {"A": 0.5, "missing": 0.5})
    RiskMetricsWorkflow().router(cfg)
    summary = _summary(tmp_path)
    assert summary["screening_status"] == "FAIL"
    assert "not available" in summary["details"]["reasons"][0]
    assert "missing" in (tmp_path / "out" / "report.txt").read_text()


def test_risk_history_ends_before_requested_date(tmp_path):
    # SYNTHETIC six daily returns through Jan 6 leave Jan 7 unknown.
    cfg = _cfg(tmp_path, {"A": 1.0})
    cfg["risk_metrics"]["as_of"] = "2024-01-07"
    RiskMetricsWorkflow().router(cfg)
    summary = _summary(tmp_path)
    assert summary["screening_status"] == "FAIL"
    assert "stale" in summary["details"]["reasons"][0]


def test_invalid_weighted_column_writes_failure(tmp_path):
    # SYNTHETIC only weighted columns must be present, numeric and complete.
    cfg = _cfg(tmp_path, {"A": np.int32(1)})
    for rows in ("bad\n0.1", "NaN\nNaN", "True\nFalse"):
        (tmp_path / "returns.csv").write_text(f"A\n{rows}\n", encoding="utf-8")
        RiskMetricsWorkflow().router(cfg)
        summary = _summary(tmp_path)
        assert summary["screening_status"] == "FAIL"
        assert "not available" in summary["details"]["reasons"][0]
    (tmp_path / "returns.csv").write_text(
        "A,unused\n0.1,na\n0.2,na\n", encoding="utf-8"
    )
    RiskMetricsWorkflow().router(cfg)
    assert _summary(tmp_path)["screening_status"] == "PASS"


def test_drawdown_at_limit_ignores_only_roundoff(tmp_path):
    # 100 -> 140 -> 112. 112 / 140 - 1 = -0.2, right on the limit.
    cfg = _cfg(tmp_path, {"A": 1}, {"max_drawdown": -0.2})
    for loss, status in (("-0.2", "PASS"), ("-0.20000001", "FLAG")):
        (tmp_path / "returns.csv").write_text(f"A\n0.4\n{loss}\n", encoding="utf-8")
        RiskMetricsWorkflow().router(cfg)
        assert _summary(tmp_path)["screening_status"] == status


def test_invalid_screen_inputs_and_weights_fail_closed(tmp_path):
    from assethold.modules.risk_metrics.risk_metrics import screen

    metrics = {"sharpe": np.int32(1), "max_drawdown": 0}
    assert screen(metrics, {"min_sharpe": np.int32(1)})[0] == "PASS"
    for bad in (True, np.bool_(True), np.ma.masked, np.nan, None, pd.NA, np.inf,
                timedelta(days=1), np.timedelta64(1, "ns"), datetime(2021, 1, 1),
                np.datetime64("2021-01-01"), 1j, np.complex128(1), "bad"):
        for key in metrics:
            status, details = screen({**metrics, key: bad})
            assert status == "FAIL" and details[key] is None
        for key in ("min_sharpe", "max_drawdown"):
            assert screen(metrics, {key: bad})[0] == "FAIL"
        invalid = {"weights": {"A": bad}, "risk_free_rate": bad, "as_of": bad}
        for key, value in invalid.items():
            cfg = _cfg(tmp_path, {"A": 1})
            cfg["risk_metrics"][key] = value
            RiskMetricsWorkflow().router(cfg)
            assert _summary(tmp_path)["screening_status"] == "FAIL"
