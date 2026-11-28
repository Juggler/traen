"""The session toolkit II over the synthetic fixtures (epic #318, #321).

The measurable claim: a climb-then-plateau rep and a continued-climb rep are
distinguished DETERMINISTICALLY, and the distinction is reproducible. Checked
pure (two synthetic HR series with the same mean and different late slopes
return different ``plateau_reached`` with the deciding rule printed; the same
bins digest the same twice) and on the fixture (the current ride's reps keep
climbing, the comparable ride's plateau). Plus recovery on the planted
145 → 125 decay and on a rest with a missing HR sample — read since the MCP
pivot through ``session_kinetics`` over the rest, which carries no plateau
verdict there — the comparison across two sessions with different anchors in
force, and the history's signature matching on the seed's plan.
"""

from __future__ import annotations

import datetime as dt
import math

import pytest
import time_machine

from tests.traen import session_analysis_fixtures as fx
from traen.analytics.session_analysis.compare import MATCHED_POWER_TOLERANCE_PCT, build_compare
from traen.analytics.session_analysis.context import NOT_CARRIED, build_context
from traen.analytics.session_analysis.history import (
    CONTEXT_COMPARABLES,
    HISTORY_MONTHS,
    MAX_HISTORY,
    build_history,
    months_before,
    subject_signature,
)
from traen.analytics.session_analysis.kinetics import (
    MIN_KINETICS_SAMPLES,
    PLATEAU_SLOPE_BOUND_PCT_PER_MIN,
    REST_NOT_APPLICABLE,
    REST_NOT_APPLICABLE_PREFIX,
    build_kinetics,
    compute_kinetics,
    fit_mono_exponential,
)
from traen.analytics.session_analysis.recovery import HRR_AFTER_S, build_recovery
from traen.analytics.session_analysis.segments import build_structure
from traen.analytics.session_analysis.signature import (
    REST_DURATION_EDGES_S,
    WORK_DURATION_EDGES_S,
    band_label,
    parse_signature,
)
from traen.analytics.session_analysis.subject import load_subject
from traen.analytics.session_analysis.toolkit_reads import (
    session_compare,
    session_history,
    session_kinetics,
    session_stats,
)
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.memo import analytics_memo
from traen.schemas.session_analysis import RestRecovery, SessionCompare, SessionHistory, SessionKinetics
from traen.schemas.stat_vocabulary import StatSpec

SIGNATURE = "bike|plan:threshold|intervals|5x|work=270-390s|rest=210-300s|target=percent:ftp"


@pytest.fixture
def ride():
    with time_machine.travel(fx.CLOCK, tick=False):
        return fx.seed_five_by_five()


@pytest.fixture
def two_rides():
    with time_machine.travel(fx.CLOCK, tick=False):
        aid = fx.seed_five_by_five()
        fx.seed_comparable_ride()
    return aid


def _bins(values: list[float | None], step_s: int = 5, start_s: int = 0) -> list[tuple[int, float | None]]:
    return [(start_s + i * step_s, v) for i, v in enumerate(values)]


def _climb_then_plateau(n: int = 60) -> list[float | None]:
    """150 → 165 over the first 100 s (20 bins), then 165: mean 162.5."""
    out: list[float | None] = []
    for i in range(n):
        t = i * 5 + 2.5
        out.append(150.0 + 15.0 * min(1.0, t / 100.0))
    return out


def _continued_climb(n: int = 60) -> list[float | None]:
    """A straight 3 bpm/min climb through the same mean, 162.5."""
    return [162.5 + 3.0 / 60.0 * (i * 5 + 2.5 - 150.0) for i in range(n)]


# ── the measurable claim, pure ───────────────────────────────────────────────


def test_a_plateau_and_a_continued_climb_with_the_same_mean_are_told_apart_and_the_rule_is_printed():
    plateau = compute_kinetics(_bins(_climb_then_plateau()), start_s=0, end_s=300, step_s=5, channel="hr",
                               carried=True, fit=False)
    climb = compute_kinetics(_bins(_continued_climb()), start_s=0, end_s=300, step_s=5, channel="hr",
                             carried=True, fit=False)
    a, b = _climb_then_plateau(), _continued_climb()
    assert round(sum(a) / len(a), 6) == round(sum(b) / len(b), 6) == 162.5  # the same mean
    assert (plateau.plateau_reached, climb.plateau_reached) == ("true", "false")
    assert (plateau.late_slope_per_min, climb.late_slope_per_min) == (0.0, 3.0)
    for measures in (plateau, climb):
        assert "PLATEAU_SLOPE_BOUND_PCT_PER_MIN = 0.5" in measures.decided_by
        assert f"→ plateau_reached={measures.plateau_reached}" in measures.decided_by
        assert measures.late_slope_unit == "bpm/min" and (measures.bins, measures.n) == (60, 60)
        assert measures.constants["PLATEAU_SLOPE_BOUND_PCT_PER_MIN"] == PLATEAU_SLOPE_BOUND_PCT_PER_MIN
    # The bound the rule applied is printed with the numbers it compared.
    assert "0.825 bpm/min" in plateau.decided_by and "plateau value 165.000 bpm" in plateau.decided_by
    assert "|late_slope_per_min| = 3.000 bpm/min" in climb.decided_by and "is above" in climb.decided_by
    # The model-free numbers around the verdict.
    assert plateau.start.value == 150.375 and plateau.end.value == 165.0 and plateau.plateau_value == 165.0
    assert plateau.plateau_from_s is not None and plateau.plateau_from_s <= 100.0
    assert climb.plateau_from_s is None
    assert [(t.pct, t.at_s, t.status) for t in plateau.time_to_pct] == [
        (50, 52.5, "ok"), (63, 67.5, "ok"), (90, 92.5, "ok"), (95, 97.5, "ok"),
    ]
    assert plateau.onset_lag_s == 12.5 and plateau.overshoot.value == 0.0 and plateau.overshoot.at_s is None
    assert climb.end_minus_start == 14.75 and climb.rise == round(climb.plateau_value - climb.start.value, 3)


