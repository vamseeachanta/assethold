"""Sub-module READMEs named in issue #16 (plan section 4).

Each README carries the four sections the plan asks for, and names every
module file of its package, so a module added later without a README line
fails here.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACKAGES = [
    "src/assethold/modules/appliances",
    "src/assethold/modules/gis",
    "src/assethold/modules/property_timeline",
    "src/assethold/analysis/daily_strategy",
]
SECTIONS = ["## Purpose", "## Entry points", "## Inputs and outputs", "## Example"]


@pytest.mark.parametrize("package", PACKAGES)
def test_readme_has_the_plan_sections(package):
    readme = ROOT / package / "README.md"
    assert readme.is_file(), f"{readme.relative_to(ROOT)} is missing"
    text = readme.read_text(encoding="utf-8")
    for heading in SECTIONS:
        assert heading in text, f"{package}: no '{heading}' section"


@pytest.mark.parametrize("package", PACKAGES)
def test_readme_names_every_module_file(package):
    readme = ROOT / package / "README.md"
    assert readme.is_file(), f"{readme.relative_to(ROOT)} is missing"
    text = readme.read_text(encoding="utf-8")
    modules = sorted(p.name for p in (ROOT / package).glob("*.py") if p.name != "__init__.py")
    missing = [name for name in modules if f"`{name}`" not in text]
    assert not missing, f"{package}/README.md does not name {missing}"
