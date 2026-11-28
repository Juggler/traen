"""The feedback REST endpoints — the "submit a suggestion" channel.

A plain free-text box under the dashboard's Profile page: the athlete reports a
bug or suggests an improvement, we store it in the one Postgres (athlete-scoped
via RLS), and read their own back. No attachments, no length cap — just text.
The row is the whole record: nothing is sent anywhere else. Same shape as the rest
of the interactive REST layer."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, field_validator

from traen.app.web_auth import Identity, require_athlete, require_identity
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.feedback import store
from traen.schemas.storable import StorableBody

router = APIRouter(prefix="/api", tags=["feedback"])


# Request body — Pydantic so the boundary validates strictly (project rule: no raw
# dicts at API boundaries). No max_length: the athlete may write as much as they like.
class SuggestionIn(StorableBody):
    body: str
    kind: str = "idea"

    @field_validator("body")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("suggestion body must not be empty")
        return v.strip()

    @field_validator("kind")
    @classmethod
    def _known_kind(cls, v: str) -> str:
        return v if v in store.KINDS else "other"


# Response models — Pydantic at the boundary so the shape is validated and shows up
# accurately in OpenAPI.
class SuggestionOut(BaseModel):
    id: int
    body: str
    kind: str
    created_at: str


class SuggestionListOut(BaseModel):
    suggestions: list[SuggestionOut]


@router.post("/suggestions", status_code=201, response_model=SuggestionOut)
def add_suggestion(
    payload: SuggestionIn,
    identity: Identity = Depends(require_identity),
) -> SuggestionOut:
    """Store a bug report / improvement idea and echo the saved row back."""
    with use_athlete(identity.athlete_id), open_session() as s:
        row = store.add_suggestion(s, payload.body, payload.kind)
    return SuggestionOut(**row)


@router.get("/suggestions", response_model=SuggestionListOut)
def list_suggestions(limit: int = 50, athlete_id: uuid.UUID = Depends(require_athlete)) -> SuggestionListOut:
    """The athlete's own submitted suggestions, newest first."""
    limit = max(1, min(limit, 200))
    with use_athlete(athlete_id), open_session() as s:
        return SuggestionListOut(suggestions=store.list_suggestions(s, limit))