def _jittered_plateau(n: int = 60) -> list[float | None]:
    """The climb-then-plateau series rounded to whole bpm with a deterministic
    ±1 bpm alternation — the jitter an optical or chest strap leaves on a 5 s
    bin — so a four-bin suffix of the plateau has a slope of 4.8 bpm/min."""
    return [round(v) + (1.0 if i % 2 == 0 else -1.0) for i, v in enumerate(_climb_then_plateau(n))]


def test_a_jittered_plateau_is_still_a_plateau_with_a_non_null_plateau_from_s():
    """The review's finding: with a four-bin suffix floor, ordinary jitter made
    `plateau_from_s` null beside a `true` verdict; the tail is the shortest
    suffix tested now, so the two statements agree."""
    measures = compute_kinetics(_bins(_jittered_plateau()), start_s=0, end_s=300, step_s=5, channel="hr",
                                carried=True, fit=False)
    assert measures.plateau_reached == "true" and abs(measures.late_slope_per_min) < 0.3
    assert measures.plateau_from_s is not None and measures.plateau_from_s <= measures.plateau_tail_from_s
    assert "at least as long as the tail (20 bins)" in measures.plateau_from_rule
    # …and a jittered continued climb still reads false with no plateau_from_s.
    climb = [v + (1.0 if i % 2 == 0 else -1.0) for i, v in enumerate(_continued_climb())]
    climbing = compute_kinetics(_bins(climb), start_s=0, end_s=300, step_s=5, channel="hr", carried=True, fit=False)
    assert climbing.plateau_reached == "false" and climbing.plateau_from_s is None


def test_the_same_bins_read_the_same_twice_and_the_fit_is_deterministic():
    bins = _bins(_climb_then_plateau())
    once = compute_kinetics(bins, start_s=0, end_s=300, step_s=5, channel="hr", carried=True, fit=True)
    twice = compute_kinetics(bins, start_s=0, end_s=300, step_s=5, channel="hr", carried=True, fit=True)
    assert once.model_dump() == twice.model_dump()
    assert once.fit is not None and once.fit.fit_quality == "good" and once.fit.tau_at_bound is False


def test_an_exact_exponential_is_recovered_and_a_straight_climb_names_its_bound():
    exact = [150.0 + 15.0 * (1 - math.exp(-(i * 5 + 2.5) / 40.0)) for i in range(60)]
    fit = fit_mono_exponential([(i * 5 + 2.5, v) for i, v in enumerate(exact)], step_s=5, duration_s=300)
    assert abs(fit.tau_s - 40.0) < 0.05 and abs(fit.asymptote - 165.0) < 0.05 and abs(fit.baseline - 150.0) < 0.05
    assert fit.rmse < 0.01 and fit.fit_quality == "good" and fit.tau_at_bound is False and fit.note is None
    straight = compute_kinetics(_bins(_continued_climb()), start_s=0, end_s=300, step_s=5, channel="hr",
                                carried=True, fit=True)
    assert straight.fit is not None and straight.fit.tau_at_bound is True
    assert "extrapolation" in (straight.fit.note or "")
    # The fit never replaces the model-free numbers: they are unchanged by asking for it.
    bare = compute_kinetics(_bins(_continued_climb()), start_s=0, end_s=300, step_s=5, channel="hr",
                            carried=True, fit=False)
    assert bare.model_dump(exclude={"fit"}) == straight.model_dump(exclude={"fit"}) and bare.fit is None


