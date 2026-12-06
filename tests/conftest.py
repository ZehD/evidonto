"""Shared fixtures.

Running the whole pipeline on the airline example takes a few seconds (pySHACL is not fast),
so it runs once per session into a template folder; tests that need a project at a given
stage get their own copy of that folder.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from evidonto.generate import build_project
from evidonto.ingest import ingest_sources
from evidonto.llm.base import ChatMessage, Completion, Usage
from evidonto.propose import ProposeOptions, run_propose
from evidonto.review import decisions
from evidonto.workspace import Workspace

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "airline"


@pytest.fixture(autouse=True)
def _reviewer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVIDONTO_REVIEWER", "tester")
    for name in ("EVIDONTO_PROJECT", "EVIDONTO_LLM_PROVIDER", "EVIDONTO_LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)


def _copy_example(target: Path) -> Path:
    shutil.copytree(EXAMPLE, target, ignore=shutil.ignore_patterns(".evidonto", "build", "*.db"))
    (target / ".evidonto").mkdir(exist_ok=True)
    return target


@pytest.fixture(scope="session")
def _templates(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The example project at each stage of the pipeline, built once."""
    base = tmp_path_factory.mktemp("templates")
    stages: dict[str, Path] = {}

    fresh = _copy_example(base / "fresh")
    stages["fresh"] = fresh

    ingested = base / "ingested"
    shutil.copytree(fresh, ingested)
    ws = Workspace.open(ingested)
    ingest_sources(ws)
    ws.close()
    stages["ingested"] = ingested

    proposed = base / "proposed"
    shutil.copytree(ingested, proposed)
    ws = Workspace.open(proposed)
    run_propose(ws, ProposeOptions())
    ws.close()
    stages["proposed"] = proposed

    built = base / "built"
    shutil.copytree(proposed, built)
    ws = Workspace.open(built)
    decisions.accept_all(ws.store, reviewer="tester")
    build_project(ws)
    ws.close()
    stages["built"] = built
    return stages


@pytest.fixture
def project_at(_templates: dict[str, Path], tmp_path: Path) -> Callable[[str], Workspace]:
    """Return a factory: ``project_at("built")`` gives a private copy of the example at that stage."""
    opened: list[Workspace] = []

    def factory(stage: str) -> Workspace:
        target = tmp_path / stage
        shutil.copytree(_templates[stage], target)
        workspace = Workspace.open(target)
        opened.append(workspace)
        return workspace

    yield factory  # type: ignore[misc]
    for workspace in opened:
        workspace.close()


@pytest.fixture
def fresh_project(project_at: Callable[[str], Workspace]) -> Workspace:
    return project_at("fresh")


@pytest.fixture
def ingested_project(project_at: Callable[[str], Workspace]) -> Workspace:
    return project_at("ingested")


@pytest.fixture
def proposed_project(project_at: Callable[[str], Workspace]) -> Workspace:
    return project_at("proposed")


@pytest.fixture
def built_project(project_at: Callable[[str], Workspace]) -> Workspace:
    return project_at("built")


@pytest.fixture
def empty_project(tmp_path: Path) -> Workspace:
    workspace = Workspace.init(tmp_path / "empty", base_iri="https://example.org/test#", prefix="t")
    yield workspace  # type: ignore[misc]
    workspace.close()


class FakeProvider:
    """An LLM provider that returns canned answers and records what it was asked."""

    name = "fake"

    def __init__(
        self, responses: Sequence[str | dict[str, Any]] | None = None, *, model: str = "fake-1"
    ) -> None:
        self.model = model
        self.responses = [r if isinstance(r, str) else json.dumps(r) for r in (responses or [])]
        self.calls: list[dict[str, Any]] = []

    def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        json_schema: dict[str, Any] | None = None,
        schema_name: str = "response",
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> Completion:
        self.calls.append(
            {
                "messages": list(messages),
                "json_schema": json_schema,
                "schema_name": schema_name,
                "temperature": temperature,
            }
        )
        text = self.responses.pop(0) if self.responses else "{}"
        return Completion(
            text=text, model=self.model, usage=Usage(prompt_tokens=100, completion_tokens=20)
        )


@pytest.fixture
def fake_provider() -> type[FakeProvider]:
    return FakeProvider
