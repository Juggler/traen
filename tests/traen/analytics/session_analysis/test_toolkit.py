"""The session toolkit I over the synthetic 5 × 5 fixture (epic #318, #320).

The measurable claim: a coach's first questions about an interval session are
answerable in ONE structure read and ONE stats read. Checked on the fixture
(``tests/traen/session_analysis_fixtures.py``): five reps and four rests are
addressed with the prescribed targets attached; per-rep ``time_in_band`` and
``slope_per_min`` return the planted values; a series request over the bound
is refused with the bound named; a second read returns the first. Plus
the structure of an unplanned steady run and of a pool swim with no stream,
and every member of the statistics vocabulary.
"""

from __future__ import annotations

import re

import pytest
import time_machine

from tests.traen import session_analysis_fixtures as fx
from traen.analytics.session_analysis.context import NOT_CARRIED, build_context
from traen.analytics.session_analysis.segments import build_structure
from traen.analytics.session_analysis.series import MAX_POINTS, build_series, resample, smooth, smoothing_window
from traen.analytics.session_analysis.stats import build_stats
from traen.analytics.session_analysis.subject import load_subject
from traen.analytics.session_analysis.toolkit_reads import session_series, session_stats, session_structure
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.memo import analytics_memo
from traen.plan.session_read import CoachReadError
from traen.schemas.session_analysis import (
    PrescribedTarget,
    ResolvedTarget,
    Segment,
    SessionContext,
    SessionSeries,
    SessionStats,
    SessionStructure,
)
from traen.schemas.stat_vocabulary import STAT_NAMES, StatSpec

BAND_LOW, BAND_HIGH = 237.5, 262.5  # 250 W ± 5 %


@pytest.fixture
def ride():
    with time_machine.travel(fx.CLOCK, tick=False):
        return fx.seed_five_by_five()


def _structure(aid, key=fx.KEY) -> SessionStructure:
    with use_athlete(aid), analytics_memo(), open_session() as s:
        return build_structure(load_subject(s, key))


def _stats(aid, *, segments, channels, stats, key=fx.KEY) -> SessionStats:
    with use_athlete(aid), analytics_memo(), open_session() as s:
        subject = load_subject(s, key)
        return build_stats(subject, build_structure(subject), segments=segments, channels=channels,
                           stats=[StatSpec(**spec) for spec in stats])


def _series(aid, *, channels, window, step_s=None, smooth_s=None, key=fx.KEY) -> SessionSeries:
    with use_athlete(aid), analytics_memo(), open_session() as s:
        subject = load_subject(s, key)
        return build_series(subject, build_structure(subject), channels=channels, window=window,
                            step_s=step_s, smooth_s=smooth_s)


def _stat(row, name):
    return next(v for v in row.stats if v.stat == name)


# ── the structure read on the planned interval session ───────────────────────


def test_five_reps_and_four_rests_are_addressed_with_their_prescribed_targets(ride):
    """The measurable claim's first half: one structure read names every part."""
    structure = _structure(ride)
    assert [s.id for s in structure.segments] == [
        "warmup", "rep:1", "rest:1", "rep:2", "rest:2", "rep:3", "rest:3", "rep:4", "rest:4", "rep:5", "cooldown",
    ]
    assert structure.alignment.basis == "comparator" and structure.alignment.applicable is True
    assert structure.alignment.verdict == "as_prescribed" and structure.alignment.target_metric == "power"
    assert structure.alignment.anchors_as_of == fx.DAY.isoformat()
    assert structure.missing == []
    assert structure.planned is not None and structure.planned.session_id == fx.PLANNED_SESSION_ID
    assert structure.planned.workout_type == "threshold" and structure.planned.match_inferred is False
    # The planned session's own revision and day (the MCP pivot: no week revision).
    assert (structure.planned.session_revision, structure.planned.date) == (1, fx.DAY.isoformat())
    assert structure.total_s == fx.TOTAL_S

    for n, (start, end) in enumerate(fx.REPS, start=1):
        rep = structure.segment(f"rep:{n}")
        assert rep is not None and (rep.start_s, rep.end_s, rep.source) == (start, end, "bout")
        assert rep.outcome == "on_target" and rep.bout is not None and rep.bout.duration_s == 300
        assert rep.lap == 2 * n  # the work lap it coincides with (laps: warmup, work, rest, work, …)
        target = rep.target
        assert target is not None and target.rep_index == n and target.intent == "work"
        assert (target.intensity_percent, target.intensity_of, target.resolution) == (100.0, "ftp", "resolved")
        assert target.resolved is not None
        assert (target.resolved.kind, target.resolved.channel, target.resolved.value) == ("power", "power", 250.0)
        assert (target.resolved.anchor, target.resolved.anchor_value) == ("ftp", fx.FTP)
        assert (target.cadence_min, target.cadence_max) == (85.0, 95.0)
    for n, (start, end) in enumerate(fx.RESTS, start=1):
        rest = structure.segment(f"rest:{n}")
        assert rest is not None and (rest.start_s, rest.end_s, rest.source) == (start, end, "recovery")
        assert rest.target is not None and rest.target.intent == "recovery"
        assert rest.target.recovery_style == "easy_spin"
        assert rest.target.resolved is not None and rest.target.resolved.value == 137.5
    warmup, cooldown = structure.segment("warmup"), structure.segment("cooldown")
    assert (warmup.start_s, warmup.end_s, warmup.source, warmup.lap) == (0, 600, "bout_bounds", 1)
    assert warmup.target is not None and warmup.target.resolved.value == 150.0
    assert (cooldown.start_s, cooldown.end_s) == (3060, fx.TOTAL_S)
    assert cooldown.target is not None and cooldown.target.resolved.value == 125.0
    assert structure.coverage.channels["power"].value == "present"
    assert structure.coverage.channels["gct"].value == "not_carried"


