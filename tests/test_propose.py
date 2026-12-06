from __future__ import annotations

import pytest

from evidonto.config import Settings
from evidonto.errors import StructuredOutputError
from evidonto.ids import sha256_text
from evidonto.models import (
    Chunk,
    Citation,
    ClassProposal,
    ProposalKind,
    RuleKind,
    RuleProposal,
    Source,
    SourceKind,
    Span,
)
from evidonto.propose import (
    HeuristicBackend,
    LLMBackend,
    ProposalContext,
    ProposeOptions,
    build_backend,
    run_propose,
)
from evidonto.propose.merge import merge_key, merge_proposals
from evidonto.workspace import Workspace


def _chunk(text: str, chunk_id: str = "src-p.c000") -> Chunk:
    return Chunk(
        id=chunk_id,
        source_id="src-p",
        ordinal=0,
        text=text,
        span=Span(0, len(text)),
        token_count=40,
        sha256=sha256_text(text),
    )


SOURCE = Source(
    id="src-p",
    path="sources/p.md",
    kind=SourceKind.DOCUMENT,
    media_type="text/markdown",
    sha256="0" * 64,
    title="Policy",
)

DEFINITIONS = """Definitions

- **Customer**: a person who holds an Acme Air profile and makes reservations.
- **Payment method**: one of credit card, gift card or travel certificate, stored in the customer profile.
"""

RESERVATION_DATA = """Each reservation has a reservation code, a booking date, a cabin class and a status.
A reservation status is one of active, cancelled or flown.
A cabin class is one of basic economy, economy or business.
Each reservation belongs to exactly one customer.
A reservation includes at least one passenger and at most five passengers.
A reservation must have a payment method.
"""


def _propose(*texts: str) -> tuple[ProposalContext, list[RuleProposal]]:
    backend = HeuristicBackend()
    context = ProposalContext(project="test")
    chunks = [_chunk(text, f"src-p.c{i:03d}") for i, text in enumerate(texts)]
    for chunk in chunks:
        context.add(backend.propose_vocabulary(chunk, SOURCE, context))
    rules: list[RuleProposal] = []
    for chunk in chunks:
        rules.extend(backend.propose_rules(chunk, SOURCE, context))
    return context, rules


class TestHeuristicVocabulary:
    def test_glossary_entries_become_classes_with_parents(self) -> None:
        context, _ = _propose(DEFINITIONS)
        customer = context.find_class("Customer")
        assert customer is not None
        assert customer.parent == "Person"
        assert "holds an Acme Air profile" in customer.description

    def test_enumerations_become_subclasses(self) -> None:
        context, _ = _propose(DEFINITIONS)
        for label in ("Credit Card", "Gift Card", "Travel Certificate"):
            cls = context.find_class(label)
            assert cls is not None, label
            assert cls.parent == "Payment Method"

    def test_states_become_individuals(self) -> None:
        context, _ = _propose(RESERVATION_DATA)
        assert {i.label for i in context.individuals_of("Reservation Status")} == {
            "Active",
            "Cancelled",
            "Flown",
        }
        assert {i.label for i in context.individuals_of("Cabin Class")} == {
            "Basic Economy",
            "Economy",
            "Business",
        }

    def test_attributes_and_relations(self) -> None:
        context, _ = _propose(RESERVATION_DATA)
        code = context.find_property("reservation code")
        assert code is not None and code.domain == "Reservation" and code.range == "string"
        booking = context.find_property("booking date")
        assert booking is not None and booking.range == "date"
        owner = context.find_property("belongs to")
        assert owner is not None and (owner.domain, owner.range) == ("Reservation", "Customer")

    def test_every_element_cites_its_sentence(self) -> None:
        context, _ = _propose(RESERVATION_DATA)
        for proposal in [
            *context.classes.values(),
            *context.properties.values(),
            *context.individuals.values(),
        ]:
            assert proposal.citations, proposal.label
            for citation in proposal.citations:
                assert citation.quote in RESERVATION_DATA


