"""One session-id shape, read the same way by the plan and by every API route.

The plan accepts "s_" plus ten lowercase alphanumerics on purpose: minting uses hex,
and the broader shape admits a hand-authored id ("s_tempo00001") while refusing typos
(review M-4, 2026-06-21). ``put_sessions`` keeps a stored id. The
dashboard's session routes once gated on hex alone — the FastAPI port of 2026-07-07
narrowed the D1 gate, which had been the plan's shape, with no decision behind it — so a
stored session with a valid hand-authored id could not be marked done, timed, commented
on or swim-reported. Production had already stored one (``s_test00cafe``, since removed).

So every verdict here is the plan's own, taken at its authoring boundary
(``PlannedSession``), never from a regex copied into the test: each other reader of a
session id must agree with it on every candidate, and every route whose path takes a
``{session_id}`` must refuse exactly the ids the plan refuses. A new session route fails
``test_every_session_route_is_listed`` until it joins ``REQUESTS``, and is then held to
the same verdicts.
"""

from __future__ import annotations

from urllib.parse import quote

import pytest
from fastapi.routing import iter_route_contexts
from pydantic import ValidationError

from tests.traen.plan_seed import seed_week
from tests.traen.swim_report_fixtures import SWIM_TEXT, SWIM_WEEK_YAML, _canned_report, settle
from traen.db.context import use_athlete
from traen.db.tenancy import provision_user
from traen.plan.schema import PlannedSession, ReadinessRule

#: Candidate ids, each with the reason it is here. Their verdicts are the plan's.
CANDIDATES: tuple[str, ...] = (
    "s_0123abcd45",    # the minted shape: hex
    "s_tempo00001",    # hand-authored: the plan's shape, not hex
    "s_abcdefghij",    # letters only
    "s_0000000000",    # digits only
    "s_abcdef",        # six hex: the old API gate's floor, never a plan id
    "s_0123abcd45ff",  # twelve hex: the old API gate had no ceiling
    "s_0123abcd4",     # nine characters
    "s_TEMPO00001",    # uppercase
    "s_tempo-0001",    # a symbol
    "x_0123abcd45",    # the wrong prefix
    "s_0123abcd45\n",  # a trailing newline, which a `$` anchor lets through
)

#: A valid session, so the plan's verdict on a candidate is about its id and nothing else.
_SESSION = {
    "day": "tue",
    "sport": "run",
    "title": "Easy Run",
    "purpose": "easy aerobic run",
    "prescription": {
        "description": "easy run, quiet feet",
        "general_info": {
            "title": "Easy Run", "purpose": "easy aerobic run", "workout_type": "easy",
            "estimated_duration_minutes": 40.0, "difficulty": 3,
        },
        "session_structure": [{
            "type": "segment", "name": "Easy run", "intent": "work", "activity": "run",
            "prescription": {"mode": "time", "time_minutes": 32.0},
        }],
    },
}


def _plan_accepts(candidate: str) -> bool:
    """The plan's verdict: does a session carrying this id pass the authoring boundary?"""
    try:
        PlannedSession.model_validate({**_SESSION, "id": candidate})
    except ValidationError as exc:
        assert [e["loc"] for e in exc.errors()] == [("id",)], exc  # refused for its id alone
        return False
    return True


def _rule_accepts(candidate: str) -> bool:
    """A readiness rule names its target and the session it reads by id."""
    rule = {
        "id": "trim-if-heavy", "target": candidate,
        "condition": {"read": "session_report", "stat": "session_rpe", "relation": ">", "value": 7, "of": candidate},
        "action": {"rung": "trim_volume"},
        "evaluate_on": "2026-10-01", "expires": "2026-10-02",
    }
    try:
        ReadinessRule.model_validate(rule)
    except ValidationError:
        return False
    return True


def test_the_plan_admits_a_hand_authored_id_and_refuses_a_typo():
    """The two verdicts the rest of this file rests on, stated outright: a corpus
    whose ids the plan all accepted (or all refused) would prove nothing."""
    assert _plan_accepts("s_0123abcd45")
    assert _plan_accepts("s_tempo00001")
    assert not _plan_accepts("s_abcdef")
    assert not _plan_accepts("s_0123abcd45\n")


@pytest.mark.parametrize("candidate", CANDIDATES)
def test_every_plan_reader_agrees_with_the_plan(candidate):
    assert _rule_accepts(candidate) is _plan_accepts(candidate)


# ── the API ──────────────────────────────────────────────────────────────────

#: Every route whose path takes a ``{session_id}``, with a body its handler accepts, so
#: the request reaches the gate (an invalid body is answered 422 before the handler runs).
REQUESTS: dict[tuple[str, str], dict | None] = {
    ("GET", "/api/plan/sessions/{session_id}"): None,
    ("GET", "/api/plan/sessions/{session_id}/assessment"): None,
    ("PUT", "/api/sessions/{session_id}/completion"): {"completed": False},
    ("POST", "/api/sessions/{session_id}/timer/start"): None,
    ("POST", "/api/sessions/{session_id}/timer/stop"): None,
    ("DELETE", "/api/sessions/{session_id}/timer"): None,
    ("POST", "/api/sessions/{session_id}/comments"): {"body": "legs felt good"},
    ("POST", "/api/sessions/{session_id}/swim-report"): {"text": SWIM_TEXT},
    ("GET", "/api/sessions/{session_id}/swim-report/job"): None,
    ("DELETE", "/api/sessions/{session_id}/swim-report/job"): None,
    ("POST", "/api/sessions/{session_id}/swim-report/confirm"): {"report": _canned_report().model_dump(mode="json")},
    ("PUT", "/api/sessions/{session_id}/shoe"): {"shoe_id": None},
    ("PUT", "/api/sessions/{session_id}/kind"): {"kind": None},
}


