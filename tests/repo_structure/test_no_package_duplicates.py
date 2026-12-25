# ABOUTME: Guards against copies of package modules outside src/ (assethold#46).
# ABOUTME: A file at <path> outside src/ must not shadow src/assethold/<path>.

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_DIR = Path("src") / "assethold"
# Directories that hold no tracked source: virtual environments, caches, builds.
SKIP_DIRS = {"src", "node_modules", "build", "dist", "site", "__pycache__"}


def find_package_duplicates(root: Path) -> list[str]:
    """Return repo-relative .py paths outside src/ that mirror a package module.

    A file ``<p>`` or ``assethold/<p>`` outside ``src/`` is a duplicate when
    ``src/assethold/<p>`` exists. Hidden directories and ``SKIP_DIRS`` are
    not scanned.
    """
    package = root / PACKAGE_DIR
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS
        )
        for name in sorted(filenames):
            if not name.endswith(".py") or name == "__init__.py":
                continue
            rel = (Path(dirpath) / name).relative_to(root)
            parts = rel.parts[1:] if rel.parts[0] == "assethold" else rel.parts
            if len(parts) > 1 and (package.joinpath(*parts)).is_file():
                found.append(rel.as_posix())
    return found


def test_no_copy_of_a_package_module_outside_src() -> None:
    assert find_package_duplicates(REPO_ROOT) == []


def test_detects_a_root_level_copy(tmp_path: Path) -> None:
    pkg = tmp_path / "src" / "assethold" / "modules" / "reporting" / "utils"
    pkg.mkdir(parents=True)
    (pkg / "path_utils.py").write_text("x = 1\n")
    dup = tmp_path / "modules" / "reporting" / "utils"
    dup.mkdir(parents=True)
    (dup / "path_utils.py").write_text("x = 2\n")
    (dup / "other.py").write_text("y = 1\n")
    hidden = tmp_path / ".venv" / "modules" / "reporting" / "utils"
    hidden.mkdir(parents=True)
    (hidden / "path_utils.py").write_text("x = 3\n")
    assert find_package_duplicates(tmp_path) == ["modules/reporting/utils/path_utils.py"]


def test_detects_a_copy_under_a_root_assethold_folder(tmp_path: Path) -> None:
    pkg = tmp_path / "src" / "assethold" / "signals"
    pkg.mkdir(parents=True)
    (pkg / "watchlist.py").write_text("x = 1\n")
    dup = tmp_path / "assethold" / "signals"
    dup.mkdir(parents=True)
    (dup / "watchlist.py").write_text("x = 2\n")
    assert find_package_duplicates(tmp_path) == ["assethold/signals/watchlist.py"]


def test_top_level_module_names_are_not_matched(tmp_path: Path) -> None:
    # A one-part path such as setup.py or engine.py at the root is not a
    # package mirror; only nested paths are compared.
    pkg = tmp_path / "src" / "assethold"
    pkg.mkdir(parents=True)
    (pkg / "engine.py").write_text("x = 1\n")
    (tmp_path / "engine.py").write_text("x = 2\n")
    assert find_package_duplicates(tmp_path) == []
