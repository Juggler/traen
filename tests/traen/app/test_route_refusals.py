"""The refusals of the three write routes whose rules live in ``traen/interactions`` (WP29 step 5).

``PUT /api/sessions/{id}/completion`` (``interactions.completion``), ``POST
/api/sessions/{id}/swim-report`` and ``.../swim-report/confirm`` (``interactions.swim_jobs``):
each handler maps the core's refusal to a status and passes its sentence and code through
(``traen.app.refusals``). The cases here are the ones no other test pinned at the route when the rules
moved; each must answer its status, code and sentence, and write nothing.
"""

from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from tests.traen.activity_fixtures import add_activity
from tests.traen.plan_seed import seed_week
from tests.traen.swim_report_fixtures import RUN_WEEK_YAML, SWIM_WEEK_YAML, _canned_report
from traen.app.server import build_app
from traen.db.context import use_athlete
from traen.db.models import RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user

SWIM = "s_2223abcd45"
RUN = "s_3333abcd45"
FUTURE_SWIM = "s_5523abcd45"
LOCKED = "s_4423abcd45"
UNKNOWN = "s_ffffffffff"

#: 2026-W28 holds the swim (wed) and the run (tue) of the swim-report tests, and a run held by a
#: synced recording (thu); 2027-W10 a swim no completion may record yet.
WEEK_YAML = SWIM_WEEK_YAML + RUN_WEEK_YAML.split("sessions:\n", 1)[1] + RUN_WEEK_YAML.split("sessions:\n", 1)[1] \
    .replace(RUN, LOCKED).replace("day: tue", "day: thu")
FUTURE_YAML = SWIM_WEEK_YAML.replace('"2026-W28"', '"2027-W10"').replace(SWIM, FUTURE_SWIM)
GOOD = {"report": _canned_report().model_dump(mode="json")}


@pytest.fixture
def athlete(monkeypatch):
    aid = provision_user("refusals@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "refusals@example.com")
    with use_athlete(aid):
        for yaml_text in (WEEK_YAML, FUTURE_YAML):
            seed_week(yaml_text, author="test", reason="seed")
    with use_athlete(aid), open_session() as s:
        from traen.sync.manual import find_plan_session

        add_activity(s, dt.datetime(2026, 7, 9, 6, 0), minutes=35, key="9100000001",
                     planned_session_id=find_plan_session(s, LOCKED)[0]["id"])
    return aid


def _rows(aid) -> int:
    with use_athlete(aid), open_session() as s:
        return s.execute(select(func.count()).select_from(RawActivity)).scalar_one()


CASES = [
    ("PUT", f"/api/sessions/{RUN}/completion", {"completed": False, "strength": {"sets": []}}, 422,
     "INVALID_REQUEST", "only accepted when completed is true"),
    ("PUT", f"/api/sessions/{UNKNOWN}/completion", {"completed": False}, 404, "NO_PLAN_SESSION", "no plan session"),
    ("PUT", f"/api/sessions/{LOCKED}/completion", {"completed": True}, 409, "MANUAL_LOG_ERROR",
     "already recorded by a synced activity"),
    ("PUT", f"/api/sessions/{RUN}/completion", {"completed": True, "strength": {"sets": []}}, 409,
     "MANUAL_LOG_ERROR", "strength capture is only valid for a planned strength session"),
    ("POST", f"/api/sessions/{UNKNOWN}/swim-report", {"text": "400 easy"}, 404, "NO_SWIM_SESSION", "no plan session"),
    ("POST", f"/api/sessions/{UNKNOWN}/swim-report/confirm", GOOD, 404, "NO_SWIM_SESSION", "no plan session"),
    ("POST", f"/api/sessions/{RUN}/swim-report/confirm", GOOD, 409, "SESSION_REFUSED_ERROR",
     "only valid for a planned swim session"),
    ("POST", f"/api/sessions/{FUTURE_SWIM}/swim-report/confirm", GOOD, 409, "SESSION_REFUSED_ERROR", "after today"),
]


@pytest.mark.parametrize(("method", "path", "body", "status", "code", "words"), CASES,
                         ids=[f"{c[1]}-{c[3]}" for c in CASES])
def test_each_refusal_answers_its_status_code_and_sentence_and_writes_nothing(client, athlete, method, path, body,
                                                                              status, code, words):
    before = _rows(athlete)
    r = client.request(method, path, json=body)
    assert (r.status_code, r.json()["code"]) == (status, code), r.text
    detail = r.json()["detail"]
    said = detail if isinstance(detail, str) else " ".join(d["msg"] for d in detail)
    assert words in said, said
    assert _rows(athlete) == before


# ── an error the route never mapped stays unmapped ──────────────────────────────
#
# Each route maps a refusal only from the calls it always mapped it from: the press, from the
# planned-session check (``planned_swim_date``); the confirm, from the write (``swim_jobs._record``).
# A ManualLogError from anywhere else, here the job submit and the drafts' settle, is the
# server error it was before the rules moved (the sport-science review of WP29 step 5).


@pytest.fixture
def unraised_client():
    with TestClient(build_app(), raise_server_exceptions=False) as c:
        yield c


def test_a_manual_log_error_from_the_job_submit_is_not_mapped(unraised_client, athlete, monkeypatch):
    from traen.interactions import swim_jobs
    from traen.sync.manual import ManualLogError

    async def _refuse(**_kw):
        raise ManualLogError("no plan session with id 's_2223abcd45'")

    monkeypatch.setattr(swim_jobs.JOBS, "submit", _refuse)
    r = unraised_client.post(f"/api/sessions/{SWIM}/swim-report", json={"text": "400 easy"})
    assert r.status_code == 500


def test_a_manual_log_error_from_settling_the_drafts_is_not_mapped(unraised_client, athlete, monkeypatch):
    from traen.interactions import swim_jobs
    from traen.sync.manual import ManualLogError

    def _refuse(*_a, **_kw):
        raise ManualLogError("no plan session with id 's_2223abcd45'")

    monkeypatch.setattr(swim_jobs, "settle_drafts", _refuse)
    before = _rows(athlete)
    r = unraised_client.post(f"/api/sessions/{SWIM}/swim-report/confirm", json=GOOD)
    assert r.status_code == 500
    assert _rows(athlete) == before  # the write and the settle are one transaction: they fail together
