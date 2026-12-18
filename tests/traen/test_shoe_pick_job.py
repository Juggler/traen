"""The shoe-pick job (WP45, D108): the sweep that puts a shoe on each planned run of the coming days.

Against the real database: the sweep finds the planned runs from the athlete's today through the next 7 days,
queues the ones with no pick (or a pick made from other content) that the athlete has not chosen themselves, and
the job names a row of the table (an injected client stands in for the model) from which ``pick_shoe`` takes
the shoe. Pinned: the athlete's choice is never overwritten; one active shoe is picked from the kind the model
read (WP46: no ``only_shoe`` row is written); no shoe means nothing happens; a refused, invalid or cut-off answer
(or the model unreachable after its retries) picks from the plan's workout type, marked as such, and is not
asked again until the session or the prompt changes (WP46 PR 3); a changed session is picked again and an
unchanged one never twice; the request holds nothing about the shoes; a new rules version re-makes only
unconfirmed job picks, with no call; a job answered at an older prompt revision is asked again.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from types import SimpleNamespace

import anyio
import pytest
import time_machine
from sqlalchemy import select

from tests.traen.shoe_fixtures import (
    NOW,
    SUBJECT,
    W42,
    W42_FOUR,
    _Client,
    _jobs,
    _never,
    _picks,
    _repurpose,
    _run,
    _run_today,
    _seed,
    _session_pick,
    _shoe,
    _sweep,
    _test_run,
    _week,
)
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.cost_models import LLMCostEvent
from traen.db.session import open_session
from traen.db.shoe_models import SessionShoe, Shoe, ShoePickJob
from traen.db.tenancy import provision_user
from traen.enums import ShoeType
from traen.shoes import pick_job
from traen.shoes.pick_job import ShoePickRegistry, runs_in_window
from traen.shoes.store import session_content_hash, set_session_shoe

pytestmark = pytest.mark.fail_closed  # the sweep runs in the server (tests/traen/conftest.py, runs_fail_closed)


@pytest.fixture(autouse=True)
def _midday():
    with time_machine.travel(NOW, tick=False):
        yield


@pytest.fixture
def athlete():
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
    return athlete_id


def _by_title(**rows: str):
    """An answer by the run's title: ``Easy_Run="easy"`` answers "easy" for a title holding "Easy Run"."""
    def answer(request):
        prompt = request["messages"][0]["content"]
        for title, row in rows.items():
            if title.replace("_", " ") in prompt:
                return row
        raise AssertionError(f"no scripted answer for {prompt!r}")
    return answer


# ── the window ───────────────────────────────────────────────────────────────


def test_the_window_is_today_through_seven_days_and_runs_only(athlete):
    _seed(athlete)
    with use_athlete(athlete), open_session() as s:
        ids = {row.id for row in runs_in_window(s)}
    assert ids == {"s_today00042", "s_plus700043"}


def test_the_window_is_the_athletes_own_day():
    """At 11:00 UTC on Wednesday the 14th it is 01:00 on Thursday the 15th on Kiritimati (UTC+14) and 00:00 on
    Wednesday the 14th on Pago Pago (UTC-11): the same instant, two windows."""
    east, west = provision_user("wp45-east@example.invalid"), provision_user("wp45-west@example.invalid")
    with time_machine.travel(dt.datetime(2026, 10, 14, 11, 0, tzinfo=dt.timezone.utc), tick=False):
        for athlete_id, zone in ((east, "Pacific/Kiritimati"), (west, "Pacific/Pago_Pago")):
            with use_athlete(athlete_id), open_session() as s:
                set_athlete_timezone(s, zone)
            _seed(athlete_id)
            with use_athlete(athlete_id), open_session() as s:
                ids = {row.id for row in runs_in_window(s)}
            if athlete_id == east:  # 15th to 22nd: Wednesday the 14th is past, Thursday the 22nd is in
                assert ids == {"s_plus700043", "s_plus800043"}
            else:  # 14th to 21st
                assert ids == {"s_today00042", "s_plus700043"}


# ── no call: one shoe, no shoe, the athlete's choice ─────────────────────────


def test_one_active_shoe_is_picked_from_the_kind_the_model_read(athlete):
    """WP46: with one shoe the model is still asked, so the stored kind is the kind read; no ``only_shoe`` row
    is written. The lone daily shoe stands in for the tempo shoe."""
    _seed(athlete)
    only = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _shoe(athlete, "Garden pair", ShoeType.OTHER)  # never picked, so it does not count
    client = _Client(_by_title(Easy_Run="easy", Tempo_Run="tempo"))
    _sweep(client)
    picks = _picks(athlete)
    assert len(client.calls) == 2
    assert picks["s_today00042"][:3] == (only, "job", "easy")
    assert picks["s_plus700043"][:3] == (only, "job", "tempo")
    assert "only_shoe" not in {p[2] for p in picks.values()}


def test_with_no_pickable_shoe_nothing_happens(athlete):
    _seed(athlete)
    _shoe(athlete, "Garden pair", ShoeType.OTHER)
    client = _Client(_never)
    _sweep(client)
    assert _picks(athlete) == {} and _jobs(athlete) == [] and client.calls == []


def test_the_athletes_choice_is_never_overwritten(athlete):
    _seed(athlete)
    daily, cushion = _shoe(athlete, "Grey pair", ShoeType.DAILY), _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_today00042", daily)
    client = _Client(_by_title(Easy_Run="easy", Tempo_Run="tempo"))
    _sweep(client)
    _sweep(client)
    picks = _picks(athlete)
    assert picks["s_today00042"][:3] == (daily, "athlete", None)
    assert all("s_today00042" not in json.dumps(c["messages"]) for c in client.calls)
    assert cushion  # the job would have picked it


def test_a_choice_made_while_the_job_waits_is_not_overwritten(athlete):
    _seed(athlete)
    daily, _ = _shoe(athlete, "Grey pair", ShoeType.DAILY), _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    registry = ShoePickRegistry(client=_Client(_by_title(Easy_Run="easy", Tempo_Run="tempo")))
    anyio.run(registry.enqueue_all)
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_today00042", daily)
    anyio.run(registry.work_all)
    assert _picks(athlete)["s_today00042"][:3] == (daily, "athlete", None)


# ── the job ──────────────────────────────────────────────────────────────────


def test_the_job_names_the_row_and_the_code_picks_the_shoe(athlete):
    _seed(athlete)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    tempo = _shoe(athlete, "Fast pair", ShoeType.TEMPO)
    client = _Client(_by_title(Easy_Run="easy", Tempo_Run="tempo"))
    _sweep(client)
    picks = _picks(athlete)
    assert picks["s_today00042"][:3] == (cushion, "job", "easy")
    assert picks["s_plus700043"][:3] == (tempo, "job", "tempo")
    assert daily not in {p[0] for p in picks.values()}
    assert {(j.session_id, j.status, j.outcome, j.rule_row) for j in _jobs(athlete)} == {
        ("s_today00042", "done", "picked", "easy"), ("s_plus700043", "done", "picked", "tempo"),
    }


def test_the_request_holds_no_shoe(athlete):
    _seed(athlete)
    ids = [_shoe(athlete, "Zephyr Racer Pink", ShoeType.RACE, start_km=437.5, warn=777),
           _shoe(athlete, "Cloudbank Slipper", ShoeType.MAX_CUSHION, start_km=612.25)]
    client = _Client(_by_title(Easy_Run="easy", Tempo_Run="tempo"))
    _sweep(client)
    assert len(client.calls) == 2
    for index in range(2):
        sent = client.text(index) + json.dumps(client.calls[index]["output_format"].model_json_schema())
        assert "Zephyr" not in sent and "Cloudbank" not in sent
        assert all(str(i) not in sent for i in ids)
        assert "437.5" not in sent and "612.25" not in sent and "777" not in sent
        assert "shoe" not in sent.lower()


def test_an_unchanged_session_makes_no_second_call(athlete):
    _seed(athlete)
    _shoe(athlete, "Grey pair", ShoeType.DAILY), _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    client = _Client(_by_title(Easy_Run="easy", Tempo_Run="tempo"))
    _sweep(client)
    _sweep(client)
    assert len(client.calls) == 2


