"""The dashboard REST layer (step 4a): the pages, served through the page cache.

Same app, same core, same Google identity as the Google login. Today, Week, Grid, Session,
Activity, Plan, Strength and Stats/Profile are built by ``traen.pages`` and kept there until a write makes
them stale (``traen.pages.cache``); this layer validates the request, adds what belongs to the requester
(the identity on Today) and what no page reads (the coach's cost card on Stats, ``traen.app.coach_cost``; the
whole of Memory, ``traen.app.memory``; a done session's assessment, ``traen.app.session_assessment``), and
records ``cache=hit|miss|wait`` on the request's log line. Returns the exact ``dashboard.json`` / activity
shapes the Svelte app consumes. Each route is scoped to the caller's athlete via ``require_athlete`` +
``use_athlete`` (RLS enforced).
"""

from __future__ import annotations

import datetime as dt
import re
import uuid

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from starlette.responses import JSONResponse

from traen.app.bootstrap_response import BrowserIdentity, TodayBootstrap, TodayFailure
from traen.app.coach_cost import VIEW_ID as COST_VIEW
from traen.app.coach_cost import build_cost_view
from traen.app.memory import build_memory
from traen.app.refusals import RefusalAnswer
from traen.app.session_assessment import build_session_assessment
from traen.app.telemetry import record_page_cache, request_phase
from traen.app.web_auth import Identity, require_athlete, require_identity
from traen.db.context import use_athlete
from traen.db.errors import database_error
from traen.db.session import open_session
from traen.garmin.service import MAX_REPULL_DAYS
from traen.memo import analytics_memo, bounded_reads
from traen.pages.cache import PageName, PageRequest, ServedPage, serve_page
from traen.plan.dates import week_monday
from traen.refusal import Refused
from traen.schemas.activity_detail import is_activity_key
from traen.timezone import athlete_today

router = APIRouter(prefix="/api", tags=["dashboard"])
logger = structlog.get_logger(__name__)


def _serve(athlete_id: uuid.UUID, request: PageRequest, phase: str) -> ServedPage:
    """One page for the athlete, in their scope; ``generated_at`` is now, a UTC instant."""
    now = dt.datetime.now(dt.timezone.utc)
    with use_athlete(athlete_id), request_phase(phase):
        served = serve_page(request, generated_at=now)
    record_page_cache(served.cache)
    return served


def _log_build_failed(event: str, exc: Exception) -> None:
    """A page build that failed and is answered with a 500: the error's own type and, when a
    database error is on its chain, that error's type (the driver's) and SQLSTATE in their own
    fields, so a bug raised while handling a database error is not filed under it. Never its text
    or a traceback, whose messages can quote the page's words (the plan's are fenced)."""
    found = database_error(exc)
    logger.error(
        event, error_type=type(exc).__name__,
        db_error_type=type(found).__name__ if found is not None else None,
        sqlstate=getattr(found, "sqlstate", None),
    )


@router.get("/today", response_model=TodayBootstrap, responses={500: {"model": TodayFailure}})
def today(identity: Identity = Depends(require_identity)):
    """Identity, current-week summaries and readiness in one authenticated read."""
    browser_identity = BrowserIdentity(email=identity.subject)
    try:
        served = _serve(identity.athlete_id, PageRequest(page=PageName.TODAY), "today_build")
    except Exception as exc:
        # Keep this a 500 for request telemetry, logged beside request_id.
        _log_build_failed("today_build_failed", exc)
        failure = TodayFailure(
            identity=browser_identity, error="Today could not be loaded. Please try again.",
        )
        return JSONResponse(status_code=500, content=failure.model_dump(mode="json"))
    # The identity is the requester's, added when served: a stored Today is the athlete's page.
    return JSONResponse({**served.document, "identity": browser_identity.model_dump(mode="json")})


@router.get("/snapshot")
def snapshot(athlete_id: uuid.UUID = Depends(require_athlete)):
    """The Stats and Profile read (the views, the profile), and the coach's cost card, read as it is served:
    no page reads the ledger it sums (``traen.app.coach_cost``). The card's read failing leaves the card out,
    logged as a build failure, and the rest stands."""
    document = _serve(athlete_id, PageRequest(page=PageName.STATS), "snapshot_build").document
    try:
        with use_athlete(athlete_id), open_session() as s:
            card = build_cost_view(s, now=dt.datetime.now(dt.timezone.utc))
    except Exception as exc:
        _log_build_failed("coach_cost_build_failed", exc)
        return JSONResponse(document)
    return JSONResponse({**document, "views": {**document["views"], COST_VIEW: card.model_dump(mode="json")}})