def test_a_stale_ftp_resolves_each_target_on_the_anchor_its_outcome_used():
    """An FTP 120 days old on the ride's day is stale: out of the set that targets a session, in the
    stale-inclusive one the sync scores adherence on. Each rep's target resolves on that same 250 W, so a rep
    never reads ``no_anchor`` beside the ``on_target`` its comparator read off the anchor, and each says the
    anchor is stale (E-S192): ``anchor_status`` is ``stale_admitted``, where a fresh FTP's target omits it."""
    with time_machine.travel(fx.CLOCK, tick=False):
        aid = fx.seed_five_by_five(ftp_age_days=120)
    structure = _structure(aid)
    assert structure.alignment.applicable is True and structure.alignment.target_metric == "power"
    for n in range(1, len(fx.REPS) + 1):
        rep = structure.segment(f"rep:{n}")
        assert rep is not None and rep.outcome == "on_target"
        assert rep.target is not None and rep.target.resolution == "resolved", rep.target
        resolved = rep.target.resolved
        assert (resolved.anchor, resolved.anchor_value, resolved.value) == ("ftp", fx.FTP, 250.0)
        assert resolved.anchor_status == "stale_admitted"
    dumped = structure.model_dump(mode="json", exclude_none=True)
    assert {seg["target"]["resolved"]["anchor_status"] for seg in dumped["segments"]
            if seg.get("target", {}).get("resolved")} == {"stale_admitted"}


def test_an_lthr_run_target_on_the_provisional_estimate_says_so(db_session):
    """No stored LTHR: three steady wrist-HR runs give the provisional 168 bpm, which the comparator scores an
    ``of: lthr_run`` bout against. The run on the day after reads it as its subject's set, and the bout's
    target resolves on it marked ``provisional_estimate`` (E-S192)."""
    from tests.traen.analytics.threshold_state.evidence_fixtures import hr_session, seed_wrist_runs, steady_series
    from traen.analytics.session_analysis.segments import prescribed_target
    from traen.db.models import RawActivity
    from traen.schemas.interval_adherence import PlannedBout
    from traen.timezone import use_athlete_zone

    with use_athlete_zone("UTC"):
        seed_wrist_runs(db_session)
        run = hr_session(db_session, days_ago=0, hr=steady_series(150, 30))
        key = db_session.get(RawActivity, run.raw_activity_id).provider_activity_id
        with analytics_memo():
            subject = load_subject(db_session, key)
    assert subject.anchor_status == {"lthr_run": "provisional_estimate"}
    bout = PlannedBout(order=1, set_id=None, intent="work", name="Steady", duration_seconds=1800.0,
                       distance_meters=None, intensity_zone=None, intensity_percent=90, intensity_of="lthr_run",
                       rpe_min=None, rpe_max=None, cadence_min=None, cadence_max=None, recovery_seconds_after=None,
                       recovery_style=None)
    target = prescribed_target(bout, rep_index=1, profile=subject.profile, zone_sets=subject.zone_sets,
                               anchor_status=subject.anchor_status)
    assert target.resolution == "resolved"
    assert (target.resolved.anchor, target.resolved.anchor_status) == ("lthr_run", "provisional_estimate")
    assert target.resolved.anchor_value == pytest.approx(168.0, abs=0.5)


def test_a_fresh_anchors_target_carries_no_status(ride):
    """Absent means fresh: the published target of a rep on a ten-day-old FTP has no ``anchor_status`` key."""
    dumped = session_structure_dump(ride)
    resolved = [seg["target"]["resolved"] for seg in dumped["segments"] if seg.get("target", {}).get("resolved")]
    assert resolved and all("anchor_status" not in target for target in resolved)


def test_the_map_is_the_same_on_every_read(ride):
    a = session_structure_dump(ride)
    b = session_structure_dump(ride)
    assert a == b


def session_structure_dump(aid):
    with use_athlete(aid), open_session() as s:
        return session_structure(s, activity_key=fx.KEY)


