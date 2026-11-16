"""Presets: reusable, matchable bundles of cleaners for a dataframe's columns."""

from abc import ABC, abstractmethod

from dataclean.cleaners import Cleaner
from dataclean.types import checked


@checked
class Preset(ABC):
    """Abstract bundle of cleaners that can be scored against a dataframe's columns.

    Subclasses implement :meth:`match` to score how well this preset fits a
    given set of columns, and :meth:`get` to return the concrete cleaner
    assignment it proposes for those columns.

    Example:
        >>> from dataclean.cleaners import EmailCleaner
        >>> class EmailPreset(Preset):
        ...     def match(self, ctx):
        ...         return 1.0
        ...     def get(self):
        ...         return {"email": EmailCleaner()}
        >>> list(EmailPreset().get())
        ['email']
    """

    class MatchContext:
        """Information available to :meth:`Preset.match` when scoring a preset.

        Attributes:
            cols: Names of the columns being matched against.
        """

        cols: list[str]

    @abstractmethod
    def match(self, ctx: MatchContext) -> float:
        """Return a score for how well this preset fits ``ctx.cols``.

        Higher scores indicate a better fit; used to select among
        candidate presets.

        Example:
            >>> from dataclean.cleaners import EmailCleaner
            >>> class EmailPreset(Preset):
            ...     def match(self, ctx):
            ...         return 1.0 if "email" in ctx.cols else 0.0
            ...     def get(self):
            ...         return {"email": EmailCleaner()}
            >>> ctx = Preset.MatchContext()
            >>> ctx.cols = ["email"]
            >>> EmailPreset().match(ctx=ctx)
            1.0
        """
        pass

    @abstractmethod
    def get(self) -> dict[str, Cleaner]:
        """Return this preset's cleaner assignment, mapping column name to :class:`Cleaner`.

        Example:
            >>> from dataclean.cleaners import EmailCleaner
            >>> class EmailPreset(Preset):
            ...     def match(self, ctx):
            ...         return 1.0
            ...     def get(self):
            ...         return {"email": EmailCleaner()}
            >>> type(EmailPreset().get()["email"]).__name__
            'EmailCleaner'
        """
        pass