@pytest.fixture
def athlete(monkeypatch):
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    return aid


@pytest.fixture
def parse_calls(monkeypatch) -> list[str]:
    """Stands in for the model, which a swim parse would bill, and records each text it is asked to read."""
    from traen.interactions import swim_jobs

    calls: list[str] = []

    async def _fake(text, *, subject, css_seconds_per_100m=None, **kw):
        calls.append(text)
        return _canned_report().model_copy(update={"text": text})

    monkeypatch.setattr(swim_jobs, "parse_swim_report", _fake)
    return calls


def test_every_session_route_is_listed(client):
    # `iter_route_contexts`, not `app.routes`: an included router is one opaque entry
    # there, and the schema leaves out routes declared `include_in_schema=False`.
    routes = {
        (method, ctx.path)
        for ctx in iter_route_contexts(client.app.routes)
        if ctx.path and "{session_id}" in ctx.path
        for method in ctx.methods or ()
    }
    assert routes == set(REQUESTS), "a route that takes a {session_id} must be listed in REQUESTS"


@pytest.mark.parametrize(("method", "path"), sorted(REQUESTS))
def test_every_session_route_gates_on_the_plans_shape(client, athlete, parse_calls, method, path):
    """Each route refuses exactly the ids the plan refuses, with the gate's 400. The
    ids name no stored session, so an accepted one is answered by the handler (404,
    an empty job, a new timer) — and never buys a parse."""
    for candidate in CANDIDATES:
        url = path.replace("{session_id}", quote(candidate, safe=""))
        r = client.request(method, url, json=REQUESTS[(method, path)])
        refused = r.status_code == 400 and r.json().get("detail") == "invalid session id"
        assert refused is not _plan_accepts(candidate), f"{method} {url!r} answered {r.status_code} {r.text}"
    assert parse_calls == []


def _seed_week(athlete_id, yaml_text: str) -> None:
    with use_athlete(athlete_id):
        seed_week(yaml_text, author="test", reason="seed")


HAND_RUN = "s_tempo00001"
HAND_SWIM = "s_swimtech01"
HAND_WEEK_YAML = SWIM_WEEK_YAML.replace("s_2223abcd45", HAND_SWIM) + """\
  - id: s_tempo00001
    day: tue
    sport: run
    title: "Easy Run"
    purpose: easy aerobic run
    prescription:
      description: easy run, quiet feet
      general_info:
        title: "Easy Run"
        purpose: easy aerobic run
        workout_type: easy
        estimated_duration_minutes: 40.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy run
          intent: work
          activity: run
          prescription: {mode: time, time_minutes: 32.0}
"""


def test_a_hand_authored_session_id_works_on_every_dashboard_route(client, athlete, parse_calls):
    """The failure itself: a session the plan stored with a hand-authored id is marked
    done, timed, commented on and swim-reported like any other."""
    _seed_week(athlete, HAND_WEEK_YAML)

    detail = client.get(f"/api/plan/sessions/{HAND_RUN}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["id"] == HAND_RUN
    assert detail.json()["structure"]["steps"]

    done = client.put(f"/api/sessions/{HAND_RUN}/completion", json={"completed": True})
    assert done.status_code == 200, done.text
    assert done.json()["completed"] is True
    undone = client.put(f"/api/sessions/{HAND_RUN}/completion", json={"completed": False})
    assert undone.status_code == 200, undone.text
    assert undone.json()["removed"]

    assert client.post(f"/api/sessions/{HAND_RUN}/timer/start").status_code == 200
    assert client.post(f"/api/sessions/{HAND_RUN}/timer/stop").json()["session_id"] == HAND_RUN
    assert client.delete(f"/api/sessions/{HAND_RUN}/timer").json()["discarded"] is True

    comment = client.post(f"/api/sessions/{HAND_RUN}/comments", json={"body": "legs felt good"})
    assert comment.status_code == 201, comment.text

    pressed = client.post(f"/api/sessions/{HAND_SWIM}/swim-report", json={"text": SWIM_TEXT})
    assert pressed.status_code == 202, pressed.text
    assert settle(client, HAND_SWIM)["status"] == "written"
    assert parse_calls == [SWIM_TEXT]
    dropped = client.delete(f"/api/sessions/{HAND_SWIM}/swim-report/job")
    assert dropped.status_code == 200, dropped.text
    assert client.get(f"/api/sessions/{HAND_SWIM}/swim-report/job").json() == {"job": None}

    confirmed = client.post(
        f"/api/sessions/{HAND_SWIM}/swim-report/confirm",
        json={"report": _canned_report().model_dump(mode="json")},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["written"] is True
