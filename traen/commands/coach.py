"""`traen coach` — the canonical plan store in Postgres: the schema."""

from __future__ import annotations

import json
from typing import Annotated

import structlog
import typer

from traen.db import readonly_grants
from traen.db.coach import migrate_to_head
from traen.db.errors import error_fields
from traen.db.session import get_engine

logger = structlog.get_logger(__name__)

coach_app = typer.Typer(
    no_args_is_help=True,
    help="The canonical plan store (in Postgres). `coach upgrade` applies schema migrations.",
)


def _failed(event: str, role: str, exc: Exception) -> None:
    if isinstance(exc, readonly_grants.FenceError):
        # Our own checks' messages name objects and roles only, never a URL or data: safe to log.
        logger.error(event, role=role, error=type(exc).__name__, detail=str(exc))
    else:
        error, sqlstate = error_fields(exc)
        logger.error(event, role=role, error=error, sqlstate=sqlstate)


def _refresh_readonly() -> bool:
    """The read-only role's fence; True when it failed."""
    role = readonly_grants.READONLY_ROLE
    try:
        refreshed = readonly_grants.refresh_readonly_grants()
    except Exception as exc:  # noqa: BLE001 - any failure, logged safely, fails the command
        _failed("readonly_grants_failed", role, exc)
        return True
    if not refreshed.applied:
        logger.info("readonly_grants_skipped", role=role, reason="role absent")
        return False
    logger.info("readonly_grants_applied", role=role)
    warnings = refreshed.warnings
    # Never fail the deploy: what is unreadable on purpose is left out of them.
    if warnings.unreadable:
        logger.warning("readonly_grants_tables_unreadable", tables=warnings.unreadable)
    if warnings.missing_columns:
        logger.warning("readonly_grants_columns_missing", columns=warnings.missing_columns)
    if warnings.unlisted_columns:
        logger.warning("readonly_grants_columns_unlisted", columns=warnings.unlisted_columns)
    return False


def _refresh_append_only() -> bool:
    """The app role's append-only tables; True when it failed."""
    role = readonly_grants.APP_ROLE
    try:
        applied = readonly_grants.refresh_append_only()
    except Exception as exc:  # noqa: BLE001 - any failure, logged safely, fails the command
        _failed("append_only_failed", role, exc)
        return True
    if applied:
        logger.info("append_only_applied", role=role)
    else:
        logger.info("append_only_skipped", role=role, reason="role absent")
    return False


@coach_app.command("upgrade")
def coach_upgrade(
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON.")] = False,
) -> None:
    """Bring the database schema to head via Alembic (idempotent), refuse a runtime role
    that bypasses row-level security, then re-apply the read-only role's fence and the app
    role's append-only tables, each where its role exists. Seeds no athlete: `traen users add`
    provisions each real one."""
    engine = get_engine()
    migrate_to_head(engine)  # Alembic to head (schema + RLS) + the runtime role's RLS check
    # Here, not in `migrate_to_head()`: provision_user calls that on every provisioning. Each
    # step is its own transaction and both always run, the fence first (it is what keeps text
    # from the operator's role); a failure of either fails the command (the deploy stops). A
    # database error's text can quote the connection string, so only its type and SQLSTATE
    # are logged.
    failed = _refresh_readonly()
    failed = _refresh_append_only() or failed
    if failed:
        raise typer.Exit(1)
    msg = "schema is up to date"
    if as_json:
        typer.echo(json.dumps({"status": "ok", "message": msg}))
    else:
        typer.echo(msg)
