from __future__ import annotations

from datetime import UTC, datetime

import pytest
from rdflib import Graph, Literal
from rdflib.collection import Collection

from evidonto.config import ProjectSettings
from evidonto.errors import BuildNotFoundError, UnsupportedRulePattern
from evidonto.generate import (
    build_ontology_graph,
    build_project,
    build_shapes_graph,
    build_term_index,
    load_build,
)
from evidonto.generate.patterns import compile_rule, supported_kinds
from evidonto.generate.shapes import shapes_by_rule
from evidonto.models import (
    ClassProposal,
    IndividualProposal,
    PropertyProposal,
    PropertyType,
    RuleKind,
    RuleProposal,
)
from evidonto.namespaces import EVO, OWL, PROV, RDF, RDFS, SH, XSD, shapes_namespace
from evidonto.workspace import Workspace

PROJECT = ProjectSettings(name="air", base_iri="https://example.org/air#", prefix="air")
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

CLASSES = [
    ClassProposal(id="cls-reservation", label="Reservation", description="A booking."),
    ClassProposal(id="cls-customer", label="Customer", parent="Person"),
    ClassProposal(id="cls-reservation-status", label="Reservation Status"),
    ClassProposal(id="cls-cancellation", label="Cancellation", parent="Request"),
]
PROPERTIES = [
    PropertyProposal(
        id="prop-belongs-to", label="belongs to", domain="Reservation", range="Customer"
    ),
    PropertyProposal(
        id="prop-status",
        label="status",
        domain="Reservation",
        range="Reservation Status",
        functional=True,
    ),
    PropertyProposal(
        id="prop-booking-date",
        label="booking date",
        domain="Reservation",
        range="date",
        property_type=PropertyType.DATATYPE,
    ),
    PropertyProposal(
        id="prop-target-reservation",
        label="target reservation",
        domain="Request",
        range="Reservation",
    ),
]
INDIVIDUALS = [
    IndividualProposal(id="ind-active", label="Active", class_label="Reservation Status"),
    IndividualProposal(id="ind-cancelled", label="Cancelled", class_label="Reservation Status"),
]


def _index():  # type: ignore[no-untyped-def]
    return build_term_index(PROJECT.base_iri, CLASSES, PROPERTIES, INDIVIDUALS)


def _ontology() -> Graph:
    return build_ontology_graph(PROJECT, _index(), CLASSES, PROPERTIES, INDIVIDUALS, created=NOW)


def _rule(kind: RuleKind, **kwargs: object) -> RuleProposal:
    defaults: dict[str, object] = {
        "id": f"rule-{kind.value}",
        "label": f"{kind.value} rule",
        "rule_kind": kind,
        "target": "Reservation",
    }
    defaults.update(kwargs)
    return RuleProposal(**defaults)  # type: ignore[arg-type]


class TestTermIndex:
    def test_lookup_is_lenient(self) -> None:
        index = _index()
        assert index.class_iri("reservation statuses") == index.class_iri("Reservation Status")
        assert (
            str(index.class_iri("Reservation Status"))
            == "https://example.org/air#ReservationStatus"
        )
        assert str(index.property_iri("belongs to")) == "https://example.org/air#belongsTo"
        assert str(index.individual_iri("Active")) == "https://example.org/air#Active"

    def test_ranges_and_domains(self) -> None:
        index = _index()
        assert index.property_ranges[index.property_iri("booking date")] == XSD.date
        assert index.property_ranges[index.property_iri("status")] == index.class_iri(
            "Reservation Status"
        )
        assert index.property_domains[index.property_iri("belongs to")] == index.class_iri(
            "Reservation"
        )

    def test_proposal_ids_are_tracked(self) -> None:
        index = _index()
        assert index.proposals[index.class_iri("Customer")] == "cls-customer"


