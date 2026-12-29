"""Exception hierarchy for pipeline configuration and execution."""


class DatacleanError(Exception):
    """Base exception for dataclean errors.

    Example:
        >>> try:
        ...     raise CycleDetectedError("a -> b -> a")
        ... except DatacleanError as error:
        ...     print(error)
        a -> b -> a
    """

    pass


class PipelineConfigError(DatacleanError):
    """Raised when pipeline configuration is invalid.

    Example:
        >>> issubclass(PipelineConfigError, DatacleanError)
        True
    """

    pass


class DependencyResolutionError(PipelineConfigError):
    """Raised when dependency resolution fails (cycles, missing roles, ambiguity).

    Example:
        >>> issubclass(DependencyResolutionError, PipelineConfigError)
        True
    """

    pass


class CycleDetectedError(DependencyResolutionError):
    """Raised when a cycle is detected in the dependency graph.

    Example:
        >>> issubclass(CycleDetectedError, DependencyResolutionError)
        True
    """

    pass


class MissingRequiredRoleError(DependencyResolutionError):
    """Raised when a required context role cannot be matched.

    Example:
        >>> issubclass(MissingRequiredRoleError, DependencyResolutionError)
        True
    """

    pass


class AmbiguousRoleError(DependencyResolutionError):
    """Raised when a role has multiple equally valid producers and cannot be disambiguated.

    Example:
        >>> issubclass(AmbiguousRoleError, DependencyResolutionError)
        True
    """

    pass