def test_a_changed_session_is_picked_again(athlete):
    _seed(athlete)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    tempo = _shoe(athlete, "Fast pair", ShoeType.TEMPO)
    client = _Client(_by_title(Easy_Run="easy", Tempo_Run="tempo", Fartlek_Run="tempo"))
    _sweep(client)
    before = _picks(athlete)["s_today00042"]
    _seed(athlete, _week("2026-W42", _run("s_yest000042", "tue", "Easy Run", "easy"),
                         _run("s_today00042", "wed", "Fartlek Run", "fartlek"),
                         _run("s_ride000042", "wed", "Endurance Ride", "endurance", sport="bike")))
    _sweep(client)
    after = _picks(athlete)["s_today00042"]
    assert len(client.calls) == 3
    assert after[:3] == (tempo, "job", "tempo") and after[3] != before[3]


def test_a_session_moved_out_of_the_window_keeps_its_pick(athlete):
    _seed(athlete)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _sweep(_Client(_by_title(Easy_Run="easy", Tempo_Run="tempo")))  # a lone shoe is asked for too (WP46)
    with time_machine.travel(NOW + dt.timedelta(days=9), tick=False):
        _sweep(_Client(_never))
    assert set(_picks(athlete)) == {"s_today00042", "s_plus700043"}


REFUSED = SimpleNamespace(parsed_output=None, model="claude-haiku-5-5", stop_reason="refusal", usage=None)


def _sources(athlete_id) -> dict[str, str | None]:
    """Who named each stored pick's kind (``SessionShoe.kind_source``)."""
    with use_athlete(athlete_id), open_session() as s:
        return {p.session_id: p.kind_source for p in s.execute(select(SessionShoe)).scalars()}


@pytest.mark.parametrize(("reply", "outcome"), [
    (REFUSED, "refused"),
    (SimpleNamespace(parsed_output=None, model="claude-haiku-5-5", stop_reason="max_tokens", usage=None), "truncated"),
    (SimpleNamespace(parsed_output=SimpleNamespace(kind="road_race"), model="claude-haiku-5-5",
                     stop_reason="end_turn", usage=None), "invalid"),
], ids=["refused", "truncated", "outside-the-enum"])
def test_a_bad_answer_picks_from_the_plans_workout_type_and_is_not_asked_again(athlete, reply, outcome):
    """WP46 PR 3 (science pre-review addendum 1): when the model gives no row, the kind is read from the plan's
    workout type by the fixed rule, the shoe from the table, the pick not confirmed and marked as the plan's."""
    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    client = _Client(lambda request: reply)
    _sweep(client)
    _sweep(client)
    assert len(client.calls) == 1
    assert _picks(athlete)["s_today00042"][:3] == (cushion, "job", "easy")
    assert _sources(athlete)["s_today00042"] == "plan"
    assert [(j.status, j.outcome, j.rule_row) for j in _jobs(athlete)] == [("failed", outcome, None)]


def test_a_transport_failure_is_retried_a_bounded_number_of_times_then_picks_from_the_plan(athlete):
    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    client = _Client(lambda request: ConnectionError("no route"))
    _sweep(client)
    assert _picks(athlete) == {}  # handed back for another try: no pick yet
    for _ in range(pick_job.MAX_ATTEMPTS + 1):
        _sweep(client)
    assert len(client.calls) == pick_job.MAX_ATTEMPTS
    assert _picks(athlete)["s_today00042"][:3] == (cushion, "job", "easy")
    assert _sources(athlete)["s_today00042"] == "plan"
    (job,) = _jobs(athlete)
    assert (job.status, job.outcome, job.attempts) == ("failed", "unavailable", pick_job.MAX_ATTEMPTS)


def test_a_pick_from_the_plan_is_replaced_when_the_model_answers(athlete, monkeypatch):
    """The outage ends: after the cooldown the model is asked again and its kind replaces the plan's."""
    from fastapi.testclient import TestClient

    from traen.app.server import build_app

    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    down = _Client(lambda request: ConnectionError("no route"))
    for _ in range(pick_job.MAX_ATTEMPTS):
        _sweep(down)
    assert _picks(athlete)["s_today00042"][:3] == (cushion, "job", "easy")
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with TestClient(build_app()) as web:
        shown = web.get("/api/plan/sessions/s_today00042").json()["shoe"]
    assert (shown["shoe"]["name"], shown["chosen_by"], shown["rule_line"]) == (
        "Soft pair", "job",
        "Easy run → max-cushion shoe. Kind from the plan's workout type; the session's text was not read.")

    _age_finished_jobs(athlete, hours=pick_job.RETRY_AFTER.total_seconds() / 3600 + 0.1)
    up = _Client(lambda request: "long")
    _sweep(up)
    assert len(up.calls) == 1
    assert _picks(athlete)["s_today00042"][:3] == (daily, "job", "long")
    assert _sources(athlete)["s_today00042"] == "model"
    with TestClient(build_app()) as web:
        shown = web.get("/api/plan/sessions/s_today00042").json()["shoe"]
    assert shown["rule_line"] == "Long run → daily shoe"


def test_a_test_whose_kind_came_from_the_plan_still_goes_to_the_test_rule(athlete):
    """A ``workout_type`` of ``test`` read by the fixed rule is ``test``: the last test's shoe, else no pick
    (the athlete picks). Here no earlier test is on record."""
    _seed(athlete, _week("2026-W42", _test_run("s_today00042", "wed")))
    _shoe(athlete, "Grey pair", ShoeType.DAILY), _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _sweep(_Client(lambda request: REFUSED))
    assert _picks(athlete) == {}


def test_a_test_whose_kind_came_from_the_plan_keeps_the_confirmed_last_tests_shoe(athlete):
    """The other branch: yesterday's test of the same protocol was run in a shoe the athlete confirmed, so the
    plan's ``test`` keeps that shoe, marked as the plan's kind."""
    from tests.traen.activity_fixtures import sync_listing
    from tests.traen.shoe_fixtures import _listing

    _seed(athlete, _week("2026-W42", _test_run("s_yest000042", "tue"), _test_run("s_today00042", "wed")))
    plated = _shoe(athlete, "Plated pair", ShoeType.RACE)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    sync_listing(athlete, _listing(9200000004, "2026-10-13 06:00:00", seconds=1800.0))
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_yest000042", plated)  # the athlete's shoe on the last test
    _sweep(_Client(lambda request: REFUSED))
    assert _picks(athlete)["s_today00042"][:3] == (plated, "job", "test")
    assert _sources(athlete)["s_today00042"] == "plan"


def test_a_plan_kind_with_no_shoe_of_its_order_is_picked_when_a_shoe_is_added(athlete):
    """A lone pair of spikes: the model refuses and the plan's easy run has no shoe of its order. When a shoe
    is added, the run is tried again on the plan's kind, with no call."""
    _seed(athlete, W42)
    _shoe(athlete, "Spike pair", ShoeType.TRACK_SPIKES)
    _sweep(_Client(lambda request: REFUSED))
    assert _picks(athlete) == {}
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    client = _Client(_never)
    _sweep(client)
    assert client.calls == []
    assert _picks(athlete)["s_today00042"][:3] == (cushion, "job", "easy")
    assert _sources(athlete)["s_today00042"] == "plan"


def test_a_shoe_change_keeps_a_plan_kind_marked_as_the_plans(athlete):
    from traen.shoes.store import ShoeChanges, update_shoe

    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _sweep(_Client(lambda request: REFUSED))
    with use_athlete(athlete), open_session() as s:
        update_shoe(s, cushion, ShoeChanges(retired=True))
    client = _Client(_never)
    _sweep(client)
    assert client.calls == []
    assert _picks(athlete)["s_today00042"][:3] == (daily, "job", "easy")
    assert _sources(athlete)["s_today00042"] == "plan"


def test_a_failed_re_ask_keeps_the_kind_the_model_read_for_the_same_content(athlete):
    """A job answered at an older prompt revision is asked again; if that answer fails, the pick the model made
    for the same content stays: the plan's workout type never replaces the model's reading."""
    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _shoe(athlete, "Fast pair", ShoeType.TEMPO)
    _sweep(_Client(lambda request: "tempo"))
    before = _picks(athlete)["s_today00042"]
    _age_revision(athlete, None)
    client = _Client(lambda request: REFUSED)
    _sweep(client)
    assert len(client.calls) == 1
    assert _picks(athlete)["s_today00042"] == before
    assert _sources(athlete)["s_today00042"] == "model"


def test_a_kind_the_model_and_the_plan_disagree_on_is_logged_in_structure_only(athlete):
    import structlog

    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    with structlog.testing.capture_logs() as logs:
        _sweep(_Client(lambda request: "long"))  # the plan files it easy
    (event,) = [e for e in logs if e["event"] == "shoe pick kind differs from the plan"]
    assert {k: event[k] for k in ("model_kind", "plan_kind", "workout_type")} == {
        "model_kind": "long", "plan_kind": "easy", "workout_type": "easy"}
    assert set(event) <= {"event", "log_level", "job_id", "session_id", "model_kind", "plan_kind",
                          "workout_type"}
    assert "Easy Run" not in json.dumps(event)


