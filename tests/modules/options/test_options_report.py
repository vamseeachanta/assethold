"""options writes a self-contained report.html beside its summary (issue #29).

The report is written only when the run has an input file to echo (the engine
path); the embed path, with no input file, writes no report, as fundamentals.
"""

import json
from pathlib import Path

import pandas as pd
import yaml

from assethold.modules.options.options import OptionsWorkflow
from assethold.modules.workflow_io import input_file, output_root

# Synthetic call chain: strikes 510 and 520 clear premium >= 1.0 and delta <= 0.45.
CHAIN = {
    "strike": [500.0, 510.0, 520.0, 540.0],
    "lastPrice": [12.00, 8.00, 4.25, 0.75],
    "bid": [11.50, 7.60, 4.00, 0.60],
    "ask": [12.50, 8.40, 4.50, 0.90],
    "delta": [0.55, 0.42, 0.31, 0.18],
}


def _cfg(tmp_path, filters):
    chain = tmp_path / "calls.csv"
    pd.DataFrame(CHAIN).to_csv(chain, index=False)
    return {
        "basename": "options",
        "options": {
            "ticker": "SYNTH",
            "shares": 100,
            "current_price": 500.0,
            "today": "2026-01-02",
            "expiry": "2026-02-01",
            "chain_csv": str(chain),
            "filters": filters,
            "outputs": {"opportunities_csv": str(tmp_path / "out" / "opportunities.csv")},
        },
    }

FILTERS = {"min_days_to_expiry": 20, "min_premium": 1.0, "max_delta": 0.45}


def test_options_template_supplies_synthetic_shares(tmp_path):
    template = Path("src/assethold/base_configs/modules/options/options.yml")
    cfg = yaml.safe_load(template.read_text(encoding="utf-8"))
    with output_root(str(tmp_path)):
        OptionsWorkflow().router(cfg)
    table = pd.read_csv(tmp_path / cfg["options"]["outputs"]["opportunities_csv"])
    assert table["strike"].tolist() == [510, 520]
    assert cfg["options"]["shares"] == 100


def test_router_writes_report_with_an_input_file(tmp_path):
    cfg = _cfg(tmp_path, FILTERS)
    source = tmp_path / "input.yml"
    source.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with input_file(str(source)):
        out = OptionsWorkflow().router(cfg)
    report = tmp_path / "out" / "report.html"
    recorded = out["outputs"]["options"]
    assert str(report) in recorded
    page = report.read_text(encoding="utf-8")
    # Verdict, an opportunity strike, the opportunity count and the echoed input.
    assert "PASS" in page and "510" in page and "opportunity_count" in page
    assert "calls.csv" in page
    assert "<script" not in page and "https://" not in page


def test_router_honours_declared_report_path(tmp_path):
    cfg = _cfg(tmp_path, FILTERS)
    target = tmp_path / "elsewhere" / "r.html"
    cfg["options"]["outputs"]["report_html"] = str(target)
    source = tmp_path / "input.yml"
    source.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with input_file(str(source)):
        OptionsWorkflow().router(cfg)
    assert target.is_file()
    assert not (tmp_path / "out" / "report.html").exists()


def test_router_writes_flag_report_for_an_empty_table(tmp_path):
    cfg = _cfg(tmp_path, {"min_premium": 100.0})
    source = tmp_path / "input.yml"
    source.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with input_file(str(source)):
        OptionsWorkflow().router(cfg)
    summary = json.loads((tmp_path / "out" / "summary.json").read_text(encoding="utf-8"))
    assert summary["screening_status"] == "FLAG"
    assert "FLAG" in (tmp_path / "out" / "report.html").read_text(encoding="utf-8")


def test_router_skips_report_without_input_file(tmp_path):
    out = OptionsWorkflow().router(_cfg(tmp_path, FILTERS))
    assert not (tmp_path / "out" / "report.html").exists()
    assert all(not p.endswith("report.html") for p in out["outputs"]["options"])
