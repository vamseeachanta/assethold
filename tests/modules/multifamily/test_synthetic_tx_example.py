# ABOUTME: End-to-end run of the multifamily analysis on the SYNTHETIC synthetic_tx_example.yaml (#15).
# ABOUTME: Replaces test_1.py, which imported the retired lmfa package and failed at collection.

import json
import shutil
from pathlib import Path

from assethold.modules.multifamily import multifamily
from assethold.modules.multifamily.operating_metrics import operating_summary

EXAMPLE = Path(__file__).resolve().parent / "synthetic_tx_example.yaml"


class _NoCharts:
    def get_common_chart_data(self, outputs):
        pass

    def get_all_charts(self, output_folder):
        pass


def test_synthetic_example_runs_end_to_end(tmp_path, monkeypatch):
    config = tmp_path / EXAMPLE.name
    shutil.copy(EXAMPLE, config)
    monkeypatch.setattr(multifamily, "MultiFamilyCharts", _NoCharts)
    multifamily.run_analysis([str(config)])

    result = json.loads((tmp_path / "output" / "synthetic_tx_example_out.yaml").read_text())
    project = result["projects"][0]
    years = project["hold_years"] + 1
    assert len(project["NOI"]["amount"]) == years
    assert project["cash_flow"]["irr"] is not None

    summary = operating_summary(project)
    assert summary["rent_roll"].total_units == 200
    assert summary["rent_roll"].annual_gpr == 200 * 1000 * 12
    assert len(summary["expense_ratio_percent"]) == years
    assert all(0 < ratio < 100 for ratio in summary["expense_ratio_percent"])