class TestHeuristicRules:
    def test_cardinality(self) -> None:
        _, rules = _propose(RESERVATION_DATA)
        by_label = {r.label: r for r in rules}
        exactly_one = by_label["Reservation with exactly 1 customer"]
        assert exactly_one.rule_kind is RuleKind.CARDINALITY
        assert exactly_one.params == {"min": 1, "max": 1}
        assert exactly_one.path == ["belongs to"]
        passengers = by_label["Reservation with 1-5 passengers"]
        assert passengers.params == {"min": 1, "max": 5}

    def test_existence(self) -> None:
        _, rules = _propose(RESERVATION_DATA)
        rule = next(r for r in rules if r.rule_kind is RuleKind.EXISTENCE)
        assert rule.target == "Reservation"
        assert rule.path == ["has payment method"]

    def test_value_in_through_the_request(self) -> None:
        _, rules = _propose(
            RESERVATION_DATA, "A reservation can only be cancelled when its status is active."
        )
        rule = next(r for r in rules if r.rule_kind is RuleKind.VALUE_IN)
        assert rule.target == "Cancellation"
        assert rule.path == ["target reservation", "status"]
        assert rule.params["values"] == ["Active"]

    def test_negative_value_in_lists_the_allowed_values(self) -> None:
        _, rules = _propose(RESERVATION_DATA, "A basic economy reservation cannot be modified.")
        rule = next(r for r in rules if r.rule_kind is RuleKind.VALUE_IN)
        assert rule.target == "Modification"
        assert rule.params["excluded"] == ["Basic Economy"]
        assert sorted(rule.params["values"]) == ["Business", "Economy"]

    def test_comparison(self) -> None:
        _, rules = _propose(
            "Each checked bag has a weight in kilograms.\nA checked bag must not weigh more than 23 kilograms.\n"
        )
        rule = next(r for r in rules if r.rule_kind is RuleKind.COMPARISON)
        assert rule.params == {"operator": "<=", "value": 23, "unit": "kilograms"}
        assert rule.path == ["weight"]

    def test_unrecognized_obligations_become_business_rules(self) -> None:
        _, rules = _propose(
            RESERVATION_DATA,
            "The agent must confirm the changes with the customer before updating a reservation.",
        )
        business = [r for r in rules if r.rule_kind is RuleKind.BUSINESS]
        assert business
        assert all(r.confidence is not None and r.confidence < 0.5 for r in business)


class TestLLMBackend:
    def test_vocabulary(self, fake_provider) -> None:  # type: ignore[no-untyped-def]
        provider = fake_provider(
            [
                {
                    "classes": [
                        {
                            "label": "Reservation",
                            "description": "A booking.",
                            "citations": [{"chunk_id": "src-p.c000", "quote": "Each reservation"}],
                        },
                        {"label": " Travel Certificate ", "parent": "Payment Method"},
                    ],
                    "properties": [
                        {
                            "label": "booking date",
                            "domain": "Reservation",
                            "range": "date",
                            "kind": "datatype",
                        }
                    ],
                    "individuals": [{"label": "Active", "class_label": "Reservation Status"}],
                }
            ]
        )
        backend = LLMBackend(provider, temperature=0.0)
        draft = backend.propose_vocabulary(
            _chunk(RESERVATION_DATA), SOURCE, ProposalContext(project="t")
        )
        assert [c.label for c in draft.classes] == ["Reservation", "Travel Certificate"]
        assert draft.classes[0].citations == [Citation("src-p.c000", "Each reservation")]
        assert draft.properties[0].property_type.value == "datatype"
        assert draft.individuals[0].class_label == "Reservation Status"
        call = provider.calls[0]
        assert call["schema_name"] == "vocabulary"
        assert "src-p.c000" in call["messages"][-1].content
        assert backend.requests == 1
        assert backend.usage.total_tokens == 120

    def test_rules(self, fake_provider) -> None:  # type: ignore[no-untyped-def]
        provider = fake_provider(
            [
                {
                    "rules": [
                        {
                            "label": "Reservation with at most 5 passengers",
                            "statement": "A reservation has at most five passengers.",
                            "rule_kind": "cardinality",
                            "target_class": "Reservation",
                            "path": ["has passenger", " "],
                            "params": {"max": 5},
                            "citations": [{"chunk_id": "", "quote": "at most five passengers"}],
                        }
                    ]
                }
            ]
        )
        rules = LLMBackend(provider).propose_rules(
            _chunk(RESERVATION_DATA), SOURCE, ProposalContext()
        )
        (rule,) = rules
        assert rule.path == ["has passenger"]
        assert rule.message == "A reservation has at most five passengers."
        # an empty chunk id falls back to the chunk being processed
        assert rule.citations[0].chunk_id == "src-p.c000"

    def test_bad_output(self, fake_provider) -> None:  # type: ignore[no-untyped-def]
        backend = LLMBackend(fake_provider(["no json here"]))
        with pytest.raises(StructuredOutputError):
            backend.propose_rules(_chunk("x"), SOURCE, ProposalContext())


