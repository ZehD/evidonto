"""Terminal output helpers: aligned tables, status lines and JSON."""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from typing import Any

import click

from evidonto.textutil import truncate

STATUS_COLORS = {
    "pending": "yellow",
    "accepted": "green",
    "rejected": "red",
    "ok": "green",
    "fail": "red",
    "skipped": "yellow",
    "not run": "yellow",
}


def table(rows: Iterable[Sequence[Any]], headers: Sequence[str], *, max_width: int = 60) -> str:
    """Format rows as a plain aligned table (no borders)."""
    data = [[_cell(cell, max_width) for cell in row] for row in rows]
    widths = [len(h) for h in headers]
    for row in data:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], visible_len(cell))
    lines = ["  ".join(h.upper().ljust(widths[i]) for i, h in enumerate(headers)).rstrip()]
    for row in data:
        lines.append("  ".join(_pad(cell, widths[i]) for i, cell in enumerate(row)).rstrip())
    return "\n".join(lines)


def visible_len(text: str) -> int:
    """Length of ``text`` as shown in the terminal (ANSI styles do not count)."""
    return len(click.unstyle(text))


def _cell(value: Any, max_width: int) -> str:
    text = str(value) if value is not None else ""
    # styled cells are short status words: truncating them would cut the escape codes
    return text if text != click.unstyle(text) else truncate(text, max_width)


def _pad(cell: str, width: int) -> str:
    return cell + " " * (width - visible_len(cell))


def echo_table(
    rows: Iterable[Sequence[Any]], headers: Sequence[str], *, empty: str = "Nothing to show."
) -> None:
    rows = list(rows)
    if not rows:
        click.echo(empty)
        return
    click.echo(table(rows, headers))


def status(text: str) -> str:
    color = STATUS_COLORS.get(text)
    return click.style(text, fg=color) if color else text


def success(message: str) -> None:
    click.echo(click.style("✓ ", fg="green") + message)


def warn(message: str) -> None:
    click.echo(click.style("! ", fg="yellow") + message, err=True)


def error(message: str) -> None:
    click.echo(click.style("✗ ", fg="red") + message, err=True)


def heading(text: str) -> None:
    click.echo(click.style(text, bold=True))


def echo_json(data: Any) -> None:
    click.echo(json.dumps(data, indent=2, ensure_ascii=False, default=str))


def plural(n: int, word: str, plural_form: str | None = None) -> str:
    """``plural(2, "class")`` -> ``"2 classes"``; regular English endings only."""
    if n == 1:
        return f"{n} {word}"
    if plural_form is None:
        if word.endswith(("s", "x", "ch", "sh")):
            plural_form = word + "es"
        elif word.endswith("y") and word[-2:-1] not in ("a", "e", "i", "o", "u"):
            plural_form = word[:-1] + "ies"
        else:
            plural_form = word + "s"
    return f"{n} {plural_form}"
