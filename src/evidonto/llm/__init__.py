"""Language model providers."""

from __future__ import annotations

from pathlib import Path

from evidonto.config import LLMSettings
from evidonto.errors import ConfigError
from evidonto.llm.base import ChatMessage, Completion, LLMProvider, Usage
from evidonto.llm.openai_compat import OllamaProvider, OpenAICompatibleProvider
from evidonto.llm.replay import RecordingProvider, ReplayProvider

__all__ = [
    "ChatMessage",
    "Completion",
    "LLMProvider",
    "OllamaProvider",
    "OpenAICompatibleProvider",
    "RecordingProvider",
    "ReplayProvider",
    "Usage",
    "create_provider",
]

OPENAI_COMPATIBLE = {"openai", "openai-compatible", "vllm", "llamacpp", "llama.cpp", "lmstudio"}


def create_provider(settings: LLMSettings, *, root: Path | None = None) -> LLMProvider:
    """Build the provider described by the ``[llm]`` settings.

    ``heuristic`` is not an LLM provider; the proposal pipeline handles it before calling this.
    """
    name = settings.provider.strip().lower()
    root = root or Path.cwd()
    provider: LLMProvider
    if name == "ollama":
        provider = OllamaProvider(
            model=settings.model,
            base_url=settings.base_url,
            api_key=settings.api_key,
            timeout=settings.timeout,
            temperature=settings.temperature,
        )
    elif name in OPENAI_COMPATIBLE:
        provider = OpenAICompatibleProvider(
            model=settings.model,
            base_url=settings.base_url,
            api_key=settings.api_key,
            timeout=settings.timeout,
            temperature=settings.temperature,
        )
    elif name == "replay":
        if not settings.cassette:
            raise ConfigError("[llm] provider 'replay' needs a cassette file")
        return ReplayProvider(root / settings.cassette)
    else:
        raise ConfigError(f"unknown LLM provider {settings.provider!r}")
    if settings.record:
        if not settings.cassette:
            raise ConfigError("[llm] record = true needs a cassette file")
        return RecordingProvider(provider, root / settings.cassette)
    return provider
