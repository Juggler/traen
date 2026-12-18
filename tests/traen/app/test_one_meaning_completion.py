"""Whether a planned session is done, read on every surface that says so.

The completion rule is one (``traen.plan.completion``, WORKLOG D263) and ``tests/traen/plan/test_completion.py``
holds its internal readers to it on planted rows. This holds the published surfaces to it, on rows the
real write paths made: the write's answer (``put_sessions``' dose) and the brief that prints the same
day lines, ``week_review``, ``recent_activities``' session column, ``activity_detail``'s planned
session, the query snapshot, the check-in schedule (``list_interactions``), the past/done guard, the
dashboard's Today, Calendar, grid and Session pages, and a replay (a full retransform). One week:

- **A day boundary on both sides.** The athlete's calendar is New York and the clock Thursday 23:45
  there, already Friday 03:45 in UTC. Each activity starts at 23:30 athlete-local, the next UTC day.
- **A self-report.** Tuesday's run, logged with ``log_activity`` for 23:30 that Tuesday, completes
  Tuesday's session (its link, the log's own match).
- **A device run the plan came after.** Thursday's run synced at 23:30 before the athlete's Claude wrote
  Thursday's and Friday's runs, so no link names a session: the rule infers it for Thursday's run, the
  same athlete day, and never Friday's, the same UTC day.
- **Missing evidence.** Monday's run has no activity: missed. Friday's is still to come.

The check-in schedule reads the plan over the rule's reach (``completions_between``) where the week's
readers read one ISO week; completion.py names where the two may differ (a stale link across a week's
edge), which this week does not hold, so here they agree. Each assertion names the surface and the
field it read. Every value is invented.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.traen.activity_fixtures import add_raw
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.mcp_calls import ToolError, mcp_call
from tests.traen.plan_seed import seed_week
from traen.app.server import build_app
from traen.coach.athlete import set_athlete_timezone
from traen.commands.db import mark_unprocessed
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.sync.service import SyncService

SUBJECT = "one-meaning-done@example.invalid"
NEW_YORK = ZoneInfo("America/New_York")
#: Sunday before the week, when the plan's first days and the check-in are written.
SUNDAY = dt.datetime(2026, 10, 11, 12, 0, tzinfo=NEW_YORK)
#: Thursday 15 October 2026 (2026-W42), 23:45 in New York: 03:45 on Friday in UTC.
CLOCK = dt.datetime(2026, 10, 15, 23, 45, tzinfo=NEW_YORK)
WEEK = "2026-W42"
MON, TUE = "s_omdone0001", "s_omdone0002"
#: The device run, Thursday 23:30 in New York.
DEVICE_KEY = "77000001"
DEVICE_START_UTC = "2026-10-16 03:30:00"

#: Each run's athlete day.
DATES = {"mon": "2026-10-12", "tue": "2026-10-13", "thu": "2026-10-15", "fri": "2026-10-16"}

#: Each surface's word for a session's state, as done, missed or planned (still to come or today, undone).
_STATE = {"completed": "done", "partial": "done", "modified": "done", "done": "done", "missed": "missed",
          "planned": "planned", "today": "planned"}


def _tool(name: str, args: dict, *, clock: dt.datetime = CLOCK) -> dict:
    with use_subject(SUBJECT):
        return mcp_call(SUBJECT, name, args, clock=clock)


def _agree(expected: object, **surfaces: object) -> None:
    """Every surface reads ``expected``; a failure names each that drifted and what it read."""
    drifted = {surface: read for surface, read in surfaces.items() if read != expected}
    assert not drifted, f"expected {expected!r} on every surface; drifted: {drifted}"


def _tsv(text: str) -> list[dict[str, str]]:
    header, *rows = text.splitlines()
    return [dict(zip(header.split("\t"), row.split("\t"), strict=True)) for row in rows]


def _new_run(day: str, minutes: int, title: str) -> dict:
    """An id-less run for ``day`` of the week, as put_sessions takes it (dated)."""
    (raw,) = yaml.safe_load(endurance_session(sport="run", day=day, minutes=minutes, workout_type="easy",
                                              sid="s_unused0000", title=title))
    raw.pop("id")
    raw["day"] = DATES[day]
    return {"session_yaml": yaml.safe_dump(raw, sort_keys=False), "base_revision": "new"}


@pytest.fixture
def week(monkeypatch) -> dict:
    """The week as the write paths leave it, and every surface read under the one clock."""
    aid = provision_user(SUBJECT)
    with use_athlete(aid), open_session() as s:
        set_athlete_timezone(s, "America/New_York")
        s.commit()
    with time_machine.travel(SUNDAY, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml(WEEK, [
            endurance_session(sport="run", day="mon", minutes=40, workout_type="easy", sid=MON, title="Monday run"),
            endurance_session(sport="run", day="tue", minutes=45, workout_type="easy", sid=TUE, title="Tuesday run"),
        ]))
    _tool("create_check_in", {"prompt": "Legs after the run, 0-10?", "kind": "scale_0_10", "active_from": "2026-10-12",
                              "active_to": "2026-10-25", "on_session": "run"}, clock=SUNDAY)
    logged = _tool("log_activity", {"sport": "run", "title": "Evening run", "date": "2026-10-13",
                                    "start_time": "23:30", "duration_minutes": 45, "rpe": 3})
    with use_athlete(aid), open_session() as s:
        add_raw(s, key=DEVICE_KEY, processed=False, raw_data={
            "activityId": DEVICE_KEY, "activityName": "Late run", "startTimeGMT": DEVICE_START_UTC,
            "activityType": {"typeKey": "running"}, "duration": 3000.0, "distance": 9000.0,
            "averageHR": 140.0, "maxHR": 160.0,
        })
        s.commit()
    with time_machine.travel(CLOCK, tick=False), use_athlete(aid), open_session() as s:
        assert SyncService(s, match_plan=True).retransform()["transform_failed"] == 0
        s.commit()
    written = _tool("put_sessions", {"items": [_new_run("thu", 50, "Thursday run"), _new_run("fri", 40, "Friday run")],
                                     "reason": "the rest of the week"})
    thu, fri = (o["session_id"] for o in written["sessions"])
    read = {"aid": aid, "ids": {"mon": MON, "tue": TUE, "thu": thu, "fri": fri}, "logged": logged["activity_key"],
            "written": written}
    with use_athlete(aid), open_session() as s:
        read["device_link"] = s.execute(
            select(ActivityResult.planned_session_id)
            .join(RawActivity, ActivityResult.raw_activity_id == RawActivity.id)
            .where(RawActivity.provider_activity_id == DEVICE_KEY)
        ).scalar_one()
    read |= _reads(monkeypatch, read["ids"].values())
    read["details"] = {key: _tool("activity_detail", {"activity_key": key}).get("planned_session")
                       for key in (read["logged"], DEVICE_KEY)}
    read["interactions"] = _tool("list_interactions", {})
    thu_item = _tool("plan_session", {"session_id": thu})
    try:
        _tool("put_sessions", {"items": [{**thu_item, "session_yaml": thu_item["session_yaml"].replace(
            "time_minutes: 50", "time_minutes: 55")}], "reason": "longer"})
        read["thu_rewrite"] = "written"
    except ToolError as refused:
        read["thu_rewrite"] = str(refused)
    return read


def _reads(monkeypatch, sids) -> dict:
    """The reads that say which session is done, under the clock: the tools, then the pages."""
    out = {
        "plan_brief": _tool("plan_brief", {})["brief"].splitlines(),
        "week_review": _tool("week_review", {}),
        "recent_activities": _tsv(_tool("recent_activities", {})["activities"]),
        "query_planned": _tool("query_training_data", {"sql": "SELECT session_id, status FROM planned_sessions"}),
        "query_links": _tool("query_training_data", {"sql": "SELECT activity_key, planned_session_id FROM activities"}),
    }
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with time_machine.travel(CLOCK, tick=False), TestClient(build_app()) as client:
        out["today"] = client.get("/api/today").json()["plan"]
        out["calendar"] = client.get("/api/plan/weeks").json()
        out["grid"] = client.get("/api/plan/grid").json()
        out["session"] = {sid: client.get(f"/api/plan/sessions/{sid}").json() for sid in sids}
        out["activities"] = client.get("/api/activities").json()["activities"]
    return out


def _dose_states(lines: list[str], ids: dict[str, str]) -> dict[str, str]:
    """Each run's state on the dose's day lines ("Tue 2026-10-13 run 45 easy done = 45, load 37")."""
    out = {}
    for code, sid in ids.items():
        (line,) = [line for line in lines if line.startswith(f"{code.capitalize()} {DATES[code]} ")]
        words = line.split(" = ")[0].split()
        out[sid] = words[-1] if words[-1] in ("done", "missed") else "planned"
    return out


def _pages(read: dict) -> dict[str, dict[str, dict]]:
    """Each dashboard page's session entries, by page, then by session id."""
    (grid_week,) = [w for w in read["grid"]["weeks"] if w["iso_week"] == WEEK]
    return {
        "Today (weeks[0].sessions)": {s["id"]: s for s in read["today"]["weeks"][0]["sessions"]},
        "Calendar (weeks[0].sessions)": {s["id"]: s for s in read["calendar"]["weeks"][0]["sessions"]},
        "grid (weeks[].sessions)": {s["id"]: s for s in grid_week["sessions"]},
        "Session page": read["session"],
    }


