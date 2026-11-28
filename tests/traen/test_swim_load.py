"""A swim's load is its full time times one constant (WORKLOG D146, E-S107), end to end.

Every swim path takes ``traen/swim_load.py``: a Garmin recording the longer of its elapsed
and timer seconds, unrounded, a self-report its logged minutes. Pace, CSS, moving time,
heart rate, an RPE, a swim report and a stated load move none of them; what a payload
states stays stored.

Every number is synthetic: one CSS of 1:40 per 100 m (1.0 m/s) dated ``CSS_DAY``. The
constant's value is pinned in one test; every other expectation derives from it.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
from sqlalchemy import select, update

import traen.timezone as tz
from tests.traen.activity_fixtures import add_raw
from tests.traen.candidate_fixtures import add_candidate
from tests.traen.mcp_calls import mcp_call
from tests.traen.transformers.fit_factory import make_run_fit_data
from traen.analytics.swim_css import resolve_css_seconds_per_100m
from traen.analytics.zones_view import build_threshold_dict
from traen.app.mcp.toolspec import description_for, schema_for
from traen.app.tools import iter_tools
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import (
    ActivityResult,
    AnchorId,
    AnchorSport,
    RawActivity,
)
from traen.db.session import get_engine, open_session, session_scope
from traen.db.tenancy import provision_user
from traen.enums import LoadBasis
from traen.rpe import SESSION_RPE_TABLE
from traen.schemas.manual_activity import ManualActivityLog
from traen.schemas.swim_report import SwimReport, SwimSet
from traen.swim_load import SWIM_TSS_PER_HOUR, swim_load
from traen.sync.manual import log_manual_activity
from traen.sync.service import SyncService
from traen.transformers import garmin, intent_knn
from traen.transformers.garmin import GarminTransformer

pytestmark = pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)

#: 1:40 per 100 m, in m/s: ``build_threshold_dict``'s canonical unit.
CSS_SPEED = 1.0
#: The day the athlete's first CSS is dated: a swim before it has no CSS to be read against.
CSS_DAY = dt.date(2026, 7, 1)
SWIM_DAY = dt.date(2026, 7, 9)
BEFORE_CSS = dt.date(2026, 6, 20)
#: An hour's load: round-hour fixtures read this directly.
HOUR = SWIM_TSS_PER_HOUR


@pytest.fixture(autouse=True)
def _utc_zone(monkeypatch):
    """Pin the athlete's calendar to UTC, so a swim's day (the day its CSS is read on) is
    the date written here on any host."""
    monkeypatch.setattr(tz, "local_zone", lambda: dt.timezone.utc)


@pytest.fixture()
def engine():
    """The test database, for a test that calls the transform and the log itself, in the default
    athlete's scope it names (the module runs fail-closed for ``_mcp``, which enters its own)."""
    engine = get_engine()
    with use_athlete(DEFAULT_ATHLETE_ID):
        yield engine


def _seed_css(session, *, speed: float = CSS_SPEED, day: dt.date = CSS_DAY) -> None:
    add_candidate(session, AnchorSport.SWIMMING, AnchorId.CSS, speed, "m/s", day, derivation_method="test fixture",
                  evidence_ref={"declared_via": "test_fixture", "test_protocol_id": "css_400_200"})
    session.flush()


def _swim(*, timer: float = 3600.0, distance: float | None = 3000.0, **extra) -> dict:
    """A Garmin listing row of a pool swim."""
    payload = {
        "activityName": "Pool Swim", "startTimeGMT": "2026-07-09 07:00:00", "lapCount": 1,
        "activityType": {"typeKey": "lap_swimming"}, "duration": timer, **extra,
    }
    if distance is not None:
        payload["distance"] = distance
    return payload


def _transform(payload: dict, metrics: dict | None = None, *, stream: bool = False, detail: dict | None = None):
    fit = make_run_fit_data(duration_s=int(payload["duration"]), distance_m=2000.0) if stream else None
    return GarminTransformer().transform(payload, metrics or {}, fit_data=fit, detail_data=detail)


