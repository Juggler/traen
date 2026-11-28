"""The kind of run, shown and corrected (WP46 PR 3, part 2).

A planned run's shoe carries the kind traen read for its present content, its label and who named it (the
model, the plan's workout type, the athlete). ``PUT /api/sessions/{id}/kind`` sets the athlete's kind (never
``test``: a test is found by the plan's own test fields) or, with ``null``, takes it off ("traen's reading").
A changed kind is stored on the pick as the athlete's, re-picks the shoe from the table at once with no model
call, unless the shoe is the athlete's own or confirmed (then only the kind changes), holds across sweeps until
the session's content changes, and names the offer to use a shoe for every run of that kind. A done run's kind
cannot be changed.
"""

from __future__ import annotations

import pytest
import time_machine
from fastapi.testclient import TestClient
from sqlalchemy import text, update

from tests.traen.shoe_fixtures import (
    NOW,
    SUBJECT,
    W42_FOUR,
    W43,
    _Client,
    _never,
    _picks,
    _repurpose,
    _seed,
    _seeded,
    _shoe,
    _sweep,
    _test_run,
    _week,
)
from traen.app.server import build_app
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.shoe_models import SessionShoe
from traen.db.tenancy import provision_user
from traen.enums import ShoeType
from traen.shoes import pick_job, rules
from traen.shoes.pick_job import ShoePickRegistry
from traen.shoes.rules import RuleRow
from traen.shoes.store import set_session_shoe

#: The kinds the control lists, in the table's order: every kind with an order, never ``test``.
KINDS = [{"kind": row.value, "label": rules.kind_label(row)} for row in rules.PINNABLE]


@pytest.fixture(autouse=True)
def _midday():
    with time_machine.travel(NOW, tick=False):
        yield


@pytest.fixture
def athlete(monkeypatch):
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    return athlete_id


@pytest.fixture
def web():
    with TestClient(build_app()) as client:
        yield client


def _forbid_model(monkeypatch):
    async def _no_call(*args, **kwargs):
        raise AssertionError("the model must not be called")
    monkeypatch.setattr(pick_job, "name_rule_row", _no_call)


def _shoe_of(web, session_id: str) -> dict:
    return web.get(f"/api/plan/sessions/{session_id}").json()["shoe"]


def _kind_of(web, session_id: str) -> tuple:
    shoe = _shoe_of(web, session_id)
    return shoe["kind"], shoe["kind_label"], shoe["kind_source"]


def _name(shoe: dict) -> str | None:
    return (shoe["shoe"] or {}).get("name")


def _set_kind(web, session_id: str, kind: str | None):
    return web.put(f"/api/sessions/{session_id}/kind", json={"kind": kind})


# ── the payload ──────────────────────────────────────────────────────────────


def test_the_payload_carries_the_kind_its_label_and_who_named_it(athlete, web):
    _seeded(athlete)
    shoe = _shoe_of(web, "s_fri0000042")
    assert (shoe["kind"], shoe["kind_label"], shoe["kind_source"]) == ("easy", "Easy run", "model")
    assert shoe["kinds"] == KINDS and all(k["kind"] != "test" for k in shoe["kinds"])
    assert [k["label"] for k in KINDS][-2:] == ["General run", "Trail run"]

    assert _set_kind(web, "s_fri0000042", "long").status_code == 200
    assert _kind_of(web, "s_fri0000042") == ("long", "Long run", "athlete")

    # The kind came from the plan's workout type: the existing sentence stays on the line.
    with use_athlete(athlete), open_session() as s:
        s.execute(update(SessionShoe).where(SessionShoe.session_id == "s_plus700043").values(kind_source="plan"))
    shoe = _shoe_of(web, "s_plus700043")
    assert (shoe["kind"], shoe["kind_source"]) == ("tempo", "plan")
    assert shoe["rule_line"].endswith(rules.KIND_FROM_PLAN)

    # The athlete's own shoe keeps the kind the model read; a pick stored before the source was reads as the
    # model's.
    assert _kind_of(web, "s_sat0000042") == ("easy", "Easy run", "model")
    with use_athlete(athlete), open_session() as s:
        s.execute(update(SessionShoe).where(SessionShoe.session_id == "s_thu0000042").values(kind_source=None))
    assert _kind_of(web, "s_thu0000042") == ("easy", "Easy run", "model")

    # A run whose kind was never read carries none.
    with use_athlete(athlete), open_session() as s:
        s.execute(update(SessionShoe).where(SessionShoe.session_id == "s_sat0000042")
                  .values(rule_row=None, kind_source=None))
    shoe = _shoe_of(web, "s_sat0000042")
    assert (shoe["kind"], shoe["kind_label"], shoe["kind_source"]) == (None, None, None)
    assert shoe["kinds"] == KINDS  # the control is there all the same