def _completed_by(read: dict) -> dict[str, dict[str, str | None]]:
    """``{surface: {session id: the activity key that completes it, or None}}`` from every surface naming one."""
    ids = read["ids"].values()
    review = {p["session_id"]: p.get("activity_key") for p in read["week_review"]["planned"]["sessions"]}
    linked = {row["session_id"]: row["activity_key"] for row in read["recent_activities"] if row["session_id"]}
    query = {sid: key for key, sid in read["query_links"]["rows"] if sid}
    detail = {d["session_id"]: key for key, d in read["details"].items() if d} if "details" in read else None
    out = {
        "week_review: planned.sessions[].activity_key": {sid: review.get(sid) for sid in ids},
        "recent_activities: session_id": {sid: linked.get(sid) for sid in ids},
        "query_training_data: activities.planned_session_id": {sid: query.get(sid) for sid in ids},
        **{f"{page}: activity_key": {sid: sessions[sid]["activity_key"] for sid in ids}
           for page, sessions in _pages(read).items()},
    }
    if detail is not None:
        out["activity_detail: planned_session.session_id"] = {sid: detail.get(sid) for sid in ids}
    return out


def _states(read: dict) -> dict[str, dict[str, str]]:
    """``{surface: {session id: done, missed or planned}}`` from every surface that states one."""
    ids = read["ids"]
    query = dict(read["query_planned"]["rows"])
    review = {p["session_id"]: p["status"] for p in read["week_review"]["planned"]["sessions"]}
    out = {
        "plan_brief: the dose's day lines": _dose_states(read["plan_brief"], ids),
        "week_review: planned.sessions[].status": {sid: _STATE[review[sid]] for sid in ids.values()},
        "query_training_data: planned_sessions.status": {sid: _STATE[query[sid]] for sid in ids.values()},
        **{f"{page}: status": {sid: _STATE[sessions[sid]["status"]] for sid in ids.values()}
           for page, sessions in _pages(read).items()},
    }
    if "written" in read:
        (dose_week,) = read["written"]["dose"]["weeks"]
        out["put_sessions answer: dose.weeks[].days"] = _dose_states(dose_week["days"], ids)
    return out