def _garmin_swim(session, key: str, *, day: dt.date, detail: dict | None = None, **summary) -> ActivityResult:
    """A summary-only pool swim (one lap, no stream), transformed as a sync transforms it."""
    payload = {**_swim(**summary), "activityId": key, "startTimeGMT": f"{day.isoformat()} 07:00:00"}
    result = SyncService(session).transform_one(add_raw(session, key=key, raw_data=payload, detail_data=detail,
                                                        processed=False))
    assert result is not None
    return result


def _raw(session, key: str) -> RawActivity:
    return session.execute(select(RawActivity).where(RawActivity.provider_activity_id == key)).scalar_one()


def _swim_log(*, day: dt.date = SWIM_DAY, minutes: int = 60, **fields) -> ManualActivityLog:
    return ManualActivityLog.model_validate(
        {"sport": "swim", "title": "Pool swim", "date": day, "duration_minutes": minutes, "source": "mcp", **fields}
    )


def _stored(session, key: str) -> ActivityResult:
    return session.execute(
        select(ActivityResult).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
        .where(RawActivity.provider_activity_id == key)
    ).scalar_one()


def _ten_by_hundred(*, css_seconds_per_100m: float | None) -> SwimReport:
    """10 x 100 on 2:00 holding 1:30: 1000 m in 30 minutes, every number stated."""
    return SwimReport(
        text="10x100 on 2:00 holding 1:30", pool_length_m=25, total_minutes=30,
        css_seconds_per_100m=css_seconds_per_100m, confirmed=True,
        sets=[SwimSet(order=1, label="10x100", intent="work", reps=10, rep_distance_m=100, rep_seconds=90,
                      send_off_seconds=120, stated=["rep_distance_m", "rep_seconds", "send_off_seconds"])],
    )


# ── the rule ─────────────────────────────────────────────────────────────────


def test_the_rate_is_fifty_per_elapsed_hour_with_no_cap():
    """The one test that pins the number (E-S107), with the science review's two examples: timer
    45:00 of 46:00 elapsed, and a timer of 6 min in a 78-min session, which is not capped."""
    assert SWIM_TSS_PER_HOUR == 50.0
    assert swim_load(3600.0) == 50.0
    assert _transform(_swim(timer=2700.0, elapsedDuration=2760.0)).load_score == 38.3
    assert _transform(_swim(timer=360.0, elapsedDuration=4680.0)).load_score == 65.0


def test_the_rate_is_friels_rpe_4_row():
    """E-S107: the constant is Friel's session table at RPE 4 (E-S108: TSS per hour, read at source)."""
    assert SESSION_RPE_TABLE[4] == SWIM_TSS_PER_HOUR


def test_seconds_in_load_out_to_one_decimal():
    assert swim_load(1800.0) == round(0.5 * HOUR, 1)
    assert swim_load(2730.0) == round(2730.0 / 3600.0 * HOUR, 1)
    assert swim_load(0.0) == 0.0


# ── a Garmin recording ───────────────────────────────────────────────────────


@pytest.mark.parametrize("stream", [False, True], ids=["summary", "stream"])
@pytest.mark.parametrize(
    "timer, elapsed, scored",
    [
        (2700.0, 3600.0, 3600.0),  # the wall rests and pauses count
        (2700.0, 2730.0, 2730.0),  # unrounded: 45:30 rounds to 46 whole minutes
        (2730.0, None, 2730.0),  # no elapsed time: the timer, unrounded too
        (3600.0, 1800.0, 3600.0),  # an elapsed time below the timer is never taken
        (3600.0, 0.0, 3600.0),
        (3600.0, True, 3600.0),  # a flag is no duration
    ],
)
def test_a_recorded_swim_scores_the_longer_of_elapsed_and_timer(stream, timer, elapsed, scored):
    extra = {} if elapsed is None else {"elapsedDuration": elapsed}
    result = _transform(_swim(timer=timer, **extra), {"css": CSS_SPEED}, stream=stream)
    assert (result.load_score, result.load_basis) == (swim_load(scored), LoadBasis.DURATION)
    assert result.intensity_ratio is None


