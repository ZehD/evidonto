from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from evidonto.config import LLMSettings
from evidonto.errors import ConfigError, LLMError, StructuredOutputError
from evidonto.llm import create_provider
from evidonto.llm.base import ChatMessage, Usage
from evidonto.llm.openai_compat import OllamaProvider, OpenAICompatibleProvider
from evidonto.llm.replay import RecordingProvider, ReplayProvider, request_key
from evidonto.llm.schemas import VocabularyOut, json_schema_for
from evidonto.llm.structured import extract_json, parse_model

MESSAGES = [
    ChatMessage.system("You extract ontologies."),
    ChatMessage.user("Text: a reservation has a status."),
]


class TestExtractJson:
    def test_plain(self) -> None:
        assert extract_json('{"a": 1}') == {"a": 1}

    def test_code_fence(self) -> None:
        assert extract_json('Here you go:\n```json\n{"a": [1, 2]}\n```\nDone.') == {"a": [1, 2]}

    def test_think_block_is_dropped(self) -> None:
        text = '<think>maybe {"wrong": true}</think>\n{"right": true}'
        assert extract_json(text) == {"right": True}

    def test_object_inside_prose(self) -> None:
        assert extract_json('Sure! {"label": "a } b", "n": {"x": 1}} hope it helps') == {
            "label": "a } b",
            "n": {"x": 1},
        }

    def test_array(self) -> None:
        assert extract_json("result: [1, 2, 3]") == [1, 2, 3]

    def test_no_json(self) -> None:
        with pytest.raises(StructuredOutputError) as info:
            extract_json("I cannot help with that.")
        assert info.value.raw == "I cannot help with that."

    def test_truncated_json(self) -> None:
        with pytest.raises(StructuredOutputError):
            extract_json('{"classes": [{"label": "Reserv')


class TestParseModel:
    def test_valid(self) -> None:
        out = parse_model('{"classes": [{"label": "Reservation"}]}', VocabularyOut)
        assert out.classes[0].label == "Reservation"
        assert out.properties == []

    def test_extra_fields_are_ignored(self) -> None:
        out = parse_model('{"classes": [], "notes": "x"}', VocabularyOut)
        assert out.classes == []

    def test_schema_mismatch(self) -> None:
        with pytest.raises(StructuredOutputError, match="VocabularyOut"):
            parse_model('{"classes": [{"parent": "x"}]}', VocabularyOut)


def _client(handler) -> httpx.Client:  # type: ignore[no-untyped-def]
    return httpx.Client(transport=httpx.MockTransport(handler))