@router.get("/plan")
def plan(athlete_id: uuid.UUID = Depends(require_athlete)):
    """The Plan screen: the plan above the sessions, read from the item store. A failed build logs
    as Today's does: the exception's text can carry the plan's words or SQL parameters."""
    try:
        served = _serve(athlete_id, PageRequest(page=PageName.PLAN), "plan_build")
    except Exception as exc:
        _log_build_failed("plan_build_failed", exc)
        return JSONResponse(status_code=500, content={"error": "The plan could not be loaded. Please try again."})
    return JSONResponse(served.document)


@router.get("/memory")
def memory(athlete_id: uuid.UUID = Depends(require_athlete)):
    """Memory: everything the coaching Claudes keep about the athlete, read as it is served (``traen.app.memory``
    says why it is no stored page). A failed build logs as Today's does."""
    now = dt.datetime.now(dt.timezone.utc)
    try:
        with use_athlete(athlete_id), request_phase("memory_build"), open_session() as s:
            payload = build_memory(s, as_of=athlete_today(), generated_at=now)
    except Exception as exc:
        _log_build_failed("memory_build_failed", exc)
        return JSONResponse(status_code=500, content={"error": "Memory could not be loaded. Please try again."})
    return JSONResponse(payload.model_dump(mode="json"))


@router.get("/effort-ask")
def effort_ask(athlete_id: uuid.UUID = Depends(require_athlete)):
    """Today's question about a hard run or ride (D313), read once Today is drawn. It names no failure of its own: a
    read that fails asks nothing."""
    return JSONResponse(_serve(athlete_id, PageRequest(page=PageName.EFFORT_ASK), "effort_ask_build").document)


@router.get("/strength")
def strength(athlete_id: uuid.UUID = Depends(require_athlete)):
    """Strength: every exercise done, with its rep max and its sessions (``traen.pages.strength``)."""
    return JSONResponse(_serve(athlete_id, PageRequest(page=PageName.STRENGTH), "strength_build").document)


def _iso_week(week: str) -> dt.date:
    """The Monday of a ``YYYY-Www`` label; a ``ValueError`` for another shape or a week that does not
    exist (``2026-W54``)."""
    if not re.fullmatch(r"\d{4}-W\d{2}", week):
        raise ValueError(week)
    return week_monday(week)


@router.get("/plan/weeks")
def plan_weeks(
    weeks: list[str] | None = Query(default=None, max_length=8),
    athlete_id: uuid.UUID = Depends(require_athlete),
):
    """Full Calendar weeks on demand; omitted weeks select the athlete's current week."""
    for week in weeks or []:
        try:
            _iso_week(week)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="weeks must contain valid YYYY-Www ISO weeks") from exc
    request = PageRequest(page=PageName.WEEK, weeks=None if weeks is None else tuple(weeks))
    return JSONResponse(_serve(athlete_id, request, "calendar_build").document)


@router.get("/plan/grid")
def plan_grid(week: str | None = None, athlete_id: uuid.UUID = Depends(require_athlete)):
    """The Calendar's wide-screen grid: four weeks, the one before ``week`` first (omitted: the
    athlete's current week), each with its tiles and Stats' figures (``traen.pages.dashboard.grid``)."""
    from traen.pages.dashboard.grid import grid_weeks

    if week is not None:
        try:
            _iso_week(week)
            grid_weeks(week)
        except (ValueError, OverflowError) as exc:
            raise HTTPException(status_code=422, detail="week must be a valid YYYY-Www ISO week") from exc
    request = PageRequest(page=PageName.GRID, weeks=None if week is None else (week,))
    return JSONResponse(_serve(athlete_id, request, "grid_build").document)


@router.get("/plan/sessions/{session_id}")
def plan_session(session_id: str, athlete_id: uuid.UUID = Depends(require_athlete)):
    """One complete session, including its prescription and execution detail."""
    from traen.app.interactions_api import require_session_id

    require_session_id(session_id)
    served = _serve(athlete_id, PageRequest(page=PageName.SESSION, session_id=session_id), "session_build")
    if served.document is None:
        raise HTTPException(status_code=404, detail="session not found")
    return JSONResponse(served.document)


@router.get("/plan/sessions/{session_id}/assessment")
def session_assessment(session_id: str, athlete_id: uuid.UUID = Depends(require_athlete)):
    """A done session's assessment and the facts of its key part, read as they are served
    (``traen.app.session_assessment`` says why they are not in the session's stored page). A failed build logs as
    Today's does."""
    from traen.app.interactions_api import require_session_id

    require_session_id(session_id)
    try:
        with (use_athlete(athlete_id), request_phase("assessment_build"), open_session() as s,
              analytics_memo(), bounded_reads()):
            payload = build_session_assessment(s, session_id, today=athlete_today())
    except Exception as exc:
        _log_build_failed("assessment_build_failed", exc)
        return JSONResponse(status_code=500, content={"error": "The assessment could not be loaded."})
    if payload is None:
        raise HTTPException(status_code=404, detail="session not found")
    return JSONResponse(payload.model_dump(mode="json"))


