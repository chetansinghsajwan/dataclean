"""Plugin entry point that registers the Polars catalog and dataframe backends."""

from dataclean import PluginInfo

from .catalog import PolarsCatalog
from .dataframe import PolarsDataFrame

# What dataclean's plugin loader reads to find the Polars pieces.
info = PluginInfo(
    name="dataclean-polars",
    catalog_types={
        PolarsCatalog,
    },
    dataframe_types={
        PolarsDataFrame,
    },
)
