"""Run the passing and violating test case of every rule against its shape.

Results are written to ``build/rule-tests.json`` so the reports can show, for every rule,
whether its shape accepts the passing case and rejects the violating one.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from rdflib import Graph, URIRef
from rdflib.term import BNode, Node

from evidonto.errors import FixtureNotSupported
from evidonto.generate.builder import index_for, load_build, select
from evidonto.generate.shapes import shapes_by_rule
from evidonto.log import get_logger
from evidonto.models import utcnow
from evidonto.validate.fixtures import fixtures_for
from evidonto.validate.shacl import ValidationOutcome, check_shapes, validate_graph
from evidonto.workspace import Workspace

log = get_logger(__name__)


@dataclass
class RuleTestResult:
    rule_id: str
    case: str
    expected_conforms: bool
    conforms: bool | None = None
    passed: bool = False
    skipped: bool = False
    reason: str = ""
    shape: str | None = None
    messages: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.skipped:
            return "skipped"
        return "ok" if self.passed else "fail"


@dataclass
class TestSuiteResult:
    __test__ = False  # not a pytest test class

    results: list[RuleTestResult] = field(default_factory=list)
    shapes_valid: bool | None = None
    shapes_message: str = ""
    run_id: str | None = None

    @property
    def passed(self) -> int:
        return sum(1 for r in self.results if r.passed)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if not r.passed and not r.skipped)

    @property
    def skipped(self) -> int:
        return sum(1 for r in self.results if r.skipped)

    @property
    def ok(self) -> bool:
        return self.failed == 0 and self.shapes_valid is not False

    def for_rule(self, rule_id: str) -> list[RuleTestResult]:
        return [r for r in self.results if r.rule_id == rule_id]

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "generated_at": utcnow().isoformat(),
            "shapes_valid": self.shapes_valid,
            "shapes_message": self.shapes_message,
            "summary": {"passed": self.passed, "failed": self.failed, "skipped": self.skipped},
            "results": [asdict(r) for r in self.results],
        }


def shape_subgraph(shapes: Graph, shape: URIRef) -> Graph:
    """The triples of one node shape, including its blank-node property shapes and lists."""
    sub = Graph()
    for prefix, namespace in shapes.namespaces():
        sub.bind(prefix, namespace)
    pending: list[Node] = [shape]
    seen: set[Node] = set()
    while pending:
        subject = pending.pop()
        if subject in seen:
            continue
        seen.add(subject)
        for predicate, obj in shapes.predicate_objects(subject):
            sub.add((subject, predicate, obj))
            if isinstance(obj, BNode):
                pending.append(obj)
    return sub


def run_rule_tests(
    workspace: Workspace,
    *,
    rule_ids: Iterable[str] | None = None,
    check_meta: bool | None = None,
    write: bool = True,
) -> TestSuiteResult:
    settings = workspace.settings
    ontology, shapes = load_build(workspace)
    selection = select(workspace)
    index = index_for(workspace, selection)
    shapes_index = shapes_by_rule(shapes)
    wanted = set(rule_ids) if rule_ids else None

    suite = TestSuiteResult()
    run = workspace.store.start_run(
        "validate", params={"rules": sorted(wanted) if wanted else "all"}
    )
    suite.run_id = run.id
    if check_meta if check_meta is not None else settings.validation.meta_shacl:
        suite.shapes_valid, suite.shapes_message = check_shapes(shapes)

    for rule in selection.rules:
        if wanted and rule.id not in wanted:
            continue
        shape = shapes_index.get(rule.id)
        if shape is None:
            suite.results.append(
                RuleTestResult(
                    rule.id, "-", True, skipped=True, reason="rule was not compiled to a shape"
                )
            )
            continue
        try:
            fixtures = fixtures_for(rule, index)
        except FixtureNotSupported as exc:
            suite.results.append(
                RuleTestResult(rule.id, "-", True, skipped=True, reason=str(exc), shape=str(shape))
            )
            continue
        subgraph = shape_subgraph(shapes, shape)
        for fixture in fixtures:
            outcome: ValidationOutcome = validate_graph(
                fixture.graph, subgraph, ontology, inference=settings.validation.inference
            )
            passed = outcome.conforms == fixture.expect_conforms
            suite.results.append(
                RuleTestResult(
                    rule_id=rule.id,
                    case=fixture.case,
                    expected_conforms=fixture.expect_conforms,
                    conforms=outcome.conforms,
                    passed=passed,
                    reason=fixture.description,
                    shape=str(shape),
                    messages=[issue.message for issue in outcome.issues],
                )
            )
            if not passed:
                log.warning(
                    "rule %s, %s case: expected conforms=%s",
                    rule.id,
                    fixture.case,
                    fixture.expect_conforms,
                )

    workspace.store.finish_run(
        run.id,
        {
            "passed": suite.passed,
            "failed": suite.failed,
            "skipped": suite.skipped,
            "shapes_valid": suite.shapes_valid,
        },
    )
    if write:
        path = workspace.output_dir / settings.validation.results_file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(suite.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    return suite


def load_results(workspace: Workspace) -> TestSuiteResult | None:
    """Read the results of the last ``evidonto validate`` run, if any."""
    path = workspace.output_dir / workspace.settings.validation.results_file
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    suite = TestSuiteResult(
        shapes_valid=data.get("shapes_valid"),
        shapes_message=data.get("shapes_message", ""),
        run_id=data.get("run_id"),
    )
    for item in data.get("results", []):
        suite.results.append(RuleTestResult(**item))
    return suite


def validate_data(workspace: Workspace, data_path: Path) -> ValidationOutcome:
    """Validate an arbitrary data file against every shape of the last build."""
    ontology, shapes = load_build(workspace)
    data = Graph()
    data.parse(data_path)
    return validate_graph(data, shapes, ontology, inference=workspace.settings.validation.inference)
