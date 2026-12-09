"""Per-user Garmin mint + pull (step 6b), scoped to the current athlete.

``onboard_current_athlete`` does the interactive SSO mint (MFA) once and stores the
encrypted credentials + token. ``sync_current_athlete`` pulls into Postgres via the
existing ``SyncService`` through one of two routes: Garmin's official Personal API, with
the key the athlete stored, once ``personal_api.PERSONAL_API_LIVE`` is on (WORKLOG D219);
otherwise the unofficial sign-in, which materializes the stored token and writes the
(possibly refreshed) token back — Garmin rotates the refresh token on every grant, so the
freshest one must always be re-persisted. Both assume the caller has already entered the
athlete's scope (``use_athlete`` / ``athlete_context``).
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import structlog
from sqlalchemy import func, select

from traen.db.context import current_athlete_id
from traen.db.errors import error_fields
from traen.db.locks import athlete_batch, athlete_pull_lock_key, try_hold_advisory_lock
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session
from traen.garmin import personal_api, store, tokens
from traen.sync.garmin_client import GarminAuthError, create_garmin_client
from traen.sync.service import SyncService
from traen.timezone import athlete_day

logger = structlog.get_logger(__name__)

#: The deepest re-pull an athlete-facing surface asks for: the ``sync_now`` tool
#: (``traen/app/tools/sync.py``) and the dashboard's refresh route (``POST /api/sync?days=``,
#: ``traen/app/rest.py``). ``days`` widens every window the sync has, wellness included, and
#: wellness costs five Garmin calls a day; a pull runs while the caller waits. A deeper repair
#: is the operator's (``traen sync --days``).
MAX_REPULL_DAYS = 14

#: How many not-transformed activities ``arrived`` names; the count is always given.
NAMED_FAILURES = 10


class GarminNotOnboarded(RuntimeError):
    """The athlete has no Garmin credentials on file — onboard first."""


def onboard_current_athlete(email: str, password: str) -> dict:
    """Mint a Garmin token interactively (MFA if prompted) and store creds + token."""
    with tempfile.TemporaryDirectory() as td:
        token_dir = Path(td)
        create_garmin_client(email, password, token_dir)  # SSO login; writes token files
        blob = tokens.dump_token_dir(token_dir)
    with open_session() as s:
        store.put_credentials(s, email=email, password=password)
        store.update_token(s, blob)
    return {"onboarded": True, "email": email}


class PullAlreadyRunning(RuntimeError):
    """Another pull for this athlete holds the athlete's pull lock; nothing was pulled."""


def sync_current_athlete(*, days: int | None = None) -> dict:
    """Pull the current athlete's Garmin data using stored creds; persist the rotated token.

    Returns the sync's stats (``SyncService.sync``) and,
    under ``arrived``, what the pull added (``_arrivals``). Every caller (the ``sync_now``
    tool, ``POST /api/sync``, ``traen sync``) shapes that for its reader.

    One pull per athlete at a time: the pull holds the athlete's pull lock
    (``athlete_pull_lock_key``) without waiting, and raises ``PullAlreadyRunning`` while
    another holds it. A client that gives up on a slow pull leaves it running, and a second
    pull beside it would double the Garmin calls from the server's one IP while the two
    pulls' select-then-insert writes race into a database error. The lock is outermost and
    a try-lock, as the athlete's batch key inside it is, so no two holders ever wait on each
    other: the Job takes the batch key first (``traen/commands/sync.py``), the app the pull
    key first, and a nested batch runs unheld under the outer holder's (``athlete_batch``).

    Token safety (Garmin rotates the refresh token on every grant, so a lost or
    clobbered rotation bricks the athlete until a manual re-onboard):

    - any rotation the *login* triggered is persisted BEFORE the (long) pull —
      a pull failure must not destroy the only copy of the fresh lineage;
    - every persist is a compare-and-swap on ``token_version`` — if the
      freshener (or a parallel sync) rotated in between, its lineage is the
      live one and our stale blob is discarded instead of overwriting it.
    """
    athlete_id = current_athlete_id()
    held = try_hold_advisory_lock(athlete_pull_lock_key(athlete_id), what="garmin-pull")
    if held is None:
        raise PullAlreadyRunning("a Garmin pull for this athlete is already running")
    try:
        with open_session() as s:
            creds = store.get_credentials(s)
            before = _garmin_raw_ids(s)
        keyed = creds is not None and creds["api_key"] is not None and personal_api.PERSONAL_API_LIVE
        if creds is None or not (keyed or creds["password"] is not None or creds["token"] is not None):
            raise GarminNotOnboarded("no Garmin credentials on file — run `traen garmin onboard` first")
        # One batch of the athlete's writes: the web's page rebuilder waits for it to end rather
        # than rebuild pages mid-pull (traen.db.locks.athlete_batch).
        with athlete_batch(athlete_id):
            result = _pull_with_key(creds["api_key"], days) if keyed else _pull(creds, days)
        with open_session() as s:
            result["arrived"] = _arrivals(s, before)
        return result
    finally:
        held.release()


