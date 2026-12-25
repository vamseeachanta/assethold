# ABOUTME: Configures loguru-based structured logging for assethold.
# ABOUTME: Provides console (INFO) and rotating file (DEBUG) handlers.
from __future__ import annotations

import os
import sys
from pathlib import Path

from loguru import logger

LOG_DIR_ENV = "ASSETHOLD_LOG_DIR"
LOG_FILE_NAME = "assethold.log"

# Rotation / retention settings for the file handler
_MAX_SIZE = "10 MB"
_BACKUP_COUNT = 5


def default_log_dir(module_file: str | Path = __file__) -> Path:
    """Directory for the log file when ``setup_logging`` is given none.

    ``$ASSETHOLD_LOG_DIR`` when set; else ``logs/`` at the root of a source
    checkout (the folder two levels above the package holding
    ``pyproject.toml``); else ``./logs`` in the working directory, so an
    installed package never writes into its ``site-packages`` tree.
    """
    env = os.environ.get(LOG_DIR_ENV)
    if env:
        return Path(env)
    root = Path(module_file).resolve().parents[2]
    if (root / "pyproject.toml").is_file():
        return root / "logs"
    return Path.cwd() / "logs"


def setup_logging(
    log_dir: str | Path | None = None,
    console_level: str = "INFO",
    file_level: str = "DEBUG",
) -> Path:
    """Configure loguru handlers for console and rotating file output.

    ``log_dir`` defaults to :func:`default_log_dir`. Returns the log file path.
    Safe to call multiple times -- existing handlers are removed first.
    """
    log_file = Path(log_dir if log_dir is not None else default_log_dir()) / LOG_FILE_NAME
    logger.remove()  # clear default stderr handler

    # Console handler -- colorized
    logger.add(
        sys.stderr,
        level=console_level,
        colorize=True,
        format=(
            "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
            "<level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
            "<level>{message}</level>"
        ),
    )

    # Rotating file handler -- structured
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logger.add(
        str(log_file),
        level=file_level,
        rotation=_MAX_SIZE,
        retention=_BACKUP_COUNT,
        format=(
            "{time:YYYY-MM-DD HH:mm:ss.SSS} | "
            "{level: <8} | "
            "{name}:{function}:{line} - {message}"
        ),
        enqueue=True,  # thread-safe writes
    )
    return log_file


# Re-export the configured logger for convenience
__all__ = ["default_log_dir", "logger", "setup_logging"]