def test_the_kind_line_says_read_as_only_where_the_model_read_it(athlete, web):
    """The science post-review of #813: "Read as" for the model's kind, "Kind: " for the plan's, the athlete's
    and a test's."""
    _seeded(athlete)
    assert _shoe_of(web, "s_fri0000042")["kind_line"] == "Read as: Easy run"
    assert _set_kind(web, "s_fri0000042", "long").status_code == 200
    assert _shoe_of(web, "s_fri0000042")["kind_line"] == "Kind: Long run"
    with use_athlete(athlete), open_session() as s:
        s.execute(update(SessionShoe).where(SessionShoe.session_id == "s_plus700043").values(kind_source="plan"))
    assert _shoe_of(web, "s_plus700043")["kind_line"] == "Kind: Tempo, threshold or fartlek"


def test_a_tests_kind_line_is_kind_test(athlete, web):
    from tests.traen.activity_fixtures import sync_listing
    from tests.traen.shoe_fixtures import _listing

    _seed(athlete, _week("2026-W42", _test_run("s_yest000042", "tue"), _test_run("s_fri0000042", "fri")))
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    sync_listing(athlete, _listing(9200000003, "2026-10-13 06:00:00", seconds=1800.0))
    _sweep(_Client(_never))
    assert _shoe_of(web, "s_fri0000042")["kind_line"] == "Kind: Test"


# ── a changed kind ───────────────────────────────────────────────────────────


def test_a_changed_kind_re_picks_the_shoe_at_once_with_no_model_call(athlete, web, monkeypatch):
    _seeded(athlete)
    _forbid_model(monkeypatch)
    assert _name(_shoe_of(web, "s_fri0000042")) == "Soft pair"

    answer = _set_kind(web, "s_fri0000042", "long")

    assert answer.status_code == 200, answer.text
    assert answer.json() | {"shoe_id": None} == {
        "session_id": "s_fri0000042", "shoe_id": None, "chosen_by": "job", "kind": "long",
        "kind_label": "Long run", "kind_source": "athlete"}
    shoe = _shoe_of(web, "s_fri0000042")  # no sweep in between
    assert (_name(shoe), shoe["chosen_by"], shoe["rule_line"]) == ("Grey pair", "job", "Long run → daily shoe")
    assert _picks(athlete)["s_fri0000042"][1:3] == ("job", "long")


def test_an_athletes_own_or_confirmed_shoe_stays_and_only_the_kind_changes(athlete, web, monkeypatch):
    _seeded(athlete)
    _forbid_model(monkeypatch)
    before = _picks(athlete)
    for session_id in ("s_thu0000042", "s_sat0000042"):  # confirmed; the athlete's own
        assert _set_kind(web, session_id, "tempo").status_code == 200
        shoe = _shoe_of(web, session_id)
        assert (shoe["shoe"]["id"], shoe["chosen_by"]) == (str(before[session_id][0]), "athlete")
        assert (shoe["kind"], shoe["kind_source"]) == ("tempo", "athlete")


def test_a_done_runs_kind_cannot_be_changed(athlete, web, monkeypatch):
    _seeded(athlete)  # today's run is done
    _forbid_model(monkeypatch)
    before = _picks(athlete)
    refused = _set_kind(web, "s_today00042", "long")
    assert refused.status_code == 409
    assert refused.json()["detail"] == pick_job.DONE_KIND
    assert _set_kind(web, "s_today00042", None).status_code == 409
    assert _picks(athlete) == before


@pytest.mark.parametrize(("kind", "status", "sentence"), [
    ("test", 422, "TEST_KIND"), ("only_shoe", 422, "TEST_KIND"), ("sprint", 404, "NO_SUCH_KIND"),
    ("Not a kind!", 404, "NO_SUCH_KIND"),
])
def test_test_and_an_unknown_kind_are_refused(athlete, web, kind, status, sentence):
    from traen.shoes import store

    _seeded(athlete)
    before = _picks(athlete)
    refused = _set_kind(web, "s_fri0000042", kind)
    assert refused.status_code == status
    expected = getattr(pick_job, sentence, None) or getattr(store, sentence)
    assert refused.json()["detail"] == expected
    assert _picks(athlete) == before


