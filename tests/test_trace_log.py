"""The trace level sits below debug, so debug runs stay quiet and trace is opt-in."""

import logging

import pytest

from dataclean.utils import TRACE, log_trace
from dataclean_cli import logs


def test_trace_is_below_debug() -> None:
    """Trace must rank under debug, or enabling debug would also show trace."""
    assert TRACE < logging.DEBUG
    assert logging.getLevelName(TRACE) == "TRACE"


def test_trace_hidden_at_debug_and_shown_at_trace(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A trace message appears only when the logger is set to trace."""
    logger = logging.getLogger("trace_test")

    with caplog.at_level(logging.DEBUG, logger="trace_test"):
        log_trace(logger, "hidden %d", 1)
    assert "hidden" not in caplog.text

    with caplog.at_level(TRACE, logger="trace_test"):
        log_trace(logger, "shown %d", 2)
    assert "shown 2" in caplog.text


def test_cli_levels_include_trace_and_default_is_info() -> None:
    """The command line accepts trace and defaults to info."""
    assert logs.levels["trace"] == TRACE
    assert logs.defaultLevel == "info"