@pytest.mark.parametrize("stream", [False, True], ids=["summary", "stream"])
@pytest.mark.parametrize(
    "extra, metrics",
    [
        ({}, {}),
        ({}, {"css": CSS_SPEED}),
        ({"distance": 5400.0}, {"css": CSS_SPEED}),  # half as fast again as CSS
        ({"distance": 800.0}, {"css": CSS_SPEED}),
        ({"distance": None}, {"css": CSS_SPEED}),
        ({"movingDuration": 1500.0}, {"css": CSS_SPEED}),  # never the moving time
        ({"movingDuration": 5000.0}, {"css": CSS_SPEED}),
        ({"averageHR": 168.0}, {"css": CSS_SPEED, "lthr_bike": 165, "lthr_run": 170, "resting_hr": 48}),
    ],
)
def test_pace_css_moving_time_and_heart_rate_never_move_a_swim(stream, extra, metrics):
    result = _transform(_swim(**extra), metrics, stream=stream)
    assert (result.load_score, result.load_basis) == (HOUR, LoadBasis.DURATION)


@pytest.mark.parametrize(
    "elapsed, scored",
    [
        (2_760_000.0, 2400.0),  # 46 min handed over in milliseconds
        (43_200.5, 2400.0),
        (float("inf"), 2400.0),
        (float("nan"), 2400.0),
        (43_200.0, 43_200.0),  # the bound itself
        (42_840.0, 42_840.0),  # 11.9 h
        (4680.0, 4680.0),
    ],
    ids=["milliseconds", "over 12 h", "infinite", "nan", "12 h", "11.9 h", "78 min"],
)
@pytest.mark.parametrize("stream", [True, False], ids=["stream", "summary"])
def test_an_elapsed_time_past_the_sanity_bound_is_not_a_swims_clock(stream, elapsed, scored):
    result = _transform(_swim(timer=2400.0, elapsedDuration=elapsed), stream=stream)
    assert (result.load_score, result.load_basis) == (swim_load(scored), LoadBasis.DURATION)


def test_six_minutes_of_timer_in_seventy_eight_still_score_sixty_five():
    assert _transform(_swim(timer=360.0, elapsedDuration=4680.0)).load_score == 65.0


def test_a_swim_with_no_css_has_no_class():
    """Without a CSS a summary swim has no pace to read and its flat load measures no intensity,
    so it is unclassified, as the anchor line says (29b's D-1 and Must 2, E-S153)."""
    result = GarminTransformer().transform(_swim(timer=2700.0, distance=2000.0, averageHR=135.0), {})
    assert result.session_intent["primary"] == "unclassified"


def test_a_swim_with_no_timer_scores_its_elapsed_time():
    assert _transform(_swim(timer=0.0, elapsedDuration=1800.0)).load_score == swim_load(1800.0)


def test_a_swim_with_no_clock_at_all_has_no_load():
    result = _transform(_swim(timer=0.0))
    assert (result.load_score, result.load_basis) == (None, None)


def test_the_detail_fills_an_elapsed_time_the_listing_lacks_and_never_replaces_one():
    detail = {"summaryDTO": {"elapsedDuration": 3600.0}}
    assert _transform(_swim(timer=2700.0), detail=detail).load_score == HOUR
    assert _transform(_swim(timer=2700.0, elapsedDuration=2760.0), detail=detail).load_score == swim_load(2760.0)


def test_only_the_load_uses_the_elapsed_time():
    plain = _transform(_swim(timer=2700.0, movingDuration=2400.0))
    paused = _transform(_swim(timer=2700.0, movingDuration=2400.0, elapsedDuration=3600.0))
    assert paused.load_score > plain.load_score
    for field in ("duration_minutes", "avg_pace", "distance_km", "moving_duration_s", "data_tier", "session_intent"):
        assert getattr(paused, field) == getattr(plain, field), field
    assert paused.duration_minutes == 45