class TestOntologyGraph:
    def test_header(self) -> None:
        graph = _ontology()
        ontology = next(graph.subjects(RDF.type, OWL.Ontology))
        assert str(ontology) == "https://example.org/air"
        assert graph.value(ontology, OWL.versionInfo) == Literal("0.1.0")

    def test_classes_and_hierarchy(self) -> None:
        graph = _ontology()
        index = _index()
        customer = index.class_iri("Customer")
        assert (customer, RDF.type, OWL.Class) in graph
        assert (customer, RDFS.subClassOf, index.class_iri("Person")) in graph
        # a parent that was not proposed is still declared as a class
        assert (index.class_iri("Person"), RDF.type, OWL.Class) in graph
        assert graph.value(index.class_iri("Reservation"), RDFS.comment) == Literal(
            "A booking.", lang="en"
        )

    def test_properties(self) -> None:
        graph = _ontology()
        index = _index()
        status = index.property_iri("status")
        assert (status, RDF.type, OWL.ObjectProperty) in graph
        assert (status, RDF.type, OWL.FunctionalProperty) in graph
        booking = index.property_iri("booking date")
        assert (booking, RDF.type, OWL.DatatypeProperty) in graph
        assert (booking, RDFS.range, XSD.date) in graph

    def test_individuals(self) -> None:
        graph = _ontology()
        index = _index()
        active = index.individual_iri("Active")
        assert (active, RDF.type, OWL.NamedIndividual) in graph
        assert (active, RDF.type, index.class_iri("Reservation Status")) in graph

    def test_every_element_links_to_its_proposal(self) -> None:
        graph = _ontology()
        assert len(set(graph.objects(None, EVO.proposal))) == len(CLASSES) + len(PROPERTIES) + len(
            INDIVIDUALS
        )

    def test_turtle_round_trip(self) -> None:
        graph = _ontology()
        again = Graph().parse(data=graph.serialize(format="turtle"), format="turtle")
        assert len(again) == len(graph)


class TestPatterns:
    def _compile(self, rule: RuleProposal) -> tuple[Graph, object]:
        graph = Graph()
        compiled = compile_rule(rule, _index(), graph, shapes_namespace(PROJECT.base_iri))
        return graph, compiled

    def test_supported_kinds(self) -> None:
        assert set(supported_kinds()) == {
            RuleKind.EXISTENCE,
            RuleKind.CARDINALITY,
            RuleKind.VALUE_IN,
            RuleKind.DATATYPE,
        }

    def test_shape_header(self) -> None:
        rule = _rule(
            RuleKind.EXISTENCE,
            path=["belongs to"],
            statement="Each reservation belongs to a customer.",
        )
        graph, compiled = self._compile(rule)
        shape = compiled.shape  # type: ignore[attr-defined]
        assert str(shape) == "https://example.org/air/shapes#rule-existence"
        assert (shape, RDF.type, SH.NodeShape) in graph
        assert (shape, SH.targetClass, _index().class_iri("Reservation")) in graph
        assert graph.value(shape, EVO.ruleId) == Literal("rule-existence")

    def test_existence_adds_class_constraint(self) -> None:
        graph, compiled = self._compile(_rule(RuleKind.EXISTENCE, path=["belongs to"]))
        node = compiled.property_shape  # type: ignore[attr-defined]
        assert graph.value(node, SH.minCount) == Literal(1)
        assert graph.value(node, SH["class"]) == _index().class_iri("Customer")

    def test_cardinality(self) -> None:
        graph, compiled = self._compile(
            _rule(RuleKind.CARDINALITY, path=["belongs to"], params={"min": 1, "max": 1})
        )
        node = compiled.property_shape  # type: ignore[attr-defined]
        assert graph.value(node, SH.minCount) == Literal(1)
        assert graph.value(node, SH.maxCount) == Literal(1)

    def test_cardinality_needs_a_bound(self) -> None:
        with pytest.raises(UnsupportedRulePattern, match="without min or max"):
            self._compile(_rule(RuleKind.CARDINALITY, path=["belongs to"]))

    def test_value_in_with_sequence_path(self) -> None:
        rule = _rule(
            RuleKind.VALUE_IN,
            target="Cancellation",
            path=["target reservation", "status"],
            params={"values": ["Active"]},
        )
        graph, compiled = self._compile(rule)
        node = compiled.property_shape  # type: ignore[attr-defined]
        index = _index()
        path = list(Collection(graph, graph.value(node, SH.path)))
        assert path == [index.property_iri("target reservation"), index.property_iri("status")]
        assert list(Collection(graph, graph.value(node, SH["in"]))) == [
            index.individual_iri("Active")
        ]

    def test_value_in_accepts_comma_separated_values(self) -> None:
        rule = _rule(RuleKind.VALUE_IN, path=["status"], params={"values": "Active, Cancelled"})
        graph, compiled = self._compile(rule)
        members = list(Collection(graph, graph.value(compiled.property_shape, SH["in"])))  # type: ignore[attr-defined]
        assert len(members) == 2

    def test_datatype_from_the_property_range(self) -> None:
        graph, compiled = self._compile(_rule(RuleKind.DATATYPE, path=["booking date"]))
        assert graph.value(compiled.property_shape, SH.datatype) == XSD.date  # type: ignore[attr-defined]

    @pytest.mark.parametrize("kind", [RuleKind.COMPARISON, RuleKind.BUSINESS])
    def test_unsupported_kinds(self, kind: RuleKind) -> None:
        with pytest.raises(UnsupportedRulePattern, match="not compiled"):
            self._compile(_rule(kind, path=["booking date"]))

    def test_rule_without_path(self) -> None:
        with pytest.raises(UnsupportedRulePattern, match="no property path"):
            self._compile(_rule(RuleKind.EXISTENCE))

    @pytest.mark.xfail(
        strict=True, reason="relational rules need sh:equals/sh:disjoint over two paths (planned)"
    )
    def test_relational_rule_compiles(self) -> None:
        rule = _rule(
            RuleKind.RELATIONAL,
            target="Cancellation",
            path=["target reservation", "belongs to"],
            params={"equals": ["requested by"]},
        )
        graph, compiled = self._compile(rule)
        assert graph.value(compiled.property_shape, SH.equals) is not None  # type: ignore[attr-defined]


