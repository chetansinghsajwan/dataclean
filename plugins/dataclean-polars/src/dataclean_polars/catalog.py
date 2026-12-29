"""Local file catalog backed by Polars."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, Self, override

import polars as pl

from dataclean.catalogs import Catalog
from dataclean.dataframes import DataFrame
from dataclean.types import checked
from dataclean.utils import expand_local_paths, file_extension

from .dataframe import PolarsDataFrame


def _write_csv(df: pl.DataFrame, path: str) -> None:
    df.write_csv(path)


def _write_parquet(df: pl.DataFrame, path: str) -> None:
    df.write_parquet(path)


def _write_excel(df: pl.DataFrame, path: str) -> None:
    df.write_excel(path)


@checked
@dataclass
class PolarsCatalog(Catalog):
    """Reads and writes local CSV, Parquet and Excel files as Polars frames.

    It is the default catalog when installed: unprefixed paths and the ``path:``, ``fs:``
    and ``polars:`` schemes all route here.

    Example:
        >>> PolarsCatalog.schemes
        ('', 'path', 'fs', 'polars')
    """

    schemes: ClassVar[tuple[str, ...]] = ("", "path", "fs", "polars")

    # CSV is read as text. Guessing types turns id columns with a blank into
    # floats (3 becomes 3.0) and drops leading zeros (007 becomes 7).
    READERS: ClassVar[dict[str, Callable[[str], pl.DataFrame]]] = {
        ".csv": lambda path: pl.read_csv(path, infer_schema=False),
        ".parquet": pl.read_parquet,
        ".xlsx": pl.read_excel,
        ".xls": pl.read_excel,
    }

    # .xls is read only: no maintained library writes the old Excel format.
    WRITERS: ClassVar[dict[str, Callable[[pl.DataFrame, str], None]]] = {
        ".csv": _write_csv,
        ".parquet": _write_parquet,
        ".xlsx": _write_excel,
    }

    @override
    @classmethod
    def instantiate(cls) -> Self:
        return cls()

    @override
    def expand_paths(self, paths: Iterable[str]) -> set[str]:
        return expand_local_paths(paths)

    @override
    def exists(self, path: str) -> bool:
        return Path(path).is_file()

    @override
    def read_df(self, path: str) -> PolarsDataFrame:
        ext = file_extension(path)

        if ext not in self.READERS:
            raise ValueError(f"Unsupported file extension: {ext}")

        return PolarsDataFrame(df=self.READERS[ext](path))

    @override
    def write_df(self, df: DataFrame, path: str) -> None:
        if not isinstance(df, PolarsDataFrame):
            raise TypeError(f"expected a PolarsDataFrame, got {type(df).__name__}")

        ext = file_extension(path)

        if ext not in self.WRITERS:
            raise ValueError(f"Unsupported file extension: {ext}")

        self.WRITERS[ext](df.df, path)
