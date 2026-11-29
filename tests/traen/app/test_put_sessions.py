"""``put_sessions`` — the session write the tools plan with (the MCP pivot, WP3a).

Driven through the handler ``/mcp`` runs (``build_specs(subject, caller="mcp")``), so the
arguments are validated against the published contract and the result is the JSON the
athlete's Claude reads. Sessions are dated by ISO dates; storage keeps ``(iso_week,
day)``; every session carries its own token; nothing is removed by omission; the
container week is created on demand; one transaction.
"""

from __future__ import annotations

import copy
import datetime as dt
from contextlib import contextmanager
from zoneinfo import ZoneInfo

import pytest
import time_machine
import yaml
from sqlalchemy import select

from tests.traen.app.plan_tool_calls import run_yaml
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.mcp_calls import ToolError, mcp_call
from tests.traen.plan_seed import seed_week, store_legacy_day
from traen.app import tools
from traen.app.mcp.toolspec import schema_for
from traen.coach.athlete import set_athlete_timezone
from traen.coach.write import put as write_module
from traen.db.coach_models import PlanRevision, PlanSession, PlanWeek
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.schemas.plan_sessions import SessionPut

SUBJECT = "github|put-sessions"
#: Monday 2026-10-12 (2026-W42), midday.
CLOCK = dt.datetime(2026, 10, 12, 12, 0, tzinfo=dt.timezone.utc)
WEEK = "2026-W42"
RUN, RIDE, LEGACY = "s_putsess001", "s_putsess002", "s_putsess003"


@pytest.fixture(autouse=True)
def _plan():
    provision_user(SUBJECT)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml(WEEK, [
            endurance_session(sport="run", day="tue", minutes=45, workout_type="easy", sid=RUN, title="Easy run"),
            endurance_session(sport="bike", day="thu", minutes=60, workout_type="endurance", sid=RIDE,
                              title="Endurance ride"),
            # An older row whose stored day is an ISO date (the schema has always allowed it).
            endurance_session(sport="run", day="'2026-10-17'", minutes=30, workout_type="easy", sid=LEGACY,
                              title="Shakeout"),
        ]))
        store_legacy_day(LEGACY)


def _tool(name: str, args: dict, *, clock: dt.datetime = CLOCK):
    return mcp_call(SUBJECT, name, args, clock=clock)


def _token(sid: str) -> str:
    return _tool("plan_session", {"session_id": sid})["base_revision"]


def _yaml_id(item: dict) -> str:
    """A read item's session id: its YAML's ``id``, the only place the item names it."""
    return yaml.safe_load(item["session_yaml"])["id"]


def _put(items=(), remove=(), reason: str = "plan it", **kwargs):
    args = {"reason": reason, **kwargs}
    if items:
        args["items"] = list(items)
    if remove:
        args["remove"] = list(remove)
    return _tool("put_sessions", args)


def _rows() -> dict[str, PlanSession]:
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        rows = s.execute(select(PlanSession)).scalars().all()
        for row in rows:
            s.expunge(row)
        return {row.id: row for row in rows}


def _revisions(sid: str) -> list[PlanRevision]:
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        rows = s.execute(
            select(PlanRevision).where(PlanRevision.entity_kind == "session", PlanRevision.entity_id == sid)
            .order_by(PlanRevision.revision)
        ).scalars().all()
        for row in rows:
            s.expunge(row)
        return rows


# ── dates in, (iso_week, day) stored ──────────────────────────────────────────


def test_a_session_is_created_by_its_date_and_stored_under_its_week_and_weekday():
    out = _put([{"session_yaml": run_yaml("2026-10-20", title="Tempo base"), "base_revision": "new"}])
    assert list(out) == ["dose", "sessions", "changed", "write_id"] and out["changed"] is True
    (created,) = out["sessions"]
    sid = created["session_id"]
    assert created == {"session_id": sid, "date": "2026-10-20", "status": "created", "base_revision": f"s:{sid}@1"}
    row = _rows()[sid]
    assert (row.iso_week, row.day, row.ordinal) == ("2026-W43", "tue", 0)
    # The container week was created on demand, with its first revision.
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        assert s.execute(select(PlanWeek).where(PlanWeek.iso_week == "2026-W43")).scalar_one().revision == 1
        assert s.execute(select(PlanRevision.revision).where(
            PlanRevision.entity_kind == "week", PlanRevision.entity_id == "2026-W43")).scalars().all() == [1]
    # It reads back by its date, `day` an ISO date: the item to edit.
    read = _tool("plan_session", {"session_id": sid})
    assert _yaml_id(read) == sid and "day: '2026-10-20'" in read["session_yaml"]


