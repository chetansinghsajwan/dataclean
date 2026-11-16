"""Data structures describing how cleaners are bound to dataframe columns."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from dataclean.cleaners import Cleaner
from dataclean.types import checked


@checked
@dataclass
class Assignment:
    """A cleaner assigned to raw input columns and resolved context outputs.

    Attributes:
        cleaner: The `Cleaner` instance bound to the input/context columns.
        role_columns: Mapping of the cleaner's input role keys (e.g.
            `PRIMARY`) to the raw dataframe column names that fill them.
        confidence: Match score (0.0-1.0) for this assignment, as produced by
            `Resolver`. A confidence of 1.0 indicates an explicit mapping.
        explicit: Whether the user mapped this column to the cleaner
            directly (as opposed to it being auto-detected).
        context_columns: Mapping of the cleaner's context role keys to the
            dataframe column names that supply them, as resolved by
            `DependencyResolver`. Empty until dependency resolution runs.

    Example:
        >>> from dataclean.cleaners import EmailCleaner
        >>> assignment = Assignment(
        ...     cleaner=EmailCleaner(),
        ...     role_columns={"value": "email"},
        ...     confidence=1.0,
        ... )
        >>> assignment.explicit
        False
    """

    cleaner: Cleaner
    role_columns: Mapping[str, str]
    confidence: float
    context_columns: Mapping[str, str] = field(default_factory=dict)
    explicit: bool = False


@checked
@dataclass
class ExecutionPlan:
    """Topologically sorted execution plan with independent execution waves.

    Attributes:
        waves: Ordered tuple of waves, where each wave is a tuple of
            `Assignment` objects that have no dependencies on one another and
            can be executed in any order (or concurrently) within that wave.

    Example:
        >>> from dataclean.cleaners import EmailCleaner
        >>> assignment = Assignment(
        ...     cleaner=EmailCleaner(),
        ...     role_columns={"value": "email"},
        ...     confidence=1.0,
        ... )
        >>> plan = ExecutionPlan(waves=((assignment,),))
        >>> len(plan.waves)
        1
    """

    waves: tuple[tuple[Assignment, ...], ...]
