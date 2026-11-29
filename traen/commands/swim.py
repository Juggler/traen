"""`traen swim recorded-cases OUT`: the athlete's recorded swim reports as test data for the swim-parse eval.

Thin, like every command module: parse, call ``traen.interactions.swim_export``, write, print counts. Read-only,
so it runs on production's read-only role; the cases go outside the repository (athlete text never enters git).
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from traen.commands.subject import require_subject

swim_app = typer.Typer(no_args_is_help=True)


@swim_app.command("recorded-cases")
def recorded_cases(
    out: Annotated[Path, typer.Argument(help="The directory to write the cases to, outside the repository.")],
) -> None:
    """Write one swim-parse eval case per recorded swim report (the athlete's words, the CSS it froze, the
    planned pool, and the parse they accepted as the labels) to OUT, a directory outside the repository, and
    print the counts only. Read-only: it runs on the read-only role."""
    from traen.db.session import open_session
    from traen.interactions import swim_export

    require_subject("traen swim recorded-cases reads one athlete's swim reports")
    if swim_export.inside_repository(out):
        typer.echo(swim_export.INSIDE_REPO, err=True)
        raise typer.Exit(2)
    with open_session() as session:
        cases = swim_export.recorded_cases(session)
        session.rollback()
    swim_export.write(cases, out)
    for line in swim_export.counts(cases):
        typer.echo(line)
