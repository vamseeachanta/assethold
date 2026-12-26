"""options writes a screening_status summary (issue #29).

Rule from the issue plan: PASS with the opportunity count in details; FLAG if
zero opportunities are found.
"""

import json

import pandas as pd

from assethold.modules.options.options import OptionsWorkflow
from assethold.modules.workflow_io import SCREENING_STATUSES

# Synthetic call chain: two strikes clear premium >= 1.0 and delta <= 0.45.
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
            "current_price": 500.0,
            "today": "2026-01-02",
            "expiry": "2026-02-01",
            "chain_csv": str(chain),
            "filters": filters,
            "outputs": {"opportunities_csv": str(tmp_path / "out" / "opportunities.csv")},
        },
    }


def _summary(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_opportunities_found_pass_with_count(tmp_path):
    OptionsWorkflow().router(
        _cfg(tmp_path, {"min_days_to_expiry": 20, "min_premium": 1.0, "max_delta": 0.45})
    )
    summary = _summary(tmp_path / "out" / "summary.json")
    assert summary["screening_status"] == "PASS"
    assert summary["screening_status"] in SCREENING_STATUSES
    assert summary["details"] == {"opportunity_count": 2, "reasons": []}


def test_no_opportunities_flags(tmp_path):
    OptionsWorkflow().router(_cfg(tmp_path, {"min_premium": 100.0}))
    summary = _summary(tmp_path / "out" / "summary.json")
    assert summary["screening_status"] == "FLAG"
    assert summary["details"] == {
        "opportunity_count": 0,
        "reasons": ["no opportunities found"],
    }


def test_summary_path_is_recorded_and_can_be_declared(tmp_path):
    cfg = _cfg(tmp_path, {})
    target = tmp_path / "elsewhere" / "verdict.json"
    cfg["options"]["outputs"]["summary_json"] = str(target)
    result = OptionsWorkflow().router(cfg)
    assert target.is_file()
    assert str(target) in result["outputs"]["options"]
