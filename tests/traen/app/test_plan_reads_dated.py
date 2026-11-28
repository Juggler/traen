"""The dated plan reads (the MCP pivot, WP3a): ``plan_week(start, end, full)``,
``plan_session``, and the session-only ``plan_history`` / ``plan_revert``.

Reads take and return ISO dates: a row is a date and a weekday, the full read is the
``put_sessions`` items, and nothing week-level (notes, rules, decisions, the week token)
is published. Each week carries its drift since it was first written, with each change's
reason, and with no routine-run read.

Both reads answer a JSON object (the toolkit evaluation's item 11, 2026-10-17): the
compact read's sessions are one TSV table inside it, its weeks and the plan's extent are
fields, and the full read's sessions are the ``put_sessions`` items verbatim; the history
names its session and lists its revisions.
"""

from __future__ import annotations

import datetime as dt
import json
import re

import pytest
import time_machine
import yaml
from sqlalchemy import delete, select

from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.mcp_calls import ToolError, mcp_call
from tests.traen.plan_seed import seed_week
from traen.app.mcp.toolspec import build_specs
from traen.db.coach_models import PlanSession, PlanWeek
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject

SUBJECT = "github|dated-reads"
UTC = dt.timezone.utc
#: Wednesday 2026-10-14 (2026-W42).
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=UTC)
W42, W43 = "2026-W42", "2026-W43"
RUN, RIDE, LIFT, NEXT_RUN = "s_dated00001", "s_dated00002", "s_dated00003", "s_dated00004"


@pytest.fixture(autouse=True)
def _plan():
    provision_user(SUBJECT)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_week(
            "notes: a heavy week at work\n" + week_yaml(W42, [
                endurance_session(sport="run", day="thu", minutes=45, workout_type="easy", sid=RUN, title="Easy run"),
                endurance_session(sport="bike", day="sat", minutes=90, workout_type="endurance", sid=RIDE,
                                  title="Long ride"),
                strength_session(day="fri", minutes=40, workout_type="full_body", sid=LIFT, title="Gym"),
            ]),
            reason="plan the week",
        )
        seed_week(week_yaml(W43, [
            endurance_session(sport="run", day="mon", minutes=30, workout_type="easy", sid=NEXT_RUN, title="Shakeout"),
        ]), reason="plan next week")


def _tool(name: str, args: dict | None = None, *, clock: dt.datetime = CLOCK):
    return mcp_call(SUBJECT, name, args, clock=clock)


#: The compact read's table header: the session's date and weekday, then the names the
#: other plan tools use (``session_id``, ``workout_type``).
COLUMNS = "date\tweekday\tsession_id\tsport\ttitle\tminutes\tworkout_type"
#: The seeded weeks' first write, at the fixture's clock, with nothing changed since.
AS_WRITTEN = {"authored_at": "2026-10-14 12:00Z", "revisions_since": 0}


def test_plan_week_reads_the_athletes_current_week_by_date_as_an_object():
    out = _tool("plan_week")
    assert list(out) == ["start", "end", "first_planned", "last_planned", "weeks", "sessions"]
    assert (out["start"], out["end"]) == ("2026-10-12", "2026-10-18")
    # The whole plan on record, beyond the range.
    assert (out["first_planned"], out["last_planned"]) == ("2026-10-15", "2026-10-19")
    assert out["weeks"] == [
        {"iso_week": W42, "session_count": 3, "minutes": 175, "since_authored": AS_WRITTEN},
    ]
    # One row per session, by date — never the stored weekday code or the week's ordinal.
    assert out["sessions"].splitlines() == [
        COLUMNS,
        f"2026-10-15\tThu\t{RUN}\trun\tEasy run\t45\teasy",
        f"2026-10-16\tFri\t{LIFT}\tstrength\tGym\t40\tfull_body",
        f"2026-10-17\tSat\t{RIDE}\tbike\tLong ride\t90\tendurance",
    ]
    # Nothing week-level is published: no notes, no rules, no decisions, no token.
    served = json.dumps(out)
    assert "heavy week" not in served and "base_revision" not in served and "revision\"" not in served


