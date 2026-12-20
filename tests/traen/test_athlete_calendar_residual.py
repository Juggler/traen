"""The residual process clocks, on the athlete's calendar (issue #282).

#206 converted the agent tool adapters and narrowed `pyproject.toml`'s TID251
waiver from `traen/**` to an explicit list, so that deleting an entry is how the
next conversion proves itself. #256 took `traen/analytics/**` off as a glob. This
file is the proof for everything that was left: the threshold-pipeline horizon,
the analytics windows, the dashboard/owner reads and the coach
store. (Plan id minting went with the season-plan writer, WP29 step 6c.)

**How every test here is written, and why** (the rule
`tests/traen/app/test_tool_athlete_calendar.py` made structural, applied to the
second half of the same job):

- The PROCESS zone is pinned to UTC (`utc_process_zone`, autouse) so it can never
  accidentally agree with the zone under test. A converted call that still reads
  the host answers UTC and fails by construction.
- The clock is frozen with `time_machine` at an instant where the athlete's
  calendar and UTC's disagree. That band is the only place the defect is visible,
  and a UTC CI runner at an arbitrary hour cannot see it otherwise.
- Expectations go through `athlete_today()` / `athlete_day()` or through literal
  instants computed from the zone — never `date.today()`, which passes for ~22
  hours a day and is not a test of the boundary.

Zones are chosen for their offsets, and none of them is CET: `Pacific/Kiritimati`
(+14, the extreme positive), `Pacific/Midway` (−11, the extreme negative),
`America/New_York` (−04, the negative-offset case `normalise_as_of`'s docstring
names) and `Pacific/Auckland` (whose DST starts on 2026-09-27, a 23-hour day).

The frozen instants are picked so the boundaries land on real seams: 2026-09-06 is
a **Sunday** (2026-W36) and 2026-09-07 is a **Monday** (2026-W37), so a +14
athlete at midday UTC is in the next ISO WEEK, not merely the next day.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
import time_machine

import traen.timezone as tzmod
from traen.timezone import athlete_day, athlete_today, use_athlete_zone

KIRITIMATI = "Pacific/Kiritimati"  # UTC+14 — the athlete is a day AHEAD of UTC
MIDWAY = "Pacific/Midway"  # UTC−11 — the athlete is a day BEHIND UTC
NEW_YORK = "America/New_York"  # UTC−04 in September
AUCKLAND = "Pacific/Auckland"  # +12/+13 — DST starts 2026-09-27


@pytest.fixture(autouse=True)
def utc_process_zone(monkeypatch):
    """Pin the PROCESS zone to UTC for every test in this file.

    Without it a green run proves nothing on a UTC host: the athlete zone and the
    fallback would coincide and a call still reading `local_zone()` would pass.
    With it, any answer on the UTC calendar is a failure by construction."""
    monkeypatch.setattr(tzmod, "local_zone", lambda: dt.timezone.utc)


def _at(instant: str):
    """Freeze the clock at an ISO UTC instant (`tick=False` — a day key must not
    move underneath an assertion)."""
    return time_machine.travel(dt.datetime.fromisoformat(instant).replace(tzinfo=dt.UTC), tick=False)


# ═══════════════════════════════════════════════════════════════════════════
# 1. The pipeline horizon — `zones_view.normalise_as_of`
#
# This is the bridge #206 recorded and deliberately did not convert: a DAY on the
# athlete's calendar becoming a BOUND over `UTCDateTime` columns. Every threshold
# read in the product goes through it.
# ═══════════════════════════════════════════════════════════════════════════


def test_the_horizon_ends_the_athletes_day_east_of_utc():
    """At midday UTC a +14 athlete is already on the NEXT day, and the bound is
    the instant that day ends — 09:59:59.999999Z on their date, not 23:59:59 on
    anyone's."""
    from traen.analytics.zones_view import normalise_as_of

    with _at("2026-09-06T12:00:00"), use_athlete_zone(KIRITIMATI):
        assert athlete_today() == dt.date(2026, 9, 7)
        assert normalise_as_of(None) == dt.datetime(2026, 9, 7, 9, 59, 59, 999999)