def test_one_activity_completes_each_session_on_every_surface(week):
    ids = week["ids"]
    by = {ids["mon"]: None, ids["tue"]: week["logged"], ids["thu"]: DEVICE_KEY, ids["fri"]: None}
    state = {ids["mon"]: "missed", ids["tue"]: "done", ids["thu"]: "done", ids["fri"]: "planned"}
    # The device run synced before the plan held Thursday: no link, so Thursday's run is the rule's inference.
    assert week["device_link"] is None

    _agree(by, **_completed_by(week))
    _agree(state, **_states(week))
    (grid_week,) = [w for w in week["grid"]["weeks"] if w["iso_week"] == WEEK]
    _agree({sid: key is not None for sid, key in by.items()}, **{
        "grid: session_loads[].done is a number": {
            sid: grid_week["session_loads"][sid]["done"] is not None for sid in ids.values()},
    })

    # The check-in schedule: asked on run days; Monday's run not done, Tuesday's done and unanswered;
    # Thursday's is today's, done today, so still asked and not missing yet.
    (check_in,) = week["interactions"]["check_ins"]
    _agree((["2026-10-13"], ["2026-10-12"]), **{
        "list_interactions: check_ins[].missing_days, not_done_days":
            (check_in["missing_days"], check_in["not_done_days"]),
    })
    # The past/done guard reads the same completion: today's run, done by inference, is not rewritten.
    assert f"session {ids['thu']}" in week["thu_rewrite"] and "matched activity" in week["thu_rewrite"]


def test_each_activity_lands_on_its_athlete_day_although_utc_is_a_day_ahead(week):
    """Both activities started at 23:30 in New York, the next day in UTC: every surface dates them on the
    athlete's day, and today is Thursday on each that names it."""
    days = {week["logged"]: "2026-10-13", DEVICE_KEY: "2026-10-15"}
    _agree(days, **{
        "recent_activities: date": {r["activity_key"]: r["date"] for r in week["recent_activities"]},
        "/api/activities: date": {a["key"]: a["date"] for a in week["activities"]},
        "week_review: days[].activities[]": {
            a["activity_key"]: d["date"] for d in week["week_review"]["days"] for a in d["activities"]},
    })
    _agree({week["logged"]: "23:30", DEVICE_KEY: "23:30"}, **{
        "recent_activities: start": {r["activity_key"]: r["start"] for r in week["recent_activities"]},
    })
    _agree("2026-10-15", **{
        "Today: today": week["today"]["today"],
        "Calendar: today": week["calendar"]["today"],
        "grid: today": week["grid"]["today"],
        "Session page: today": week["session"][week["ids"]["thu"]]["today"],
    })


def test_a_replay_completes_the_same_sessions(week, monkeypatch):
    """A full retransform (``traen db retransform``) replays the self-report through the same path and
    re-links the device run, now that the plan holds Thursday: the same activity completes each session."""
    before = _completed_by(week)
    with time_machine.travel(CLOCK, tick=False), use_athlete(week["aid"]), open_session() as s:
        mark_unprocessed(s, None)
        assert SyncService(s, match_plan=True).retransform()["transform_failed"] == 0
        s.commit()
    after = {"ids": week["ids"], **_reads(monkeypatch, week["ids"].values())}
    replayed = _completed_by(after)
    _agree(next(iter(before.values())), **replayed)
    _agree(next(iter(_states(week).values())), **_states(after))
