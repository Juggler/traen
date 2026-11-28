"""`traen shoes kind-corrections OUT`: the athlete's kind corrections as test data for the shoe-pick eval (WP46).

Thin, like every command module: parse, call ``traen.shoes.kind_export``, write, print counts. Read-only, so it
runs on production's read-only role; the file goes outside the repository (athlete text never enters git).
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from traen.commands.subject import require_subject

shoes_app = typer.Typer(no_args_is_help=True)


@shoes_app.command("kind-corrections")
def kind_corrections(
    out: Annotated[Path, typer.Argument(help="The JSON file to write, outside the repository.")],
) -> None:
    """Write one shoe-pick eval case per planned run whose kind the athlete corrected (the session as the model
    saw it, the model's kind as a tag, the athlete's as the expected kind) to OUT, a path outside the
    repository, and print the counts only. Read-only: it runs on the read-only role."""
    from traen.db.session import open_session
    from traen.shoes import kind_export

    require_subject("traen shoes kind-corrections reads one athlete's planned runs")
    if kind_export.inside_repository(out):
        typer.echo(kind_export.INSIDE_REPO, err=True)
        raise typer.Exit(2)
    with open_session() as session:
        cases = kind_export.kind_corrections(session)
        session.rollback()
    out.write_text(kind_export.render(cases), encoding="utf-8")
    for line in kind_export.counts(cases):
        typer.echo(line)