def test_the_horizon_ends_the_athletes_day_west_of_utc():
    """The mirror: at 05:00Z a −11 athlete is still on the PREVIOUS day, and the
    bound reaches forward into UTC's next day to close it."""
    from traen.analytics.zones_view import normalise_as_of

    with _at("2026-09-06T05:00:00"), use_athlete_zone(MIDWAY):
        assert athlete_today() == dt.date(2026, 9, 5)
        assert normalise_as_of(None) == dt.datetime(2026, 9, 6, 10, 59, 59, 999999)


def test_the_horizon_does_not_hide_the_athletes_own_evening_session():
    """The defect `normalise_as_of`'s docstring names, executed.

    19:30 in New York on the 6th is 23:30Z on the 6th. Stamping `time.max` on the
    local day-number bounded the read at 23:59:59.999999 *UTC*, so the athlete's
    own evening session sat 30 minutes inside — and anything after 20:00 local
    sat OUTSIDE — until UTC caught up. The converted bound closes their day where
    it actually ends."""
    from traen.analytics.zones_view import normalise_as_of

    session_instant = dt.datetime(2026, 9, 6, 23, 30)  # naive UTC, as stored
    with _at("2026-09-06T23:00:00"), use_athlete_zone(NEW_YORK):
        assert athlete_today() == dt.date(2026, 9, 6)
        horizon = normalise_as_of(None)
        assert horizon == dt.datetime(2026, 9, 7, 3, 59, 59, 999999)
        assert session_instant <= horizon
        # What it replaced, and why the session was invisible.
        assert session_instant > dt.datetime.combine(dt.date(2026, 9, 6), dt.time.max) - dt.timedelta(minutes=30)


def test_an_explicit_as_of_day_is_converted_through_the_zone_too():
    """An explicit `--as-of` is a day on the ATHLETE'S calendar, so it gets the
    same treatment as today. A deterministic historical read stays deterministic:
    the same day and zone always produce the same instant."""
    from traen.analytics.zones_view import normalise_as_of

    with use_athlete_zone(MIDWAY):
        got = normalise_as_of(dt.date(2026, 3, 1))
    assert got == dt.datetime(2026, 3, 2, 10, 59, 59, 999999)
    assert got != dt.datetime.combine(dt.date(2026, 3, 1), dt.time.max)


def test_an_explicit_instant_is_passed_through_untouched():
    """A caller that resolved its own bound owns it — `app/tools/reads.py`'s
    `_anchor_horizon` hands one in already converted, and converting it twice
    would move it. An aware value is normalised to naive UTC, nothing more."""
    from traen.analytics.zones_view import normalise_as_of

    naive = dt.datetime(2026, 9, 7, 9, 59, 59, 999999)
    with use_athlete_zone(KIRITIMATI):
        assert normalise_as_of(naive) == naive
        assert normalise_as_of(naive.replace(tzinfo=dt.timezone.utc)) == naive


def test_the_horizon_crosses_a_dst_transition_with_each_days_own_offset():
    """Auckland's DST starts on 2026-09-27, making that local day 23 hours long.

    Two consecutive days therefore end 23 hours apart, not 24 — which a fixed
    offset captured once at the start of a window cannot produce. This is the
    property `utc_bounds_for_local_days` exists for, asserted where the pipeline
    consumes it."""
    from traen.analytics.zones_view import normalise_as_of

    with use_athlete_zone(AUCKLAND):
        before = normalise_as_of(dt.date(2026, 9, 26))
        after = normalise_as_of(dt.date(2026, 9, 27))
    assert before == dt.datetime(2026, 9, 26, 11, 59, 59, 999999)
    assert after == dt.datetime(2026, 9, 27, 10, 59, 59, 999999)
    assert after - before == dt.timedelta(hours=23)


# ═══════════════════════════════════════════════════════════════════════════
# 2. The chat framing's "today" line
# ═══════════════════════════════════════════════════════════════════════════


# ═══════════════════════════════════════════════════════════════════════════
# 5. Analytics windows over stored instants (DB-backed)
# ═══════════════════════════════════════════════════════════════════════════


