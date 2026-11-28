"""The activity identity contract: what the reads hand back, the writes take (#203).

The defect this pins was a whole broken workflow, not a missing field.
``recent_activities`` published an eight-character ``ActivityResult`` uuid prefix
and ``activity_detail`` published the full uuid, while ``record_session_report``,
``record_race_result`` and ``delete_logged_activity`` all take
``RawActivity.provider_activity_id``. Nothing in either read carried that value
unless the activity already had a post-session record (whose view happens to echo
it), so a coach could read a session it wanted to report on and have no handle any
write verb would accept.

**The contract, in one paragraph.** Two identities name an activity.
``activity_key`` is the durable one — a Garmin activity id or a ``man_…`` key, the
provider identity every durable link in the store is keyed through, the only thing
the write verbs accept, and the only handle the tools publish (the lists since the MCP
pivot, ``activity_detail`` since the toolkit evaluation's #1). ``id`` is the analytics
row, which every transform deletes and re-inserts under a new uuid; only the CLI prints
it, and ``activity_detail`` still resolves it, durable key first, because a human pastes
it. The tests read it off the stored row.

The tests are grouped by the issue's numbered acceptance items.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from tests.traen.activity_fixtures import add_activity
from tests.traen.plan_seed import seed_macro
from traen.analytics.activity_view import resolve_activity
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.interactions.session_report import SessionReportError
from traen.plan.session_read import CoachReadError
from traen.sync.manual import ManualLogError
from traen.sync.service import SyncService

SUBJECT = "identity-contract@example.invalid"
OTHER = "identity-contract-other@example.invalid"

RACE_DAY = dt.date(2026, 7, 9)
GARMIN_KEY = "9911223344"

RACE_MACRO = f"""\
notes: season
goal_races:
  - id: r_0123456789
    name: Summer Half
    date: '{RACE_DAY.isoformat()}'
    priority: A
    sport: run
"""


# ── seeding ──────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _names_its_surface():
    """A tool call names its calling surface. The athlete's own report (the label is the deleted chat's)."""
    with use_tool_caller("chat"):
        yield


def _garmin(athlete_id, *, key: str = GARMIN_KEY, day: dt.date = RACE_DAY) -> None:
    """A device-synced activity — the case that has no other source for its key."""
    with use_athlete(athlete_id), open_session() as s:
        add_activity(s, dt.datetime.combine(day, dt.time(9, 0), tzinfo=dt.UTC), minutes=95, key=key,
                     raw_data={"activityId": key}, distance_km=21.1, load_score=140.0)


def _manual(subject: str, *, title: str = "Paddle match", day: dt.date | None = None) -> None:
    """A self-reported activity, logged the way a tool call logs one — and then the
    receipt is DISCARDED. Holding on to it is exactly the crutch the issue says
    the workflow must not need."""
    with use_subject(subject):
        tools.log_activity("other", title, (day or RACE_DAY).isoformat(), 60)


def _report(key: str, **fields):
    """``record_session_report`` with its one JSON ``report`` object."""
    return tools.record_session_report(key, fields)


def _rows(payload: dict) -> list[dict]:
    """The TSV block back as dicts — a model reads it column by header name."""
    lines = payload["activities"].splitlines()
    header = lines[0].split("\t")
    return [dict(zip(header, line.split("\t"), strict=True)) for line in lines[1:]]


def _result_id(athlete_id, key: str) -> str:
    """The analytics row's uuid, off the stored row: no tool publishes it."""
    with use_athlete(athlete_id), open_session() as s:
        return str(s.execute(
            select(ActivityResult.id).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(RawActivity.provider_activity_id == key)
        ).scalar_one())


@pytest.fixture
def athlete():
    return SUBJECT, provision_user(SUBJECT)


@pytest.fixture
def athlete_with_race(athlete):
    subject, athlete_id = athlete
    with use_athlete(athlete_id):
        seed_macro(RACE_MACRO, author="seed", reason="seed")
    return subject, athlete_id


# ── acceptance 1: read output alone drives all three writes ──────────────────


