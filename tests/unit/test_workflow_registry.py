from pathlib import Path

import pytest
import yaml

from assethold.engine import engine


def _registered_workflows():
    registry = yaml.safe_load(Path("docs/registry/workflows.yaml").read_text())
    assert registry["schema_version"] == 2  # v2 superset (upstream#3287)
    return registry["workflows"]


@pytest.mark.parametrize("workflow", _registered_workflows())
def test_registered_workflow_runs_and_produces_outputs(workflow):
    input_file = Path(workflow["input"])
    assert input_file.is_file()

    for output in workflow["outputs"]:
        output_file = Path(output)
        if output_file.exists():
            output_file.unlink()

    engine(str(input_file))

    for output in workflow["outputs"]:
        output_file = Path(output)
        assert output_file.is_file()
        assert output_file.stat().st_size > 0


# Routers that write a screening verdict so far (issue #29); the others follow.
SCREENED_BASENAMES = {"risk_metrics", "options", "market_alerts", "portfolio"}


@pytest.mark.parametrize(
    "workflow",
    [w for w in _registered_workflows() if w["basename"] in SCREENED_BASENAMES],
    ids=lambda w: w["id"],
)
def test_screened_workflow_declares_a_valid_summary(workflow):
    import json

    from assethold.modules.workflow_io import SCREENING_STATUSES

    summaries = [Path(o) for o in workflow["outputs"] if Path(o).name == "summary.json"]
    assert len(summaries) == 1
    engine(str(Path(workflow["input"])))
    summary = json.loads(summaries[0].read_text(encoding="utf-8"))
    assert summary["screening_status"] in SCREENING_STATUSES
    assert summary["generated_by"] == "assethold"
