"""fundamentals writes a verdict to summary.json and a self-contained report.html (issue #29).

Verdict from the plan on #29: PASS with ``deep_value_count`` in the details;
FLAG when no holding is scored (no P/E, P/B or EV/EBITDA on any row).
"""

import json

import pandas as pd
import pytest
import yaml

from assethold.modules.fundamentals.fundamentals import FundamentalsWorkflow, screen
from assethold.modules.workflow_io import input_file

# SYNTHETIC tickers and ratios; no real holdings.
ROWS = [
    {"ticker": f"SYN{i}", "sector": "Technology", "pe": pe, "pb": pb, "ev_ebitda": ev,
     "forward_eps": 1.0, "dividend_yield": 0.01}
    for i, (pe, pb, ev) in enumerate(
        [(8.0, 0.8, 6.0), (12.0, 1.5, 9.0), (16.0, 2.2, 12.0), (22.0, 3.5, 16.0),
         (30.0, 5.0, 22.0)])
]


def _cfg(tmp_path, rows=ROWS, **extra_outputs):
    csv = tmp_path / "holdings.csv"
    pd.DataFrame(rows).to_csv(csv, index=False)
    outputs = {"ranked_csv": str(tmp_path / "out" / "ranked.csv"),
               "report_txt": str(tmp_path / "out" / "report.txt"), **extra_outputs}
    return {"basename": "fundamentals",
            "fundamentals": {"holdings_csv": str(csv), "outputs": outputs}}


def test_screen_counts_scored_and_deep_value_holdings():
    ranked = [{"pe": 8.0, "pb": None, "ev_ebitda": None, "deep_value": True},
              {"pe": None, "pb": None, "ev_ebitda": None, "deep_value": None},
              {"pe": 20.0, "pb": 3.0, "ev_ebitda": 15.0, "deep_value": False}]
    status, details = screen(ranked)
    assert status == "PASS"
    assert details == {"holding_count": 3, "scored_count": 2, "deep_value_count": 1}


def test_screen_flags_when_no_holding_is_scored():
    status, details = screen([{"pe": None, "pb": None, "ev_ebitda": None, "deep_value": None}])
    assert status == "FLAG"
    assert details["scored_count"] == 0


def test_router_writes_summary_and_report_with_an_input_file(tmp_path):
    cfg = _cfg(tmp_path)
    source = tmp_path / "input.yml"
    source.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with input_file(str(source)):
        out = FundamentalsWorkflow().router(cfg)
    summary = json.loads((tmp_path / "out" / "summary.json").read_text(encoding="utf-8"))
    assert summary["screening_status"] == "PASS"
    assert summary["details"]["holding_count"] == 5
    assert summary["details"]["scored_count"] == 5
    report = tmp_path / "out" / "report.html"
    recorded = out["outputs"]["fundamentals"]
    assert str(report) in recorded and str(tmp_path / "out" / "summary.json") in recorded
    page = report.read_text(encoding="utf-8")
    assert "PASS" in page and "SYN0" in page and "holdings.csv" in page
    assert "<script" not in page and "https://" not in page


def test_router_honours_declared_paths_and_skips_report_without_input_file(tmp_path):
    target = tmp_path / "elsewhere" / "s.json"
    out = FundamentalsWorkflow().router(_cfg(tmp_path, summary_json=str(target)))
    assert target.is_file()
    assert not (tmp_path / "out" / "report.html").exists()
    assert all(not p.endswith("report.html") for p in out["outputs"]["fundamentals"])


@pytest.mark.parametrize("rows", [[{"ticker": "SYN0", "sector": "Technology", "pe": None,
                                    "pb": None, "ev_ebitda": None}]])
def test_router_flags_unscored_input(tmp_path, rows):
    FundamentalsWorkflow().router(_cfg(tmp_path, rows=rows))
    summary = json.loads((tmp_path / "out" / "summary.json").read_text(encoding="utf-8"))
    assert summary["screening_status"] == "FLAG"