# ── a changed prompt asks again (PROMPT_REVISION) ────────────────────────────


def _age_revision(athlete_id, revision: int | None) -> None:
    """Every settled job as if answered at ``revision`` (None: before the column existed)."""
    from sqlalchemy import update

    with use_athlete(athlete_id), open_session() as s:
        s.execute(update(ShoePickJob).values(prompt_revision=revision))


@pytest.mark.parametrize("revision", [None, "older"], ids=["before-the-column", "an-older-revision"])
def test_a_job_answered_at_an_older_prompt_revision_is_asked_again(athlete, revision):
    from traen.llm.shoe_pick import PROMPT_REVISION

    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _sweep(_Client(lambda request: "easy"))
    (job,) = _jobs(athlete)
    assert job.prompt_revision == PROMPT_REVISION
    _age_revision(athlete, None if revision is None else PROMPT_REVISION - 1)
    client = _Client(lambda request: "long")
    _sweep(client)
    _sweep(client)
    assert len(client.calls) == 1
    assert _picks(athlete)["s_today00042"][:3] == (daily, "job", "long")
    (job,) = _jobs(athlete)  # the same row, asked again
    assert (job.status, job.outcome, job.rule_row, job.prompt_revision) == ("done", "picked", "long",
                                                                             PROMPT_REVISION)


def test_a_job_at_the_current_prompt_revision_is_not_asked_again(athlete):
    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _sweep(_Client(lambda request: "easy"))
    client = _Client(_never)
    _sweep(client)
    assert client.calls == []


def test_a_changed_prompt_never_re_asks_a_done_run_or_the_athletes_or_a_confirmed_pick(athlete):
    from tests.traen.activity_fixtures import sync_listing
    from tests.traen.shoe_fixtures import _listing

    _seed(athlete, W42_FOUR)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _sweep(_Client(lambda request: "easy"))
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_thu0000042", cushion)  # confirmed
        set_session_shoe(s, "s_fri0000042", daily)  # the athlete's own
        set_session_shoe(s, "s_sat0000042", None)  # the athlete's "none"
    sync_listing(athlete, _listing(9200000002, "2026-10-14 06:00:00", seconds=2700.0))  # today's run is done
    _age_revision(athlete, None)
    client = _Client(_never)
    _sweep(client)
    assert client.calls == []


def test_the_re_pick_at_a_shoe_write_queues_no_re_ask(athlete):
    from traen.shoes.pick_job import enqueue

    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _sweep(_Client(lambda request: "easy"))
    _age_revision(athlete, None)
    with use_athlete(athlete), open_session() as s:
        assert enqueue(s, repick_only=True).queued == 0
    (job,) = _jobs(athlete)
    assert job.status == "done"


def test_a_new_prompt_and_new_rules_at_one_deploy_re_make_the_pick_and_ask_again(athlete, monkeypatch):
    """Both versions rise at the deploy: the old pick is re-made from its stored kind with no call (so the run
    shows a shoe at once), and the job is queued again; the answer then replaces the pick."""
    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _old_rules_sweep(athlete, monkeypatch, shoe=daily)
    _age_revision(athlete, None)
    registry = ShoePickRegistry(client=_Client(lambda request: "easy"))
    with use_athlete(athlete), open_session() as s:
        report = pick_job.enqueue(s)
    assert (report.repicked, report.queued) == (1, 1)
    assert _session_pick(athlete, "s_today00042") == (cushion, "job", "easy")
    anyio.run(registry.work_all)
    (job,) = _jobs(athlete)
    assert (job.status, job.outcome) == ("done", "picked")
    assert _session_pick(athlete, "s_today00042") == (cushion, "job", "easy")


def test_a_test_with_no_earlier_test_shoe_gets_no_pick(athlete):
    _seed(athlete, _week("2026-W42", _test_run("s_today00042", "wed")))
    _shoe(athlete, "Grey pair", ShoeType.DAILY), _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _sweep(_Client(_never))
    assert _picks(athlete) == {}
    assert _jobs(athlete) == []  # a test is never queued: no model answer is waited for (round 1 ruling)


def test_a_session_filed_as_a_test_takes_the_test_kind_with_no_model_call(athlete):
    """R7 in code (the science post-review of #810): a ``workout_type`` of ``test`` is ``test``, and nothing
    else is; the model is not asked. Yesterday's test of the same protocol was run in a confirmed shoe."""
    from tests.traen.activity_fixtures import sync_listing
    from tests.traen.shoe_fixtures import _listing

    _seed(athlete, _week("2026-W42", _test_run("s_yest000042", "tue"), _test_run("s_today00042", "wed")))
    plated = _shoe(athlete, "Plated pair", ShoeType.RACE)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    sync_listing(athlete, _listing(9200000005, "2026-10-13 06:00:00", seconds=1800.0))
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_yest000042", plated)
    client = _Client(_never)
    _sweep(client)
    assert client.calls == []
    assert _picks(athlete)["s_today00042"][:3] == (plated, "job", "test")
    assert _jobs(athlete) == []  # picked in the sweep itself: no job, no call


def test_a_test_picks_line_on_the_session_page_is_the_test_line(athlete, monkeypatch):
    """The science reviewer, round 1: a test pick carries no "Kind from the plan's workout type" sentence."""
    from fastapi.testclient import TestClient

    from tests.traen.activity_fixtures import sync_listing
    from tests.traen.shoe_fixtures import _listing
    from traen.app.server import build_app
    from traen.shoes.rules import RULE_LINES, RuleRow

    _seed(athlete, _week("2026-W42", _test_run("s_yest000042", "tue"), _test_run("s_today00042", "wed")))
    plated = _shoe(athlete, "Plated pair", ShoeType.RACE)
    sync_listing(athlete, _listing(9200000006, "2026-10-13 06:00:00", seconds=1800.0))
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_yest000042", plated)
    _sweep(_Client(_never))
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with TestClient(build_app()) as web:
        shown = web.get("/api/plan/sessions/s_today00042").json()["shoe"]
    assert (shown["shoe"]["name"], shown["rule_line"]) == ("Plated pair", RULE_LINES[RuleRow.TEST])


def test_a_test_with_no_shoe_writes_nothing_on_later_sweeps(athlete):
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    _seed(athlete, _week("2026-W42", _test_run("s_today00042", "wed")))
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _sweep(_Client(_never))
    written: list[str] = []

    def _count(conn, cursor, statement, parameters, context, executemany):
        verb = statement.lstrip().split(None, 1)[0].upper()
        if verb in ("INSERT", "UPDATE", "DELETE") and cursor.rowcount and cursor.rowcount > 0:
            written.append(statement.split("\n", 1)[0])

    event.listen(Engine, "after_cursor_execute", _count)
    try:
        _sweep(_Client(_never))
    finally:
        event.remove(Engine, "after_cursor_execute", _count)
    assert written == [] and _picks(athlete) == {} and _jobs(athlete) == []


def test_a_model_answer_of_test_for_a_session_not_filed_as_a_test_is_invalid_and_falls_back(athlete):
    """The other direction of R7: words alone never make a test. The answer is invalid and the kind comes from
    the plan's workout type, as for any answer that names no kind."""
    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _sweep(_Client(lambda request: "test"))
    assert _picks(athlete)["s_today00042"][:3] == (cushion, "job", "easy")
    assert _sources(athlete)["s_today00042"] == "plan"
    assert [(j.status, j.outcome, j.rule_row) for j in _jobs(athlete)] == [("failed", "invalid", None)]


def test_a_tempo_run_with_no_tempo_shoe_gets_the_daily_shoe_as_a_stand_in(athlete):
    """WP46 (the hole found after WP45's deploy): tempo → daily is the next step of the order."""
    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _sweep(_Client(lambda request: "tempo"))
    assert _picks(athlete)["s_today00042"][:3] == (daily, "job", "tempo")


def test_a_kind_with_no_shoe_of_its_order_gets_no_pick(athlete):
    """Only track spikes, and an easy run: spikes are for the track row only, so nothing is picked or guessed."""
    _seed(athlete, W42)
    _shoe(athlete, "Spike pair", ShoeType.TRACK_SPIKES)
    _sweep(_Client(lambda request: "easy"))
    assert _picks(athlete) == {}
    assert [(j.status, j.outcome, j.rule_row) for j in _jobs(athlete)] == [("done", "no_shoe", "easy")]


