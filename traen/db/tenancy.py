"""Identity → tenant: resolve the authenticated subject to an athlete.

The one place identity meets tenancy. A request carries an authenticated
*subject* (an OAuth ``iss|sub``); the ``users`` table maps it 1:1 to an
``athlete_id``; the whole call then runs inside ``use_athlete`` so RLS scopes
every query. Fail-closed: a call with no subject, or a subject with no user row,
is refused before any core work.

The subject arrives via the ``current_subject`` ContextVar: a tool handler
(``traen.app.mcp.toolspec``) carries it in its closure and sets it with ``use_subject``,
which is also the seam tests use. On ``/mcp`` that handler is built per call for the
subject the validated access token names (``traen.app.mcp``). The dashboard's REST
routes resolve the browser session instead (``traen.app.web_auth``) and scope with
``use_athlete``. The CLI resolves ``TRAEN_SUBJECT`` here too (``traen.cli``), and
``provision_user`` is ``traen users add``'s. Which surface made a write is not tenancy:
``traen.app.surface``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

import structlog
from sqlalchemy import Text, cast, func, select, update
from sqlalchemy.orm import Session

from traen.db.coach import migrate_to_head, seed_athlete
from traen.db.context import use_athlete
from traen.db.errors import error_fields
from traen.db.identity import Athlete, User
from traen.db.session import get_engine, open_session
from traen.refusal import Refused

logger = structlog.get_logger(__name__)


class AuthError(Refused):
    """Base for identity/tenancy failures: the call is refused (a tool's answer says why)."""

    code = "AUTH_ERROR"


class NoSubjectError(AuthError):
    """The call carried no authenticated subject."""

    code = "NO_SUBJECT_ERROR"


class UnknownSubjectError(AuthError):
    """The subject is authenticated but has no provisioned user/athlete."""

    code = "UNKNOWN_SUBJECT_ERROR"


_current_subject: ContextVar[str | None] = ContextVar("current_subject", default=None)


def current_subject() -> str:
    """The authenticated subject for this call, or fail-closed if none is set."""
    subject = _current_subject.get()
    if subject is None:
        raise NoSubjectError("no authenticated subject on this call")
    return subject


@contextmanager
def use_subject(subject: str):
    """Scope a block to an authenticated ``subject`` (auth middleware / tests / dev)."""
    token = _current_subject.set(subject)
    try:
        yield
    finally:
        _current_subject.reset(token)


def resolve_athlete_id(subject: str) -> uuid.UUID:
    """Look the subject's athlete up in the (unscoped) users table. Fail-closed."""
    with open_session() as s:
        row = s.execute(select(User).where(User.subject == subject)).scalar_one_or_none()
        if row is None:
            raise UnknownSubjectError(f"no user provisioned for subject {subject!r}")
        return row.athlete_id


# Stamp at most this often. The value is read in DAYS (operator visibility —
# ``traen users list``), so a write per request would buy nothing but churn on the
# users row.
_SEEN_STAMP_INTERVAL = dt.timedelta(minutes=5)


def record_seen(subject: str) -> None:
    """Stamp ``users.last_seen_at``: this person just actually USED the app.

    The engagement signal — since 2026-09-15 pure telemetry: it gates nothing, and
    the operator reads it in ``traen users list``. Callers are exactly the surfaces
    a human drives — the dashboard beacon + non-GET REST requests (``web_auth``),
    and a tool call from the athlete's own Claude on /mcp (``traen.app.mcp``) — which
    is what keeps the number an honest answer to "has this person been here
    lately?". Throttled to ``_SEEN_STAMP_INTERVAL``, and fail-open by design: a stamp
    is telemetry, and refusing a tool call over it would cost far more than a late
    one.
    """
    now = dt.datetime.now(dt.timezone.utc)
    try:
        with open_session() as s:
            s.execute(
                update(User)
                .where(User.subject == subject, User.last_seen_at < now - _SEEN_STAMP_INTERVAL)
                .values(last_seen_at=now)
            )
    except Exception as exc:  # noqa: BLE001 — fail-open; see the docstring
        # Type and SQLSTATE, no traceback: libpq quotes the connection string into its text. No
        # subject either: it is the login, an email under Google sign-in, and no id is at hand.
        error, sqlstate = error_fields(exc)
        logger.warning("last-seen stamp failed", error_type=error, sqlstate=sqlstate)


def scope_transaction_to_subject(session: Session, subject: str) -> None:
    """Scope the rest of ``session``'s open transaction to ``subject``'s athlete. Fail-closed:
    :class:`UnknownSubjectError` when no user has that subject, as ``resolve_athlete_id``.

    One statement: the subject's lookup in the unscoped ``users`` table sets
    ``app.athlete_id`` transaction-locally (as the engine's ``begin`` stamp does), so the
    ``athlete_id`` column default and row-level security read it for every later statement
    in this transaction. It must be the transaction's first scoped statement (nothing
    athlete-scoped before it runs under the stamp the transaction began with).

    It sets the database's athlete without the Python ``use_athlete`` scope, so it is for
    one write in one transaction: a commit starts a new transaction, the engine re-stamps it
    from the thread's scope, and the subject's athlete is gone. Nothing under it may read the
    athlete's zone or call code that expects a scope. Its one caller is the call recorder
    (``traen.app.mcp.calls``), held there by the harness check ``confined-names``.
    """
    stamped = session.execute(
        select(func.set_config("app.athlete_id", cast(User.athlete_id, Text), True)).where(User.subject == subject)
    ).scalar_one_or_none()
    if stamped is None:
        raise UnknownSubjectError(f"no user provisioned for subject {subject!r}")


@contextmanager
def athlete_context():
    """Resolve the current subject to its athlete and scope the block to it.

    Every tool wraps its core call in this: no subject or no user → refused;
    otherwise the enclosed core work runs as that athlete (RLS enforced).
    """
    athlete_id = resolve_athlete_id(current_subject())
    with use_athlete(athlete_id):
        yield athlete_id


def provision_user(
    subject: str,
    *,
    email: str | None = None,
    name: str | None = None,
    athlete_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """Operator provisioning: ensure an athlete (seeded) + a user mapped to it.

    Idempotent on ``subject`` — a re-provision repairs the athlete seed before
    returning the existing mapping. When ``athlete_id`` is omitted a fresh
    athlete is minted. Returns the athlete id.
    """
    with open_session() as s:
        existing = s.execute(select(User).where(User.subject == subject)).scalar_one_or_none()

    if existing is not None:
        athlete_id = existing.athlete_id
    else:
        athlete_id = athlete_id or uuid.uuid4()

    # Migrate, then seed the athlete (seed_athlete creates the Athlete row if missing).
    # This also runs for an existing subject, so provisioning is genuinely idempotent.
    with use_athlete(athlete_id):
        engine = get_engine()
        migrate_to_head(engine)
        seed_athlete(engine)

    if existing is not None:
        return athlete_id

    with open_session() as s:
        if name is not None:
            athlete = s.get(Athlete, athlete_id)
            athlete.name = name
        s.add(User(subject=subject, email=email, athlete_id=athlete_id))
    return athlete_id
