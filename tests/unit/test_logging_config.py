# ABOUTME: Tests for assethold.logging_config: log directory and levels as inputs (#14).
from __future__ import annotations

from loguru import logger

from assethold import logging_config
from assethold.logging_config import setup_logging


def _flush_and_read(path):
    logger.complete()  # drain the enqueued file sink
    return path.read_text(encoding="utf-8")


def test_log_dir_argument_receives_the_file(tmp_path):
    try:
        log_file = setup_logging(log_dir=tmp_path / "logs")
        logger.debug("debug line for the file")
        assert log_file == tmp_path / "logs" / "assethold.log"
        assert "debug line for the file" in _flush_and_read(log_file)
    finally:
        logger.remove()


def test_environment_variable_sets_the_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("ASSETHOLD_LOG_DIR", str(tmp_path / "env-logs"))
    try:
        log_file = setup_logging()
        assert log_file == tmp_path / "env-logs" / "assethold.log"
    finally:
        logger.remove()


def test_file_level_filters_messages(tmp_path):
    try:
        log_file = setup_logging(log_dir=tmp_path, file_level="WARNING")
        logger.info("info is below the file level")
        logger.warning("warning reaches the file")
        text = _flush_and_read(log_file)
        assert "warning reaches the file" in text
        assert "info is below the file level" not in text
    finally:
        logger.remove()


def test_installed_package_does_not_log_into_site_packages(tmp_path, monkeypatch):
    # An installed module sits at <prefix>/lib/pythonX.Y/site-packages/assethold/;
    # without a source checkout the default is ./logs, not <prefix>/lib/pythonX.Y/logs.
    module = tmp_path / "lib" / "python3.12" / "site-packages" / "assethold" / "logging_config.py"
    monkeypatch.delenv("ASSETHOLD_LOG_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    assert logging_config.default_log_dir(module) == tmp_path / "logs"


def test_source_checkout_keeps_the_repository_logs_folder(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'assethold'\n")
    module = tmp_path / "src" / "assethold" / "logging_config.py"
    monkeypatch.delenv("ASSETHOLD_LOG_DIR", raising=False)
    assert logging_config.default_log_dir(module) == tmp_path / "logs"
