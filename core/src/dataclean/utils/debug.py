"""Debug helper for logging function call arguments."""

import functools
import inspect
import logging
from collections.abc import Callable
from logging import Logger


def log_args[**P, R](
    logger: Logger, level: int = logging.DEBUG
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Decorate a function to log every argument of each call, one per line.

    Arguments are bound to the function's signature, so positional and
    keyword arguments are logged by name, and defaults the caller left out
    are logged too. Nothing is bound or formatted unless ``logger`` is
    enabled for ``level``.

    Args:
        logger: Logger to write to.
        level: Logging level to log at. Defaults to ``logging.DEBUG``.

    Returns:
        A decorator that wraps the function without changing its signature.

    Example:
        >>> import logging, sys
        >>> logger = logging.getLogger("demo")
        >>> logger.addHandler(logging.StreamHandler(sys.stdout))
        >>> logger.setLevel(logging.DEBUG)
        >>> @log_args(logger)
        ... def load(path: str, rows: int = 3) -> None:
        ...     pass
        >>> load("a.csv")  # doctest: +NORMALIZE_WHITESPACE
        Arguments of load:
            path: a.csv
            rows: 3
    """

    def decorate(func: Callable[P, R]) -> Callable[P, R]:
        signature = inspect.signature(func)
        func_name = getattr(func, "__name__", repr(func))

        @functools.wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            if logger.isEnabledFor(level):
                bound = signature.bind(*args, **kwargs)
                bound.apply_defaults()

                logger.log(level, "Arguments of %s:", func_name)
                for name, value in bound.arguments.items():
                    logger.log(level, "\t%s: %s", name, value)

            return func(*args, **kwargs)

        return wrapper

    return decorate
