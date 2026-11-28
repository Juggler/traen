"""The athlete a command acts on: ``TRAEN_SUBJECT``, or ``--athlete SUBJECT`` where a command takes it.

The one helper (WP27's C20: ``athlete`` and ``overview`` each had a copy, and
``import-activities`` imported ``overview``'s). The CLI's callback resolves
``TRAEN_SUBJECT`` for every command the same way (``traen.cli``).

A command that acts on one athlete calls ``require_subject`` first (WP39, L3): without a
subject the CLI's default tenant is a placeholder no user belongs to, where a write either
dies on a foreign key or, where the old row still exists, lands there silently.
"""

from __future__ import annotations

import os
from contextlib import nullcontext

import typer


def require_subject(acts: str, *, takes_athlete: bool = False, athlete: str | None = None) -> None:
    """Refuse, exit 2, unless ``TRAEN_SUBJECT`` names the athlete, or ``athlete`` (the command's
    ``--athlete``, when it ``takes_athlete``) does.

    ``acts`` says what the command does, e.g. "traen flag writes one athlete's data". A set
    subject the callback has already resolved, and refused (exit 1) when no user has it.
    """
    from traen.db.context import SUBJECT_ENV

    if athlete is not None or os.environ.get(SUBJECT_ENV):
        return
    alternative = " or pass --athlete" if takes_athlete else ""
    typer.echo(f"error: {acts}: set {SUBJECT_ENV} to a provisioned user{alternative}", err=True)
    raise typer.Exit(2)


def subject_scope(subject: str | None):
    """``--athlete SUBJECT`` resolves a provisioned user and scopes to it; absent,
    the athlete ``TRAEN_SUBJECT`` names (the CLI's callback scoped to it)."""
    if subject is None:
        return nullcontext()
    from traen.db.context import use_athlete
    from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id

    try:
        return use_athlete(resolve_athlete_id(subject))
    except UnknownSubjectError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
