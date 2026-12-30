from __future__ import annotations

import json
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, is_dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Iterator, Optional, cast

# Embed output-root rebase (upstream#3308). Default (unset) => byte-identical
# to pre-#3308 behavior: relative config paths resolve against ``os.getcwd()``.
# Only the engine embed path sets this (via ``output_root``) so all
# ``output_path``-based writes land under the injected root. ContextVar => the
# rebase is re-entrant and isolated per sequential/asyncio-task call.
_output_root: ContextVar[Optional[str]] = ContextVar(
    "assethold_output_root", default=None
)


@contextmanager
def output_root(root: str) -> Iterator[None]:
    """Rebase relative ``output_path`` writes under ``root`` for the duration.

    Re-entrant: the contextvar token is reset on exit so nested/sequential
    embed runs do not bleed roots into one another.
    """
    token = _output_root.set(root)
    try:
        yield
    finally:
        _output_root.reset(token)


# Input file of the current run (#29). The engine sets it on the CLI path, so a
# router can echo the run's input.yml in its report without adding a key to the
# cfg (the saved cfg dump stays byte-identical). The embed path and a caller that
# passes ``cfg`` directly have no input file: this stays ``None`` there.
_input_file: ContextVar[Optional[str]] = ContextVar(
    "assethold_input_file", default=None
)


@contextmanager
def input_file(path: str) -> Iterator[None]:
    """Make ``path`` the current run's input file for the duration."""
    token = _input_file.set(path)
    try:
        yield
    finally:
        _input_file.reset(token)


def current_input_file() -> Optional[str]:
    """Return the current run's input file, or ``None`` when there is none."""
    return _input_file.get()


def section(cfg: dict, name: str) -> dict:
    if name not in cfg:
        raise KeyError(f"Missing workflow section: {name}")
    value = cfg[name]
    if not isinstance(value, dict):
        raise TypeError(f"Workflow section {name!r} must be a mapping")
    return value


def output_path(path: str) -> Path:
    target = Path(path)
    root = _output_root.get()
    if root is not None and not target.is_absolute():
        # Rebase ONLY relative paths, ONLY inside an embed run. Absolute paths
        # are the caller's explicit choice and are left untouched.
        target = Path(root) / target
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


# Workflow outputs are content-hashed into the workflow_api result_hash, which is
# contractually platform-independent. Python's text mode translates "\n" to the
# platform separator on write, so on Windows every emitted file would gain CRLF
# and change both its sha256 and its size. Pinning newline="\n" keeps the bytes
# identical everywhere. See assethold#85.
#
# Path.write_text() only grew a newline= parameter in 3.10 and this package still
# supports 3.9 (requires-python >= 3.9), so these go through open() instead.
def write_json(path: str, data: Any) -> Path:
    target = output_path(path)
    with target.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(to_plain_data(data), indent=2, sort_keys=True) + "\n")
    return target


def write_text(path: str, text: str) -> Path:
    target = output_path(path)
    with target.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return target


# Screening verdict of a workflow run, written to its machine-readable summary (#75).
SCREENING_STATUSES = ("PASS", "FLAG", "FAIL", "NO_VERDICT", "NOT_AVAILABLE")


def write_summary(path: str, *, screening_status: str, details: dict) -> Path:
    """Write ``{"screening_status", "details", "generated_by"}`` as JSON and return the path.

    ``screening_status`` must be one of ``SCREENING_STATUSES`` (else ``ValueError``)
    and ``details`` a mapping (else ``TypeError``); nothing is written when either
    is refused. The write goes through :func:`write_json`, so the embed
    ``output_root`` rebase and the LF-only bytes apply.
    """
    if screening_status not in SCREENING_STATUSES:
        raise ValueError(
            f"screening_status must be one of {SCREENING_STATUSES}, got {screening_status!r}"
        )
    if not isinstance(details, dict):
        raise TypeError(f"details must be a mapping, got {type(details).__name__}")
    return write_json(
        path,
        {"screening_status": screening_status, "details": details, "generated_by": "assethold"},
    )


def to_plain_data(value: Any) -> Any:
    if is_dataclass(value):
        # is_dataclass also accepts dataclass types; asdict raises TypeError on those, as before.
        return to_plain_data(asdict(cast(Any, value)))
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): to_plain_data(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_plain_data(v) for v in value]
    if hasattr(value, "item"):
        try:
            return value.item()
        except ValueError:
            pass
    return value


def record_outputs(cfg: dict, basename: str, paths: list[Path]) -> dict:
    cfg.setdefault("outputs", {})
    cfg["outputs"][basename] = [str(path) for path in paths]
    return cfg