def test_a_date_in_another_week_moves_the_session_to_the_end_of_that_week():
    out = _put([{"session_yaml": run_yaml("2026-10-21", sid=RUN), "base_revision": _token(RUN)}],
               reason="moved to Wednesday next week")
    assert out["sessions"][0]["status"] == "updated" and out["sessions"][0]["date"] == "2026-10-21"
    rows = _rows()
    assert (rows[RUN].iso_week, rows[RUN].day, rows[RUN].ordinal) == ("2026-W43", "wed", 0)
    assert rows[RIDE].iso_week == WEEK  # nothing else moved
    history = _tool("plan_history", {"session_id": RUN})["revisions"]
    assert [h["date"] for h in history] == ["2026-10-13", "2026-10-21"]
    assert history[-1]["reason"] == "moved to Wednesday next week"


def test_a_date_across_the_iso_year_boundary_lands_in_week_53():
    """1 January 2027 is a Friday of 2026-W53: the ISO year, not the calendar year."""
    out = _put([{"session_yaml": run_yaml("2027-01-01", title="New year run"), "base_revision": "new"}])
    sid = out["sessions"][0]["session_id"]
    row = _rows()[sid]
    assert (row.iso_week, row.day) == ("2026-W53", "fri")
    assert "day: '2027-01-01'" in _tool("plan_session", {"session_id": sid})["session_yaml"]
    read = _tool("plan_week", {"start": "2027-01-01"})
    assert f"2027-01-01\tFri\t{sid}\trun\tNew year run" in read["sessions"]
    assert {k: read["weeks"][0][k] for k in ("iso_week", "session_count", "minutes")} == {
        "iso_week": "2026-W53", "session_count": 1, "minutes": 45,
    }


def test_a_session_that_keeps_its_date_keeps_its_stored_day_verbatim():
    """The stored ``day`` is part of the activity-link id: an edit on the same date must
    not rewrite ``2026-10-17`` as ``sat``, or ``tue`` as a date."""
    _put([
        {"session_yaml": run_yaml("2026-10-17", sid=LEGACY, title="Shakeout", minutes=35),
         "base_revision": _token(LEGACY)},
        {"session_yaml": run_yaml("2026-10-13", sid=RUN, minutes=50), "base_revision": _token(RUN)},
    ])
    rows = _rows()
    assert (rows[LEGACY].iso_week, rows[LEGACY].day) == (WEEK, "2026-10-17")
    assert (rows[RUN].iso_week, rows[RUN].day) == (WEEK, "tue")
    assert rows[RUN].prescription["general_info"]["estimated_duration_minutes"] == 50


# ── one transaction, per-session tokens ───────────────────────────────────────


def test_one_stale_token_refuses_the_whole_call():
    stale = _token(RIDE)
    _put([{"session_yaml": endurance_session(sport="bike", day="2026-10-15", minutes=70, workout_type="endurance",
                                             sid=RIDE, title="Endurance ride"), "base_revision": stale}])
    with pytest.raises(ToolError, match=r"CONFLICT: session s_putsess002 moved since you read it.*plan_session"):
        _put([
            {"session_yaml": run_yaml("2026-10-13", sid=RUN, minutes=40), "base_revision": _token(RUN)},
            {"session_yaml": endurance_session(sport="bike", day="2026-10-15", minutes=80, workout_type="endurance",
                                               sid=RIDE, title="Endurance ride"), "base_revision": stale},
        ])
    assert len(_revisions(RUN)) == 1  # the valid item did not land either


def test_one_faulty_session_refuses_the_whole_call():
    prose = run_yaml("2026-10-16", title="Intervals").replace(
        "      name: main\n", "      name: main\n      description: \"6x800m hard with 90s jog rest\"\n")
    before = set(_rows())
    with pytest.raises(ToolError, match="STRUCTURE_IN_PROSE"):
        _put([
            {"session_yaml": run_yaml("2026-10-14", title="Recovery jog"), "base_revision": "new"},
            {"session_yaml": prose, "base_revision": "new"},
        ])
    assert set(_rows()) == before


