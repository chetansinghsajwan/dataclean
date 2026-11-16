"""The DataFrame abstraction that engine adapters implement.

Defines :class:`DataFrame`, the abstract base class that every concrete
engine adapter (e.g. pandas, PySpark, Databricks) implements to provide a
uniform, engine-agnostic column API to the rest of dataclean (cleaners,
pipeline, catalogs). Also defines the shared :class:`DataType` enum and the
:class:`DataReader`/:class:`DataWriter` descriptors used to declaratively
read from and write to columns.
"""

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from enum import StrEnum
from typing import Any

from dataclean.types import checked


class DataType(StrEnum):
    """Engine-agnostic logical column data type.

    Used throughout dataclean (cleaners, pipeline, engine adapters) to
    describe and request column types independently of any particular
    dataframe engine's native dtype system. Each member's value is the
    lowercase name used when the type needs to be rendered as a string.

    Attributes:
        STR: Text/string data.
        BOOL: Boolean (true/false) data.
        INT: Integer numeric data. 32-bit on engines that have fixed widths
            (Spark), so it suits small numbers such as flags and counts.
        LONG: 64-bit integer numeric data, for values of any realistic size.
        FLOAT: Single-precision floating point numeric data.
        DOUBLE: Double-precision floating point numeric data.
        DATE: Calendar date (no time of day).
        DATETIME: Date and time of day (a timestamp).
        TIME: Time of day (no date).

    Example:
        >>> DataType.LONG
        long
        >>> DataType("str") is DataType.STR
        True
    """

    STR = "str"
    BOOL = "bool"
    INT = "int"
    LONG = "long"
    FLOAT = "float"
    DOUBLE = "double"
    DATE = "date"
    DATETIME = "datetime"
    TIME = "time"

    def __repr__(self):
        """Return the same plain value string as ``str()``, not enum repr.

        Example:
            >>> repr(DataType.INT)
            'int'
        """
        return str(self.value)


DataTypeValues = str | bool | int | float | date | datetime | time | None
"""The union of Python types a single cell value may hold, per :class:`DataType`."""


@checked
@dataclass
class DataReader:
    """Declarative request to read one or more columns via a callback.

    Passed to :meth:`DataFrame.read_cols` so an engine adapter can invoke
    ``fn`` once per row, passing each of ``cols`` as a positional argument,
    without the caller needing to know how the underlying engine iterates
    rows.

    Attributes:
        fn: Callable invoked with one positional argument per column in
            ``cols`` (in order), for side effects only; its return value is
            ignored. Any callable shape is accepted here — the engine
            adapter validates the call at runtime.
        cols: Names of the columns whose values are passed to ``fn``.

    Example:
        >>> seen = []
        >>> reader = DataReader(fn=lambda a, b: seen.append((a, b)), cols=("a", "b"))
        >>> reader.cols
        ('a', 'b')
    """

    # Accept any callable shape; engines will validate at runtime
    fn: Callable[..., None]
    cols: tuple[str, ...]


