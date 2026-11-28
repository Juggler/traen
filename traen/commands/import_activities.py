"""`traen import-activities` — bulk-import completed sessions from an athlete's own pre-device log.

Each line of the JSONL file is one :class:`ManualActivityLog` payload with
``source="import"``. Every row is written through the manual write path
(``traen/sync/manual.py::log_manual_activity``) exactly as a dashboard
completed-click is, so the rows land in the same tables and ``traen db retransform``
replays them. Nothing here estimates anything: durations, distances and notes are
the file's.

Dry run by default: every line is validated, then checked against the duplicate
guard on a READ-ONLY connection, and the report says what ``--apply`` would write.
``--apply`` writes the whole file in one transaction. A row the duplicate guard
refuses — already imported, or a same-sport session already on that day — is
skipped and listed, so running the same file twice writes nothing the second time.
One invalid line refuses the whole file before anything is read from the database.

  traen import-activities sessions.jsonl --athlete someone@example.com
  traen import-activities sessions.jsonl --athlete someone@example.com --apply
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Annotated, Optional

import typer
from pydantic import BaseModel, ConfigDict, ValidationError

from traen.commands.subject import require_subject, subject_scope
from traen.schemas.manual_activity import ManualActivityLog

_MAX_ERRORS_SHOWN = 20


class ImportReport(BaseModel):
    """What an import did (``--apply``) or would do (the dry run)."""

    model_config = ConfigDict(extra="forbid")

    file: str
    rows: int
    applied: bool
    written: int  # rows written (--apply) or that would be written (dry run)
    by_year_sport: dict[str, dict[str, int]]  # of the written rows
    duplicates: list[str]  # "line N: date sport — title", refused by the duplicate guard


def _read_rows(path: Path) -> list[tuple[int, ManualActivityLog]]:
    """Every non-blank line as a validated log, or exit 1 naming the bad lines."""
    rows: list[tuple[int, ManualActivityLog]] = []
    errors: list[str] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            log = ManualActivityLog.model_validate_json(line)
        except ValidationError as exc:
            first = exc.errors()[0]
            errors.append(f"line {number}: {'.'.join(str(p) for p in first['loc'])}: {first['msg']}")
            continue
        if log.source != "import":
            errors.append(f"line {number}: source must be 'import' (got {log.source!r})")
            continue
        rows.append((number, log))
    if errors:
        for error in errors[:_MAX_ERRORS_SHOWN]:
            typer.echo(f"error: {error}", err=True)
        if len(errors) > _MAX_ERRORS_SHOWN:
            typer.echo(f"error: … and {len(errors) - _MAX_ERRORS_SHOWN} more", err=True)
        typer.echo("nothing imported: fix the file and run again", err=True)
        raise typer.Exit(1)
    return rows


def _label(number: int, log: ManualActivityLog) -> str:
    return f"line {number}: {log.date} {log.sport.value} — {log.title}"


def _meets_an_earlier_row(log: ManualActivityLog, earlier: list[tuple[int, ManualActivityLog]]) -> bool:
    """Whether ``log`` meets a row of the file before it that would be written first: on --apply the
    second meets the first as a stored activity, by the duplicate guard's own rule (``meets_report``)."""
    from traen.sync.manual import meets_report

    return any(
        other.sport == log.sport
        and meets_report(log, other.started_at_utc().replace(tzinfo=None), other.duration_minutes)
        for _number, other in earlier
    )


def _dry_run(rows: list[tuple[int, ManualActivityLog]], athlete: str | None) -> tuple[list, list[str]]:
    from traen.db.session import create_read_only_engine, session_scope
    from traen.sync.manual import overlapping_activities

    clear, duplicates = [], []
    engine = create_read_only_engine()
    try:
        with subject_scope(athlete), session_scope(engine) as session:
            for number, log in rows:
                if _meets_an_earlier_row(log, clear) or overlapping_activities(session, log):
                    duplicates.append(_label(number, log))
                    continue
                clear.append((number, log))
    finally:
        engine.dispose()
    return clear, duplicates


def _apply(rows: list[tuple[int, ManualActivityLog]], athlete: str | None) -> tuple[list, list[str]]:
    from traen.db.session import open_session
    from traen.sync.manual import ManualLogError, log_manual_activity

    written, duplicates = [], []
    with subject_scope(athlete), open_session() as session:
        for number, log in rows:
            try:
                log_manual_activity(session, log)
            except ManualLogError:
                duplicates.append(_label(number, log))
                continue
            written.append((number, log))
    return written, duplicates


def import_activities(
    file: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="JSONL: one ManualActivityLog per line.")],
    athlete: Annotated[
        Optional[str],
        typer.Option("--athlete", help="Provisioned subject (email); default: TRAEN_SUBJECT."),
    ] = None,
    apply: Annotated[bool, typer.Option("--apply", help="Write. Without it, a read-only dry run.")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Emit the report as JSON.")] = False,
) -> None:
    """Import completed sessions from a JSONL file of manual activity logs (dry run unless --apply)."""
    require_subject("traen import-activities writes one athlete's data", takes_athlete=True, athlete=athlete)
    rows = _read_rows(file)
    done, duplicates = _apply(rows, athlete) if apply else _dry_run(rows, athlete)

    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for _, log in done:
        counts[str(log.date.year)][log.sport.value] += 1
    report = ImportReport(
        file=str(file),
        rows=len(rows),
        applied=apply,
        written=len(done),
        by_year_sport={year: dict(sports) for year, sports in sorted(counts.items())},
        duplicates=duplicates,
    )
    if as_json:
        typer.echo(report.model_dump_json())
        return
    verb = "wrote" if apply else "would write"
    typer.echo(f"{report.rows} rows; {verb} {report.written}; {len(duplicates)} refused as duplicates")
    for year, sports in report.by_year_sport.items():
        typer.echo(f"  {year}: " + ", ".join(f"{sport} {n}" for sport, n in sorted(sports.items())))
    for line in duplicates:
        typer.echo(f"  duplicate: {line}")
    if not apply:
        typer.echo("dry run — nothing written; pass --apply to write")
