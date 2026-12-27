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


# Routers that write a screening verdict (issue #29). property and
# dividend_forecast already use summary_json for their results, so their
# verdict file is screening.json.
SCREENED_BASENAMES = {"risk_metrics", "options", "market_alerts", "portfolio",
                      "property", "dividend_forecast", "fundamentals"}
VERDICT_FILE = {"property": "screening.json", "dividend_forecast": "screening.json"}


@pytest.mark.parametrize(
    "workflow",
    [w for w in _registered_workflows() if w["basename"] in SCREENED_BASENAMES],
    ids=lambda w: w["id"],
)
def test_screened_workflow_declares_a_valid_summary(workflow):
    import json

    from assethold.modules.workflow_io import SCREENING_STATUSES

    name = VERDICT_FILE.get(workflow["basename"], "summary.json")
    summaries = [Path(o) for o in workflow["outputs"] if Path(o).name == name]
    assert len(summaries) == 1
    engine(str(Path(workflow["input"])))
    summary = json.loads(summaries[0].read_text(encoding="utf-8"))
    assert summary["screening_status"] in SCREENING_STATUSES
    assert summary["generated_by"] == "assethold"


@pytest.mark.parametrize(
    "workflow",
    [w for w in _registered_workflows()
     if any(Path(o).name == "report.html" for o in w["outputs"])],
    ids=lambda w: w["id"],
)
def test_declared_report_is_self_contained_and_states_the_verdict(workflow):
    from assethold.modules.workflow_io import SCREENING_STATUSES

    engine(str(Path(workflow["input"])))
    for output in workflow["outputs"]:
        if Path(output).name != "report.html":
            continue
        page = Path(output).read_text(encoding="utf-8")
        assert any(status in page for status in SCREENING_STATUSES)
        assert "https://" not in page and "http://" not in page and "<script" not in page