def test_indeterminate_is_a_stated_outcome_with_its_reason():
    short = compute_kinetics(_bins([150.0] * (MIN_KINETICS_SAMPLES - 1)), start_s=0, end_s=55, step_s=5,
                             channel="hr", carried=True, fit=True)
    assert short.status == "insufficient_n" and short.plateau_reached == "indeterminate"
    assert f"MIN_KINETICS_SAMPLES = {MIN_KINETICS_SAMPLES}" in short.decided_by and short.fit is None
    with pytest.raises(ValueError, match="MIN_KINETICS_SAMPLES"):  # the fit is never reached with too few points
        fit_mono_exponential([(2.5, 150.0), (7.5, 151.0)], step_s=5, duration_s=10)
    absent = compute_kinetics([], start_s=0, end_s=300, step_s=5, channel="gct", carried=False, fit=False)
    assert (absent.status, absent.plateau_reached) == ("not_carried", "indeterminate") and absent.n == 0
    gaps = compute_kinetics(_bins([None] * 60), start_s=0, end_s=300, step_s=5, channel="hr", carried=True,
                            fit=False)
    assert (gaps.status, gaps.plateau_reached) == ("no_samples", "indeterminate")
    flat = compute_kinetics(_bins([150.0] * 60), start_s=0, end_s=300, step_s=5, channel="hr", carried=True,
                            fit=True)
    assert flat.plateau_reached == "true" and {t.status for t in flat.time_to_pct} == {"flat"}
    assert flat.onset_lag_s is None and flat.rise == 0.0 and flat.fit.fit_quality == "flat"


def test_overshoot_is_the_excess_past_the_plateau_before_the_tail():
    values = _climb_then_plateau()
    values[25] = 170.0  # a spike at 127.5 s, before the tail, 5 bpm past the 165 plateau
    measures = compute_kinetics(_bins(values), start_s=0, end_s=300, step_s=5, channel="hr", carried=True,
                                fit=False)
    assert (measures.overshoot.value, measures.overshoot.at_s) == (5.0, 127.5)


# ── kinetics on the fixture ──────────────────────────────────────────────────


def test_the_current_ride_keeps_climbing_and_the_comparable_ride_plateaus(two_rides):
    with use_athlete(two_rides), analytics_memo(), open_session() as s:
        climbing = SessionKinetics.model_validate(session_kinetics(s, activity_key=fx.KEY, segment="rep:5",
                                                                   channel="hr"))
        settled = SessionKinetics.model_validate(session_kinetics(s, activity_key=fx.COMPARABLE_KEY,
                                                                  segment="rep:5", channel="hr"))
        power = SessionKinetics.model_validate(session_kinetics(s, activity_key=fx.KEY, segment="rep:3",
                                                                channel="power"))
        absent = SessionKinetics.model_validate(session_kinetics(s, activity_key=fx.KEY, segment="rep:1",
                                                                 channel="gct"))
    assert (climbing.plateau_reached, climbing.late_slope_per_min) == ("false", fx.HR_SLOPE_BPM_PER_MIN)
    assert (settled.plateau_reached, settled.late_slope_per_min, settled.plateau_value) == ("true", 0.0, 165.0)
    assert climbing.segment.id == "rep:5" and (climbing.segment.start_s, climbing.segment.end_s) == fx.REPS[4]
    assert climbing.target is not None and climbing.target.resolved.value == 250.0
    assert settled.target is not None and settled.target.resolved.value == fx.COMPARABLE_FTP
    assert climbing.coverage.step_s == 5 and "5 s bins" in (climbing.resolution_note or "")
    # Rep 3's last-minute power dip: the tail falls, so the plateau is not reached — a fall, not a climb.
    assert power.plateau_reached == "false" and power.late_slope_per_min < 0 and power.plateau_value == 238.0
    assert (absent.status, absent.plateau_reached) == ("not_carried", "indeterminate")


def test_kinetics_refuses_an_unknown_segment_or_channel_by_name(ride):
    with use_athlete(ride), analytics_memo(), open_session() as s:
        with pytest.raises(ValueError, match="rep:9.*is not in this session's structure"):
            session_kinetics(s, activity_key=fx.KEY, segment="rep:9", channel="hr")
        with pytest.raises(ValueError, match="unknown channel"):
            session_kinetics(s, activity_key=fx.KEY, segment="rep:1", channel="pulse")


# ── recovery: session_kinetics over a rest (the MCP pivot folded session_recovery in) ──


def _rest(aid, rest: str, *, key: str = fx.KEY, channel: str = "hr") -> SessionKinetics:
    with use_athlete(aid), analytics_memo(), open_session() as s:
        return SessionKinetics.model_validate(session_kinetics(s, activity_key=key, segment=rest, channel=channel))


