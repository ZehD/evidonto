"""Recover JSON from model output and validate it against a schema.

Small open-weight models do not always respect ``response_format``: they wrap JSON in code
fences, add a sentence before it, or emit a ``<think>`` block first. The extractor handles
those cases before giving up.
"""

from __future__ import annotations

import json
import re
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from evidonto.errors import StructuredOutputError

T = TypeVar("T", bound=BaseModel)

_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)
_FENCE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.S)


def extract_json(text: str) -> Any:
    """Return the first JSON object (or array) found in ``text``."""
    cleaned = _THINK.sub("", text).strip()
    fence = _FENCE.search(cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    candidate = _first_balanced(cleaned)
    if candidate is None:
        raise StructuredOutputError("no JSON object found in model output", raw=text)
    try:
        return json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise StructuredOutputError(f"invalid JSON in model output: {exc}", raw=text) from exc


def _first_balanced(text: str) -> str | None:
    start = -1
    for i, ch in enumerate(text):
        if ch in "{[":
            start = i
            break
    if start < 0:
        return None
    opening = text[start]
    closing = "}" if opening == "{" else "]"
    depth = 0
    in_string = False
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == opening:
            depth += 1
        elif ch == closing:
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None


def parse_model(text: str, model: type[T]) -> T:
    """Parse ``text`` into ``model``; raise :class:`StructuredOutputError` on failure."""
    data = extract_json(text)
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise StructuredOutputError(
            f"model output does not match {model.__name__}: {exc.error_count()} error(s)", raw=text
        ) from exc
