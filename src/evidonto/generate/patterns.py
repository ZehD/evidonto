"""Rule patterns: how each kind of atomic rule becomes SHACL.

Every rule becomes one ``sh:NodeShape`` that targets the rule's class and holds one property
shape with the constraint. Keeping one node shape per rule lets validation results point back
to exactly one rule, and lets the test runner validate each rule in isolation.

========================  ====================================================
rule kind                 SHACL
========================  ====================================================
existence                 ``sh:minCount 1`` (+ ``sh:class`` for object ranges)
cardinality               ``sh:minCount`` / ``sh:maxCount``
value_in                  ``sh:in ( ... )``
datatype                  ``sh:datatype``
relational, comparison,   not compiled yet: reported as unsupported and left to
business                  a hand-written SHACL-SPARQL constraint
========================  ====================================================
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.collection import Collection
from rdflib.term import Node

from evidonto.errors import UnsupportedRulePattern
from evidonto.generate.ontology import TermIndex
from evidonto.models import PropertyType, RuleKind, RuleProposal, Severity
from evidonto.namespaces import EVO, RDF, RDFS, SH, datatype_for

SEVERITIES = {
    Severity.VIOLATION: SH.Violation,
    Severity.WARNING: SH.Warning,
    Severity.INFO: SH.Info,
}


@dataclass
class CompiledRule:
    rule_id: str
    shape: URIRef
    property_shape: Node
    pattern: str


Compiler = Callable[[RuleProposal, TermIndex, Graph, Node], None]

_COMPILERS: dict[RuleKind, Compiler] = {}


def pattern(kind: RuleKind) -> Callable[[Compiler], Compiler]:
    def register(func: Compiler) -> Compiler:
        _COMPILERS[kind] = func
        return func

    return register


def supported_kinds() -> list[RuleKind]:
    return list(_COMPILERS)


def compile_rule(
    rule: RuleProposal, index: TermIndex, graph: Graph, shapes: Namespace, *, language: str = "en"
) -> CompiledRule:
    """Add the shape for ``rule`` to ``graph``; raise :class:`UnsupportedRulePattern` if impossible."""
    compiler = _COMPILERS.get(rule.rule_kind)
    if compiler is None:
        raise UnsupportedRulePattern(
            rule.id, f"{rule.rule_kind} rules are not compiled to SHACL yet"
        )
    if not rule.target:
        raise UnsupportedRulePattern(rule.id, "the rule has no target class")
    if not rule.path:
        raise UnsupportedRulePattern(rule.id, "the rule has no property path")

    shape = shapes[rule.id]
    graph.add((shape, RDF.type, SH.NodeShape))
    graph.add((shape, SH.targetClass, index.class_iri(rule.target)))
    graph.add((shape, RDFS.label, Literal(rule.label, lang=language)))
    graph.add((shape, EVO.ruleId, Literal(rule.id)))
    if rule.statement:
        graph.add((shape, RDFS.comment, Literal(rule.statement, lang=language)))

    property_shape = BNode()
    graph.add((shape, SH.property, property_shape))
    graph.add((property_shape, SH.path, path_node(rule.path, index, graph)))
    graph.add((property_shape, SH.name, Literal(rule.label, lang=language)))
    graph.add((property_shape, SH.severity, SEVERITIES[rule.severity]))
    if rule.message:
        graph.add((property_shape, SH.message, Literal(rule.message, lang=language)))

    compiler(rule, index, graph, property_shape)
    return CompiledRule(
        rule_id=rule.id, shape=shape, property_shape=property_shape, pattern=rule.rule_kind.value
    )


def path_node(path: list[str], index: TermIndex, graph: Graph) -> Node:
    """A single property IRI, or an RDF list for a sequence path."""
    iris = [index.property_iri(label) for label in path]
    if len(iris) == 1:
        return iris[0]
    head = BNode()
    Collection(graph, head, list(iris))
    return head


def last_property(rule: RuleProposal, index: TermIndex) -> URIRef:
    return index.property_iri(rule.path[-1])


def _int_param(rule: RuleProposal, name: str) -> int | None:
    value = rule.params.get(name)
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise UnsupportedRulePattern(
            rule.id, f"parameter {name}={value!r} is not an integer"
        ) from exc


@pattern(RuleKind.EXISTENCE)
def _existence(rule: RuleProposal, index: TermIndex, graph: Graph, node: Node) -> None:
    graph.add((node, SH.minCount, Literal(1)))
    prop = last_property(rule, index)
    if index.property_types.get(prop) == PropertyType.OBJECT and prop in index.property_ranges:
        graph.add((node, SH["class"], index.property_ranges[prop]))


@pattern(RuleKind.CARDINALITY)
def _cardinality(rule: RuleProposal, index: TermIndex, graph: Graph, node: Node) -> None:
    minimum = _int_param(rule, "min")
    maximum = _int_param(rule, "max")
    if minimum is None and maximum is None:
        raise UnsupportedRulePattern(rule.id, "cardinality rule without min or max")
    if minimum is not None:
        graph.add((node, SH.minCount, Literal(minimum)))
    if maximum is not None:
        graph.add((node, SH.maxCount, Literal(maximum)))


@pattern(RuleKind.VALUE_IN)
def _value_in(rule: RuleProposal, index: TermIndex, graph: Graph, node: Node) -> None:
    values = rule.params.get("values") or []
    if isinstance(values, str):
        values = [v.strip() for v in values.split(",") if v.strip()]
    if not values:
        raise UnsupportedRulePattern(rule.id, "value_in rule without values")
    members: list[Node] = []
    for value in values:
        members.append(index.individual_iri(str(value)))
    head = BNode()
    Collection(graph, head, members)
    graph.add((node, SH["in"], head))


@pattern(RuleKind.DATATYPE)
def _datatype(rule: RuleProposal, index: TermIndex, graph: Graph, node: Node) -> None:
    name = rule.params.get("datatype")
    if not name:
        prop = last_property(rule, index)
        if index.property_types.get(prop) != PropertyType.DATATYPE:
            raise UnsupportedRulePattern(rule.id, "datatype rule without a datatype")
        graph.add((node, SH.datatype, index.property_ranges[prop]))
        return
    graph.add((node, SH.datatype, datatype_for(str(name))))
