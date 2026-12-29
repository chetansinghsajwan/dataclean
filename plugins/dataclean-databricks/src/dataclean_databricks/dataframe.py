"""PySpark implementation of the dataclean ``DataFrame`` API."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import reduce
from typing import Any, cast, override

import pandas as pd
import pyspark.sql as sp
import pyspark.sql.functions as spf
import pyspark.sql.types as spt

from dataclean import DataFrame, DataReader, DataType, DataWriter, checked
from dataclean.dataframes.dataframe import Aggregator, count_output_names
from dataclean_databricks.types import SparkDataFrame

# Rows that ``read_cols`` brings to the driver. Readers are used to sample
# values, such as when a cleaner scores a column, so a bounded head of the
# table is enough and the whole table is never pulled.
READ_SAMPLE_ROWS = 1000


def _with_copies_beside(names: list[str], cols: Mapping[str, str]) -> list[str]:
    """Return ``names`` with each copy placed right after its source column."""
    return [
        out
        for name in names
        for out in (name, *(copy for source, copy in cols.items() if source == name))
    ]


def _as_spark(other: DataFrame) -> SparkDataFrame:
    """Return the Spark frame inside ``other``, or fail if it is another engine's."""
    if not isinstance(other, PysparkDataFrame):
        raise TypeError(f"expected a PysparkDataFrame, got {type(other).__name__}")
    return other.df


