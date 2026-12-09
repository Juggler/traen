"""`traen garmin` — per-user Garmin onboarding (step 6).

`garmin onboard <subject>` is operator-run: it collects a user's Garmin email +
password, performs the interactive SSO login (handling MFA once, from a residential
IP), and stores the encrypted credentials + minted token for that athlete. The
8-hourly freshener keeps the token alive afterwards; a full re-mint (token fully
expired ~yearly, or a password change) reruns this.

`garmin compare` runs the side-by-side check of Garmin's Personal API against what the
unofficial sign-in stored (``traen.garmin.compare``, WORKLOG D219) for each athlete who
stored a key, and prints its report, counts and field names only, one JSON line per athlete.
The Job's sync slot runs it after the doctor; it writes nothing and never fails the slot.
"""

from __future__ import annotations

import json
from typing import Annotated, Optional

import typer

garmin_app = typer.Typer(no_args_is_help=True, help="Per-user Garmin onboarding (`garmin onboard`) and checks.")


@garmin_app.command("onboard")
def garmin_onboard(
    subject: Annotated[str, typer.Argument(help="The provisioned user's OAuth subject (e.g. their email).")],
    email: Annotated[Optional[str], typer.Option("--email", help="Garmin account email.")] = None,
    password: Annotated[Optional[str], typer.Option("--password", help="Garmin account password.")] = None,
) -> None:
    """Mint and store a user's Garmin token (interactive; enter the MFA code if prompted)."""
    from traen.db.context import use_athlete
    from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id
    from traen.garmin.service import onboard_current_athlete
    from traen.sync.garmin_client import GarminAuthError

    email = email or typer.prompt("Garmin email")
    password = password or typer.prompt("Garmin password", hide_input=True)
    try:
        athlete_id = resolve_athlete_id(subject)
    except UnknownSubjectError as exc:
        raise typer.BadParameter(
            f"{subject!r} is not a provisioned user — run `traen users add {subject}` first"
        ) from exc

    try:
        with use_athlete(athlete_id):
            out = onboard_current_athlete(email, password)
    except GarminAuthError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"onboarded {subject} -> Garmin {out['email']} (token stored)")


@garmin_app.command("compare")
def garmin_compare(
    athlete: Annotated[Optional[str], typer.Option("--athlete", help="Check one provisioned subject.")] = None,
    all_athletes: Annotated[bool, typer.Option("--all", help="Check every provisioned athlete with a key.")] = False,
    days: Annotated[int, typer.Option(help="Days back to compare.", min=1, max=60)] = 14,
) -> None:
    """Compare Garmin's Personal API with what the unofficial sign-in stored (read-only)."""
    from traen.commands.sync import _all_subjects
    from traen.db.context import require_explicit_athlete, use_athlete
    from traen.db.errors import safe_text
    from traen.db.tenancy import UnknownSubjectError, resolve_athlete_id
    from traen.garmin.compare import compare_recent

    if bool(athlete) == all_athletes:
        raise typer.BadParameter("pass exactly one of --athlete <subject> or --all")
    require_explicit_athlete()
    failed = False
    for index, subject in enumerate(_all_subjects() if all_athletes else [athlete]):
        try:
            athlete_id = resolve_athlete_id(subject)
            with use_athlete(athlete_id):
                report = compare_recent(days=days)
        except UnknownSubjectError:
            report = {"skipped": "not a provisioned user"}
        except Exception as exc:  # noqa: BLE001 — one athlete's failure never stops the rest
            report = {"failed": safe_text(exc)}
            failed = True
        # The athlete by position, never by subject: a subject is an email, and this goes to the log.
        typer.echo(json.dumps({"event": "garmin_personal_compare", "athlete": index, **report}, default=str))
    if failed and athlete:
        raise typer.Exit(1)
