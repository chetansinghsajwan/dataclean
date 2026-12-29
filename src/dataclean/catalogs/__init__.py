"""Catalog abstraction: the data-source API for resolving paths to dataframes.

Re-exports :class:`Catalog`, which storage backends implement so the rest
of dataclean stays agnostic of where data lives.
"""

from .catalog import Catalog
