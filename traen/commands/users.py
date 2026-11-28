"""`traen users` — operator provisioning of authenticated identities (step 3).

Each user is an OAuth subject mapped 1:1 to an athlete. `users add` provisions the
athlete + the mapping; `users list` shows the registry. Operator-only —
the closed circle is provisioned by hand, and unknown subjects are refused at the
login.
"""

from __future__ import annotations

import json
import uuid
from typing import Annotated, Optional

import typer
from sqlalchemy import select

users_app = typer.Typer(no_args_is_help=True, help="Provision authenticated users (subject -> athlete).")


@users_app.command("add")
def users_add(
    subject: Annotated[str, typer.Argument(help="OAuth subject, e.g. 'github|12345'.")],
    email: Annotated[Optional[str], typer.Option("--email")] = None,
    name: Annotated[Optional[str], typer.Option("--name", help="Athlete display name.")] = None,
    athlete: Annotated[
        Optional[uuid.UUID],
        typer.Option("--athlete", help="Attach to an existing athlete UUID instead of minting one."),
    ] = None,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Provision (idempotently) a user + its athlete.

    A re-add repairs the athlete's seed and changes nothing else, so one whose --email, --name
    or --athlete differs from what is stored is refused, naming the user, rather than ignored.
    """
    from traen.db.identity import Athlete, User
    from traen.db.session import open_session
    from traen.db.tenancy import provision_user

    with open_session() as s:
        existing = s.execute(select(User).where(User.subject == subject)).scalar_one_or_none()
        if existing is not None:
            stored_name = s.get(Athlete, existing.athlete_id).name
            differs = [
                option
                for option, given, stored in (
                    ("--email", email, existing.email),
                    ("--name", name, stored_name),
                    ("--athlete", athlete and str(athlete), str(existing.athlete_id)),
                )
                if given is not None and given != stored
            ]
            if differs:
                typer.echo(
                    f"error: {subject} is already provisioned (athlete {existing.athlete_id}); "
                    f"users add does not change an existing user's {', '.join(differs)}",
                    err=True,
                )
                raise typer.Exit(1)

    athlete_id = provision_user(
        subject,
        email=email,
        name=name,
        athlete_id=athlete,
    )
    if as_json:
        typer.echo(json.dumps({"subject": subject, "athlete_id": str(athlete_id)}))
    else:
        typer.echo(f"provisioned {subject} -> athlete {athlete_id}")


@users_app.command("list")
def users_list(
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """List provisioned users (subject, email, athlete, last seen, feed alarm mute)."""
    from traen.db.identity import User
    from traen.db.session import open_session

    with open_session() as s:
        rows = s.execute(select(User).order_by(User.subject)).scalars().all()
        entries = [
            {
                "subject": r.subject,
                "email": r.email,
                "athlete_id": str(r.athlete_id),
                "last_seen_at": r.last_seen_at.isoformat(),
                "routines_paused_at": r.routines_paused_at.isoformat() if r.routines_paused_at else None,
            }
            for r in rows
        ]
    if as_json:
        typer.echo(json.dumps(entries))
        return
    if not entries:
        typer.echo("no users provisioned")
        return
    for e in entries:
        paused = f"  FEED ALARM MUTED since {e['routines_paused_at'][:10]}" if e["routines_paused_at"] else ""
        typer.echo(
            f"{e['subject']:<24} {e['email'] or '-':<28} {e['athlete_id']}"
            f"  seen {e['last_seen_at'][:10]}{paused}"
        )


def _set_pause(subject: str, paused: bool, as_json: bool) -> None:
    """Set/clear ``users.routines_paused_at``, the feed alarm's mute, for one provisioned subject."""
    import datetime as dt

    from traen.db.identity import User
    from traen.db.session import open_session
    from traen.timezone import naive_utc

    with open_session() as s:
        row = s.execute(select(User).where(User.subject == subject)).scalar_one_or_none()
        if row is None:
            typer.echo(f"no user provisioned for subject {subject!r}", err=True)
            raise typer.Exit(1)
        if paused:
            # Keep the original "paused since" date on a repeat.
            row.routines_paused_at = row.routines_paused_at or dt.datetime.now(dt.timezone.utc)
        else:
            row.routines_paused_at = None
        # Echo in the UTCDateTime read convention (naive UTC) so a fresh write and
        # a later read serialise identically.
        value = row.routines_paused_at
        if value is not None:
            value = naive_utc(value)
        paused_at = value.isoformat() if value else None
    if as_json:
        typer.echo(json.dumps({"subject": subject, "routines_paused_at": paused_at}))
    elif paused:
        typer.echo(f"{subject}: feed alarm muted (since {paused_at[:10]})")
    else:
        typer.echo(f"{subject}: feed alarm unmuted")


@users_app.command("pause")
def users_pause(
    subject: Annotated[str, typer.Argument(help="Provisioned subject (email).")],
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Mute one athlete's feed alarm — the operator lever, for an athlete who no longer wears the watch.

    `traen doctor` stops failing on this athlete's dead feed and marks them
    "(feed alarm muted — not failing)" instead. Garmin sync is unaffected. Survives
    app opens: only `users resume` lifts it.
    """
    _set_pause(subject, True, as_json)


@users_app.command("resume")
def users_resume(
    subject: Annotated[str, typer.Argument(help="Provisioned subject (email).")],
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Unmute one athlete's feed alarm (see `users pause`)."""
    _set_pause(subject, False, as_json)
