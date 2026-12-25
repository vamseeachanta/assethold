"""Marker assignment in ``tests/conftest.py`` (issue #37, option 2).

Location markers come from the test's directory under the repository root,
not from a substring of the absolute path. Subject markers (financial,
scraping, dashboard) are set explicitly in the test module, never inferred
from the test name.
"""

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from tests.conftest import pytest_collection_modifyitems

ROOT = Path(__file__).resolve().parents[2]


class _Item:
    def __init__(self, path: Path, name: str):
        self.path = path
        self.fspath = path
        self.name = name
        self.markers: list[str] = []

    def add_marker(self, marker):
        self.markers.append(marker.name)


def _markers(root: Path, relative: str, name: str) -> list[str]:
    item = _Item(root / relative, name)
    pytest_collection_modifyitems(SimpleNamespace(rootpath=root), [item])
    return item.markers


def test_checkout_path_does_not_set_location_markers():
    root = Path("/work/community-integration-e2e/assethold")
    assert _markers(root, "tests/test_projection.py", "test_projection") == []


def test_directory_under_root_sets_location_markers():
    root = Path("/work/assethold")
    assert _markers(root, "tests/unit/test_a.py", "test_a") == ["unit"]
    assert _markers(root, "tests/integration/test_b.py", "test_b") == ["integration"]
    assert _markers(root, "tests/e2e/test_c.py", "test_c") == ["e2e", "slow"]


def test_module_name_containing_unit_is_not_a_unit_test():
    root = Path("/work/assethold")
    assert _markers(root, "tests/modules/community_units/test_d.py", "test_d") == []


def test_test_name_does_not_set_subject_markers():
    root = Path("/work/assethold")
    for name in ("test_portfolio_value", "test_financial_ratio",
                 "test_scrape_page", "test_dashed_line_style"):
        assert _markers(root, "tests/test_x.py", name) == [], name


def test_scraping_step_still_selects_the_mocked_sec_tests():
    # The CI step `pytest tests/ -m scraping` fails on exit 5 (nothing selected).
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/unit/test_scraping_sec_mocked.py",
         "-m", "scraping", "--collect-only", "-q", "-p", "no:cacheprovider",
         "-o", "addopts="],
        cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "5 tests collected" in result.stdout or "5/5 tests collected" in result.stdout, result.stdout