def test_only_the_submitted_sessions_are_validated():
    """A stored session that would fail today's gates does not block a write that does not
    submit it: the gates judge what the call authors, not the whole plan."""
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        ride = s.execute(select(PlanSession).where(PlanSession.id == RIDE)).scalar_one()
        prescription = copy.deepcopy(ride.prescription)
        prescription["session_structure"][0]["description"] = "6x800m hard with 90s jog rest"
        ride.prescription = prescription
    out = _put([{"session_yaml": run_yaml("2026-10-13", sid=RUN, minutes=40), "base_revision": _token(RUN)}])
    assert out["sessions"][0]["status"] == "updated"
    # Submitting the faulty one is refused.
    with pytest.raises(ToolError, match="STRUCTURE_IN_PROSE"):
        _put([{"session_yaml": _tool("plan_session", {"session_id": RIDE})["session_yaml"],
               "base_revision": _token(RIDE)}])


def test_only_a_named_session_is_removed_and_a_removal_can_be_reverted():
    out = _put(remove=[{"session_id": RIDE, "base_revision": _token(RIDE)}], reason="travel day")
    assert out["sessions"] == [{"session_id": RIDE, "date": "2026-10-15", "status": "removed", "base_revision": "new"}]
    assert set(_rows()) == {RUN, LEGACY}
    history = _tool("plan_history", {"session_id": RIDE})["revisions"]
    assert history[-1]["removed"] is True and history[-1]["reason"] == "travel day (removed)"
    restored = _tool("plan_revert", {"session_id": RIDE, "to_revision": 1, "reason": "trip cancelled"})
    assert restored["date"] == "2026-10-15" and restored["changed"] is True
    assert RIDE in _rows()


# ── the duplicate guard ───────────────────────────────────────────────────────


def test_a_retried_create_returns_the_live_session_instead_of_minting_a_second():
    item = {"session_yaml": run_yaml("2026-10-16", title="Hill strides"), "base_revision": "new"}
    first = _put([item])["sessions"][0]
    again = _put([item])
    assert again["changed"] is False
    assert again["sessions"] == [{**first, "status": "existing"}]
    # Case, spacing and punctuation aside, the same title is the same session.
    renamed = {"session_yaml": run_yaml("2026-10-16", title="hill  strides!", minutes=50), "base_revision": "new"}
    with pytest.raises(ToolError, match=rf"live session {first['session_id']} already holds that date, sport and "
                       "title with other content.*allow_duplicate"):
        _put([renamed])
    second = _put([{**renamed, "allow_duplicate": True}])["sessions"][0]
    assert second["status"] == "created" and second["session_id"] != first["session_id"]
    with pytest.raises(ToolError, match=r"items\[1\] repeats items\[0\]"):
        _put([{"session_yaml": run_yaml("2026-10-18", title="Long run"), "base_revision": "new"}] * 2)


def _lands_first(monkeypatch, item: dict) -> list[dict]:
    """Make the next put_sessions call's first pass see no copy of ``item``, then commit one
    (another call, as a client retry would) before that call's write transaction opens.
    Returns the landed call's outcome, filled once it has run."""
    real, landed = write_module.write_txn, []

    @contextmanager
    def another_call_lands(*args, **kwargs):
        if not landed:
            landed.append(None)  # the nested call goes straight through
            landed[0] = _put([item])["sessions"][0]
        with real(*args, **kwargs) as session:
            yield session

    monkeypatch.setattr(write_module, "write_txn", another_call_lands)
    return landed


def _titled(title: str) -> list[str]:
    return [sid for sid, row in _rows().items() if row.title == title]


def test_a_copy_that_lands_after_the_first_pass_is_the_session_a_retry_answers(monkeypatch):
    item = {"session_yaml": run_yaml("2026-10-16", title="Hill strides"), "base_revision": "new"}
    landed = _lands_first(monkeypatch, item)
    retry = _put([item])
    assert landed[0]["status"] == "created"
    assert retry["changed"] is False and retry["sessions"] == [{**landed[0], "status": "existing"}]
    assert _titled("Hill strides") == [landed[0]["session_id"]]


def test_a_copy_that_lands_after_the_first_pass_refuses_a_create_with_other_content(monkeypatch):
    landed = _lands_first(monkeypatch, {"session_yaml": run_yaml("2026-10-16", title="Hill strides"),
                                        "base_revision": "new"})
    with pytest.raises(ToolError, match=r"already holds that date, sport and title with other content"):
        _put([{"session_yaml": run_yaml("2026-10-16", title="Hill strides", minutes=50), "base_revision": "new"}])
    assert _titled("Hill strides") == [landed[0]["session_id"]]


