"""``sync_now(days?)`` — the athlete's Garmin pull as a tool (the MCP pivot, WP1).

It wraps ``traen.garmin.service.sync_current_athlete`` the way ``POST /api/sync`` does:
the three failures the route answers with 409/502/503 become refusals worded for the
caller, a call made while the athlete's last pull still runs is refused (the lock is the
service's, so the route meets it too: ``tests/traen/garmin/test_sync_endpoint.py``), and a
pull that ran answers with what arrived — each new activity by its durable key, the
wellness days fetched, and any activity whose transform failed. The Garmin side (the
stored credentials and ``service._pull``) is replaced here by a pull that writes rows the
way the sync does; the real pull is ``tests/traen/test_sync_service.py``'s.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
from pydantic import ValidationError

from tests.traen.activity_fixtures import add_activity, add_raw
from tests.traen.mcp_calls import mcp_call, mcp_result
from traen.app import tools
from traen.app.mcp.toolspec import validated_arguments
from traen.app.surface import use_tool_caller
from traen.app.tools.sync import MAX_REPULL_DAYS, SyncRefused
from traen.db import locks
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.garmin import service as garmin_service
from traen.garmin.service import NAMED_FAILURES
from traen.garmin.vault import VaultError
from traen.sync.garmin_client import GarminAuthError

SUBJECT = "sync-now@example.invalid"


def _stats(**over) -> dict:
    """What ``SyncService.sync`` returns."""
    return {
        "listed_activities": 3, "new_activities": 1, "transformed": 1, "transform_failed": 0,
        "fit_failures": 0, "wellness_days": 2, "wellness_observed": 21,
    } | over


def _garmin_row(s, key: str, *, transformed: bool = True, minutes: int = 45) -> None:
    if not transformed:
        add_raw(s, key=key, processed=False)
        return
    add_activity(s, dt.datetime(2026, 10, 16, 6, 30, tzinfo=dt.UTC), minutes=minutes, key=key, title="Morning Run",
                 distance_km=9.0, load_score=52.34)


@pytest.fixture
def athlete():
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        _garmin_row(s, "g-already-here", minutes=30)  # synced before: never reported as new
    return athlete_id


@pytest.fixture(autouse=True)
def _names_its_surface():
    with use_tool_caller("mcp"):
        yield


def _pull(monkeypatch, effect, *, stats=None) -> list:
    """Replace the Garmin side of the pull with ``effect`` (rows it writes, inside the athlete's
    scope): the stored credentials and ``_pull``, so ``sync_current_athlete`` itself still runs,
    with the pull lock and the arrivals diff it holds."""
    calls: list = []

    def fake(creds, days):
        calls.append(days)
        if isinstance(effect, Exception):
            raise effect
        with open_session() as s:
            effect(s)
        return stats or _stats()

    monkeypatch.setattr(garmin_service.store, "get_credentials", lambda s: {
        "token_version": 1, "token": "t", "password": None, "api_key": None,
    })
    monkeypatch.setattr(garmin_service, "_pull", fake)
    return calls


def test_a_pull_answers_with_each_new_activity_by_its_key(athlete, monkeypatch):
    calls = _pull(monkeypatch, lambda s: _garmin_row(s, "g-new-run"))
    with use_subject(SUBJECT):
        out = tools.sync_now()

    assert calls == [None]  # the incremental pull, as the dashboard button runs it
    assert out["new_activities"] == [{
        "activity_key": "g-new-run", "date": "2026-10-16", "sport": "run", "title": "Morning Run",
        "minutes": 45, "load_score": 52.3,
    }]
    assert (out["wellness_days"], out["wellness_observations"], out["transform_failed"]) == (2, 21, 0)
    assert "not_transformed" not in out and "note" not in out and "fit_failures" not in out


def test_an_activity_whose_transform_failed_is_named(athlete, monkeypatch):
    def effect(s):
        _garmin_row(s, "g-new-run")
        _garmin_row(s, "g-broken-fit", transformed=False)

    _pull(monkeypatch, effect, stats=_stats(new_activities=2, transform_failed=1, fit_failures=1))
    with use_subject(SUBJECT):
        out = tools.sync_now()

    assert [a["activity_key"] for a in out["new_activities"]] == ["g-new-run"]
    assert out["transform_failed"] == 1 and out["fit_failures"] == 1
    assert out["not_transformed"] == {"count": 1, "activity_keys": ["g-broken-fit"]}


def test_the_named_failures_are_bounded_and_the_count_is_whole(athlete, monkeypatch):
    def effect(s):
        for n in range(NAMED_FAILURES + 3):
            _garmin_row(s, f"g-broken-{n:02d}", transformed=False)

    _pull(monkeypatch, effect)
    with use_subject(SUBJECT):
        out = tools.sync_now()
    assert out["not_transformed"]["count"] == NAMED_FAILURES + 3
    assert len(out["not_transformed"]["activity_keys"]) == NAMED_FAILURES


def test_nothing_new_says_so(athlete, monkeypatch):
    _pull(monkeypatch, lambda s: None, stats=_stats(new_activities=0, transformed=0))
    with use_subject(SUBJECT):
        out = tools.sync_now(days=3)
    assert out["new_activities"] == []
    assert "nothing new on Garmin" in out["note"]


def test_new_activities_whose_transform_failed_are_not_nothing_new(athlete, monkeypatch):
    """BH-90: the note keyed on new RESULTS, so a pull that stored a new raw whose transform failed
    answered "nothing new on Garmin" beside the activity it named as not transformed — and Claude
    could tell the athlete to wait for an upload that had already happened."""
    _pull(monkeypatch, lambda s: _garmin_row(s, "g-broken-fit", transformed=False),
          stats=_stats(new_activities=1, transformed=0, transform_failed=1))
    with use_subject(SUBJECT):
        out = tools.sync_now()
    assert out["new_activities"] == []
    assert out["not_transformed"] == {"count": 1, "activity_keys": ["g-broken-fit"]}
    assert "note" not in out


def test_the_answer_is_byte_for_byte_what_it_was(athlete, monkeypatch):
    """WP31: the pull lock and the arrivals diff moved from the tool into
    ``sync_current_athlete``; the text the athlete's Claude reads did not move with them."""
    def effect(s):
        _garmin_row(s, "g-new-run")
        _garmin_row(s, "g-broken-fit", transformed=False)

    _pull(monkeypatch, effect, stats=_stats(new_activities=2, transform_failed=1, fit_failures=1))
    with use_subject(SUBJECT):
        out = tools.sync_now()
    assert json.dumps(out) == json.dumps({
        "new_activities": [{"activity_key": "g-new-run", "date": "2026-10-16", "sport": "run",
                            "title": "Morning Run", "minutes": 45, "load_score": 52.3}],
        "wellness_days": 2, "wellness_observations": 21, "transform_failed": 1,
        "not_transformed": {"count": 1, "activity_keys": ["g-broken-fit"]}, "fit_failures": 1,
    })

    _pull(monkeypatch, lambda s: None, stats=_stats(new_activities=0, transformed=0))
    with use_subject(SUBJECT):
        out = tools.sync_now()
    assert json.dumps(out) == json.dumps({
        "new_activities": [], "wellness_days": 2, "wellness_observations": 21, "transform_failed": 0,
        "not_transformed": {"count": 1, "activity_keys": ["g-broken-fit"]},
        "note": "nothing new on Garmin: an activity reaches Garmin Connect only once the watch has "
                "uploaded it, which can lag the session by minutes",
    })