def test_each_call_is_in_the_ledger_under_the_athletes_login(athlete):
    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY), _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _sweep(_Client(lambda request: "easy"))
    with use_athlete(athlete), open_session() as s:
        rows = list(s.execute(select(LLMCostEvent.consumer, LLMCostEvent.model, LLMCostEvent.cost_source)).all())
    assert rows == [("shoe:pick", "claude-haiku-5-5", "computed")]


def _age_finished_jobs(athlete_id, hours: float) -> None:
    """Move every settled job's ``finished_at`` back, as the database clock would after ``hours``."""
    from sqlalchemy import text

    with use_athlete(athlete_id), open_session() as s:
        s.execute(text("UPDATE shoe_pick_jobs SET finished_at = finished_at - make_interval(secs => :s)"),
                  {"s": hours * 3600})


def test_a_provider_outage_is_retried_after_a_cooldown(athlete):
    """A job that never reached the model is not given up for good: after ``RETRY_AFTER`` the sweep queues it
    again (an outage, or a key fixed after a deploy, must not strip the window of picks until the plan changes)."""
    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    down = _Client(lambda request: ConnectionError("no route"))
    for _ in range(pick_job.MAX_ATTEMPTS):
        _sweep(down)
    up = _Client(lambda request: "easy")
    _sweep(up)
    assert up.calls == []  # still cooling down
    _age_finished_jobs(athlete, hours=pick_job.RETRY_AFTER.total_seconds() / 3600 + 0.1)
    _sweep(up)
    assert len(up.calls) == 1
    assert _picks(athlete)["s_today00042"][:3] == (cushion, "job", "easy")


def test_a_refused_answer_is_not_retried_after_the_cooldown(athlete):
    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY), _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    refuse = _Client(lambda request: SimpleNamespace(parsed_output=None, model="claude-haiku-5-5",
                                                     stop_reason="refusal", usage=None))
    _sweep(refuse)
    _age_finished_jobs(athlete, hours=48)
    _sweep(refuse)
    assert len(refuse.calls) == 1


# ── the sweeper's own lifecycle (the setting on, a short interval) ───────────


def _wait(predicate, what: str, timeout: float = 20.0):
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


def test_the_sweeper_picks_at_start_up_and_stops(athlete, monkeypatch):
    monkeypatch.setenv("SHOE_PICK_SWEEP", "true")
    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    registry = ShoePickRegistry(client=_Client(lambda request: "easy"), interval_s=0.05)

    async def scenario():
        registry.start_sweeper()
        await anyio.to_thread.run_sync(lambda: _wait(lambda: "s_today00042" in _picks(athlete), "a pick"))
        await registry.shutdown()

    anyio.run(scenario)
    assert _picks(athlete)["s_today00042"][:3] == (cushion, "job", "easy")


def test_the_sweeper_is_off_when_the_setting_is(athlete, monkeypatch):
    monkeypatch.setenv("SHOE_PICK_SWEEP", "false")
    registry = ShoePickRegistry(client=_Client(_never), interval_s=0.05)

    async def scenario():
        registry.start_sweeper()
        assert registry._sweeper is None
        await registry.shutdown()

    anyio.run(scenario)


def test_shutdown_during_a_call_hands_the_job_back(athlete, monkeypatch):
    import asyncio

    monkeypatch.setenv("SHOE_PICK_SWEEP", "true")
    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY), _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)

    class _Hangs:
        def __init__(self):
            self.messages = SimpleNamespace(parse=self._parse)
            self.entered = False

        async def _parse(self, **kwargs):
            self.entered = True
            await asyncio.Event().wait()  # a call that never answers

    client = _Hangs()
    registry = ShoePickRegistry(client=client, interval_s=60.0)

    async def scenario():
        registry.start_sweeper()
        while not client.entered:
            await asyncio.sleep(0.02)
        await registry.shutdown()

    anyio.run(scenario)
    (job,) = _jobs(athlete)
    assert (job.status, job.attempts, job.heartbeat_at) == ("queued", 1, None)
    assert _picks(athlete) == {}


def test_shutdown_while_a_claim_is_in_flight_hands_the_job_back(athlete, monkeypatch):
    """A shutdown that lands while the claim's thread call runs must not abandon it: the claim
    still lands, and the row is handed back as ``queued`` instead of left ``running`` until
    ``STALE_S`` passes (the interrupt goes through a cancel scope, as the swim-parse jobs' does)."""
    import threading

    monkeypatch.setenv("SHOE_PICK_SWEEP", "true")
    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY), _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    real_claim = pick_job.claim
    in_claim, let_go, claimed = threading.Event(), threading.Event(), threading.Event()

    def slow_claim(db, job_id):
        in_claim.set()
        let_go.wait(10)
        try:
            return real_claim(db, job_id)
        finally:
            claimed.set()

    monkeypatch.setattr(pick_job, "claim", slow_claim)
    registry = ShoePickRegistry(client=_Client(_never), interval_s=60.0)

    async def scenario():
        registry.start_sweeper()
        await anyio.to_thread.run_sync(lambda: in_claim.wait(10))
        threading.Timer(0.3, let_go.set).start()  # the claim answers only after the shutdown began
        await registry.shutdown()

    anyio.run(scenario)
    assert claimed.wait(15), "the claim never ran"
    (job,) = _jobs(athlete)
    assert (job.status, job.attempts, job.heartbeat_at) == ("queued", 1, None)
    assert _picks(athlete) == {}


# ── a job pick applies only to the content it was made from (follow-up 1) ────


def test_a_job_pick_made_from_other_content_is_not_applied(athlete):
    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _sweep(_Client(lambda request: "easy"))
    assert _session_pick(athlete, "s_today00042") == (cushion, "job", "easy")
    _repurpose(athlete, "s_today00042", "now a different session")
    # The model is not reached on this first try (the job is handed back): nothing has been read yet.
    _sweep(_Client(lambda request: ConnectionError("no route")))
    assert _session_pick(athlete, "s_today00042") is None  # no pick until the job picks again
    assert _picks(athlete)["s_today00042"][:3] == (cushion, "job", "easy")  # the row is kept


def test_the_athletes_own_pick_survives_a_content_change(athlete):
    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_today00042", daily)
    _repurpose(athlete, "s_today00042", "now a different session")
    assert _session_pick(athlete, "s_today00042") == (daily, "athlete", None)


def _run_on_yesterday(athlete_id, cushion) -> str:
    """Yesterday's planned easy run, picked by the job from its current content, and a recording matched to it."""
    from tests.traen.activity_fixtures import sync_listing
    from tests.traen.shoe_fixtures import _listing
    from traen.db.coach_models import PlanSession
    from traen.shoes.pick_job import store_job_pick
    from traen.shoes.rules import RuleRow

    with use_athlete(athlete_id), open_session() as s:
        row = s.execute(select(PlanSession).where(PlanSession.id == "s_yest000042")).scalar_one()
        store_job_pick(s, row.id, cushion, RuleRow.EASY, session_content_hash(row), shoes_hash="x")
    return sync_listing(athlete_id, _listing(9200000001, "2026-10-13 06:00:00", seconds=2700.0))


def test_a_run_matched_to_an_unchanged_session_keeps_its_job_picked_shoe(athlete):
    from traen.shoes.store import ShoeSource, run_shoes

    _seed(athlete, W42)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    key = _run_on_yesterday(athlete, cushion)
    with use_athlete(athlete), open_session() as s:
        runs = {run.activity_key: (run.shoe_id, run.source) for run in run_shoes(s)}
    assert runs[key] == (cushion, ShoeSource.SESSION_JOB)


def test_a_run_matched_to_a_changed_session_does_not_take_the_stale_pick(athlete):
    from traen.shoes.store import run_shoes

    _seed(athlete, W42)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    key = _run_on_yesterday(athlete, cushion)
    _repurpose(athlete, "s_yest000042", "now a different session")
    with use_athlete(athlete), open_session() as s:
        runs = {run.activity_key: (run.shoe_id, run.source) for run in run_shoes(s)}
    assert runs[key] == (None, None)


# ── a change of the athlete's shoes re-picks without a call (follow-up 2) ────


def test_retiring_the_picked_shoe_moves_the_session_to_the_fallback_with_no_call(athlete):
    from traen.shoes.store import ShoeChanges, update_shoe

    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _shoe(athlete, "Fast pair", ShoeType.TEMPO)
    _sweep(_Client(lambda request: "easy"))
    assert _picks(athlete)["s_today00042"][:3] == (cushion, "job", "easy")
    with use_athlete(athlete), open_session() as s:
        update_shoe(s, cushion, ShoeChanges(retired=True))
    client = _Client(_never)
    _sweep(client)
    assert client.calls == []
    assert _picks(athlete)["s_today00042"][:3] == (daily, "job", "easy")


