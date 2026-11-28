"""Gap 13 — the conditions of both sides of the weekly efficiency comparison.

`efficiency.py`'s own comment sizes `_EF_STABLE_BAND` with *"day-to-day EF noise
from route/**heat**/drift easily spans that"* — naming heat as a thing the band
absorbs, in a module with no access to a temperature. And the baseline is 8
TRAILING WEEKS, so in a temperate climate it routinely sits in a different
season from the week it judges: 74 of 243 of these comparisons in production put
a week against a baseline more than 5 °C away.

**Driven through `get_week_summary`, not through `weekly_efficiency_from_rows`.**
The provenance arrives from a caller, and gap 9's recorded trap is that a
boundary is not covered until something exercises the CALLER — its record card
handed the save queue a shape the contract did not want, and the REST suite
stayed green because it started from a body the card could not build.
"""

from __future__ import annotations

import datetime as dt

from tests.traen.activity_fixtures import add_activity
from traen.analytics.week import get_week_summary
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import ActivityResult
from traen.db.session import get_engine, session_scope

#: A Monday, and the ISO week that contains it.
_MONDAY = dt.date(2026, 7, 6)
_WEEK = "2026-W28"


def _run(s, *, day, temp_c, type_key="running", hr=150, km=10.0, minutes=50, tag=""):
    add_activity(
        s, dt.datetime.combine(day, dt.time(9, 0), tzinfo=dt.timezone.utc), minutes=minutes,
        # `provider_activity_id` is unique per athlete, and two scenarios in one
        # test share a database — so the temperature and an explicit tag go into
        # the key. The first cut collided and raised IntegrityError.
        key=f"e-{type_key}-{day.isoformat()}-{minutes}-{temp_c}{tag}",
        raw_data={
            "activityType": {"typeKey": type_key},
            **({"startLatitude": 55.6761} if type_key != "treadmill_running" else {}),
        },
        distance_km=km, avg_hr=hr, title=f"{type_key} {day}",
        weather=None if temp_c is None else {"temp_c": temp_c, "humidity_pct": 60},
        # A steady aerobic run as the transformer stores one (audit 2.9): the
        # EF trend medians only these, and every scenario here is about the
        # conditions of the compared cohort, so every run must be in it.
        session_intent={
            "primary": "endurance", "structure": "continuous", "work_intensity_basis": "avg_speed/threshold_speed",
        },
        intensity_ratio=0.83,
    )


def _summary(engine):
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        return get_week_summary(s, _WEEK)


def _seed_hot_week_cold_baseline(engine) -> None:
    """The live shape: a July week judged against a spring baseline."""
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
        for i in range(3):
            _run(s, day=_MONDAY + dt.timedelta(days=i), temp_c=26.0 + i, minutes=50 + i)
        for w in range(1, 9):
            _run(s, day=_MONDAY - dt.timedelta(weeks=w), temp_c=8.0 + w, minutes=40 + w)


def test_the_weekly_comparison_carries_the_conditions_of_BOTH_sides():
    engine = get_engine()
    try:
        _seed_hot_week_cold_baseline(engine)
        summary = _summary(engine)
    finally:
        engine.dispose()

    run = summary.efficiency.by_sport["run"]
    assert run.week_temp_c_median == 27.0
    assert run.baseline_temp_c_median == 12.5
    assert run.week_ef_median is not None and run.baseline_ef_median is not None, (
        "the EF comparison itself must still be produced"
    )


def test_the_provenance_actually_REACHES_the_summary_from_its_caller():
    """The control: without the caller wiring, both medians would be None.

    This is the assertion that distinguishes "the field exists" from "the field
    is filled by the path a user calls" — gap 19's headline failure was a
    correct value that no caller ever produced.
    """
    engine = get_engine()
    try:
        _seed_hot_week_cold_baseline(engine)
        summary = _summary(engine)
    finally:
        engine.dispose()

    run = summary.efficiency.by_sport["run"]
    assert run.week_temp_c_median is not None, (
        "get_week_summary did not pass provenance to weekly_efficiency_from_rows"
    )
    assert run.week_temp_described_share == 1.0
    assert run.baseline_temp_described_share == 1.0