def test_days_reaches_the_pull_and_is_bounded(athlete, monkeypatch):
    calls = _pull(monkeypatch, lambda s: None)
    with use_subject(SUBJECT):
        tools.sync_now(days=MAX_REPULL_DAYS)
    assert calls == [MAX_REPULL_DAYS]
    for days in (0, MAX_REPULL_DAYS + 1):
        with pytest.raises(ValidationError):
            validated_arguments(tools.sync_now, {"days": days})


@pytest.mark.parametrize(
    "error, said",
    [
        (garmin_service.GarminNotOnboarded("no Garmin credentials on file"), "Garmin is not connected"),
        (GarminAuthError("Garmin rejected authentication: 401"), "Garmin sync failed: Garmin rejected"),
        (VaultError("could not decrypt Garmin secret"), "credential vault unavailable"),
    ],
)
def test_each_failure_the_route_maps_is_a_refusal(athlete, monkeypatch, error, said):
    """409, 502 and 503 on ``POST /api/sync``; a refusal the caller can relay here."""
    _pull(monkeypatch, error)
    with use_subject(SUBJECT), pytest.raises(SyncRefused, match=said):
        tools.sync_now()

    # Through the handler /mcp calls, the refusal is the caller's error text.
    result = mcp_result(SUBJECT, "sync_now")
    assert result.is_error and said in result.output and result.output.startswith("ERROR: sync refused")


