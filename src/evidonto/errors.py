"""Exception hierarchy.

Every error raised on purpose by evidonto derives from :class:`EvidontoError`, so the CLI can
turn it into a readable message instead of a traceback.
"""

from __future__ import annotations


class EvidontoError(Exception):
    """Base class for all errors raised by evidonto."""


class ConfigError(EvidontoError):
    """The project configuration is missing or cannot be read."""


class WorkspaceNotFoundError(EvidontoError):
    """No ``evidonto.toml`` was found in the given folder or any of its parents."""

    def __init__(self, start: str) -> None:
        super().__init__(
            f"no evidonto project found in {start} or its parents "
            "(run `evidonto init` to create one)"
        )
        self.start = start


class MissingDependencyError(EvidontoError):
    """An optional dependency is needed for the requested feature."""

    def __init__(self, package: str, extra: str | None = None) -> None:
        hint = f"pip install 'evidonto[{extra}]'" if extra else f"pip install {package}"
        super().__init__(f"this feature needs the optional package {package!r}: {hint}")
        self.package = package
        self.extra = extra


class UnsupportedSourceError(EvidontoError):
    """No parser is registered for the file type."""


class ParseError(EvidontoError):
    """A source file could not be parsed."""


class StoreError(EvidontoError):
    """The workspace database could not complete an operation."""


class NotFoundError(StoreError):
    """A record with the given identifier does not exist."""

    def __init__(self, what: str, identifier: str) -> None:
        super().__init__(f"{what} not found: {identifier}")
        self.what = what
        self.identifier = identifier


class LLMError(EvidontoError):
    """The language model endpoint failed or returned an unusable response."""


class StructuredOutputError(LLMError):
    """The model output could not be parsed into the expected structure."""

    def __init__(self, message: str, raw: str | None = None) -> None:
        super().__init__(message)
        self.raw = raw


class UnsupportedRulePattern(EvidontoError):
    """A rule cannot be compiled into SHACL by any registered pattern."""

    def __init__(self, rule_id: str, reason: str) -> None:
        super().__init__(f"{rule_id}: {reason}")
        self.rule_id = rule_id
        self.reason = reason


class FixtureNotSupported(EvidontoError):
    """No test fixture generator exists for a rule."""


class BuildNotFoundError(EvidontoError):
    """The build artifacts are missing; ``evidonto build`` has not run yet."""
