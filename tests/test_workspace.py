from __future__ import annotations

from pathlib import Path

import pytest

from evidonto.errors import ConfigError, WorkspaceNotFoundError
from evidonto.workspace import Workspace


def test_init_creates_the_layout(tmp_path: Path) -> None:
    workspace = Workspace.init(tmp_path / "proj", base_iri="https://example.org/p#", prefix="p")
    root = workspace.root
    assert (root / "evidonto.toml").is_file()
    assert (root / "sources").is_dir()
    assert (root / ".evidonto").is_dir()
    assert ".evidonto/" in (root / ".gitignore").read_text(encoding="utf-8")
    assert workspace.settings.project.name == "proj"
    assert workspace.settings.project.prefix == "p"
    workspace.close()


def test_init_refuses_to_overwrite(tmp_path: Path) -> None:
    Workspace.init(tmp_path).close()
    with pytest.raises(ConfigError, match="already exists"):
        Workspace.init(tmp_path)
    Workspace.init(tmp_path, name="renamed", force=True).close()
    assert Workspace.open(tmp_path).settings.project.name == "renamed"


def test_default_base_iri_uses_the_name(tmp_path: Path) -> None:
    workspace = Workspace.init(tmp_path / "Shop Floor")
    assert workspace.settings.project.base_iri.endswith("#")
    assert "shop-floor" in workspace.settings.project.base_iri
    workspace.close()


def test_discover_walks_up(tmp_path: Path) -> None:
    Workspace.init(tmp_path).close()
    nested = tmp_path / "sources" / "deep"
    nested.mkdir(parents=True)
    found = Workspace.discover(nested)
    assert found.root == tmp_path.resolve()


def test_discover_fails_outside_a_project(tmp_path: Path) -> None:
    with pytest.raises(WorkspaceNotFoundError):
        Workspace.discover(tmp_path)


def test_open_requires_a_config(tmp_path: Path) -> None:
    with pytest.raises(WorkspaceNotFoundError):
        Workspace.open(tmp_path)


def test_source_files_follow_include_and_exclude(tmp_path: Path) -> None:
    workspace = Workspace.init(tmp_path)
    sources = tmp_path / "sources"
    (sources / "a.md").write_text("# A", encoding="utf-8")
    (sources / "b.txt").write_text("B", encoding="utf-8")
    (sources / "image.png").write_bytes(b"\x89PNG")
    (sources / ".hidden.md").write_text("x", encoding="utf-8")
    names = sorted(p.name for p in workspace.source_files())
    assert names == ["a.md", "b.txt"]
    workspace.close()


def test_init_creates_an_empty_store(tmp_path: Path) -> None:
    workspace = Workspace.init(tmp_path)
    assert workspace.db_path.exists()
    stats = workspace.store.stats()
    assert stats["sources"] == 0
    assert stats["chunks"] == 0
    workspace.close()


def test_reopening_keeps_the_data(tmp_path: Path) -> None:
    workspace = Workspace.init(tmp_path)
    run = workspace.store.start_run("ingest")
    workspace.close()
    again = Workspace.open(tmp_path)
    assert again.store.get_run(run.id).kind == "ingest"
    again.close()
