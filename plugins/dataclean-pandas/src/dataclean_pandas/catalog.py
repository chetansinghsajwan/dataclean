"""Local file catalog backed by pandas."""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, Self, override

import pandas as pd

from dataclean import Catalog, DataFrame, checked
from dataclean.utils import expand_local_paths, file_extension
from dataclean_pandas.dataframe import PandasDataFrame


@checked
@dataclass
class PandasCatalog(Catalog):
    """Reads and writes local CSV, Parquet and Excel files as pandas frames."""

    schemes: ClassVar[tuple[str, ...]] = ("", "path", "pandas")

    # CSV is read as text. Letting pandas guess types turned id columns with a
    # blank into floats (3 became 3.0) and dropped leading zeros (007 became 7).
    READERS = {
        ".csv": lambda p: pd.read_csv(p, dtype=str),
        ".parquet": pd.read_parquet,
        ".xlsx": lambda p: pd.read_excel(p, engine="openpyxl"),
        ".xls": lambda p: pd.read_excel(p, engine="xlrd"),
    }

    WRITERS = {
        ".csv": lambda df, p: df.df.to_csv(p, index=False),
        ".parquet": lambda df, p: df.df.to_parquet(p),
        ".xlsx": lambda df, p: df.df.to_excel(p, engine="openpyxl"),
        ".xls": lambda df, p: df.df.to_excel(p, engine="xlrd"),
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
    def read_df(self, path: str) -> PandasDataFrame:
        ext = file_extension(path)

        if ext not in self.READERS:
            raise ValueError(f"Unsupported file extension: {ext}")

        # pandas auto-detects .gz/.bz2/.xz/.zip from filename
        pdf = self.READERS[ext](path)
        return PandasDataFrame(pdf)

    @override
    def write_df(self, df: DataFrame, path: str) -> None:
        ext = file_extension(path)

        if ext not in self.WRITERS:
            raise ValueError(f"Unsupported file extension: {ext}")

        self.WRITERS[ext](df, path)