def test_an_unknown_handle_is_refused(ride):
    with use_athlete(ride), open_session() as s, pytest.raises(CoachReadError, match="not found"):
        load_subject(s, "no-such-activity")


# ── the stats read: the measurable claim's second half ───────────────────────


def test_per_rep_time_in_band_and_slope_return_the_planted_values(ride):
    stats = _stats(ride, segments=[f"rep:{n}" for n in range(1, 6)], channels=["power", "hr"],
                   stats=[{"stat": "time_in_band"}, {"stat": "slope_per_min"}])
    by = {(r.segment, r.channel): r for r in stats.rows}
    for n in range(1, 6):
        power = by[(f"rep:{n}", "power")]
        assert (power.bins, power.n, power.step_s, power.unit) == (60, 60, 5, "W")
        band = _stat(power, "time_in_band(target)")
        assert band.status == "ok" and band.band is not None
        assert (band.band.low, band.band.high, band.band.basis) == (BAND_LOW, BAND_HIGH, "percent_of_anchor")
        if n == 3:
            assert (band.value, band.fraction) == (240.0, 0.8)  # the planted last-minute dip
        else:
            assert (band.value, band.fraction) == (300.0, 1.0)
        assert band.unit == "s" and band.n == 60
        hr = by[(f"rep:{n}", "hr")]
        slope = _stat(hr, "slope_per_min")
        assert slope.status == "ok" and slope.value == fx.HR_SLOPE_BPM_PER_MIN and slope.unit == "bpm/min"
        # A power target asked of the HR channel is a stated mismatch, never zero seconds.
        assert _stat(hr, "time_in_band(target)").status == "target_not_on_channel"
    assert stats.anchors_as_of == fx.DAY.isoformat()


def test_every_member_of_the_vocabulary_on_the_dipped_rep(ride):
    specs = [
        {"stat": "mean"}, {"stat": "median"}, {"stat": "min"}, {"stat": "max"}, {"stat": "sd"}, {"stat": "cv"},
        {"stat": "slope_per_min"}, {"stat": "first_half_mean"}, {"stat": "second_half_mean"},
        {"stat": "value_at", "t_s": 10}, {"stat": "value_at", "t_s": 290}, {"stat": "time_in_band"},
        {"stat": "time_in_band", "low": 245.0, "high": 255.0}, {"stat": "time_in_band", "tolerance_pct": 10},
        {"stat": "time_above", "x": 240.0}, {"stat": "time_below", "x": 240.0}, {"stat": "quartile_means"},
    ]
    assert {s["stat"] for s in specs} == set(STAT_NAMES)
    [row] = _stats(ride, segments=["rep:3"], channels=["power"], stats=specs).rows
    v = {s.stat: s for s in row.stats}
    assert v["mean"].value == 246.0  # (48 × 250 + 12 × 230) / 60
    assert v["median"].value == 250.0 and v["min"].value == 230.0 and v["max"].value == 250.0
    assert v["sd"].value == 8.068 and v["sd"].unit == "W"  # sample sd over 48 × 250 and 12 × 230
    assert v["cv"].value == 3.279 and v["cv"].unit == "%"
    assert v["slope_per_min"].value == -3.841 and v["slope_per_min"].unit == "W/min"
    assert v["first_half_mean"].value == 250.0 and v["second_half_mean"].value == 242.0
    assert v["value_at(10)"].value == 250.0 and v["value_at(290)"].value == 230.0
    assert v["time_in_band(target)"].value == 240.0 and v["time_in_band(target)"].fraction == 0.8
    explicit = v["time_in_band(245..255)"]
    assert explicit.value == 240.0 and explicit.band.basis == "explicit"
    wide = v["time_in_band(target±10%)"]
    assert (wide.band.low, wide.band.high) == (225.0, 275.0) and wide.value == 300.0
    assert v["time_above(240)"].value == 240.0 and v["time_above(240)"].fraction == 0.8
    assert v["time_below(240)"].value == 60.0 and v["time_below(240)"].fraction == 0.2
    assert v["quartile_means"].values == [250.0, 250.0, 250.0, 234.0]
    # n is the samples the statistic used: a half or a quarter of the window's 60.
    assert v["quartile_means"].counts == [15, 15, 15, 15] and v["quartile_means"].n == 60
    assert v["first_half_mean"].n == 30 and v["second_half_mean"].n == 30
    whole = {"value_at(10)", "value_at(290)", "first_half_mean", "second_half_mean"}
    assert all(s.n == 60 for s in row.stats if s.stat not in whole)
    assert v["value_at(10)"].n == 1


