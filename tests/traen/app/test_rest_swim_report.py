"""The swim-report endpoints — one press, and a question only when one is worth
asking.

A press is a JOB: the POST answers at once and the parse lands on a row the
client polls (``traen/interactions/swim_jobs.py``). These tests drive the
press, wait for the job to settle, and assert on what it recorded. The model is
stood in for throughout: a parse is billable, so they assert on *when* it is
bought as much as on what happens to the result. The job lifecycle itself —
cancel, resume, hand-back, adoption — has its own file (test_swim_parse_jobs.py).
"""

from __future__ import annotations

import copy
import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine
import yaml

from tests.traen.candidate_fixtures import add_candidate
from tests.traen.swim_report_fixtures import (
    RUN_WEEK_YAML,
    SESSION,
    SWIM_TEXT,
    SWIM_WEEK_YAML,
    VAGUE_TEXT,
    _canned_report,
    _seed_css,
    _seed_week,
    _vague_parse,
    press,
    settle,
)
from traen.db import scoped
from traen.db.context import use_athlete
from traen.db.session import get_engine, session_scope
from traen.db.tenancy import provision_user
from traen.schemas.swim_report import ParseFlag, SwimReport, SwimSet
from traen.swim_load import swim_load


def _impossible_report() -> SwimReport:
    """A send-off shorter than the rep it sends off — arithmetic the gate must
    refuse outright rather than record."""
    report = _canned_report()
    broken = report.sets[1].model_copy(update={"send_off_seconds": 60.0})
    return report.model_copy(update={"sets": [report.sets[0], broken, report.sets[2]]})


@pytest.fixture
def fake_parse(monkeypatch):
    """Stand in for the model. Returns the call recorder, so a test can assert
    how many times the parse was actually bought."""
    from traen.interactions import swim_jobs

    calls: list[dict] = []

    def _install(report: SwimReport) -> list[dict]:
        async def _fake(text, *, subject, css_seconds_per_100m=None, **kw):
            calls.append({"text": text, "css": css_seconds_per_100m})
            return report.model_copy(update={"text": text})

        monkeypatch.setattr(swim_jobs, "parse_swim_report", _fake)
        return calls

    return _install


def test_the_press_answers_at_once_with_a_job(client, swim_athlete, fake_parse):
    """The whole point: the request no longer waits for the model. The answer
    is a job the client can come back to, not a result."""
    fake_parse(_canned_report())

    r = client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": SWIM_TEXT})
    assert r.status_code == 202
    job = r.json()["job"]
    assert job["id"].startswith("spj_")
    assert job["status"] == "queued"
    assert job["text"] == SWIM_TEXT
    settle(client)


def test_clean_report_is_written_on_one_press(client, swim_athlete, fake_parse):
    fake_parse(_canned_report())

    job = press(client)
    assert job["status"] == "written"
    assert job["gate"]["clean"] is True
    assert job["report"]["confirmed"] is True
    assert job["activity"]["load_basis"] == "duration"
    assert job["activity"]["swim_sets_count"] == 3
    # `info` flags never reach the athlete: PACE_NOT_STATED fires on almost every
    # set by design and would bury the ones worth reading.
    assert all(f["severity"] != "info" for f in job["gate"]["flags"])
    assert len(client.get("/api/activities").json()["activities"]) == 1


def test_a_report_the_gate_refuses_comes_back_as_a_draft(client, swim_athlete, fake_parse):
    fake_parse(_impossible_report())

    job = press(client)
    assert job["status"] == "draft"
    assert any(f["code"] == "SEND_OFF_BELOW_WORK" for f in job["gate"]["flags"])
    assert job["activity"] is None
    assert client.get("/api/activities").json()["activities"] == []


def test_confirm_writes_a_draft_but_still_refuses_the_impossible(
    client, swim_athlete, fake_parse
):
    fake_parse(_canned_report())
    # No draft job froze a CSS here, so the confirm prices the report on the pipeline's for the
    # session's day, never on the posted one: on file, it scores on CSS.
    _seed_css(swim_athlete, 85.0)

    bad = client.post(
        f"/api/sessions/{SESSION}/swim-report/confirm",
        json={"report": _impossible_report().model_dump(mode="json")},
    )
    assert bad.status_code == 409
    assert client.get("/api/activities").json()["activities"] == []

    ok = client.post(
        f"/api/sessions/{SESSION}/swim-report/confirm",
        json={"report": _canned_report().model_dump(mode="json")},
    )
    assert ok.status_code == 200 and ok.json()["written"] is True
    assert ok.json()["activity"]["load_basis"] == "duration"