def test_a_range_spans_weeks_and_a_lone_date_runs_to_its_sunday():
    out = _tool("plan_week", {"start": "2026-10-16", "end": "2026-10-19"})
    # The rows are the range's; each week counts the whole week, which is what a week's
    # load is planned against (Thursday's run is outside the range).
    assert out["weeks"] == [
        {"iso_week": W42, "session_count": 3, "minutes": 175, "since_authored": AS_WRITTEN},
        {"iso_week": W43, "session_count": 1, "minutes": 30, "since_authored": AS_WRITTEN},
    ]
    assert [row.split("\t")[2] for row in out["sessions"].splitlines()[1:]] == [LIFT, RIDE, NEXT_RUN]
    assert f"2026-10-19\tMon\t{NEXT_RUN}" in out["sessions"]
    lone = _tool("plan_week", {"start": "2026-10-17"})
    assert (lone["start"], lone["end"]) == ("2026-10-17", "2026-10-18")
    # A range with nothing in it still names the plan on record, and says so.
    empty = _tool("plan_week", {"start": "2026-11-02"})
    assert empty["weeks"] == [] and empty["sessions"] == COLUMNS
    assert (empty["first_planned"], empty["note"]) == ("2026-10-15", "no sessions planned in this range")


def test_a_session_whose_minutes_cannot_be_read_is_counted_apart():
    """A stored session can carry no minutes (validation's DURATION_UNRESOLVED warns and
    lets it through): its week counts it in session_count, leaves it out of minutes and says
    how many under without_minutes, and its row's minutes cell is empty, never a zero. The
    drift reads a session's derived values off its revisions, so the week reads as written."""
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        ride = s.execute(select(PlanSession).where(PlanSession.id == RIDE)).scalar_one()
        prescription = json.loads(json.dumps(ride.prescription))
        del prescription["general_info"]["estimated_duration_minutes"]
        ride.prescription = prescription
    out = _tool("plan_week")
    assert out["weeks"] == [
        {"iso_week": W42, "session_count": 3, "minutes": 85, "without_minutes": 1, "since_authored": AS_WRITTEN},
    ]
    assert f"2026-10-17\tSat\t{RIDE}\tbike\tLong ride\t\tendurance" in out["sessions"].splitlines()


def test_the_ranges_are_bounded_and_ordered():
    with pytest.raises(ToolError, match="is 93 days; this read takes at most 92"):
        _tool("plan_week", {"start": "2026-09-30", "end": "2026-12-31"})
    with pytest.raises(ToolError, match="is 15 days; this read takes at most 14"):
        _tool("plan_week", {"start": "2026-10-12", "end": "2026-10-26", "full": True})
    with pytest.raises(ToolError, match=r"end \(2026-10-10\) is before start"):
        _tool("plan_week", {"start": "2026-10-12", "end": "2026-10-10"})
    with pytest.raises(ToolError, match="invalid arguments for plan_week"):
        _tool("plan_week", {"start": "next tuesday"})


def test_full_returns_the_put_sessions_items_by_date():
    out = _tool("plan_week", {"full": True})
    assert list(out) == ["start", "end", "sessions"] and (out["start"], out["end"]) == ("2026-10-12", "2026-10-18")
    items = out["sessions"]
    # An item names its session and date in its YAML (`id`, `day`), nowhere else.
    assert all(set(i) == {"session_yaml", "base_revision"} for i in items)
    assert [(doc["id"], doc["day"]) for doc in (yaml.safe_load(i["session_yaml"]) for i in items)] == [
        (RUN, "2026-10-15"), (LIFT, "2026-10-16"), (RIDE, "2026-10-17"),
    ]
    # Each item is exactly what plan_session returns for it.
    assert items[2] == _tool("plan_session", {"session_id": RIDE})
    first = items[0]
    assert first["base_revision"] == f"s:{RUN}@1"
    assert "day: '2026-10-15'" in first["session_yaml"] and "effective_intensity" not in first["session_yaml"]
    assert first["session_yaml"].startswith(f"id: {RUN}\n")


def test_plan_session_is_dated():
    out = _tool("plan_session", {"session_id": RIDE})
    assert set(out) == {"base_revision", "session_yaml"}
    assert out["base_revision"] == f"s:{RIDE}@1"
    assert out["session_yaml"].startswith(f"id: {RIDE}\n") and "day: '2026-10-17'" in out["session_yaml"]
    with pytest.raises(ToolError, match="session s_nosuch0000 does not exist"):
        _tool("plan_session", {"session_id": "s_nosuch0000"})


