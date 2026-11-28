"""`traen garmin` — per-user Garmin onboarding (step 6).

`garmin onboard <subject>` is operator-run: it collects a user's Garmin email +
password, performs the interactive SSO login (handling MFA once, from a residential
IP), and stores the encrypted credentials + minted token for that athlete. The
8-hourly freshener keeps the token alive afterwards; a full re-mint (token fully
expired ~yearly, or a password change) reruns this.
"""

from __future__ import annotations

from typing import Annotated, Optional

import typer

garmin_app = typer.Typer(no_args_is_help=True, help="Per-user Garmin onboarding (`garmin onboard`).")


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