def test_adding_a_shoe_of_the_target_type_moves_the_session_to_it_with_no_call(athlete):
    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _shoe(athlete, "Fast pair", ShoeType.TEMPO)
    _sweep(_Client(lambda request: "easy"))
    assert _picks(athlete)["s_today00042"][:3] == (daily, "job", "easy")  # max-cushion → daily
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    client = _Client(_never)
    _sweep(client)
    assert client.calls == []
    assert _picks(athlete)["s_today00042"][:3] == (cushion, "job", "easy")


def test_a_change_of_shoes_leaves_an_athlete_chosen_session_alone(athlete):
    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _shoe(athlete, "Fast pair", ShoeType.TEMPO)
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_today00042", daily)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    client = _Client(_never)
    _sweep(client)
    assert client.calls == []
    assert _picks(athlete)["s_today00042"][:3] == (daily, "athlete", None)


# ── the post-review (sport science): a lone shoe, a done run ─────────────────


def test_a_lone_race_shoe_gets_an_easy_run_as_a_stand_in(athlete, monkeypatch):
    """WP46 reverses WP45 here (the owner's decision, science pre-review 3): the race shoe is last in the easy
    order, and the line says it stands in."""
    from fastapi.testclient import TestClient

    from traen.app.server import build_app

    _seed(athlete, W42)
    plated = _shoe(athlete, "Plated pair", ShoeType.RACE)
    client = _Client(lambda request: "easy")
    _sweep(client)
    assert len(client.calls) == 1  # the model names the row
    assert _picks(athlete)["s_today00042"][:3] == (plated, "job", "easy")
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with TestClient(build_app()) as web:
        shown = web.get("/api/plan/sessions/s_today00042").json()["shoe"]
    assert (shown["shoe"]["name"], shown["chosen_by"], shown["rule_line"]) == (
        "Plated pair", "job", "Easy run → max-cushion shoe; you have none, so: race shoe (stand-in)")


def test_a_lone_daily_shoe_is_asked_for_and_no_only_shoe_row_is_written(athlete):
    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    client = _Client(lambda request: "easy")
    _sweep(client)
    assert len(client.calls) == 1
    assert _picks(athlete)["s_today00042"][:3] == (daily, "job", "easy")


def _store_only_shoe(athlete_id, shoe_id, *, shoes_hash: str | None = None) -> None:
    """A pick as WP45 stored it for a lone shoe: the ``only_shoe`` marker, no job, no call."""
    from traen.db.coach_models import PlanSession
    from traen.shoes.pick_job import store_job_pick
    from traen.shoes.rules import RuleRow
    from traen.shoes.store import shoes_fingerprint

    with use_athlete(athlete_id), open_session() as s:
        row = s.execute(select(PlanSession).where(PlanSession.id == "s_today00042")).scalar_one()
        store_job_pick(s, row.id, shoe_id, RuleRow.ONLY_SHOE, session_content_hash(row),
                       shoes_hash=shoes_hash if shoes_hash is not None else shoes_fingerprint(s))


def test_a_stored_only_shoe_pick_is_still_shown_and_read(athlete, monkeypatch):
    """Stored values are add-only: a pick WP45 stored as ``only_shoe`` is shown with its line and counts for a
    run, with no error, while it is current."""
    from fastapi.testclient import TestClient

    from traen.app.server import build_app
    from traen.shoes.store import ShoeSource, run_shoes

    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _store_only_shoe(athlete, daily)
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with TestClient(build_app()) as web:
        shown = web.get("/api/plan/sessions/s_today00042").json()["shoe"]
    assert (shown["shoe"]["name"], shown["chosen_by"], shown["rule_line"]) == (
        "Grey pair", "job", "Your only active shoe")
    key = _run_today(athlete)
    with use_athlete(athlete), open_session() as s:
        run = next(r for r in run_shoes(s) if r.activity_key == key)
    assert (run.shoe_id, run.source) == (daily, ShoeSource.SESSION_JOB)


def test_a_stale_only_shoe_pick_whose_content_was_asked_about_is_remade_from_the_named_kind(athlete):
    """The kind the model already named for this content is not asked for again: the pick is re-made from it."""
    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _sweep(_Client(lambda request: "easy"))
    _store_only_shoe(athlete, cushion, shoes_hash="made-under-wp45")
    client = _Client(_never)
    _sweep(client)
    assert client.calls == []
    assert _picks(athlete)["s_today00042"][:3] == (cushion, "job", "easy")


def test_a_stale_only_shoe_pick_whose_content_was_refused_stays_hidden(athlete):
    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _sweep(_Client(lambda request: SimpleNamespace(parsed_output=None, model="claude-haiku-5-5",
                                                   stop_reason="refusal", usage=None)))
    _store_only_shoe(athlete, daily, shoes_hash="made-under-wp45")
    client = _Client(_never)
    _sweep(client)
    assert client.calls == []
    assert _session_pick(athlete, "s_today00042") is None
    assert _picks(athlete)["s_today00042"][:3] == (daily, "job", "only_shoe")  # kept, never deleted


def test_a_stale_only_shoe_pick_is_remade_by_asking_the_model(athlete):
    """After the deploy the fingerprint differs (the rules version), and an ``only_shoe`` pick names no kind:
    the model is asked, and the pick is re-made from the kind it reads."""
    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _store_only_shoe(athlete, daily, shoes_hash="made-under-wp45")
    client = _Client(lambda request: "long")
    _sweep(client)
    assert len(client.calls) == 1
    assert _picks(athlete)["s_today00042"][:3] == (daily, "job", "long")


def _run_shoe(athlete_id, key: str):
    from traen.shoes.store import run_shoes

    with use_athlete(athlete_id), open_session() as s:
        return {run.activity_key: run.shoe_id for run in run_shoes(s)}[key]


def test_a_done_run_keeps_its_shoe_when_a_shoe_is_added(athlete):
    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _shoe(athlete, "Fast pair", ShoeType.TEMPO)
    _sweep(_Client(lambda request: "easy"))  # max-cushion → daily
    key = _run_today(athlete)
    assert _run_shoe(athlete, key) == daily
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)  # would win the re-pick
    client = _Client(_never)
    _sweep(client)
    assert client.calls == []
    assert _picks(athlete)["s_today00042"][:3] == (daily, "job", "easy")
    assert _run_shoe(athlete, key) == daily


def test_a_first_pick_never_lands_on_a_run_already_done(athlete):
    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY), _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    registry = ShoePickRegistry(client=_Client(lambda request: "easy"))
    anyio.run(registry.enqueue_all)  # queued before the run
    key = _run_today(athlete)
    anyio.run(registry.work_all)  # the pick would land after the run
    assert _picks(athlete) == {}
    assert _run_shoe(athlete, key) is None
    client = _Client(_never)
    _sweep(client)  # and a later sweep does not queue it again
    assert client.calls == [] and _picks(athlete) == {}


def test_a_run_done_before_the_shoes_change_keeps_its_job_picked_shoe_in_the_distance(athlete):
    """The science reviewer's pin: a run's kilometres stay on the shoe the job picked for its session when the
    athlete's shoes change afterwards (here a shoe is added: not a retirement, which stops a session's shoe on
    purpose). The distance reader checks the session's content, never the shoes hash (``store._applies``)."""
    from traen.shoes.store import ShoeSource, run_shoes, shoe_totals

    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _sweep(_Client(lambda request: "easy"))
    key = _run_today(athlete)  # done: matched, with its recorded distance
    before = _picks(athlete)["s_today00042"]
    assert before[:3] == (cushion, "job", "easy")

    _shoe(athlete, "Fast pair", ShoeType.TEMPO)  # the shoes change: the fingerprint differs
    client = _Client(_never)
    _sweep(client)

    assert client.calls == []
    assert _picks(athlete)["s_today00042"] == before  # nothing new stored for the done session
    with use_athlete(athlete), open_session() as s:
        run = next(r for r in run_shoes(s) if r.activity_key == key)
        totals = shoe_totals(s)
    assert (run.shoe_id, run.source) == (cushion, ShoeSource.SESSION_JOB)  # from the session, not confirmed
    assert run.distance_km and totals.shoes[cushion].km == pytest.approx(run.distance_km)
    assert totals.shoes[cushion].runs == 1


