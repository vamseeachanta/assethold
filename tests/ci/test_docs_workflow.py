"""The docs check builds both MkDocs configs in strict mode on every docs change (issue #16).

``mkdocs.yml`` builds the full ``docs/`` tree; ``mkdocs.pages.yml`` builds only
``docs/api`` and is what ``pages.yml`` publishes. Before this test the docs check
built only ``mkdocs.yml``, and only when ``src/``, ``docs/api/`` or
``mkdocs.yml`` changed, while the Pages build ran without ``--strict``. Two API
pages linked to ``../guides/``, which lies outside the published tree, so the
published site carried two broken links that no check reported.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
API_DOCS = ROOT / "docs" / "api"

# Every path whose change can alter either MkDocs build.
DOCS_INPUTS = {"src/**", "docs/**", "mkdocs.yml", "mkdocs.pages.yml", ".github/workflows/docs.yml"}

_MKDOCS_BUILD = re.compile(r"\bmkdocs\s+build\b[^\n]*")
_LINK = re.compile(r"\]\(([^)\s#]+)(?:#[^)]*)?\)")


def _workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _trigger(data: dict) -> dict:
    # PyYAML reads the bare key ``on`` as the boolean True.
    return data.get("on", data.get(True)) or {}


def _build_commands(data: dict) -> list[str]:
    commands: list[str] = []
    for job in (data.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            commands.extend(_MKDOCS_BUILD.findall(str(step.get("run", ""))))
    return commands


def _uses_pages_config(command: str) -> bool:
    return re.search(r"(-f|--config-file)\s+mkdocs\.pages\.yml\b", command) is not None


def test_docs_check_runs_on_every_docs_input() -> None:
    trigger = _trigger(_workflow("docs.yml"))
    for event in ("pull_request", "push"):
        paths = set((trigger.get(event) or {}).get("paths") or [])
        missing = sorted(DOCS_INPUTS - paths)
        assert not missing, f"docs.yml {event} paths miss {missing}"


def test_docs_check_builds_both_configs_strict() -> None:
    commands = _build_commands(_workflow("docs.yml"))
    full = [c for c in commands if not _uses_pages_config(c)]
    pages = [c for c in commands if _uses_pages_config(c)]
    assert full and all("--strict" in c for c in full), commands
    assert pages and all("--strict" in c for c in pages), commands


def test_pages_deploy_builds_strict() -> None:
    commands = _build_commands(_workflow("pages.yml"))
    assert commands, "pages.yml has no mkdocs build step"
    assert all(_uses_pages_config(c) and "--strict" in c for c in commands), commands


def test_api_pages_link_only_inside_the_published_tree() -> None:
    outside: list[str] = []
    for page in sorted(API_DOCS.rglob("*.md")):
        for target in _LINK.findall(page.read_text(encoding="utf-8")):
            if re.match(r"[a-z][a-z0-9+.-]*:", target):
                continue  # absolute URL
            resolved = (page.parent / target).resolve()
            if API_DOCS.resolve() not in resolved.parents:
                outside.append(f"{page.relative_to(ROOT)} -> {target}")
    assert not outside, outside
