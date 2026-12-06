"""Test data for rules: one graph that satisfies a rule and one that violates it.

The fixtures are the smallest data that exercises the rule: a focus node of the target class
and, depending on the rule kind, zero, one or several values on the rule's property. They are
validated against the rule's shape alone, so each rule is tested in isolation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal as TypingLiteral

from rdflib import Graph, Literal, URIRef
from rdflib.term import Node

from evidonto.errors import FixtureNotSupported
from evidonto.generate.ontology import TermIndex
from evidonto.models import PropertyType, RuleKind, RuleProposal
from evidonto.namespaces import RDF, TEST, XSD, datatype_for

Case = TypingLiteral["pass", "violate"]

SAMPLE_VALUES: dict[URIRef, Literal] = {
    XSD.string: Literal("sample"),
    XSD.integer: Literal(1, datatype=XSD.integer),
    XSD.nonNegativeInteger: Literal(1, datatype=XSD.nonNegativeInteger),
    XSD.decimal: Literal(Decimal("10.00"), datatype=XSD.decimal),
    XSD.double: Literal(1.5, datatype=XSD.double),
    XSD.boolean: Literal(True),
    XSD.date: Literal(date(2026, 1, 15)),
    XSD.dateTime: Literal(datetime(2026, 1, 15, 9, 30)),
    XSD.anyURI: Literal("https://example.org/", datatype=XSD.anyURI),
}


@dataclass
class RuleFixture:
    rule_id: str
    case: Case
    graph: Graph
    focus: URIRef
    description: str

    @property
    def expect_conforms(self) -> bool:
        return self.case == "pass"


def fixtures_for(rule: RuleProposal, index: TermIndex) -> list[RuleFixture]:
    if not rule.path:
        raise FixtureNotSupported(f"{rule.id}: the rule has no path")
    if len(rule.path) > 1:
        raise FixtureNotSupported(
            f"{rule.id}: multi-step paths are not supported by the fixture generator yet"
        )
    builder = _BUILDERS.get(rule.rule_kind)
    if builder is None:
        raise FixtureNotSupported(f"{rule.id}: no fixtures for {rule.rule_kind} rules")
    return builder(rule, index)


# ------------------------------------------------------------------ helpers


def _graph() -> Graph:
    graph = Graph()
    graph.bind("test", TEST)
    return graph


def _focus(rule: RuleProposal, index: TermIndex, graph: Graph, case: Case) -> URIRef:
    node = TEST[f"{rule.id}/{case}/focus"]
    graph.add((node, RDF.type, index.class_iri(rule.target)))
    return node


def sample_literal(datatype: URIRef, n: int = 0) -> Literal:
    """The ``n``-th sample literal of ``datatype``; different ``n`` give different values."""
    if datatype in (XSD.integer, XSD.nonNegativeInteger):
        return Literal(n + 1, datatype=datatype)
    if datatype == XSD.decimal:
        return Literal(Decimal("10.00") + n, datatype=XSD.decimal)
    if datatype == XSD.date:
        return Literal(date(2026, 1, 15) + timedelta(days=n))
    if datatype == XSD.dateTime:
        return Literal(datetime(2026, 1, 15, 9, 30) + timedelta(hours=n))
    if datatype == XSD.boolean:
        return Literal(n % 2 == 0)
    if n == 0 and datatype in SAMPLE_VALUES:
        return SAMPLE_VALUES[datatype]
    return Literal(f"sample-{n}", datatype=datatype)


def _value(rule: RuleProposal, index: TermIndex, graph: Graph, case: Case, n: int) -> Node:
    prop = index.property_iri(rule.path[-1])
    if index.property_types.get(prop) == PropertyType.DATATYPE:
        return sample_literal(index.property_ranges.get(prop, XSD.string), n)
    node = TEST[f"{rule.id}/{case}/value-{n}"]
    range_class = index.property_ranges.get(prop)
    if range_class is not None:
        graph.add((node, RDF.type, range_class))
    return node


def _with_values(
    rule: RuleProposal, index: TermIndex, case: Case, count: int, description: str
) -> RuleFixture:
    graph = _graph()
    focus = _focus(rule, index, graph, case)
    prop = index.property_iri(rule.path[-1])
    for n in range(count):
        graph.add((focus, prop, _value(rule, index, graph, case, n)))
    return RuleFixture(rule.id, case, graph, focus, description)


# ------------------------------------------------------------------ builders per rule kind


def _existence(rule: RuleProposal, index: TermIndex) -> list[RuleFixture]:
    return [
        _with_values(rule, index, "pass", 1, f"a {rule.target} with one {rule.path[-1]}"),
        _with_values(rule, index, "violate", 0, f"a {rule.target} without {rule.path[-1]}"),
    ]


def _cardinality(rule: RuleProposal, index: TermIndex) -> list[RuleFixture]:
    minimum = rule.params.get("min")
    maximum = rule.params.get("max")
    minimum = int(minimum) if minimum is not None else None
    maximum = int(maximum) if maximum is not None else None
    passing = minimum if minimum is not None else maximum
    fixtures = [_with_values(rule, index, "pass", passing or 0, f"{passing} value(s)")]
    if maximum is not None:
        fixtures.append(
            _with_values(
                rule, index, "violate", maximum + 1, f"{maximum + 1} value(s), above the maximum"
            )
        )
    elif minimum:
        fixtures.append(
            _with_values(
                rule, index, "violate", minimum - 1, f"{minimum - 1} value(s), below the minimum"
            )
        )
    return fixtures


def _value_in(rule: RuleProposal, index: TermIndex) -> list[RuleFixture]:
    values = rule.params.get("values") or []
    if isinstance(values, str):
        values = [v.strip() for v in values.split(",") if v.strip()]
    if not values:
        raise FixtureNotSupported(f"{rule.id}: value_in rule without values")
    prop = index.property_iri(rule.path[-1])

    passing = _graph()
    focus = _focus(rule, index, passing, "pass")
    allowed = index.individual_iri(str(values[0]))
    passing.add((focus, prop, allowed))

    violating = _graph()
    bad_focus = _focus(rule, index, violating, "violate")
    outsider = TEST[f"{rule.id}/violate/not-allowed"]
    range_class = index.property_ranges.get(prop)
    if range_class is not None:
        violating.add((outsider, RDF.type, range_class))
    violating.add((bad_focus, prop, outsider))
    return [
        RuleFixture(rule.id, "pass", passing, focus, f"value {values[0]} is allowed"),
        RuleFixture(rule.id, "violate", violating, bad_focus, "a value outside the allowed list"),
    ]


def _datatype(rule: RuleProposal, index: TermIndex) -> list[RuleFixture]:
    name = rule.params.get("datatype")
    prop = index.property_iri(rule.path[-1])
    datatype = datatype_for(str(name)) if name else index.property_ranges.get(prop, XSD.string)
    good = SAMPLE_VALUES.get(datatype, Literal("sample", datatype=datatype))
    bad = Literal(42) if datatype == XSD.string else Literal("not a valid value")

    passing = _graph()
    focus = _focus(rule, index, passing, "pass")
    passing.add((focus, prop, good))
    violating = _graph()
    bad_focus = _focus(rule, index, violating, "violate")
    violating.add((bad_focus, prop, bad))
    return [
        RuleFixture(rule.id, "pass", passing, focus, f"a {datatype.split('#')[-1]} value"),
        RuleFixture(rule.id, "violate", violating, bad_focus, "a value of another datatype"),
    ]


_BUILDERS = {
    RuleKind.EXISTENCE: _existence,
    RuleKind.CARDINALITY: _cardinality,
    RuleKind.VALUE_IN: _value_in,
    RuleKind.DATATYPE: _datatype,
}
