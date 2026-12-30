"""dividend_forecast writes a verdict to screening.json and a self-contained report.html (issue #29).

Verdict from the plan on #29: FLAG when any forecast dividend is below the one
before it (negative growth), else PASS. The existing ``summary.json`` of this
workflow holds the metrics and keeps its content, so the verdict file is
``screening.json`` (declared as ``outputs.screening_json``).
"""

import json

import yaml

from assethold.modules.dividend_forecast.dividend_forecast import (
    DividendForecastWorkflow,
    screen,
)
from assethold.modules.workflow_io import input_file

# SYNTHETIC dividend inputs; no real holding.
BASE = {"current_dividend": 2.0, "required_return": 0.10, "years": 3,
        "purchase_price": 50.0, "earnings_per_share": 4.0}


def _cfg(tmp_path, growth_rate=0.05, **extra_outputs):
    outputs = {"forecast_csv": str(tmp_path / "out" / "forecast.csv"),
               "summary_json": str(tmp_path / "out" / "summary.json"), **extra_outputs}
    return {"basename": "dividend_forecast",
            "dividend_forecast": {**BASE, "growth_rate": growth_rate, "outputs": outputs}}


def test_screen_passes_a_rising_forecast():
    status, details = screen(2.0, [2.1, 2.205, 2.31525])
    assert status == "PASS"
    assert details["reasons"] == []
    assert details["falling_years"] == []


def test_screen_flags_a_falling_forecast():
    # 2.0 x 0.9 = 1.8, 1.8 x 0.9 = 1.62: every year falls.
    status, details = screen(2.0, [1.8, 1.62])
    assert status == "FLAG"
    assert details["falling_years"] == [1, 2]
    assert details["reasons"] == ["forecast dividend falls in 2 of 2 years"]


def test_router_writes_screening_and_report_with_an_input_file(tmp_path):
    cfg = _cfg(tmp_path)
    source = tmp_path / "input.yml"
    source.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with input_file(str(source)):
        out = DividendForecastWorkflow().router(cfg)
    screening = json.loads((tmp_path / "out" / "screening.json").read_text(encoding="utf-8"))
    assert screening["screening_status"] == "PASS"
    assert screening["generated_by"] == "assethold"
    metrics = json.loads((tmp_path / "out" / "summary.json").read_text(encoding="utf-8"))
    assert "screening_status" not in metrics and "gordon_growth" in metrics
    report = tmp_path / "out" / "report.html"
    recorded = out["outputs"]["dividend_forecast"]
    assert str(report) in recorded and str(tmp_path / "out" / "screening.json") in recorded
    page = report.read_text(encoding="utf-8")
    assert "PASS" in page and "2.205" in page and "current_dividend" in page
    assert "<script" not in page and "https://" not in page


def test_router_flags_negative_growth_and_skips_report_without_input_file(tmp_path):
    target = tmp_path / "elsewhere" / "v.json"
    out = DividendForecastWorkflow().router(_cfg(tmp_path, growth_rate=-0.1,
                                                 screening_json=str(target)))
    assert json.loads(target.read_text(encoding="utf-8"))["screening_status"] == "FLAG"
    assert not (tmp_path / "out" / "report.html").exists()
    assert str(target) in out["outputs"]["dividend_forecast"]


def test_nonpayer_has_no_gordon_valuation(tmp_path):
    cfg = _cfg(tmp_path)
    cfg["dividend_forecast"]["current_dividend"] = 0
    DividendForecastWorkflow().router(cfg)
    # D1 = 0 × 1.05 = 0. Coverage would divide 4 by zero.
    metrics = json.loads((tmp_path / "out/summary.json").read_text())
    assert metrics["gordon_growth"]["fair_value"] is None
    assert metrics["dividend_coverage"] is None
    verdict = json.loads((tmp_path / "out/screening.json").read_text())
    assert verdict["screening_status"] == "NOT_AVAILABLE"
    assert "method does not apply" in verdict["details"]["reasons"][0]


def test_missing_dividend_is_not_a_zero_dividend(tmp_path):
    cfg = _cfg(tmp_path)
    cfg["dividend_forecast"].pop("current_dividend")
    DividendForecastWorkflow().router(cfg)
    # Without D0 the expression D0 × 1.05 has no numeric result.
    metrics = json.loads((tmp_path / "out/summary.json").read_text())
    assert metrics["gordon_growth"]["fair_value"] is None
    assert metrics["forecast"] is None
    verdict = json.loads((tmp_path / "out/screening.json").read_text())
    assert verdict["screening_status"] == "NOT_AVAILABLE"
    assert "not available" in verdict["details"]["reasons"][0]
    assert "current_dividend" in verdict["details"]["reasons"][0]