# ── end to end: the sweep, the session page, a change, the sweep again ───────


def test_the_session_page_shows_the_jobs_pick_hides_it_once_stale_and_shows_the_new_one(athlete, monkeypatch):
    """The proof production cannot give (no shoes exist there): the sweep picks, the session page carries the
    job's pick ("not confirmed" on screen: ``chosen_by`` is ``job``); the session's content changes and the page
    carries no pick; the next sweep picks again and the page carries it."""
    from fastapi.testclient import TestClient

    from traen.app.server import build_app

    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)

    with TestClient(build_app()) as web:
        def shoe() -> dict:
            response = web.get("/api/plan/sessions/s_today00042")
            assert response.status_code == 200, response.text
            return response.json()["shoe"]

        assert shoe()["shoe"] is None  # nothing picked yet
        _sweep(_Client(lambda request: "easy"))
        picked = shoe()
        assert (picked["shoe"]["name"], picked["chosen_by"]) == ("Soft pair", "job")
        assert picked["rule_line"] == "Easy run → max-cushion shoe"

        _repurpose(athlete, "s_today00042", "now a different session")
        stale = shoe()
        assert (stale["shoe"], stale["chosen_by"], stale["rule_line"]) == (None, None, None)

        _sweep(_Client(lambda request: "easy"))
        again = shoe()
        assert (again["shoe"]["name"], again["chosen_by"]) == ("Soft pair", "job")


def test_a_running_job_whose_worker_died_is_adopted(athlete):
    from sqlalchemy import text

    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    anyio.run(ShoePickRegistry(client=_Client(_never)).enqueue_all)
    with use_athlete(athlete), open_session() as s:  # a worker claimed it, then its process died
        s.execute(text("UPDATE shoe_pick_jobs SET status = 'running', attempts = 1, "
                       "heartbeat_at = now() - make_interval(secs => :s)"), {"s": pick_job.STALE_S + 60})
    _sweep(_Client(lambda request: "easy"))
    (job,) = _jobs(athlete)
    assert (job.status, job.outcome, job.attempts) == ("done", "picked", 2)
    assert _picks(athlete)["s_today00042"][0] == cushion


@pytest.mark.parametrize("answer", ["easy", "long", "test", "unreachable"])
def test_a_worker_whose_job_another_adopted_lands_nothing(athlete, answer):
    """A worker that was only slow, whose job another process adopted as stale (attempt 2), used to store
    its pick and settle the adopter's row (the model's kind, or the plan's after an invalid answer), or
    hand the row back to the queue under it: every write after the claim matched ``running`` alone. They
    are bound to the claim's token now (``job_queue``), and a pick is stored under the row's lock. Its
    log says so, and logs no pick (it logged "shoe picked" with no outcome, and a kind that differs from
    the plan's, ``long``, as if it had landed)."""
    import structlog
    from sqlalchemy import text

    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    anyio.run(ShoePickRegistry(client=_Client(_never)).enqueue_all)
    (job,) = _jobs(athlete)

    def _adopted_while_asking(request):
        with use_athlete(athlete), open_session() as s:  # another process adopts the job as stale
            s.execute(text("UPDATE shoe_pick_jobs SET heartbeat_at = now() - make_interval(secs => :s)"),
                      {"s": pick_job.STALE_S + 60})
            assert pick_job.claim(s, job.id).attempt == 2
        return ConnectionError("no route") if answer == "unreachable" else answer

    with structlog.testing.capture_logs() as logs:
        anyio.run(ShoePickRegistry(client=_Client(_adopted_while_asking)).work_all)
    (after,) = _jobs(athlete)
    assert (after.status, after.attempts, after.outcome) == ("running", 2, None)
    assert _picks(athlete) == {}
    events = [e["event"] for e in logs]
    assert not [e for e in events if e.startswith("shoe picked") or e == "shoe pick kind differs from the plan"]
    landed = answer in ("easy", "long")  # the answers that reach the store; the others settle or hand back
    assert events.count("shoe pick job adopted elsewhere") == (1 if landed else 0), events


def test_a_worker_stalled_while_its_job_was_settled_and_queued_again_lands_nothing(athlete):
    """While a worker asks the model, another process adopts its job as stale (attempt 2), settles it unreached,
    and the sweep queues it again after its rest with ``attempts`` back to 0, then claims it: attempt 1 again,
    the stalled worker's number. Bound to the attempt, the stalled worker stored its pick and settled the row
    under the new claim; bound to the claim's token (``job_queue``), which no claim hands out twice, it lands
    nothing."""
    from sqlalchemy import text

    _seed(athlete, W42)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    anyio.run(ShoePickRegistry(client=_Client(_never)).enqueue_all)
    (job,) = _jobs(athlete)

    def _stalled_while_asking(request):
        with use_athlete(athlete), open_session() as s:
            s.execute(text("UPDATE shoe_pick_jobs SET heartbeat_at = now() - make_interval(secs => :s)"),
                      {"s": pick_job.STALE_S + 60})
            adopted = pick_job.claim(s, job.id)
            assert pick_job.finish(s, job.id, adopted.token, status=pick_job.FAILED, outcome=pick_job.UNAVAILABLE)
            s.execute(text("UPDATE shoe_pick_jobs SET finished_at = now() - interval '2 hours'"))
        with use_athlete(athlete), open_session() as s:
            assert pick_job.enqueue(s).queued == 1
        with use_athlete(athlete), open_session() as s:
            assert pick_job.claim(s, job.id) == (3, 1)  # the third claim, the first attempt since queued again
        return "easy"

    anyio.run(ShoePickRegistry(client=_Client(_stalled_while_asking)).work_all)
    (after,) = _jobs(athlete)
    assert (after.status, after.attempts, after.claim_token, after.outcome) == ("running", 1, 3, None)
    assert _picks(athlete) == {}


# ── a run that got no shoe is picked when a shoe is added (WP45 fix) ─────────


def _no_shoe_start(athlete_id, registry: ShoePickRegistry | None = None) -> None:
    """A lone pair of track spikes: today's easy run gets a ``no_shoe`` job (spikes stand in on the track row
    only). ``registry`` is the process sweeping, when a test needs its later sweeps to be the same process's."""
    _seed(athlete_id, W42)
    _shoe(athlete_id, "Spike pair", ShoeType.TRACK_SPIKES)
    anyio.run((registry or ShoePickRegistry(client=_Client(lambda request: "easy"))).sweep_once)
    assert _picks(athlete_id) == {}
    assert [(j.outcome, j.rule_row) for j in _jobs(athlete_id)] == [("no_shoe", "easy")]


def _data_version(athlete_id) -> int:
    from traen.db.page_cache_models import AthleteDataVersion

    with open_session() as s:
        row = s.get(AthleteDataVersion, athlete_id)
        return 0 if row is None else row.version


def test_a_no_shoe_run_is_picked_with_no_call_when_a_shoe_of_its_chain_is_added(athlete, monkeypatch):
    from fastapi.testclient import TestClient

    from traen.app.server import build_app

    _no_shoe_start(athlete)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    client = _Client(_never)
    _sweep(client)
    assert client.calls == []
    assert _picks(athlete)["s_today00042"][:3] == (cushion, "job", "easy")
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with TestClient(build_app()) as web:
        shown = web.get("/api/plan/sessions/s_today00042").json()["shoe"]
    assert (shown["shoe"]["name"], shown["chosen_by"], shown["rule_line"]) == (
        "Soft pair", "job", "Easy run → max-cushion shoe")  # "not confirmed" on screen


def test_a_no_shoe_run_stays_without_a_shoe_when_the_added_shoe_is_in_no_chain_of_its_row(athlete):
    _no_shoe_start(athlete)
    _shoe(athlete, "Spare spikes", ShoeType.TRACK_SPIKES)  # easy: spikes are in no step of its order
    client = _Client(_never)
    _sweep(client)
    assert client.calls == [] and _picks(athlete) == {}


def test_a_run_the_athlete_set_to_no_shoe_stays_without_one_after_a_shoe_is_added(athlete, monkeypatch):
    """The science reviewer's pin: the athlete's "no shoe" (the screen's control clears the pick: a row with
    ``chosen_by="athlete"`` and no shoe) is the athlete's word, and a shoe added later never overrides it."""
    from fastapi.testclient import TestClient

    from traen.app.server import build_app

    _no_shoe_start(athlete)
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_today00042", None)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    client = _Client(_never)
    _sweep(client)
    assert client.calls == []
    assert _picks(athlete)["s_today00042"][:3] == (None, "athlete", None)
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with TestClient(build_app()) as web:
        shown = web.get("/api/plan/sessions/s_today00042").json()["shoe"]
    assert shown["shoe"] is None  # the screen shows it as a run with no pick (#799)