def test_each_week_shows_its_drift_since_it_was_first_written_and_why():
    run = _tool("plan_session", {"session_id": RUN})
    ride = _tool("plan_session", {"session_id": RIDE})
    shorter = run["session_yaml"].replace("estimated_duration_minutes: 45", "estimated_duration_minutes: 30") \
        .replace("time_minutes: 45", "time_minutes: 30").replace("day: '2026-10-15'", "day: '2026-10-16'")
    _tool("put_sessions", {"items": [{"session_yaml": shorter, "base_revision": run["base_revision"]}],
                           "reason": "athlete slept badly — shorter, a day later"})
    moved = ride["session_yaml"].replace("day: '2026-10-17'", "day: '2026-10-20'")
    _tool("put_sessions", {"items": [{"session_yaml": moved, "base_revision": ride["base_revision"]}],
                           "reason": "race-day rehearsal moved"})
    weeks = {w["iso_week"]: w for w in _tool("plan_week", {"start": "2026-10-12", "end": "2026-10-25"})["weeks"]}
    w42, w43 = weeks[W42]["since_authored"], weeks[W43]["since_authored"]
    assert w42["authored_at"] == "2026-10-14 12:00Z" and w42["revisions_since"] > 0
    assert w42["changed"] == [
        f"{RUN}  Easy run: 45→30 min (-15); easy→easy; 2026-10-15→2026-10-16; 1 revision(s); "
        "why: athlete slept badly — shorter, a day later",
    ]
    assert w42["removed"] == [f"{RIDE} (Long ride, 90 min) → moved to 2026-10-20"] and "added" not in w42
    assert w43["added"] == [f"{RIDE} (Long ride, 90 min)"] and "changed" not in w43
    # The week the ride left counts what is left in it; the week it joined counts it.
    assert (weeks[W42]["session_count"], weeks[W43]["session_count"]) == (2, 2)


def test_plan_history_and_revert_work_on_one_session_and_recreate_a_missing_week():
    token = _tool("plan_session", {"session_id": NEXT_RUN})["base_revision"]
    _tool("put_sessions", {"remove": [{"session_id": NEXT_RUN, "base_revision": token}], "reason": "no time"})
    out = _tool("plan_history", {"session_id": NEXT_RUN})
    assert list(out) == ["session_id", "revisions"] and out["session_id"] == NEXT_RUN
    history = out["revisions"]
    assert [(h["revision"], h["date"], h.get("removed", False)) for h in history] == [
        (1, "2026-10-19", False), (2, "2026-10-19", True),
    ]
    assert {"author", "reason", "ts"} <= set(history[0]) and "justification_kind" not in history[0]
    # The emptied week's container is gone (as a re-import leaves it): the revert creates it.
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        s.execute(delete(PlanWeek).where(PlanWeek.iso_week == W43))
    restored = _tool("plan_revert", {"session_id": NEXT_RUN, "to_revision": 1, "reason": "time after all"})
    write_id = restored.pop("write_id")
    assert re.fullmatch(r"w_[a-z0-9]{16}", write_id)
    assert restored == {"session_id": NEXT_RUN, "date": "2026-10-19", "base_revision": f"s:{NEXT_RUN}@3",
                        "changed": True}
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        assert s.execute(select(PlanWeek).where(PlanWeek.iso_week == W43)).scalar_one() is not None
    with pytest.raises(ToolError, match="no revisions recorded for session"):
        _tool("plan_history", {"session_id": "s_nosuch0000"})
    # Once its day has passed, the session is the record: a revert does not change it.
    current = _tool("plan_session", {"session_id": NEXT_RUN})
    _tool("put_sessions", {"items": [{
        "session_yaml": current["session_yaml"].replace("difficulty: 5", "difficulty: 4"),
        "base_revision": current["base_revision"],
    }], "reason": "a touch easier"})
    with pytest.raises(ToolError, match=r"plan_revert refused \(session s_dated00004\).*a day before today"):
        _tool("plan_revert", {"session_id": NEXT_RUN, "to_revision": 3, "reason": "undo"},
              clock=dt.datetime(2026, 10, 21, 12, 0, tzinfo=UTC))


def test_the_published_descriptions_name_the_objects_the_reads_answer():
    """The description is all the athlete's Claude has to read the answer by: each names the
    fields it gets, in the names the other plan tools use, and no text layout."""
    (week,) = build_specs(SUBJECT, caller="mcp", allow={"plan_week"})
    for field in ("start", "end", "first_planned", "last_planned", "weeks", "since_authored", "sessions",
                  "weekday", "session_id", "workout_type", "base_revision", "session_yaml", "put_sessions"):
        assert field in week.description, field
    assert "trailer" not in week.description and "header" not in week.description
    # The full form answers only these three keys (`test_full_returns_the_put_sessions_items_by_date`),
    # and the description says so rather than reading as if only `sessions` changed (WP42, F17).
    assert "full=true: only {start, end, sessions}, as put_sessions items" in " ".join(week.description.split())
    (history,) =build_specs(SUBJECT, caller="mcp", allow={"plan_history"})
    for field in ("session_id", "revisions", "revision", "date", "author", "reason", "ts", "removed"):
        assert field in history.description, field
