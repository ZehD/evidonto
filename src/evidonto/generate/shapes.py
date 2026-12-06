"""SHACL shapes graph from accepted rule proposals."""

from __future__ import annotations

from dataclasses import dataclass, field

from rdflib import Graph, URIRef

from evidonto.config import ProjectSettings
from evidonto.errors import UnsupportedRulePattern
from evidonto.generate.ontology import TermIndex
from evidonto.generate.patterns import CompiledRule, compile_rule
from evidonto.log import get_logger
from evidonto.models import RuleProposal
from evidonto.namespaces import EVO, bind_common, shapes_namespace

log = get_logger(__name__)


@dataclass
class ShapesResult:
    graph: Graph
    compiled: dict[str, CompiledRule] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)

    def shape_for(self, rule_id: str) -> URIRef | None:
        compiled = self.compiled.get(rule_id)
        return compiled.shape if compiled else None


def build_shapes_graph(
    project: ProjectSettings, index: TermIndex, rules: list[RuleProposal]
) -> ShapesResult:
    graph = bind_common(Graph(), project.prefix, project.base_iri)
    shapes = shapes_namespace(project.base_iri)
    graph.bind("shape", shapes)
    result = ShapesResult(graph=graph)
    for rule in sorted(rules, key=lambda r: r.id):
        try:
            result.compiled[rule.id] = compile_rule(
                rule, index, graph, shapes, language=project.language
            )
        except UnsupportedRulePattern as exc:
            log.info("rule %s not compiled: %s", rule.id, exc.reason)
            result.skipped[rule.id] = exc.reason
    return result


def shapes_by_rule(graph: Graph) -> dict[str, URIRef]:
    """Map rule IDs to node shapes in a shapes graph read back from disk."""
    found: dict[str, URIRef] = {}
    for shape, rule_id in graph.subject_objects(EVO.ruleId):
        if isinstance(shape, URIRef):
            found[str(rule_id)] = shape
    return found