def test_recovery_reads_the_planted_decay_exactly(ride):
    first, last = _rest(ride, "rest:1"), _rest(ride, "rest:4")
    assert (first.segment.start_s, first.segment.end_s, first.bins, first.n, first.status) == (900, 1140, 48, 48, "ok")
    recovery = first.recovery
    assert recovery is not None and recovery.status == "ok"
    assert recovery.preceding_rep == "rep:1" and recovery.rep_end.value == 164.875 and recovery.rep_end.at_s == 297.5
    assert [d.after_s for d in recovery.hrr] == list(HRR_AFTER_S)
    assert [(d.after_s, d.at_s, d.value, d.drop, d.status) for d in recovery.hrr] == [
        (30, 32.5, 142.292, 22.583, "ok"), (60, 62.5, 139.792, 25.083, "ok"), (120, 122.5, 134.792, 30.083, "ok"),
    ]
    assert (recovery.nadir.value, recovery.nadir.at_s) == (125.208, 237.5)
    assert recovery.next_rep == "rep:2" and (recovery.next_rep_start.value, recovery.next_rep_start.at_s) == (
        150.125, 2.5,
    )
    d = recovery.duration
    assert (d.observed_s, d.prescribed_s, d.delta_s, d.status) == (240, 240.0, 0.0, "ok")
    assert last.recovery.preceding_rep == "rep:4" and last.recovery.next_rep == "rep:5"
    assert recovery.resolution_note == (
        "read on the stored 5 s bins: a drop at t is the rest's bin containing t, else its last bin (its centre "
        "is at_s), never interpolated; a gap is no_samples"
    )
    # Every key the former session_recovery served is still served, on the envelope or the
    # block, off the same bins: its `rest` is the envelope's `segment`, its status the block's.
    served = first.model_dump(exclude_none=True)
    assert {"activity_key", "date", "sport", "segment", "channel", "unit", "step_s", "bins", "n",
            "coverage"} <= set(served)
    assert {"status", "preceding_rep", "rep_end", "hrr", "nadir", "next_rep", "next_rep_start", "duration",
            "resolution_note"} <= set(served["recovery"])
    assert (first.channel, first.unit, first.step_s, first.date, first.sport) == (
        "hr", "bpm", 5, fx.DAY.isoformat(), "bike",
    )


def test_a_rest_carries_its_shape_and_its_recovery_and_no_plateau_verdict(ride):
    """The merge's rule (tool review §4.2): a rest is read for what HR recovered, never
    for whether a rep's climb settled. The model-free numbers are still the rest's shape
    — HR falling 145 → 125 is a negative rise — and only the verdict is withheld."""
    rest = _rest(ride, "rest:1")
    assert rest.plateau_reached == "not_applicable" and rest.decided_by == REST_NOT_APPLICABLE
    assert rest.plateau_from_s is None and rest.plateau_from_rule is None
    assert rest.status == "ok" and rest.rise < 0 and rest.start.value > rest.end.value
    assert rest.target is not None and rest.target.intent == "recovery"
    assert rest.recovery is not None
    # Another channel over the same rest: still no verdict, and no recovery block (HR only).
    power = _rest(ride, "rest:1", channel="power")
    assert power.plateau_reached == "not_applicable" and power.recovery is None
    # A rep keeps its verdict and carries no recovery; a span is not a rest, even over one.
    rep = _rest(ride, "rep:1")
    assert rep.plateau_reached == "false" and rep.recovery is None
    span = _rest(ride, "t:900-1140")
    assert span.plateau_reached in ("true", "false") and span.recovery is None


def test_recovery_on_a_rest_with_a_missing_hr_sample_names_the_gap_and_never_interpolates():
    """Bins 178–179 are rep 1's last two bins, bin 186 the one containing the rest's 30 s mark."""
    with time_machine.travel(fx.CLOCK, tick=False):
        aid = fx.seed_five_by_five(hr_gap_bins=(178, 179, 186))
    rest = _rest(aid, "rest:1")
    recovery = rest.recovery
    assert recovery.rep_end.value == 164.375 and recovery.rep_end.at_s == 287.5
    # The note names the gap from its FIRST bin (292.5 s), not the rep's last one (297.5 s).
    assert recovery.rep_end.note == (
        "the rep's last 2 bin(s) from t=292.5 s carry no value; the last observed bin at t=287.5 s was used"
    )
    by = {d.after_s: d for d in recovery.hrr}
    assert by[30].status == "no_samples" and by[30].value is None and by[30].drop is None
    assert (by[60].drop, by[120].drop) == (24.583, 29.583)
    assert (rest.bins, rest.n) == (48, 47)


def test_recovery_states_absence_on_a_swim_and_the_block_refuses_anything_but_a_rest(ride):
    with time_machine.travel(fx.CLOCK, tick=False):
        swim = fx.seed_pool_swim()
    rest = _rest(swim, "rest:1", key=fx.SWIM_KEY)
    recovery = rest.recovery
    assert rest.status == "not_carried" and rest.plateau_reached == "not_applicable"
    # No shape was read, so the rule says why rather than pointing at numbers that are not there.
    assert rest.decided_by == (
        f"{REST_NOT_APPLICABLE_PREFIX}; the stream does not carry this channel; no shape was read"
    )
    assert recovery.resolution_note == "the stream does not carry hr; nothing was read"
    assert recovery.status == "not_carried" and {d.status for d in recovery.hrr} == {"not_carried"}
    assert recovery.preceding_rep == "rep:1" and recovery.next_rep == "rep:2"
    assert recovery.duration.status == "no_target" and recovery.duration.observed_s == fx.SWIM_REST_S
    # The block itself is only ever read over a rest; a direct caller is refused by name.
    with use_athlete(ride), analytics_memo(), open_session() as s:
        subject = load_subject(s, fx.KEY)
        structure = build_structure(subject)
        with pytest.raises(ValueError, match="over a rest segment.*rep:1.*is a rep.*rest:1, rest:2"):
            build_recovery(subject, structure, rest_segment="rep:1")
        with pytest.raises(ValueError, match="is a span"):
            build_recovery(subject, structure, rest_segment="t:900-1140")
        assert isinstance(build_recovery(subject, structure, rest_segment="rest:2"), RestRecovery)


