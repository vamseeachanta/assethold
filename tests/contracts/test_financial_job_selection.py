"""The Financial Data Integration job must select tests (#87).

That job runs only after the test matrix passes, so a pytest command that
selects nothing (exit 5) went unnoticed until the matrix turned green. This
check reads the job's pytest command from python-tests.yml and collects it here,
in the test job, so a zero selection fails before the job runs.
"""

from __future__ import annotations

import re
import shlex
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "python-tests.yml"
JOB_NAME = "Financial Data Integration"
STEP_NAME = "Run financial calculation tests"


def _job_pytest_args() -> list[str]:
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    (job,) = [j for j in workflow["jobs"].values() if j.get("name") == JOB_NAME]
    (step,) = [s for s in job["steps"] if s.get("name") == STEP_NAME]
    args = shlex.split(step["run"].replace("\\\n", " "))
    assert args[0] == "pytest", f"{STEP_NAME} no longer starts with pytest: {args[:3]}"
    # Selection arguments only: coverage and report flags do not change selection.
    keep, skip_next = [], False
    for arg in args[1:]:
        if skip_next:
            keep.append(arg)
            skip_next = False
        elif arg in ("-k", "-m"):
            keep.append(arg)
            skip_next = True
        elif arg.startswith("--ignore") or not arg.startswith("-"):
            keep.append(arg)
    return keep


def selected_count(args: list[str]) -> int:
    """Number of tests pytest selects for ``args`` (collection only)."""
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
         "-o", "addopts=", *args],
        cwd=ROOT, capture_output=True, text=True, timeout=300,
    )
    if result.returncode == 5:
        return 0
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    match = re.search(r"(\d+)(?:/\d+)? tests? collected", result.stdout)
    assert match, result.stdout[-2000:]
    return int(match.group(1))


def test_financial_job_selects_tests():
    args = _job_pytest_args()
    assert "-k" in args or "-m" in args, "the job has no selection expression"
    assert selected_count(args) > 0, f"pytest {' '.join(args)} selects no tests"


def test_zero_selection_is_reported_as_zero():
    args = _job_pytest_args()
    index = args.index("-k") if "-k" in args else args.index("-m")
    args[index:index + 2] = ["-k", "no_test_has_this_name_87"]
    assert selected_count(args) == 0
