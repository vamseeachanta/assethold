"""Every workflow job that resolves assethold must be able to find assetutilities.

``pyproject.toml`` points ``[tool.uv.sources] assetutilities`` at the sibling
path ``../assetutilities``. A ``uv run``, ``uv sync`` or ``uv pip install -e .``
of assethold therefore fails at dependency resolution unless the job either
clones the sibling checkout first or sets ``UV_NO_SOURCES`` (issue #38: the
docs workflow failed this way on every run from 2026-06-27).

A job calling a reusable workflow in this repository is checked on the
``install-cmd`` it passes, or on the reusable workflow's default when it passes
none.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"

# Commands that resolve this project's own pyproject (and so its uv sources).
_RESOLVES_PROJECT = re.compile(
    r"\buv\s+(run|sync)\b|\buv\s+pip\s+install\b[^\n]*\s-e\s+\.(\s|$)|\buv\s+pip\s+install\b[^\n]*\s\.(\s|$)"
)
_CLONES_SIBLING = re.compile(r"git\s+clone\b[^\n]*assetutilities[^\n]*\.\./assetutilities")


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _no_sources(*envs: dict | None) -> bool:
    return any(str((env or {}).get("UV_NO_SOURCES", "")).lower() in {"1", "true"} for env in envs)


def _reusable_default_install(uses: str) -> str | None:
    if not uses.startswith("./.github/workflows/"):
        return None
    called = _load(WORKFLOWS.parent.parent / uses[2:])
    trigger = called.get("on", called.get(True, {})) or {}
    inputs = (trigger.get("workflow_call") or {}).get("inputs") or {}
    return str((inputs.get("install-cmd") or {}).get("default", ""))


def problems(workflow: Path) -> list[str]:
    """Return one line for each step that resolves the project without the sibling."""
    data = _load(workflow)
    found: list[str] = []
    for job_id, job in (data.get("jobs") or {}).items():
        if "uses" in job:
            install = (job.get("with") or {}).get("install-cmd")
            if install is None:
                install = _reusable_default_install(job["uses"]) or ""
            if _RESOLVES_PROJECT.search(install) and not _CLONES_SIBLING.search(install):
                found.append(f"{workflow.name}:{job_id} install-cmd")
            continue
        cloned = False
        for index, step in enumerate(job.get("steps") or []):
            run = str(step.get("run", ""))
            if "${{ inputs." in run:
                continue  # templated; checked at the caller
            if _CLONES_SIBLING.search(run):
                cloned = True
            if not _RESOLVES_PROJECT.search(run):
                continue
            if cloned or _no_sources(data.get("env"), job.get("env"), step.get("env")):
                continue
            found.append(f"{workflow.name}:{job_id} step {index} ({step.get('name', 'unnamed')})")
    return found


@pytest.mark.parametrize("workflow", sorted(WORKFLOWS.glob("*.yml")), ids=lambda p: p.name)
def test_workflow_jobs_can_resolve_assetutilities(workflow: Path) -> None:
    assert problems(workflow) == []


def test_detector_flags_the_issue_38_docs_job(tmp_path: Path) -> None:
    """The docs job as it stood before the fix: uv run, no clone, no UV_NO_SOURCES."""
    broken = tmp_path / "docs.yml"
    broken.write_text(
        "jobs:\n"
        "  docs:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/checkout@v4\n"
        "      - name: Build docs\n"
        "        run: uv run --group docs mkdocs build --strict\n",
        encoding="utf-8",
    )
    assert problems(broken) == ["docs.yml:docs step 1 (Build docs)"]


def test_detector_accepts_clone_or_no_sources(tmp_path: Path) -> None:
    fixed = tmp_path / "fixed.yml"
    fixed.write_text(
        "jobs:\n"
        "  a:\n"
        "    steps:\n"
        "      - run: git clone --depth 1 https://github.com/vamseeachanta/assetutilities.git ../assetutilities\n"
        "      - run: uv run mkdocs build\n"
        "  b:\n"
        "    steps:\n"
        "      - env:\n"
        "          UV_NO_SOURCES: 'true'\n"
        "        run: uv sync\n"
        "  c:\n"
        "    steps:\n"
        "      - run: uv pip install --system bandit safety\n",
        encoding="utf-8",
    )
    assert problems(fixed) == []


def test_detector_flags_reusable_call_without_clone(tmp_path: Path) -> None:
    caller = tmp_path / "caller.yml"
    caller.write_text(
        "jobs:\n"
        "  test:\n"
        "    uses: ./.github/workflows/domain-matrix.yml\n"
        "    with:\n"
        "      install-cmd: uv pip install --system -e .\n",
        encoding="utf-8",
    )
    assert problems(caller) == ["caller.yml:test install-cmd"]
