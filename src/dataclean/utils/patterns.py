"""Helpers for expanding path patterns (literal, glob or regex) into paths."""

import glob
import os
import re
from collections.abc import Iterable

from dataclean.types import checked

REGEX_PREFIX = "re:"

# Characters that start a glob wildcard.
_GLOB_CHARS = frozenset("*?[")

# Characters that make a regex stop being a literal path prefix.
_REGEX_META = frozenset("\\.^$*+?{}[]()|")


def is_regex(pattern: str) -> bool:
    r"""Return whether ``pattern`` is a regex, written with the ``re:`` prefix.

    Example:
        >>> is_regex(pattern="re:data/.*\\.csv")
        True
        >>> is_regex(pattern="data/*.csv")
        False
    """
    return pattern.startswith(REGEX_PREFIX)


@checked
def compile_regex(pattern: str) -> re.Pattern[str]:
    """Compile the regex of a ``re:`` pattern.

    Raises:
        ValueError: If the pattern is not a valid regex.

    Example:
        >>> compile_regex(pattern="re:data/.*[.]csv").fullmatch("data/a.csv") is not None
        True
        >>> compile_regex(pattern="re:(")
        Traceback (most recent call last):
            ...
        ValueError: Invalid regex pattern 're:(': missing ), unterminated subpattern at position 0
    """
    try:
        return re.compile(pattern.removeprefix(REGEX_PREFIX))
    except re.error as error:
        raise ValueError(f"Invalid regex pattern '{pattern}': {error}") from error


def has_glob(pattern: str) -> bool:
    """Return whether ``pattern`` holds a glob wildcard (``*``, ``?`` or ``[``).

    Example:
        >>> has_glob(pattern="data/*.csv")
        True
        >>> has_glob(pattern="data/a.csv")
        False
    """
    return any(char in _GLOB_CHARS for char in pattern)


@checked
def expand_local_paths(patterns: Iterable[str]) -> set[str]:
    """Expand path patterns against the local file system.

    Each pattern is one of:

    - A literal path, returned as it is without checking that it exists, so a
      missing file fails later with the reader's own error.
    - A glob (``*``, ``?``, ``[...]`` and ``**`` for any depth), expanded to the
      files it matches.
    - A regex, written ``re:<regex>``, which must match a whole file path
      written with ``/``. Files are searched below the directory the regex
      starts with literally, or the working directory if there is none.

    Args:
        patterns: The patterns to expand.

    Returns:
        The set of concrete paths the patterns stand for.

    Raises:
        ValueError: If a regex pattern is not a valid regex.

    Example:
        >>> import os, tempfile
        >>> with tempfile.TemporaryDirectory() as root:
        ...     for name in ("a.csv", "b.csv", "c.txt"):
        ...         open(os.path.join(root, name), "w").close()
        ...     found = expand_local_paths(patterns=[os.path.join(root, "*.csv")])
        ...     sorted(os.path.basename(path) for path in found)
        ['a.csv', 'b.csv']
        >>> expand_local_paths(patterns=["missing.csv"])
        {'missing.csv'}
    """
    paths: set[str] = set()
    for pattern in patterns:
        if is_regex(pattern):
            paths.update(_expand_regex(pattern))
        elif has_glob(pattern):
            paths.update(
                path
                for path in glob.glob(pattern, recursive=True)
                if os.path.isfile(path)
            )
        else:
            paths.add(pattern)
    return paths


def _expand_regex(pattern: str) -> set[str]:
    """Return the files below the regex's literal directory that it matches.

    Example:
        >>> import os, tempfile
        >>> with tempfile.TemporaryDirectory() as root:
        ...     for name in ("a.csv", "c.txt"):
        ...         open(os.path.join(root, name), "w").close()
        ...     found = _expand_regex(pattern=f"re:{root}/.*[.]csv")
        ...     sorted(os.path.basename(path) for path in found)
        ['a.csv']
    """
    regex = compile_regex(pattern)
    body = pattern.removeprefix(REGEX_PREFIX)

    literal = ""
    for char in body:
        if char in _REGEX_META:
            break
        literal += char
    root = literal.rpartition("/")[0] if "/" in literal else ""
    if not root and literal.startswith("/"):
        root = "/"

    matches: set[str] = set()
    for directory, _, files in os.walk(root or "."):
        for name in files:
            path = os.path.join(directory, name).replace(os.sep, "/")
            if root == "" and path.startswith("./"):
                path = path[2:]
            if regex.fullmatch(path):
                matches.add(path)
    return matches
