# ABOUTME: Every tracked Python file parses, hidden folders included (assethold#24).
# ABOUTME: CI's strict flake8 covers only src/ and tests/; this covers the rest.

from __future__ import annotations

import ast
import subprocess
import warnings
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def tracked_python_files(root: Path) -> list[str]:
    """Return the repo-relative paths of the .py files git tracks under root."""
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.py"],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout
    return sorted(p for p in out.decode("utf-8").split("\0") if p)


def unparseable(root: Path, paths: list[str]) -> list[str]:
    """Return 'path: error' for each path whose source is not valid Python."""
    failures: list[str] = []
    for rel in paths:
        try:
            source = (root / rel).read_text(encoding="utf-8")
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                ast.parse(source, filename=rel)
        except (SyntaxError, UnicodeDecodeError, ValueError) as exc:
            failures.append(f"{rel}: {type(exc).__name__}: {exc}")
    return failures


def test_unparseable_reports_an_unterminated_string(tmp_path: Path) -> None:
    (tmp_path / "good.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "bad.py").write_text('s = """never closed\n', encoding="utf-8")
    assert [f.split(":")[0] for f in unparseable(tmp_path, ["bad.py", "good.py"])] == [
        "bad.py"
    ]


def test_every_tracked_python_file_parses() -> None:
    try:
        paths = tracked_python_files(REPO_ROOT)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    assert paths, "git lists no tracked Python files"
    assert unparseable(REPO_ROOT, paths) == []
