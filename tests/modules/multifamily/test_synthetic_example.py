# ABOUTME: Runs the multifamily analysis end to end on the SYNTHETIC Texas example (#15).
# ABOUTME: Also checks the purchase price derived from entry NOI and cap rate.

import json
import shutil
from pathlib import Path

import pytest

from assethold.modules.multifamily import multifamily
from assethold.modules.multifamily.multifamily_analysis import MultiFamily

HERE = Path(__file__).resolve().parent
EXAMPLE = HERE / "synthetic_tx_example.yaml"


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
    out = tmp_path / "output" / "synthetic_tx_example_out.yaml"
    project = json.loads(out.read_text())["projects"][0]
    assert project["Name"].startswith("SYNTHETIC")
    hold = project["hold_years"]
    assert len(project["NOI"]["amount"]) == hold + 1
    assert len(project["cash_flow"]["leveraged_cash_flow"]) == hold + 1


def test_purchase_price_from_entry_noi_and_cap_rate():
    # Direct capitalisation: value = NOI / cap rate. 750,000 / 5 % = 15,000,000.
    config = {"projects": [{
        "entry": {"Purchase_Price": None, "Cap_Rate": 5},
        "NOI": {"amount": [750000.0]},
    }]}
    result = MultiFamily().add_Purchase_Price(config)
    assert result["projects"][0]["entry"]["Purchase_Price"] == pytest.approx(15_000_000)
