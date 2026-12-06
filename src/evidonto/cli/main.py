"""The ``evidonto`` command."""

from __future__ import annotations

from pathlib import Path

import click

from evidonto._version import __version__
from evidonto.cli.build_cmds import (
    bench_group,
    build_command,
    cq_group,
    export_group,
    report_group,
    validate_command,
)
from evidonto.cli.common import AppContext
from evidonto.cli.project_cmds import (
    evidence_group,
    ingest_command,
    init_command,
    status_command,
)
from evidonto.cli.propose_cmds import (
    proposals_group,
    propose_command,
    review_group,
)
from evidonto.log import configure

CONTEXT_SETTINGS = {"help_option_names": ["-h", "--help"], "max_content_width": 100}


@click.group(context_settings=CONTEXT_SETTINGS)
@click.option(
    "-C",
    "--project",
    "project_dir",
    type=click.Path(file_okay=False, path_type=Path),
    envvar="EVIDONTO_PROJECT",
    help="Project folder (default: the nearest folder with an evidonto.toml).",
)
@click.option("-v", "--verbose", count=True, help="More output (-vv for debug logs).")
@click.version_option(__version__, "-V", "--version", prog_name="evidonto")
@click.pass_context
def cli(ctx: click.Context, project_dir: Path | None, verbose: int) -> None:
    """Build evidence-backed ontologies and SHACL rules from documents, interviews and web pages.

    \b
    A typical run:
      evidonto init my-domain && cd my-domain
      (copy policies, transcripts and saved pages into sources/)
      evidonto ingest
      evidonto propose
      evidonto review interactive
      evidonto build
      evidonto validate
      evidonto report trace
    """
    configure(verbose)
    app = AppContext(project_dir, verbosity=verbose)
    ctx.obj = app
    ctx.call_on_close(app.close)


cli.add_command(init_command)
cli.add_command(ingest_command)
cli.add_command(evidence_group)
cli.add_command(propose_command)
cli.add_command(proposals_group)
cli.add_command(review_group)
cli.add_command(build_command)
cli.add_command(validate_command)
cli.add_command(cq_group)
cli.add_command(report_group)
cli.add_command(export_group)
cli.add_command(bench_group)
cli.add_command(status_command)


def main() -> None:
    cli(prog_name="evidonto")


if __name__ == "__main__":
    main()
