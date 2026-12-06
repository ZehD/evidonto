"""Logging helpers.

Library code only creates loggers; the CLI decides the level and the format.
"""

from __future__ import annotations

import logging
import sys

LOGGER_NAME = "evidonto"

_LEVELS = {0: logging.WARNING, 1: logging.INFO}


def get_logger(name: str | None = None) -> logging.Logger:
    """Return the package logger or one of its children."""
    if not name:
        return logging.getLogger(LOGGER_NAME)
    if name.startswith(f"{LOGGER_NAME}."):
        return logging.getLogger(name)
    return logging.getLogger(f"{LOGGER_NAME}.{name}")


def configure(verbosity: int = 0, *, stream=None) -> None:
    """Configure the package logger for command-line use.

    ``verbosity`` follows the usual convention: 0 shows warnings, 1 (``-v``) adds progress
    information and 2 or more (``-vv``) shows debug messages, including LLM requests.
    """
    level = _LEVELS.get(verbosity, logging.DEBUG)
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
    handler = logging.StreamHandler(stream or sys.stderr)
    fmt = "%(levelname)s %(name)s: %(message)s" if level <= logging.DEBUG else "%(message)s"
    handler.setFormatter(logging.Formatter(fmt))
    logger.addHandler(handler)
    logger.propagate = False
    # httpx logs every request at INFO, which is too chatty for -v.
    logging.getLogger("httpx").setLevel(
        logging.DEBUG if level <= logging.DEBUG else logging.WARNING
    )
