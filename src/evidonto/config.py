"""Project configuration (``evidonto.toml``).

The file is optional apart from the ``[project]`` table: every other section falls back to the
defaults below. A few settings can be overridden from the environment, which is handy in CI
and when switching models::

    EVIDONTO_LLM_PROVIDER=ollama EVIDONTO_LLM_MODEL=qwen3:14b evidonto propose
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from evidonto.errors import ConfigError

CONFIG_FILE = "evidonto.toml"

ENV_PREFIX = "EVIDONTO_"


@dataclass
class ProjectSettings:
    name: str = "untitled"
    base_iri: str = "https://example.org/ontology#"
    prefix: str = "ex"
    language: str = "en"
    version: str = "0.1.0"


@dataclass
class SourceSettings:
    paths: list[str] = field(default_factory=lambda: ["sources"])
    include: list[str] = field(
        default_factory=lambda: [
            "*.md",
            "*.markdown",
            "*.txt",
            "*.html",
            "*.htm",
            "*.vtt",
            "*.srt",
            "*.pdf",
            "*.docx",
        ]
    )
    exclude: list[str] = field(default_factory=list)


@dataclass
class ChunkingSettings:
    max_tokens: int = 350
    overlap_tokens: int = 0
    respect_sections: bool = True


@dataclass
class LLMSettings:
    #: ``heuristic`` (offline baseline), ``ollama``, ``openai`` (any OpenAI-compatible
    #: endpoint, such as vLLM or llama.cpp) or ``replay`` (recorded responses).
    provider: str = "heuristic"
    model: str = "qwen3:8b"
    base_url: str = "http://localhost:11434/v1"
    api_key_env: str = "EVIDONTO_API_KEY"
    temperature: float = 0.0
    timeout: float = 120.0
    max_output_tokens: int | None = None
    cassette: str | None = None
    record: bool = False

    @property
    def api_key(self) -> str | None:
        return os.environ.get(self.api_key_env) if self.api_key_env else None


@dataclass
class BuildSettings:
    output_dir: str = "build"
    ontology_file: str = "ontology.ttl"
    shapes_file: str = "shapes.ttl"
    provenance_file: str = "provenance.ttl"
    include_pending: bool = False


@dataclass
class ValidationSettings:
    #: Inference must stay off for closed-world validation; see docs/architecture.md.
    inference: str = "none"
    meta_shacl: bool = True
    results_file: str = "rule-tests.json"


@dataclass
class RedactionSettings:
    enabled: bool = False
    kinds: list[str] = field(default_factory=lambda: ["email", "phone", "card"])


@dataclass
class Settings:
    project: ProjectSettings = field(default_factory=ProjectSettings)
    sources: SourceSettings = field(default_factory=SourceSettings)
    chunking: ChunkingSettings = field(default_factory=ChunkingSettings)
    llm: LLMSettings = field(default_factory=LLMSettings)
    build: BuildSettings = field(default_factory=BuildSettings)
    validation: ValidationSettings = field(default_factory=ValidationSettings)
    redaction: RedactionSettings = field(default_factory=RedactionSettings)

    @classmethod
    def load(cls, path: Path) -> Settings:
        try:
            with path.open("rb") as fh:
                data = tomllib.load(fh)
        except FileNotFoundError as exc:
            raise ConfigError(f"configuration file not found: {path}") from exc
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"{path}: {exc}") from exc
        settings = cls.from_dict(data)
        settings.apply_env(os.environ)
        return settings

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Settings:
        sections = {f.name: f for f in fields(cls)}
        kwargs: dict[str, Any] = {}
        for name, value in data.items():
            if name not in sections:
                raise ConfigError(f"unknown section [{name}] in {CONFIG_FILE}")
            section_cls = _SECTION_TYPES[name]
            try:
                kwargs[name] = section_cls(**value)
            except TypeError as exc:
                raise ConfigError(f"[{name}]: {exc}") from exc
        return cls(**kwargs)

    def apply_env(self, environ: dict[str, str] | os._Environ[str]) -> None:
        """Apply ``EVIDONTO_<SECTION>_<KEY>`` overrides for string, number and bool settings."""
        for section_name, section_cls in _SECTION_TYPES.items():
            section = getattr(self, section_name)
            for f in fields(section_cls):
                key = f"{ENV_PREFIX}{section_name}_{f.name}".upper()
                if key not in environ:
                    continue
                raw = environ[key]
                current = getattr(section, f.name)
                setattr(section, f.name, _coerce(raw, current))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_SECTION_TYPES: dict[str, type] = {
    "project": ProjectSettings,
    "sources": SourceSettings,
    "chunking": ChunkingSettings,
    "llm": LLMSettings,
    "build": BuildSettings,
    "validation": ValidationSettings,
    "redaction": RedactionSettings,
}


def _coerce(raw: str, current: Any) -> Any:
    if isinstance(current, bool):
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    if isinstance(current, int):
        return int(raw)
    if isinstance(current, float):
        return float(raw)
    if isinstance(current, list):
        return [item.strip() for item in raw.split(",") if item.strip()]
    return raw


DEFAULT_CONFIG_TEMPLATE = """\
# evidonto project configuration.
# See https://github.com/ZehD/evidonto/blob/main/docs/configuration.md for every option.

[project]
name = "{name}"
base_iri = "{base_iri}"
prefix = "{prefix}"
language = "en"
version = "0.1.0"

[sources]
paths = ["sources"]

[chunking]
max_tokens = 350

[llm]
# "heuristic" runs offline without a model. Switch to "ollama" (or "openai" for any
# OpenAI-compatible endpoint such as vLLM or llama.cpp) to use an LLM.
provider = "heuristic"
model = "qwen3:8b"
base_url = "http://localhost:11434/v1"
temperature = 0.0

[build]
output_dir = "build"

[validation]
inference = "none"

[redaction]
enabled = false
"""


def render_default_config(name: str, base_iri: str, prefix: str = "ex") -> str:
    return DEFAULT_CONFIG_TEMPLATE.format(name=name, base_iri=base_iri, prefix=prefix)