@pytest.mark.parametrize("stream", [False, True], ids=["summary", "stream"])
@pytest.mark.parametrize(
    "type_key, metrics",
    [
        ("running", {"threshold_speed": 4.0}),
        ("running", {"lthr_run": 170, "resting_hr": 48}),
        ("running", {}),
        ("cycling", {"ftp": 250}),
        ("cycling", {"lthr_bike": 165, "resting_hr": 48}),
        ("cycling", {}),
        ("strength_training", {}),
        ("yoga", {}),
    ],
)
def test_an_elapsed_time_moves_no_other_sport(stream, type_key, metrics):
    payload = {**_swim(timer=2700.0, distance=9000.0, averageHR=140.0, avgPower=190.0),
               "activityType": {"typeKey": type_key}}
    plain = _transform(payload, metrics, stream=stream)
    paused = _transform({**payload, "elapsedDuration": 4000.0}, metrics, stream=stream)
    assert (paused.load_score, paused.load_basis) == (plain.load_score, plain.load_basis)
    assert paused.session_intent == plain.session_intent


# ── the label does not move with the load ────────────────────────────────────

#: A summary swim with an average HR, by CSS, timer minutes and Garmin's moving share of the
#: timer: main's label at 0.65, 0.8, 1.0 and 1.11 of CSS over the moving time (r recovery,
#: e endurance), computed on 11d8b3143. Without a CSS a summary swim is unclassified (u) since
#: 29b (D-1, Must 2, E-S153): it used to read its duration alone.
LABELS_BEFORE_THE_FLAT_LOAD = {
    (None, 45, None): "uuuu", (None, 45, 0.7): "uuuu", (None, 45, 1.0): "uuuu",
    (None, 55, None): "uuuu", (None, 55, 0.7): "uuuu", (None, 55, 1.0): "uuuu",
    (None, 75, None): "uuuu", (None, 75, 0.7): "uuuu", (None, 75, 1.0): "uuuu",
    (CSS_SPEED, 45, None): "rree", (CSS_SPEED, 45, 0.7): "rree", (CSS_SPEED, 45, 1.0): "rree",
    (CSS_SPEED, 55, None): "reee", (CSS_SPEED, 55, 0.7): "rree", (CSS_SPEED, 55, 1.0): "reee",
    (CSS_SPEED, 75, None): "eeee", (CSS_SPEED, 75, 0.7): "eeee", (CSS_SPEED, 75, 1.0): "eeee",
}
_SHAPES = [
    (css, minutes, moving, ratio, label)
    for (css, minutes, moving), labels in LABELS_BEFORE_THE_FLAT_LOAD.items()
    for ratio, label in zip((0.65, 0.8, 1.0, 1.11), labels, strict=True)
]


@pytest.mark.parametrize("css, minutes, moving, ratio, label", _SHAPES)
def test_a_recorded_swims_label_is_what_it_was_before_the_flat_load(css, minutes, moving, ratio, label):
    timer = minutes * 60.0
    extra = {"movingDuration": moving * timer} if moving else {}
    payload = _swim(timer=timer, distance=ratio * (moving or 1.0) * timer, averageHR=140.0, **extra)
    metrics = {"lthr_bike": 165, "lthr_run": 170, "resting_hr": 48, **({"css": css} if css else {})}
    result = _transform(payload, metrics)
    assert result.session_intent["primary"] == {"r": "recovery", "e": "endurance", "u": "unclassified"}[label]
    assert result.load_score == swim_load(timer)  # the gate's reading is never the load


@pytest.mark.parametrize("ratio, label", [(1.0, "endurance"), (1.11, "endurance"), (0.65, "recovery")])
def test_a_swims_label_reads_its_pace_and_does_not_move_with_its_elapsed_time(ratio, label):
    """45 min at CSS is endurance and the same clock at 0.65 of CSS recovery. Only elapsed time
    changed, the load passes the gate's 40 and neither label moves."""
    shape = {"timer": 2700.0, "distance": ratio * 2700.0, "averageHR": 140.0}
    metrics = {"css": CSS_SPEED, "lthr_run": 170}
    short = _transform(_swim(**shape), metrics)
    paused = _transform(_swim(**shape, elapsedDuration=4500.0), metrics)
    assert short.load_score < 40.0 < paused.load_score
    assert short.session_intent == paused.session_intent
    assert paused.session_intent["primary"] == label