def test_a_confirm_that_waits_out_its_bound_for_the_week_answers_503(client, swim_athlete, monkeypatch):
    """The confirm's write takes the session's week, as the tick does (``sync.manual.materialize_completion``).
    A wait for it that runs out is busy, 503 with nothing written (``interactions_api.busy_as_503``), as the
    tick's is; it answered 500."""
    monkeypatch.setattr(scoped, "LOCK_WAIT", "300ms")
    with use_athlete(swim_athlete), session_scope(get_engine()) as holder:
        assert scoped.lock_week(holder, "2026-W28") is not None
        r = client.post(
            f"/api/sessions/{SESSION}/swim-report/confirm",
            json={"report": _canned_report().model_dump(mode="json")},
        )
        holder.rollback()
    assert r.status_code == 503, r.text
    assert client.get("/api/activities").json()["activities"] == []


def test_resending_the_same_words_does_not_buy_a_second_parse(
    client, swim_athlete, fake_parse
):
    calls = fake_parse(_canned_report())

    assert press(client)["status"] == "written"
    assert len(calls) == 1

    again = client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": SWIM_TEXT})
    assert again.status_code == 200, "no job: the words are already on record"
    assert again.json()["job"]["status"] == "written"
    assert again.json()["job"]["report"]["confirmed"] is True
    assert len(calls) == 1, "a byte-identical resubmit must not call the model again"


def test_the_written_report_reaches_the_dashboard_payload(client, swim_athlete, fake_parse):
    """The read-back the athlete confirmed is the one they see afterwards — the
    front-end renders the set table off this payload rather than recomputing it."""
    fake_parse(_canned_report())
    press(client)

    detail = client.get(f"/api/plan/sessions/{SESSION}")
    assert detail.status_code == 200, detail.text
    session = detail.json()
    assert session["swim_report"] is not None
    assert session["swim_report"]["confirmed"] is True
    assert [s["reps"] for s in session["swim_report"]["sets"]] == [1, 8, 1]
    # The stated/inferred distinction survives the trip: it is what the read-back
    # renders in two ink weights, and what decides if a pace may anchor CSS.
    work = session["swim_report"]["sets"][1]
    assert "rep_seconds" in work["stated"]
    assert "rep_seconds" not in session["swim_report"]["sets"][0]["stated"]
    # A parsed swim scores interval adherence like any run.
    assert session["execution"]["sets"], "the 8x100 should align against the plan"


def test_each_rep_s_outcome_names_the_set_it_was_swum_in(client, swim_athlete, fake_parse):
    """The screen puts a mark beside a swum set by the set its rep was done in. It paired the two lists by
    place: with a planned set left out, a set swum as planned read "missed" (a real swim, 2026-12-23)."""
    week = yaml.safe_load(SWIM_WEEK_YAML)
    steps = week["sessions"][0]["prescription"]["session_structure"]
    builds = copy.deepcopy(steps[1])
    builds.update(name="Builds", repeat={"count": 4, "label": "4 x 50"})
    builds["children"][0].update(name="50 build", prescription={"mode": "distance", "distance_meters": 50.0})
    # Two reps of their own, outside any repeat: the first is swum, the second left out.
    fast, short = copy.deepcopy(steps[1]["children"][0]), copy.deepcopy(steps[1]["children"][0])
    fast.update(name="400 fast", prescription={"mode": "distance", "distance_meters": 400.0})
    short.update(name="200 fast", prescription={"mode": "distance", "distance_meters": 200.0})
    steps[1:] = [builds, *steps[1:], fast, short]
    _seed_week(swim_athlete, yaml.safe_dump(week))
    swum = _canned_report()
    alone = SwimSet(order=3, label="400 fast", intent="work", reps=1, rep_distance_m=400, rep_seconds=340)
    fake_parse(swum.model_copy(update={"sets": [*swum.sets[:2], alone, swum.sets[2].model_copy(update={"order": 4})]}))
    press(client)

    sets = client.get(f"/api/plan/sessions/{SESSION}").json()["execution"]["sets"]
    assert [(s["label"], s["outcomes"], s["done_in"]) for s in sets] == [
        ("4 × 50 build", ["missed"] * 4, [None] * 4),
        ("8 × 100 swim", ["on_target"] * 8, [1] * 8),
        ("400 fast", ["on_target"], [2]),
        ("200 fast", ["missed"], [None]),
    ]