def test_an_indoor_session_is_excluded_from_the_DENOMINATOR_not_counted_as_missing():
    """Gap 9's fuelling-eligible rule: score only what could have been observed.

    Two outdoor runs with a temperature and one treadmill run with none must
    read as 100 % coverage, not 67 %. A treadmill run is not a missing weather
    observation; there was no outdoor environment to observe.
    """
    engine = get_engine()
    try:
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            _run(s, day=_MONDAY, temp_c=26.0, minutes=50)
            _run(s, day=_MONDAY + dt.timedelta(days=1), temp_c=27.0, minutes=51)
            _run(s, day=_MONDAY + dt.timedelta(days=2), temp_c=None,
                 type_key="treadmill_running", minutes=52)
            for w in range(1, 5):
                _run(s, day=_MONDAY - dt.timedelta(weeks=w), temp_c=9.0, minutes=40 + w)
        summary = _summary(engine)
    finally:
        engine.dispose()

    run = summary.efficiency.by_sport["run"]
    assert run.n_week == 3, "the treadmill run still counts toward the EF median"
    assert run.week_temp_described_share == 1.0, (
        "a treadmill run was counted as a missing outdoor observation"
    )
    assert run.week_temp_c_median == 26.5


def test_an_outdoor_run_with_no_position_IS_counted_as_missing():
    """The mirror. Without it, the test above passes on a denominator that
    excludes everything without a temperature — which would make coverage
    unconditionally 1.0 and the counter useless."""
    engine = get_engine()
    try:
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            _run(s, day=_MONDAY, temp_c=26.0, minutes=50)
            # An outdoor run whose watch never got a fix: `startLatitude` absent.
            add_activity(
                s, dt.datetime.combine(_MONDAY + dt.timedelta(days=1), dt.time(9, 0), tzinfo=dt.timezone.utc),
                minutes=51, key="e-nofix", raw_data={"activityType": {"typeKey": "running"}},
                distance_km=10.0, avg_hr=150, title="no fix", weather=None,
                session_intent={"structure": "continuous", "work_intensity_basis": "avg_speed/threshold_speed"},
                intensity_ratio=0.83,
            )
            for w in range(1, 5):
                _run(s, day=_MONDAY - dt.timedelta(weeks=w), temp_c=9.0, minutes=40 + w)
        summary = _summary(engine)
    finally:
        engine.dispose()

    run = summary.efficiency.by_sport["run"]
    assert run.week_temp_described_share == 0.5, (
        "an outdoor run with no fix IS a coverage failure and must count against it"
    )


def test_no_eligible_session_gives_None_not_zero():
    """`None` (nobody could observe) and `0.0` (nobody did) are different answers."""
    engine = get_engine()
    try:
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            for i in range(3):
                _run(s, day=_MONDAY + dt.timedelta(days=i), temp_c=None,
                     type_key="treadmill_running", minutes=50 + i)
            for w in range(1, 5):
                _run(s, day=_MONDAY - dt.timedelta(weeks=w), temp_c=9.0, minutes=40 + w)
        summary = _summary(engine)
    finally:
        engine.dispose()

    run = summary.efficiency.by_sport["run"]
    assert run.week_temp_described_share is None
    assert run.week_temp_c_median is None


def test_a_freezing_week_reports_its_temperature_rather_than_a_blank():
    """40 rows in production are below 0 °C; truthiness would drop every one."""
    engine = get_engine()
    try:
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            _run(s, day=_MONDAY, temp_c=0.0, minutes=50)
            for w in range(1, 5):
                _run(s, day=_MONDAY - dt.timedelta(weeks=w), temp_c=9.0, minutes=40 + w)
        summary = _summary(engine)
    finally:
        engine.dispose()

    run = summary.efficiency.by_sport["run"]
    assert run.week_temp_c_median == 0.0
    assert run.week_temp_described_share == 1.0


