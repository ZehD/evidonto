"""End-to-end tests of the command line on the example project."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from evidonto import __version__
from evidonto.cli import cli
from evidonto.cli.console import plural, table

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "airline"


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def project(tmp_path: Path) -> Path:
    target = tmp_path / "airline"
    shutil.copytree(EXAMPLE, target, ignore=shutil.ignore_patterns(".evidonto", "build"))
    (target / ".evidonto").mkdir()
    return target


def invoke(runner: CliRunner, project: Path, *args: str, input: str | None = None) -> Result:
    result = runner.invoke(cli, ["-C", str(project), *args], input=input, catch_exceptions=False)
    return result


def test_version(runner: CliRunner) -> None:
    result = runner.invoke(cli, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_help_lists_the_commands(runner: CliRunner) -> None:
    result = runner.invoke(cli, ["--help"])
    for command in (
        "init",
        "ingest",
        "propose",
        "review",
        "build",
        "validate",
        "report",
        "export",
        "bench",
    ):
        assert command in result.output


def test_init(runner: CliRunner, tmp_path: Path) -> None:
    result = runner.invoke(
        cli,
        [
            "init",
            str(tmp_path / "shop"),
            "--base-iri",
            "https://example.org/shop#",
            "--prefix",
            "shop",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "created project 'shop'" in result.output
    assert 'prefix = "shop"' in (tmp_path / "shop" / "evidonto.toml").read_text(encoding="utf-8")
    again = runner.invoke(cli, ["init", str(tmp_path / "shop")])
    assert again.exit_code != 0
    assert "already exists" in again.output


def test_outside_a_project(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(cli, ["status"])
    assert result.exit_code == 1
    assert "no evidonto project found" in result.output


def test_full_pipeline(runner: CliRunner, project: Path) -> None:
    result = invoke(runner, project, "ingest")
    assert result.exit_code == 0, result.output
    assert "sources/booking-faq.html" in result.output
    assert invoke(runner, project, "ingest").output.count("unchanged") == 4

    result = invoke(runner, project, "propose")
    assert result.exit_code == 0, result.output
    assert "classes" in result.output and "rules" in result.output

    status = json.loads(invoke(runner, project, "status", "--format", "json").output)
    assert status["sources"] == 4
    assert status["proposals"]["rule"]["pending"] > 0

    result = invoke(runner, project, "review", "accept", "--all")
    assert result.exit_code == 0
    assert "accepted" in result.output

    result = invoke(runner, project, "build")
    assert result.exit_code == 0, result.output
    assert (project / "build" / "ontology.ttl").exists()
    assert "not compiled to SHACL" in result.output

    result = invoke(runner, project, "validate")
    assert result.exit_code == 0, result.output
    assert "0 failed" in result.output

    result = invoke(runner, project, "report", "trace", "--format", "csv")
    assert result.exit_code == 0
    assert (project / "build" / "traceability.csv").exists()

    result = invoke(runner, project, "report", "quality")
    assert result.output.startswith("# Quality report: airline")

    result = invoke(runner, project, "cq", "generate")
    assert "added" in result.output
    result = invoke(runner, project, "cq", "run")
    assert result.exit_code == 0
    assert "questions answered" in result.output

    result = invoke(runner, project, "export", "jsonld")
    assert result.exit_code == 0
    assert (project / "build" / "context.jsonld").exists()

    result = invoke(
        runner,
        project,
        "bench",
        "compare",
        str(project / "reference" / "reference-ontology.ttl"),
        "--format",
        "json",
    )
    scores = json.loads(result.output)
    assert scores["overall"]["f1"] > 0.5


def test_review_commands(runner: CliRunner, project: Path) -> None:
    invoke(runner, project, "ingest")
    invoke(runner, project, "propose")
    listing = json.loads(
        invoke(runner, project, "proposals", "list", "--kind", "rule", "--format", "json").output
    )
    rule = next(r for r in listing if r["rule_kind"] == "cardinality" and "checked" in r["id"])

    shown = invoke(runner, project, "proposals", "show", rule["id"][:24])
    assert "A passenger can have at most four checked bags." in shown.output

    edited = invoke(
        runner, project, "review", "edit", rule["id"], "params.max=3", "--note", "stricter"
    )
    assert edited.exit_code == 0, edited.output
    assert "(accepted)" in edited.output

    log = invoke(runner, project, "review", "log", rule["id"])
    assert "edit" in log.output and "stricter" in log.output

    rejected = invoke(runner, project, "review", "reject", "cls-bag", "--note", "too generic")
    assert rejected.exit_code == 0, rejected.output


def test_review_requires_ids_or_all(runner: CliRunner, project: Path) -> None:
    invoke(runner, project, "ingest")
    result = runner.invoke(cli, ["-C", str(project), "review", "accept"])
    assert result.exit_code == 2
    assert "--all" in result.output


def test_interactive_review(runner: CliRunner, project: Path) -> None:
    invoke(runner, project, "ingest")
    invoke(runner, project, "propose", "--only", "vocabulary")
    result = invoke(
        runner, project, "review", "interactive", "--kind", "class", input="a\nr\n\nq\n"
    )
    assert result.exit_code == 0, result.output
    assert "1 accepted, 1 rejected" in result.output
    assert "stopped early" in result.output


def test_validate_data_exit_code(runner: CliRunner, project: Path, tmp_path: Path) -> None:
    for args in (("ingest",), ("propose",), ("review", "accept", "--all"), ("build",)):
        invoke(runner, project, *args)
    bad = tmp_path / "bad.ttl"
    bad.write_text(
        "@prefix air: <https://example.org/airline#> .\nair:r1 a air:Reservation .\n",
        encoding="utf-8",
    )
    result = runner.invoke(cli, ["-C", str(project), "validate", "--data", str(bad)])
    assert result.exit_code == 1
    assert "Violation" in result.output


def test_build_before_review_warns(runner: CliRunner, project: Path) -> None:
    invoke(runner, project, "ingest")
    invoke(runner, project, "propose")
    result = invoke(runner, project, "build")
    assert result.exit_code == 0
    assert "built 0 classes" in result.output


def test_validate_without_build(runner: CliRunner, project: Path) -> None:
    result = runner.invoke(cli, ["-C", str(project), "validate"])
    assert result.exit_code == 1
    assert "run `evidonto build` first" in result.output


def test_toolcall_export_is_planned(runner: CliRunner, project: Path, tmp_path: Path) -> None:
    tools = tmp_path / "tools.json"
    tools.write_text("[]", encoding="utf-8")
    result = runner.invoke(cli, ["-C", str(project), "export", "toolcall", "--tools", str(tools)])
    assert result.exit_code == 1
    assert "planned for v0.5" in result.output


def test_evidence_commands(runner: CliRunner, project: Path) -> None:
    invoke(runner, project, "ingest")
    sources = json.loads(invoke(runner, project, "evidence", "sources", "--format", "json").output)
    assert len(sources) == 4
    faq = next(s for s in sources if s["kind"] == "web")
    chunks = invoke(runner, project, "evidence", "chunks", "--source", faq["id"])
    assert f"{faq['id']}.c000" in chunks.output
    shown = invoke(runner, project, "evidence", "show", f"{faq['id']}.c000")
    assert "source:   sources/booking-faq.html" in shown.output


def test_console_helpers() -> None:
    assert plural(1, "class") == "1 class"
    assert plural(2, "class") == "2 classes"
    assert plural(3, "property") == "3 properties"
    assert plural(2, "day") == "2 days"
    rendered = table([("a", "\x1b[32mok\x1b[0m"), ("bbb", "fail")], ["name", "result"])
    lines = rendered.splitlines()
    assert lines[0] == "NAME  RESULT"
    assert lines[2] == "bbb   fail"