# ── compare ──────────────────────────────────────────────────────────────────


def test_rep_one_against_the_dipped_rep_in_one_session(ride):
    with use_athlete(ride), analytics_memo(), open_session() as s:
        result = SessionCompare.model_validate(session_compare(
            s, activity_key=fx.KEY, a="rep:1", b="rep:3", channels=["power", "hr", "gct"],
            stats=[{"stat": "mean"}, {"stat": "time_in_band"}, {"stat": "quartile_means"}],
        ))
    assert result.same_session is True and result.anchors_differ == []
    assert (result.a.segment.id, result.b.segment.id, result.a.kind, result.b.outcome) == ("rep:1", "rep:3", "rep",
                                                                                            "on_target")
    by = {(d.channel, d.stat): d for d in result.deltas}
    assert (by[("power", "mean")].a, by[("power", "mean")].b, by[("power", "mean")].delta) == (250.0, 246.0, -4.0)
    assert by[("power", "time_in_band(target)")].delta == -60.0
    assert by[("power", "quartile_means")].delta_values == [0.0, 0.0, 0.0, -16.0]
    assert by[("hr", "time_in_band(target)")].status == "unavailable"
    assert by[("hr", "time_in_band(target)")].a_status == "target_not_on_channel"
    assert by[("gct", "mean")].status == "unavailable" and by[("gct", "mean")].b_status == "not_carried"
    assert result.a.not_carried == ["gct"] and result.b.not_carried == ["gct"]
    matched = result.hr_at_matched_power
    assert matched.reference_power == 250.0 and matched.tolerance_pct == MATCHED_POWER_TOLERANCE_PCT
    assert (matched.band.low, matched.band.high) == (237.5, 262.5)
    assert (matched.a.n, matched.b.n) == (60, 48)  # the dipped minute's 12 bins fall outside the band
    assert matched.status == "ok" and matched.delta == round(matched.b.mean_hr - matched.a.mean_hr, 3)
    assert "side a is the reference" in matched.rule


def test_a_zone_target_against_a_percent_target_keeps_its_time_in_band_delta(ride, monkeypatch):
    """``time_in_band(±5%)`` on a rep whose target is a zone reads that zone's own bounds and its
    row says ``time_in_band(target)``; the other rep's percent target reads ``target±5%``. The
    deltas pair the two by the statistic asked: by label, the delta was dropped."""
    from traen.analytics.session_analysis import stats as stats_module
    from traen.schemas.session_analysis import Band

    real = stats_module._band_for

    def zone_on_rep_one(spec, segment, channel):
        band, status = real(spec, segment, channel)
        if segment is not None and segment.id == "rep:1" and band is not None:
            return Band(low=240.0, high=260.0, basis="zone"), status
        return band, status

    monkeypatch.setattr(stats_module, "_band_for", zone_on_rep_one)
    with use_athlete(ride), analytics_memo(), open_session() as s:
        result = SessionCompare.model_validate(session_compare(
            s, activity_key=fx.KEY, a="rep:1", b="rep:3", channels=["power"],
            stats=[{"stat": "time_in_band", "tolerance_pct": 5}],
        ))
    (a_row,), (b_row,) = result.a.rows, result.b.rows
    assert (a_row.stats[0].stat, b_row.stats[0].stat) == ("time_in_band(target)", "time_in_band(target±5%)")
    (delta,) = result.deltas
    assert delta.stat == "time_in_band(target±5%)" and delta.status == "ok"
    assert delta.delta == round(delta.b - delta.a, 3)


def test_the_same_rep_across_two_sessions_with_different_anchors_in_force(two_rides):
    with use_athlete(two_rides), analytics_memo(), open_session() as s:
        result = SessionCompare.model_validate(session_compare(
            s, activity_key=fx.COMPARABLE_KEY, a="rep:1", b="rep:1", channels=["power", "hr"],
            stats=[{"stat": "mean"}, {"stat": "time_in_band"}], b_activity_key=fx.KEY,
        ))
        # Each side's rows are exactly what a session_stats read over its segment returns.
        for side in (result.a, result.b):
            read = session_stats(s, activity_key=side.activity_key, segments=["rep:1"], channels=["power", "hr"],
                                 stats=[{"stat": "mean"}, {"stat": "time_in_band"}])
            assert [row.model_dump(mode="json", exclude_none=True) for row in side.rows] == read["rows"]
    assert result.same_session is False
    assert (result.a.activity_key, result.b.activity_key) == (fx.COMPARABLE_KEY, fx.KEY)
    assert (result.a.anchors_as_of, result.b.anchors_as_of) == (fx.COMPARABLE_DAY.isoformat(), fx.DAY.isoformat())
    assert result.a.anchors == {"ftp": fx.COMPARABLE_FTP} and result.b.anchors == {"ftp": fx.FTP}
    assert result.anchors_differ == ["ftp"]
    assert result.a.target.resolved.value == 240.0 and result.b.target.resolved.value == 250.0
    by = {(d.channel, d.stat): d for d in result.deltas}
    assert (by[("power", "mean")].delta, by[("hr", "mean")].delta) == (10.0, -5.0)
    # Each side's time_in_band counted against ITS day's target: both held their own.
    assert (by[("power", "time_in_band(target)")].a, by[("power", "time_in_band(target)")].b) == (300.0, 300.0)
    matched = result.hr_at_matched_power
    assert matched.reference_power == 240.0 and (matched.band.low, matched.band.high) == (228.0, 252.0)
    assert (matched.a.mean_hr, matched.b.mean_hr, matched.delta) == (162.5, 157.5, -5.0)
    assert result.a.coverage.samples == result.b.coverage.samples == 732