def test_the_trend_verdict_is_UNCHANGED_by_the_conditions():
    """Nothing here adjusts anything.

    The SAME activities are read twice with only their recorded temperature
    changed, both times through `get_week_summary`. The EF medians and the
    verdict must be byte-identical; only the reported conditions may move. Two
    separate seedings would not prove this — they would share one database and
    the second week's rows would join the first's.
    """
    engine = get_engine()
    try:
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            for i in range(3):
                _run(s, day=_MONDAY + dt.timedelta(days=i), temp_c=27.0,
                     hr=160, km=10.0, minutes=50 + i)
            for w in range(1, 9):
                _run(s, day=_MONDAY - dt.timedelta(weeks=w), temp_c=10.0,
                     hr=150, km=10.0, minutes=40 + w)
        hot = _summary(engine).efficiency.by_sport["run"]

        # Only the weather changes. Not the HR, not the distance, not the duration.
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            from sqlalchemy import select
            for act in s.execute(select(ActivityResult)).scalars():
                if act.started_at.date() >= _MONDAY:
                    act.weather = {"temp_c": 8.0, "humidity_pct": 60}
        cold = _summary(engine).efficiency.by_sport["run"]
    finally:
        engine.dispose()

    assert hot.trend == cold.trend
    assert hot.week_ef_median == cold.week_ef_median
    assert hot.baseline_ef_median == cold.baseline_ef_median
    assert (hot.week_temp_c_median, cold.week_temp_c_median) == (27.0, 8.0)


def test_the_efficiency_payload_names_no_adjustment():
    engine = get_engine()
    try:
        _seed_hot_week_cold_baseline(engine)
        summary = _summary(engine)
    finally:
        engine.dispose()

    view = summary.efficiency.agent_view()
    # The DATA half may name no adjustment. The definitions are excluded on
    # purpose: they must be free to SAY that nothing is adjusted, and a ban that
    # covered them would forbid the disclaimer along with the thing it disclaims.
    data = repr({k: v for k, v in view.items() if k != "definitions"}).lower()
    for word in ("adjusted", "corrected", "strain", "acclimat", "because", "caused"):
        assert word not in data, f"`{word}` reached the efficiency data"
    # And the definitions must SAY nothing is adjusted, because a temperature
    # printed beside a comparison reads as an input to it unless stated otherwise.
    assert "nothing here is adjusted for it" in repr(view["definitions"]).lower()


def test_the_STATE_never_renders_as_its_enum_name():
    """Gap 19 shipped `LegDiscipline.RUN leg`; gap 2 recorded the class four times.

    `ConditionsState` is a `str` enum, so a plain `model_dump()` leaves the ENUM
    OBJECT in the payload. JSON serialises it correctly, which is why this is
    invisible to a schema test — but `f"{state}"` renders
    `ConditionsState.OBSERVED`, and the MCP view is consumed by a model reading
    text. Caught by re-reading this build against the cross-gap notes
    (``b5ff3d60:wiki/history/improvement-pipeline/CROSS_GAP_NOTES.md``), not by a
    test that already existed.
    """
    from traen.analytics.efficiency import SessionEfficiency
    from traen.analytics.environment import ConditionsState, ObservedConditions

    view = SessionEfficiency(
        efficiency_factor=0.02,
        conditions=ObservedConditions(state=ConditionsState.OBSERVED, temp_c=26.7),
    ).agent_view()
    state = view["conditions"]["state"]
    assert type(state) is str, "the enum object reached the agent view"
    assert state == "observed"
    assert "ConditionsState" not in repr(view)
    assert "ConditionsState" not in f"{view}"


def test_conditions_alone_do_not_keep_an_empty_efficiency_block_alive():
    """Context is not a signal.

    Callers collapse an empty block with `or None`. If conditions counted, every
    strength session would acquire an "efficiency" block reporting no efficiency
    — thirty tokens to say nothing, on the surface the coach reads per session.
    """
    from traen.analytics.efficiency import SessionEfficiency
    from traen.analytics.environment import ConditionsState, ObservedConditions

    bare = SessionEfficiency(
        conditions=ObservedConditions(state=ConditionsState.NOT_OUTDOOR),
    )
    assert bare.agent_view() == {}
    assert (bare.agent_view() or None) is None

    # ...but the moment there IS a signal, the conditions travel with it. That
    # is the whole point, so the mirror is asserted rather than assumed.
    with_signal = SessionEfficiency(
        hr_pace_decoupling=5.2,
        conditions=ObservedConditions(state=ConditionsState.OBSERVED, temp_c=26.7),
    )
    view = with_signal.agent_view()
    assert view["hr_pace_decoupling"] == 5.2
    assert view["conditions"]["temp_c"] == 26.7