def test_report_upgrades_a_session_already_marked_done(client, swim_athlete, fake_parse):
    """Marking done first and reporting afterwards is the ordinary path."""
    fake_parse(_canned_report())

    marked = client.put(f"/api/sessions/{SESSION}/completion", json={"completed": True})
    assert marked.json()["activity"]["load_basis"] == "duration"

    job = press(client)
    assert job["status"] == "written"
    assert job["activity"]["load_basis"] == "duration"
    assert len(client.get("/api/activities").json()["activities"]) == 1


def test_a_stale_css_is_read_and_frozen_in_the_report(client, swim_athlete, monkeypatch):
    """WP12, D33: the press reads the CSS the sync transforms read for the session's day, a
    stale one included. A test 120 days before the session (CSS's stale band: 99-168 days)
    read as no CSS here, so the prompt was told none was known and the report froze none."""
    from traen.db.models import (
        AnchorId,
        AnchorSport,
    )
    from traen.db.session import open_session
    from traen.interactions import swim_jobs

    session_day = dt.date(2026, 7, 8)  # 2026-W28's Wednesday
    with use_athlete(swim_athlete), open_session() as s:
        add_candidate(s, AnchorSport.SWIMMING, AnchorId.CSS, 100 / 85.0, "m/s", session_day - dt.timedelta(days=120),
                      derivation_method="test fixture",
                      evidence_ref={"declared_via": "test_fixture", "test_protocol_id": "css_400_200"})
    handed: list[float | None] = []

    async def _parse(text, *, subject, css_seconds_per_100m=None, **kw):
        handed.append(css_seconds_per_100m)
        # The real parse freezes the CSS it is handed (`llm/swim_parse.py::_to_report`).
        return _canned_report(text=text, css_seconds_per_100m=css_seconds_per_100m)

    monkeypatch.setattr(swim_jobs, "parse_swim_report", _parse)
    job = press(client)
    assert handed == [pytest.approx(85.0)]
    assert job["status"] == "written"
    assert job["report"]["css_seconds_per_100m"] == pytest.approx(85.0)


def test_refused_on_a_non_swim_session_before_the_model_is_called(
    client, monkeypatch, fake_parse
):
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _seed_week(aid, RUN_WEEK_YAML)
    calls = fake_parse(_canned_report())

    r = client.post("/api/sessions/s_3333abcd45/swim-report", json={"text": SWIM_TEXT})
    assert r.status_code == 409
    assert calls == [], "a parse costs money — never buy one for a session that cannot take it"
    assert client.get("/api/sessions/s_3333abcd45/swim-report/job").json()["job"] is None


def test_refused_on_a_swim_planned_after_today_before_the_model_is_called(
    client, swim_athlete, fake_parse
):
    """BH-49: a report is a completion, and a session that has not happened yet cannot take
    one. Refused where the non-swim session is, before a parse is bought."""
    calls = fake_parse(_canned_report())
    # 2026-W28's Wednesday is 8 July; it is 7 July, midday in Copenhagen.
    with time_machine.travel(dt.datetime(2026, 7, 7, 12, 0, tzinfo=ZoneInfo("Europe/Copenhagen")), tick=False):
        r = client.post(f"/api/sessions/{SESSION}/swim-report", json={"text": SWIM_TEXT})
    assert r.status_code == 409 and "after today" in r.json()["detail"]
    assert calls == [], "a parse costs money — never buy one for a session that cannot take it"
    assert client.get(f"/api/sessions/{SESSION}/swim-report/job").json()["job"] is None


def test_bad_input_is_refused_at_the_boundary(client, swim_athlete, fake_parse):
    calls = fake_parse(_canned_report())

    assert client.post(
        "/api/sessions/not-a-session/swim-report", json={"text": SWIM_TEXT}
    ).status_code == 400
    assert client.post(
        f"/api/sessions/{SESSION}/swim-report", json={"text": "   "}
    ).status_code == 422
    assert client.post(
        "/api/sessions/s_9999999999/swim-report", json={"text": SWIM_TEXT}
    ).status_code == 404
    assert client.get("/api/sessions/not-a-session/swim-report/job").status_code == 400
    assert calls == []


def test_confirm_applies_the_readings_the_athlete_picked(client, swim_athlete, fake_parse):
    """A tap has to change the record, or the question was theatre. The client
    sends what was CHOSEN, never an edited structure — the server applies it and
    re-gates, so what lands is a report this code assembled."""
    fake_parse(_canned_report())

    r = client.post(
        f"/api/sessions/{SESSION}/swim-report/confirm",
        json={
            "report": _canned_report().model_dump(mode="json"),
            # The 8x100 re-read as 4 rounds of 2.
            "answers": {"2": "WORK 4x2x100m @1:25 st1:40"},
        },
    )
    assert r.status_code == 200 and r.json()["written"] is True
    work = r.json()["report"]["sets"][1]
    assert (work["rounds"], work["reps"]) == (4, 2)
    assert work["rep_seconds"] == 85  # the stated pace survived the re-read

    detail = client.get(f"/api/plan/sessions/{SESSION}")
    assert detail.status_code == 200, detail.text
    stored = detail.json()
    assert (stored["swim_report"]["sets"][1]["rounds"],
            stored["swim_report"]["sets"][1]["reps"]) == (4, 2)


