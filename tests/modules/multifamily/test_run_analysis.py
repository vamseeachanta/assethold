# ABOUTME: Tests for the multifamily runner, its file utilities and the module entry point (#32).
# ABOUTME: Uses the bundled synthetic multifamily_2.yaml copied into a temporary folder.

import importlib
import json
import shutil
import sys
from pathlib import Path

import pytest

import assethold.modules.fixed_interest as fixed_interest
from assethold.modules.multifamily import multifamily, utilities

PACKAGE = Path(multifamily.__file__).resolve().parent
BUNDLED = PACKAGE / "multifamily_2.yaml"


class _ChartsStub:
    calls: list = []

    def get_common_chart_data(self, outputs):
        _ChartsStub.calls.append(("data", len(outputs)))

    def get_all_charts(self, output_folder):
        _ChartsStub.calls.append(("charts", output_folder))


def test_output_folder_is_created_once(tmp_path):
    folder = utilities.add_and_get_output_folder(tmp_path)
    assert Path(folder) == tmp_path / "output"
    assert Path(folder).is_dir()
    assert utilities.add_and_get_output_folder(tmp_path) == folder


def test_config_files_from_argv_skip_key_value_arguments(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["prog", "a.yaml", "mode=fast", "b.yaml"])
    assert utilities.get_config_files() == ["a.yaml", "b.yaml"]


def test_explicit_config_files_are_returned_unchanged(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["prog", "ignored.yaml"])
    assert utilities.get_config_files(["given.yaml"]) == ["given.yaml"]


def test_run_analysis_without_files_reports_and_writes_nothing(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    multifamily.run_analysis([])
    assert "No valid input files" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


def test_run_analysis_writes_metrics_next_to_the_input(tmp_path, monkeypatch):
    config = tmp_path / "multifamily_2.yaml"
    shutil.copy(BUNDLED, config)
    _ChartsStub.calls = []
    monkeypatch.setattr(multifamily, "MultiFamilyCharts", _ChartsStub)
    multifamily.run_analysis([str(config)])
    out = tmp_path / "output" / "multifamily_2_out.yaml"
    result = json.loads(out.read_text())
    project = result["projects"][0]
    assert project["Name"] == "2020_CA_85_drs"
    assert project["entry"]["Purchase_Price"] == 15000000
    assert len(project["NOI"]["amount"]) == project["hold_years"] + 1
    assert _ChartsStub.calls == [("data", 1), ("charts", str(tmp_path / "output"))]


def test_module_entry_point_passes_argv_files_to_run_analysis(monkeypatch):
    main_module = importlib.import_module("assethold.modules.multifamily.__main__")
    received = []
    monkeypatch.setattr(main_module.multifamily, "run_analysis", received.append)
    monkeypatch.setattr(sys, "argv", ["prog", "multifamily_2.yaml"])
    main_module.main()
    assert received == [[str(PACKAGE / "multifamily_2.yaml")]]


def test_fixed_interest_package_has_a_docstring():
    assert fixed_interest.__doc__
    assert "FixedDeposit" in fixed_interest.__doc__
