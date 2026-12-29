"""``workflow_io.write_summary``: machine-readable screening summary (#75)."""

import json

import pytest

from assethold.modules import workflow_io
from assethold.modules.workflow_io import SCREENING_STATUSES, output_root, write_summary


def test_statuses_include_missing_evidence_and_thresholds():
    assert SCREENING_STATUSES == ("PASS", "FLAG", "FAIL", "NO_VERDICT", "NOT_AVAILABLE")


@pytest.mark.parametrize("status", SCREENING_STATUSES)
def test_valid_status_round_trips(tmp_path, status):
    path = write_summary(str(tmp_path / "out" / "summary.json"),
                         screening_status=status, details={"count": 3, "note": "synthetic"})
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "details": {"count": 3, "note": "synthetic"},
        "generated_by": "assethold",
        "screening_status": status,
    }
    assert path.read_bytes().endswith(b"}\n") and b"\r\n" not in path.read_bytes()


@pytest.mark.parametrize("status", ["pass", "OK", "", None, "WARN"])
def test_invalid_status_is_refused_and_nothing_is_written(tmp_path, status):
    target = tmp_path / "summary.json"
    with pytest.raises(ValueError, match="screening_status"):
        write_summary(str(target), screening_status=status, details={})
    assert not target.exists()


def test_details_must_be_a_mapping(tmp_path):
    with pytest.raises(TypeError, match="details"):
        write_summary(str(tmp_path / "summary.json"), screening_status="PASS",
                      details=["not", "a", "mapping"])


def test_embed_output_root_rebase_applies(tmp_path):
    with output_root(str(tmp_path)):
        path = write_summary("nested/summary.json", screening_status="FLAG", details={})
    assert path == tmp_path / "nested" / "summary.json"
    assert path.exists()
    assert workflow_io._output_root.get() is None
