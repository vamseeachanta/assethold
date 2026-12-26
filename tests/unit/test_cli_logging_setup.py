"""Issue #14: the other CLIs configure loguru before they do any work.

`python -m assethold` already calls `setup_logging` (tests/unit/test_main_module.py).
These tests cover the daily-strategy CLI, the watchlist runner, the appliance CLI
and the portfolio reports CLI: logging is
configured once, before the command's own work, and the console handler writes to
the stderr the caller sees, so a test that captures output still sees it.
"""

from __future__ import annotations

import sys

import pytest
from loguru import logger

from assethold.analysis.daily_strategy import __main__ as daily_main
from assethold.modules.appliances import appliance_cli
from assethold.portfolio import reports
from assethold.signals import watchlist_runner


@pytest.fixture(autouse=True)
def _restore_loguru():
    """Leave loguru as the suite found it: one plain stderr handler."""
    yield
    logger.remove()
    logger.add(sys.stderr)


def test_daily_strategy_cli_sets_up_logging_before_its_work(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(daily_main, "setup_logging", lambda: calls.append("setup_logging"))

    def _stop(argv) -> None:
        calls.append("parse_args")
        raise RuntimeError("stop after logging")

    monkeypatch.setattr(daily_main, "_parse_args", _stop)
    with pytest.raises(RuntimeError):
        daily_main.main([])
    assert calls == ["setup_logging", "parse_args"]


def test_watchlist_runner_sets_up_logging_before_its_work(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(watchlist_runner, "setup_logging", lambda: calls.append("setup_logging"))

    def _stop() -> None:
        calls.append("parser")
        raise RuntimeError("stop after logging")

    monkeypatch.setattr(watchlist_runner, "_build_arg_parser", _stop)
    with pytest.raises(RuntimeError):
        watchlist_runner.main([])
    assert calls == ["setup_logging", "parser"]


def test_appliance_cli_sets_up_logging_before_its_work(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(appliance_cli, "setup_logging", lambda: calls.append("setup_logging"))

    def _stop(argv) -> None:
        calls.append("parse_args")
        raise RuntimeError("stop after logging")

    monkeypatch.setattr(appliance_cli, "_parse_args", _stop)
    with pytest.raises(RuntimeError):
        appliance_cli.main([])
    assert calls == ["setup_logging", "parse_args"]


def test_portfolio_reports_cli_sets_up_logging_before_its_work(monkeypatch, tmp_path):
    calls: list[str] = []
    monkeypatch.setattr(reports, "setup_logging", lambda: calls.append("setup_logging"))

    def _report(data_dir, config, new_money) -> str:
        calls.append("generate_report")
        return "SYNTHETIC report"

    monkeypatch.setattr(reports, "generate_report", _report)
    monkeypatch.setattr(sys, "argv", ["reports", str(tmp_path)])
    reports.main()
    assert calls == ["setup_logging", "generate_report"]


@pytest.mark.parametrize("module", [daily_main, watchlist_runner, appliance_cli, reports])
def test_each_cli_imports_setup_logging_from_one_place(module):
    from assethold.logging_config import setup_logging

    assert module.setup_logging is setup_logging


def test_setup_logging_leaves_a_console_handler_writing_to_current_stderr(tmp_path, capsys):
    """A CLI test that captures stderr still sees the log lines."""
    from assethold.logging_config import setup_logging

    setup_logging(log_dir=tmp_path)
    logger.info("visible-to-the-caller")
    captured = capsys.readouterr()
    assert "visible-to-the-caller" in captured.err
    assert (tmp_path / "assethold.log").is_file()


def test_setup_logging_is_called_once_per_invocation(monkeypatch):
    """Guard against a second call undoing the handlers the first installed."""
    count = {"n": 0}

    def _count() -> None:
        count["n"] += 1

    monkeypatch.setattr(watchlist_runner, "setup_logging", _count)
    monkeypatch.setattr(watchlist_runner, "_build_arg_parser",
                        lambda: (_ for _ in ()).throw(RuntimeError("stop")))
    with pytest.raises(RuntimeError):
        watchlist_runner.main([])
    assert count["n"] == 1
