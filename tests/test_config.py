from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from evidonto.config import Settings, render_default_config
from evidonto.errors import ConfigError


def test_defaults() -> None:
    settings = Settings()
    assert settings.llm.provider == "heuristic"
    assert settings.validation.inference == "none"
    assert settings.chunking.max_tokens == 350


def test_from_dict_reads_known_sections() -> None:
    settings = Settings.from_dict(
        {"project": {"name": "x", "base_iri": "https://e.org/x#"}, "chunking": {"max_tokens": 100}}
    )
    assert settings.project.name == "x"
    assert settings.chunking.max_tokens == 100


def test_unknown_section_is_an_error() -> None:
    with pytest.raises(ConfigError, match="unknown section"):
        Settings.from_dict({"bogus": {}})


def test_unknown_key_is_an_error() -> None:
    with pytest.raises(ConfigError, match="max_tokenz"):
        Settings.from_dict({"chunking": {"max_tokenz": 10}})


def test_load_from_file(tmp_path: Path) -> None:
    path = tmp_path / "evidonto.toml"
    path.write_text('[project]\nname = "demo"\n[llm]\nprovider = "ollama"\n', encoding="utf-8")
    settings = Settings.load(path)
    assert settings.project.name == "demo"
    assert settings.llm.provider == "ollama"


def test_invalid_toml(tmp_path: Path) -> None:
    path = tmp_path / "evidonto.toml"
    path.write_text("[project\nname=", encoding="utf-8")
    with pytest.raises(ConfigError):
        Settings.load(path)


def test_environment_overrides() -> None:
    settings = Settings()
    settings.apply_env(
        {
            "EVIDONTO_LLM_PROVIDER": "openai",
            "EVIDONTO_LLM_TEMPERATURE": "0.5",
            "EVIDONTO_CHUNKING_MAX_TOKENS": "200",
            "EVIDONTO_VALIDATION_META_SHACL": "false",
            "UNRELATED": "1",
        }
    )
    assert settings.llm.provider == "openai"
    assert settings.llm.temperature == 0.5
    assert settings.chunking.max_tokens == 200
    assert settings.validation.meta_shacl is False


def test_api_key_comes_from_the_named_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings()
    monkeypatch.setenv("EVIDONTO_API_KEY", "secret")
    assert settings.llm.api_key == "secret"
    settings.llm.api_key_env = "OTHER_KEY"
    monkeypatch.delenv("OTHER_KEY", raising=False)
    assert settings.llm.api_key is None


def test_default_config_round_trips() -> None:
    text = render_default_config("shop", "https://example.org/shop#", prefix="shop")
    data = tomllib.loads(text)
    settings = Settings.from_dict(data)
    assert settings.project.name == "shop"
    assert settings.project.prefix == "shop"
    assert settings.project.base_iri == "https://example.org/shop#"


def test_to_dict_is_loadable() -> None:
    settings = Settings()
    settings.project.name = "again"
    assert Settings.from_dict(settings.to_dict()).project.name == "again"
