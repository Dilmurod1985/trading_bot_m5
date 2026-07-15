"""Project logger.

Configurable logger with rotating file handlers. Stream goes to console;
optional file handlers (a main log and an error-only log) rotate at a fixed
size and keep a limited number of backups.
"""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from typing import Optional


def get_logger(
    name: str,
    level: int = logging.INFO,
    log_file: Optional[str] = None,
    error_file: Optional[str] = None,
    max_bytes: int = 10 * 1024 * 1024,
    backup_count: int = 10,
) -> logging.Logger:
    """Create or retrieve a configured logger.

    Args:
        name: Logger name.
        level: Logging level.
        log_file: Optional main log file path (rotated).
        error_file: Optional error-only log file path (rotated, ERROR+).
        max_bytes: Max bytes per log file before rotation.
        backup_count: Number of rotated backups to keep.
    """

    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(level)
    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    if log_file:
        _add_rotating(logger, log_file, level, formatter, max_bytes, backup_count)

    if error_file:
        _add_rotating(
            logger, error_file, logging.ERROR, formatter, max_bytes, backup_count
        )

    logger.propagate = False
    return logger


def _add_rotating(
    logger: logging.Logger,
    path: str,
    level: int,
    formatter: logging.Formatter,
    max_bytes: int,
    backup_count: int,
) -> None:
    try:
        directory = os.path.dirname(path)
        if directory and not os.path.isdir(directory):
            os.makedirs(directory, exist_ok=True)
        handler = RotatingFileHandler(
            path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
        )
        handler.setLevel(level)
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    except Exception:  # noqa: BLE001
        # If the file cannot be created, fall back to stream-only logging.
        pass