def test_a_no_shoe_run_the_athlete_then_picks_by_hand_is_left_alone(athlete):
    _no_shoe_start(athlete)
    with use_athlete(athlete), open_session() as s:
        spikes = s.execute(select(Shoe.id)).scalar_one()  # the spikes, the athlete's only shoe so far
        set_session_shoe(s, "s_today00042", spikes)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    client = _Client(_never)
    _sweep(client)
    assert client.calls == []
    assert _picks(athlete)["s_today00042"][:3] == (spikes, "athlete", None)


def test_a_no_shoe_run_done_before_the_shoe_is_added_is_never_picked(athlete):
    _no_shoe_start(athlete)
    key = _run_today(athlete)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    client = _Client(_never)
    _sweep(client)
    assert client.calls == [] and _picks(athlete) == {}
    assert _run_shoe(athlete, key) is None


def test_a_sweep_with_nothing_changed_writes_nothing(athlete):
    """After the no-shoe run is picked, two more sweeps: the second (and the one before it) writes no row and
    moves no data version, whatever it reads."""
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    _no_shoe_start(athlete)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _sweep(_Client(_never))  # the pick lands
    _sweep(_Client(_never))
    written: list[str] = []

    def _count(conn, cursor, statement, parameters, context, executemany):
        verb = statement.lstrip().split(None, 1)[0].upper()
        if verb in ("INSERT", "UPDATE", "DELETE") and cursor.rowcount and cursor.rowcount > 0:
            written.append(statement.split("\n", 1)[0])

    version = _data_version(athlete)
    event.listen(Engine, "after_cursor_execute", _count)
    try:
        _sweep(_Client(_never))
    finally:
        event.remove(Engine, "after_cursor_execute", _count)
    assert written == [] and _data_version(athlete) == version


def test_a_no_shoe_run_with_no_change_of_shoes_is_not_evaluated_again(athlete, monkeypatch):
    """The cost bound: with no change to the athlete's shoes since the job, a later sweep of the same process
    does not read the candidates (which sum every run's distance)."""
    registry = ShoePickRegistry(client=_Client(lambda request: "easy"))
    _no_shoe_start(athlete, registry)
    calls: list[int] = []
    real = pick_job.active_candidates
    monkeypatch.setattr(pick_job, "active_candidates", lambda db: calls.append(1) or real(db))
    anyio.run(registry.sweep_once)
    anyio.run(registry.sweep_once)
    assert calls == []


# ── WP46: the rules version, the retry at start-up, the stale-hash fix ───────


def _counting_candidates(monkeypatch) -> list[int]:
    calls: list[int] = []
    real = pick_job.active_candidates
    monkeypatch.setattr(pick_job, "active_candidates", lambda db: calls.append(1) or real(db))
    return calls


def test_the_first_sweep_after_a_start_retries_a_no_shoe_run_with_no_call(athlete, monkeypatch):
    """A run that got no shoe under the old rules (here a lone race shoe and an easy run, WP45's hole) is tried
    again by the first sweep of a new process (a deploy is the only way the rules change), with no call, and a
    later sweep of the same process does not read the candidates again."""
    _seed(athlete, W42)
    plated = _shoe(athlete, "Plated pair", ShoeType.RACE)
    old = ShoePickRegistry(client=_Client(lambda request: "easy"))
    with monkeypatch.context() as m:  # the old rules: an easy run had no shoe in a lone race shoe
        m.setattr(pick_job, "shoe_for_kind", lambda row, shoes, pins, **kw: None)
        anyio.run(old.sweep_once)
    assert _picks(athlete) == {}
    anyio.run(old.sweep_once)  # the same process: its shoes did not change, so no retry
    assert _picks(athlete) == {}

    calls = _counting_candidates(monkeypatch)
    started = ShoePickRegistry(client=_Client(_never))
    anyio.run(started.sweep_once)
    assert _picks(athlete)["s_today00042"][:3] == (plated, "job", "easy")
    assert calls == [1]
    anyio.run(started.sweep_once)
    assert calls == [1]
    (job,) = _jobs(athlete)
    assert (job.outcome, job.rule_row) == ("no_shoe", "easy")  # the record of the call is kept


def test_the_retry_at_start_up_that_finds_nothing_writes_nothing_and_is_not_repeated(athlete, monkeypatch):
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    _no_shoe_start(athlete)  # a lone pair of spikes: still nothing for an easy run
    calls = _counting_candidates(monkeypatch)
    written: list[str] = []

    def _count(conn, cursor, statement, parameters, context, executemany):
        verb = statement.lstrip().split(None, 1)[0].upper()
        if verb in ("INSERT", "UPDATE", "DELETE") and cursor.rowcount and cursor.rowcount > 0:
            written.append(statement.split("\n", 1)[0])

    started = ShoePickRegistry(client=_Client(_never))
    version = _data_version(athlete)
    event.listen(Engine, "after_cursor_execute", _count)
    try:
        anyio.run(started.sweep_once)
        assert calls == [1]
        anyio.run(started.sweep_once)
    finally:
        event.remove(Engine, "after_cursor_execute", _count)
    assert calls == [1]
    assert written == [] and _data_version(athlete) == version and _picks(athlete) == {}


def _old_rules_sweep(athlete_id, monkeypatch, *, shoe) -> None:
    """A sweep under an older rules version whose table gave ``shoe`` to every easy run."""
    import traen.shoes.rules as rules

    with monkeypatch.context() as m:
        m.setattr(rules, "RULES_VERSION", rules.RULES_VERSION - 1)
        m.setattr(pick_job, "shoe_for_kind", lambda row, shoes, pins, **kw: next(s for s in shoes if s.id == shoe))
        anyio.run(ShoePickRegistry(client=_Client(lambda request: "easy")).sweep_once)


def test_a_new_rules_version_remakes_only_unconfirmed_job_picks_with_no_call(athlete, monkeypatch):
    from traen.shoes.store import read_pins, shown_session_picks

    _seed(athlete, W42_FOUR)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _old_rules_sweep(athlete, monkeypatch, shoe=daily)
    assert {p[:3] for p in _picks(athlete).values()} == {(daily, "job", "easy")}
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_thu0000042", daily)  # confirmed
        set_session_shoe(s, "s_fri0000042", None)  # the athlete's "none"
        set_session_shoe(s, "s_sat0000042", cushion)  # the athlete's own pick
        shoes = s.execute(select(Shoe)).scalars().all()
        shown = shown_session_picks(s, ["s_today00042"], shoes=shoes, pins=read_pins(s))
        assert shown == {}  # made under other rules: not shown until it is re-made

    client = _Client(_never)
    _sweep(client)
    assert client.calls == []
    picks = _picks(athlete)
    assert picks["s_today00042"][:3] == (cushion, "job", "easy")
    assert picks["s_thu0000042"][:3] == (daily, "athlete", "easy")  # WP46 PR 2: the kind stays
    assert picks["s_fri0000042"][:3] == (None, "athlete", "easy")
    assert picks["s_sat0000042"][:3] == (cushion, "athlete", "easy")
    assert _session_pick(athlete, "s_today00042") == (cushion, "job", "easy")


def test_a_run_done_before_a_rules_change_keeps_its_job_picked_shoe_and_its_kilometres(athlete, monkeypatch):
    """The science reviewer's pin, under the new trigger: the rules version enters the shoes fingerprint, never
    the session's content hash, through which a done run's distance is read (``store._applies``)."""
    from traen.shoes.store import ShoeSource, run_shoes, shoe_totals

    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _old_rules_sweep(athlete, monkeypatch, shoe=daily)
    key = _run_today(athlete)  # done in the job-picked daily shoe
    before = _picks(athlete)["s_today00042"]
    assert before[:3] == (daily, "job", "easy")

    client = _Client(_never)
    _sweep(client)  # the new rules would give an easy run the max-cushion shoe
    assert client.calls == []
    assert _picks(athlete)["s_today00042"] == before
    with use_athlete(athlete), open_session() as s:
        run = next(r for r in run_shoes(s) if r.activity_key == key)
        totals = shoe_totals(s)
    assert (run.shoe_id, run.source) == (daily, ShoeSource.SESSION_JOB)
    assert run.distance_km and totals.shoes[daily].km == pytest.approx(run.distance_km)
    assert totals.shoes[daily].runs == 1


