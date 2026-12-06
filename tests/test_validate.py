from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from rdflib import Graph, Literal

from evidonto.config import ProjectSettings
from evidonto.errors import FixtureNotSupported
from evidonto.generate import build_shapes_graph, build_term_index
from evidonto.models import (
    ClassProposal,
    IndividualProposal,
    PropertyProposal,
    PropertyType,
    RuleKind,
    RuleProposal,
)
from evidonto.namespaces import XSD
from evidonto.validate import run_rule_tests, validate_data, validate_graph
from evidonto.validate.fixtures import fixtures_for, sample_literal
from evidonto.validate.runner import load_results, shape_subgraph
from evidonto.validate.shacl import check_shapes
from evidonto.workspace import Workspace

PROJECT = ProjectSettings(name="air", base_iri="https://example.org/air#", prefix="air")
INDEX_ARGS = (
    [
        ClassProposal(id="c1", label="Passenger"),
        ClassProposal(id="c2", label="Checked Bag"),
        ClassProposal(id="c3", label="Reservation"),
    ],
    [
        PropertyProposal(id="p1", label="has checked bag", domain="Passenger", range="Checked Bag"),
        PropertyProposal(
            id="p2",
            label="weight",
            domain="Checked Bag",
            range="decimal",
            property_type=PropertyType.DATATYPE,
        ),
        PropertyProposal(id="p3", label="status", domain="Reservation", range="Reservation Status"),
        PropertyProposal(
            id="p4", label="target reservation", domain="Request", range="Reservation"
        ),
    ],
    [IndividualProposal(id="i1", label="Active", class_label="Reservation Status")],
)


def _index():  # type: ignore[no-untyped-def]
    return build_term_index(PROJECT.base_iri, *INDEX_ARGS)


RULES = [
    RuleProposal(
        id="rule-bags",
        label="Passenger with at most 4 checked bags",
        rule_kind=RuleKind.CARDINALITY,
        target="Passenger",
        path=["has checked bag"],
        params={"max": 4},
    ),
    RuleProposal(
        id="rule-weight",
        label="Checked Bag requires weight",
        rule_kind=RuleKind.EXISTENCE,
        target="Checked Bag",
        path=["weight"],
    ),
    RuleProposal(
        id="rule-weight-type",
        label="Checked Bag weight is a decimal",
        rule_kind=RuleKind.DATATYPE,
        target="Checked Bag",
        path=["weight"],
    ),
    RuleProposal(
        id="rule-status",
        label="Reservation status Active",
        rule_kind=RuleKind.VALUE_IN,
        target="Reservation",
        path=["status"],
        params={"values": ["Active"]},
    ),
]


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r.id)
def test_each_fixture_behaves_as_expected(rule: RuleProposal) -> None:
    index = _index()
    shapes = build_shapes_graph(PROJECT, index, [rule])
    shape = shapes.shape_for(rule.id)
    assert shape is not None
    subgraph = shape_subgraph(shapes.graph, shape)
    fixtures = fixtures_for(rule, index)
    assert [f.case for f in fixtures] == ["pass", "violate"]
    for fixture in fixtures:
        outcome = validate_graph(fixture.graph, subgraph)
        assert outcome.conforms is fixture.expect_conforms, fixture.description


def test_cardinality_fixture_sizes() -> None:
    passing, violating = fixtures_for(RULES[0], _index())
    prop = _index().property_iri("has checked bag")
    assert len(list(passing.graph.objects(passing.focus, prop))) == 4
    assert len(list(violating.graph.objects(violating.focus, prop))) == 5


def test_minimum_only_cardinality() -> None:
    rule = RuleProposal(
        id="r",
        label="r",
        rule_kind=RuleKind.CARDINALITY,
        target="Passenger",
        path=["has checked bag"],
        params={"min": 2},
    )
    passing, violating = fixtures_for(rule, _index())
    assert "below the minimum" in violating.description
    assert (
        len(list(passing.graph.objects(passing.focus, _index().property_iri("has checked bag"))))
        == 2
    )


def test_no_fixtures_for_comparison_rules() -> None:
    rule = RuleProposal(
        id="r",
        label="r",
        rule_kind=RuleKind.COMPARISON,
        target="Checked Bag",
        path=["weight"],
        params={"operator": "<=", "value": 23},
    )
    with pytest.raises(FixtureNotSupported):
        fixtures_for(rule, _index())