def test_a_statistic_as_text_reads_exactly_as_its_spec(ride):
    """The tools take a statistic as text (the MCP pivot's schema slimming): the label a
    result row carries, parsed back into its spec — so the text, the spec and its dict
    form are one request and one result."""
    texts = ["mean", "value_at(290)", "time_above(240)", "time_in_band", "time_in_band(245..255)",
             "time_in_band(±10%)", "quartile_means"]
    specs = [StatSpec.parse(t) for t in texts]
    with use_athlete(ride), open_session() as s:
        by_text = session_stats(s, activity_key=fx.KEY, segments=["rep:3"], channels=["power"], stats=texts)
        by_spec = session_stats(s, activity_key=fx.KEY, segments=["rep:3"], channels=["power"], stats=specs)
        by_dict = session_stats(s, activity_key=fx.KEY, segments=["rep:3"], channels=["power"],
                                stats=[spec.model_dump(exclude_none=True) for spec in specs])
    assert by_text == by_spec == by_dict
    keys = [v["stat"] for v in by_text["rows"][0]["stats"]]
    assert keys == ["mean", "value_at(290)", "time_above(240)", "time_in_band(target)", "time_in_band(245..255)",
                    "time_in_band(target±10%)", "quartile_means"]
    # Each key a row carries reads back as the request that produced it.
    assert [StatSpec.parse(k) for k in keys] == specs


def test_stats_state_absence_rather_than_serving_zeros(ride):
    stats = _stats(ride, segments=["rest:1", "t:600-900", "rep:1"], channels=["power", "gct"],
                   stats=[{"stat": "time_in_band"}, {"stat": "value_at", "t_s": 290}, {"stat": "sd"}])
    by = {(r.segment, r.channel): r for r in stats.rows}
    assert stats.not_carried == ["gct"]
    gct = by[("rep:1", "gct")]
    assert gct.n == 0 and {s.status for s in gct.stats} == {"not_carried"}
    assert all(s.value is None for s in gct.stats)
    # A rest has a prescribed target of its own (55 % of FTP) and the planted power sits inside it.
    rest = by[("rest:1", "power")]
    assert _stat(rest, "time_in_band(target)").value == 240.0
    # 290 s lies past a 240 s rest.
    assert _stat(rest, "value_at(290)").status == "outside_window"
    # A caller's own span has no prescribed target — a statement, not zero seconds.
    span = by[("t:600-900", "power")]
    assert _stat(span, "time_in_band(target)").status == "no_target"
    assert _stat(span, "sd").value == 0.0


def test_a_zone_target_ignores_the_tolerance_and_says_so():
    """Pure: a zone band has its own bounds, so the key drops the ± the spec asked for."""
    from traen.analytics.session_analysis.stats import compute_stat

    segment = Segment(
        id="rep:1", kind="rep", index=1, start_s=0, end_s=30, duration_s=30, source="bout",
        target=PrescribedTarget(
            step_name="Z3", intent="work", resolution="resolved",
            resolved=ResolvedTarget(kind="power", channel="power", basis="zone", low=200.0, high=250.0,
                                    anchor="ftp", anchor_value=250.0),
        ),
    )
    samples = [(0, 210.0), (5, 220.0), (10, 260.0), (15, 240.0), (20, None), (25, 199.0)]
    value = compute_stat(StatSpec(stat="time_in_band", tolerance_pct=10), samples, segment=segment, channel="power",
                         start_s=0, end_s=30, step_s=5, carried=True)
    assert value.stat == "time_in_band(target)" and "ignored" in (value.note or "")
    assert (value.value, value.fraction, value.n) == (15.0, 0.6, 5)
    assert value.band is not None and (value.band.low, value.band.high, value.band.basis) == (200.0, 250.0, "zone")
    zero = compute_stat(StatSpec(stat="cv"), [(0, 0.0), (5, 0.0)], segment=None, channel="power",
                        start_s=0, end_s=10, step_s=5, carried=True)
    assert zero.status == "undefined_zero_mean"


def test_an_unknown_segment_or_channel_is_refused_by_name(ride):
    with pytest.raises(ValueError, match="rep:9.*is not in this session's structure.*rep:5"):
        _stats(ride, segments=["rep:9"], channels=["power"], stats=[{"stat": "mean"}])
    with pytest.raises(ValueError, match="runs past the session's end.*3660"):
        _stats(ride, segments=["t:3000-9000"], channels=["power"], stats=[{"stat": "mean"}])
    with pytest.raises(ValueError, match="not a segment id"):
        _stats(ride, segments=["lap:3"], channels=["power"], stats=[{"stat": "mean"}])
    with pytest.raises(ValueError, match="unknown channel"):
        _stats(ride, segments=["rep:1"], channels=["watts"], stats=[{"stat": "mean"}])


# ── the series read ──────────────────────────────────────────────────────────


def test_a_series_over_one_rep_at_the_stored_step(ride):
    series = _series(ride, channels=["power", "hr", "gct"], window=["rep:1"])
    assert (series.window.start_s, series.window.end_s, series.step_s, series.points) == (600, 900, 5, 60)
    assert series.t_s[:3] == [600, 605, 610] and series.t_s[-1] == 895
    assert series.channels["power"] == [250.0] * 60
    assert series.channels["hr"][0] == 150.125 and series.channels["hr"][-1] == 164.875
    assert "gct" not in series.channels and series.not_carried == ["gct"]
    assert series.units == {"power": "W", "hr": "bpm"}
    assert [(m.id, m.start_s, m.end_s) for m in series.segments] == [("rep:1", 600, 900)]