@pytest.mark.parametrize(
    "error, text",
    [
        (garmin_service.GarminNotOnboarded("no Garmin credentials on file"),
         "sync refused: Garmin is not connected for this athlete (no Garmin credentials on file)"),
        (GarminAuthError("Garmin rejected authentication: 401"),
         "sync refused: Garmin sync failed: Garmin rejected authentication: 401"),
        (VaultError("could not decrypt Garmin secret"),
         "sync refused: credential vault unavailable: could not decrypt Garmin secret"),
    ],
)
def test_each_refusal_reads_word_for_word_as_before(athlete, monkeypatch, error, text):
    _pull(monkeypatch, error)
    with use_subject(SUBJECT), pytest.raises(SyncRefused) as refused:
        tools.sync_now()
    assert str(refused.value) == text


def test_a_call_made_while_a_pull_runs_is_refused_and_pulls_nothing(athlete, monkeypatch):
    """A client that gives up on a slow pull leaves it running server-side; its retry, or a
    second call in the same turn, is refused rather than started beside it (the review's F1)."""
    refusals: list[str] = []

    def effect(s):
        if refusals:  # the later pull: nothing new arrives
            return
        with pytest.raises(SyncRefused, match="already running") as refused:
            tools.sync_now()  # arrives while the first pull still holds the athlete's lock
        refusals.append(str(refused.value))
        _garmin_row(s, "g-new-run")

    calls = _pull(monkeypatch, effect)
    with use_subject(SUBJECT):
        out = tools.sync_now()

    assert calls == [None]  # the second call never reached Garmin
    assert refusals == [
        "sync refused: a pull for this athlete is already running. Wait a minute, then "
        "recent_activities lists what it brought"
    ]
    assert [a["activity_key"] for a in out["new_activities"]] == ["g-new-run"]
    # The lock goes with the pull: the next call pulls again.
    with use_subject(SUBJECT):
        assert tools.sync_now()["new_activities"] == []
    assert calls == [None, None]


def test_the_pull_lock_is_released_after_a_refused_pull(athlete, monkeypatch):
    calls = _pull(monkeypatch, GarminAuthError("Garmin rejected authentication: 401"))
    with use_subject(SUBJECT), pytest.raises(SyncRefused, match="Garmin sync failed"):
        tools.sync_now()
    assert not locks.is_held(locks.athlete_pull_lock_key(athlete))
    with use_subject(SUBJECT), pytest.raises(SyncRefused, match="Garmin sync failed"):
        tools.sync_now()  # refused by Garmin again, not by a lock left behind
    assert calls == [None, None]


def test_it_is_a_registered_additive_idempotent_write(athlete):
    assert "sync_now" in dict(tools.iter_tools())
    assert tools.sync_now not in tools._READ_ONLY
    # Open-world: the call leaves traen for Garmin Connect, a service traen does not control.
    assert tools.tool_annotations(tools.sync_now) == {
        "readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True,
    }


def test_the_answer_is_json(athlete, monkeypatch):
    _pull(monkeypatch, lambda s: _garmin_row(s, "g-new-run"))
    assert mcp_call(SUBJECT, "sync_now")["new_activities"][0]["activity_key"] == "g-new-run"
