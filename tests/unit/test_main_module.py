import sys
from unittest.mock import patch


def test_python_m_entrypoint_passes_inputfile_to_engine(monkeypatch):
    """The module entrypoint should expose python -m assethold <input.yml>."""
    from assethold import __main__ as main_module

    monkeypatch.setattr(sys, "argv", ["python -m assethold", "input.yml"])

    with patch.object(main_module, "engine") as mock_engine:
        main_module.main()

    mock_engine.assert_called_once_with("input.yml")


def test_console_script_target_resolves_to_the_module_entrypoint():
    """``[project.scripts] assethold`` must name an importable callable (#75).

    It pointed at ``assethold.main:main``; there is no ``assethold.main``
    module, so the installed ``assethold`` command failed with an ImportError.
    """
    import importlib
    import tomllib
    from pathlib import Path

    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    scripts = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["scripts"]
    module_name, _, attr = scripts["assethold"].partition(":")
    target = getattr(importlib.import_module(module_name), attr)

    from assethold import __main__ as main_module

    assert target is main_module.main


def test_python_m_entrypoint_sets_up_logging_before_the_engine(monkeypatch):
    """#14: ``python -m assethold`` configures loguru before it runs the workflow."""
    from assethold import __main__ as main_module

    monkeypatch.setattr(sys, "argv", ["python -m assethold", "input.yml"])
    calls = []
    monkeypatch.setattr(main_module, "setup_logging", lambda: calls.append("setup_logging"))
    monkeypatch.setattr(main_module, "engine", lambda inputfile: calls.append(("engine", inputfile)))

    main_module.main()

    assert calls == ["setup_logging", ("engine", "input.yml")]