def test_a_side_without_reference_power_does_not_relabel_the_other():
    """Side a from the run (no power stream), side b the ride's rep: a is not_carried,
    b — which carries both power and HR — is no_reference, the block unavailable."""
    with time_machine.travel(fx.CLOCK, tick=False):
        aid = fx.seed_five_by_five()
        fx.seed_steady_run()
    with use_athlete(aid), analytics_memo(), open_session() as s:
        result = SessionCompare.model_validate(session_compare(
            s, activity_key=fx.STEADY_KEY, a="steady", b="rep:1", channels=["hr"], stats=[{"stat": "mean"}],
            b_activity_key=fx.KEY,
        ))
        swapped = SessionCompare.model_validate(session_compare(
            s, activity_key=fx.KEY, a="rep:1", b="steady", channels=["hr"], stats=[{"stat": "mean"}],
            b_activity_key=fx.STEADY_KEY,
        ))
    matched = result.hr_at_matched_power
    assert (matched.status, matched.reference_power) == ("unavailable", None)
    assert (matched.a.status, matched.b.status) == ("not_carried", "no_reference")
    assert (swapped.hr_at_matched_power.a.status, swapped.hr_at_matched_power.b.status) == ("ok", "not_carried")
    assert swapped.hr_at_matched_power.reference_power == 250.0


def test_compare_refuses_an_unknown_segment_on_either_side(two_rides):
    with use_athlete(two_rides), analytics_memo(), open_session() as s:
        with pytest.raises(ValueError, match="rep:9.*is not in this session's structure"):
            session_compare(s, activity_key=fx.KEY, a="rep:1", b="rep:9", channels=["power"],
                            stats=[{"stat": "mean"}], b_activity_key=fx.COMPARABLE_KEY)
        with pytest.raises(ValueError, match="unknown channel"):
            session_compare(s, activity_key=fx.KEY, a="rep:1", b="rep:2", channels=["watts"], stats=[{"stat": "mean"}])
        with pytest.raises(ValueError, match="at least one"):
            build_compare(load_subject(s, fx.KEY), build_structure(load_subject(s, fx.KEY)),
                          load_subject(s, fx.KEY), build_structure(load_subject(s, fx.KEY)),
                          a="rep:1", b="rep:2", channels=["power"], stats=[])


# ── the signature, pure ──────────────────────────────────────────────────────


def test_bands_are_named_by_their_edges_and_bracket_the_common_rep_lengths():
    assert band_label(300, WORK_DURATION_EDGES_S, "s") == "270-390s" == band_label(360, WORK_DURATION_EDGES_S, "s")
    assert band_label(240, WORK_DURATION_EDGES_S, "s") == "210-270s"  # a 4 min rep is not a 5 min rep
    assert band_label(30, WORK_DURATION_EDGES_S, "s") == "lt45s" and band_label(20000, WORK_DURATION_EDGES_S, "s") == (
        "ge10800s"
    )
    assert band_label(240, REST_DURATION_EDGES_S, "s") == "210-300s" and band_label(30, REST_DURATION_EDGES_S, "s") == (
        "20-45s"
    )


def test_a_printed_signature_parses_back_and_a_malformed_one_is_refused():
    parsed = parse_signature(SIGNATURE)
    assert (parsed.sport, parsed.basis, parsed.label, parsed.structure, parsed.work_steps) == (
        "bike", "plan", "threshold", "intervals", 5,
    )
    assert (parsed.work_band, parsed.rest_band, parsed.targeting, parsed.string) == (
        "270-390s", "210-300s", "percent:ftp", SIGNATURE,
    )
    for bad in ("bike|threshold", "bike|maybe:threshold|intervals|5x|work=a|rest=b|target=c",
                "bike|plan:threshold|intervals|five|work=a|rest=b|target=c",
                "bike|plan:threshold|intervals|5x|work=|rest=b|target=c", ""):
        with pytest.raises(ValueError, match="signature|field"):
            parse_signature(bad)


def test_months_before_clamps_to_the_month_length():
    assert months_before(dt.date(2026, 3, 31), 1) == dt.date(2026, 2, 28)
    assert months_before(dt.date(2026, 1, 15), 6) == dt.date(2025, 7, 15)
    assert months_before(dt.date(2026, 7, 9), HISTORY_MONTHS) == dt.date(2026, 1, 9)


# ── history ──────────────────────────────────────────────────────────────────


