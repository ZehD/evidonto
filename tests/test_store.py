from __future__ import annotations

import pytest

from evidonto.errors import NotFoundError
from evidonto.ids import sha256_text
from evidonto.models import (
    Chunk,
    Citation,
    ClassProposal,
    CompetencyQuestion,
    Decision,
    PropertyProposal,
    ProposalKind,
    ProposalStatus,
    ReviewRecord,
    RuleKind,
    RuleProposal,
    Source,
    SourceKind,
    Span,
)
from evidonto.store import Store


@pytest.fixture
def store() -> Store:
    s = Store.memory()
    yield s  # type: ignore[misc]
    s.close()


def _source(store: Store) -> Source:
    source = Source(
        id="src-a",
        path="sources/a.md",
        kind=SourceKind.DOCUMENT,
        media_type="text/markdown",
        sha256="0" * 64,
        title="A",
    )
    store.upsert_source(source)
    store.replace_chunks(
        source.id,
        [
            Chunk(
                id="src-a.c000",
                source_id="src-a",
                ordinal=0,
                text="Each reservation has a status.",
                span=Span(0, 30, line_start=1, line_end=1),
                token_count=6,
                sha256=sha256_text("a"),
            ),
            Chunk(
                id="src-a.c001",
                source_id="src-a",
                ordinal=1,
                text="A customer owns reservations.",
                span=Span(31, 60, line_start=3, line_end=3, section=("Intro",)),
                token_count=5,
                sha256=sha256_text("b"),
            ),
        ],
    )
    return source


def test_sources_and_chunks(store: Store) -> None:
    _source(store)
    assert [s.id for s in store.list_sources()] == ["src-a"]
    assert store.get_source_by_path("sources/a.md") is not None
    assert store.count_chunks() == 2
    chunk = store.get_chunk("src-a.c001")
    assert chunk.span.section == ("Intro",)
    assert chunk.span.line_start == 3
    assert set(store.get_chunks(["src-a.c000", "missing"])) == {"src-a.c000"}


def test_missing_chunk(store: Store) -> None:
    with pytest.raises(NotFoundError):
        store.get_chunk("nope")


def test_delete_source_removes_chunks(store: Store) -> None:
    _source(store)
    store.delete_source("src-a")
    assert store.count_chunks() == 0


def test_add_proposal_merges_citations(store: Store) -> None:
    _source(store)
    first = ClassProposal(
        id="cls-reservation",
        label="Reservation",
        citations=[Citation("src-a.c000", "Each reservation")],
    )
    assert store.add_proposal(first) is True
    again = ClassProposal(
        id="cls-reservation",
        label="Reservation",
        citations=[Citation("src-a.c001", "reservations")],
    )
    assert store.add_proposal(again) is False
    stored = store.get_proposal("cls-reservation")
    assert sorted(c.chunk_id for c in stored.citations) == ["src-a.c000", "src-a.c001"]


def test_duplicate_citation_is_not_repeated(store: Store) -> None:
    _source(store)
    citation = Citation("src-a.c000", "Each reservation")
    store.add_proposal(ClassProposal(id="cls-r", label="Reservation", citations=[citation]))
    store.add_proposal(ClassProposal(id="cls-r", label="Reservation", citations=[citation]))
    assert len(store.get_proposal("cls-r").citations) == 1


def test_proposal_payload_round_trips(store: Store) -> None:
    rule = RuleProposal(
        id="rule-x",
        label="Reservation with at most 5 passengers",
        rule_kind=RuleKind.CARDINALITY,
        statement="A reservation has at most five passengers.",
        target="Reservation",
        path=["has passenger"],
        params={"max": 5},
        confidence=0.8,
    )
    store.add_proposal(rule)
    loaded = store.get_proposal("rule-x")
    assert isinstance(loaded, RuleProposal)
    assert loaded.rule_kind is RuleKind.CARDINALITY
    assert loaded.path == ["has passenger"]
    assert loaded.params == {"max": 5}
    assert loaded.confidence == 0.8


def test_list_and_filter(store: Store) -> None:
    store.add_proposals(
        [
            ClassProposal(id="cls-a", label="A"),
            ClassProposal(id="cls-b", label="B"),
            PropertyProposal(id="prop-p", label="p", domain="A", range="B"),
        ]
    )
    store.set_status("cls-b", ProposalStatus.ACCEPTED)
    assert [p.id for p in store.list_proposals(kind=ProposalKind.CLASS)] == ["cls-a", "cls-b"]
    assert [p.id for p in store.list_proposals(status=ProposalStatus.ACCEPTED)] == ["cls-b"]
    assert [p.id for p in store.list_proposals(status=["pending", "accepted"], kind="class")] == [
        "cls-a",
        "cls-b",
    ]
    assert [p.id for p in store.find_proposals("cls-")] == ["cls-a", "cls-b"]


def test_update_proposal(store: Store) -> None:
    store.add_proposal(ClassProposal(id="cls-a", label="A"))
    proposal = store.get_proposal("cls-a")
    proposal.description = "first letter"
    store.update_proposal(proposal)
    assert store.get_proposal("cls-a").description == "first letter"


def test_reviews(store: Store) -> None:
    store.add_proposal(ClassProposal(id="cls-a", label="A"))
    store.add_review(
        ReviewRecord(proposal_id="cls-a", decision=Decision.ACCEPT, reviewer="ana", note="ok")
    )
    store.add_review(
        ReviewRecord(
            proposal_id="cls-a",
            decision=Decision.EDIT,
            reviewer="bo",
            before={"label": "A"},
            after={"label": "AA"},
        )
    )
    history = store.list_reviews("cls-a")
    assert [r.decision for r in history] == [Decision.ACCEPT, Decision.EDIT]
    assert history[1].after == {"label": "AA"}


def test_runs(store: Store) -> None:
    run = store.start_run("propose", params={"backend": "heuristic"})
    store.finish_run(run.id, {"new": 3})
    loaded = store.get_run(run.id)
    assert loaded.finished_at is not None
    assert loaded.stats == {"new": 3}
    assert store.last_run("propose").id == run.id  # type: ignore[union-attr]
    assert store.last_run("build") is None


def test_competency_questions(store: Store) -> None:
    cq = CompetencyQuestion(
        id="cq-1",
        question="Which customer owns a reservation?",
        elements=["Reservation", "belongs to", "Customer"],
    )
    store.upsert_cq(cq)
    store.record_cq_result("cq-1", True, "ASK {}")
    (loaded,) = store.list_cqs()
    assert loaded.last_result is True
    assert loaded.sparql == "ASK {}"
    assert loaded.elements == ["Reservation", "belongs to", "Customer"]
    store.delete_cq("cq-1")
    assert store.list_cqs() == []
    with pytest.raises(NotFoundError):
        store.delete_cq("cq-1")


def test_stats(store: Store) -> None:
    _source(store)
    store.add_proposal(ClassProposal(id="cls-a", label="A"))
    stats = store.stats()
    assert stats["sources"] == 1
    assert stats["chunks"] == 2
    assert stats["proposals"]["class"]["pending"] == 1
