"""Enum cleaner for mapping messy categorical values to canonical labels."""

import logging
import re
from collections.abc import Iterable, Mapping
from typing import Protocol, cast, override, runtime_checkable

from rapidfuzz import fuzz

from dataclean.dataframes.dataframe import Aggregators, DataFrame, DataType
from dataclean.types import checked
from dataclean.utils import (
    ends_with_words,
    has_words,
    log_trace,
    looks_like_id_name,
    starts_with_words,
)

from .cleaner import Cleaner

_logger = logging.getLogger(__name__)


@runtime_checkable
class EnumCleanerMatcher(Protocol):
    """Callable protocol for predicates that decide whether a value matches a case."""

    def __call__(self, v: str) -> bool:
        """Return True when the value belongs to the case this matcher stands for.

        Example:
            >>> matcher: EnumCleanerMatcher = lambda v: v.startswith("a")
            >>> matcher(v="apple")
            True
        """
        ...


@checked
class EnumCleaner(Cleaner):
    """Maps messy categorical string values to canonical enum-like labels.

    Each canonical output value ("case") is associated with one or more
    matchers (exact, regex, fuzzy, or a combination). Cleaning a row tries
    each case's matcher in turn and returns the name of the first case whose
    matcher accepts the value, or None if no case matches.

    ``match_score`` additionally supports fast column-name heuristics
    (matching prefixes/suffixes/words) before falling back to a
    data-sampling pass that checks what fraction of a column's distinct
    values are matched by any configured case.

    Example:
        >>> cleaner = EnumCleaner(cases={"M": ["m", "male"], "F": ["f", "female"]})
        >>> cleaner.clean_row(v="male")
        'M'
        >>> cleaner.clean_row(v="other") is None
        True
    """

    # Share of sampled values that must match a case before value-only
    # detection (no name hit) claims a column. Below it the score is zero, so
    # a few stray gender-like tokens do not pull in an unrelated column.
    _MIN_VALUE_RATIO = 0.7

    @checked
    class CombinedMatcher:
        """Matcher that accepts a value if any of its sub-matchers accept it.

        Attributes:
            matchers: The sub-matchers to try, in order.

        Example:
            >>> matcher = EnumCleaner.CombinedMatcher(
            ...     matchers=[
            ...         EnumCleaner.ExactMatcher(variants=["yes"]),
            ...         EnumCleaner.RegexMatcher(pattern=r"y(es)?"),
            ...     ]
            ... )
            >>> matcher(v="y")
            True
        """

        matchers: list[EnumCleanerMatcher]

        def __init__(self, matchers: Iterable[EnumCleanerMatcher]):
            self.matchers = list(matchers)

        def __call__(self, v: str) -> bool:
            """Return True if any sub-matcher accepts ``v``.

            Example:
                >>> matcher = EnumCleaner.CombinedMatcher(
                ...     matchers=[EnumCleaner.ExactMatcher(variants=["a"])]
                ... )
                >>> matcher(v="b")
                False
            """
            return any(matcher(v) for matcher in self.matchers)

    @checked
    class ExactMatcher:
        """Matcher that accepts a value if it exactly equals one of a set of variants.

        Attributes:
            variants: The accepted literal values.
            case_sensitive: Whether comparison is case-sensitive.

        Example:
            >>> matcher = EnumCleaner.ExactMatcher(variants=["Yes"], case_sensitive=False)
            >>> matcher(v="YES")
            True
        """

        variants: frozenset[str]
        case_sensitive: bool

        def __init__(self, variants: Iterable[str], case_sensitive: bool = True):
            """Build the matcher from a set of accepted literal variants.

            Args:
                variants: The accepted literal values.
                case_sensitive: If False, both ``variants`` and matched
                    values are lowercased before comparison.
            """
            self.variants = (
                frozenset(variants)
                if case_sensitive
                else frozenset(v.lower() for v in variants)
            )
            self.case_sensitive = case_sensitive

        def __call__(self, v: str) -> bool:
            """Return True if ``v`` exactly equals one of ``variants``.

            Example:
                >>> EnumCleaner.ExactMatcher(variants=["Yes"])(v="yes")
                False
            """
            if not self.case_sensitive:
                v = v.lower()

            return v in self.variants

    @checked
    class RegexMatcher:
        """Matcher that accepts a value if it fully matches a regex pattern.

        Attributes:
            pattern: The compiled pattern the value must fully match.
            case_sensitive: Whether the match is case-sensitive.

        Example:
            >>> matcher = EnumCleaner.RegexMatcher(pattern=r"y(es)?")
            >>> matcher(v="YES")
            True
            >>> matcher(v="yesterday")
            False
        """

        pattern: re.Pattern
        case_sensitive: bool

        def __init__(self, pattern: str | re.Pattern, case_sensitive: bool = True):
            """Build the matcher from a pattern string or a precompiled pattern.

            Args:
                pattern: A regex string (compiled here with
                    ``re.IGNORECASE`` unless the pattern is already a
                    compiled ``re.Pattern``, in which case it is used as-is)
                    or a precompiled ``re.Pattern``.
                case_sensitive: Whether matched values are lowercased before
                    comparison. Note this is independent of any
                    ``re.IGNORECASE`` flag already baked into a precompiled
                    pattern.
            """
            self.pattern = (
                re.compile(pattern, re.IGNORECASE if isinstance(pattern, str) else 0)
                if isinstance(pattern, str)
                else pattern
            )
            self.case_sensitive = case_sensitive

        def __call__(self, v: str) -> bool:
            """Return True if ``v`` fully matches ``pattern``.

            Example:
                >>> EnumCleaner.RegexMatcher(pattern="[0-9]+")(v="123")
                True
            """
            if not self.case_sensitive:
                v = v.lower()

            return bool(self.pattern.fullmatch(v))

    @checked
    class FuzzyMatcher:
        """Matcher that accepts a value if it is fuzzy-similar to a set of variants.

        Similarity is computed with ``rapidfuzz.fuzz.ratio``, which scores
        0-100.

        Attributes:
            variants: The reference values to compare against.
            threshold: Minimum similarity ratio, on a 0.0-1.0 scale, required
                to accept a value.
            case_sensitive: Whether comparison is case-sensitive.

        Example:
            >>> matcher = EnumCleaner.FuzzyMatcher(variants=["female"], threshold=0.8)
            >>> matcher(v="femael")
            True
            >>> matcher(v="other")
            False
        """

        variants: frozenset[str]
        threshold: float
        case_sensitive: bool

        def __init__(
            self,
            variants: Iterable[str],
            threshold: float = 0.9,
            case_sensitive: bool = True,
        ):
            """Build the matcher from reference variants and a similarity threshold.

            Args:
                variants: The reference values to compare against.
                threshold: Minimum similarity ratio (0.0-1.0) required to
                    accept a value.
                case_sensitive: If False, both ``variants`` and matched
                    values are lowercased before comparison.

            Raises:
                ValueError: If ``threshold`` is not between 0.0 and 1.0.
            """
            if threshold < 0.0 or threshold > 1.0:
                raise ValueError("threshold must be between 0.0 and 1.0")

            self.variants = (
                frozenset(variants)
                if case_sensitive
                else frozenset(v.lower() for v in variants)
            )
            self.threshold = threshold
            self.case_sensitive = case_sensitive

        def __call__(self, v: str) -> bool:
            """Return True if ``v`` is similar enough to any variant.

            Example:
                >>> EnumCleaner.FuzzyMatcher(variants=["abcd"], threshold=0.7)(v="abce")
                True
            """
            if not self.case_sensitive:
                v = v.lower()

            return any(
                fuzz.ratio(v, variant) >= self.threshold * 100
                for variant in self.variants
            )

    CaseKey = str | bool | int | float

    _cases: dict[CaseKey, EnumCleanerMatcher]
    _cleaner_matching_prefixes: frozenset[str]
    _cleaner_matching_suffixes: frozenset[str]
    _cleaner_matching_words: frozenset[str]

    def __init__(
        self,
        cases: Iterable[str]
        | Mapping[CaseKey, str | Iterable[str] | EnumCleanerMatcher],
        cleaner_matching_prefixes: Iterable[str] = (),
        cleaner_matching_suffixes: Iterable[str] = (),
        cleaner_matching_words: Iterable[str] = (),
        tags: tuple[str, ...] = (),
    ):
        """Build the cleaner from a set of canonical cases and their matchers.

        Args:
            cases: Either an iterable of canonical string values (each
                matched exactly against itself), or a mapping from a
                canonical case key to a matcher spec: a single string
                (exact match), an iterable of strings (exact match against
                any of them), or an ``EnumCleanerMatcher`` callable.
            cleaner_matching_prefixes: Column-name prefixes that, if matched,
                make ``match_score`` return the maximum score immediately.
            cleaner_matching_suffixes: Column-name suffixes that, if matched,
                make ``match_score`` return the maximum score immediately.
            cleaner_matching_words: Substrings that, if found anywhere in
                the column name, make ``match_score`` return the maximum
                score immediately.
            tags: Tags identifying this cleaner instance, passed through to
                the base ``Cleaner``.

        Example:
            >>> list(EnumCleaner(cases=["a", "b"]).cases)
            ['a', 'b']
            >>> cleaner = EnumCleaner(
            ...     cases={True: ["yes", "y"], False: ["no", "n"]},
            ...     cleaner_matching_prefixes=["is"],
            ... )
            >>> sorted(cleaner.cleaner_matching_prefixes)
            ['is']
        """
        _logger.info("Compiling cases...")
        self._cases = self._compile_cases(cases)

        self._cleaner_matching_prefixes = frozenset(cleaner_matching_prefixes)
        self._cleaner_matching_suffixes = frozenset(cleaner_matching_suffixes)
        self._cleaner_matching_words = frozenset(cleaner_matching_words)

        super().__init__(tags=tags)

    @property
    def cases(self) -> dict[CaseKey, EnumCleanerMatcher]:
        """Return the compiled mapping of canonical case key to matcher.

        Example:
            >>> list(EnumCleaner(cases={"M": "m", "F": "f"}).cases)
            ['M', 'F']
        """
        return self._cases

    @property
    def cleaner_matching_prefixes(self) -> frozenset[str]:
        """Return the column-name prefixes that force a max match score.

        Example:
            >>> cleaner = EnumCleaner(cases=["a"], cleaner_matching_prefixes=["is"])
            >>> sorted(cleaner.cleaner_matching_prefixes)
            ['is']
        """
        return self._cleaner_matching_prefixes

    @property
    def cleaner_matching_suffixes(self) -> frozenset[str]:
        """Return the column-name suffixes that force a max match score.

        Example:
            >>> cleaner = EnumCleaner(cases=["a"], cleaner_matching_suffixes=["flag"])
            >>> sorted(cleaner.cleaner_matching_suffixes)
            ['flag']
        """
        return self._cleaner_matching_suffixes

    @property
    def cleaner_matching_words(self) -> frozenset[str]:
        """Return the column-name words that force a max match score.

        Example:
            >>> cleaner = EnumCleaner(cases=["a"], cleaner_matching_words=["gender"])
            >>> sorted(cleaner.cleaner_matching_words)
            ['gender']
        """
        return self._cleaner_matching_words

    @staticmethod
    def _compile_cases(
        cases: Iterable[str]
        | Mapping[CaseKey, str | Iterable[str] | EnumCleanerMatcher],
    ) -> dict[CaseKey, EnumCleanerMatcher]:
        """Normalize the ``cases`` constructor argument into matcher callables.

        Args:
            cases: Either an iterable of canonical values (each becomes an
                ``ExactMatcher`` matching itself), or a mapping from a
                canonical case key to a matcher spec (string, iterable of
                strings, or an ``EnumCleanerMatcher`` callable).

        Returns:
            A mapping from canonical case key to a callable matcher.

        Raises:
            TypeError: If a mapping value is not a string, an iterable of
                strings, or a callable matcher.

        Example:
            >>> compiled = EnumCleaner._compile_cases(cases={"M": ["m", "male"]})
            >>> compiled["M"](v="male")
            True
        """
        Matcher = EnumCleanerMatcher
        compiled_cases: dict[EnumCleaner.CaseKey, Matcher] = {}

        if isinstance(cases, Mapping):
            cases = cast(Mapping[EnumCleaner.CaseKey, Matcher], cases)

            matcher: Matcher
            for case, matcher in cases.items():
                if isinstance(matcher, str):
                    matcher = EnumCleaner.ExactMatcher(variants=[matcher])

                elif isinstance(matcher, Iterable):
                    matcher = EnumCleaner.ExactMatcher(
                        variants=cast(Iterable[str], matcher)
                    )
                elif callable(matcher):
                    matcher = cast(Matcher, matcher)
                else:
                    raise TypeError(f"Invalid matcher type: {type(matcher)}")

                compiled_cases[case] = matcher

            return compiled_cases

        for item in cases:
            compiled_cases[item] = EnumCleaner.ExactMatcher(variants={item})

        return compiled_cases

    @override
    def clean_row(self, v: str) -> CaseKey | None:  # type: ignore
        """Return the canonical case key whose matcher accepts ``v``.

        Cases are tried in insertion order; the first matcher that accepts
        ``v`` wins.

        Args:
            v: The raw value to classify.

        Returns:
            The canonical case key of the first matching case, or None if
            no case matches.

        Example:
            >>> cleaner = EnumCleaner(cases={1: ["one", "uno"], 2: "two"})
            >>> cleaner.clean_row(v="uno")
            1
            >>> cleaner.clean_row(v="three") is None
            True
        """

        assert len(v.strip()) > 0, "v must be a non-empty string"
        assert v.strip() == v, "v must not contain leading or trailing whitespace"

        for name, matcher in self._cases.items():
            if matcher(v):
                return name

        return None

    @override
    def match_score(
        self, df: DataFrame, cols: tuple[str, ...], words: tuple[str, ...]
    ) -> float:
        """Score confidence that this cleaner's cases apply to ``cols[0]``.

        Numeric columns are usually IDs or codes rather than enumerated
        labels, so for them the column name is ignored and *every* sampled
        value must be accepted by a case (otherwise cleaning would turn real
        values into null or map them to the wrong label).

        For other columns, first checks the fast column-name heuristics
        (``cleaner_matching_prefixes``/``suffixes``/``words``), returning
        the maximum score immediately on any hit. Otherwise, samples up to
        the 100 most frequent distinct non-null values of the column and
        returns the fraction of their occurrences that are accepted by some
        configured case matcher.

        Args:
            df: The dataframe to sample values from.
            cols: A single-element tuple naming the candidate column.
            words: The lowercase words of the column name, split with the same aliases for every cleaner.

        Returns:
            A confidence score between 0.0 and 1.0.
        """

        assert len(cols) == 1, "cols must be a tuple of length 1"

        # Decision: an id column, such as "contacttypeid_3" holding only 1s, is
        # never a flag or a label, so it is left alone unless the cleaner's own
        # name hints say otherwise.
        if looks_like_id_name(words) and not self._matches_name(words):
            return Cleaner.MIN_SCORE

        if dict(df.cols()).get(cols[0]) in (
            DataType.INT,
            DataType.LONG,
            DataType.FLOAT,
            DataType.DOUBLE,
        ):
            ratio = self._value_match_ratio(df, cols[0])
            return ratio if ratio == Cleaner.MAX_SCORE else Cleaner.MIN_SCORE

        if self._matches_name(words):
            return Cleaner.MAX_SCORE

        # Decision: without a name hit, digit-only values such as "1" and "2"
        # say little (they are usually ids or codes). A column that is all
        # digits needs every value accepted.
        ratio, digit_ratio, all_digits = self._value_match_stats(df, cols[0])
        if all_digits:
            return ratio if ratio == Cleaner.MAX_SCORE else Cleaner.MIN_SCORE
        # Decision: a mix of digits and other values is judged on all its
        # matches, as long as some non-digit value matches too ("1", "0",
        # "yes"), so a flag column is found. Digits that are the only matches
        # are not enough.
        if ratio == digit_ratio:
            ratio = 0.0
        return ratio if ratio >= self._MIN_VALUE_RATIO else Cleaner.MIN_SCORE

    def _matches_name(self, words: tuple[str, ...]) -> bool:
        """Return whether the column name words hit a configured prefix, suffix or word."""

        logger = _logger.getChild("match_score")

        log_trace(logger, "words: %s", words)

        log_trace(
            logger, "cleaner_matching_prefixes: %s", self._cleaner_matching_prefixes
        )
        log_trace(
            logger, "cleaner_matching_suffixes: %s", self._cleaner_matching_suffixes
        )
        log_trace(logger, "cleaner_matching_words: %s", self._cleaner_matching_words)

        for prefix in self._cleaner_matching_prefixes:
            if starts_with_words(words, prefix):
                log_trace(logger, "Matched prefix: %s", prefix)
                return True

        for suffix in self._cleaner_matching_suffixes:
            if ends_with_words(words, suffix):
                log_trace(logger, "Matched suffix: %s", suffix)
                return True

        for word in self._cleaner_matching_words:
            if has_words(words, word):
                log_trace(logger, "Matched word: %s", word)
                return True

        return False

    def _value_match_ratio(self, df: DataFrame, column: str) -> float:
        """Return the fraction of the column's sampled values accepted by a case."""

        return self._value_match_stats(df, column)[0]

    def _value_match_stats(
        self, df: DataFrame, column: str
    ) -> tuple[float, float, bool]:
        """Return how much of the column's sampled values the cases accept.

        Samples up to the 100 most frequent distinct non-null values and
        weights each by its number of occurrences. Returns the accepted
        fraction, the part of it made of digit-only values, and whether every
        sampled value is digit-only.
        """

        logger = _logger.getChild("match_score")
        log_trace(logger, "Matching with values...")

        rows = (
            df.select(column)
            .strip()
            .nullif()
            .filter_null()
            .group_by([column])
            .agg(Aggregators.count)
            .order_by(column, desc=True)
            .limit(100)
            .collect()
        )

        total_count = 0
        match_count = 0
        digit_match_count = 0
        all_digits = True

        rows_len = len(rows)
        rows_len_width = len(str(rows_len))

        for i, (v_in, count_in) in enumerate(rows, start=1):
            log_trace(
                logger,
                "[%0*d/%d] Checking %s (%s)",
                rows_len_width,
                i,
                rows_len,
                v_in,
                count_in,
            )

            assert count_in is not None, "count must be a parseable int"
            count = int(cast("int | float | str", count_in))

            v = str(v_in)

            total_count += count

            is_digits = v.isdigit()
            all_digits = all_digits and is_digits

            for _, matcher in self._cases.items():
                if matcher(v):
                    match_count += count
                    if is_digits:
                        digit_match_count += count
                    break

        if total_count == 0:
            return 0.0, 0.0, False

        return (
            match_count / total_count,
            digit_match_count / total_count,
            all_digits,
        )
