"""Quality report: what still needs attention before the ontology can be trusted."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from evidonto.generate.builder import select
from evidonto.generate.shapes import shapes_by_rule
from evidonto.generate.writer import read_turtle
from evidonto.models import ProposalKind, ProposalStatus
from evidonto.validate.runner import load_results
from evidonto.workspace import Workspace


@dataclass
class QualityReport:
    project: str
    proposals: dict[str, dict[str, int]] = field(default_factory=dict)
    rules_without_evidence: list[str] = field(default_factory=list)
    vocabulary_without_evidence: list[str] = field(default_factory=list)
    rules_not_compiled: list[str] = field(default_factory=list)
    rule_tests: dict[str, int] = field(default_factory=dict)
    failing_rules: list[str] = field(default_factory=list)
    untested_rules: list[str] = field(default_factory=list)
    shapes_valid: bool | None = None
    competency_questions: dict[str, int] = field(default_factory=dict)
    pending_review: int = 0
    built: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def issues(self) -> int:
        return (
            len(self.rules_without_evidence)
            + len(self.vocabulary_without_evidence)
            + len(self.failing_rules)
            + (1 if self.shapes_valid is False else 0)
        )

    def to_markdown(self) -> str:
        lines = [f"# Quality report: {self.project}", ""]
        lines.append("## Proposals")
        lines.append("")
        lines.append("| kind | pending | accepted | rejected |")
        lines.append("|---|---|---|---|")
        for kind in ProposalKind:
            counts = self.proposals.get(kind.value, {})
            lines.append(
                f"| {kind.value} | {counts.get('pending', 0)} | {counts.get('accepted', 0)} | {counts.get('rejected', 0)} |"
            )
        lines.append("")
        if not self.built:
            lines.append("> No build found: run `evidonto build` to check shapes and tests.")
            lines.append("")
        lines.append("## Rules")
        lines.append("")
        tests = self.rule_tests
        if tests:
            lines.append(
                f"- Rule tests: {tests.get('passed', 0)} passed, {tests.get('failed', 0)} failed, "
                f"{tests.get('skipped', 0)} skipped"
            )
        else:
            lines.append("- Rule tests: not run (`evidonto validate`)")
        lines.append(f"- SHACL shapes valid: {_yes_no(self.shapes_valid)}")
        lines.append(f"- Rules without evidence: {len(self.rules_without_evidence)}")
        lines.append(f"- Rules not compiled to SHACL: {len(self.rules_not_compiled)}")
        lines.append(f"- Rules with failing tests: {len(self.failing_rules)}")
        lines.append(f"- Compiled rules without tests: {len(self.untested_rules)}")
        lines.append("")
        for title, items in (
            ("Rules without evidence", self.rules_without_evidence),
            ("Vocabulary without evidence", self.vocabulary_without_evidence),
            ("Rules not compiled (need a hand-written constraint)", self.rules_not_compiled),
            ("Rules with failing tests", self.failing_rules),
            ("Compiled rules without tests", self.untested_rules),
        ):
            if items:
                lines.append(f"### {title}")
                lines.append("")
                lines.extend(f"- `{item}`" for item in items)
                lines.append("")
        cq = self.competency_questions
        lines.append("## Competency questions")
        lines.append("")
        if cq.get("total"):
            lines.append(
                f"- {cq.get('passed', 0)} of {cq['total']} answered by the ontology "
                f"({cq.get('unchecked', 0)} not checked yet)"
            )
        else:
            lines.append("- None yet (`evidonto cq generate`)")
        lines.append("")
        lines.append(f"Pending review: {self.pending_review} proposal(s).")
        return "\n".join(lines) + "\n"


def _yes_no(value: bool | None) -> str:
    if value is None:
        return "not checked"
    return "yes" if value else "no"


def build_quality_report(workspace: Workspace) -> QualityReport:
    store = workspace.store
    report = QualityReport(project=workspace.settings.project.name)
    for (kind, status), n in store.count_proposals().items():
        report.proposals.setdefault(kind, {})[status] = n
    report.pending_review = sum(
        counts.get(ProposalStatus.PENDING.value, 0) for counts in report.proposals.values()
    )

    selection = select(workspace)
    report.rules_without_evidence = sorted(r.id for r in selection.rules if not r.citations)
    report.vocabulary_without_evidence = sorted(
        p.id for p in selection.vocabulary() if not p.citations
    )

    shapes_path = workspace.output_dir / workspace.settings.build.shapes_file
    if shapes_path.exists():
        report.built = True
        compiled = shapes_by_rule(read_turtle(shapes_path))
        report.rules_not_compiled = sorted(r.id for r in selection.rules if r.id not in compiled)

    suite = load_results(workspace)
    if suite is not None:
        report.rule_tests = {
            "passed": suite.passed,
            "failed": suite.failed,
            "skipped": suite.skipped,
        }
        report.shapes_valid = suite.shapes_valid
        report.failing_rules = sorted(
            {r.rule_id for r in suite.results if not r.passed and not r.skipped}
        )
        tested = {r.rule_id for r in suite.results if not r.skipped}
        compiled_ids = [r.id for r in selection.rules if r.id not in report.rules_not_compiled]
        report.untested_rules = sorted(rid for rid in compiled_ids if rid not in tested)

    cqs = store.list_cqs()
    report.competency_questions = {
        "total": len(cqs),
        "passed": sum(1 for q in cqs if q.last_result is True),
        "failed": sum(1 for q in cqs if q.last_result is False),
        "unchecked": sum(1 for q in cqs if q.last_result is None),
    }
    return report