def _seed_activity(
    session,
    started_at: dt.datetime,
    *,
    key: str,
    sport=None,
    intent: str = "endurance",
    distance_km: float = 10.0,
    duration_minutes: float = 60.0,
):
    """One synced session at a UTC instant, stored naive-UTC exactly as the sync
    writes it. Classified and full-tier so the benchmark filters admit it."""
    from traen.db.models import ActivityResult, RawActivity
    from traen.enums import SportType

    raw = RawActivity(
        id=uuid.uuid4(), provider="garmin", provider_activity_id=key,
        raw_data={}, generated_by="test", processed=True,
    )
    session.add(raw)
    session.flush()
    result = ActivityResult(
        id=uuid.uuid4(), raw_activity_id=raw.id, sport_type=sport or SportType.RUN,
        started_at=started_at.replace(tzinfo=None), duration_minutes=duration_minutes,
        distance_km=distance_km, load_score=60.0, generated_by="test", data_tier="full",
        session_intent={"primary": intent},
    )
    session.add(result)
    session.flush()
    return raw, result


def test_benchmarks_date_the_last_session_on_the_athletes_calendar(db_session):
    """`days_since_last_session` and the coverage weeks were counted between a
    naive HOST clock and a naive-UTC column. A session at 11:00Z on the 6th is
    01:00 local on the 7th for a +14 athlete — their today, and their ISO week
    2026-W37 — while the host reads it as yesterday, in W36."""
    from traen.analytics.benchmarks import get_benchmarks

    with _at("2026-09-06T12:00:00"), use_athlete_zone(KIRITIMATI):
        _seed_activity(db_session, dt.datetime(2026, 9, 6, 11, 0), key="tz-bench-1")
        db_session.flush()
        result = get_benchmarks(db_session, sport="run", lookback_weeks=12)
        today = athlete_today()

    assert today == dt.date(2026, 9, 7)
    assert result.sessions_analyzed == 1
    assert result.days_since_last_session == 0
    assert result.window.endswith("to 2026-09-07)")
    assert "2026-06-15" in result.window  # 12 weeks before the athlete's today


def test_the_benchmark_window_opens_at_the_athletes_local_midnight(db_session):
    """The lower bound is the instant the first local day OPENS. A session in the
    first hour of that day is inside the window for a −11 athlete; a naive
    host-local `now()` minus twelve weeks put the bound elsewhere entirely."""
    from traen.analytics.benchmarks import get_benchmarks

    with _at("2026-09-06T05:00:00"), use_athlete_zone(MIDWAY):
        first_local_day = athlete_today() - dt.timedelta(weeks=12)
        assert first_local_day == dt.date(2026, 6, 13)
        # 00:30 local on the first day of the window = 11:30Z, same date here.
        _seed_activity(db_session, dt.datetime(2026, 6, 13, 11, 30), key="tz-bench-2")
        # 23:30 local the day BEFORE it = 10:30Z on the 13th — outside.
        _seed_activity(db_session, dt.datetime(2026, 6, 13, 10, 30), key="tz-bench-3")
        db_session.flush()
        result = get_benchmarks(db_session, sport="run", lookback_weeks=12)

    assert result.sessions_analyzed == 1


def test_wellness_ends_its_window_on_the_athletes_today(db_session):
    """`WellnessObservation.date` is a DATE column — the athlete's own calendar —
    so the default window has to END on their today. On the host's it stopped a
    day short and the athlete's most recent night was simply absent."""
    from traen.analytics.wellness_view import get_wellness_view
    from traen.db.models import (
        WellnessEvidenceTier,
        WellnessMetric,
        WellnessObservation,
        WellnessSourceKind,
        WellnessStatus,
    )

    with _at("2026-09-06T12:00:00"), use_athlete_zone(KIRITIMATI):
        today = athlete_today()
        db_session.add(WellnessObservation(
            id=uuid.uuid4(), date=today, metric=WellnessMetric.RESTING_HR,
            value=48.0, unit="bpm", status=WellnessStatus.OBSERVED,
            source_kind=WellnessSourceKind.DIRECT_SENSOR_ESTIMATE,
            evidence_tier=WellnessEvidenceTier.PRIMARY_OBSERVED,
            source_endpoint="test",
        ))
        db_session.flush()
        result = get_wellness_view(db_session, days=28, metrics=["resting_hr"])

    assert today == dt.date(2026, 9, 7)
    assert result is not None
    # The window ENDS on the athlete's today, so their most recent night is the
    # newest day in it. On the host's calendar the window stopped a day short and
    # this row was simply absent.
    assert max(d.date for d in result.days) == today
    observed = [d for d in result.days if d.observation_status.get("resting_hr") == "observed"]
    assert [d.date for d in observed] == [today]


