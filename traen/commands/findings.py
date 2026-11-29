"""`traen findings scan`: the heart-rate detector over the archive (WP47 PR 1).

Thin, like every command module: parse, call ``traen.hr_quality.service``, render. The read-only form
(``--dry-run``) prints counts only: no activity key, date or value of any recording.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated

import typer

from traen.commands.subject import require_subject

findings_app = typer.Typer(no_args_is_help=True)

_SINCE_HELP = "Only recordings started on or after this day (YYYY-MM-DD)."


@findings_app.command("scan")
def scan(
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Write nothing; print the counts only.")] = False,
    since: Annotated[dt.datetime | None, typer.Option("--since", help=_SINCE_HELP, formats=["%Y-%m-%d"])] = None,
) -> None:
    """Run the heart-rate detector over every stored recording and count its findings per sport, sensor,
    output channel and shape. Without --dry-run it stores the findings it has not stored yet (a finding
    changes no figure). With --dry-run it writes nothing, so it runs on the read-only role."""
    from traen.db.session import open_session
    from traen.hr_quality.service import scan_findings

    require_subject("traen findings scan reads one athlete's recordings")
    with open_session() as session:
        report = scan_findings(session, dry_run=dry_run, since=since.date() if since else None)
        if dry_run:
            session.rollback()
    typer.echo(report.render())
