"""Record and replay model responses.

A cassette is a JSON Lines file. Each line holds the hash of a request (messages, schema and
model) and the completion that was returned for it. Recording a run once and replaying it
makes proposal runs reproducible in tests and in CI, where no model is available.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from evidonto.errors import LLMError
from evidonto.llm.base import ChatMessage, Completion, LLMProvider, Usage


def request_key(
    messages: Sequence[ChatMessage], json_schema: dict[str, Any] | None, model: str
) -> str:
    payload = {
        "model": model,
        "messages": [m.to_dict() for m in messages],
        "schema": json_schema,
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def load_cassette(path: Path) -> dict[str, dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return entries
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                entry = json.loads(line)
                entries[entry["key"]] = entry
    return entries


class ReplayProvider:
    name = "replay"

    def __init__(self, cassette: Path, *, model: str = "replay", strict: bool = True) -> None:
        self.cassette = cassette
        self.model = model
        self.strict = strict
        self._entries = load_cassette(cassette)

    def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        json_schema: dict[str, Any] | None = None,
        schema_name: str = "response",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> Completion:
        key = request_key(messages, json_schema, self.model)
        entry = self._entries.get(key)
        if entry is None:
            if self.strict:
                raise LLMError(
                    f"replay: no recorded completion for request {key[:12]} in {self.cassette}"
                )
            return Completion(text="{}", model=self.model)
        usage = entry.get("usage") or {}
        return Completion(
            text=entry["text"],
            model=entry.get("model", self.model),
            usage=Usage(usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)),
            finish_reason=entry.get("finish_reason"),
        )


class RecordingProvider:
    """Wrap a provider and append every completion to a cassette."""

    def __init__(self, inner: LLMProvider, cassette: Path) -> None:
        self.inner = inner
        self.cassette = cassette
        self.name = f"record:{inner.name}"

    @property
    def model(self) -> str:
        return self.inner.model

    def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        json_schema: dict[str, Any] | None = None,
        schema_name: str = "response",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> Completion:
        completion = self.inner.complete(
            messages,
            json_schema=json_schema,
            schema_name=schema_name,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        entry = {
            # Keyed with the replay model name so a recorded run replays as-is.
            "key": request_key(messages, json_schema, "replay"),
            "model": completion.model,
            "text": completion.text,
            "finish_reason": completion.finish_reason,
            "usage": completion.usage.to_dict(),
        }
        self.cassette.parent.mkdir(parents=True, exist_ok=True)
        with self.cassette.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return completion
