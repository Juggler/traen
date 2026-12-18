"""The shoes REST endpoints (WP45, D108): the athlete's running shoes, a planned run's shoe and a recorded run's.

Under the dashboard's own login (``require_athlete``) and row-level security; Pydantic at every boundary. The
rules are ``traen.shoes`` (``rules`` for what a run wants, ``store`` for what a run's shoe is and each shoe's
distance). A refusal is a ``ShoeRefusal``, answered as a 4xx with its code and one sentence
(``traen.app.refusals``); another athlete's shoe, session or activity is simply not found. **No route deletes
a shoe**: a shoe is retired (``PATCH`` with ``retired: true``), and clearing a planned or recorded run's shoe
stores "no shoe" in place.
After a shoe or pin write the unconfirmed job picks are re-made in the same request (:func:`_repick_now`).
"""

from __future__ import annotations

import re
import uuid

import structlog
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from traen.app.refusals import RefusalAnswer
from traen.app.web_auth import require_athlete
from traen.db.context import use_athlete
from traen.db.errors import loggable_traceback, safe_text
from traen.db.session import open_session
from traen.schemas.activity_detail import is_activity_key
from traen.schemas.plan_vocabulary import is_session_id
from traen.schemas.shoes import KindChoiceIn, KindOffer, SessionKindOut, ShoeList, ShoeSaved, UnassignedRuns
from traen.schemas.storable import StorableBody
from traen.shoes import pick_job, rules, store, views
from traen.shoes.store import NewShoe, ShoeChanges, ShoeRefusal

#: The kind values a pick can name (the ``only_shoe`` marker is none).
_KIND_VALUES = frozenset(row.value for row in rules.RuleRow if row is not rules.RuleRow.ONLY_SHOE)

router = APIRouter(prefix="/api", tags=["shoes"])
logger = structlog.get_logger(__name__)

#: A kind of run as a route names it (``traen.shoes.rules.RuleRow`` values); the store refuses an unknown one.
_KIND_RE = re.compile(r"^[a-z_]{1,20}$")


class ShoeChoiceIn(StorableBody):
    """The shoe to put on a planned or recorded run; ``null`` clears it ("no shoe")."""

    model_config = ConfigDict(extra="forbid")

    shoe_id: uuid.UUID | None


class SessionShoeOut(BaseModel):
    """A planned run's shoe: who chose it (``athlete`` or ``job``), the kind of run the job read for its present
    content (kept when the athlete sets the shoe; None where none was read), and the offer to use the chosen
    shoe for every run of that kind (``store.offer_for``), or None."""

    session_id: str
    shoe_id: uuid.UUID | None
    chosen_by: str
    rule_row: str | None
    offer: KindOffer | None


class ActivityShoeOut(BaseModel):
    """A recorded run's own shoe choice; ``activity_key`` is the recording's when a self-report was replaced."""

    activity_key: str
    shoe_id: uuid.UUID | None


def _repick_now(db: Session) -> None:
    """After a shoe or pin write, in the same request: the sweep's own re-pick with no model call
    (``pick_job.enqueue`` with ``repick_only``), so the unconfirmed job picks of runs not yet done are re-made at
    once and the pages read after the write show them, not "No shoe yet" until the next sweep. The athlete's own
    picks, confirmed picks and done runs are never touched, and nothing is queued. In a savepoint: a failure
    rolls the re-pick back, is logged, and never fails the write (the next sweep re-makes the picks)."""
    try:
        with db.begin_nested():
            pick_job.enqueue(db, repick_only=True)
    except Exception as exc:  # noqa: BLE001 — the write stands; the sweep repairs the picks
        logger.warning("shoe re-pick after a write failed", error=safe_text(exc),
                       exc_info=loggable_traceback(exc))


@router.get("/shoes", response_model=ShoeList)
def list_shoes(athlete_id: uuid.UUID = Depends(require_athlete)) -> ShoeList:
    """Every shoe, with its distance, run counts and warning, and the kilometres in runs with no shoe."""
    with use_athlete(athlete_id), open_session() as s:
        return store.list_shoes(s)


@router.get("/shoes/unassigned", response_model=UnassignedRuns)
def list_unassigned_runs(athlete_id: uuid.UUID = Depends(require_athlete)) -> UnassignedRuns:
    """The runs counted in the kilometres with no shoe, newest first, and every shoe one can be put in. Read on
    demand by Profile's card (WP45 PR 2), never on a page's first load."""
    with use_athlete(athlete_id), open_session() as s:
        return views.unassigned_runs(s)


@router.post("/shoes", status_code=201, response_model=ShoeSaved)
def add_shoe(payload: NewShoe, athlete_id: uuid.UUID = Depends(require_athlete)) -> ShoeSaved:
    """Add a shoe. It counts runs from the athlete's today; its warn-at limit is empty unless given. The answer
    carries the table "Which shoe for which run" as it now stands."""
    with use_athlete(athlete_id), open_session() as s:
        shoe = store.add_shoe(s, payload)
        _repick_now(s)
        return store.saved_view(s, shoe.id)