def test_the_duration_curve_lookback_opens_at_the_athletes_local_midnight(db_session):
    """The peak-effort window used a naive HOST-local `datetime.now()` against a
    naive-UTC column. Its bound is now the instant the first athlete-local day
    opens, so a peak recorded in that day's first hour counts and one from the
    evening before does not."""
    from traen.analytics.duration_curve import get_duration_curve
    from traen.db.models import PeakEffort
    from traen.enums import SportType

    def _peak(result, value: float, recorded_at: dt.datetime) -> None:
        db_session.add(PeakEffort(
            id=uuid.uuid4(), activity_result_id=result.id, sport_type=SportType.BIKE,
            duration_seconds=300, distance_meters=None, value=value, effort_type="power",
            recorded_at=recorded_at.replace(tzinfo=None),
        ))

    with _at("2026-09-06T05:00:00"), use_athlete_zone(MIDWAY):
        first_local_day = athlete_today() - dt.timedelta(weeks=12)
        _, inside = _seed_activity(
            db_session, dt.datetime(2026, 6, 13, 11, 30), key="tz-dc-in", sport=SportType.BIKE
        )
        _, outside = _seed_activity(
            db_session, dt.datetime(2026, 6, 13, 10, 30), key="tz-dc-out", sport=SportType.BIKE
        )
        _peak(inside, 250.0, dt.datetime(2026, 6, 13, 11, 30))
        _peak(outside, 400.0, dt.datetime(2026, 6, 13, 10, 30))
        db_session.flush()
        result = get_duration_curve(db_session, sport="bike", lookback_weeks=12)

    assert first_local_day == dt.date(2026, 6, 13)
    assert result is not None
    assert f"({first_local_day.isoformat()} to 2026-09-05)" in result.coverage
    # The 400 W peak is the evening BEFORE the window's first local day.
    assert [row["best_power_w"] for row in result.rows] == [250]


def test_the_declaration_rescore_window_opens_at_the_athletes_local_midnight(db_session):
    """Declaring an anchor re-flags the recent Garmin rows of that sport for a
    deterministic rebuild. The window is the last N of the ATHLETE'S days, so its
    bound is the instant the first of them opens — stamping `tzinfo=utc` onto a
    local day-number put it up to a day away and either missed the oldest day it
    promised or reached into one it did not."""
    from traen.analytics.threshold_state.declare import RESCORE_WINDOW_DAYS, record_declared_candidate
    from traen.db.models import AnchorId, AnchorSport, RawActivity
    from traen.enums import SportType

    with _at("2026-09-06T05:00:00"), use_athlete_zone(MIDWAY):
        first_local_day = athlete_today() - dt.timedelta(days=RESCORE_WINDOW_DAYS)
        opens_at = dt.datetime.combine(first_local_day, dt.time.min)
        # 00:30 and 23:30 LOCAL on either side of that midnight, in UTC.
        raw_in, _ = _seed_activity(
            db_session, opens_at + dt.timedelta(hours=11, minutes=30), key="tz-rescore-in",
            sport=SportType.BIKE,
        )
        raw_out, _ = _seed_activity(
            db_session, opens_at + dt.timedelta(hours=10, minutes=30), key="tz-rescore-out",
            sport=SportType.BIKE,
        )
        db_session.flush()
        record_declared_candidate(
            db_session, via="test_fixture", sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP,
            value=250.0, source_date=athlete_today(), protocol_id="ftp_20min",
        )
        db_session.flush()
        flags = {
            r.provider_activity_id: r.processed
            for r in db_session.query(RawActivity).all()
        }

    assert flags["tz-rescore-in"] is False  # inside the athlete's window
    assert flags["tz-rescore-out"] is True  # the evening before it


# ═══════════════════════════════════════════════════════════════════════════
# 6. The dashboard's own reads
# ═══════════════════════════════════════════════════════════════════════════


@pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)
def test_the_dashboard_snapshot_is_anchored_on_the_athletes_day(monkeypatch):
    """`/api/snapshot`'s whole calendar hangs off one date, and it was resolved a
    line ABOVE `use_athlete` — the scope that installs the athlete's zone — so it
    was structurally the server's day (#206's shape 2). The assertion is on the
    `as_of` the builder actually receives."""
    from traen.app import rest
    from traen.db.context import DEFAULT_ATHLETE_ID
    from traen.pages import dashboard as dashboard_mod

    seen: dict[str, object] = {}

    def _fake_build(session, *, as_of, generated_at, **kwargs):
        seen["as_of"] = as_of
        seen["generated_at"] = generated_at

        class _Snap:
            def model_dump(self, mode="json"):
                return {"views": {}}  # a snapshot's shape: the route adds the coach's cost card to its views

        return _Snap()

    monkeypatch.setattr(dashboard_mod, "build_dashboard_snapshot", _fake_build)
    with _at("2026-09-06T12:00:00"), use_athlete_zone(KIRITIMATI):
        rest.snapshot(athlete_id=DEFAULT_ATHLETE_ID)

    assert seen["as_of"] == dt.date(2026, 9, 7)
    # The stamp stays a UTC INSTANT — when the read happened is not a calendar
    # question, and #206 drew that line deliberately.
    assert seen["generated_at"] == dt.datetime(2026, 9, 6, 12, 0, tzinfo=dt.timezone.utc)


@pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)
def test_the_today_read_is_anchored_on_the_athletes_day(monkeypatch):
    """`/api/today` decides which week is current and which sessions are today's — the
    same date the snapshot test above pins, on the read the app now opens on."""
    from traen.app import rest
    from traen.app.web_auth import Identity
    from traen.db.context import DEFAULT_ATHLETE_ID
    from traen.pages import dashboard as dashboard_mod
    from traen.schemas.dashboard import TodayPayload

    seen: dict[str, object] = {}

    def _fake_build(session, *, as_of, generated_at, **kwargs):
        seen["as_of"] = as_of
        seen["generated_at"] = generated_at

        return TodayPayload(generated_at=generated_at)

    monkeypatch.setattr(dashboard_mod, "build_today_payload", _fake_build)
    with _at("2026-09-06T12:00:00"), use_athlete_zone(KIRITIMATI):
        rest.today(identity=Identity(subject="calendar@example.invalid", athlete_id=DEFAULT_ATHLETE_ID))

    assert seen["as_of"] == dt.date(2026, 9, 7)
    assert seen["generated_at"] == dt.datetime(2026, 9, 6, 12, 0, tzinfo=dt.timezone.utc)


def test_an_activitys_week_on_the_detail_page_is_the_athletes_week(db_session, monkeypatch):
    """The planned-vs-executed panel asked the plan for `started_at.date()`'s ISO
    week. A 22:30-local Sunday session is the next UTC day and the next UTC WEEK,
    so the panel looked up a week the session is not in and rendered nothing."""
    from traen.enums import SportType
    from traen.pages import build as pages_build

    seen: dict[str, object] = {}

    import traen.analytics.execution as execution_mod

    build_selected = execution_mod.build_activity_execution_report

    def _selected_report(session, activity, *, as_of):
        seen["as_of"] = as_of
        return build_selected(session, activity, as_of=as_of)

    def _canonical_match(session, *, iso_week):
        seen["iso_week"] = iso_week
        raise RuntimeError("no plan — the week is what this test is about")

    # Execute the real selected-activity path through its canonical matching
    # boundary: the page is handed athlete-today (`traen.pages.cache.serve_page`
    # resolves it in the athlete's scope) and the reader resolves the week.
    monkeypatch.setattr(execution_mod, "build_activity_execution_report", _selected_report)
    monkeypatch.setattr(execution_mod, "get_week_execution_summary", _canonical_match)

    with _at("2026-09-07T12:00:00"), use_athlete_zone(KIRITIMATI):
        # 2026-09-06 11:00Z is Monday 2026-09-07 01:00 local — W37, not W36.
        _, activity = _seed_activity(
            db_session, dt.datetime(2026, 9, 6, 11, 0), key="tz-detail-1", sport=SportType.RUN
        )
        db_session.flush()
        assert athlete_day(activity.started_at) == dt.date(2026, 9, 7)
        assert pages_build._execution_report_for(db_session, activity, as_of=athlete_today()) is None

    assert seen["iso_week"] == "2026-W37"
    assert seen["as_of"] == dt.date(2026, 9, 8)
