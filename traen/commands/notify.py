"""`traen notify` — operator side of the mobile push notifications.

Two verbs, both operator-only: `keygen` mints the VAPID key pair the deployment
signs pushes with (`VAPID_PRIVATE_KEY`; the public half is derived, never stored),
and `test` pushes a test message to every device one athlete has enabled — the
"did the secret land?" check that otherwise needs a phone in hand. The athlete's
own devices and switches are managed on the dashboard profile card.
"""

from __future__ import annotations

import json
from typing import Annotated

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
    typer.echo("# Put these in Secret Manager (operations.md), with the contact address a push service may reach:")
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
