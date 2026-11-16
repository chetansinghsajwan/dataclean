"""Level names and root logger setup for the command line tool."""

import logging
import sys
from typing import Literal

from dataclean.utils import TRACE

from .color_formatter import ColorFormatter

# Level names accepted on the command line, mapped to the logging constants.
levels = {
    "trace": TRACE,
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warn": logging.WARNING,
    "error": logging.ERROR,
    "critical": logging.CRITICAL,
}

levelNames = set(levels.keys())
LevelNames = Literal["trace", "debug", "info", "warn", "error", "critical"]

defaultLevel = "info"


def setup_logging(level: str | int | None = None) -> None:
    """Send root logger output to stdout in colour at the given level (info when unset)."""
    if level is None:
        log_level = logging.INFO
    else:
        log_level = levels[level.lower()] if isinstance(level, str) else level

    logger = logging.getLogger()
    logger.setLevel(log_level)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setLevel(log_level)

    formatter = ColorFormatter(use_color=True)
    stream_handler.setFormatter(formatter)

    logger.addHandler(stream_handler)
