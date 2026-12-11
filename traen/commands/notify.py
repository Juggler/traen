"""`traen notify` — operator side of the mobile push notifications.

Three verbs, all operator-only: `keygen` mints the VAPID key pair the deployment
signs pushes with (`VAPID_PRIVATE_KEY`; the public half is derived, never stored),
`test` pushes a test message to every device one athlete has enabled — the
"did the secret land?" check that otherwise needs a phone in hand — and `remind`
is the evening reminder the `evening-push` Job runs (`traen/notifications/evening.py`).
The athlete's own devices and switches are managed on the dashboard profile card.
"""

from __future__ import annotations

import json
from typing import Annotated, Optional

import typer

notify_app = typer.Typer(no_args_is_help=True, help="Mobile push notifications: VAPID keys and a test send.")


@notify_app.command("keygen")
def notify_keygen(as_json: Annotated[bool, typer.Option("--json")] = False) -> None:
    """Mint a fresh VAPID key pair and print the ONE secret to set.

    The private key is the whole configuration (the public key the browsers
    subscribe with is derived from it at runtime). Rotating it orphans every
    stored subscription — each device must be enabled again on the dashboard.
    """
    from py_vapid import Vapid02

    from traen.integrations.webpush import generate_vapid_private_key, public_key_of

    private = generate_vapid_private_key()
    public = public_key_of(Vapid02.from_string(private))
    if as_json:
        typer.echo(json.dumps({"vapid_private_key": private, "vapid_public_key": public}))
        return
    typer.echo("# Put these in Secret Manager (infra/scaleway/), with the contact address a push service may reach:")
    typer.echo(f"VAPID_PRIVATE_KEY={private}")
    typer.echo("VAPID_SUBJECT=mailto:you@example.com")
    typer.echo("")
    typer.echo(f"# Derived public key (what browsers subscribe with; not a setting): {public}")


@notify_app.command("test")
def notify_test(
    subject: Annotated[str, typer.Argument(help="The provisioned user's subject (email).")],
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Push a test message to every device this athlete has enabled."""
    from traen.db.tenancy import UnknownSubjectError, athlete_context, use_subject
    from traen.notifications.dispatch import notify_test as _notify_test

    try:
        with use_subject(subject), athlete_context():
            outcome = _notify_test()
    except UnknownSubjectError as exc:
        typer.echo(f"unknown subject {subject!r}: {exc}", err=True)
        raise typer.Exit(1) from exc
    if as_json:
        typer.echo(outcome.model_dump_json())
    elif outcome.skipped:
        typer.echo(f"nothing sent: {outcome.skipped}")
    else:
        typer.echo(
            f"devices {outcome.devices} · delivered {outcome.delivered} · failed {outcome.failed}"
            f" · removed {outcome.removed} (log {outcome.log_id})"
        )
    if outcome.skipped or outcome.failed:
        raise typer.Exit(1)


@notify_app.command("remind")
def notify_remind(
    athlete: Annotated[Optional[str], typer.Option("--athlete", help="Remind one provisioned subject.")] = None,
    all_athletes: Annotated[bool, typer.Option("--all", help="Remind every provisioned athlete.")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Count the open check-ins; send nothing.")] = False,
) -> None:
    """Push once to each athlete whose check-in on Today is still unanswered (the evening reminder).

    One line per athlete, then a summary. Exits 1 when push is not configured (a run that could
    send nothing), 2 when an athlete's reminder raised, in the read or the push (the others still
    ran); a device that refused a push is the profile card's to show, not a failed run.
    """
    from sqlalchemy import select

    from traen.config import get_settings
    from traen.db.context import require_explicit_athlete, use_athlete
    from traen.db.errors import error_fields
    from traen.db.identity import User
    from traen.db.session import open_session
    from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id
    from traen.integrations import webpush
    from traen.notifications.evening import remind_open_check_ins

    if bool(athlete) == all_athletes:
        raise typer.BadParameter("pass exactly one of --athlete <subject> or --all")
    require_explicit_athlete()
    if not dry_run and not webpush.is_configured(get_settings()):
        typer.echo("push is not configured (VAPID_PRIVATE_KEY / VAPID_SUBJECT): nothing can be sent", err=True)
        raise typer.Exit(1)

    if all_athletes:
        with open_session() as s:
            targets = list(s.execute(select(User.subject).order_by(User.subject)).scalars())
    else:
        targets = [athlete]
    failed = with_open = reminded = 0
    for subject in targets:
        try:
            with use_athlete(resolve_athlete_id(subject)):
                outcome = remind_open_check_ins(dry_run=dry_run)
        except UnknownSubjectError:
            typer.echo(f"{subject}: not a provisioned user — skipping", err=True)
            failed += 1
            continue
        except Exception as exc:  # noqa: BLE001 - one athlete's failure, by its type only; the rest still run
            if not all_athletes:
                raise
            failed += 1
            typer.echo(f"{subject}: [FAILED] the read raised {error_fields(exc)[0]} — not reminded")
            continue
        line = f"{subject}: {outcome.day} {outcome.local_time}"
        if outcome.skipped == "not evening":
            typer.echo(f"{line} · not evening there: not reminded")
            continue
        line += f" · {outcome.open} of {outcome.asked} check-in(s) unanswered"
        with_open += bool(outcome.open)
        push = outcome.push
        if outcome.skipped:
            line += f" · {outcome.skipped}"
        elif push is not None and push.skipped and push.skipped.startswith("error"):
            failed += 1  # notify never raises: a crash in its read or record step comes back as this
            line = f"{subject}: [FAILED] the push {push.skipped} — whether it reached a device is unknown"
        elif push is not None and push.skipped:
            line += f" · nothing sent: {push.skipped}"
        elif push is not None:
            reminded += push.sent
            line += f" · delivered {push.delivered} of {push.devices} device(s)"
        elif outcome.open and dry_run:
            line += " · dry run: nothing sent"
        typer.echo(line)
    typer.echo(f"evening: {len(targets)} athlete(s), {with_open} with an unanswered check-in, {reminded} reminded"
               + (f", {failed} failed" if failed else "") + (" (dry run)" if dry_run else ""))
    if failed:
        raise typer.Exit(2)