def test_a_pick_whose_re_pick_finds_no_shoe_is_not_shown(athlete, monkeypatch):
    """``pick_job.py:281`` refreshed the stored hash when a re-pick found nothing, so a stale pick was shown
    again with a line ``pick_shoe`` would never produce. Here the picked max-cushion shoe is changed to track
    spikes: an easy run has no shoe in two pairs of spikes, so the pick stays hidden; a later sweep neither
    re-reads the candidates nor writes; a shoe added later is picked."""
    from fastapi.testclient import TestClient

    from traen.app.server import build_app
    from traen.shoes.store import ShoeChanges, update_shoe

    _seed(athlete, W42)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _shoe(athlete, "Spike pair", ShoeType.TRACK_SPIKES)
    _sweep(_Client(lambda request: "easy"))
    assert _picks(athlete)["s_today00042"][:3] == (cushion, "job", "easy")
    with use_athlete(athlete), open_session() as s:
        update_shoe(s, cushion, ShoeChanges(shoe_type=ShoeType.TRACK_SPIKES))
    registry = ShoePickRegistry(client=_Client(_never))
    anyio.run(registry.sweep_once)
    assert _session_pick(athlete, "s_today00042") is None
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with TestClient(build_app()) as web:
        shown = web.get("/api/plan/sessions/s_today00042").json()["shoe"]
    assert (shown["shoe"], shown["rule_line"]) == (None, None)

    calls = _counting_candidates(monkeypatch)
    version = _data_version(athlete)
    anyio.run(registry.sweep_once)
    assert calls == [] and _data_version(athlete) == version

    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    anyio.run(registry.sweep_once)
    assert _session_pick(athlete, "s_today00042") == (daily, "job", "easy")


def test_a_run_done_after_its_re_pick_found_no_shoe_counts_on_no_shoe(athlete):
    """The science reviewer's post-review: a job pick whose re-pick found none is hidden on the screen; if the
    run is then done, its kilometres count on no shoe (the runs with no shoe list it), never on the hidden one."""
    from traen.shoes.store import ShoeChanges, run_shoes, shoe_totals, update_shoe

    _seed(athlete, W42)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _shoe(athlete, "Spike pair", ShoeType.TRACK_SPIKES)
    _sweep(_Client(lambda request: "easy"))
    with use_athlete(athlete), open_session() as s:
        update_shoe(s, cushion, ShoeChanges(shoe_type=ShoeType.TRACK_SPIKES))
    _sweep(_Client(_never))
    assert _session_pick(athlete, "s_today00042") is None
    key = _run_today(athlete)
    with use_athlete(athlete), open_session() as s:
        run = next(r for r in run_shoes(s) if r.activity_key == key)
        totals = shoe_totals(s)
    assert (run.shoe_id, run.source) == (None, None)
    assert (totals.shoes[cushion].runs, totals.shoes[cushion].km) == (0, 0.0)
    assert key in {r.activity_key for r in totals.unassigned}
    assert totals.unassigned_km == pytest.approx(run.distance_km)


def _by_purpose(first: str, then: str):
    """The model's answer: ``first`` for the session as seeded, ``then`` once it was repurposed."""
    return lambda request: then if "now a different session" in request["messages"][0]["content"] else first


def _stale_pick_then_no_shoe(athlete_id) -> uuid.UUID:
    """A lone pair of spikes: today's run is first read as a track session and picked (the spikes); its content
    then changes, the model reads an easy run, and the job ends ``no_shoe``. The old job pick stays, stale."""
    _seed(athlete_id, W42)
    spikes = _shoe(athlete_id, "Spike pair", ShoeType.TRACK_SPIKES)
    client = _Client(_by_purpose("track_intervals", "easy"))
    _sweep(client)
    assert _picks(athlete_id)["s_today00042"][:3] == (spikes, "job", "track_intervals")
    _repurpose(athlete_id, "s_today00042", "now a different session")
    _sweep(client)
    assert len(client.calls) == 2
    assert [(j.outcome, j.rule_row) for j in _jobs(athlete_id)] == [("picked", "track_intervals"),
                                                                    ("no_shoe", "easy")]
    assert _session_pick(athlete_id, "s_today00042") is None  # the old pick is stale, not shown
    return spikes


def test_a_no_shoe_run_whose_only_pick_is_a_stale_job_pick_is_picked_when_a_shoe_is_added(athlete):
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    _stale_pick_then_no_shoe(athlete)
    registry = ShoePickRegistry(client=_Client(_never))
    anyio.run(registry.sweep_once)  # the process's first sweep: still nothing for an easy run
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    anyio.run(registry.sweep_once)
    assert _picks(athlete)["s_today00042"][:3] == (cushion, "job", "easy")
    assert _session_pick(athlete, "s_today00042") == (cushion, "job", "easy")

    written: list[str] = []

    def _count(conn, cursor, statement, parameters, context, executemany):
        verb = statement.lstrip().split(None, 1)[0].upper()
        if verb in ("INSERT", "UPDATE", "DELETE") and cursor.rowcount and cursor.rowcount > 0:
            written.append(statement.split("\n", 1)[0])

    version = _data_version(athlete)
    event.listen(Engine, "after_cursor_execute", _count)
    try:
        anyio.run(registry.sweep_once)
    finally:
        event.remove(Engine, "after_cursor_execute", _count)
    assert written == [] and _data_version(athlete) == version


def test_an_athletes_row_made_for_other_content_is_left_alone_when_a_shoe_is_added(athlete):
    from sqlalchemy import update

    spikes = _stale_pick_then_no_shoe(athlete)
    with use_athlete(athlete), open_session() as s:  # the athlete's own row, still on the old content's hash
        s.execute(update(SessionShoe).where(SessionShoe.session_id == "s_today00042")
                  .values(chosen_by="athlete", rule_row=None))
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    client = _Client(_never)
    _sweep(client)
    assert client.calls == []
    assert _picks(athlete)["s_today00042"][:3] == (spikes, "athlete", None)


def test_an_unconfirmed_job_pick_on_the_last_test_is_not_the_last_tests_shoe(athlete):
    """The test row keeps the shoe of the last test only when the athlete chose or confirmed it."""
    from tests.traen.activity_fixtures import sync_listing
    from tests.traen.shoe_fixtures import _listing
    from traen.db.coach_models import PlanSession
    from traen.shoes.pick_job import store_job_pick
    from traen.shoes.rules import RuleRow
    from traen.shoes.store import last_test_shoe

    _seed(athlete, _week("2026-W42", _test_run("s_yest000042", "tue"), _test_run("s_today00042", "wed")))
    plated = _shoe(athlete, "Plated pair", ShoeType.RACE)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    with use_athlete(athlete), open_session() as s:
        row = s.execute(select(PlanSession).where(PlanSession.id == "s_yest000042")).scalar_one()
        store_job_pick(s, row.id, plated, RuleRow.TEST, session_content_hash(row), shoes_hash="x")
    sync_listing(athlete, _listing(9200000003, "2026-10-13 06:00:00", seconds=1800.0))
    with use_athlete(athlete), open_session() as s:
        assert last_test_shoe(s, "threshold_pace_20min", before=dt.date(2026, 10, 14)) is None
    client = _Client(lambda request: "test")
    _sweep(client)
    assert "s_today00042" not in _picks(athlete)

    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_yest000042", plated)  # the athlete confirms it
        assert last_test_shoe(s, "threshold_pace_20min", before=dt.date(2026, 10, 14)) == plated


def test_the_app_stops_both_model_job_queues_at_once(monkeypatch):
    """Each queue's shutdown may wait out its timeout for a call in flight; run one after the other,
    the swim parses were not even interrupted until the shoe picks' wait ended. The lifespan
    interrupts both first, then waits for both."""
    import asyncio

    from fastapi.testclient import TestClient

    from traen.app.server import build_app
    from traen.interactions import swim_jobs

    seen: list[str] = []

    def stand_in(name: str):
        async def shutdown(timeout: float = 15.0) -> None:
            seen.append(f"{name} interrupted")
            await asyncio.sleep(0.2)  # a hand-back still landing
            seen.append(f"{name} stopped")
        return shutdown

    monkeypatch.setattr(pick_job.SHOE_PICKS, "shutdown", stand_in("shoe picks"))
    monkeypatch.setattr(swim_jobs.JOBS, "shutdown", stand_in("swim parses"))
    with TestClient(build_app()):
        pass
    assert sorted(seen[:2]) == ["shoe picks interrupted", "swim parses interrupted"]
    assert sorted(seen[2:]) == ["shoe picks stopped", "swim parses stopped"]
