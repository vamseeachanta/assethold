"""The status notes in multifamily.py match the code on main (#18)."""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[3]
NOTES = ROOT / "src/assethold/modules/multifamily/multifamily.py"


def _text():
    return NOTES.read_text(encoding="utf-8")


def test_no_stale_todo_block():
    assert "TODO" not in _text()


def test_every_named_path_exists():
    paths = re.findall(r"`((?:src|tests)/[\w/.-]+\.(?:py|yaml))`", _text())
    assert len(paths) >= 6
    missing = [p for p in paths if not (ROOT / p).is_file()]
    assert missing == []


def test_every_named_config_key_is_read_by_the_engine():
    keys = re.findall(r"``([a-z_]+)``", _text())
    source = (ROOT / "src/assethold/modules/multifamily/multifamily_analysis.py").read_text(
        encoding="utf-8")
    stress = (ROOT / "src/assethold/modules/multifamily/multifamily_stress.py").read_text(
        encoding="utf-8")
    assert {"waterfall_tiers", "share_classes"} <= set(keys)
    assert [k for k in keys if k not in source and k not in stress] == []