def test_an_unreadable_answer_is_refused_not_guessed(client, swim_athlete, fake_parse):
    fake_parse(_canned_report())
    r = client.post(
        f"/api/sessions/{SESSION}/swim-report/confirm",
        json={
            "report": _canned_report().model_dump(mode="json"),
            "answers": {"2": "whatever the athlete tapped"},
        },
    )
    assert r.status_code == 400
    assert client.get("/api/activities").json()["activities"] == []


def _metres(report: dict) -> float:
    return sum(s["rounds"] * s["reps"] * (s["rep_distance_m"] or 0) for s in report["sets"])


def test_a_vague_description_is_filled_to_its_totals_in_the_job(client, swim_athlete, fake_parse):
    """The job fills after the vote and gates the filled sets: they meet the
    stated distance and time, every filled number says so, and the swim is
    written on the one press."""
    from traen.analytics.swim_fill import FILL_VERSION

    fake_parse(_vague_parse())
    job = press(client, text=VAGUE_TEXT)
    assert job["status"] == "written", job["gate"]
    report = job["report"]
    assert report["fill_version"] == FILL_VERSION
    assert _metres(report) == 1800
    assert job["gate"]["swum_seconds"] == pytest.approx(3600, abs=1)
    assert job["gate"]["dead_time_seconds"] == 0
    sprints, easy = report["sets"]
    assert (sprints["reps"], sprints["rep_seconds"]) == (16, 18)
    assert sorted(sprints["estimated"]) == ["break_after_seconds", "reps", "rest_seconds"]
    assert sorted(easy["estimated"]) == ["rep_distance_m", "rep_seconds"]
    assert job["activity"]["load_basis"] == "duration"
    assert job["activity"]["load_score"] == job["gate"]["estimated_tss"] == swim_load(3600.0)

    # What the athlete reads back is the filled report, estimates marked.
    stored = client.get(f"/api/plan/sessions/{SESSION}").json()["swim_report"]
    assert stored["fill_version"] == FILL_VERSION
    assert stored["sets"][1]["estimated"] == easy["estimated"]


def test_a_filled_swims_load_is_badged_estimated_in_the_index_and_the_detail(client, swim_athlete, fake_parse):
    """F7: a swim's load measures no intensity, so the activity list and the activity page both
    carry the "estimated" badge."""
    fake_parse(_vague_parse())
    job = press(client, text=VAGUE_TEXT)
    assert job["status"] == "written", job["gate"]
    (entry,) = client.get("/api/activities").json()["activities"]
    assert entry["load_basis"] == "duration" and entry["estimated_load"] is True
    assert client.get(f"/api/activity/{entry['key']}").json()["estimated_load"] is True


def test_a_written_out_swims_load_is_badged_estimated_too(client, swim_athlete, fake_parse):
    """The flat rate on the clock: the paces the athlete wrote out do not make it a measurement."""
    fake_parse(_canned_report())
    assert press(client)["status"] == "written"
    (entry,) = client.get("/api/activities").json()["activities"]
    assert entry["load_basis"] == "duration" and entry["estimated_load"] is True
    assert client.get(f"/api/activity/{entry['key']}").json()["estimated_load"] is True


def test_a_written_out_description_is_written_exactly_as_parsed(client, swim_athlete, fake_parse):
    """The fill never touches a swim the athlete wrote out."""
    fake_parse(_canned_report())
    job = press(client)
    assert job["report"]["fill_version"] is None
    assert all(s["estimated"] == [] for s in job["report"]["sets"])
    parsed = _canned_report().model_dump(mode="json")
    assert [s["rep_seconds"] for s in job["report"]["sets"]] == [s["rep_seconds"] for s in parsed["sets"]]


