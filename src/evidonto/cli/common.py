"""Shared CLI plumbing: the application context and error handling."""

from __future__ import annotations

import functools
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

import click

from evidonto.errors import EvidontoError
from evidonto.workspace import Workspace

F = TypeVar("F", bound=Callable[..., Any])


class AppContext:
    """Created once per invocation; opens the workspace lazily."""

    def __init__(self, project_dir: Path | None, verbosity: int = 0) -> None:
        self.project_dir = project_dir
        self.verbosity = verbosity
        self._workspace: Workspace | None = None

    @property
    def workspace(self) -> Workspace:
        if self._workspace is None:
            if self.project_dir is not None:
                self._workspace = Workspace.open(self.project_dir)
            else:
                self._workspace = Workspace.discover()
        return self._workspace

    def close(self) -> None:
        if self._workspace is not None:
            self._workspace.close()


pass_app = click.make_pass_decorator(AppContext)


def handle_errors(func: F) -> F:
    """Turn evidonto errors into clean CLI errors instead of tracebacks."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return func(*args, **kwargs)
        except EvidontoError as exc:
            raise click.ClickException(str(exc)) from exc
        except NotImplementedError as exc:
            raise click.ClickException(str(exc) or "not implemented yet") from exc

    return wrapper  # type: ignore[return-value]


def output_format_option(*choices: str, default: str = "table") -> Callable[[F], F]:
    return click.option(
        "--format",
        "fmt",
        type=click.Choice(list(choices)),
        default=default,
        show_default=True,
        help="Output format.",
    )