# ── what is refused, and what is not published ───────────────────────────────


def test_a_weekday_is_not_a_date():
    with pytest.raises(ToolError, match=r"items\[0\]: day must be an ISO date \(YYYY-MM-DD\), got 'tue'"):
        _put([{"session_yaml": run_yaml("tue"), "base_revision": "new"}])


def test_the_gates_hold_on_every_submitted_session():
    derived = "    effective_intensity: easy\n"
    with pytest.raises(ToolError, match="EFFECTIVE_INTENSITY_AUTHORED"):
        _put([{"session_yaml": run_yaml("2026-10-16", extra_info=derived), "base_revision": "new"}])
    with pytest.raises(ToolError, match="sets general_info.key_session, which this write does not author"):
        _put([{"session_yaml": run_yaml("2026-10-16", extra_info="    key_session: threshold\n"),
               "base_revision": "new"}])
    with pytest.raises(ToolError, match=r"items\[0\] has no id, so it creates a session.*must be \"new\""):
        _put([{"session_yaml": run_yaml("2026-10-16"), "base_revision": _token(RUN)}])
    with pytest.raises(ToolError, match=r"put_sessions items\[0\]"):  # a run targeting the bike's anchor
        _put([{"session_yaml": run_yaml("2026-10-16", target="{percent: 70, of: ftp}"), "base_revision": "new"}])
    with pytest.raises(ToolError, match="named more than once"):
        _put([{"session_yaml": run_yaml("2026-10-13", sid=RUN), "base_revision": _token(RUN)}],
             remove=[{"session_id": RUN, "base_revision": _token(RUN)}])
    with pytest.raises(ToolError, match="invalid arguments for put_sessions"):  # the contract refuses extras
        _put([{"session_yaml": run_yaml("2026-10-16"), "base_revision": "new", "evidence": []}])
    assert set(_rows()) == {RUN, RIDE, LEGACY}


def test_a_new_run_records_its_prediction():
    sid = _put([{"session_yaml": run_yaml("2026-10-16"), "base_revision": "new"}])["sessions"][0]["session_id"]
    (revision,) = _revisions(sid)
    assert revision.prediction is not None and revision.author == "mcp"


def test_the_full_read_round_trips_into_put_sessions_unchanged():
    """plan_week(full=true) answers an object (the toolkit evaluation's item 11), and its
    ``sessions`` are the put_sessions items verbatim: sent back whole through the published
    handler, they are a replay that changes nothing, and an edit made on one item's YAML
    lands under the same token."""
    read = _tool("plan_week", {"start": "2026-10-12", "end": "2026-10-18", "full": True})
    assert set(read) == {"start", "end", "sessions"}
    items = read["sessions"]
    assert [_yaml_id(i) for i in items] == [RUN, RIDE, LEGACY]
    out = _put(items)
    assert out["changed"] is False
    assert [s["status"] for s in out["sessions"]] == ["unchanged"] * 3
    assert [s["base_revision"] for s in out["sessions"]] == [i["base_revision"] for i in items]
    assert [len(_revisions(sid)) for sid in (RUN, RIDE, LEGACY)] == [1, 1, 1]  # nothing was written
    # The same read, edited, is a write.
    run = items[0]
    edited = {**run, "session_yaml": run["session_yaml"].replace("difficulty: 5", "difficulty: 4")}
    assert edited != run
    out = _put([edited], reason="a touch easier")
    assert out["changed"] is True and out["sessions"][0]["status"] == "updated"
    assert out["sessions"][0]["base_revision"] == f"s:{RUN}@2"


def test_a_plan_session_answer_sent_whole_is_a_put_sessions_item():
    """plan_session's answer is the item put_sessions takes, as it stands: sent back whole
    through the published handler it changes nothing, and with its YAML edited it is the
    update."""
    read = _tool("plan_session", {"session_id": RIDE})
    out = _put([read], reason="replay")
    assert out["changed"] is False and out["sessions"][0]["status"] == "unchanged"
    edited = {**read, "session_yaml": read["session_yaml"].replace("difficulty: 5", "difficulty: 4")}
    assert edited != read
    out = _put([edited], reason="a touch easier")
    assert out["changed"] is True and out["sessions"][0]["status"] == "updated"
    assert out["sessions"][0]["base_revision"] == f"s:{RIDE}@2"


