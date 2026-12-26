"""Issue #16: the contributing guide and the changelog stay in step with the repo."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _pr_check_commands() -> list[str]:
    """Commands in the bash block under AGENTS.md "## PR check"."""
    agents = _read("AGENTS.md")
    block = agents.split("## PR check", 1)[1].split("```bash", 1)[1].split("```", 1)[0]
    return [line.strip() for line in block.splitlines() if line.strip()]


def test_contributing_guide_repeats_every_pr_check_command():
    guide = _read("docs/contributing.md")
    commands = _pr_check_commands()
    assert commands, "AGENTS.md has no PR check commands"
    missing = [c for c in commands if c not in guide]
    assert missing == []


def test_contributing_guide_is_in_the_mkdocs_nav():
    assert "contributing.md" in _read("mkdocs.yml")


def test_changelog_has_an_unreleased_section_with_entries():
    text = _read("CHANGELOG.md")
    assert "## [Unreleased]" in text
    unreleased = text.split("## [Unreleased]", 1)[1]
    assert re.search(r"^- .+\(#\d+\)$", unreleased, flags=re.MULTILINE)


def test_changelog_names_no_missing_release_script():
    text = _read("CHANGELOG.md")
    for script in re.findall(r"scripts/[\w./-]+\.(?:sh|py)", text):
        assert (ROOT / script).is_file(), script