def test_the_plan_signature_finds_the_comparable_ride_with_its_own_anchors(two_rides):
    with use_athlete(two_rides), analytics_memo(), open_session() as s:
        history = SessionHistory.model_validate(session_history(s, activity_key=fx.KEY))
        assert subject_signature(load_subject(s, fx.KEY)).string == SIGNATURE
    assert history.signature.string == SIGNATURE and history.subject_activity_key == fx.KEY
    assert (history.window.from_date, history.window.to_date, history.window.months) == ("2026-01-09", "2026-07-09", 6)
    assert (history.candidates, history.matched, history.truncated, history.max_matches) == (1, 1, False, MAX_HISTORY)
    [match] = history.matches
    assert (match.activity_key, match.date, match.iso_week, match.days_before, match.basis) == (
        fx.COMPARABLE_KEY, "2026-06-25", "2026-W26", 14, "plan",
    )
    assert match.planned is not None and match.planned.session_id == fx.COMPARABLE_SESSION_ID
    assert match.planned.workout_type == "threshold" and match.planned.match_inferred is False
    # The planned session's own revision and day, not its week's (the MCP pivot).
    assert (match.planned.session_revision, match.planned.date) == (1, "2026-06-25")
    assert match.anchors.as_of == "2026-06-25" and match.anchors.values == {"ftp": fx.COMPARABLE_FTP}
    assert match.conditions == {"state": "unlocated"} and match.has_stream is True
    summary = match.summary
    assert summary.segments == [f"rep:{n}" for n in range(1, 6)] and summary.reps == 5
    assert (summary.output_channel, summary.output_mean, summary.output_n) == ("power", 240.0, 300)
    assert (summary.hr_mean, summary.in_band_s, summary.in_band_share, summary.in_band_status) == (
        162.5, 1500.0, 1.0, "ok",
    )
    assert "power 240 W mean" in summary.line and "100 % of observed time" in summary.line
    # The dropped assessment store is read no more: a match carries no assessment ids.
    assert "assessments" not in match.model_dump()
    assert not any("assessment" in line for line in history.not_carried)
    assert history.as_of is None  # the activity_key form reads no clock


def test_the_subject_itself_and_later_sessions_are_never_comparables(two_rides):
    """Read from the EARLIER ride: the later one is after it, so nothing matches."""
    with use_athlete(two_rides), analytics_memo(), open_session() as s:
        history = SessionHistory.model_validate(session_history(s, activity_key=fx.COMPARABLE_KEY))
    assert (history.candidates, history.matched, history.matches) == (0, 0, [])


def test_the_signature_form_takes_a_pinned_day_and_a_bound(two_rides):
    with use_athlete(two_rides), analytics_memo(), open_session() as s:
        both = SessionHistory.model_validate(session_history(s, signature=SIGNATURE, as_of=fx.AS_OF, months=1))
        bounded = build_history(s, signature=SIGNATURE, as_of=fx.CLOCK.date(), months=1, limit=1)
        with pytest.raises(ValueError, match="exactly one of"):
            session_history(s, activity_key=fx.KEY, signature=SIGNATURE)
        with pytest.raises(ValueError, match="exactly one of"):
            session_history(s)
        with pytest.raises(ValueError, match="needs as_of"):
            build_history(s, signature=SIGNATURE)
        with pytest.raises(ValueError, match="months must be between 1 and 24"):
            session_history(s, activity_key=fx.KEY, months=25)
        with pytest.raises(ValueError, match="not a structure signature"):
            session_history(s, signature="5x5", as_of=fx.AS_OF)
    assert both.as_of == fx.AS_OF and both.subject_activity_key is None
    assert [m.activity_key for m in both.matches] == [fx.KEY, fx.COMPARABLE_KEY]  # newest first
    assert both.matches[0].days_before is None and (both.window.from_date, both.window.to_date) == (
        "2026-06-10", "2026-07-10",
    )
    assert (bounded.matched, len(bounded.matches), bounded.truncated, bounded.max_matches) == (2, 1, True, 1)


def test_an_unplanned_session_is_signed_from_its_intent_and_bouts():
    intent = {"primary": "threshold", "secondary": None, "structure": "long_intervals", "confidence": 0.8}
    with time_machine.travel(fx.CLOCK, tick=False):
        aid = fx.seed_five_by_five(with_plan=False, session_intent=intent)
        fx.seed_steady_run()
    with use_athlete(aid), analytics_memo(), open_session() as s:
        ride = subject_signature(load_subject(s, fx.KEY))
        run = subject_signature(load_subject(s, fx.STEADY_KEY))
        history = SessionHistory.model_validate(session_history(s, activity_key=fx.STEADY_KEY))
    assert ride.string == "bike|intent:threshold|long_intervals|5x|work=270-390s|rest=210-300s|target=none"
    assert (ride.basis, ride.label, ride.work_steps, ride.targeting) == ("intent", "threshold", 5, "none")
    assert run.string == "run|none:unclassified|continuous|1x|work=2400-3600s|rest=none|target=none"
    assert history.signature.string == run.string and history.matched == 0


