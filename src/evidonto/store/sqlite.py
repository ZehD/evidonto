"""SQLite persistence for evidence, proposals, reviews, runs and competency questions."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from evidonto.errors import NotFoundError
from evidonto.ids import run_id as new_run_id
from evidonto.log import get_logger
from evidonto.models import (
    Chunk,
    Citation,
    CompetencyQuestion,
    Decision,
    Proposal,
    ProposalKind,
    ProposalStatus,
    ReviewRecord,
    Run,
    Source,
    SourceKind,
    Span,
    proposal_from_parts,
    utcnow,
)
from evidonto.store.migrations import ensure_schema

log = get_logger(__name__)


def _ts(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


class Store:
    """Thin data-access layer over the workspace database.

    The store is deliberately simple: one connection, explicit methods per query, plain
    dataclasses in and out. Callers group writes with :meth:`transaction` when they need
    atomicity.
    """

    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        self._conn = sqlite3.connect(self.path)
        self._conn.row_factory = sqlite3.Row
        self.schema_version = ensure_schema(self._conn)

    @classmethod
    def memory(cls) -> Store:
        return cls(":memory:")

    def close(self) -> None:
        self._conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        try:
            yield self._conn
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    @property
    def connection(self) -> sqlite3.Connection:
        return self._conn

    # ------------------------------------------------------------------ sources

    def upsert_source(self, source: Source) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO sources (id, path, kind, media_type, sha256, title, url, ingested_at, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (id) DO UPDATE SET
                    path = excluded.path, kind = excluded.kind, media_type = excluded.media_type,
                    sha256 = excluded.sha256, title = excluded.title, url = excluded.url,
                    ingested_at = excluded.ingested_at, metadata = excluded.metadata
                """,
                (
                    source.id,
                    source.path,
                    source.kind.value,
                    source.media_type,
                    source.sha256,
                    source.title,
                    source.url,
                    _ts(source.ingested_at),
                    _json(source.metadata),
                ),
            )

    def get_source(self, source_id: str) -> Source:
        row = self._conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        if row is None:
            raise NotFoundError("source", source_id)
        return self._source(row)

    def get_source_by_path(self, path: str) -> Source | None:
        row = self._conn.execute("SELECT * FROM sources WHERE path = ?", (path,)).fetchone()
        return self._source(row) if row else None

    def list_sources(self) -> list[Source]:
        rows = self._conn.execute("SELECT * FROM sources ORDER BY path").fetchall()
        return [self._source(row) for row in rows]

    def delete_source(self, source_id: str) -> None:
        with self.transaction() as conn:
            conn.execute("DELETE FROM chunks WHERE source_id = ?", (source_id,))
            conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))

    @staticmethod
    def _source(row: sqlite3.Row) -> Source:
        return Source(
            id=row["id"],
            path=row["path"],
            kind=SourceKind(row["kind"]),
            media_type=row["media_type"],
            sha256=row["sha256"],
            title=row["title"],
            url=row["url"],
            ingested_at=_dt(row["ingested_at"]) or utcnow(),
            metadata=json.loads(row["metadata"] or "{}"),
        )

    # ------------------------------------------------------------------ chunks

    def replace_chunks(self, source_id: str, chunks: Iterable[Chunk]) -> int:
        """Replace every chunk of a source with ``chunks``; return how many were written."""
        rows = [
            (c.id, c.source_id, c.ordinal, c.text, _json(c.span.to_dict()), c.token_count, c.sha256)
            for c in chunks
        ]
        with self.transaction() as conn:
            conn.execute("DELETE FROM chunks WHERE source_id = ?", (source_id,))
            conn.executemany(
                "INSERT INTO chunks (id, source_id, ordinal, text, span, token_count, sha256) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        return len(rows)

    def list_chunks(self, source_id: str | None = None) -> list[Chunk]:
        if source_id:
            rows = self._conn.execute(
                "SELECT * FROM chunks WHERE source_id = ? ORDER BY ordinal", (source_id,)
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT c.* FROM chunks c JOIN sources s ON s.id = c.source_id "
                "ORDER BY s.path, c.ordinal"
            ).fetchall()
        return [self._chunk(row) for row in rows]

    def get_chunk(self, chunk_id: str) -> Chunk:
        row = self._conn.execute("SELECT * FROM chunks WHERE id = ?", (chunk_id,)).fetchone()
        if row is None:
            raise NotFoundError("chunk", chunk_id)
        return self._chunk(row)

    def get_chunks(self, chunk_ids: Iterable[str]) -> dict[str, Chunk]:
        ids = list(dict.fromkeys(chunk_ids))
        if not ids:
            return {}
        found: dict[str, Chunk] = {}
        for start in range(0, len(ids), 500):
            batch = ids[start : start + 500]
            marks = ",".join("?" for _ in batch)
            rows = self._conn.execute(
                f"SELECT * FROM chunks WHERE id IN ({marks})", batch
            ).fetchall()
            for row in rows:
                found[row["id"]] = self._chunk(row)
        return found

    def count_chunks(self, source_id: str | None = None) -> int:
        if source_id:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM chunks WHERE source_id = ?", (source_id,)
            ).fetchone()
        else:
            row = self._conn.execute("SELECT COUNT(*) FROM chunks").fetchone()
        return int(row[0])

    @staticmethod
    def _chunk(row: sqlite3.Row) -> Chunk:
        return Chunk(
            id=row["id"],
            source_id=row["source_id"],
            ordinal=row["ordinal"],
            text=row["text"],
            span=Span.from_dict(json.loads(row["span"])),
            token_count=row["token_count"],
            sha256=row["sha256"],
        )

    # ------------------------------------------------------------------ runs

    def start_run(
        self,
        kind: str,
        *,
        backend: str | None = None,
        model: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> Run:
        run = Run(id=new_run_id(kind), kind=kind, backend=backend, model=model, params=params or {})
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO runs (id, kind, started_at, backend, model, params) VALUES (?, ?, ?, ?, ?, ?)",
                (run.id, run.kind, _ts(run.started_at), run.backend, run.model, _json(run.params)),
            )
        return run

    def finish_run(self, run_id: str, stats: dict[str, Any] | None = None) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE runs SET finished_at = ?, stats = ? WHERE id = ?",
                (_ts(utcnow()), _json(stats or {}), run_id),
            )

    def get_run(self, run_id: str) -> Run:
        row = self._conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise NotFoundError("run", run_id)
        return self._run(row)

    def list_runs(self, kind: str | None = None) -> list[Run]:
        if kind:
            rows = self._conn.execute(
                "SELECT * FROM runs WHERE kind = ? ORDER BY started_at, rowid", (kind,)
            ).fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM runs ORDER BY started_at, rowid").fetchall()
        return [self._run(row) for row in rows]

    def last_run(self, kind: str) -> Run | None:
        row = self._conn.execute(
            # timestamps have one-second resolution: rowid breaks ties between quick runs
            "SELECT * FROM runs WHERE kind = ? ORDER BY started_at DESC, rowid DESC LIMIT 1",
            (kind,),
        ).fetchone()
        return self._run(row) if row else None

    @staticmethod
    def _run(row: sqlite3.Row) -> Run:
        return Run(
            id=row["id"],
            kind=row["kind"],
            started_at=_dt(row["started_at"]) or utcnow(),
            finished_at=_dt(row["finished_at"]),
            backend=row["backend"],
            model=row["model"],
            params=json.loads(row["params"] or "{}"),
            stats=json.loads(row["stats"] or "{}"),
        )

    # ------------------------------------------------------------------ proposals

    def add_proposal(self, proposal: Proposal) -> bool:
        """Insert a proposal; if one with the same ID exists, only merge its new citations.

        Returns ``True`` when a new proposal was inserted.
        """
        existing = self._conn.execute(
            "SELECT id FROM proposals WHERE id = ?", (proposal.id,)
        ).fetchone()
        with self.transaction() as conn:
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO proposals (id, kind, label, description, payload, status, confidence,
                                           run_id, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        proposal.id,
                        proposal.kind.value,
                        proposal.label,
                        proposal.description,
                        _json(proposal.payload()),
                        proposal.status.value,
                        proposal.confidence,
                        proposal.run_id,
                        _ts(proposal.created_at),
                        _ts(proposal.updated_at),
                    ),
                )
                self._insert_citations(conn, proposal.id, proposal.citations)
                return True
            known = {
                (row["chunk_id"], " ".join(row["quote"].split()))
                for row in conn.execute(
                    "SELECT chunk_id, quote FROM citations WHERE proposal_id = ?", (proposal.id,)
                )
            }
            fresh = [c for c in proposal.citations if c.key() not in known]
            self._insert_citations(conn, proposal.id, fresh)
            return False

    def add_proposals(self, proposals: Iterable[Proposal]) -> tuple[int, int]:
        inserted = skipped = 0
        for proposal in proposals:
            if self.add_proposal(proposal):
                inserted += 1
            else:
                skipped += 1
        return inserted, skipped

    def update_proposal(self, proposal: Proposal) -> None:
        """Write back every field of an existing proposal, including its citations."""
        proposal.updated_at = utcnow()
        with self.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE proposals SET label = ?, description = ?, payload = ?, status = ?,
                       confidence = ?, run_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    proposal.label,
                    proposal.description,
                    _json(proposal.payload()),
                    proposal.status.value,
                    proposal.confidence,
                    proposal.run_id,
                    _ts(proposal.updated_at),
                    proposal.id,
                ),
            )
            if cur.rowcount == 0:
                raise NotFoundError("proposal", proposal.id)
            conn.execute("DELETE FROM citations WHERE proposal_id = ?", (proposal.id,))
            self._insert_citations(conn, proposal.id, proposal.citations)

    def set_status(self, proposal_id: str, status: ProposalStatus) -> None:
        with self.transaction() as conn:
            cur = conn.execute(
                "UPDATE proposals SET status = ?, updated_at = ? WHERE id = ?",
                (status.value, _ts(utcnow()), proposal_id),
            )
            if cur.rowcount == 0:
                raise NotFoundError("proposal", proposal_id)

    def get_proposal(self, proposal_id: str) -> Proposal:
        row = self._conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
        if row is None:
            raise NotFoundError("proposal", proposal_id)
        return self._proposal(row, self._citations_for([proposal_id]).get(proposal_id, []))

    def find_proposals(self, prefix: str) -> list[Proposal]:
        """Proposals whose ID starts with ``prefix`` (lets the CLI accept shortened IDs)."""
        rows = self._conn.execute(
            "SELECT * FROM proposals WHERE id LIKE ? ORDER BY id", (f"{prefix}%",)
        ).fetchall()
        citations = self._citations_for([row["id"] for row in rows])
        return [self._proposal(row, citations.get(row["id"], [])) for row in rows]

    def list_proposals(
        self,
        kind: ProposalKind | str | None = None,
        status: ProposalStatus | str | Iterable[ProposalStatus] | None = None,
    ) -> list[Proposal]:
        clauses: list[str] = []
        args: list[Any] = []
        if kind:
            clauses.append("kind = ?")
            args.append(str(kind))
        if status:
            statuses = [status] if isinstance(status, str) else list(status)
            clauses.append(f"status IN ({','.join('?' for _ in statuses)})")
            args.extend(str(s) for s in statuses)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM proposals {where} ORDER BY kind, label", args
        ).fetchall()
        citations = self._citations_for([row["id"] for row in rows])
        return [self._proposal(row, citations.get(row["id"], [])) for row in rows]

    def count_proposals(self) -> dict[tuple[str, str], int]:
        rows = self._conn.execute(
            "SELECT kind, status, COUNT(*) AS n FROM proposals GROUP BY kind, status"
        ).fetchall()
        return {(row["kind"], row["status"]): row["n"] for row in rows}

    def _insert_citations(
        self, conn: sqlite3.Connection, proposal_id: str, citations: Iterable[Citation]
    ) -> None:
        conn.executemany(
            "INSERT INTO citations (proposal_id, chunk_id, quote, start_offset, end_offset, verified) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    proposal_id,
                    c.chunk_id,
                    c.quote,
                    c.start,
                    c.end,
                    None if c.verified is None else int(c.verified),
                )
                for c in citations
            ],
        )

    def _citations_for(self, proposal_ids: list[str]) -> dict[str, list[Citation]]:
        found: dict[str, list[Citation]] = {}
        for start in range(0, len(proposal_ids), 500):
            batch = proposal_ids[start : start + 500]
            if not batch:
                continue
            marks = ",".join("?" for _ in batch)
            rows = self._conn.execute(
                f"SELECT * FROM citations WHERE proposal_id IN ({marks}) ORDER BY id", batch
            ).fetchall()
            for row in rows:
                found.setdefault(row["proposal_id"], []).append(
                    Citation(
                        chunk_id=row["chunk_id"],
                        quote=row["quote"],
                        start=row["start_offset"],
                        end=row["end_offset"],
                        verified=None if row["verified"] is None else bool(row["verified"]),
                    )
                )
        return found

    @staticmethod
    def _proposal(row: sqlite3.Row, citations: list[Citation]) -> Proposal:
        common = {
            "id": row["id"],
            "label": row["label"],
            "description": row["description"],
            "citations": citations,
            "status": ProposalStatus(row["status"]),
            "confidence": row["confidence"],
            "run_id": row["run_id"],
            "created_at": _dt(row["created_at"]) or utcnow(),
            "updated_at": _dt(row["updated_at"]) or utcnow(),
        }
        return proposal_from_parts(row["kind"], common, json.loads(row["payload"] or "{}"))

    # ------------------------------------------------------------------ reviews

    def add_review(self, record: ReviewRecord) -> ReviewRecord:
        with self.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO reviews (proposal_id, decision, reviewer, note, decided_at, before, after) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    record.proposal_id,
                    record.decision.value,
                    record.reviewer,
                    record.note,
                    _ts(record.decided_at),
                    _json(record.before) if record.before is not None else None,
                    _json(record.after) if record.after is not None else None,
                ),
            )
            record.id = cur.lastrowid
        return record

    def list_reviews(self, proposal_id: str | None = None) -> list[ReviewRecord]:
        if proposal_id:
            rows = self._conn.execute(
                "SELECT * FROM reviews WHERE proposal_id = ? ORDER BY id", (proposal_id,)
            ).fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM reviews ORDER BY id").fetchall()
        return [
            ReviewRecord(
                id=row["id"],
                proposal_id=row["proposal_id"],
                decision=Decision(row["decision"]),
                reviewer=row["reviewer"],
                note=row["note"],
                decided_at=_dt(row["decided_at"]) or utcnow(),
                before=json.loads(row["before"]) if row["before"] else None,
                after=json.loads(row["after"]) if row["after"] else None,
            )
            for row in rows
        ]

    # ------------------------------------------------------------------ competency questions

    def upsert_cq(self, cq: CompetencyQuestion) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO competency_questions (id, question, elements, sparql, origin, last_result,
                                                  checked_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (id) DO UPDATE SET
                    question = excluded.question, elements = excluded.elements,
                    sparql = excluded.sparql, origin = excluded.origin
                """,
                (
                    cq.id,
                    cq.question,
                    _json(cq.elements),
                    cq.sparql,
                    cq.origin,
                    None if cq.last_result is None else int(cq.last_result),
                    _ts(cq.checked_at),
                    _ts(cq.created_at),
                ),
            )

    def record_cq_result(self, cq_id: str, result: bool, sparql: str | None = None) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE competency_questions SET last_result = ?, checked_at = ?, "
                "sparql = COALESCE(?, sparql) WHERE id = ?",
                (int(result), _ts(utcnow()), sparql, cq_id),
            )

    def list_cqs(self) -> list[CompetencyQuestion]:
        rows = self._conn.execute(
            "SELECT * FROM competency_questions ORDER BY created_at, id"
        ).fetchall()
        return [
            CompetencyQuestion(
                id=row["id"],
                question=row["question"],
                elements=json.loads(row["elements"] or "[]"),
                sparql=row["sparql"],
                origin=row["origin"],
                last_result=None if row["last_result"] is None else bool(row["last_result"]),
                checked_at=_dt(row["checked_at"]),
                created_at=_dt(row["created_at"]) or utcnow(),
            )
            for row in rows
        ]

    def delete_cq(self, cq_id: str) -> None:
        with self.transaction() as conn:
            cur = conn.execute("DELETE FROM competency_questions WHERE id = ?", (cq_id,))
            if cur.rowcount == 0:
                raise NotFoundError("competency question", cq_id)

    # ------------------------------------------------------------------ summary

    def stats(self) -> dict[str, Any]:
        sources = self._conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
        chunks = self._conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        cqs = self._conn.execute("SELECT COUNT(*) FROM competency_questions").fetchone()[0]
        reviews = self._conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
        proposals: dict[str, dict[str, int]] = {}
        for (kind, status), n in self.count_proposals().items():
            proposals.setdefault(kind, {})[status] = n
        return {
            "sources": sources,
            "chunks": chunks,
            "proposals": proposals,
            "reviews": reviews,
            "competency_questions": cqs,
        }
