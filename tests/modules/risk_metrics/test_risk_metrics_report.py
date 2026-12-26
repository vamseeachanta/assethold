"""risk_metrics writes and records report.html when the run has an input file (issue #29)."""

from pathlib import Path

import pandas as pd
import yaml

from assethold.engine import engine
from assethold.modules.risk_metrics.risk_metrics import RiskMetricsWorkflow
from assethold.modules.workflow_io import current_input_file, input_file

# Synthetic daily returns; no real holdings.
RETURNS = {
    "date": pd.date_range("2024-01-01", periods=6, freq="D").strftime("%Y-%m-%d"),
    "A": [0.01, 0.02, 0.01, 0.02, 0.01, 0.02],
}


def _cfg(tmp_path, **extra_outputs):
    csv = tmp_path / "returns.csv"
    pd.DataFrame(RETURNS).to_csv(csv, index=False)
    outputs = {
        "metrics_csv": str(tmp_path / "out" / "metrics.csv"),
        "report_txt": str(tmp_path / "out" / "report.txt"),
        **extra_outputs,
    }
    settings = {"returns_csv": str(csv), "weights": {"A": 1.0},
                "risk_free_rate": 0.0, "outputs": outputs}
    return {"basename": "risk_metrics", "risk_metrics": settings}


def test_input_file_context_is_unset_by_default_and_reset_on_exit(tmp_path):
    assert current_input_file() is None
    with input_file(str(tmp_path / "input.yml")):
        assert current_input_file() == str(tmp_path / "input.yml")
    assert current_input_file() is None


def test_router_writes_report_beside_metrics_when_input_file_is_known(tmp_path):
    cfg = _cfg(tmp_path)
    source = tmp_path / "input.yml"
    source.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with input_file(str(source)):
        out = RiskMetricsWorkflow().router(cfg)
    report = tmp_path / "out" / "report.html"
    assert str(report) in out["outputs"]["risk_metrics"]
    page = report.read_text(encoding="utf-8")
    assert "PASS" in page
    assert "returns.csv" in page  # the input echo
    assert "<script" not in page and "https://" not in page


def test_router_honours_declared_report_html_path(tmp_path):
    target = tmp_path / "elsewhere" / "r.html"
    cfg = _cfg(tmp_path, report_html=str(target))
    source = tmp_path / "input.yml"
    source.write_text("basename: risk_metrics\n", encoding="utf-8")
    with input_file(str(source)):
        RiskMetricsWorkflow().router(cfg)
    assert target.is_file()


def test_router_writes_no_report_without_an_input_file(tmp_path):
    out = RiskMetricsWorkflow().router(_cfg(tmp_path))
    assert not (tmp_path / "out" / "report.html").exists()
    assert all(not p.endswith("report.html") for p in out["outputs"]["risk_metrics"])


def test_engine_passes_the_input_file_to_the_router(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    cfg["Analysis"] = {"result_folder": str(tmp_path / "out"), "file_name": "run"}
    source = tmp_path / "input.yml"
    source.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    engine(str(source))
    assert (tmp_path / "out" / "report.html").is_file()
    assert current_input_file() is None
