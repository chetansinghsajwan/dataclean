"""Polars implementation of the dataclean ``DataFrame`` API."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from itertools import repeat
from typing import cast, override

import polars as pl

from dataclean.dataframes.dataframe import (
    Aggregator,
    DataFrame,
    DataReader,
    DataType,
    DataTypeValues,
    DataWriter,
    count_output_names,
)
from dataclean.types import checked

# Polars type for each dataclean column type. Classes, not instances, so a
# datetime column keeps its own time unit and time zone when compared or cast.
_TO_POLARS_DTYPE: dict[DataType, type[pl.DataType]] = {
    DataType.STR: pl.String,
    DataType.BOOL: pl.Boolean,
    DataType.INT: pl.Int32,
    DataType.LONG: pl.Int64,
    DataType.FLOAT: pl.Float32,
    DataType.DOUBLE: pl.Float64,
    DataType.DATE: pl.Date,
    DataType.DATETIME: pl.Datetime,
    DataType.TIME: pl.Time,
}

# Integer types that fit in 32 bits, reported as INT; wider ones are LONG.
_SMALL_INTS = (pl.Int8, pl.Int16, pl.Int32, pl.UInt8, pl.UInt16)


def _from_polars_dtype(dtype: pl.DataType) -> DataType:
    """Map a Polars dtype to dataclean's engine-agnostic DataType."""
    if dtype == pl.Boolean:
        return DataType.BOOL

    if dtype.is_integer():
        return DataType.INT if dtype in _SMALL_INTS else DataType.LONG

    if dtype == pl.Float32:
        return DataType.FLOAT

    if dtype.is_numeric():
        return DataType.DOUBLE

    if dtype == pl.Datetime:
        return DataType.DATETIME

    if dtype == pl.Date:
        return DataType.DATE

    if dtype == pl.Time:
        return DataType.TIME

    return DataType.STR


def _convert(expr: pl.Expr, source: pl.DataType, target: DataType) -> pl.Expr:
    """Return ``expr`` converted from ``source`` to the Polars type of ``target``.

    Polars 2 cannot ``cast`` text to dates or times, so text is parsed instead.
    """
    polars_type = _TO_POLARS_DTYPE[target]

    if source == polars_type:
        return expr

    if source == pl.String:
        if target is DataType.DATETIME:
            return expr.str.to_datetime()
        if target is DataType.DATE:
            return expr.str.to_date()
        if target is DataType.TIME:
            return expr.str.to_time()

    return expr.cast(polars_type)


def _stringify(value: object) -> str | None:
    """Normalize a raw cell value to the str | None contract cleaners expect.

    A float NaN counts as missing, so it is not stringified into "nan".
    """
    if value is None or (isinstance(value, float) and value != value):
        return None

    return str(value)


def _as_polars(other: DataFrame) -> pl.DataFrame:
    """Return the Polars frame inside ``other``, or fail if it is another engine's."""
    if not isinstance(other, PolarsDataFrame):
        raise TypeError(f"expected a PolarsDataFrame, got {type(other).__name__}")

    return other.df


def _names(cols: str | Iterable[str]) -> list[str]:
    """Return ``cols`` as a list, treating a lone string as one column name."""
    return [cols] if isinstance(cols, str) else list(cols)


