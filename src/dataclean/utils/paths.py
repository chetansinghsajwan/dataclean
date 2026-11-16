"""Helpers for mapping input paths to output paths via wildcard templates."""

from collections.abc import Iterable
from pathlib import PurePath

from dataclean.types import checked

_COMPRESSION_SUFFIXES = frozenset({".gz", ".bz2", ".xz", ".zip", ".zst"})


@checked
def file_extension(path: str) -> str:
    """Return the lowercase data-format extension of ``path``.

    A trailing compression suffix is skipped, so ``"a.csv.gz"`` gives
    ``".csv"``; dotted names such as ``"report.2024.csv"`` give ``".csv"``.
    Returns ``""`` when the path has no extension.

    Example:
        >>> file_extension(path="a.csv.gz")
        '.csv'
        >>> file_extension(path="report.2024.CSV")
        '.csv'
        >>> file_extension(path="README")
        ''
    """
    suffixes = [suffix.lower() for suffix in PurePath(path).suffixes]
    if len(suffixes) > 1 and suffixes[-1] in _COMPRESSION_SUFFIXES:
        return suffixes[-2]
    return suffixes[-1] if suffixes else ""


@checked
def map_path(path: str, to: str, sep: str) -> str:
    """Map a single path onto a wildcard output template.

    ``to`` is a template split into segments by ``sep``, where each ``*``
    is filled in from the corresponding segment of ``path`` (aligned
    left-to-right for all but the last template segment). If ``to``
    contains no ``*``, it is returned unchanged (a fixed/literal target).
    Otherwise:

    - Every template segment before the last is left-aligned against
      ``path``'s segments one-for-one; a ``*`` in that segment is replaced
      by the matching path segment (or ``""`` if ``path`` is shorter).
    - The last template segment anchors to ``path``'s last segment: any
      leftover path segments between the consumed prefix and the last one
      pass through unchanged, and a bare ``*`` as the entire last segment
      consumes and joins all remaining path segments; a ``*`` within the
      last segment is otherwise replaced by ``path``'s last segment.

    Args:
        path: The input path being mapped.
        to: The output template, using ``*`` as a wildcard placeholder.
        sep: The path segment separator (e.g. ``"/"`` or ``"."``).

    Returns:
        The output path with wildcards filled in from ``path``.

    Example:
        >>> map_path(path="raw/a.csv", to="clean/*", sep="/")
        'clean/a.csv'
        >>> map_path(path="raw/2024/a.csv", to="clean/*", sep="/")
        'clean/2024/a.csv'
        >>> map_path(path="raw/a.csv", to="out/all.csv", sep="/")
        'out/all.csv'
    """
    if "*" not in to:
        return to

    path_parts = path.split(sep)
    map_parts = to.split(sep)

    prefix, last = map_parts[:-1], map_parts[-1]
    result = []

    # prefix: left-aligned, one path segment per prefix segment
    for i, part in enumerate(prefix):
        if "*" in part:
            value = path_parts[i] if i < len(path_parts) else ""
            result.append(part.replace("*", value))
        else:
            result.append(part)

    consumed = len(prefix)

    if last == "*":
        # pure wildcard -> consume everything remaining
        remaining = path_parts[consumed:]
        result.append(sep.join(remaining))
    else:
        # last segment anchors to path's LAST segment; anything in between passes through
        leftover_end = len(path_parts) - 1
        if leftover_end > consumed:
            result.extend(path_parts[consumed:leftover_end])
        if "*" in last:
            value = path_parts[-1] if path_parts else ""
            result.append(last.replace("*", value))
        else:
            result.append(last)

    return sep.join(result)


def map_paths(paths: Iterable[str], to: str) -> dict[str, str]:
    """Map each of ``paths`` onto the ``to`` wildcard template via :func:`map_path`.

    Infers the path separator from ``to`` (``"/"`` if present, else
    ``"."``); if ``to`` contains neither, every path is mapped to ``to``
    literally (no wildcard expansion is possible without a separator).

    Args:
        paths: Input paths to map.
        to: The output template, using ``*`` as a wildcard placeholder.

    Returns:
        Mapping of each input path to its mapped output path.

    Example:
        >>> map_paths(paths=["raw/a.csv", "raw/b.csv"], to="clean/*")
        {'raw/a.csv': 'clean/a.csv', 'raw/b.csv': 'clean/b.csv'}
        >>> map_paths(paths=["db.s.t1"], to="db.out.*")
        {'db.s.t1': 'db.out.t1'}
    """
    if "/" in to:
        sep = "/"
    elif "." in to:
        sep = "."
    else:
        return dict.fromkeys(paths, to)

    return {path: map_path(path, to, sep) for path in paths}
