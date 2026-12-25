"""Targets-file lookup: no personal file is needed to run, and yours wins when set."""

from __future__ import annotations

from pathlib import Path

import pytest

from assethold.portfolio import ingest

pytestmark = pytest.mark.unit

REPO_CONFIG = Path(ingest.__file__).resolve().parents[3] / "config"


def test_explicit_path_wins(tmp_path, monkeypatch):
    mine = tmp_path / "mine.yaml"
    monkeypatch.setenv(ingest.TARGETS_CONFIG_ENV, str(tmp_path / "other.yaml"))
    assert ingest.resolve_targets_path(mine) == mine


def test_environment_variable_beats_repo_files(tmp_path, monkeypatch):
    mine = tmp_path / "private_targets.yaml"
    mine.write_text("target_allocation:\n  ABC: 1.0\n", encoding="utf-8")
    monkeypatch.setenv(ingest.TARGETS_CONFIG_ENV, str(mine))
    assert ingest.load_config()["target_allocation"] == {"ABC": 1.0}


def test_falls_back_to_the_synthetic_example(monkeypatch):
    monkeypatch.delenv(ingest.TARGETS_CONFIG_ENV, raising=False)
    if (REPO_CONFIG / "targets.yaml").is_file():  # pragma: no cover - a local private copy
        pytest.skip("a local config/targets.yaml is present")
    assert ingest.resolve_targets_path() == REPO_CONFIG / "targets.example.yaml"
    cfg = ingest.load_config()
    assert cfg["target_allocation"]["VOO"] == 0.60
    assert sum(cfg["target_allocation"].values()) == pytest.approx(1.0)


def test_example_file_says_it_is_synthetic():
    text = (REPO_CONFIG / "targets.example.yaml").read_text(encoding="utf-8")
    assert text.startswith("# SYNTHETIC")
