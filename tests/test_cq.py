from __future__ import annotations

from evidonto.config import ProjectSettings
from evidonto.cq.generate import generate_from_vocabulary, generate_with_llm
from evidonto.cq.sparql import ask, compile_cq, run_cqs
from evidonto.generate import build_ontology_graph, build_term_index
from evidonto.models import (
    ClassProposal,
    CompetencyQuestion,
    IndividualProposal,
    PropertyProposal,
    PropertyType,
)
from evidonto.propose import ProposalContext
from evidonto.workspace import Workspace

CLASSES = [
    ClassProposal(id="c1", label="Reservation"),
    ClassProposal(id="c2", label="Customer", parent="Person"),
    ClassProposal(id="c3", label="Reservation Status"),
]
PROPERTIES = [
    PropertyProposal(id="p1", label="belongs to", domain="Reservation", range="Customer"),
    PropertyProposal(
        id="p2",
        label="booking date",
        domain="Reservation",
        range="date",
        property_type=PropertyType.DATATYPE,
    ),
    PropertyProposal(id="p3", label="orphan", domain=None, range=None),
]
INDIVIDUALS = [
    IndividualProposal(id="i1", label="Active", class_label="Reservation Status"),
    IndividualProposal(id="i2", label="Cancelled", class_label="Reservation Status"),
]
PROJECT = ProjectSettings(name="air", base_iri="https://example.org/air#")


def _built():  # type: ignore[no-untyped-def]
    index = build_term_index(PROJECT.base_iri, CLASSES, PROPERTIES, INDIVIDUALS)
    from datetime import UTC, datetime

    graph = build_ontology_graph(
        PROJECT, index, CLASSES, PROPERTIES, INDIVIDUALS, created=datetime.now(UTC)
    )
    return index, graph


def test_template_questions() -> None:
    questions = generate_from_vocabulary(CLASSES, PROPERTIES, INDIVIDUALS)
    texts = [q.question for q in questions]
    assert "Which Customer is related to a Reservation through 'belongs to'?" in texts
    assert "What is the booking date of a Reservation?" in texts
    assert "What are the possible values of Reservation Status?" in texts
    assert "Is every Customer also a Person?" in texts
    # properties without domain or range give no question
    assert not any("orphan" in t for t in texts)


def test_question_ids_are_stable() -> None:
    first = [q.id for q in generate_from_vocabulary(CLASSES, PROPERTIES, INDIVIDUALS)]
    second = [q.id for q in generate_from_vocabulary(CLASSES, PROPERTIES, INDIVIDUALS)]
    assert first == second
    assert len(set(first)) == len(first)


def test_compile_relation_question() -> None:
    index, graph = _built()
    cq = CompetencyQuestion(
        id="q", question="?", elements=["Reservation", "belongs to", "Customer"]
    )
    query, missing = compile_cq(cq, index)
    assert missing == []
    assert "rdfs:domain" in query and "rdfs:range" in query
    assert ask(graph, query)


def test_compile_attribute_question() -> None:
    index, graph = _built()
    cq = CompetencyQuestion(id="q", question="?", elements=["Reservation", "booking date"])
    query, _ = compile_cq(cq, index)
    assert ask(graph, query)


def test_wrong_direction_fails() -> None:
    index, graph = _built()
    cq = CompetencyQuestion(
        id="q", question="?", elements=["Customer", "belongs to", "Reservation"]
    )
    query, _ = compile_cq(cq, index)
    assert not ask(graph, query)


def test_missing_terms_make_the_question_fail() -> None:
    index, graph = _built()
    cq = CompetencyQuestion(id="q", question="?", elements=["Reservation", 'has "flight"'])
    query, missing = compile_cq(cq, index)
    assert missing == ['has "flight"']
    assert not ask(graph, query)


def test_generate_with_llm(fake_provider) -> None:  # type: ignore[no-untyped-def]
    provider = fake_provider(
        [
            {
                "questions": [
                    {
                        "question": " Which customer owns a reservation? ",
                        "elements": ["Reservation", "belongs to", "Customer"],
                    }
                ]
            }
        ]
    )
    context = ProposalContext.from_proposals([*CLASSES, *PROPERTIES], project="air")
    (cq,) = generate_with_llm(provider, context, limit=5)
    assert cq.question == "Which customer owns a reservation?"
    assert cq.origin == "llm"
    assert provider.calls[0]["schema_name"] == "questions"


def test_run_on_the_example(built_project: Workspace) -> None:
    from evidonto.generate.builder import select

    selection = select(built_project)
    for cq in generate_from_vocabulary(
        selection.classes, selection.properties, selection.individuals
    ):
        built_project.store.upsert_cq(cq)
    built_project.store.upsert_cq(
        CompetencyQuestion(
            id="cq-manual",
            question="Which flight status values exist?",
            elements=["Flight Status"],
            origin="manual",
        )
    )
    results = run_cqs(built_project)
    by_id = {r.question.id: r for r in results}
    assert by_id["cq-manual"].passed is False
    assert by_id["cq-manual"].missing == ["Flight Status"]
    assert sum(r.passed for r in results) == len(results) - 1
    stored = {cq.id: cq for cq in built_project.store.list_cqs()}
    assert stored["cq-manual"].last_result is False
    assert stored["cq-manual"].checked_at is not None


def test_hand_written_sparql_is_used(built_project: Workspace) -> None:
    built_project.store.upsert_cq(
        CompetencyQuestion(
            id="cq-sparql",
            question="Is there a functional property?",
            sparql="PREFIX owl: <http://www.w3.org/2002/07/owl#> ASK { ?p a owl:ObjectProperty }",
        )
    )
    (result,) = run_cqs(built_project)
    assert result.passed
    assert result.sparql.startswith("PREFIX owl:")


def test_broken_sparql_is_reported(built_project: Workspace) -> None:
    built_project.store.upsert_cq(
        CompetencyQuestion(id="cq-bad", question="?", sparql="ASK { this is not sparql")
    )
    (result,) = run_cqs(built_project)
    assert not result.passed
    assert result.error
