"""SYNTHETIC inputs for scripts/ci/leak_scan.py."""

from __future__ import annotations

import importlib.util
import re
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


@pytest.mark.parametrize(
    "path, data",
    [
        ("tests/test_map.py", b'point = Property(address="Demo")'),
        ("tests/test_shape.py", b'CALLS = [("N 45 E", 10)]'),
        ("tests/test_split.py", b"parcel = Parcel(stations=[0, 1], depths=[1, 2])"),
        ("tests/test_shape.py", b"Parcel([0, 1], [2, 3])"),
        ("fixtures/demo.json", b'{"street_address": "demo"}'),
        ("tools/demo/config.example.yaml", b"accounts: []"),
        ("tests/fixtures/lot.yml", b"land_area_sqft: 1"),
        ("tests/fixtures/map.json", b'{"parcel_id": "DEMO"}'),
        ("examples/workflows/demo/sample.py", b"lat = 1.0"),
        ("tests/fixtures/points.csv", b'"latitude",longitude\n1,2\n'),
        ("tests/fixtures/shape.yml", b"deed_calls: []"),
        ("tests/fixtures/address.csv", b'street_name,zip_code\nDemo,EXAMPLE'),
        ("tests/fixtures/lot.json", b'{"frontage_ft": 1}'),
        ("tests/fixtures/land.yml", b"land_acres: 1"),
        ("tests/conftest.py", b'{"shares": 2, "cost_basis": 4}'),
        ("tests/fixtures/funds.csv", b"ticker,shares_owned\nDEMO,1\n"),
        ("tests/fixtures/book.csv", b"Symbol,Quantity\nDEMO,1\n"),
        ("tests/fixtures/funds.json", b'{"share_count": 2}'),
        ("tests/fixtures/book.yaml", b"weights: {DEMO: 1}"),
        ("examples/positions.csv", b"ticker,qty\nDEMO,1"),
        ("examples/other.yaml", b"holdings: []"),
        ("examples/book.json", b'{"account_number": "EXAMPLE"}'),
        ("examples/workflows/demo/input.yml", b"basename: demo"),
        ("config/demo.example.yaml", b"positions: []"),
        ("src/assethold/base_configs/modules/property/property.yml", b"lat: 1"),
        ("tests/test_demo.py", b"SYNTHETIC = False\naddress = 'demo'"),
        ("tests/data/test.yml", b"# not SYNTHETIC\nparcel_number: DEMO"),
        ("tests/data/test.json", b'{"synthetic": false, "address": "demo"}'),
    ],
)
def test_sensitive_inputs_need_a_synthetic_marker(path, data):
    # One unmarked file gives one finding, even with two sensitive fields.
    assert leak_scan.content_findings(path, data, []) == [f"{path}: missing SYNTHETIC marker"]
    assert leak_scan.content_findings(path, b"# SYNTHETIC\n" + data, []) == []


def test_marker_only_satisfies_the_fixture_rule():
    # Two independent rules apply. Marking the fixture clears just one.
    path = "tests/fixtures/example.json"
    data = b'{"address": "example"}'
    assert len(leak_scan.content_findings(path, data, [b"example"])) == 2
    marked = b'{"synthetic": true, "address": "example"}'
    assert leak_scan.content_findings(path, marked, [b"example"]) == [
        f"{path}: matches private pattern #1"
    ]
    assert leak_scan.content_findings("src/model.py", data, []) == []
    assert leak_scan.content_findings("tests/test_math.py", b"def test_address(): pass", []) == []


@pytest.mark.parametrize("prefix", [b"Z:\\demo\\", b"/home/demo/", b"/Users/demo/"])
def test_stock_results_reject_local_folders(prefix):
    path = "tests/modules/stocks/analysis/demo/results/example.yml"
    data = b"# SYNTHETIC\nresult_folder: "
    # One local path, no echo of its value. A relative folder is portable.
    assert leak_scan.content_findings(path, data + prefix + b"results", []) == [
        f"{path}: machine-local path"
    ]
    assert leak_scan.content_findings(path, data + b"results", []) == []


def test_missing_tracked_input_is_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr(leak_scan, "tracked_files", lambda root: ["tests/fixtures/missing.yml"])
    # One missing input means one failure, never an empty (clean) scan.
    assert leak_scan.scan(tmp_path) == ["tests/fixtures/missing.yml: not available (missing file)"]


def test_worked_examples_are_marked():
    root = _SCRIPT.parents[2]
    examples = [
        "tests/test_survey_measure.py", "tests/test_subdivide.py", "tests/test_earthwork.py",
        "docs/guides/parcel-measurement.md", "docs/guides/land-subdivision.md",
        "src/assethold/property/survey_measure.py", "src/assethold/property/subdivide.py",
        "src/assethold/property/earthwork.py",
        "docs/gis-tool-research.md",
        "docs/domain/realestate/re_cre/houston-harris-county-site-standards.md",
        "tools/portfolio-analyzer/config.example.yaml",
    ]
    assert [p for p in examples if "SYNTHETIC" not in (root / p).read_text()] == []


def test_workflow_inputs_are_marked():
    root = _SCRIPT.parents[2] / "examples" / "workflows"
    inputs = [
        p for p in root.rglob("*")
        if p.suffix in {".csv", ".yml", ".yaml"} and "outputs" not in p.relative_to(root).parts
    ]
    assert inputs
    assert [p.name for p in inputs if not leak_scan.MARKER_RE.search(p.read_bytes())] == []


def test_listing_inventory_hides_subjects_and_keeps_the_folder_block():
    prefix = "data/sandsig-cre-listings/email/"
    paths = [p for p in _inventory("removed_paths_2026-11-15.txt") if p.startswith(prefix)]
    # Of the 525 frozen paths, 26 are outside this directory. Keep 499 distinct entries.
    assert len(set(paths)) == 499
    assert all(re.fullmatch(r"[a-f0-9]{64}\.md", p[len(prefix):]) for p in paths)
    assert len(leak_scan.path_findings(paths)) == len(paths)


def test_property_workflow_uses_the_invented_grid():
    import yaml

    root = _SCRIPT.parents[2]
    for filename in (
        "examples/workflows/property/input.yml",
        "src/assethold/base_configs/modules/property/property.yml",
    ):
        settings = yaml.safe_load((root / filename).read_text())["property"]
        sites = [settings["subject"], *settings["market_data"]["comparable_sales"]]
        # One subject and three comparisons, within three 0.001° steps of (1, -2).
        assert len(sites) == 4
        assert all(site["address"].startswith("Demo Site ") for site in sites)
        assert all(
            abs(site["lat"] - 1) <= 0.003 and abs(site["lon"] + 2) <= 0.003
            for site in sites
        )
