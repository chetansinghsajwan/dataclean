# dataclean-polars

Polars backend for dataclean: a `PolarsDataFrame` engine adapter and a
`PolarsCatalog` that reads and writes local CSV, Parquet and Excel files.

It owns the default path scheme, so unprefixed paths, `path:`, `fs:` and
`polars:` are read with Polars.