@checked
@dataclass
class DataWriter:
    """Declarative request to compute and write one or more columns.

    Passed to :meth:`DataFrame.write_cols` so an engine adapter can compute
    new/updated column values from existing ones. ``expr`` is evaluated per
    row (called with one positional argument per column in ``read_cols``)
    and its result is written to the column(s) named in ``write_cols``; a
    single write column expects a scalar result, multiple write columns
    expect a tuple of results in matching order. ``expr`` may also be a
    constant instead of a callable: a scalar is written to every write
    column, and a tuple supplies one value per write column (see
    :meth:`constant_values`); either way it is broadcast to every row.

    Attributes:
        expr: Callable computing the new value(s) from the ``read_cols``
            values, or a constant scalar (written to every write column) or tuple
            (one value per write column) broadcast to all rows.
        read_cols: Names of the columns whose values are passed to ``expr``.
        write_cols: Names and :class:`DataType` of the columns to write,
            in the order ``expr``'s result should be unpacked into.

    Example:
        >>> writer = DataWriter(
        ...     expr=lambda a: a.upper(),
        ...     read_cols=("a",),
        ...     write_cols=(("a_upper", DataType.STR),),
        ... )
        >>> writer.read_cols
        ('a',)
    """

    expr: (
        Callable[
            ...,
            str
            | bool
            | int
            | float
            | None
            | tuple[str | bool | int | float | None, ...],
        ]
        | str
        | bool
        | int
        | float
        | None
        | tuple[str | bool | int | float | None, ...]
    )
    read_cols: tuple[str, ...]
    write_cols: tuple[tuple[str, DataType], ...]

    def constant_values(self) -> tuple[DataTypeValues, ...]:
        """Return the constant value for each write column.

        A constant scalar ``expr`` is repeated for every write column; a
        constant tuple supplies one element per write column, in order.

        Raises:
            TypeError: If ``expr`` is callable (not a constant).
            ValueError: If ``expr`` is a tuple whose length differs from the
                number of write columns.

        Example:
            >>> writer = DataWriter(
            ...     expr="n/a",
            ...     read_cols=(),
            ...     write_cols=(("a", DataType.STR), ("b", DataType.STR)),
            ... )
            >>> writer.constant_values()
            ('n/a', 'n/a')
        """
        if callable(self.expr):
            raise TypeError("constant_values() requires a constant expr")
        if isinstance(self.expr, tuple):
            if len(self.expr) != len(self.write_cols):
                raise ValueError(
                    f"constant tuple has {len(self.expr)} value(s) for "
                    f"{len(self.write_cols)} write column(s)"
                )
            return self.expr
        return (self.expr,) * len(self.write_cols)


Aggregator = Callable
"""A callable usable as an aggregation function with :meth:`DataFrame.agg`."""


class Aggregators:
    """Namespace of built-in :data:`Aggregator` callables for :meth:`DataFrame.agg`."""

    def _count(*args, **kwargs) -> int:
        """Return the number of positional arguments received.

        Example:
            >>> Aggregators.count("a", "b", "c")
            3
        """
        return len(args)

    count: Aggregator = _count
    """Aggregator that counts the number of values (rows) in a group."""


def count_output_names(
    cols: "Mapping[str, Aggregator] | Iterable[Aggregator] | Aggregator",
) -> tuple[str, ...] | None:
    """Return the output column names if ``cols`` requests only row counts.

    A lone :data:`Aggregators.count`, or an iterable of them, yields
    ``("count",)``; a mapping of name to ``Aggregators.count`` yields those
    names. Returns ``None`` for any other aggregation, so engines can use a
    native count for this common case and handle the rest themselves.

    Example:
        >>> count_output_names(cols=Aggregators.count)
        ('count',)
        >>> count_output_names(cols={"n": Aggregators.count})
        ('n',)
        >>> count_output_names(cols=len) is None
        True
    """
    if cols is Aggregators.count:
        return ("count",)
    if isinstance(cols, Mapping):
        if cols and all(agg is Aggregators.count for agg in cols.values()):
            return tuple(str(name) for name in cols)
        return None
    if callable(cols):
        return None
    aggregators = list(cols)
    if aggregators and all(agg is Aggregators.count for agg in aggregators):
        return ("count",)
    return None