def test_a_session_that_is_not_a_run_or_not_there_is_refused(athlete, web):
    _seeded(athlete)
    assert _set_kind(web, "s_none000042", "long").status_code == 404


def test_traens_reading_takes_the_athletes_kind_off_with_no_model_call(athlete, web, monkeypatch):
    _seeded(athlete)
    _forbid_model(monkeypatch)
    assert _set_kind(web, "s_fri0000042", "long").status_code == 200
    answer = _set_kind(web, "s_fri0000042", None)
    assert answer.status_code == 200, answer.text
    assert answer.json()["kind_source"] == "model"
    shoe = _shoe_of(web, "s_fri0000042")
    assert (_name(shoe), shoe["kind"], shoe["kind_source"]) == ("Soft pair", "easy", "model")
    # The confirmed run: the shoe stays, the model's kind comes back.
    assert _set_kind(web, "s_thu0000042", "tempo").status_code == 200
    assert _set_kind(web, "s_thu0000042", None).status_code == 200
    shoe = _shoe_of(web, "s_thu0000042")
    assert (_name(shoe), shoe["chosen_by"], shoe["kind"], shoe["kind_source"]) == (
        "Soft pair", "athlete", "easy", "model")


# ── a test ───────────────────────────────────────────────────────────────────


def _tests_seeded(athlete):
    """Yesterday's test, run in the plated pair the athlete chose, and Friday's test of the same protocol."""
    from tests.traen.activity_fixtures import sync_listing
    from tests.traen.shoe_fixtures import _listing

    _seed(athlete, _week("2026-W42", _test_run("s_yest000042", "tue"), _test_run("s_fri0000042", "fri")))
    plated = _shoe(athlete, "Plated pair", ShoeType.RACE)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_yest000042", plated)
    sync_listing(athlete, _listing(9200000003, "2026-10-13 06:00:00", seconds=1800.0))
    _sweep(_Client(_never))


def test_a_test_shows_its_kind_with_no_extra_sentence(athlete, web):
    from tests.traen.activity_fixtures import sync_listing
    from tests.traen.shoe_fixtures import _listing

    _seed(athlete, _week("2026-W42", _test_run("s_yest000042", "tue"), _test_run("s_fri0000042", "fri")))
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    sync_listing(athlete, _listing(9200000003, "2026-10-13 06:00:00", seconds=1800.0))
    _sweep(_Client(_never))
    # No last test's shoe: no pick, the test's prompt, and its kind all the same.
    shoe = _shoe_of(web, "s_fri0000042")
    assert (shoe["shoe"], shoe["prompt"]) == (None, rules.TEST_WITH_NO_SHOE)
    assert (shoe["kind"], shoe["kind_label"], shoe["kind_source"]) == ("test", "Test", "plan")
    assert shoe["kinds"] == KINDS


def test_a_test_changed_to_another_kind_loses_its_continuity_pick_and_traens_reading_restores_it(
        athlete, web, monkeypatch):
    _tests_seeded(athlete)
    _forbid_model(monkeypatch)
    shoe = _shoe_of(web, "s_fri0000042")
    assert (_name(shoe), shoe["kind"], shoe["kind_source"]) == ("Plated pair", "test", "plan")
    assert shoe["rule_line"] == rules.RULE_LINES[RuleRow.TEST]  # no plan sentence on a test

    assert _set_kind(web, "s_fri0000042", "easy").status_code == 200
    shoe = _shoe_of(web, "s_fri0000042")
    assert (_name(shoe), shoe["kind"], shoe["kind_source"]) == ("Soft pair", "easy", "athlete")

    # The sweep's test rule never takes it back, even when the shoes change.
    _shoe(athlete, "Other daily", ShoeType.DAILY)
    _sweep(_Client(_never))
    assert _kind_of(web, "s_fri0000042") == ("easy", "Easy run", "athlete")

    assert _set_kind(web, "s_fri0000042", None).status_code == 200
    shoe = _shoe_of(web, "s_fri0000042")
    assert (_name(shoe), shoe["kind"], shoe["kind_source"]) == ("Plated pair", "test", "plan")