def test_on_a_stream_the_volume_gate_is_handed_the_pace_reading_for_a_swim_and_a_runs_load_is_kept(monkeypatch):
    handed = {}
    real = garmin.classify_session_knn

    def spy(features, sport, **kwargs):
        handed[sport] = kwargs["load_score"]
        return real(features, sport, **kwargs)

    monkeypatch.setattr(garmin, "classify_session_knn", spy)
    swim = _transform(_swim(), {"css": CSS_SPEED}, stream=True)
    run = _transform({**_swim(), "activityType": {"typeKey": "running"}}, {"threshold_speed": 3.5}, stream=True)
    assert handed == {"swim": round((3000.0 / 3600.0) ** 3 * 100, 1), "run": run.load_score}
    assert swim.load_score == HOUR


def test_the_knn_is_handed_no_swim_load_and_a_different_load_changes_no_label(monkeypatch):
    """The load column is constant zero in every reference set, so it scales every neighbour alike
    and tells them nothing apart."""
    handed = []
    real = garmin.classify_session_knn

    def spy(features, sport, **kwargs):
        handed.append(features)
        return real(features, sport, **kwargs)

    monkeypatch.setattr(garmin, "classify_session_knn", spy)
    short = _transform(_swim(timer=2700.0, distance=2700.0), {"css": CSS_SPEED}, stream=True)
    paused = _transform(
        _swim(timer=2700.0, distance=2700.0, elapsedDuration=7200.0), {"css": CSS_SPEED}, stream=True
    )
    assert short.load_score != paused.load_score
    assert [vector[30] for vector in handed] == [0.0, 0.0]
    assert short.session_intent == paused.session_intent
    for load in (3.0, 5.2):  # log1p of a 19 and a 180 load: the neighbours' vote does not move
        moved = handed[0].copy()
        moved[30] = load
        assert intent_knn.knn_classify(moved, "swim") == intent_knn.knn_classify(handed[0], "swim")


# ── on Postgres, as a sync and a log write them ──────────────────────────────


@pytest.mark.parametrize("day", [SWIM_DAY, BEFORE_CSS], ids=["with-css", "before-the-first-css"])
def test_a_synced_swim_scores_its_elapsed_time_with_or_without_a_css(engine, day):
    with session_scope(engine) as session:
        _seed_css(session)
        result = _garmin_swim(
            session, "g-swim", day=day, timer=2700.0, detail={"summaryDTO": {"elapsedDuration": 3600.0}}
        )
        assert (result.load_score, result.load_basis) == (HOUR, LoadBasis.DURATION)
        assert result.duration_minutes == 45


@pytest.mark.parametrize("day", [SWIM_DAY, BEFORE_CSS], ids=["with-css", "before-the-first-css"])
@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"distance_km": 3.6},
        {"distance_km": 1.0},
        {"rpe": 2},
        {"distance_km": 1.5, "rpe": 9},
        {"avg_hr": 170},
        {"load_score": 130.0},
        {"load_score": 130.0, "load_basis": "explicit"},
        {"load_score": 20.0, "load_basis": "planned_session"},
        {"load_score": 34.5, "load_basis": "swim_report"},
        {"load_score": 57.9, "load_basis": "swim_totals"},
        {"load_score": 30.0, "load_basis": "rpe"},
        {"load_score": 35.0, "load_basis": "sport_default"},
    ],
)
def test_every_logged_swim_is_its_minutes_times_the_rate(engine, day, fields):
    with session_scope(engine) as session:
        _seed_css(session)
        answer = log_manual_activity(session, _swim_log(day=day, **fields))
        stored = _stored(session, answer.activity_key)
        assert (stored.load_score, stored.load_basis) == (HOUR, LoadBasis.DURATION)
        assert (answer.load_score, answer.load_basis) == (HOUR, "duration")
        assert f"load ≈ {HOUR:g} (duration)" in answer.display
        payload = _raw(session, answer.activity_key).raw_data
        # What was stated stays stored, unused.
        for name, value in fields.items():
            assert payload[name] == value, name


