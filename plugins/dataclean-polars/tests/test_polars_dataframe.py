"""Runs the shared DataFrame test suite against the Polars engine, plus Polars-specific checks."""

from datetime import date

import pandas as pd
import polars as pl
import pytest
from dataclean_pandas import PandasDataFrame
from dataclean_polars import PolarsDataFrame, info

from dataclean import DataType, DataWriter
from dataclean.dataframes.dataframe import Aggregators
from dataclean.testing import RAW_TEST_DATA, BaseDataFrameTests, FrameFactory


class TestPolarsDataFrame(BaseDataFrameTests):
    """Invokes the entire reusable test suite for Polars."""

    @pytest.fixture
    def wrapper(self) -> PolarsDataFrame:
        """Small two-row frame of raw messy data, the input most tests start from."""
        return PolarsDataFrame(df=pl.DataFrame(RAW_TEST_DATA))

    @pytest.fixture
    def make_frame(self) -> FrameFactory:
        """Builds a frame from a dict, so shared tests can create their own data."""
        return lambda data: PolarsDataFrame(df=pl.DataFrame(dict(data)))


def test_plugin_registers_the_dataframe() -> None:
    """The plugin hands the Polars dataframe to dataclean's loader."""
    assert PolarsDataFrame in info.dataframe_types


def test_int_and_long_round_trip() -> None:
    """INT is written as a 32-bit column and LONG as a 64-bit one, and each reads
    back as the type it was written with, so cleaners see what they asked for.
    """
    df = PolarsDataFrame(df=pl.DataFrame({"a": ["1"]}))

    df.cast_cols({"a": DataType.INT})
    assert dict(df.cols())["a"] == DataType.INT

    df.cast_cols({"a": DataType.LONG})
    assert dict(df.cols())["a"] == DataType.LONG


def test_write_cols_parses_text_into_dates() -> None:
    """A cleaner may return ISO text for a DATE column. Polars cannot cast text to a
    date, so the adapter parses it instead.
    """
    df = PolarsDataFrame(df=pl.DataFrame({"a": ["2024-01-02"]}))

    df.write_cols(
        [DataWriter(lambda v: v, read_cols=("a",), write_cols=(("d", DataType.DATE),))]
    )

    assert df.select("d").collect() == [(date(2024, 1, 2),)]


def test_write_cols_casts_results_to_the_requested_type() -> None:
    """Booleans returned for an INT column are stored as 0 and 1, the same way the
    gender cleaner's binary format expects.
    """
    df = PolarsDataFrame(df=pl.DataFrame({"a": ["x", "y"]}))

    df.write_cols(
        [
            DataWriter(
                lambda v: v == "x", read_cols=("a",), write_cols=(("b", DataType.INT),)
            )
        ]
    )

    assert df.select("b").collect() == [(1,), (0,)]


def test_count_aggregate_without_groups() -> None:
    """Counting with no group gives one row holding the total, under each name asked for."""
    df = PolarsDataFrame(df=pl.DataFrame({"a": [1, 2, 3]}))

    assert df.agg({"n": Aggregators.count, "m": Aggregators.count}).collect() == [
        (3, 3)
    ]


def test_other_aggregates_are_refused() -> None:
    """Only counts are supported, so any other aggregate fails loudly instead of
    returning something wrong.
    """
    df = PolarsDataFrame(df=pl.DataFrame({"a": [1, 2]}))

    with pytest.raises(NotImplementedError):
        df.agg(len)


def test_anti_join_rejects_other_engines() -> None:
    """Joining needs both sides in Polars; a frame from another engine is refused."""
    df = PolarsDataFrame(df=pl.DataFrame({"a": [1]}))
    other = PandasDataFrame(df=pd.DataFrame({"a": [1]}))

    with pytest.raises(TypeError, match="expected a PolarsDataFrame"):
        df.anti_join(other, ["a"])