def test_the_activity_workflow_runs_from_read_output_alone(athlete_with_race):
    """The issue's reproduction on the activity verbs, end to end: list → detail → report →
    delete, with nothing carried in from a log_activity receipt or a pre-existing record."""
    subject, athlete_id = athlete_with_race
    _garmin(athlete_id)
    _manual(subject)

    with use_subject(subject):
        listed = _rows(tools.recent_activities())
        by_sport = {row["sport"]: row for row in listed}
        device, self_reported = by_sport["run"], by_sport["other"]

        # The list hands back the durable handle, and only that one.
        assert device["activity_key"] == GARMIN_KEY
        assert self_reported["activity_key"].startswith("man_")
        assert "id" not in device

        # The detail resolves the listed key and echoes it back at the top level,
        # on an activity that has no session report at all.
        detail = tools.activity_detail(device["activity_key"])
        assert detail["activity_key"] == GARMIN_KEY
        assert "session_report" not in detail  # nothing recorded yet

        # 1. the athlete's own account of a DEVICE-synced session
        recorded = _report(detail["activity_key"], session_rpe=7, notes="hot")
        assert recorded["recorded"] is True
        assert recorded["activity_key"] == GARMIN_KEY

        # 2. the self-report the athlete says was a mistake
        removed = tools.delete_logged_activity(self_reported["activity_key"])
        assert removed["activity_key"] == self_reported["activity_key"]
        assert [row["sport"] for row in _rows(tools.recent_activities())] == ["run"]


def test_the_transient_id_is_refused_by_every_activity_write_verb(athlete_with_race):
    """The two identities stay distinct: publishing the durable key did not turn
    the analytics id into a second accepted handle for a durable link."""
    subject, athlete_id = athlete_with_race
    _garmin(athlete_id)

    with use_subject(subject):
        row = _rows(tools.recent_activities())[0]
        assert "id" not in tools.activity_detail(row["activity_key"])
        full_id = _result_id(athlete_id, row["activity_key"])

        for handle in (full_id[:8], full_id):
            with pytest.raises(SessionReportError):
                _report(handle, session_rpe=7)
            with pytest.raises(ManualLogError):
                tools.delete_logged_activity(handle)

        # …and nothing was written by any of those refusals.
        assert tools.activity_detail(GARMIN_KEY).get("session_report") is None


def test_activity_detail_resolves_either_handle_to_one_row(athlete):
    subject, athlete_id = athlete
    _garmin(athlete_id)

    with use_subject(subject):
        row = _rows(tools.recent_activities())[0]
        full_id = _result_id(athlete_id, row["activity_key"])
        by_key = tools.activity_detail(row["activity_key"])
        by_prefix = tools.activity_detail(full_id[:8])
        by_full_id = tools.activity_detail(full_id)
        assert by_key == by_prefix == by_full_id


# ── acceptance 2: both providers, with and without a report, and after a
#    retransform ───────────────────────────────────────────────────────────────


def test_both_providers_publish_the_key_with_and_without_a_report(athlete):
    subject, athlete_id = athlete
    _garmin(athlete_id)
    _manual(subject)

    with use_subject(subject):
        keys = {row["sport"]: row["activity_key"] for row in _rows(tools.recent_activities())}
        assert keys["run"] == GARMIN_KEY and keys["other"].startswith("man_")

        # A record on ONE of them must not be what makes the other's key visible —
        # that dependency is the whole defect.
        _report(keys["run"], session_rpe=6)
        for sport, key in keys.items():
            detail = tools.activity_detail(key)
            assert detail["activity_key"] == key, sport
        assert tools.activity_detail(keys["run"])["session_report"]["session_rpe"] == 6
        assert "session_report" not in tools.activity_detail(keys["other"])


def test_the_key_survives_a_retransform_and_the_analytics_id_does_not(athlete):
    """`traen db retransform` replays every raw row: the result is deleted and
    re-inserted under a new uuid, the raw row is not. A handle held across that —
    the one an agent would carry between turns — has to be the key."""
    subject, athlete_id = athlete
    _manual(subject)

    with use_subject(subject):
        key = _rows(tools.recent_activities())[0]["activity_key"]
        first_id = _result_id(athlete_id, key)
        _report(key, session_rpe=9, notes="before the rebuild")

    with use_athlete(athlete_id), open_session() as s:
        s.execute(select(RawActivity)).scalars().one().processed = False
        s.flush()
        assert SyncService(s).retransform() == {"transformed": 1, "transform_failed": 0}

    with use_subject(subject):
        after = _rows(tools.recent_activities())[0]
        # THE CONTROL: the transform really did re-mint the analytics row…
        assert _result_id(athlete_id, key) != first_id
        # …and the durable handle is the same string it was before.
        assert after["activity_key"] == key

        detail = tools.activity_detail(key)
        assert detail["activity_key"] == key
        assert detail["session_report"]["session_rpe"] == 9

        # The stale analytics id no longer resolves; the key still writes.
        with pytest.raises(CoachReadError):
            tools.activity_detail(first_id)
        assert _report(key, feel=4)["recorded"] is True