@pytest.mark.parametrize("frozen_css", [None, 100.0, 70.0])
def test_a_parsed_swim_with_a_total_scores_its_logged_minutes_not_its_sets(engine, frozen_css):
    """The sets swim 15 of the 30 logged minutes: the rests and the time on the deck count."""
    report = _ten_by_hundred(css_seconds_per_100m=frozen_css)
    with session_scope(engine) as session:
        _seed_css(session)
        answer = log_manual_activity(session, _swim_log(minutes=30, swim_report=report))
        stored = _stored(session, answer.activity_key)
        assert (stored.load_score, stored.load_basis) == (swim_load(1800.0), LoadBasis.DURATION)
        assert _raw(session, answer.activity_key).raw_data["swim_report"]["css_seconds_per_100m"] == frozen_css


@pytest.mark.parametrize("total, minutes, scored", [(None, 10, 1170.0), (None, 30, 1800.0), (15, 15, 900.0)])
def test_a_described_swim_with_no_total_scores_at_least_what_it_swam(engine, total, minutes, scored):
    """10 x 100 on 2:00 holding 1:30 is 19.5 minutes in the water, its nine rests included: the
    load's floor, and the load's alone."""
    report = _ten_by_hundred(css_seconds_per_100m=None).model_copy(update={"total_minutes": total})
    with session_scope(engine) as session:
        answer = log_manual_activity(session, _swim_log(minutes=minutes, swim_report=report))
        stored = _stored(session, answer.activity_key)
        assert (stored.load_score, stored.duration_minutes) == (swim_load(scored), minutes)
        assert stored.load_basis == LoadBasis.DURATION


def test_a_tick_a_log_and_a_recording_of_equal_minutes_score_alike(engine):
    with session_scope(engine) as session:
        recorded = _garmin_swim(session, "g-equal", day=SWIM_DAY, timer=2700.0)
        logged = log_manual_activity(session, _swim_log(day=SWIM_DAY + dt.timedelta(days=1), minutes=45))
        ticked = log_manual_activity(session, _swim_log(
            day=SWIM_DAY + dt.timedelta(days=2), minutes=45, load_score=12.0, load_basis="planned_session",
        ))
        assert recorded.load_score == logged.load_score == ticked.load_score == swim_load(2700.0)


# ── one CSS for every swim path (D33) ────────────────────────────────────────


@pytest.mark.parametrize("age_days", [10, 120, 200])  # CSS's fresh, stale and very stale bands (42/98/168 days)
def test_a_swim_report_reads_the_css_the_transforms_read_stale_or_not(engine, age_days):
    """A parsed report freezes the CSS the transforms classify a swim of its day on: their
    stale-inclusive read. Until D33 the report's read dropped a stale or very
    stale anchor, so from the stale band on a report froze no CSS at all."""
    with session_scope(engine) as session:
        _seed_css(session, day=SWIM_DAY - dt.timedelta(days=age_days))
    with session_scope(engine) as session:
        transforms = build_threshold_dict(session, as_of=SWIM_DAY, include_stale=True)["css"]
    with session_scope(engine) as session:
        frozen = resolve_css_seconds_per_100m(session, as_of=SWIM_DAY)
    assert transforms == CSS_SPEED
    assert frozen == 100.0 / CSS_SPEED


def test_a_swim_report_before_the_first_css_reads_none(engine):
    with session_scope(engine) as session:
        _seed_css(session)
    with session_scope(engine) as session:
        assert build_threshold_dict(session, as_of=BEFORE_CSS, include_stale=True)["css"] is None
    with session_scope(engine) as session:
        assert resolve_css_seconds_per_100m(session, as_of=BEFORE_CSS) is None


# ── a retransform replays each one ───────────────────────────────────────────


def test_a_retransform_replays_every_swim_identically_and_never_touches_a_payload(engine):
    """Each swim on a day of its own, so no recording supersedes a self-report."""
    days = iter(CSS_DAY + dt.timedelta(days=n) for n in range(1, 20))
    with session_scope(engine) as session:
        _seed_css(session)
        _garmin_swim(session, "g-timer", day=next(days), timer=2700.0)
        _garmin_swim(session, "g-elapsed", day=next(days), timer=2700.0, elapsedDuration=3300.0)
        _garmin_swim(session, "g-early", day=BEFORE_CSS)
        for log in (
            _swim_log(day=next(days), distance_km=3.0),
            _swim_log(day=next(days), distance_km=1.5, rpe=8),
            _swim_log(day=next(days), load_score=90.0),
            _swim_log(day=next(days), minutes=30, swim_report=_ten_by_hundred(css_seconds_per_100m=None)),
        ):
            log_manual_activity(session, log)
    with session_scope(engine) as session:
        before = _snapshot(session)
        session.execute(update(RawActivity).values(processed=False))
    with session_scope(engine) as session:
        assert SyncService(session).retransform() == {"transformed": 7, "transform_failed": 0}
    with session_scope(engine) as session:
        after = _snapshot(session)
    assert after == before
    assert {basis for _load, basis, _payload in before.values()} == {LoadBasis.DURATION}