def test_a_cleared_shoe_on_a_test_set_to_another_kind_shows_no_test_prompt(athlete, web, monkeypatch):
    _tests_seeded(athlete)
    _forbid_model(monkeypatch)
    assert _set_kind(web, "s_fri0000042", "easy").status_code == 200
    assert web.put("/api/sessions/s_fri0000042/shoe", json={"shoe_id": None}).status_code == 200
    shoe = _shoe_of(web, "s_fri0000042")
    assert (shoe["shoe"], shoe["prompt"], shoe["kind"]) == (None, None, "easy")


# ── the sweep ────────────────────────────────────────────────────────────────


def test_the_athletes_kind_holds_across_sweeps(athlete, web):
    shoes = _seeded(athlete)
    assert _set_kind(web, "s_fri0000042", "long").status_code == 200

    # The shoes change: the pick is re-made from the athlete's kind, with no call.
    assert web.patch(f"/api/shoes/{shoes['daily']}", json={"retired": True}).status_code == 200
    client = _Client(_never)
    _sweep(client)
    shoe = _shoe_of(web, "s_fri0000042")
    assert (_name(shoe), shoe["kind"], shoe["kind_source"]) == ("Soft pair", "long", "athlete")

    # A new prompt revision does not ask again for the athlete's kind.
    with use_athlete(athlete), open_session() as s:
        s.execute(text("UPDATE shoe_pick_jobs SET prompt_revision = 1 WHERE session_id = 's_fri0000042'"))
    _sweep(client)
    assert client.calls == []
    assert _kind_of(web, "s_fri0000042") == ("long", "Long run", "athlete")


def test_a_job_in_flight_never_lands_over_the_athletes_kind(athlete, web):
    _seeded(athlete)
    assert _set_kind(web, "s_fri0000042", "long").status_code == 200
    with use_athlete(athlete), open_session() as s:  # the job for this content, queued again (a retry, a re-ask)
        s.execute(text("UPDATE shoe_pick_jobs SET status = 'queued', outcome = NULL, attempts = 0 "
                       "WHERE session_id = 's_fri0000042'"))
    client = _Client(lambda request: "easy")
    anyio_run = __import__("anyio").run
    anyio_run(ShoePickRegistry(client=client).work_all)
    assert client.calls == []
    assert _kind_of(web, "s_fri0000042") == ("long", "Long run", "athlete")


def test_the_kind_is_read_again_when_the_session_changes(athlete, web):
    _seeded(athlete)
    assert _set_kind(web, "s_fri0000042", "long").status_code == 200
    _repurpose(athlete, "s_fri0000042", "a different purpose")
    client = _Client(lambda request: "tempo")
    _sweep(client)
    assert len(client.calls) == 1
    assert _kind_of(web, "s_fri0000042") == ("tempo", "Tempo, threshold or fartlek", "model")


# ── the offer ────────────────────────────────────────────────────────────────


def test_the_offer_follows_the_athletes_kind(athlete, web):
    shoes = _seeded(athlete)
    assert _set_kind(web, "s_fri0000042", "long").status_code == 200  # Grey pair, the daily shoe
    answer = web.put("/api/sessions/s_fri0000042/shoe", json={"shoe_id": str(shoes["cushion"])})
    assert answer.status_code == 200, answer.text
    assert answer.json()["offer"] == {"kind": "long", "label": "Long run", "shoe_id": str(shoes["cushion"]),
                                      "sentence": "Use Soft pair for every Long run"}
    assert _kind_of(web, "s_fri0000042") == ("long", "Long run", "athlete")


# ── traen's reading, from each source ────────────────────────────────────────


def _asked_about(client, title: str) -> int:
    return sum(title in call["messages"][0]["content"] for call in client.calls)


def test_a_kind_set_before_any_job_holds_and_taken_off_the_run_is_read(athlete, web):
    """No job row for the content: the athlete's kind is never queued over; taken off, the run is asked."""
    _seed(athlete, W42_FOUR, W43)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    assert _set_kind(web, "s_plus700043", "long").status_code == 200  # before any sweep
    client = _Client(lambda request: "easy")
    _sweep(client)
    assert _asked_about(client, "Tempo Run") == 0
    assert _kind_of(web, "s_plus700043") == ("long", "Long run", "athlete")

    answer = _set_kind(web, "s_plus700043", None)
    assert answer.status_code == 200 and answer.json()["kind"] is None
    assert _shoe_of(web, "s_plus700043")["shoe"] is None  # not read yet: no pick shown
    reader = _Client(lambda request: "tempo")
    _sweep(reader)
    assert _asked_about(reader, "Tempo Run") == 1
    assert _kind_of(web, "s_plus700043") == ("tempo", "Tempo, threshold or fartlek", "model")


