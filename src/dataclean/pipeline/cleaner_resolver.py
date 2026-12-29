"""Resolve raw dataframe columns to unified cleaner assignments."""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from dataclean.cleaners import PRIMARY, Cleaner, ColumnRole
from dataclean.col_renamer import ColRenamer
from dataclean.dataframes import DataFrame
from dataclean.types import checked
from dataclean.utils import has_words, log_trace

from .assignments import Assignment

_logger = logging.getLogger(__name__)


@checked
@dataclass(kw_only=True)
class Resolver:
    """Resolve both simple and multi-column cleaners in one constrained-first pass.

    Attributes:
        cleaners: The candidate cleaners to consider when resolving columns.
        words_fn: Splits a column name into the lowercase words that cleaners
            match on. It is the same whether or not columns are renamed, so
            matching does not depend on the rename settings.

    Example:
        >>> import pandas as pd
        >>> from dataclean.cleaners import EmailCleaner
        >>> from dataclean_pandas import PandasDataFrame
        >>> df = PandasDataFrame(df=pd.DataFrame({"email": ["a@b.com"], "id": ["1"]}))
        >>> resolver = Resolver(cleaners=(EmailCleaner(),))
        >>> [a.role_columns for a in resolver.resolve(df=df, columns={"email", "id"})]
        [{'value': 'email'}]
    """

    cleaners: tuple[Cleaner, ...]
    words_fn: Callable[[str], tuple[str, ...]] = field(
        default_factory=lambda: ColRenamer().words
    )

    def resolve(
        self,
        df: DataFrame,
        columns: set[str],
        explicit_mapping: Mapping[str, Cleaner] | None = None,
    ) -> tuple[Assignment, ...]:
        """Resolve dataframe columns to cleaner assignments.

        Explicit mappings are honored first and claim their column outright
        (confidence 1.0). Remaining cleaners are then tried with group
        cleaners first, then by most required input columns, so multi-column
        (constrained) cleaners get first pick of columns before looser,
        single-column cleaners.
        Columns that no cleaner claims with sufficient confidence are left
        untouched (absent from the returned assignments).

        Args:
            df: The dataframe whose columns are being resolved, passed to
                cleaners' `match_score` for scoring.
            columns: The set of raw column names available to resolve.
            explicit_mapping: Optional mapping of column name to the cleaner
                that must handle it, bypassing scoring for that column.
                Defaults to None (no explicit overrides).

        Returns:
            Tuple of `Assignment` objects, one per column (or column group)
            claimed by a cleaner.

        Example:
            >>> import pandas as pd
            >>> from dataclean.cleaners import EmailCleaner
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"id": ["1"]}))
            >>> resolver = Resolver(cleaners=())
            >>> assignments = resolver.resolve(
            ...     df=df, columns={"id"}, explicit_mapping={"id": EmailCleaner()}
            ... )
            >>> assignments[0].explicit
            True
        """
        explicit_mapping = explicit_mapping or {}
        unclaimed = set(columns)
        assignments: list[Assignment] = []

        for column, cleaner in explicit_mapping.items():
            if column not in unclaimed:
                continue
            assignments.append(
                Assignment(
                    cleaner=cleaner,
                    role_columns={PRIMARY: column},
                    confidence=1.0,
                    explicit=True,
                )
            )
            unclaimed.remove(column)

        # Group cleaners (not led by the primary role) go first even when all
        # their roles are optional, so they are not outranked by single-column
        # cleaners that have one required role.
        ordered_cleaners = sorted(
            self.cleaners,
            key=lambda cleaner: (
                cleaner.inputs.cols[0].key != PRIMARY,
                sum(col.required for col in cleaner.inputs.cols),
            ),
            reverse=True,
        )
        for cleaner in ordered_cleaners:
            cols = cleaner.inputs.cols
            # Any cleaner led by the primary role may claim every column it
            # matches; its other roles are context, resolved later by the
            # dependency resolver.
            if cols[0].key == PRIMARY:
                assignments.extend(
                    self._resolve_primary_cleaner(df, unclaimed, cleaner)
                )
                unclaimed -= {
                    assignment.role_columns[PRIMARY]
                    for assignment in assignments
                    if assignment.cleaner is cleaner
                }
                continue

            assignment = self._resolve_multi_role_cleaner(df, unclaimed, cleaner)
            if assignment is not None:
                assignments.append(assignment)
                unclaimed -= set(assignment.role_columns.values())

        return tuple(assignments)

    def _resolve_primary_cleaner(
        self, df: DataFrame, columns: set[str], cleaner: Cleaner
    ) -> tuple[Assignment, ...]:
        """Assign a single-input cleaner to every column it confidently matches.

        Unlike multi-column cleaners, a single-input cleaner is not limited to
        one match: it may be assigned to every remaining column whose score
        meets the acceptance threshold, since matching one column does not
        consume a role needed by another.

        Args:
            df: The dataframe whose columns are being resolved.
            columns: Candidate column names not yet claimed by another
                cleaner.
            cleaner: The single-input cleaner being matched against `columns`.

        Returns:
            Tuple of `Assignment` objects, one per column that scored at
            least 0.5 against `cleaner`.

        Example:
            >>> import pandas as pd
            >>> from dataclean.cleaners import EmailCleaner
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"email": ["a@b.com"]}))
            >>> found = Resolver(cleaners=())._resolve_primary_cleaner(
            ...     df=df, columns={"email"}, cleaner=EmailCleaner()
            ... )
            >>> [a.role_columns for a in found]
            [{'value': 'email'}]
        """
        assignments: list[Assignment] = []
        for column in sorted(columns):
            score = self._score(df, column, cleaner.inputs.cols[0], cleaner)
            if score >= 0.5:
                assignments.append(
                    Assignment(
                        cleaner=cleaner,
                        role_columns={PRIMARY: column},
                        confidence=score,
                    )
                )
        return tuple(assignments)

    def _resolve_multi_role_cleaner(
        self, df: DataFrame, columns: set[str], cleaner: Cleaner
    ) -> Assignment | None:
        """Assign a multi-input cleaner to its single best-matching set of columns.

        Each input role is matched greedily to the best-scoring column still
        available, and matched columns are removed from consideration so no
        column is claimed by two roles. A required role with no column
        scoring at least 0.5 fails the whole assignment; an optional role in
        that situation is simply left unfilled.

        Args:
            df: The dataframe whose columns are being resolved.
            columns: Candidate column names not yet claimed by another
                cleaner.
            cleaner: The multi-input cleaner being matched against `columns`.

        Returns:
            An `Assignment` with one column per matched role, or None if a
            required role could not be matched or no role was filled at all.

        Example:
            >>> import pandas as pd
            >>> from dataclean.cleaners import AddressCleaner
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"town": ["Leeds"]}))
            >>> found = Resolver(cleaners=())._resolve_multi_role_cleaner(
            ...     df=df, columns={"town"}, cleaner=AddressCleaner()
            ... )
            >>> found.role_columns
            {'town': 'town'}
        """
        role_columns: dict[str, str] = {}
        scores: list[float] = []
        available = set(columns)
        for col in cleaner.inputs.cols:
            if col.context_only:
                continue
            best_column, best_score = self._best_match(df, available, col, cleaner)
            if best_column is None or best_score < 0.5:
                if col.required:
                    return None
                continue
            role_columns[col.key] = best_column
            scores.append(best_score)
            available.remove(best_column)

        if not role_columns:
            return None
        return Assignment(
            cleaner=cleaner,
            role_columns=role_columns,
            confidence=sum(scores) / len(scores),
        )

    def _best_match(
        self, df: DataFrame, columns: set[str], role: ColumnRole, cleaner: Cleaner
    ) -> tuple[str | None, float]:
        """Find the highest-scoring column for a single input role.

        Args:
            df: The dataframe whose columns are being resolved.
            columns: Candidate column names to score against `role`.
            role: The input role (from `cleaner.inputs.cols`) to match.
            cleaner: The cleaner that declares `role`, used for scoring.

        Returns:
            A tuple of `(best_column, best_score)`. `best_column` is None (with
            score 0.0) if `columns` is empty or every candidate scored 0.0.

        Example:
            >>> import pandas as pd
            >>> from dataclean.cleaners import EmailCleaner
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"email": ["a@b.com"]}))
            >>> cleaner = EmailCleaner()
            >>> Resolver(cleaners=())._best_match(
            ...     df=df, columns={"email"}, role=cleaner.inputs.cols[0], cleaner=cleaner
            ... )
            ('email', 1.0)
        """
        best_column: str | None = None
        best_score = 0.0
        for column in sorted(columns):
            score = self._score(df, column, role, cleaner)
            if score > best_score:
                best_column, best_score = column, score
        return best_column, best_score

    def _score(
        self, df: DataFrame, column: str, role: ColumnRole, cleaner: Cleaner
    ) -> float:
        """Score how well a column matches a single input role.

        A role with an explicit `detector` cleaner defers to that detector's
        own `match_score`. A primary (`PRIMARY`) role defers to the owning
        cleaner's `match_score`. Any other role falls back to a name-hint
        match: 0.8 if the role's key or any of its `name_hints` is a whole word
        (or run of words) of the column name, otherwise 0.0.

        Args:
            df: The dataframe whose columns are being resolved.
            column: The candidate column name to score.
            role: The input role being matched.
            cleaner: The cleaner that declares `role`.

        Returns:
            A confidence score in the range 0.0-1.0. Returns 0.0 if scoring
            the cleaner raises `AttributeError`, `TypeError`, or `ValueError`.

        Example:
            >>> import pandas as pd
            >>> from dataclean.cleaners import EmailCleaner
            >>> from dataclean_pandas import PandasDataFrame
            >>> df = PandasDataFrame(df=pd.DataFrame({"email": ["a@b.com"]}))
            >>> cleaner = EmailCleaner()
            >>> Resolver(cleaners=())._score(
            ...     df=df, column="email", role=cleaner.inputs.cols[0], cleaner=cleaner
            ... )
            1.0
        """
        words = self.words_fn(column)
        try:
            if role.detector is not None:
                return role.detector.match_score(df, (column,), words)
            if role.key == PRIMARY:
                return cleaner.match_score(df, (column,), words)

        except (AttributeError, TypeError, ValueError) as error:
            log_trace(
                _logger, "Error scoring %s on %s: %s", cleaner.name, column, error
            )
            return 0.0

        hints = role.name_hints or (role.key,)
        return 0.8 if any(has_words(words, hint) for hint in hints) else 0.0
