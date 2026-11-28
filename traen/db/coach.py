"""Schema bootstrap and plan-table helpers over the single Postgres database.

Callers take the engine from ``traen.db.session.get_engine`` (the process-wide pool; never
dispose it).

The plan tables are canonical (authored, non-regenerable). They share the
one `Base` metadata with the Garmin-mirror tables; schema evolution is Alembic.
`migrate_to_head()` is the idempotent bootstrap for any database (`traen coach
upgrade`): Alembic to head (schema + RLS), then a refusal of a runtime role that
bypasses RLS, so tenant isolation is never absent. It seeds no athlete. An athlete
row and its coach_meta come from `seed_athlete()`, which `provision_user` calls for
a real user and the test suite calls for the CLI's default tenant.
"""

from __future__ import annotations

from sqlalchemy import Connection, Engine, func, select, text
from sqlalchemy.orm import Session

from traen.db.coach_models import CoachMeta, PlanRevision
from traen.db.context import current_athlete_id
from traen.db.identity import SEED_ATHLETE_NAME, Athlete
from traen.db.migrate import run_migrations
from traen.db.scoped import get_meta_or_none
from traen.db.session import session_scope
from traen.timezone import utc_stamp


class RlsBypassError(RuntimeError):
    """The runtime role bypasses RLS: a bootstrap, an athlete seed or the app's boot refused."""


def _runtime_role_posture(executor: Session | Connection) -> tuple[str, bool, bool]:
    return executor.execute(
        text(
            "SELECT current_user, rolsuper, rolbypassrls "
            "FROM pg_roles WHERE rolname = current_user"
        )
    ).one()


def refuse_rls_bypass(executor: Session | Connection, consequence: str) -> None:
    """Raise ``RlsBypassError`` when the role ``executor`` runs as is a superuser or
    BYPASSRLS: the message names the role, both flags and ``consequence``.

    Every tenant's isolation rests on the runtime role (``APP_DATABASE_URL``) being
    NOSUPERUSER NOBYPASSRLS: the app refuses to boot on any other
    (``traen.app.server``), and so do a bootstrap and a seed here
    (``_assert_rls_enforcing_role``)."""
    role, is_super, bypass = _runtime_role_posture(executor)
    if is_super or bypass:
        raise RlsBypassError(
            f"runtime DB role {role!r} bypasses RLS "
            f"(superuser={is_super}, bypassrls={bypass}) — {consequence}; "
            "point APP_DATABASE_URL at a NOSUPERUSER NOBYPASSRLS role"
        )


def _assert_rls_enforcing_role(session: Session) -> None:
    """Refuse when the runtime role is not bound by row-level security.

    ``migrate_to_head`` checks it on every deploy. ``seed_athlete`` checks it too, for
    its own reason: it uses RLS to decide whether the current athlete already has a
    ``coach_meta`` row, and a superuser/BYPASSRLS connection would see another
    athlete's row and silently skip the seed, leaving the new athlete unable to write
    a plan.
    """
    refuse_rls_bypass(session, "refusing to bootstrap or seed")


def seed_athlete(engine: Engine) -> None:
    """Ensure the current-context athlete and its coach_meta row exist (idempotent).

    Pure seed, no DDL: assumes the schema is already at head (see ``migrate_to_head``).
    Seeds the athlete the context points at and that athlete's coach_meta row: a
    provisioned user's (``provision_user``), or, in the test suite only, the CLI's
    default tenant. Nothing else seeds, so a database holds the default tenant only
    where it was seeded for it.
    """
    with session_scope(engine) as s:
        _assert_rls_enforcing_role(s)
        aid = current_athlete_id()
        if s.get(Athlete, aid) is None:
            s.add(Athlete(id=aid, name=SEED_ATHLETE_NAME))
            s.flush()  # satisfy the coach_meta.athlete_id FK below
        if get_meta_or_none(s) is None:
            # athlete_id fills from app.athlete_id (the column default); change_seq is NOT NULL
            # with no default, so it is written, though nothing reads it (``CoachMeta``).
            s.add(CoachMeta(change_seq=0, updated_at=utc_stamp()))


def migrate_to_head(engine: Engine) -> None:
    """Bring the database to head (Alembic — schema *and* RLS), then refuse a runtime
    role that bypasses RLS (``RlsBypassError``). Idempotent; seeds no athlete.

    Alembic is the one schema path, so an empty database set up by ``coach upgrade``
    (the only entry point that can: ``users add`` looks the subject up in ``users``
    first, so it migrates only a database that already has that table) gets the
    row-level-security policies too — never a bare ``create_all`` schema with
    tenant isolation silently absent; the suite migrates the same way. The role check runs on
    ``engine``, the runtime role, not on Alembic's owner role, which may bypass RLS.
    """
    run_migrations()
    with session_scope(engine) as s:
        _assert_rls_enforcing_role(s)


def next_plan_revision(session: Session, entity_kind: str, entity_id: str) -> int:
    """Next revision number for a plan entity: max(recorded history) + 1.

    Every writer that creates a live row MUST allocate through this. A tombstoned
    entity coming back (revert, a put with the same id, a re-import) has no live
    row but DOES have history; restarting at 1 collides with the numbers already
    in plan_revisions (the unique index makes that a hard error, not silent
    corruption). RLS scopes the max to the current athlete.
    """
    prior = session.execute(
        select(func.max(PlanRevision.revision)).where(
            PlanRevision.entity_kind == entity_kind,
            PlanRevision.entity_id == entity_id,
        )
    ).scalar()
    return (prior or 0) + 1
