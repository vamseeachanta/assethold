"""Unit tests for the Python Tests workflow verifier."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

MODULE_PATH = (
    Path(__file__).parents[3] / "scripts" / "ci" / "verify_python_tests_workflow.py"
)
SPEC = importlib.util.spec_from_file_location(
    "verify_python_tests_workflow", MODULE_PATH
)
assert SPEC is not None
assert SPEC.loader is not None
verifier = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verifier)


def _lint_step(*commands: str) -> dict[str, str]:
    return {"name": "Lint with flake8", "run": "\n".join(commands)}


def test_flake8_contract_rejects_root_target_after_scoped_targets():
    """Root lint targets are rejected even when appended after scoped targets."""
    steps = [
        _lint_step(
            "flake8 src/assethold tests/ . "
            "--count --select=E9,F63,F7,F82 --show-source --statistics",
            "flake8 src/assethold tests/ --count --exit-zero "
            "--max-complexity=10 --max-line-length=88 --statistics",
        )
    ]

    with pytest.raises(AssertionError, match="repository root"):
        verifier._assert_flake8_contract(steps)


def test_mypy_contract_rejects_src_target_after_scoped_targets():
    """Repo-wide src typing is rejected even when appended after scoped targets."""
    steps = [
        {
            "name": "Type checking with mypy",
            "run": (
                "mypy src/assethold/signals/watchlist.py "
                "src/assethold/modules/reporting/utils/path_utils.py "
                "src/ --ignore-missing-imports --follow-imports=silent"
            ),
        }
    ]

    with pytest.raises(AssertionError, match="entire src/ tree"):
        verifier._assert_mypy_contract(steps)


def test_mypy_targets_come_from_the_checked_list():
    """The blocking mypy tranche is the checked list file, not two inline paths (#31)."""
    listed = verifier.load_mypy_targets()
    assert "src/assethold/fundamentals.py" in listed
    assert "src/assethold/signals/watchlist.py" in listed
    assert len(listed) == len(set(listed)) >= 78
    root = MODULE_PATH.parents[2]
    assert all((root / target).is_file() for target in listed)


def test_mypy_contract_rejects_a_listed_target_left_out_of_the_command():
    listed = verifier.load_mypy_targets()
    steps = [
        {
            "name": "Type checking with mypy",
            "run": "mypy " + " ".join(listed[1:])
            + " --ignore-missing-imports --follow-imports=silent",
        }
    ]

    with pytest.raises(AssertionError, match="missing target"):
        verifier._assert_mypy_contract(steps)


def test_workflow_mypy_step_runs_every_listed_target():
    steps = verifier._test_steps(verifier._load_workflow())
    verifier._assert_mypy_contract(steps)