@router.patch("/shoes/{shoe_id}", response_model=ShoeSaved)
def change_shoe(
    shoe_id: uuid.UUID, payload: ShoeChanges, athlete_id: uuid.UUID = Depends(require_athlete),
) -> ShoeSaved:
    """Change a shoe's name, type, starting distance, limit or first-choice mark, or retire it (ending its pins)
    or bring it back. The answer carries the table as it now stands."""
    try:
        with use_athlete(athlete_id), open_session() as s:
            store.update_shoe(s, shoe_id, payload)
            _repick_now(s)
            return store.saved_view(s, shoe_id)
    except ShoeRefusal as exc:
        raise RefusalAnswer(exc) from exc


@router.put("/shoes/kinds/{kind}", response_model=ShoeList)
def set_kind_shoe(kind: str, payload: ShoeChoiceIn, athlete_id: uuid.UUID = Depends(require_athlete)) -> ShoeList:
    """Use one shoe for every run of ``kind`` (the athlete's pin), or with ``null`` go back to traen's order.
    The answer is the shoes with the table as it now stands. A pin is ended, never deleted."""
    if not _KIND_RE.match(kind):
        raise RefusalAnswer(ShoeRefusal("NO_SUCH_KIND", store.NO_SUCH_KIND))
    try:
        with use_athlete(athlete_id), open_session() as s:
            store.set_pin(s, kind, payload.shoe_id)
            _repick_now(s)
            return store.list_shoes(s)
    except ShoeRefusal as exc:
        raise RefusalAnswer(exc) from exc


@router.put("/sessions/{session_id}/shoe", response_model=SessionShoeOut)
def set_session_shoe(
    session_id: str, payload: ShoeChoiceIn, athlete_id: uuid.UUID = Depends(require_athlete),
) -> SessionShoeOut:
    """Set or clear a planned run's shoe, as the athlete's own choice: no pick overwrites it."""
    if not is_session_id(session_id):
        raise HTTPException(status_code=400, detail="invalid session id")
    try:
        with use_athlete(athlete_id), open_session() as s:
            pick = store.set_session_shoe(s, session_id, payload.shoe_id)
            return SessionShoeOut(session_id=pick.session_id, shoe_id=pick.shoe_id, chosen_by=pick.chosen_by,
                                  rule_row=pick.rule_row, offer=store.offer_for(s, pick))
    except ShoeRefusal as exc:
        raise RefusalAnswer(exc) from exc


@router.put("/sessions/{session_id}/kind", response_model=SessionKindOut)
def set_session_kind(
    session_id: str, payload: KindChoiceIn, athlete_id: uuid.UUID = Depends(require_athlete),
) -> SessionKindOut:
    """Set the kind of a planned run as the athlete's, or with ``null`` go back to traen's reading. A job's shoe is
    re-picked from the table at once, with no model call; the athlete's own or confirmed shoe stays."""
    if not is_session_id(session_id):
        raise HTTPException(status_code=400, detail="invalid session id")
    try:
        with use_athlete(athlete_id), open_session() as s:
            pick = pick_job.set_session_kind(s, session_id, payload.kind)
            kind = rules.RuleRow(pick.rule_row) if pick is not None and pick.rule_row in _KIND_VALUES else None
            shown = kind is not None and not (pick.content_hash or "").startswith(pick_job.UNREAD)
            return SessionKindOut(
                session_id=session_id, shoe_id=pick.shoe_id if pick is not None else None,
                chosen_by=pick.chosen_by if pick is not None else None,
                kind=kind.value if shown else None, kind_label=rules.kind_label(kind) if shown else None,
                kind_source=(pick.kind_source or "model") if shown else None,
            )
    except ShoeRefusal as exc:
        raise RefusalAnswer(exc) from exc


@router.put("/activities/{activity_key}/shoe", response_model=ActivityShoeOut)
def set_activity_shoe(
    activity_key: str, payload: ShoeChoiceIn, athlete_id: uuid.UUID = Depends(require_athlete),
) -> ActivityShoeOut:
    """Set or clear a recorded run's shoe; the athlete's choice wins over the planned session's shoe."""
    if not is_activity_key(activity_key):
        raise HTTPException(status_code=400, detail="invalid activity key")
    try:
        with use_athlete(athlete_id), open_session() as s:
            choice = store.set_activity_shoe(s, activity_key, payload.shoe_id)
            return ActivityShoeOut(activity_key=choice.provider_activity_id, shoe_id=choice.shoe_id)
    except ShoeRefusal as exc:
        raise RefusalAnswer(exc) from exc
