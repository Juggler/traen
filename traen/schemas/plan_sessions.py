"""The session-level plan write's payload: what ``put_sessions`` takes.

A plan is written session by session (the MCP pivot, ``b5ff3d60:wiki/overall-project/mcp-pivot/``):
each item is ONE session as YAML — the ``plan_session`` format, with ``day`` the
session's ISO date (``YYYY-MM-DD``) — beside the base_revision its read returned, or
``"new"`` to create; each removal names a session and its base_revision. Nothing is
removed unless it is named, and every token is the session's own (``s:<id>@<n>``,
``traen.plan.revision``), so a write never covers a session it does not name.

The draft that ``plan_audit`` and ``training_forecast`` overlay on the stored sessions
(:class:`PlanDraft`) is this payload without the tokens: the same session YAML (an id
optional) and the ids to leave out. The core turns an item into a dated session with
``traen.coach.write.dated_session`` and places it in storage with
``traen.plan.dates.storage_pair`` (``traen.coach.draft``).

Boundary schemas, at the bottom of the stack: the tool signature names them, and the
core write validates the same instances.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

_CFG = ConfigDict(extra="forbid")

# The two models carry no docstring on purpose: a model's docstring is published as its
# schema's description, beside the tool parameter's own, in every conversation.


# One session to create or replace.
class SessionPut(BaseModel):
    model_config = _CFG

    session_yaml: str = Field(description="One session as YAML (plan_session format); `day` is its ISO date.")
    base_revision: str = Field(
        description='Its base_revision from plan_session or plan_week(full=true); "new" to create.'
    )
    # Nullable, as every optional nested field is: a strict-mode caller sends null for unset.
    allow_duplicate: bool | None = Field(
        None, description="true: create it even if a live session has this date, sport and title."
    )


# One session to remove: tombstoned, so its trail is kept and plan_revert restores it.
class SessionRemoval(BaseModel):
    model_config = _CFG

    session_id: str = Field(description='The session id ("s_" + 10 characters).')
    base_revision: str = Field(description="Its base_revision from plan_session or plan_week(full=true).")


# What a read lays over the stored sessions to see the plan as a put_sessions call would
# leave it, writing nothing: that call's payload without its tokens (``plan_audit``,
# ``training_forecast``; ``traen.coach.draft``). Both lists are nullable, as every optional
# nested field is: a strict-mode caller sends null for unset.
class PlanDraft(BaseModel):
    model_config = _CFG

    items: list[str] | None = Field(
        None, description="Session YAML as put_sessions takes it, `day` its ISO date; no id for a new one."
    )
    remove: list[str] | None = Field(None, description="Ids of stored sessions to leave out.")