def _ok(content: str, **extra: object) -> httpx.Response:
    body = {
        "model": "qwen3:8b",
        "choices": [
            {"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 12, "completion_tokens": 5},
        **extra,
    }
    return httpx.Response(200, json=body)


class TestOpenAICompatible:
    def test_request_and_response(self) -> None:
        seen: dict[str, object] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["url"] = str(request.url)
            seen["auth"] = request.headers.get("authorization")
            seen["body"] = json.loads(request.content)
            return _ok('{"classes": []}')

        provider = OpenAICompatibleProvider(
            model="qwen3:8b", base_url="http://llm.local/v1/", api_key="k", client=_client(handler)
        )
        completion = provider.complete(
            MESSAGES, json_schema=json_schema_for(VocabularyOut), schema_name="vocabulary"
        )
        assert seen["url"] == "http://llm.local/v1/chat/completions"
        assert seen["auth"] == "Bearer k"
        body = seen["body"]
        assert isinstance(body, dict)
        assert body["model"] == "qwen3:8b"
        assert body["temperature"] == 0.0
        assert body["messages"][0] == {"role": "system", "content": "You extract ontologies."}
        assert body["response_format"]["type"] == "json_schema"
        assert body["response_format"]["json_schema"]["name"] == "vocabulary"
        assert completion.text == '{"classes": []}'
        assert completion.usage.total_tokens == 17
        assert completion.finish_reason == "stop"

    def test_no_schema_no_response_format(self) -> None:
        bodies: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content))
            return _ok("hello")

        provider = OpenAICompatibleProvider(
            model="m", base_url="http://x/v1", client=_client(handler)
        )
        provider.complete(MESSAGES, temperature=0.7, max_tokens=50)
        assert "response_format" not in bodies[0]
        assert bodies[0]["temperature"] == 0.7
        assert bodies[0]["max_tokens"] == 50

    def test_http_error(self) -> None:
        provider = OpenAICompatibleProvider(
            model="m",
            base_url="http://x/v1",
            client=_client(lambda r: httpx.Response(500, text="boom")),
        )
        with pytest.raises(LLMError, match="HTTP 500"):
            provider.complete(MESSAGES)

    def test_unexpected_body(self) -> None:
        provider = OpenAICompatibleProvider(
            model="m",
            base_url="http://x/v1",
            client=_client(lambda r: httpx.Response(200, json={"oops": 1})),
        )
        with pytest.raises(LLMError, match="unexpected response"):
            provider.complete(MESSAGES)

    def test_connection_error(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused", request=request)

        provider = OpenAICompatibleProvider(
            model="m", base_url="http://x/v1", client=_client(handler)
        )
        with pytest.raises(LLMError, match="failed"):
            provider.complete(MESSAGES)

    def test_list_models(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/v1/models"
            return httpx.Response(200, json={"data": [{"id": "b"}, {"id": "a"}]})

        provider = OpenAICompatibleProvider(
            model="m", base_url="http://x/v1", client=_client(handler)
        )
        assert provider.list_models() == ["a", "b"]

    def test_ollama_defaults(self) -> None:
        provider = OllamaProvider(model="qwen3:8b")
        assert provider.base_url == "http://localhost:11434/v1"
        assert provider.name == "ollama"
        provider.close()


class TestReplay:
    def test_record_then_replay(self, tmp_path: Path, fake_provider) -> None:  # type: ignore[no-untyped-def]
        cassette = tmp_path / "cassette.jsonl"
        recorder = RecordingProvider(fake_provider(['{"rules": []}']), cassette)
        recorded = recorder.complete(MESSAGES, json_schema={"type": "object"})
        assert recorder.name == "record:fake"
        assert cassette.read_text(encoding="utf-8").count("\n") == 1

        replay = ReplayProvider(cassette)
        replayed = replay.complete(MESSAGES, json_schema={"type": "object"})
        assert replayed.text == recorded.text
        assert replayed.usage == Usage(100, 20)

    def test_missing_entry_is_an_error(self, tmp_path: Path) -> None:
        replay = ReplayProvider(tmp_path / "empty.jsonl")
        with pytest.raises(LLMError, match="no recorded completion"):
            replay.complete(MESSAGES)

    def test_lenient_replay_returns_empty_object(self, tmp_path: Path) -> None:
        replay = ReplayProvider(tmp_path / "empty.jsonl", strict=False)
        assert replay.complete(MESSAGES).text == "{}"

    def test_request_key_depends_on_everything(self) -> None:
        base = request_key(MESSAGES, None, "m")
        assert base == request_key(list(MESSAGES), None, "m")
        assert base != request_key(MESSAGES, {"type": "object"}, "m")
        assert base != request_key(MESSAGES, None, "other")
        assert base != request_key(MESSAGES[:1], None, "m")


class TestCreateProvider:
    def test_ollama(self) -> None:
        provider = create_provider(LLMSettings(provider="ollama", model="llama3.1:8b"))
        assert isinstance(provider, OllamaProvider)
        assert provider.model == "llama3.1:8b"

    @pytest.mark.parametrize("name", ["openai", "vllm", "llamacpp"])
    def test_openai_compatible(self, name: str) -> None:
        provider = create_provider(LLMSettings(provider=name, base_url="http://h:8000/v1"))
        assert isinstance(provider, OpenAICompatibleProvider)

    def test_replay_needs_a_cassette(self) -> None:
        with pytest.raises(ConfigError, match="cassette"):
            create_provider(LLMSettings(provider="replay"))

    def test_replay(self, tmp_path: Path) -> None:
        provider = create_provider(
            LLMSettings(provider="replay", cassette="c.jsonl"), root=tmp_path
        )
        assert isinstance(provider, ReplayProvider)

    def test_record_wraps_the_provider(self, tmp_path: Path) -> None:
        provider = create_provider(
            LLMSettings(provider="ollama", record=True, cassette="c.jsonl"), root=tmp_path
        )
        assert isinstance(provider, RecordingProvider)

    def test_unknown(self) -> None:
        with pytest.raises(ConfigError, match="unknown LLM provider"):
            create_provider(LLMSettings(provider="magic"))
