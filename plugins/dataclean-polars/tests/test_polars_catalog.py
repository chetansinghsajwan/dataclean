"""Tests the Polars catalog: file reads and writes, extension handling and path expansion."""

from pathlib import Path

import polars as pl
import pytest
from dataclean_polars import PolarsCatalog, PolarsDataFrame, info

DATA = {"name": ["a", "b"], "n": [1, 2]}


def _roundtrip(path: Path) -> pl.DataFrame:
    """Writes the sample frame to a path and reads it back through the catalog."""
    catalog = PolarsCatalog()
    catalog.write_df(PolarsDataFrame(df=pl.DataFrame(DATA)), str(path))

    result = catalog.read_df(str(path))
    assert isinstance(result, PolarsDataFrame)

    return result.df


def test_is_the_default_catalog() -> None:
    """Plain paths, path:, fs: and polars: all land here, and the plugin hands the
    catalog to dataclean's loader.
    """
    assert PolarsCatalog.schemes == ("", "path", "fs", "polars")
    assert PolarsCatalog in info.catalog_types


def test_instantiate_returns_catalog() -> None:
    """Asking the class for an instance should give a working catalog."""
    assert isinstance(PolarsCatalog.instantiate(), PolarsCatalog)


def test_csv_roundtrip_reads_text(tmp_path: Path) -> None:
    """CSV is read as text, so numbers come back as the same digits and nothing,
    such as a leading zero, gets lost.
    """
    df = _roundtrip(tmp_path / "x.csv")
    assert df.rows() == [("a", "1"), ("b", "2")]


def test_csv_keeps_leading_zeros(tmp_path: Path) -> None:
    """An id like 007 must stay 007, not turn into the number 7."""
    path = tmp_path / "ids.csv"
    path.write_text("id\n007\n")
    assert PolarsCatalog().read_df(str(path)).collect() == [("007",)]


def test_parquet_roundtrip(tmp_path: Path) -> None:
    """Parquet keeps its types, so the numbers come back as numbers."""
    assert _roundtrip(tmp_path / "x.parquet").rows() == [("a", 1), ("b", 2)]


def test_xlsx_roundtrip(tmp_path: Path) -> None:
    """Excel files round trip, with the same names coming back."""
    assert _roundtrip(tmp_path / "x.xlsx")["name"].to_list() == ["a", "b"]


def test_dotted_and_uppercase_names(tmp_path: Path) -> None:
    """report.2024.csv and X.CSV are still CSV files."""
    _roundtrip(tmp_path / "report.2024.csv")
    _roundtrip(tmp_path / "X.CSV")


def test_exists(tmp_path: Path) -> None:
    """exists() is true only once a file has been written at the path."""
    path = tmp_path / "x.csv"

    assert not PolarsCatalog().exists(str(path))
    _roundtrip(path)
    assert PolarsCatalog().exists(str(path))


@pytest.mark.parametrize("name", ["x.txt", "noext"])
def test_read_unsupported_extension_raises(tmp_path: Path, name: str) -> None:
    """A path with an unknown or no extension fails with a clear error."""
    with pytest.raises(ValueError, match="Unsupported file extension"):
        PolarsCatalog().read_df(str(tmp_path / name))


@pytest.mark.parametrize("name", ["x.txt", "x.xls"])
def test_write_unsupported_extension_raises(tmp_path: Path, name: str) -> None:
    """Writing to an unknown extension, or to the old .xls format, fails clearly."""
    df = PolarsDataFrame(df=pl.DataFrame(DATA))
    with pytest.raises(ValueError, match="Unsupported file extension"):
        PolarsCatalog().write_df(df, str(tmp_path / name))


def test_expand_paths_expands_globs_and_regexes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A star glob and a re: pattern both pick out the two CSVs in a folder."""
    for name in ("a.csv", "b.csv", "c.txt"):
        (tmp_path / name).write_text("x")
    monkeypatch.chdir(tmp_path)

    assert PolarsCatalog().expand_paths(["*.csv"]) == {"a.csv", "b.csv"}
    assert PolarsCatalog().expand_paths([r"re:[ab]\.csv"]) == {"a.csv", "b.csv"}