@checked
@dataclass
class PysparkDataFrame(DataFrame):
    """Wraps a Spark DataFrame so the cleaning engine can run on it."""

    df: SparkDataFrame
    _cols: tuple[tuple[str, DataType], ...] = ()
    _group_keys: tuple[str, ...] = ()

    def __post_init__(self):
        self._update_cols()

    @staticmethod
    @override
    def supports(df: Any) -> bool:
        return isinstance(df, SparkDataFrame)

    @override
    def cols(self) -> tuple[tuple[str, DataType], ...]:
        return self._cols

    @override
    def rename_cols(self, rename_map: Mapping[str, str]):
        # pyspark expects a concrete dict for withColumnsRenamed
        self.df = self.df.withColumnsRenamed(dict(rename_map))
        self._update_cols()

    @override
    def read_cols(self, readers: Iterable[DataReader]):
        """
        Calls each reader on the driver with the values of the first
        ``READ_SAMPLE_ROWS`` rows, without modifying the DataFrame.

        The callbacks run on the driver, since they usually collect results
        into state that the caller reads afterwards. A callback that ran on
        the workers would change a copy of that state and the caller would
        see nothing.
        """
        readers = tuple(reader for reader in readers if reader.cols)
        cols = tuple(dict.fromkeys(col for reader in readers for col in reader.cols))
        if not cols:
            return

        for row in self.df.select(*cols).limit(READ_SAMPLE_ROWS).collect():
            for reader in readers:
                reader.fn(*[row[col] for col in reader.cols])

    @override
    def write_cols(self, writers: Iterable[DataWriter]) -> None:
        """
        Processes an iterable configuration of DataWriters. Evaluates expressions,
        maps individual arguments dynamically into user callables, and appends or
        overwrites data structures using an optimized vector engine.
        """

        for writer in writers:
            if len(writer.write_cols) == 0:
                continue

            # ==================================================================
            # If expr is a literal (str, int, bool, float, None)
            # ==================================================================
            if not callable(writer.expr):
                self.df = self.df.withColumns(
                    {
                        write_col: spf.lit(writer.expr).cast(write_data_type)
                        for write_col, write_data_type in writer.write_cols
                    }
                )

                continue

            # ==================================================================
            # If expr is a callable, but single column output
            # ==================================================================

            if len(writer.write_cols) == 1:
                write_col, write_type = writer.write_cols[0]
                write_type = self._to_pyspark_data_type(write_type)

                # Built in a factory so each UDF captures its own writer and
                # type instead of the loop variables, which change per column.
                def create_single_output_udf(
                    _writer: DataWriter, _write_type: spt.DataType
                ):
                    @spf.pandas_udf(_write_type)  # type: ignore
                    def vectorized_writer_wrapper(*args: pd.Series) -> pd.Series:

                        result = []

                        for row_inputs in zip(*args, strict=False):
                            expr_fn = cast(Callable[..., object], _writer.expr)
                            res = expr_fn(*row_inputs)
                            result.append(res)

                        return pd.Series(result)

                    return vectorized_writer_wrapper

                self.df = self.df.withColumn(
                    write_col,
                    create_single_output_udf(writer, write_type)(
                        *[spf.col(c).cast(spt.StringType()) for c in writer.read_cols]
                    ),
                )

                continue

            # ==================================================================
            # If expr is a callable (Multi-Output Vector UDF)
            # ==================================================================

            write_schema = spt.StructType(
                [
                    spt.StructField(
                        write_col, self._to_pyspark_data_type(write_type), True
                    )
                    for write_col, write_type in writer.write_cols
                ]
            )

            # Same factory reason as the single output UDF above: bind this
            # writer and schema now, not at call time.
            def create_multi_output_udf(
                _writer: DataWriter, _write_schema: spt.StructType
            ):
                @spf.pandas_udf(_write_schema)  # type: ignore
                def vectorized_writer_wrapper(*args: pd.Series) -> pd.DataFrame:

                    output_records = {
                        write_col: [] for write_col, _ in _writer.write_cols
                    }

                    for row_inputs in zip(*args, strict=False):
                        expr_fn = cast(Callable[..., object], _writer.expr)
                        res = expr_fn(*row_inputs)
                        res_iter = cast(Iterable[object], res)

                        for (new_col, _), val in zip(
                            _writer.write_cols, res_iter, strict=False
                        ):
                            output_records[new_col].append(val)

                    return pd.DataFrame(output_records)

                return vectorized_writer_wrapper

            # Execute the Vectorized UDF on the target columns. This wraps results inside a temporary struct
            temp_struct_col = "_temp_writer_struct"
            source_column_references = [
                spf.col(c).cast(spt.StringType()) for c in writer.read_cols
            ]

            self.df = self.df.withColumn(
                temp_struct_col,
                create_multi_output_udf(writer, write_schema)(
                    *source_column_references
                ),
            )

            # Flatten/Unpack the temporary struct elements back into separate top-level columns instantly
            # Using 'select("*", "struct.*")' handles both additions and native overwrites cleanly
            struct_expansions = [
                spf.col(f"{temp_struct_col}.{write_col}").alias(write_col)
                for write_col, _ in writer.write_cols
            ]

            # Re-select existing columns (excluding the temp struct itself) and merge our expansions
            other_cols = [
                spf.col(c)
                for c in self.df.columns
                if c != temp_struct_col and c not in [nc for nc, _ in writer.write_cols]
            ]
            self.df = self.df.select(*other_cols, *struct_expansions)

        self._update_cols()

    @override
    def copy_cols(self, cols: Mapping[str, str]):
        before = list(self.df.columns)
        self.df = self.df.withColumns(
            {copy: spf.col(source) for source, copy in cols.items()}
        ).select(*_with_copies_beside(before, cols))
        self._update_cols()

    @override
    def remove_cols(self, cols: Iterable[str]):
        self.df = self.df.drop(*cols)
        self._update_cols()

    @override
    def cast_cols(self, cols: Mapping[str, DataType]):
        self.df = self.df.withColumns(
            {
                col: spf.col(col).cast(self._to_pyspark_data_type(data_type))
                for col, data_type in cols.items()
            }
        )
        self._update_cols()

    def _update_cols(self):
        self._cols = tuple(
            (field.name, self._from_pyspark_data_type(field.dataType))
            for field in self.df.schema
        )

    @staticmethod
    def _to_pyspark_data_type(data_type: DataType) -> spt.DataType:
        """Map a dataclean column type to the matching Spark type."""
        if data_type == "str":
            return spt.StringType()

        if data_type == "bool":
            return spt.BooleanType()

        if data_type == "int":
            return spt.IntegerType()

        if data_type == "long":
            return spt.LongType()

        if data_type == "float":
            return spt.FloatType()

        if data_type == "double":
            return spt.DoubleType()

        if data_type == "date":
            return spt.DateType()

        if data_type == "datetime":
            return spt.TimestampType()

        if data_type == "time":
            # Spark added TimeType recently; fall back to text on older versions.
            return getattr(spt, "TimeType", spt.StringType)()

        return spt.StringType()

    @staticmethod
    def _from_pyspark_data_type(data_type: spt.DataType) -> DataType:
        """Map a Spark column type back to the dataclean type used in ``cols``."""
        if data_type == spt.StringType():
            return DataType.STR

        if data_type == spt.BooleanType():
            return DataType.BOOL

        if isinstance(data_type, spt.LongType):
            return DataType.LONG

        if isinstance(data_type, (spt.ByteType, spt.ShortType, spt.IntegerType)):
            return DataType.INT

        if data_type == spt.FloatType():
            return DataType.FLOAT

        if data_type == spt.DoubleType():
            return DataType.DOUBLE

        if isinstance(data_type, spt.DateType):
            return DataType.DATE

        if isinstance(data_type, (spt.TimestampType, spt.TimestampNTZType)):
            return DataType.DATETIME

        time_type = getattr(spt, "TimeType", None)
        if time_type is not None and isinstance(data_type, time_type):
            return DataType.TIME

        return DataType.STR

    @override
    def group_by(self, cols: Iterable[str]) -> "PysparkDataFrame":
        # Grouping stays metadata until agg(), so per-group aggregates (e.g.
        # counts) still see every row of each group.
        return PysparkDataFrame(df=self.df, _group_keys=tuple(cols))

    @override
    def agg(
        self,
        cols: Mapping[str, Callable[[str], sp.Column] | sp.Column]
        | Iterable[Callable[[str], sp.Column] | sp.Column]
        | Callable[[str], sp.Column]
        | sp.Column,
    ) -> "PysparkDataFrame":
        def to_expr(
            col_name: str, aggregator: Callable[[str], sp.Column] | sp.Column
        ) -> sp.Column:
            # Callables build the aggregate expression from the column name;
            # Column values (e.g. F.sum("col")) are used as-is.
            if isinstance(aggregator, sp.Column):
                return aggregator.alias(col_name)
            return aggregator(col_name).alias(col_name)

        if not isinstance(cols, sp.Column):
            count_names = count_output_names(
                cast(
                    "Mapping[str, Aggregator] | Iterable[Aggregator] | Aggregator", cols
                )
            )
            if count_names is not None:
                return self._count_aggregate(count_names)

        target = self.df.groupBy(*self._group_keys) if self._group_keys else self.df

        if isinstance(cols, Mapping):
            mapping_cols = cast(
                Mapping[str, Callable[[str], sp.Column] | sp.Column], cols
            )
            exprs = [
                to_expr(name, aggregator) for name, aggregator in mapping_cols.items()
            ]
            result_df = target.agg(*exprs)
        elif isinstance(cols, sp.Column):
            result_df = target.agg(cols)
        else:
            # Callable applied to the whole DataFrame, or an iterable of
            # already-built Column expressions.
            result_df = target.agg(cols)  # type: ignore
        return PysparkDataFrame(df=result_df)

    def _count_aggregate(self, names: tuple[str, ...]) -> "PysparkDataFrame":
        """Row count per group (or overall), repeated under every requested output name."""
        if self._group_keys:
            counts = self.df.groupBy(*self._group_keys).count()
            counts = counts.withColumnRenamed("count", names[0])
        else:
            counts = self.df.agg(spf.count(spf.lit(1)).alias(names[0]))
        for extra in names[1:]:
            counts = counts.withColumn(extra, spf.col(names[0]))
        return PysparkDataFrame(df=counts)

    @override
    def distinct(self, cols: Iterable[str] | None = None) -> "PysparkDataFrame":
        if cols is None:
            result_df = self.df.distinct()
        else:
            cols_list = list(cols)
            result_df = self.df.dropDuplicates(subset=cols_list)
        return PysparkDataFrame(df=result_df)

    @override
    def count(self) -> int:
        return self.df.count()

    @override
    def collect(self) -> list[tuple[Any, ...]]:
        return [tuple(row) for row in self.df.collect()]

    @override
    def select(self, cols: str | Iterable[str]) -> "PysparkDataFrame":
        if isinstance(cols, str):
            cols_list = [cols]
        else:
            cols_list = list(cols)
        result_df = self.df.select(*cols_list)
        return PysparkDataFrame(df=result_df)

    @override
    def strip(self, cols: str | Iterable[str] | None = None) -> "PysparkDataFrame":
        if cols is None:
            cols_to_strip = self.df.columns
        else:
            cols_to_strip = [cols] if isinstance(cols, str) else list(cols)

        result_df = self.df
        for col in cols_to_strip:
            if col in result_df.columns:
                result_df = result_df.withColumn(col, spf.trim(spf.col(col)))
        return PysparkDataFrame(df=result_df)

    @override
    def nullif(self, cols: str | Iterable[str] | None = None) -> "PysparkDataFrame":
        if cols is None:
            cols_to_nullif = self.df.columns
        else:
            cols_to_nullif = [cols] if isinstance(cols, str) else list(cols)

        result_df = self.df
        for col in cols_to_nullif:
            if col in result_df.columns:
                result_df = result_df.withColumn(
                    col, spf.when(spf.col(col) == "", None).otherwise(spf.col(col))
                )
        return PysparkDataFrame(df=result_df)

    @override
    def order_by(
        self, cols: str | Iterable[str], desc: bool = False
    ) -> "PysparkDataFrame":
        if isinstance(cols, str):
            cols_list = [cols]
        else:
            cols_list = list(cols)

        order_cols = (
            [spf.col(c).desc() for c in cols_list]
            if desc
            else [spf.col(c).asc() for c in cols_list]
        )
        result_df = self.df.orderBy(*order_cols)
        return PysparkDataFrame(df=result_df)

    @override
    def limit(self, n: int) -> "PysparkDataFrame":
        result_df = self.df.limit(n)
        return PysparkDataFrame(df=result_df)

    @override
    def filter_null(
        self, cols: str | Iterable[str] | None = None
    ) -> "PysparkDataFrame":
        if cols is None:
            result_df = self.df.dropna()
        else:
            cols_to_filter = [cols] if isinstance(cols, str) else list(cols)
            result_df = self.df.dropna(subset=cols_to_filter)
        return PysparkDataFrame(df=result_df)

    @override
    def anti_join(self, other: DataFrame, cols: Iterable[str]) -> "PysparkDataFrame":
        theirs = _as_spark(other)
        same = reduce(
            lambda a, b: a & b, (self.df[c].eqNullSafe(theirs[c]) for c in cols)
        )
        return PysparkDataFrame(df=self.df.join(theirs, same, "left_anti"))

    @override
    def union(self, other: DataFrame) -> "PysparkDataFrame":
        theirs = _as_spark(other)
        if set(theirs.columns) != set(self.df.columns):
            raise ValueError("union needs both dataframes to have the same columns")
        return PysparkDataFrame(df=self.df.unionByName(theirs))