class TestMerge:
    def test_same_kind_and_label_merge(self) -> None:
        a = ClassProposal(
            id="cls-a",
            label="Checked Bag",
            citations=[Citation("c1", "a checked bag")],
            confidence=0.4,
        )
        b = ClassProposal(
            id="cls-b",
            label="checked bags",
            parent="Bag",
            citations=[Citation("c2", "checked bags")],
            confidence=0.8,
        )
        (merged,) = merge_proposals([a, b])
        assert merged.id == "cls-a"
        assert {c.chunk_id for c in merged.citations} == {"c1", "c2"}
        assert merged.confidence == 0.8
        assert isinstance(merged, ClassProposal) and merged.parent == "Bag"

    def test_different_kinds_stay_apart(self) -> None:
        cls = ClassProposal(id="cls-x", label="Status")
        rule = RuleProposal(id="rule-x", label="Status")
        assert merge_key(cls) != merge_key(rule)
        assert len(merge_proposals([cls, rule])) == 2


class TestPipeline:
    def test_heuristic_is_the_default_backend(self) -> None:
        assert isinstance(build_backend(Settings()), HeuristicBackend)

    def test_run_on_the_example(self, ingested_project: Workspace) -> None:
        report = run_propose(ingested_project, ProposeOptions())
        assert report.chunks == ingested_project.store.count_chunks()
        assert report.new[ProposalKind.CLASS.value] >= 15
        assert report.new[ProposalKind.RULE.value] >= 15
        assert not report.errors
        stored = ingested_project.store.list_proposals()
        assert len(stored) == report.total_new
        assert all(p.run_id == report.run_id for p in stored)

    def test_rerun_does_not_duplicate(self, proposed_project: Workspace) -> None:
        before = {p.id: len(p.citations) for p in proposed_project.store.list_proposals()}
        report = run_propose(proposed_project, ProposeOptions())
        proposals = proposed_project.store.list_proposals()
        after = {p.id: len(p.citations) for p in proposals}
        assert report.new.get(ProposalKind.RULE.value, 0) == 0
        assert len(after) == len(before) + report.total_new
        # known proposals keep their evidence and never repeat a citation
        assert all(after[pid] >= count for pid, count in before.items())
        for proposal in proposals:
            keys = [c.key() for c in proposal.citations]
            assert len(keys) == len(set(keys)), proposal.id

    def test_dry_run_stores_nothing(self, ingested_project: Workspace) -> None:
        report = run_propose(ingested_project, ProposeOptions(dry_run=True))
        assert report.proposals
        assert ingested_project.store.list_proposals() == []

    def test_only_vocabulary(self, ingested_project: Workspace) -> None:
        run_propose(ingested_project, ProposeOptions(only="vocabulary"))
        kinds = {p.kind for p in ingested_project.store.list_proposals()}
        assert ProposalKind.RULE not in kinds

    def test_source_filter_and_limit(self, ingested_project: Workspace) -> None:
        source = next(s for s in ingested_project.store.list_sources() if s.path.endswith(".vtt"))
        report = run_propose(ingested_project, ProposeOptions(source_ids=[source.id], limit=1))
        assert report.chunks == 1

    def test_llm_errors_are_collected(self, ingested_project: Workspace, fake_provider) -> None:  # type: ignore[no-untyped-def]
        backend = LLMBackend(fake_provider(["not json"] * 100))
        report = run_propose(ingested_project, ProposeOptions(limit=2), backend=backend)
        assert len(report.errors) == 4
        assert report.total_new == 0
