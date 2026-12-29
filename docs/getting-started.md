# Getting Started

## Install

`dataclean` on its own only gives you the `Cleaner` implementations and the
`Pipeline`/`Config` machinery — it does not know how to read a pandas
`DataFrame` or a PySpark one until a matching engine plugin is installed.
`Config.__post_init__` (`core/src/dataclean/config.py`) pre-registers cleaners
only; `dataframe_apis` and `catalog_types` both start empty.

**Working inside this repo** (the devbox + `uv` monorepo): the core (`core/`),
the CLI (`cli/`) and the engine plugins under `plugins/` (`dataclean-polars`,
`dataclean-pandas`, ...) are `uv` workspace members, declared in the root
`pyproject.toml`'s `[tool.uv.workspace]`. Running the standard setup task
installs everything you need:

```sh
task setup
```

**Consuming `dataclean` as a standalone package**: `dataclean` brings the core,
the CLI and the Polars engine. Add the engine adapter for any other dataframe
library, e.g.:

```sh
uv add dataclean dataclean-pandas
```

## Your first `clean()` call

```python
import pandas as pd
import dataclean

df = pd.DataFrame({
    "email": [" User@Example.com "],
    "phone": ["9876543210"],
    "country": ["IN"],
})

cleaned = dataclean.clean(df)
```

`clean()` (`core/src/dataclean/clean.py`) does three things:

1. If `dataclean.config.config.auto_load_plugins` is `True` (the default),
   it loads every installed `dataclean-*` plugin — this is what registers a
   `PandasDataFrame`/`PysparkDataFrame` adapter (and any `Catalog`s the
   plugin ships) into the global `Config`. You don't need to call anything
   yourself for this to happen.
2. It builds a `Pipeline(cleaners=config.cleaners, auto_detect=True)`.
3. It calls `pipeline.fit_transform(df)` and returns the result.

See [Concepts](concepts.md) for exactly how `fit_transform` decides which
cleaner applies to which column.

## What's registered out of the box

`Config.__post_init__` auto-registers 13 of the 14 cleaners exported from
`dataclean`:

`AddressCleaner`, `BoolCleaner`, `CountryCleaner`, `DateTimeCleaner`,
`EmailCleaner`, `FilePathCleaner`, `GenderCleaner`, `NameCleaner`,
`NumericCleaner`, `PhoneCleaner`, `TextCleaner`, `UrlCleaner`, `UuidCleaner`.

`EnumCleaner` is **not** auto-registered — it requires a `cases=` argument at
construction time, so there's no sensible default to register. Use it by
constructing and registering it yourself:

```python
from dataclean import config, EnumCleaner

config.register_cleaner(
    EnumCleaner(cases={"active": ["active", "1"], "inactive": ["inactive", "0"]})
)
```

Full details on every cleaner (constructor options, expected input/output,
and known gotchas) are in [Built-in Cleaners](cleaners.md).

## Cleaning data at rest instead of an in-memory dataframe

If you're cleaning tables/files discovered through a `Catalog` rather than
an already-loaded dataframe, see `clean_paths()` in
[Configuration](configuration.md#clean-vs-clean_paths).