def test_a_job_skipped_while_the_athletes_kind_stood_is_asked_once_it_is_taken_off(athlete, web):
    """Queued, then the athlete set a kind before it was worked (skipped before its call, no kind recorded):
    taking the kind off queues it again, and the model's kind comes back."""
    import anyio

    _seed(athlete, W42_FOUR, W43)
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    anyio.run(ShoePickRegistry(client=_Client(_never)).enqueue_all)  # queued, not worked
    assert _set_kind(web, "s_plus700043", "long").status_code == 200
    worker = _Client(lambda request: "easy")
    anyio.run(ShoePickRegistry(client=worker).work_all)
    assert _asked_about(worker, "Tempo Run") == 0  # skipped before its call
    assert _kind_of(web, "s_plus700043") == ("long", "Long run", "athlete")

    assert _set_kind(web, "s_plus700043", None).status_code == 200
    again = _Client(lambda request: "tempo")
    _sweep(again)
    assert _asked_about(again, "Tempo Run") == 1
    assert _kind_of(web, "s_plus700043") == ("tempo", "Tempo, threshold or fartlek", "model")


def test_traens_reading_after_the_model_gave_none_is_the_plans_kind_with_its_sentence(athlete, web, monkeypatch):
    _seeded(athlete)
    with use_athlete(athlete), open_session() as s:  # the model refused: the plan's kind, as the job leaves it
        s.execute(text("UPDATE shoe_pick_jobs SET status = 'failed', outcome = 'refused', rule_row = NULL "
                       "WHERE session_id = 's_fri0000042'"))
        s.execute(update(SessionShoe).where(SessionShoe.session_id == "s_fri0000042").values(kind_source="plan"))
    _forbid_model(monkeypatch)
    assert _set_kind(web, "s_fri0000042", "long").status_code == 200
    assert _set_kind(web, "s_fri0000042", None).status_code == 200
    shoe = _shoe_of(web, "s_fri0000042")
    assert (_name(shoe), shoe["kind"], shoe["kind_source"]) == ("Soft pair", "easy", "plan")
    assert shoe["rule_line"].endswith(rules.KIND_FROM_PLAN)


def test_traens_reading_on_a_test_with_no_last_tests_shoe_gives_the_prompt_back(athlete, web, monkeypatch):
    from tests.traen.activity_fixtures import sync_listing
    from tests.traen.shoe_fixtures import _listing

    _seed(athlete, _week("2026-W42", _test_run("s_yest000042", "tue"), _test_run("s_fri0000042", "fri")))
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    sync_listing(athlete, _listing(9200000003, "2026-10-13 06:00:00", seconds=1800.0))
    _sweep(_Client(_never))
    _forbid_model(monkeypatch)
    assert _set_kind(web, "s_fri0000042", "easy").status_code == 200
    assert _name(_shoe_of(web, "s_fri0000042")) == "Grey pair"
    assert _set_kind(web, "s_fri0000042", None).status_code == 200
    shoe = _shoe_of(web, "s_fri0000042")
    assert (shoe["shoe"], shoe["prompt"], shoe["kind"], shoe["kind_source"]) == (
        None, rules.TEST_WITH_NO_SHOE, "test", "plan")


def test_a_pick_with_another_source_never_lands_over_the_athletes_kind(athlete, web):
    """The upsert's own guard: the model's or the plan's kind for the same content writes nothing there."""
    from sqlalchemy import select

    from traen.db.coach_models import PlanSession
    from traen.shoes.pick_job import FROM_MODEL, FROM_PLAN, store_job_pick
    from traen.shoes.store import session_content_hash

    shoes = _seeded(athlete)
    assert _set_kind(web, "s_fri0000042", "long").status_code == 200
    before = _picks(athlete)["s_fri0000042"]
    with use_athlete(athlete), open_session() as s:
        session = s.execute(select(PlanSession).where(PlanSession.id == "s_fri0000042")).scalar_one()
        for source in (FROM_MODEL, FROM_PLAN):
            store_job_pick(s, "s_fri0000042", shoes["cushion"], RuleRow.EASY, session_content_hash(session),
                           shoes_hash="x", kind_source=source)
    assert _picks(athlete)["s_fri0000042"] == before
    assert _kind_of(web, "s_fri0000042") == ("long", "Long run", "athlete")
