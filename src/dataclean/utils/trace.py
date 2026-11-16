"""A TRACE log level, finer than DEBUG, for very chatty per-value messages."""

import logging
from logging import Logger

# One step below DEBUG (10), so debug runs stay readable and trace opts in.
TRACE = 5

logging.addLevelName(TRACE, "TRACE")


def log_trace(logger: Logger, msg: str, *args: object) -> None:
    """Log ``msg`` at the TRACE level, if the logger is enabled for it.

    The standard ``Logger`` has no ``trace`` method, so this helper stands in
    for one without patching the logging module.

    Args:
        logger: Logger to write to.
        msg: Message, with optional ``%`` placeholders.
        *args: Values for the placeholders in ``msg``.

    Example:
        >>> import logging, sys
        >>> logger = logging.getLogger("trace_demo")
        >>> logger.addHandler(logging.StreamHandler(sys.stdout))
        >>> logger.setLevel(TRACE)
        >>> log_trace(logger, "row %d", 3)
        row 3
    """

    if logger.isEnabledFor(TRACE):
        logger.log(TRACE, msg, *args)