def test_a_candidate_whose_plan_trips_the_flatten_signs_from_its_bouts(two_rides, monkeypatch):
    """The subject swallows a flatten failure and reads bouts-only; a candidate must do the
    same rather than abort the whole read (and with it session_context)."""
    from traen.analytics.session_analysis import history as history_module

    def tripping(sport, structure):
        raise TypeError("a malformed stored repeat")

    monkeypatch.setattr(history_module, "flatten_plan", tripping)
    with use_athlete(two_rides), analytics_memo(), open_session() as s:
        by_plan = SessionHistory.model_validate(session_history(s, activity_key=fx.KEY))
        by_bouts = SessionHistory.model_validate(session_history(
            s, signature="bike|none:unclassified|intervals|5x|work=270-390s|rest=210-300s|target=none",
            as_of=fx.AS_OF,
        ))
        context = build_context(s, load_subject(s, fx.KEY), as_of=fx.CLOCK.date())
    # The subject still signs from its plan (its own flatten is the subject's), the candidate from its bouts.
    assert by_plan.signature.string == SIGNATURE and (by_plan.candidates, by_plan.matched) == (1, 0)
    assert [m.activity_key for m in by_bouts.matches] == [fx.KEY, fx.COMPARABLE_KEY]
    assert all(m.basis == "none" and m.planned is None for m in by_bouts.matches)
    assert context.comparables.status == "carried" and context.comparables.sessions == []


def test_the_context_carries_the_comparables_with_provenance(two_rides):
    with use_athlete(two_rides), analytics_memo(), open_session() as s:
        context = build_context(s, load_subject(s, fx.KEY), as_of=fx.CLOCK.date())
        alone = build_context(s, load_subject(s, fx.COMPARABLE_KEY), as_of=fx.CLOCK.date())
    comparables = context.comparables
    assert comparables.status == "carried" and comparables.signature == SIGNATURE
    assert (comparables.candidates, comparables.matched, comparables.truncated) == (1, 1, False)
    [match] = comparables.sessions
    assert match.activity_key == fx.COMPARABLE_KEY and match.anchors.values == {"ftp": fx.COMPARABLE_FTP}
    assert "the newest 1 of 1 comparable session(s)" in comparables.note and SIGNATURE in comparables.note
    [prov] = comparables.provenance
    assert (prov.kind, prov.as_of.isoformat()) == ("session_history", fx.AS_OF) and SIGNATURE in prov.ref
    assert any(p.kind == "session_history" for p in context.reads)
    assert len(comparables.sessions) <= CONTEXT_COMPARABLES
    assert alone.comparables.status == "carried" and alone.comparables.sessions == []
    assert "no comparable session in the 6 months before this one" in alone.comparables.note
    assert not any("typed empty slot" in line for line in NOT_CARRIED)


# ── a second read ────────────────────────────────────────────────────────────


def test_every_toolkit_ii_read_is_the_same_on_a_second_read(two_rides):
    with use_athlete(two_rides), open_session() as s:
        kinetics = session_kinetics(s, activity_key=fx.KEY, segment="rep:2", channel="hr", fit=True)
        rest = session_kinetics(s, activity_key=fx.KEY, segment="rest:2", channel="hr")
        compare = session_compare(s, activity_key=fx.KEY, a="rep:1", b="rep:1", channels=["power", "hr"],
                                  stats=[StatSpec(stat="mean")], b_activity_key=fx.COMPARABLE_KEY)
        history = session_history(s, activity_key=fx.KEY, months=6)
        by_signature = session_history(s, signature=SIGNATURE, as_of=fx.AS_OF, months=2)
    assert rest["recovery"]["preceding_rep"] == "rep:2"
    reads = [
        (session_kinetics, {"activity_key": fx.KEY, "segment": "rep:2", "channel": "hr", "fit": True}, kinetics),
        (session_kinetics, {"activity_key": fx.KEY, "segment": "rest:2", "channel": "hr"}, rest),
        (session_compare, {
            "activity_key": fx.KEY, "a": "rep:1", "b": "rep:1", "channels": ["power", "hr"],
            "stats": [{"stat": "mean"}], "b_activity_key": fx.COMPARABLE_KEY,
        }, compare),
        (session_history, {"activity_key": fx.KEY, "months": 6}, history),
        (session_history, {"signature": SIGNATURE, "as_of": fx.AS_OF, "months": 2}, by_signature),
    ]
    with use_athlete(two_rides), open_session() as s:
        for read, args, first in reads:
            assert read(s, **args) == first, read.__name__


def test_the_recovery_and_kinetics_reads_are_pure_over_the_stored_rows(ride):
    """The same call twice is the same result — the reproducibility half of the claim."""
    with use_athlete(ride), open_session() as s:
        subject = load_subject(s, fx.KEY)
        first = build_kinetics(subject, build_structure(subject), segment="rest:3", channel="hr", fit=False)
    with use_athlete(ride), open_session() as s:
        subject = load_subject(s, fx.KEY)
        second = build_kinetics(subject, build_structure(subject), segment="rest:3", channel="hr", fit=False)
    assert first.recovery is not None
    assert first.model_dump(mode="json", exclude_none=True) == second.model_dump(mode="json", exclude_none=True)