@checked
@dataclass
class PolarsDataFrame(DataFrame):
    """Wraps an eager Polars DataFrame so the cleaning pipeline can run on it.

    Example:
        >>> import polars as pl
        >>> df = PolarsDataFrame(df=pl.DataFrame({"a": ["x"], "b": [1]}))
        >>> df.cols()
        (('a', str), ('b', long))
    """

    df: pl.DataFrame
    _cols: tuple[tuple[str, DataType], ...] = ()
    _group_keys: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        self._update_cols()

    @staticmethod
    @override
    def supports(df: object) -> bool:
        return isinstance(df, pl.DataFrame)

    @override
    def cols(self) -> tuple[tuple[str, DataType], ...]:
        return self._cols

    def _update_cols(self) -> None:
        """Refresh the cached (name, DataType) pairs after the frame changes."""
        self._cols = tuple(
            (name, _from_polars_dtype(dtype)) for name, dtype in self.df.schema.items()
        )

    @override
    def rename_cols(self, rename_map: Mapping[str, str]) -> None:
        self.df = self.df.rename(dict(rename_map), strict=False)
        self._update_cols()

    @override
    def read_cols(self, readers: Iterable[DataReader]) -> None:
        for reader in readers:
            if not reader.cols:
                continue

            for row in self.df.select(reader.cols).iter_rows():
                reader.fn(*row)

    @override
    def write_cols(self, writers: Iterable[DataWriter]) -> None:
        for writer in writers:
            if not writer.write_cols:
                continue

            if callable(writer.expr):
                columns = self._computed_columns(writer.expr, writer)
            else:
                columns = [
                    [value] * self.df.height for value in writer.constant_values()
                ]

            series = [
                pl.Series(name, values, strict=False)
                for (name, _), values in zip(writer.write_cols, columns, strict=True)
            ]

            self.df = self.df.with_columns(
                _convert(pl.lit(s), s.dtype, data_type).alias(s.name)
                for s, (_, data_type) in zip(series, writer.write_cols, strict=True)
            )

        self._update_cols()

    def _computed_columns(
        self, expr: Callable[..., object], writer: DataWriter
    ) -> list[list[object]]:
        """Call ``expr`` once per row and return one value list per write column."""
        rows = (
            self.df.select(writer.read_cols).iter_rows()
            if writer.read_cols
            else repeat((), self.df.height)
        )

        results = [expr(*(_stringify(value) for value in row)) for row in rows]

        if len(writer.write_cols) == 1:
            return [results]

        # A None result nulls every write column of that row.
        return [
            [None if r is None else cast("tuple[object, ...]", r)[i] for r in results]
            for i in range(len(writer.write_cols))
        ]

    @override
    def copy_cols(self, cols: Mapping[str, str]) -> None:
        exprs: list[pl.Expr] = []

        for name in self.df.columns:
            exprs.append(pl.col(name))
            if name in cols:
                exprs.append(pl.col(name).alias(cols[name]))

        self.df = self.df.select(exprs)
        self._update_cols()

    @override
    def remove_cols(self, cols: Iterable[str]) -> None:
        self.df = self.df.drop(list(cols))
        self._update_cols()

    @override
    def cast_cols(self, cols: Mapping[str, DataType]) -> None:
        schema = self.df.schema

        self.df = self.df.with_columns(
            _convert(pl.col(name), schema[name], data_type).alias(name)
            for name, data_type in cols.items()
        )
        self._update_cols()

    @override
    def group_by(self, cols: Iterable[str]) -> "PolarsDataFrame":
        # Grouping stays metadata until agg(), so per-group aggregates (e.g.
        # counts) can still see every row of each group.
        return PolarsDataFrame(df=self.df, _group_keys=tuple(cols))

    @override
    def agg(
        self, cols: Mapping[str, Aggregator] | Iterable[Aggregator] | Aggregator
    ) -> "PolarsDataFrame":
        names = count_output_names(cols)

        # shortcut: only row counts are supported, as no caller needs another
        # aggregate; add them when one does.
        if names is None:
            raise NotImplementedError(
                "PolarsDataFrame.agg supports only Aggregators.count"
            )

        if self._group_keys:
            counts = self.df.group_by(self._group_keys, maintain_order=True).len(
                name=names[0]
            )
        else:
            counts = pl.DataFrame({names[0]: [self.df.height]})

        return PolarsDataFrame(
            df=counts.with_columns(pl.col(names[0]).alias(extra) for extra in names[1:])
        )

    @override
    def distinct(self, cols: Iterable[str] | None = None) -> "PolarsDataFrame":
        subset = None if cols is None else list(cols)
        return PolarsDataFrame(df=self.df.unique(subset=subset, maintain_order=True))

    @override
    def count(self) -> int:
        return self.df.height

    @override
    def collect(self) -> list[tuple[DataTypeValues, ...]]:
        return self.df.rows()

    @override
    def select(self, cols: str | Iterable[str]) -> "PolarsDataFrame":
        return PolarsDataFrame(df=self.df.select(_names(cols)))

    def _string_cols(self, cols: str | Iterable[str] | None) -> list[str]:
        """Return the text columns among ``cols``, or all text columns if None."""
        names = self.df.columns if cols is None else _names(cols)
        return [name for name in names if self.df.schema.get(name) == pl.String]

    @override
    def strip(self, cols: str | Iterable[str] | None = None) -> "PolarsDataFrame":
        return PolarsDataFrame(
            df=self.df.with_columns(
                pl.col(name).str.strip_chars() for name in self._string_cols(cols)
            )
        )

    @override
    def nullif(self, cols: str | Iterable[str] | None = None) -> "PolarsDataFrame":
        return PolarsDataFrame(
            df=self.df.with_columns(
                pl.when(pl.col(name) != "").then(pl.col(name)).alias(name)
                for name in self._string_cols(cols)
            )
        )

    @override
    def order_by(
        self, cols: str | Iterable[str], desc: bool = False
    ) -> "PolarsDataFrame":
        return PolarsDataFrame(
            df=self.df.sort(_names(cols), descending=desc, nulls_last=True)
        )

    @override
    def limit(self, n: int) -> "PolarsDataFrame":
        return PolarsDataFrame(df=self.df.head(n))

    @override
    def filter_null(self, cols: str | Iterable[str] | None = None) -> "PolarsDataFrame":
        subset = None if cols is None else _names(cols)
        return PolarsDataFrame(df=self.df.drop_nulls(subset=subset))

    @override
    def anti_join(self, other: DataFrame, cols: Iterable[str]) -> "PolarsDataFrame":
        keys = list(cols)

        # Match key types first: a key column of only nulls has the Null type,
        # which Polars refuses to join against text or numbers.
        known = (
            _as_polars(other)
            .select(keys)
            .cast({key: self.df.schema[key] for key in keys})
            .unique()
        )

        return PolarsDataFrame(
            df=self.df.join(known, on=keys, how="anti", nulls_equal=True)
        )

    @override
    def union(self, other: DataFrame) -> "PolarsDataFrame":
        theirs = _as_polars(other)

        if set(theirs.columns) != set(self.df.columns):
            raise ValueError("union needs both dataframes to have the same columns")

        both = pl.concat(
            [self.df, theirs.select(self.df.columns)], how="vertical_relaxed"
        )

        return PolarsDataFrame(df=both)
