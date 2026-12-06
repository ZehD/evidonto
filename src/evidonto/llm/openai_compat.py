"""Client for OpenAI-compatible chat completion endpoints.

Ollama, vLLM, llama.cpp's server and most hosted open-weight providers expose
``POST /v1/chat/completions`` with the same request shape, so one client covers all of them.
Structured output is requested with ``response_format`` and a JSON Schema; servers that ignore
it still return text that the structured parser can usually recover.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Any

import httpx

from evidonto._version import __version__
from evidonto.errors import LLMError
from evidonto.llm.base import ChatMessage, Completion, Usage
from evidonto.log import get_logger

log = get_logger(__name__)

DEFAULT_OLLAMA_URL = "http://localhost:11434/v1"


class OpenAICompatibleProvider:
    name = "openai"

    def __init__(
        self,
        *,
        model: str,
        base_url: str,
        api_key: str | None = None,
        timeout: float = 120.0,
        temperature: float = 0.0,
        extra_headers: dict[str, str] | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.temperature = temperature
        self._headers = {"User-Agent": f"evidonto/{__version__}", **(extra_headers or {})}
        if api_key:
            self._headers["Authorization"] = f"Bearer {api_key}"
        self._client = client or httpx.Client(timeout=timeout)

    def _url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"

    def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        json_schema: dict[str, Any] | None = None,
        schema_name: str = "response",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> Completion:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [m.to_dict() for m in messages],
            "temperature": self.temperature if temperature is None else temperature,
            "stream": False,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        if json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "schema": json_schema, "strict": False},
            }
        log.debug(
            "POST %s model=%s messages=%d", self._url("chat/completions"), self.model, len(messages)
        )
        started = time.perf_counter()
        try:
            response = self._client.post(
                self._url("chat/completions"), json=payload, headers=self._headers
            )
        except httpx.HTTPError as exc:
            raise LLMError(f"{self.name}: request to {self.base_url} failed: {exc}") from exc
        latency = time.perf_counter() - started
        if response.status_code >= 400:
            raise LLMError(
                f"{self.name}: HTTP {response.status_code} from {self.base_url}: {response.text[:300]}"
            )
        try:
            data = response.json()
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
        except (ValueError, KeyError, IndexError) as exc:
            raise LLMError(f"{self.name}: unexpected response: {response.text[:300]}") from exc
        usage_data = data.get("usage") or {}
        usage = Usage(
            prompt_tokens=int(usage_data.get("prompt_tokens") or 0),
            completion_tokens=int(usage_data.get("completion_tokens") or 0),
        )
        log.debug("completion in %.1fs, %d tokens", latency, usage.total_tokens)
        return Completion(
            text=text,
            model=data.get("model", self.model),
            usage=usage,
            finish_reason=choice.get("finish_reason"),
            latency_s=latency,
            raw=data,
        )

    def list_models(self) -> list[str]:
        try:
            response = self._client.get(self._url("models"), headers=self._headers)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(f"{self.name}: cannot list models at {self.base_url}: {exc}") from exc
        return sorted(item["id"] for item in response.json().get("data", []))

    def close(self) -> None:
        self._client.close()

    def __repr__(self) -> str:
        return f"{type(self).__name__}(model={self.model!r}, base_url={self.base_url!r})"


class OllamaProvider(OpenAICompatibleProvider):
    """Ollama through its OpenAI-compatible API (``ollama serve``)."""

    name = "ollama"

    def __init__(self, *, model: str, base_url: str = DEFAULT_OLLAMA_URL, **kwargs: Any) -> None:
        super().__init__(model=model, base_url=base_url, **kwargs)