@checked
@dataclass
class DataFrame(ABC):
    """Abstract, engine-agnostic API for reading and transforming a dataframe.

    Concrete subclasses (one per supported dataframe engine, e.g. pandas or
    PySpark) wrap a native dataframe object and expose it through this
    uniform column-oriented interface, so that cleaners and the pipeline can
    operate without depending on any specific engine. Most methods mutate
    the wrapped dataframe in place; ``group_by``/``agg``/``distinct``/
    ``select``/``strip``/``nullif``/``order_by``/``limit``/``filter_null``
    return a (possibly new) :class:`DataFrame` to support chaining.

    Attributes:
        df: The underlying native dataframe object being wrapped, or
            ``None``. Primarily useful for engine adapters and tests that
            need to reach the raw object.

    Example:
        >>> import pandas as pd
        >>> from dataclean_pandas import PandasDataFrame
        >>> df = PandasDataFrame(df=pd.DataFrame({"a": ["x"], "b": [1]}))
        >>> list(df.col_names())
        ['a', 'b']
        >>> df.count()
        1
    """

    # Optional reference to the underlying raw dataframe for engine adapters and tests
    df: Any | None = None

    @staticmethod
    @abstractmethod
    def supports(df: Any) -> bool:
        """Return True when this API implementation can wrap the given raw dataframe.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> PandasDataFrame.supports(df=pd.DataFrame())
            True
            >>> PandasDataFrame.supports(df=[1, 2])
            False
        """
        pass

    def col_names(self) -> Iterator[str]:
        """Iterate over the names of all columns, in :meth:`cols` order.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> list(df.col_names())
            ['a', 'b']
        """
        return (col for col, _ in self.cols())

    @abstractmethod
    def cols(self) -> tuple[tuple[str, DataType], ...]:
        """Return the (name, :class:`DataType`) pairs for every column, in order.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> df.cols()
            (('a', str), ('b', int))
        """
        pass

    @abstractmethod
    def rename_cols(self, rename_map: Mapping[str, str]):
        """Rename columns in place according to ``rename_map`` (old name -> new name).

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> df.rename_cols(rename_map={"a": "name"})
            >>> list(df.col_names())
            ['name', 'b']
        """
        pass

    @abstractmethod
    def read_cols(self, readers: Iterable[DataReader]):
        """Invoke each :class:`DataReader`'s callback over the dataframe's rows.

        Does not mutate the dataframe; used for side effects such as
        collecting statistics or logging.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> seen = []
            >>> df.read_cols(readers=[DataReader(fn=seen.append, cols=("b",))])
            >>> seen
            [1, 2, 2]
        """
        pass

    @abstractmethod
    def write_cols(self, writers: Iterable[DataWriter]):
        """Compute and write columns in place per each :class:`DataWriter`.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> df.write_cols(
            ...     writers=[
            ...         DataWriter(expr=lambda a: a.strip(), read_cols=("a",), write_cols=(("a", DataType.STR),))
            ...     ]
            ... )
            >>> df.collect()[0]
            ('x', 1)
        """
        pass

    @abstractmethod
    def copy_cols(self, cols: Mapping[str, str]):
        """Copy columns in place, as new columns named per ``cols``.

        ``cols`` maps each source column name to the name of its copy. The
        copy keeps the source's values and type exactly, with no conversion
        through text, and the source column is left as is. Each copy is
        placed right after its source column.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> df.copy_cols(cols={"a": "a_copy"})
            >>> list(df.col_names())
            ['a', 'a_copy', 'b']
        """
        pass

    @abstractmethod
    def remove_cols(self, cols: Iterable[str]):
        """Drop the given columns from the dataframe in place.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> df.remove_cols(cols=["b"])
            >>> list(df.col_names())
            ['a']
        """
        pass

    @abstractmethod
    def cast_cols(self, cols: Mapping[str, DataType]):
        """Cast the given columns in place to the paired :class:`DataType`.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> df.cast_cols(cols={"b": DataType.STR})
            >>> df.cols()[1]
            ('b', str)
        """
        pass

    @abstractmethod
    def group_by(self, cols: Iterable[str]) -> "DataFrame":
        """Return a new :class:`DataFrame` grouped by the given columns.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> counts = df.group_by(cols=["b"]).agg(cols=Aggregators.count).collect()
            >>> [(int(b), int(n)) for b, n in counts]
            [(1, 1), (2, 2)]
        """
        pass

    @abstractmethod
    def agg(
        self, cols: Mapping[str, Aggregator] | Iterable[Aggregator] | Aggregator
    ) -> "DataFrame":
        """Return a new :class:`DataFrame` with the given aggregation(s) applied.

        Args:
            cols: Either a mapping of column name to :data:`Aggregator`, an
                iterable of aggregators to apply, or a single aggregator.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> counts = df.group_by(cols=["b"]).agg(cols=Aggregators.count).collect()
            >>> [(int(b), int(n)) for b, n in counts]
            [(1, 1), (2, 2)]
        """
        pass

    @abstractmethod
    def distinct(self, cols: Iterable[str] | None = None) -> "DataFrame":
        """Return a new :class:`DataFrame` with duplicate rows removed.

        Args:
            cols: Columns to consider when determining uniqueness. If
                ``None``, all columns are considered.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> df.distinct(cols=["b"]).count()
            2
        """
        pass

    @abstractmethod
    def count(self) -> int:
        """Return the number of rows.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> df.count()
            3
        """
        pass

    @abstractmethod
    def collect(self) -> list[tuple[DataTypeValues, ...]]:
        """Materialize and return all rows as a list of value tuples.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> df.collect()[0]
            (' x ', 1)
        """
        pass

    @abstractmethod
    def select(self, cols: str | Iterable[str]) -> "DataFrame":
        """Return a new :class:`DataFrame` containing only the given column(s).

        Args:
            cols: Single column or list of columns to select.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> list(df.select(cols="b").col_names())
            ['b']
        """
        pass

    @abstractmethod
    def strip(self, cols: str | Iterable[str] | None = None) -> "DataFrame":
        """Return a new :class:`DataFrame` with whitespace stripped from column(s).

        Args:
            cols: Single column or list of columns to strip whitespace
                from. If ``None``, applies to all string columns.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> df.strip(cols="a").collect()[0]
            ('x', 1)
        """
        pass

    @abstractmethod
    def nullif(self, cols: str | Iterable[str] | None = None) -> "DataFrame":
        """Return a new :class:`DataFrame` with empty values replaced by null.

        Args:
            cols: Single column or list of columns to check. If ``None``,
                applies to all string columns.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> df.nullif(cols="a").collect()[1]
            (None, 2)
        """
        pass

    @abstractmethod
    def order_by(self, cols: str | Iterable[str], desc: bool = False) -> "DataFrame":
        """Return a new :class:`DataFrame` sorted by the given column(s).

        Args:
            cols: Single column or list of columns to sort by. If ``None``,
                apply to all columns.
            desc: If True, sort in descending order. Defaults to False.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> [row[1] for row in df.order_by(cols="b", desc=True).collect()]
            [2, 2, 1]
        """
        pass

    @abstractmethod
    def limit(self, n: int) -> "DataFrame":
        """Return a new :class:`DataFrame` containing at most ``n`` rows.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> df.limit(n=2).count()
            2
        """
        pass

    @abstractmethod
    def filter_null(self, cols: str | Iterable[str] | None = None) -> "DataFrame":
        """Return a new :class:`DataFrame` with rows containing null values removed.

        Args:
            cols: Single column or list of columns to check for null
                values. If ``None``, apply to all columns.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> df.nullif(cols="a").filter_null(cols="a").count()
            2
        """
        pass

    @abstractmethod
    def anti_join(self, other: "DataFrame", cols: Iterable[str]) -> "DataFrame":
        """Return a new :class:`DataFrame` of the rows whose ``cols`` are not in ``other``.

        Rows are compared on the values of ``cols`` alone, and nulls match
        nulls. ``other`` must come from the same engine.

        Args:
            other: The dataframe to look the rows up in.
            cols: Columns, present in both dataframes, that identify a row.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> done = df.select(cols="b").limit(n=1)
            >>> df.anti_join(other=done, cols=["b"]).count()
            2
        """
        pass

    @abstractmethod
    def union(self, other: "DataFrame") -> "DataFrame":
        """Return a new :class:`DataFrame` with the rows of ``self`` then ``other``.

        Columns are matched by name, so their order may differ. ``other``
        must come from the same engine and have the same columns.

        Raises:
            ValueError: If the two dataframes do not have the same columns.

        Example:
            >>> import pandas as pd
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"a": [" x ", "", "y"], "b": [1, 2, 2]}))
            >>> df.union(other=df).count()
            6
        """
        pass