def test_confirm_fills_again_after_the_athletes_answer(client, swim_athlete, fake_parse):
    """An answer that changes a set changes what is left for the open part. The
    server unfills the draft it is sent, applies the answer, fills again and
    gates: what is written is still a report this code assembled."""
    contested = _vague_parse(flags=[ParseFlag(
        code="SAMPLES_DISAGREED", set_order=1, severity="ask",
        message="independent reads of this set disagreed",
        options=["WORK 25m @0:18", "WORK 12x25m @0:18"],
    )])
    fake_parse(contested)
    job = press(client, text=VAGUE_TEXT)
    assert job["status"] == "draft"
    draft = job["report"]
    assert draft["sets"][0]["reps"] == 16 and draft["sets"][1]["rep_distance_m"] == 1400

    r = client.post(
        f"/api/sessions/{SESSION}/swim-report/confirm",
        json={"report": draft, "answers": {"1": "WORK 12x25m @0:18"}},
    )
    assert r.status_code == 200, r.text
    sprints, easy = r.json()["report"]["sets"]
    # Twelve is the athlete's answer now, not the table's number.
    assert (sprints["reps"], sprints["count_word"]) == (12, None)
    assert "reps" not in sprints["estimated"]
    assert easy["rep_distance_m"] == 1500  # what 1800 m leaves after 12 x 25
    assert _metres(r.json()["report"]) == 1800


def test_confirm_does_not_take_a_clients_fill_on_trust(client, swim_athlete, fake_parse):
    """A draft that comes back with its filled numbers changed is filled again
    from its own transcription: the client cannot write an estimate of its own."""
    from traen.analytics.swim_fill import fill_report

    draft = fill_report(_vague_parse()).model_dump(mode="json")
    draft["sets"][1]["rep_distance_m"] = 400.0  # an "estimate" no rule produced
    r = client.post(f"/api/sessions/{SESSION}/swim-report/confirm", json={"report": draft})
    assert r.status_code == 200, r.text
    assert r.json()["report"]["sets"][1]["rep_distance_m"] == 1400


def test_the_job_and_the_confirm_share_metres_in_the_planned_pool_length(client, monkeypatch, fake_parse):
    """F10 (science pre-review R2 item 4): a parse with no pool length is filled in the planned
    session's 50 m lengths, by the job and again by the confirm, and the stored report's own pool
    length stays unstated: the plan's says how the fill shares metres, never what the athlete swam."""
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _seed_week(aid, SWIM_WEEK_YAML.replace('pool_length: "25m"', 'pool_length: "50m"'))
    parse = SwimReport.model_validate(dict(
        text=VAGUE_TEXT, total_distance_m=2000, pool_length_m=None, css_seconds_per_100m=120.0,
        sets=[
            SwimSet(order=1, label="warm up", intent="warmup"),
            SwimSet(order=2, label="lots of 25s flat out, roughly 18 sec each", intent="work",
                    reps=1, count_word="many", rep_distance_m=25, rep_seconds=18,
                    intensity=["sprint"], intensity_scope="set",
                    stated=["rep_distance_m", "rep_seconds", "intensity"]),
            SwimSet(order=3, label="a lot of easy swimming", intent="recovery", count_word="many",
                    intensity=["easy"], intensity_scope="set", stated=["intensity"]),
        ],
    ))
    fake_parse(parse)
    job = press(client, text=VAGUE_TEXT)
    report = job["report"]
    assert [s["rep_distance_m"] for s in report["sets"]] == [550, 25, 1050]  # 25 m lengths: 525, 25, 1075
    assert report["pool_length_m"] is None

    r = client.post(f"/api/sessions/{SESSION}/swim-report/confirm", json={"report": report})
    assert r.status_code == 200, r.text
    assert [s["rep_distance_m"] for s in r.json()["report"]["sets"]] == [550, 25, 1050]
    assert r.json()["report"]["pool_length_m"] is None


def test_ask_options_carry_a_readable_label(client, swim_athlete, fake_parse):
    """The options are canonical shorthand; the labels are what the athlete
    actually reads on the chips."""
    # UNIT_AMBIGUOUS on purpose: it has no mechanical alternate to compare, so
    # the gate keeps it an `ask` rather than settling it as harmless. A nesting
    # flag whose two readings draw the same set-table is correctly downgraded to
    # `info` and never reaches the athlete at all.
    contested = _canned_report().model_copy(update={
        "flags": [ParseFlag(
            code="UNIT_AMBIGUOUS", set_order=2, severity="ask",
            message="two readings", options=["WORK 8x100m st1:40", "WORK 4x2x100m st1:40"],
        )],
    })
    fake_parse(contested)

    job = press(client)
    assert job["status"] == "draft"
    flag = next(f for f in job["gate"]["flags"] if f["options"])
    assert flag["option_labels"] == ["8 × 100 m on 1:40", "4 × 2 × 100 m on 1:40"]