def _garmin_raw_ids(session) -> set:
    return set(session.execute(select(RawActivity.id).where(RawActivity.provider == "garmin")).scalars())


def _arrivals(session, before: set) -> dict:
    """What the pull added, read after it: each new activity by its key, oldest first;
    every Garmin activity still waiting for its transform, which the sync leaves
    unprocessed when one fails and retries on the next run; and how many raw rows the
    pull stored, transformed or not."""
    new_ids = _garmin_raw_ids(session) - before
    new_activities = []
    if new_ids:
        rows = session.execute(
            select(RawActivity.provider_activity_id, ActivityResult)
            .join(ActivityResult, ActivityResult.raw_activity_id == RawActivity.id)
            .where(RawActivity.id.in_(new_ids))
            .order_by(ActivityResult.started_at)
        ).all()
        new_activities = [
            {
                "activity_key": key,
                "date": athlete_day(a.started_at).isoformat(),
                "sport": a.sport_type.value,
                "title": a.title,
                "minutes": a.duration_minutes,
                "load_score": round(a.load_score, 1) if a.load_score is not None else None,
            }
            for key, a in rows
        ]
    pending = RawActivity.provider == "garmin", RawActivity.processed.is_(False)
    waiting = session.execute(select(func.count()).select_from(RawActivity).where(*pending)).scalar_one()
    named = list(
        session.execute(
            select(RawActivity.provider_activity_id).where(*pending)
            .order_by(RawActivity.provider_activity_id).limit(NAMED_FAILURES)
        ).scalars()
    )
    return {
        "new_activities": [{k: v for k, v in a.items() if v is not None} for a in new_activities],
        "not_transformed": {"count": waiting, "activity_keys": named} if waiting else None,
        "new_raws": len(new_ids),
    }


def _record_sign_in_failure(exc: Exception, days: int | None) -> None:
    """The sign-in failed before the sync began, so the sync's own failure row was never written:
    record it (``SyncService.record_failure`` says why it matters). Best-effort, as the sync's own
    record is: a failure to record is logged by type and SQLSTATE, and the caller still sees the
    sign-in's error."""
    try:
        with open_session() as s:
            SyncService(s).record_failure(exc, days=days)
    except Exception as record_exc:  # noqa: BLE001 — never replace the error that broke the pull
        error, sqlstate = error_fields(record_exc)
        logger.warning("could not record the failed sign-in", error_type=error, sqlstate=sqlstate)


def _pull_with_key(api_key: str, days: int | None) -> dict:
    """The pull through Garmin's Personal API with the athlete's stored key
    (``sync_current_athlete``). Nothing to write back: the key does not rotate, and each pull
    exchanges it for a fresh 24-hour token. A refused or unreachable exchange is a failed
    sign-in, recorded so the feed alarm raises, and surfaced as Garmin refusing."""
    try:
        client = personal_api.PersonalApiClient(api_key)
    except personal_api.KeyRefused as exc:
        _record_sign_in_failure(exc, days)
        raise GarminAuthError(
            "Garmin refused the stored key: it expired or was deleted. Create a new key in Garmin "
            "Connect and paste it on the Profile screen."
        ) from None
    except personal_api.PersonalApiError as exc:
        _record_sign_in_failure(exc, days)
        raise GarminAuthError(f"Garmin's Personal API could not be signed in to: {exc}") from None
    with client, open_session() as s:
        return SyncService(s, match_plan=True).sync(garmin_client=client, days=days)


def _pull(creds: dict, days: int | None) -> dict:
    """The pull through the unofficial sign-in, from the stored credentials (``sync_current_athlete``)."""
    baseline = creds["token_version"]

    with tempfile.TemporaryDirectory() as td:
        token_dir = Path(td)
        try:
            if creds["token"] is not None:
                tokens.load_token_dir(creds["token"], token_dir)
            client = create_garmin_client(creds["email"], creds["password"], token_dir)
        except Exception as exc:
            _record_sign_in_failure(exc, days)
            raise

        minted = tokens.dump_token_dir(token_dir)  # capture any refresh the login triggered
        if minted != creds["token"]:
            with open_session() as s:
                written = store.update_token_if_current(s, minted, expected_version=baseline)
            if written is not None:
                baseline = written["token_version"]

        with open_session() as s:
            result = SyncService(s, match_plan=True).sync(garmin_client=client, days=days)

        rotated = tokens.dump_token_dir(token_dir)  # capture any refresh the pull triggered
        if rotated != minted:
            with open_session() as s:
                store.update_token_if_current(s, rotated, expected_version=baseline)
    return result