def test_a_retransform_moves_a_row_scored_on_the_old_rule_to_the_flat_rate(engine):
    with session_scope(engine) as session:
        row = _garmin_swim(session, "g-old", day=SWIM_DAY)
        row.load_score, row.load_basis = 57.9, LoadBasis.CSS
        session.flush()
        session.execute(update(RawActivity).values(processed=False))
    with session_scope(engine) as session:
        SyncService(session).retransform()
    with session_scope(engine) as session:
        stored = _stored(session, "g-old")
        assert (stored.load_score, stored.load_basis) == (HOUR, LoadBasis.DURATION)


def _snapshot(session) -> dict[str, tuple[float | None, LoadBasis | None, dict]]:
    rows = session.execute(
        select(
            RawActivity.provider_activity_id,
            ActivityResult.load_score,
            ActivityResult.load_basis,
            RawActivity.raw_data,
        ).join(ActivityResult, ActivityResult.raw_activity_id == RawActivity.id)
    ).all()
    return {key: (load, basis, payload) for key, load, basis, payload in rows}


# ── log_activity: the answer is the stored load ──────────────────────────────

SUBJECT = "swim-load@example.invalid"


def _mcp(name: str, **args) -> dict:
    return mcp_call(SUBJECT, name, args)


@pytest.mark.parametrize("stated", [{}, {"rpe": 9}, {"load_score": 140.0}, {"distance_km": 3.6}])
def test_log_activity_answers_with_the_flat_load_the_transform_stored(stated):
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as session:
        _seed_css(session)
    answer = _mcp("log_activity", sport="swim", title="Pool swim", date=SWIM_DAY.isoformat(),
                  duration_minutes=60, **stated)
    with use_athlete(athlete_id), open_session() as session:
        stored = _stored(session, answer["activity_key"])
        assert (stored.load_score, stored.load_basis) == (HOUR, LoadBasis.DURATION)
    assert (answer["load_score"], answer["load_basis"]) == (HOUR, "duration")
    detail = _mcp("activity_detail", activity_key=answer["activity_key"])
    assert (detail["load"], detail["load_basis"]) == (HOUR, "duration")
    assert "rests and pauses included" in detail["load_basis_note"]
    assert "fallback" not in detail["load_basis_note"]


def test_the_published_definitions_say_a_swims_load_reads_neither_rpe_nor_a_stated_load():
    published = dict(iter_tools())
    log = schema_for(published["log_activity"])["properties"]
    for name in ("duration_minutes", "rpe", "load_score"):
        assert "swim" in json.dumps(log[name]), name
    assert "a swim's load ignores RPE" in description_for(published["record_session_report"])


def test_sets_adding_up_past_what_a_log_can_hold_are_a_misread_and_the_logged_minutes_stand(monkeypatch):
    """The floor of a report without a total is the time its sets took, but a misparse
    (100 reps read for 10: 18 h in the water) is no swim's clock, and would score 900."""
    from traen.schemas.manual_activity import MAX_LOGGED_MINUTES
    from traen.transformers import swim_report

    report = _ten_by_hundred(css_seconds_per_100m=None).model_copy(update={"total_minutes": None})
    for swum_minutes, scored in ((90, 90), (MAX_LOGGED_MINUTES, MAX_LOGGED_MINUTES), (1100, 60)):
        monkeypatch.setattr(swim_report, "swum_seconds", lambda _resolved, m=swum_minutes: m * 60.0)
        assert swim_report.scored_seconds(60, report, []) == scored * 60.0
