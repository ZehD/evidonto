"""HTML rendering with Jinja2 templates shipped in the package."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from jinja2 import Environment, PackageLoader, select_autoescape

from evidonto._version import __version__
from evidonto.models import utcnow


@lru_cache(maxsize=1)
def environment() -> Environment:
    env = Environment(
        loader=PackageLoader("evidonto.report", "templates"),
        autoescape=select_autoescape(["html", "j2"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.globals["evidonto_version"] = __version__
    return env


def render(template: str, **context: Any) -> str:
    context.setdefault("generated_at", utcnow().strftime("%Y-%m-%d %H:%M UTC"))
    return environment().get_template(template).render(**context)
