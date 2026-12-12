"""The athlete a command acts on: ``TRAEN_SUBJECT``, ``--athlete SUBJECT`` where a command takes it,
or every athlete under ``--all``.

The one helper (WP27's C20: ``athlete`` and ``overview`` each had a copy, and
``import-activities`` imported ``overview``'s). The CLI's callback resolves
``TRAEN_SUBJECT`` for every command the same way (``traen.cli``).

A command that acts on one athlete calls ``require_subject`` first (WP39, L3): without a
subject the CLI's default tenant is a placeholder no user belongs to, where a write either
dies on a foreign key or, where the old row still exists, lands there silently.

A command that takes ``--athlete SUBJECT`` or ``--all`` reads its targets from ``athlete_targets``,
which also says how its output names each one.
"""

from __future__ import annotations

import os
import uuid
from contextlib import nullcontext
from typing import NamedTuple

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


class Target(NamedTuple):
    """One athlete a ``--athlete`` / ``--all`` command acts on: the name its output gives them, and their
    athlete id (None: ``--athlete`` named a subject no user has)."""

    name: str
    athlete_id: uuid.UUID | None


def athlete_targets(athlete: str | None) -> list[Target]:
    """The athletes ``--athlete SUBJECT`` names (``athlete``), or under ``--all`` (``athlete`` None) every
    provisioned user's, in subject order, each with the name the command's output gives them.

    Under ``--all`` that name is ``athlete <id>`` (``athletes.id``), never the subject. ``--all`` is what
    the scheduled Jobs run (``cron/run.sh``: ``sync``, ``doctor``, ``garmin compare``, ``notify remind``),
    what they print is the Job run's log, and a subject is the login, an email in production, which a
    log never carries. The id rather than a position ("athlete #2"): it is one user's
    (``users.athlete_id`` is unique), names the same athlete in every step of a slot and in every run
    however users are added, ``traen users list`` maps it to a person, and it is how the other commands'
    output already names an athlete (``db export-snapshot``, ``db load-census``). A JSON line names them
    by the bare id, under ``athlete``.

    Under ``--athlete`` a person typed the subject at a terminal: the output echoes it back."""
    from sqlalchemy import select

    from traen.db.identity import User
    from traen.db.session import open_session
    from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id

    if athlete is not None:
        try:
            return [Target(athlete, resolve_athlete_id(athlete))]
        except UnknownSubjectError:
            return [Target(athlete, None)]
    with open_session() as s:
        ids = s.execute(select(User.athlete_id).order_by(User.subject)).scalars()
        return [Target(f"athlete {athlete_id}", athlete_id) for athlete_id in ids]
