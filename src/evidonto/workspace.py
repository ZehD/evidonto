"""The project folder: configuration, sources, state database and build output.

A workspace looks like this::

    my-domain/
    ├── evidonto.toml        configuration
    ├── sources/             documents, transcripts, saved web pages
    ├── .evidonto/
    │   ├── evidonto.db      evidence, proposals, reviews and runs (SQLite)
    │   └── cache/
    └── build/               ontology.ttl, shapes.ttl, provenance.ttl, reports
"""

from __future__ import annotations

import fnmatch
from pathlib import Path

from evidonto.config import CONFIG_FILE, Settings, render_default_config
from evidonto.errors import ConfigError, WorkspaceNotFoundError
from evidonto.ids import slugify
from evidonto.log import get_logger
from evidonto.store import Store

log = get_logger(__name__)

STATE_DIR = ".evidonto"
DB_FILE = "evidonto.db"

_GITIGNORE = """\
# evidonto state and build output
.evidonto/
build/
"""


class Workspace:
    """An evidonto project on disk."""

    def __init__(self, root: Path, settings: Settings) -> None:
        self.root = root.resolve()
        self.settings = settings
        self._store: Store | None = None

    # ------------------------------------------------------------------ construction

    @classmethod
    def open(cls, root: Path) -> Workspace:
        config = root / CONFIG_FILE
        if not config.exists():
            raise WorkspaceNotFoundError(str(root))
        return cls(root, Settings.load(config))

    @classmethod
    def discover(cls, start: Path | None = None) -> Workspace:
        """Open the nearest project, walking up from ``start`` (default: the current folder)."""
        here = (start or Path.cwd()).resolve()
        for folder in (here, *here.parents):
            if (folder / CONFIG_FILE).exists():
                log.debug("using project at %s", folder)
                return cls.open(folder)
        raise WorkspaceNotFoundError(str(here))

    @classmethod
    def init(
        cls,
        root: Path,
        *,
        name: str | None = None,
        base_iri: str | None = None,
        prefix: str = "ex",
        force: bool = False,
    ) -> Workspace:
        """Create a new project in ``root`` (created if needed) and return it."""
        root = root.resolve()
        config = root / CONFIG_FILE
        if config.exists() and not force:
            raise ConfigError(f"{config} already exists (use --force to overwrite)")
        root.mkdir(parents=True, exist_ok=True)
        name = name or root.name
        base_iri = base_iri or f"https://example.org/{slugify(name)}#"
        if not base_iri.endswith(("#", "/")):
            base_iri += "#"
        config.write_text(render_default_config(name, base_iri, prefix), encoding="utf-8")
        (root / "sources").mkdir(exist_ok=True)
        (root / STATE_DIR).mkdir(exist_ok=True)
        gitignore = root / ".gitignore"
        if not gitignore.exists():
            gitignore.write_text(_GITIGNORE, encoding="utf-8")
        workspace = cls.open(root)
        _ = workspace.store  # opening the store creates the database
        return workspace

    # ------------------------------------------------------------------ paths

    @property
    def config_path(self) -> Path:
        return self.root / CONFIG_FILE

    @property
    def state_dir(self) -> Path:
        path = self.root / STATE_DIR
        path.mkdir(exist_ok=True)
        return path

    @property
    def db_path(self) -> Path:
        return self.state_dir / DB_FILE

    @property
    def cache_dir(self) -> Path:
        path = self.state_dir / "cache"
        path.mkdir(exist_ok=True)
        return path

    @property
    def output_dir(self) -> Path:
        return self.root / self.settings.build.output_dir

    def output_path(self, name: str) -> Path:
        return self.output_dir / name

    def relpath(self, path: Path) -> str:
        """Path relative to the project root, with forward slashes."""
        path = path.resolve()
        try:
            return path.relative_to(self.root).as_posix()
        except ValueError:
            return path.as_posix()

    def resolve(self, relative: str) -> Path:
        path = Path(relative)
        return path if path.is_absolute() else self.root / path

    # ------------------------------------------------------------------ sources

    def source_files(self, paths: list[Path] | None = None) -> list[Path]:
        """Files to ingest: the given paths, or the configured source folders."""
        cfg = self.settings.sources
        roots = paths if paths else [self.resolve(p) for p in cfg.paths]
        found: list[Path] = []
        for root in roots:
            if root.is_file():
                found.append(root)
                continue
            if not root.exists():
                log.warning("source path does not exist: %s", root)
                continue
            for candidate in sorted(root.rglob("*")):
                if not candidate.is_file() or candidate.name.startswith("."):
                    continue
                if not any(fnmatch.fnmatch(candidate.name, pattern) for pattern in cfg.include):
                    continue
                rel = self.relpath(candidate)
                if any(fnmatch.fnmatch(rel, pattern) for pattern in cfg.exclude):
                    continue
                found.append(candidate)
        return found

    # ------------------------------------------------------------------ store

    @property
    def store(self) -> Store:
        if self._store is None:
            self._store = Store(self.db_path)
        return self._store

    def close(self) -> None:
        if self._store is not None:
            self._store.close()
            self._store = None

    def __enter__(self) -> Workspace:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"Workspace({self.root})"
