"""risk_metrics writes a screening_status summary (issue #29)."""

import json
from pathlib import Path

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
    RiskMetricsWorkflow().router(_cfg(tmp_path, {"B": 1.0}, {"max_drawdown": -0.2, "min_sharpe": -1000.0}))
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
    assert str(target) in json.dumps(result, default=str)