@router.post("/sync")
def sync_now(
    days: int | None = Query(default=None, ge=1, le=MAX_REPULL_DAYS),
    athlete_id: uuid.UUID = Depends(require_athlete),
) -> dict:
    """The dashboard refresh button — pull *this* athlete's Garmin data now.

    Uses the athlete's stored Garmin key. 409 if they have stored none; 423 while another pull
    for the athlete (a second tab, the ``sync_now`` tool) holds their pull lock, which
    ``sync_current_athlete`` takes; 502 on a Garmin error; 503 if the credential vault is
    unusable (missing/rotated key). The answer is the sync's stats, as before; what
    arrived, by key, is the tool's to name.

    ``days`` re-pulls that many days, and is bounded where the ``sync_now`` tool bounds
    it (``MAX_REPULL_DAYS``): every day re-fetches the day's wellness, five Garmin calls,
    while the request waits. It took up to a year, some 1 830 calls in one request; a
    deeper repair is the operator's (``traen sync --days``).
    """
    from traen.garmin.service import GarminAuthError, GarminNotOnboarded, PullAlreadyRunning, sync_current_athlete
    from traen.garmin.vault import VaultError

    with use_athlete(athlete_id):
        try:
            stats = sync_current_athlete(days=days)
            stats.pop("arrived", None)
            return stats
        except PullAlreadyRunning as exc:
            raise RefusalAnswer(
                Refused("a Garmin pull for this athlete is already running; try again in a minute", code="PULL_RUNNING")
            ) from exc
        except GarminNotOnboarded as exc:
            raise RefusalAnswer(Refused(str(exc), code="GARMIN_NOT_CONNECTED")) from exc
        except GarminAuthError as exc:
            raise HTTPException(status_code=502, detail=f"Garmin sync failed: {exc}") from exc
        except VaultError as exc:
            raise HTTPException(status_code=503, detail=f"credential vault unavailable: {exc}") from exc


@router.post("/seen", status_code=204)
def seen(identity: Identity = Depends(require_identity)) -> Response:
    """The dashboard's "this app was actually OPENED" beacon.

    The stamp itself already happened in ``require_identity`` (a POST is a deliberate act);
    the endpoint exists so a purely read-only visit has one deliberate POST to make — GETs
    never stamp (see ``web_auth``). The stamp, ``users.last_seen_at``, gates nothing: it is
    operator visibility (``traen users list``). (It moved here from the routine router when the
    dashboard's routine controls went, in the final-design cleanup.)
    """
    return Response(status_code=204)


@router.get("/activities")
def activities(limit: int = 60, athlete_id: uuid.UUID = Depends(require_athlete)) -> dict:
    """The recent-activities index (payload-free rows), newest first."""
    from sqlalchemy import select

    from traen.analytics.activity_view import completed_sessions
    from traen.db.models import ActivityResult, RawActivity
    from traen.pages.dashboard.activity_detail import build_activity_index_entry

    limit = max(1, min(limit, 300))
    with use_athlete(athlete_id), open_session() as session:
        # The key alone of the raw row, never its payload.
        rows = session.execute(
            select(ActivityResult, RawActivity.provider_activity_id)
            .join(RawActivity, ActivityResult.raw_activity_id == RawActivity.id)
            .order_by(ActivityResult.started_at.desc(), ActivityResult.id.desc())
            .limit(limit)
        ).all()
        completed = completed_sessions(session, [a for a, _ in rows])
        entries = [build_activity_index_entry(a, key=pid, session_id=completed.get(a.id)).model_dump(mode="json")
                   for a, pid in rows]
    return {"activities": entries}


@router.get("/activity/{key}")
def activity_detail(key: str, athlete_id: uuid.UUID = Depends(require_athlete)):
    """One activity's recording (headline, parts, zones, laps, streams) by provider activity id, with the
    planned session it completes, whose screen shows the same recording against its plan."""
    if not is_activity_key(key):
        raise HTTPException(status_code=400, detail="invalid activity key")
    served = _serve(athlete_id, PageRequest(page=PageName.ACTIVITY, activity_key=key), "activity_build")
    if served.document is None:
        raise HTTPException(status_code=404, detail="activity not found")
    return JSONResponse(served.document)
