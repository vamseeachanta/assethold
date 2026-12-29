"""property writes a verdict to screening.json and a self-contained report.html (issue #29).

Verdict from the plan on #29: FLAG when the mid estimate is below
``screening.min_value`` (when given), else PASS. The workflow's own
``summary_json`` output holds the valuation and keeps its content, so the
verdict file is ``screening.json`` (declared as ``outputs.screening_json``).
"""

import json
from pathlib import Path

import pytest
import yaml

from assethold.modules.property.property import PropertyWorkflow, screen
from assethold.modules.workflow_io import input_file

EXAMPLE = Path("examples/workflows/property/input.yml")


def _cfg(tmp_path, screening=None, **extra_outputs):
    cfg = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))  # SYNTHETIC subject
    cfg["property"]["outputs"] = {
        "report_md": str(tmp_path / "out" / "valuation.md"),
        "summary_json": str(tmp_path / "out" / "valuation.json"),
        **extra_outputs,
    }
    if screening is not None:
        cfg["property"]["screening"] = screening
    return cfg


@pytest.mark.parametrize(
    "path",
    [EXAMPLE, Path("src/assethold/base_configs/modules/property/property.yml")],
)
def test_property_workflow_uses_the_invented_grid(path):
    settings = yaml.safe_load(path.read_text(encoding="utf-8"))["property"]
    sites = [settings["subject"], *settings["market_data"]["comparable_sales"]]
    # One subject and three comparisons, within three 0.001° steps of (1, -2).
    assert len(sites) == 4
    assert all(site["address"].startswith("Demo Site ") for site in sites)
    assert all(
        abs(site["lat"] - 1) <= 0.003 and abs(site["lon"] + 2) <= 0.003
        for site in sites
    )


def test_screen_passes_without_a_threshold():
    status, details = screen(300000.0, None)
    assert status == "PASS"
    assert details == {"estimated_value_mid": 300000.0, "min_value": None, "reasons": []}


@pytest.mark.parametrize("min_value, expected", [(250000.0, "PASS"), (300000.0, "PASS"),
                                                 (300000.01, "FLAG")])
def test_screen_compares_the_mid_estimate_with_min_value(min_value, expected):
    status, details = screen(300000.0, {"min_value": min_value})
    assert status == expected
    assert details["min_value"] == min_value
    assert bool(details["reasons"]) is (expected == "FLAG")


def test_router_writes_screening_and_report_with_an_input_file(tmp_path):
    cfg = _cfg(tmp_path)
    source = tmp_path / "input.yml"
    source.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with input_file(str(source)):
        out = PropertyWorkflow().router(cfg)
    screening = json.loads((tmp_path / "out" / "screening.json").read_text(encoding="utf-8"))
    assert screening["screening_status"] == "PASS"
    valuation = json.loads((tmp_path / "out" / "valuation.json").read_text(encoding="utf-8"))
    assert "screening_status" not in valuation
    assert screening["details"]["estimated_value_mid"] == valuation["estimated_value_mid"]
    report = tmp_path / "out" / "report.html"
    recorded = out["outputs"]["property"]
    assert str(report) in recorded and str(tmp_path / "out" / "screening.json") in recorded
    page = report.read_text(encoding="utf-8")
    assert "PASS" in page and "estimated_value_mid" in page and "comparable_sales" in page
    assert "<script" not in page and "https://" not in page


def test_router_flags_below_min_value_and_skips_report_without_input_file(tmp_path):
    out = PropertyWorkflow().router(_cfg(tmp_path, screening={"min_value": 1.0e9}))
    screening = json.loads((tmp_path / "out" / "screening.json").read_text(encoding="utf-8"))
    assert screening["screening_status"] == "FLAG"
    assert not (tmp_path / "out" / "report.html").exists()
    assert str(tmp_path / "out" / "screening.json") in out["outputs"]["property"]