@pytest.mark.xfail(
    strict=True,
    reason="the fixture generator does not build intermediate nodes for sequence paths yet",
)
def test_multi_step_value_in_fixtures() -> None:
    rule = RuleProposal(
        id="rule-cancel",
        label="Cancellation requires reservation status Active",
        rule_kind=RuleKind.VALUE_IN,
        target="Cancellation",
        path=["target reservation", "status"],
        params={"values": ["Active"]},
    )
    fixtures = fixtures_for(rule, _index())
    assert [f.case for f in fixtures] == ["pass", "violate"]


@pytest.mark.parametrize(
    ("datatype", "first", "second"),
    [
        (XSD.integer, 1, 2),
        (XSD.decimal, Decimal("10.00"), Decimal("11.00")),
        (XSD.date, date(2026, 1, 15), date(2026, 1, 16)),
    ],
)
def test_sample_literals_differ(datatype, first, second) -> None:  # type: ignore[no-untyped-def]
    assert sample_literal(datatype, 0).toPython() == first
    assert sample_literal(datatype, 1).toPython() == second


def test_sample_literal_for_unknown_datatype() -> None:
    literal = sample_literal(XSD.gYear, 2)
    assert literal == Literal("sample-2", datatype=XSD.gYear)


def test_shape_subgraph_contains_lists() -> None:
    index = _index()
    rule = RULES[3]
    shapes = build_shapes_graph(PROJECT, index, [*RULES])
    sub = shape_subgraph(shapes.graph, shapes.shape_for(rule.id))  # type: ignore[arg-type]
    assert len(sub) < len(shapes.graph)
    assert any(p.endswith("#first") for p in sub.predicates())


def test_check_shapes_accepts_generated_shapes() -> None:
    shapes = build_shapes_graph(PROJECT, _index(), RULES)
    valid, message = check_shapes(shapes.graph)
    assert valid, message


def test_check_shapes_rejects_broken_shapes() -> None:
    broken = Graph().parse(
        data="""
        @prefix sh: <http://www.w3.org/ns/shacl#> .
        @prefix ex: <https://example.org/> .
        ex:S a sh:NodeShape ; sh:property [ sh:path ex:p ; sh:minCount "many" ] .
        """,
        format="turtle",
    )
    valid, message = check_shapes(broken)
    assert not valid
    assert message


class TestOnTheExample:
    def test_rule_tests_pass(self, built_project: Workspace) -> None:
        suite = run_rule_tests(built_project)
        assert suite.shapes_valid is True
        assert suite.failed == 0
        assert suite.passed >= 10
        assert suite.ok

    def test_results_are_written_and_reloaded(self, built_project: Workspace) -> None:
        suite = run_rule_tests(built_project)
        path = built_project.output_dir / "rule-tests.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["summary"] == {
            "passed": suite.passed,
            "failed": suite.failed,
            "skipped": suite.skipped,
        }
        again = load_results(built_project)
        assert again is not None
        assert [r.status for r in again.results] == [r.status for r in suite.results]

    def test_uncompiled_rules_are_skipped(self, built_project: Workspace) -> None:
        suite = run_rule_tests(built_project)
        skipped = [r for r in suite.results if r.skipped]
        assert any("not compiled" in r.reason for r in skipped)

    def test_single_rule(self, built_project: Workspace) -> None:
        rule = next(
            r for r in built_project.store.list_proposals(kind="rule") if "4-checked" in r.id
        )
        suite = run_rule_tests(built_project, rule_ids=[rule.id], check_meta=False)
        assert {r.rule_id for r in suite.results} == {rule.id}
        assert suite.shapes_valid is None

    def test_validate_data(self, built_project: Workspace, tmp_path: Path) -> None:
        data = tmp_path / "data.ttl"
        data.write_text(
            "@prefix air: <https://example.org/airline#> .\n"
            "air:r1 a air:Reservation ; air:hasPassenger air:p1 ; air:belongsTo air:c1, air:c2 .\n"
            "air:p1 a air:Passenger .\n",
            encoding="utf-8",
        )
        outcome = validate_data(built_project, data)
        assert not outcome.conforms
        messages = " ".join(v.message for v in outcome.violations)
        assert "exactly one customer" in messages
        assert all(v.focus_node.endswith("#r1") for v in outcome.violations)

    def test_closed_world_no_inference(self, built_project: Workspace, tmp_path: Path) -> None:
        """A reservation code typed as a string literal must not turn into anything else."""
        data = tmp_path / "ok.ttl"
        data.write_text(
            "@prefix air: <https://example.org/airline#> .\n"
            "air:b1 a air:CheckedBag ; air:weight 20.5 .\n",
            encoding="utf-8",
        )
        outcome = validate_data(built_project, data)
        assert outcome.conforms, outcome.text