def test_a_window_of_several_ids_spans_their_hull_with_markers(ride):
    series = _series(ride, channels=["power"], window=["rep:1", "rep:2"], step_s=10)
    assert (series.window.start_s, series.window.end_s, series.points) == (600, 1440, 84)
    assert [m.id for m in series.segments] == ["rep:1", "rest:1", "rep:2"]
    assert series.channels["power"][:2] == [250.0, 250.0] and series.channels["power"][30] == fx.REST_W


def test_a_request_over_the_bound_is_refused_with_the_bound_and_the_minimum_step(ride):
    with pytest.raises(ValueError) as refused:
        _series(ride, channels=["power", "hr", "speed", "cadence"], window=["t:0-3660"])
    message = str(refused.value)
    assert f"MAX_POINTS = {MAX_POINTS}" in message and "2928 values" in message and "step_s ≥ 10" in message
    # …and the step it names fits.
    fits = _series(ride, channels=["power", "hr", "speed", "cadence"], window=["t:0-3660"], step_s=10)
    assert fits.points * 4 <= MAX_POINTS and fits.points == 366


def test_smoothing_leaves_a_recording_gap_as_null(ride):
    raw = _series(ride, channels=["hr"], window=["cooldown"])
    assert raw.smooth_s is None and raw.smooth_s_applied is None
    gap_points = [b * 5 - 3060 for b in fx.HR_GAP_BINS]
    assert all(raw.channels["hr"][p // 5] is None for p in gap_points)
    smoothed = _series(ride, channels=["hr"], window=["cooldown"], smooth_s=25)
    assert all(smoothed.channels["hr"][p // 5] is None for p in gap_points)
    assert smoothed.channels["hr"][0] == 115.0 and (smoothed.smooth_s, smoothed.smooth_s_applied) == (25, 25)
    # A request that is not an odd multiple of the step is applied as the next odd one, and says so.
    widened = _series(ride, channels=["hr"], window=["cooldown"], smooth_s=10)
    assert (widened.smooth_s, widened.smooth_s_applied) == (10, 15)
    assert smoothing_window(12, 5) == (3, 15) and smoothing_window(25, 5) == (5, 25)
    assert smoothing_window(None, 5) == (1, None)


def test_a_request_none_of_whose_channels_is_carried_serves_no_time_axis(ride):
    series = _series(ride, channels=["gct", "vertical_ratio"], window=["t:0-3660"])
    assert (series.points, series.t_s, series.channels) == (0, [], {})
    assert series.not_carried == ["gct", "vertical_ratio"]


def test_step_must_be_a_multiple_of_the_stored_step(ride):
    with pytest.raises(ValueError, match="multiple of the stored step"):
        _series(ride, channels=["power"], window=["rep:1"], step_s=7)


def test_resample_and_smooth_are_pure():
    values = [1.0, 3.0, None, None, 5.0, 7.0]
    assert resample(values, 5, 0, 30, 10) == [2.0, None, 6.0]
    assert smooth([1.0, None, 3.0, 5.0], 3) == [1.0, None, 4.0, 4.0]


# ── the context read ─────────────────────────────────────────────────────────


def test_the_context_composes_every_section_with_provenance(ride):
    with time_machine.travel(fx.CLOCK, tick=False):
        fx.seed_prior_run()
        fx.seed_wellness_morning()
    with use_athlete(ride), analytics_memo(), open_session() as s:
        context = build_context(s, load_subject(s, fx.KEY), as_of=fx.CLOCK.date())
    SessionContext.model_validate(context.model_dump(mode="json"))
    assert context.as_of == fx.AS_OF
    # The resolver's reading of the row (a `cycling` type, no position, no weather), not
    # the stored `conditions` column the fixture also fills.
    assert context.activity.conditions == {"state": "unlocated"}
    assert context.planned is not None and context.planned.session_id == fx.PLANNED_SESSION_ID
    assert context.planned.workout_type == "threshold" and context.planned.key is True
    main_set = context.planned.prescription["session_structure"][1]
    assert main_set["type"] == "repeat" and main_set["repeat"]["count"] == 5
    # The planned session carries its OWN revision, and the provenance names it (the MCP pivot).
    assert context.planned.session_revision == 1
    assert context.planned.provenance[0].kind == "plan_week"
    assert context.planned.provenance[0].ref == f"{fx.PLANNED_SESSION_ID}@1"
    assert (context.day.weekday, context.day.other_planned, context.day.other_activities) == ("Thursday", [], [])
    [run] = context.prior_load.by_sport
    assert (run.sport, run.sessions, run.minutes, run.load, run.sessions_without_load) == ("run", 1, 50, 60.0, 0)
    assert context.prior_load.hours == 72 and context.prior_load.total_load == 60.0
    assert context.wellness.morning_of.status == "observed"
    [resting] = context.wellness.morning_of.metrics
    assert (resting.metric, resting.observed_value) == ("resting_hr", 48.0)
    assert context.wellness.morning_after.status == "not_observed"
    assert context.athlete_words.session_report is None and context.athlete_words.comments == []
    # #321 filled the slot: carried, with no comparable session seeded here.
    assert context.comparables.status == "carried" and context.comparables.sessions == []
    assert "no comparable session" in context.comparables.note
    assert list(context.not_carried) == list(NOT_CARRIED)
    kinds = [p.kind for p in context.reads]
    assert kinds[0] == "clock" and {"activities", "activity_stream", "plan_week", "wellness", "session_report",
                                    "interactions", "session_history"} <= set(kinds)
    assert context.coverage.samples == 732


HOT_RUN_KEY = "5150505047"


def test_the_activity_states_its_conditions_the_way_its_comparables_do():
    """The activity's conditions are the environment resolver's, the read every comparable's
    come from (`history.conditions_of`) — never the stored `conditions` column, which gap 13
    retired as a read: the transform writes it `{"indoor": true}` or nothing, so an outdoor
    session would have stated no conditions at all. One ride reads the same as a subject and
    as a comparable; an outdoor run with stored weather reads its temperature."""
    import datetime as dt

    from traen.enums import SportType

    with time_machine.travel(fx.CLOCK, tick=False):
        aid = fx.seed_five_by_five()
        fx.seed_comparable_ride()
        with use_athlete(aid), open_session() as s:
            fx.raw_and_result(
                s, key=HOT_RUN_KEY, sport=SportType.RUN, day=fx.DAY - dt.timedelta(days=3), minutes=45,
                load_score=40.0, weather={"temp_c": 27.5, "humidity_pct": 70.0, "description": "Clear"},
            )
    with use_athlete(aid), analytics_memo(), open_session() as s:
        subject = build_context(s, load_subject(s, fx.KEY), as_of=fx.CLOCK.date())
        comparable = build_context(s, load_subject(s, fx.COMPARABLE_KEY), as_of=fx.CLOCK.date())
        hot = build_context(s, load_subject(s, HOT_RUN_KEY), as_of=fx.CLOCK.date())
    [match] = subject.comparables.sessions
    assert match.activity_key == fx.COMPARABLE_KEY
    assert comparable.activity.conditions == match.conditions == {"state": "unlocated"}
    assert hot.activity.conditions == {
        "state": "observed", "temp_c": 27.5, "humidity_pct": 70.0, "description": "Clear",
    }


def test_the_planned_session_is_read_at_its_own_revision_not_its_weeks():
    """The MCP pivot moved the revision from the week to the session (weeks left the tool
    surface). Editing the session alone moves the session's revision and leaves the week
    row's where it was — the toolkit names the session's. Both edits land before the
    session's day and before any activity exists, so neither is a change to a past or
    done session; the ride is then matched by the same-day inference."""
    import datetime as dt

    from tests.traen.plan_seed import seed_week
    from traen.db.scoped import get_plan_session, get_week
    from traen.db.tenancy import provision_user, use_subject

    edited = fx.WEEK_YAML.replace(
        "purpose: hold threshold power for five repeats to build fatigue resistance at FTP",
        "purpose: hold threshold power for five repeats, the last one at the edge",
    )
    assert edited != fx.WEEK_YAML
    with time_machine.travel(dt.datetime(2026, 7, 6, 8, 0, tzinfo=dt.UTC), tick=False):
        provision_user(fx.SUBJECT)
        with use_subject(fx.SUBJECT):
            seed_week(fx.WEEK_YAML, reason="seed the toolkit week")
            seed_week(edited, reason="sharpen the purpose")
    with time_machine.travel(fx.CLOCK, tick=False):
        aid = fx.seed_five_by_five(with_plan=False)
    with use_athlete(aid), analytics_memo(), open_session() as s:
        assert get_plan_session(s, fx.PLANNED_SESSION_ID).revision == 2
        assert get_week(s, fx.ISO_WEEK).revision == 1
        subject = load_subject(s, fx.KEY)
        structure = build_structure(subject)
        context = build_context(s, subject, as_of=fx.CLOCK.date())
    assert structure.planned is not None and structure.planned.match_inferred is True
    assert structure.planned.session_revision == 2
    assert context.planned.session_revision == 2 and context.planned.purpose.endswith("the last one at the edge")
    assert context.planned.provenance[0].ref == f"{fx.PLANNED_SESSION_ID}@2"


def test_the_context_carries_nothing_from_a_dropped_store_and_points_only_at_published_tools(ride):
    """The MCP pivot's cut (tool review §4.2): no season-plan block, no standing
    commitments, no session assessments and no answers to questions about the
    activity; the activity section is its identity, load and conditions — the device
    facts are activity_detail's; and what the read leaves to others names only tools a
    caller can call."""
    from traen.app import tools

    with use_athlete(ride), analytics_memo(), open_session() as s:
        served = build_context(s, load_subject(s, fx.KEY), as_of=fx.CLOCK.date()).model_dump(mode="json")
    assert set(served) == {"activity_key", "as_of", "activity", "planned", "planned_note", "day", "prior_load",
                           "wellness", "athlete_words", "comparables", "coverage", "reads", "not_carried"}
    assert "block" not in served and "assessments" not in served
    assert set(served["activity"]) == {"activity_key", "flagged", "date", "started_at", "sport", "title", "minutes",
                                       "distance_km", "load", "load_basis", "conditions", "provenance"}
    assert "commitments" not in served["day"] and "answers" not in served["athlete_words"]
    assert "week_revision" not in served["planned"]
    kinds = {p["kind"] for p in served["reads"]}
    assert not kinds & {"plan_macro", "standing_commitments", "session_assessments", "wiki_page"}
    published = {name for name, _ in tools.iter_tools()}
    named = {name for line in served["not_carried"] for name in re.findall(r"\(([a-z_]+)\)", line)}
    assert named and named <= published, named - published
    assert not any(word in line for line in served["not_carried"] for word in ("wiki", "assessment"))

    # Nor does any other string it serves write a tool the caller cannot call as a call: the
    # comparables' provenance ref once read `session_history(<signature>)`.
    from tests.traen.app.tool_sets import DROPPED_TOOLS, MERGED_AWAY

    def strings(node):
        if isinstance(node, dict):
            for value in node.values():
                yield from strings(value)
        elif isinstance(node, list):
            for value in node:
                yield from strings(value)
        elif isinstance(node, str):
            yield node

    every_tool = published | {name for name, _ in tools.iter_optional_tools()} | DROPPED_TOOLS | MERGED_AWAY
    called = {name for text in strings(served) for name in re.findall(r"\b([a-z]+_[a-z_]+)\(", text)}
    unpublished = (called & every_tool) - published
    assert not unpublished, sorted(unpublished)
    [comparables] = served["comparables"]["provenance"]
    assert comparables["kind"] == "session_history" and comparables["ref"].startswith("signature ")


def test_an_unplanned_activity_beside_planned_sessions_is_unmatched(ride):
    """The day is still described: sessions are planned that week, this activity simply matched nothing."""
    with time_machine.travel(fx.CLOCK, tick=False):
        fx.seed_unlinked_ride()
    with use_athlete(ride), analytics_memo(), open_session() as s:
        context = build_context(s, load_subject(s, fx.UNLINKED_KEY), as_of=fx.CLOCK.date())
        structure = build_structure(load_subject(s, fx.UNLINKED_KEY))
    assert context.planned is None
    assert "no planned session matched this activity" in (context.planned_note or "")
    # Weeks left the tool surface: no "authored week" in what the athlete's Claude reads.
    assert "it is unplanned" in context.planned_note and "authored" not in context.planned_note
    [other] = context.day.other_planned
    assert (other.session_id, other.title, other.executed, other.matched_activity_key) == (
        fx.PLANNED_SESSION_ID, "5x5 threshold", True, fx.KEY,
    )
    [linked] = context.day.other_activities
    assert (linked.activity_key, linked.matched_session_id) == (fx.KEY, fx.PLANNED_SESSION_ID)
    # The week is named by its dates, the way the plan reads take them.
    assert any(p.kind == "plan_week" and p.ref == "2026-07-06..2026-07-12" for p in context.reads)
    assert structure.planned is None and structure.alignment.reason == "no_planned_session"
    [steady] = structure.segments
    assert (steady.id, steady.end_s, steady.source) == ("steady", 2400, "activity_bounds")


def test_an_unplanned_ride_reads_bouts_only_beside_steady():
    with time_machine.travel(fx.CLOCK, tick=False):
        aid = fx.seed_five_by_five(with_plan=False)
    structure = _structure(aid)
    assert structure.alignment.basis == "bouts_only" and structure.alignment.reason == "no_planned_session"
    assert structure.planned is None
    ids = [s.id for s in structure.segments]
    assert ids == ["steady", "warmup", "work:1", "recovery:1", "work:2", "recovery:2", "work:3", "recovery:3",
                   "work:4", "recovery:4", "work:5", "cooldown"]
    assert structure.segment("work:3").target is None and structure.segment("steady").target is None
    steady = structure.segment("steady")
    assert (steady.start_s, steady.end_s, steady.source) == (0, fx.TOTAL_S, "stream_bounds")
    with use_athlete(aid), analytics_memo(), open_session() as s:
        context = build_context(s, load_subject(s, fx.KEY), as_of=fx.CLOCK.date())
    assert context.planned is None
    assert context.planned_note == (
        "nothing was planned in the week 2026-07-06..2026-07-12, so no planned session matched this activity"
    )


# ── an unplanned steady session, and a swim without a stream ─────────────────


def test_an_unplanned_steady_run_is_one_steady_segment():
    with time_machine.travel(fx.CLOCK, tick=False):
        aid = fx.seed_steady_run()
    structure = _structure(aid, key=fx.STEADY_KEY)
    assert structure.alignment.basis == "none" and structure.alignment.reason == "no_planned_session"
    [steady] = structure.segments
    assert (steady.id, steady.start_s, steady.end_s, steady.source) == ("steady", 0, 2700, "stream_bounds")
    assert structure.coverage.channels["power"].value == "not_carried"
    stats = _stats(aid, key=fx.STEADY_KEY, segments=["steady"], channels=["hr", "power"],
                   stats=[{"stat": "mean"}, {"stat": "time_in_band"}])
    by = {r.channel: r for r in stats.rows}
    assert _stat(by["hr"], "mean").value == 140.0 and by["hr"].n == 540
    assert _stat(by["hr"], "time_in_band(target)").status == "no_target"
    assert {s.status for s in by["power"].stats} == {"not_carried"}


def test_a_pool_swim_without_a_stream_is_addressed_by_its_lengths():
    with time_machine.travel(fx.CLOCK, tick=False):
        aid = fx.seed_pool_swim()
    structure = _structure(aid, key=fx.SWIM_KEY)
    assert structure.alignment.basis == "lengths" and structure.alignment.reason == "no_planned_session"
    assert structure.coverage.samples == 0 and structure.coverage.step_s == 0
    assert structure.coverage.statement.startswith("No stream is stored")
    assert set(structure.coverage.not_carried) == set(structure.coverage.channels)
    ids = [s.id for s in structure.segments]
    assert ids == ["steady", "rep:1", "rest:1", "rep:2", "rest:2", "rep:3", "rest:3", "rep:4", "cooldown"]
    rep1, rest1, rep4 = structure.segment("rep:1"), structure.segment("rest:1"), structure.segment("rep:4")
    assert (rep1.start_s, rep1.end_s, rep1.lengths, rep1.source) == (0, 100, 4, "length")
    assert (rest1.start_s, rest1.end_s, rest1.lengths) == (100, 130, 1)
    assert (rep4.start_s, rep4.end_s) == (390, 490)
    assert structure.segment("cooldown").end_s == 1800 and structure.total_s == 1800
    assert rep1.target is None  # no plan: nothing attached
    stats = _stats(aid, key=fx.SWIM_KEY, segments=["rep:1"], channels=["hr"], stats=[{"stat": "mean"}])
    [row] = stats.rows
    assert row.n == 0 and _stat(row, "mean").status == "not_carried"
    series = _series(aid, key=fx.SWIM_KEY, channels=["hr"], window=["rep:1"])
    assert series.points == 0 and series.channels == {} and series.not_carried == ["hr"]


# ── a second read ────────────────────────────────────────────────────────────


def test_every_toolkit_read_is_the_same_on_a_second_read(ride):
    with use_athlete(ride), open_session() as s:
        structure = session_structure(s, activity_key=fx.KEY)
        stats = session_stats(s, activity_key=fx.KEY, segments=["rep:3"], channels=["power"],
                              stats=[StatSpec(stat="time_in_band"), StatSpec(stat="value_at", t_s=290)])
        series = session_series(s, activity_key=fx.KEY, channels=["power"], window=["rep:1", "rep:2"], step_s=10)
    reads = [
        (session_structure, {"activity_key": fx.KEY}, structure),
        # A statistic's object form reads as its model does.
        (session_stats, {
            "activity_key": fx.KEY, "segments": ["rep:3"], "channels": ["power"],
            "stats": [{"stat": "time_in_band"}, {"stat": "value_at", "t_s": 290}],
        }, stats),
        (session_series, {
            "activity_key": fx.KEY, "channels": ["power"], "window": ["rep:1", "rep:2"], "step_s": 10,
        }, series),
    ]
    with use_athlete(ride), open_session() as s:
        for read, args, first in reads:
            assert read(s, **args) == first, read.__name__


def test_the_provenance_a_read_names_is_closed_and_dated():
    """Every section the context serves names the read it came from (``BriefProvenance``):
    ``{kind, ref, note}`` plus the day, from a closed vocabulary of kinds, and nothing else."""
    import datetime as dt

    from pydantic import ValidationError

    from traen.schemas.session_analysis import BriefProvenance

    assert set(BriefProvenance.model_fields) == {"kind", "ref", "note", "as_of"}
    day = dt.date(2026, 7, 8)
    with pytest.raises(ValidationError):
        BriefProvenance(kind="plan_week", ref="2026-W28@1", as_of=day, surprise="no")
    with pytest.raises(ValidationError):
        BriefProvenance(kind="a_kind_nobody_declared", ref="x", as_of=day)