# ── acceptance 3: wrong-tenant and ambiguous handles fail without mutation ───


def test_another_athletes_activity_key_is_absent_and_writes_nothing(athlete_with_race):
    """RLS answers this one: a key belonging to another athlete is not forbidden,
    it is invisible — so every surface refuses it as unknown, and the other
    athlete's row is untouched."""
    subject, _ = athlete_with_race
    other_id = provision_user(OTHER)
    _garmin(other_id, key="8800112233")

    with use_subject(subject):
        with pytest.raises(CoachReadError):
            tools.activity_detail("8800112233")
        with pytest.raises(SessionReportError):
            _report("8800112233", session_rpe=7)
        with pytest.raises(ManualLogError):
            tools.delete_logged_activity("8800112233")

    with use_athlete(other_id), open_session() as s:
        assert s.execute(select(RawActivity)).scalars().one().provider_activity_id == "8800112233"
        assert s.execute(select(SessionReport)).scalars().all() == []


def test_an_ambiguous_analytics_id_prefix_is_refused_not_guessed(athlete):
    subject, athlete_id = athlete
    with use_athlete(athlete_id), open_session() as s:
        for n, key in ((1, "amb-1"), (2, "amb-2")):
            raw = RawActivity(provider="garmin", provider_activity_id=key,
                              raw_data={}, generated_by="test", processed=True)
            s.add(raw)
            s.flush()
            s.add(ActivityResult(
                id=uuid.UUID(f"abcd0000-{n}{n}{n}{n}-4111-8111-00000000000{n}"),
                raw_activity_id=raw.id, sport_type=SportType.RUN,
                started_at=dt.datetime(2026, 7, 1 + n, 9, 0, tzinfo=dt.UTC),
                duration_minutes=40, generated_by="test", data_tier="full",
            ))

    with use_subject(subject):
        with pytest.raises(CoachReadError, match="not found"):
            tools.activity_detail("abcd0000")
        # The unambiguous continuation still resolves, and so does each key.
        assert tools.activity_detail("abcd0000-1111")["activity_key"] == "amb-1"
        assert tools.activity_detail("abcd0000-2222")["activity_key"] == "amb-2"
        assert "id" not in tools.activity_detail("amb-2")


def test_a_key_two_providers_both_claim_is_refused(athlete):
    """Uniqueness is (athlete, provider, provider_activity_id), so one athlete CAN
    hold the same string under two providers. The resolver refuses rather than
    picks — and never falls through to the id space to repair it."""
    _, athlete_id = athlete
    with use_athlete(athlete_id), open_session() as s:
        for provider in ("garmin", "wahoo"):
            raw = RawActivity(provider=provider, provider_activity_id="55501",
                              raw_data={}, generated_by="test", processed=True)
            s.add(raw)
            s.flush()
            s.add(ActivityResult(
                raw_activity_id=raw.id, sport_type=SportType.BIKE,
                started_at=dt.datetime(2026, 7, 3, 9, 0, tzinfo=dt.UTC),
                duration_minutes=60, generated_by="test", data_tier="full",
            ))
        s.flush()
        assert resolve_activity(s, "55501") is None


def test_a_key_whose_raw_has_no_analytics_row_is_not_repaired_by_a_prefix_match(athlete):
    """A raw the transform has not produced a result for (a superseded self-report,
    or one not yet processed) is "no analytics row", which is a different answer
    from "unknown handle" — and must not be answered by trying the other id space."""
    _, athlete_id = athlete
    with use_athlete(athlete_id), open_session() as s:
        s.add(RawActivity(provider="garmin", provider_activity_id="untransformed",
                          raw_data={}, generated_by="test", processed=False))
        s.flush()
        assert resolve_activity(s, "untransformed") is None
        assert resolve_activity(s, "") is None


# ── acceptance 4: existing links survive ─────────────────────────────────────


