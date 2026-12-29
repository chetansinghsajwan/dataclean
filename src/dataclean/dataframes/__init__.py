"""DataFrame abstraction: the engine-agnostic dataframe API.

Re-exports the public types used by the rest of dataclean to remain
agnostic of any specific dataframe engine (pandas, PySpark, etc.).
"""

from .dataframe import DataFrame, DataReader, DataType, DataWriter