class TestShapesGraph:
    def test_compiled_and_skipped(self) -> None:
        rules = [
            _rule(RuleKind.EXISTENCE, id="rule-a", path=["belongs to"]),
            _rule(RuleKind.BUSINESS, id="rule-b"),
        ]
        result = build_shapes_graph(PROJECT, _index(), rules)
        assert set(result.compiled) == {"rule-a"}
        assert set(result.skipped) == {"rule-b"}
        assert result.shape_for("rule-a") is not None
        assert result.shape_for("rule-b") is None

    def test_shapes_by_rule_reads_back(self) -> None:
        result = build_shapes_graph(
            PROJECT, _index(), [_rule(RuleKind.EXISTENCE, id="rule-a", path=["belongs to"])]
        )
        reread = Graph().parse(data=result.graph.serialize(format="turtle"), format="turtle")
        assert set(shapes_by_rule(reread)) == {"rule-a"}


class TestBuildProject:
    def test_build_writes_three_files(self, built_project: Workspace) -> None:
        out = built_project.output_dir
        for name in ("ontology.ttl", "shapes.ttl", "provenance.ttl"):
            text = (out / name).read_text(encoding="utf-8")
            assert text.startswith("# ")
            assert "Generated by evidonto" in text

    def test_load_build(self, built_project: Workspace) -> None:
        ontology, shapes = load_build(built_project)
        assert len(ontology) > 100
        assert set(shapes.subjects(RDF.type, SH.NodeShape))

    def test_load_build_without_build(self, proposed_project: Workspace) -> None:
        with pytest.raises(BuildNotFoundError):
            load_build(proposed_project)

    def test_counts_and_run(self, built_project: Workspace) -> None:
        result = build_project(built_project)
        assert result.counts["classes"] >= 15
        assert result.counts["shapes"] + result.counts["rules_skipped"] == result.counts["rules"]
        run = built_project.store.last_run("build")
        assert run is not None and run.id == result.run_id
        assert run.stats["counts"] == result.counts

    def test_nothing_accepted_builds_an_empty_ontology(self, proposed_project: Workspace) -> None:
        result = build_project(proposed_project)
        assert result.counts["classes"] == 0
        assert result.counts["shapes"] == 0

    def test_include_pending(self, proposed_project: Workspace) -> None:
        result = build_project(proposed_project, include_pending=True)
        assert result.counts["classes"] > 0

    def test_provenance_links_elements_to_evidence(self, built_project: Workspace) -> None:
        result = build_project(built_project)
        provenance = Graph().parse(result.provenance_path)
        reservation = result.index.class_iri("Reservation")
        evidence = set(provenance.objects(reservation, PROV.wasDerivedFrom))
        assert evidence
        chunk = next(iter(evidence))
        assert provenance.value(chunk, EVO.location) is not None
        source = provenance.value(chunk, PROV.wasDerivedFrom)
        assert provenance.value(source, EVO.sha256) is not None
        quotes = [str(q) for q in provenance.objects(None, EVO.quote)]
        assert any("reservation" in q.lower() for q in quotes)
