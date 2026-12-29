"""Run purchase and one-way stress cases from the module or workflow registry."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from assethold.modules.multifamily.multifamily_analysis import MultiFamily, MultiFamilyCharts
from assethold.modules.multifamily.multifamily_stress import calculate_project, stress_project
from assethold.modules.multifamily.utilities import add_and_get_output_folder
from assethold.modules.workflow_io import record_outputs, section, write_json


def analyze_projects(config: dict[str, Any]) -> dict[str, Any]:
    """Keep failures local to a project and run each stress on untouched inputs."""
    if config.get("stale"):
        return {"status": "not available", "reason": "stale project inputs"}
    results = []
    for raw in config.get("projects") or []:
        project = calculate_project(raw)
        if project.get("status") != "not available":
            project["stress"] = stress_project(raw, project)
        results.append(project)
    if not results:
        return {"status": "not available", "reason": "missing projects"}
    return {"projects": results}


class MultifamilyWorkflow:
    def router(self, cfg: dict[str, Any]) -> dict[str, Any]:
        settings = section(cfg, "multifamily")
        path = write_json(settings["outputs"]["results_json"], analyze_projects(settings))
        return record_outputs(cfg, "multifamily", [path])


def run_analysis(config_filenames: list[str] | None = None) -> None:
    if not config_filenames:
        print("not available: No valid input files are provided")
        return

    model = MultiFamily()
    config_outputs = []
    for filename in config_filenames:
        source = Path(filename)
        try:
            config = model.get_config_data(filename) or {}
        except FileNotFoundError:
            print("not available: missing project file")
            continue
        result = analyze_projects(config.get("multifamily", config))
        output_folder = add_and_get_output_folder(source.parent.absolute())
        output_filename = Path(output_folder) / (source.stem + "_out.yaml")
        with output_filename.open("w") as output_file:
            json.dump(result, output_file, indent=4, allow_nan=False)
        if result.get("status") == "not available":
            print("not available:", result["reason"])
        for project in result.get("projects", []):
            if project.get("status") == "not available":
                print("not available:", project["reason"])
            else:
                config_outputs.append({"projects": [project]})

    if config_outputs:
        charts = MultiFamilyCharts()
        charts.get_common_chart_data(config_outputs)
        charts.get_all_charts(output_folder)


# Status of the five extensions listed in issue #18 (old private list a to e).
#
# a. Tiered LP incentive brackets: ``waterfall_tiers`` under finance.equity,
#    in `src/assethold/modules/multifamily/multifamily_analysis.py`; tests in
#    `tests/unit/test_multifamily_waterfall_tiers.py`.
# b. Expense breakdown with a growth rate per category: ``growth_rate`` on an
#    expense category, example `src/assethold/modules/multifamily/multifamily_2_per_category_growth.yaml`.
# c. Market research numbers from a data source: not implemented; the choice
#    of source is an owner decision (issue #18).
# d. Class A and Class B LP shares: ``share_classes`` under
#    finance.equity.limited_partner; tests in
#    `tests/unit/test_multifamily_share_classes.py`.
# e. Financial stress tests over the ``sensitivity`` arrays:
#    `src/assethold/modules/multifamily/multifamily_stress.py`; tests in
#    `tests/unit/test_multifamily_stress.py`.
