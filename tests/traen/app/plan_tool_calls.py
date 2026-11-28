"""What the plan store's tool tests share: calls through ``/mcp``'s handler as two athletes, made-up
items and sessions, and the state a refused write must leave alone. Invented text only."""

from __future__ import annotations

import datetime as dt
import json

import yaml
from sqlalchemy import select

from tests.traen.mcp_calls import mcp_result
from tests.traen.plan_brief_token import current_brief
from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.seed import digest
from traen.db.coach_models import PlanRevision, PlanSession
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.db.tool_call_models import ToolCall

SUBJECT = "test|plan-tool-layer"
OTHER = "test|plan-tool-layer-other"
#: Made-up text that may reach the store and the caller, and nothing else.
MARKER = "Quokka-Zebra-5518-marker"
NOTE = MINIMAL["note"]


def provision_two() -> None:
    provision_user(SUBJECT)
    provision_user(OTHER)


def call(name: str, args: dict, *, subject: str = SUBJECT):
    """The handler's answer, with the arguments as given: these tests hold the gate itself."""
    return mcp_result(subject, name, args, fill_brief=False)


def ok(name: str, args: dict, *, subject: str = SUBJECT) -> dict:
    result = call(name, args, subject=subject)
    assert not result.is_error, result.output
    return json.loads(result.output)


def refused(name: str, args: dict, *, subject: str = SUBJECT) -> str:
    result = call(name, args, subject=subject)
    assert result.is_error, result.output
    return result.output


def brief(subject: str = SUBJECT) -> str:
    return ok("plan_brief", {}, subject=subject)["brief_token"]


def item(content: dict, base: str = "new") -> dict:
    return {"item_yaml": yaml.safe_dump(content, sort_keys=False), "base_revision": base}


def put_items(*items: dict, subject: str = SUBJECT, reason: str = "made-up reason", **more) -> dict:
    return ok("put_plan_items", {"items": list(items), "brief": brief(subject), "reason": reason, **more},
              subject=subject)


def new_note(title: str = "Shoes", *, subject: str = SUBJECT) -> tuple[str, str, str]:
    """A new note: its id, its token and the write that created it."""
    out = put_items(item({**NOTE, "title": title}), subject=subject)
    return out["items"][0]["id"], out["items"][0]["base_revision"], out["write_id"]


def future_week() -> str:
    """An ISO week that is not past, whenever the test runs."""
    year, week, _ = (dt.date.today() + dt.timedelta(days=14)).isocalendar()
    return f"{year}-W{week:02d}"


def session_item(title: str = "Easy run") -> dict:
    content = {
        "day": (dt.date.today() + dt.timedelta(days=9)).isoformat(), "sport": "run", "title": title,
        "purpose": "easy aerobic run",
        "prescription": {
            "description": "easy",
            "general_info": {"title": title, "purpose": "easy aerobic run", "workout_type": "easy",
                             "estimated_duration_minutes": 40.0, "difficulty": 3},
            "session_structure": [{"type": "segment", "name": "Easy", "intent": "work", "activity": "run",
                                   "prescription": {"mode": "time", "time_minutes": 32.0}}],
        },
    }
    return {"session_yaml": yaml.safe_dump(content, sort_keys=False), "base_revision": "new"}


def run_yaml(day: str, *, sid: str | None = None, title: str = "Easy run", minutes: float = 45,
             extra_info: str = "", target: str = "{percent: 70, of: threshold_pace}") -> str:
    """One run session as a put_sessions item: a YAML mapping, ``day`` its ISO date."""
    head = f"id: {sid}\n" if sid else ""
    return (
        f"{head}day: {day}\n"
        "sport: run\n"
        f"title: {title}\n"
        "purpose: aerobic\n"
        "prescription:\n"
        f"  description: {title}\n"
        "  general_info:\n"
        f"    title: {title}\n"
        "    workout_type: easy\n"
        f"    estimated_duration_minutes: {minutes}\n"
        "    purpose: aerobic\n"
        "    difficulty: 3\n"
        f"{extra_info}"
        "  session_structure:\n"
        "    - type: segment\n"
        "      intent: work\n"
        "      name: main\n"
        f"      prescription: {{mode: time, time_minutes: {minutes}}}\n"
        f"      targets: {{intensity: {target}}}\n"
    )


def put_session(title: str = "Easy run", *, subject: str = SUBJECT, reason: str = "made-up reason") -> dict:
    return ok("put_sessions", {"items": [session_item(title)], "brief": current_brief(subject), "reason": reason},
              subject=subject)


def state(subject: str = SUBJECT) -> tuple:
    """Both item tables, the live sessions and the session trail, as one athlete sees them."""
    with use_athlete(provision_user(subject)), open_session() as s:
        sessions = s.execute(select(PlanSession.id, PlanSession.revision).order_by(PlanSession.id)).all()
        revisions = s.execute(select(PlanRevision.id).order_by(PlanRevision.id)).scalars().all()
        return digest(s), [tuple(row) for row in sessions], revisions


def recorded(tool: str, subject: str = SUBJECT) -> list[ToolCall]:
    with use_athlete(provision_user(subject)), open_session() as s:
        rows = s.execute(
            select(ToolCall).where(ToolCall.tool == tool).order_by(ToolCall.called_at, ToolCall.id)
        ).scalars().all()
        for row in rows:
            s.expunge(row)
        return rows