def test_a_read_item_holds_only_fields_the_write_takes():
    """What a plan read returns for a session is exactly what put_sessions takes for it: its
    keys are SessionPut's fields, so the read and the write cannot drift apart again."""
    full = _tool("plan_week", {"start": "2026-10-12", "end": "2026-10-18", "full": True})["sessions"]
    for item in [_tool("plan_session", {"session_id": RUN}), *full]:
        assert set(item) <= set(SessionPut.model_fields)
        assert set(item) == {"session_yaml", "base_revision"}


def test_a_mid_week_full_read_with_past_and_done_sessions_round_trips_too():
    """The read an agent edits from mid-week holds sessions the past/done guard closes: on a
    Copenhagen athlete's Thursday morning, Tuesday's run is past and Thursday's ride is done.
    Each item is plan_session's answer byte for byte; the whole read sent back unchanged
    writes nothing, the same read with Saturday's session edited writes that one alone, and
    an edit of the past or the done one is still refused."""
    cph = ZoneInfo("Europe/Copenhagen")
    thursday = dt.datetime(2026, 10, 15, 8, 0, tzinfo=cph)
    with use_athlete(provision_user(SUBJECT)), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
        raw = RawActivity(provider="garmin", provider_activity_id="8101", raw_data={"activityId": "8101"},
                          generated_by="sync", processed=True)
        s.add(raw)
        s.flush()
        s.add(ActivityResult(raw_activity_id=raw.id, sport_type=SportType.BIKE, duration_minutes=61,
                             started_at=dt.datetime(2026, 10, 15, 6, 30, tzinfo=cph), generated_by="sync",
                             data_tier="full"))
    read = _tool("plan_week", {"full": True}, clock=thursday)
    assert (read["start"], read["end"]) == ("2026-10-12", "2026-10-18")
    items = read["sessions"]
    assert [_yaml_id(i) for i in items] == [RUN, RIDE, LEGACY]
    for item in items:
        assert item == _tool("plan_session", {"session_id": _yaml_id(item)}, clock=thursday)
    replay = items
    out = _tool("put_sessions", {"items": replay, "reason": "replay"}, clock=thursday)
    assert out["changed"] is False and [s["status"] for s in out["sessions"]] == ["unchanged"] * 3

    def easier(item: dict) -> dict:
        edited = {**item, "session_yaml": item["session_yaml"].replace("difficulty: 5", "difficulty: 4")}
        assert edited != item
        return edited

    out = _tool("put_sessions", {"items": [*replay[:2], easier(replay[2])], "reason": "a touch easier"},
                clock=thursday)
    assert out["changed"] is True and [s["status"] for s in out["sessions"]] == ["unchanged", "unchanged", "updated"]
    assert _rows()[LEGACY].day == "2026-10-17"  # the stored day, verbatim
    with pytest.raises(ToolError, match=r"session s_putsess001\): it touches 2026-10-13, a day before today "
                       r"\(2026-10-15\)"):
        _tool("put_sessions", {"items": [easier(replay[0])], "reason": "x"}, clock=thursday)
    with pytest.raises(ToolError, match=r"session s_putsess002\): it already has its matched activity"):
        _tool("put_sessions", {"items": [easier(replay[1])], "reason": "x"}, clock=thursday)
    assert [len(_revisions(sid)) for sid in (RUN, RIDE, LEGACY)] == [1, 1, 2]


def test_the_tool_publishes_no_governance_parameters():
    schema = schema_for(tools.put_sessions)
    assert list(schema["properties"]) == ["items", "remove", "brief", "reason"] and schema["required"] == ["reason"]
    item = schema["properties"]["items"]["anyOf"][0]["items"]
    assert set(item["properties"]) == {"session_yaml", "base_revision", "allow_duplicate"}
    removal = schema["properties"]["remove"]["anyOf"][0]["items"]
    assert set(removal["properties"]) == {"session_id", "base_revision"}
    assert tools.tool_annotations(tools.put_sessions) == {
        "readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": False,
    }
    published = {name for name, _ in tools.iter_tools()}
    assert "put_sessions" in published
    assert not published & {"put_week", "put_session", "delete_session", "plan_week_full", "plan_weeks"}


