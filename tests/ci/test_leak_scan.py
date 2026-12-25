"""Tests for scripts/ci/leak_scan.py (fictional inputs only)."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ci" / "leak_scan.py"
_spec = importlib.util.spec_from_file_location("leak_scan", _SCRIPT)
leak_scan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(leak_scan)

SURNAME = "ach" + "anta"


def test_owner_email_is_flagged():
    data = ("contact: someone." + SURNAME + "@example.com\n").encode()
    assert leak_scan.content_findings("a.md", data, []) == ["a.md: owner email address"]


def test_noreply_address_is_allowed():
    data = ("12345+someone" + SURNAME + "@users.noreply.github.com").encode()
    assert leak_scan.content_findings("a.md", data, []) == []


def test_unrelated_email_is_allowed():
    assert leak_scan.content_findings("a.md", b"info@example.com", []) == []


def test_extra_pattern_is_flagged_case_insensitively():
    findings = leak_scan.content_findings("b.py", b"repo = 'Fictional-Private-Repo'", [b"fictional-private-repo"])
    assert findings == ["b.py: matches private pattern #1"]


def test_extra_patterns_come_from_environment(monkeypatch):
    monkeypatch.setenv(leak_scan.EXTRA_PATTERNS_ENV, "AlphaRepo\n\n  BETA-123  \n")
    assert leak_scan.load_extra_patterns() == [b"alpharepo", b"beta-123"]


@pytest.mark.parametrize(
    "path",
    [
        "data/sandsig-cre-listings/email/x.md",
        "data/sandsig-cre-listings/listings.csv",
        "data/stocks/cache/XYZ_ohlcv.csv",
        "config/targets.yaml",
        "docs/guides/someone-else.pdf",
        "notes/Some Workbook.XLSX",
        "reports/daily-strategy/2030-01-01.md",
        "config/daily_strategy.yaml",
        "tests/modules/stocks/data/clients/client9/2030.csv",
        "docs/business/x.pdf",
        "docs/domain/realestate/x/someone_conversations.md",
        "docs/x/WhatsApp Chat with Someone.txt",
        "data/private/fidelity/2030.csv",
    ],
)
def test_private_paths_are_flagged(path):
    assert leak_scan.path_findings([path]) == [f"{path}: path is reserved for private storage"]


def test_example_config_path_is_allowed():
    assert leak_scan.path_findings(["config/daily_strategy.example.yaml"]) == []


def test_scan_end_to_end_on_a_temporary_repo(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "ok.md").write_text("nothing private here\n")
    (tmp_path / "bad.md").write_text("mail someone." + SURNAME + "@example.com\n")
    subprocess.run(["git", "add", "ok.md", "bad.md"], cwd=tmp_path, check=True)
    assert leak_scan.scan(tmp_path) == ["bad.md: owner email address"]


def test_reserved_digest_blocks_the_file_and_everything_under_a_folder(monkeypatch):
    """A digest-only rule must block an exact path and any path under a folder."""
    folder = "fictional/reserved-folder/"
    exact = "fictional/other/reserved-file.md"
    digests = frozenset({leak_scan.path_digest(folder), leak_scan.path_digest(exact)})
    monkeypatch.setattr(leak_scan, "RESERVED_DIGESTS", digests)
    assert leak_scan.path_findings([folder + "deep/x.csv", exact]) == [
        f"{folder}deep/x.csv: path is reserved for private storage",
        f"{exact}: path is reserved for private storage",
    ]
    assert leak_scan.path_findings(["fictional/other/allowed.md"]) == []


def test_reserved_digest_file_is_loaded():
    assert len(leak_scan.RESERVED_DIGESTS) == 146
    assert all(len(d) == 64 for d in leak_scan.RESERVED_DIGESTS)


def test_synthetic_aoi_and_example_targets_are_allowed():
    allowed = ["config/gis/aoi/example_synthetic.yaml", "config/targets.example.yaml"]
    assert leak_scan.path_findings(allowed) == []


# Frozen inventories of the files removed on 2026-11-15 (525) and 2026-12-25
# (214). Restoring any of them must fail the scan. Fixed lists (not a git diff
# against HEAD) so that later, unrelated deletions do not change what this test
# checks. A "sha256:" entry is the digest of a path whose name is private.
INVENTORIES = {
    "removed_paths_2026-11-15.txt": 525,
    "removed_paths_2026-12-25.txt": 214,
}
DATA = Path(__file__).resolve().parent / "data"


def _inventory(name: str) -> list[str]:
    lines = (DATA / name).read_text(encoding="utf-8").splitlines()
    return [line for line in lines if line and not line.startswith("#")]


def _blocked(entry: str) -> bool:
    if entry.startswith("sha256:"):
        return leak_scan.is_reserved_digest(entry.removeprefix("sha256:"))
    return bool(leak_scan.path_findings([entry]))


@pytest.mark.parametrize("name,count", sorted(INVENTORIES.items()))
def test_inventory_is_complete(name, count):
    assert len(_inventory(name)) == count


@pytest.mark.parametrize("name", sorted(INVENTORIES))
def test_every_removed_path_is_blocked_by_path_rules(name):
    unprotected = [p for p in _inventory(name) if not _blocked(p)]
    assert unprotected == []


def test_scanner_scans_its_own_source(tmp_path, monkeypatch):
    """A private literal planted in the scanner's own file must be reported.

    The scanner is loaded from a copy inside a temporary repository, so a
    reintroduced "skip my own file" rule would hide the planted literal and
    fail this test.
    """
    literal = "fictional-private-" + "literal-7q"
    target = tmp_path / "scripts" / "ci" / "leak_scan.py"
    target.parent.mkdir(parents=True)
    planted = "\n# " + literal + "\n"
    target.write_bytes(_SCRIPT.read_bytes() + planted.encode())
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "scripts/ci/leak_scan.py"], cwd=tmp_path, check=True)

    spec = importlib.util.spec_from_file_location("leak_scan_copy", target)
    copy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copy)

    monkeypatch.setenv(copy.EXTRA_PATTERNS_ENV, literal)
    assert copy.scan(tmp_path) == ["scripts/ci/leak_scan.py: matches private pattern #1"]


def test_real_scanner_source_is_clean():
    data = _SCRIPT.read_bytes()
    assert leak_scan.content_findings("scripts/ci/leak_scan.py", data, []) == []
