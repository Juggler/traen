"""Execution-flag rules: overreach / headroom / anchor_stale_low / neutral.

The DB assembly path (fetch + week summaries + wellness coverage) is a thin
wrapper; these cover the pure rules over pre-built rows, the adherence
aggregate, evidence mixing, and the week iterator. No session's HR drift is evidence (WORKLOG D239).

The comparison every rule reads (a session report's, passed in by activity id: ``comparisons``)
is built by the real comparator (``tests.traen.adherence_fixtures``), which states its deltas as
fractions: these tests used to store percents, a shape the comparator never writes, and so passed
while the flags never fired on real data (bug hunt BH-21). The stored column is never read: an
activity's own comparison is its matched session's (``tests/traen/app/test_live_adherence_readers.py``).
"""

from __future__ import annotations

import datetime
import json
import statistics
import uuid
from datetime import UTC
from datetime import datetime as dtt
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from tests.traen.adherence_fixtures import stored_adherence
from traen.analytics.efficiency import RPE_DELTA_BAND, session_efficiency
from traen.analytics.execution_flags import (
    EvidenceRow,
    _adherence_aggregate,
    _mix_evidence,
    flags_from_rows,
    persistent_channel,
    wellness_evidence,
)
from traen.analytics.week import WellnessFlag
from traen.db.models import ActivityResult
from traen.enums import SportType
from traen.plan.dates import iso_weeks_between
from traen.timezone import use_athlete_zone

#: Each fixture activity's comparison, by its id: what its session report would carry.
_COMPARED: dict[str, dict] = {}


def _act(day: int, *, compared: dict | None = None, **kw) -> ActivityResult:
    # `rpe` is the athlete's 1-10 rating, stored as a device row carries it of its own:
    # the watch's prompt, x 10 (OD-1). A device row's `rpe` column is a carried copy.
    if "rpe" in kw:
        kw["workout_rpe"] = kw.pop("rpe") * 10
    defaults = dict(
        id=uuid.uuid4(),
        sport_type=SportType.BIKE,
        started_at=dtt(2026, 7, day, 7, 0, tzinfo=UTC),
        duration_minutes=60,
        generated_by="test",
        # The production shape of a steady session: the bout detector called it
        # continuous on the ride's power AND the generated title is populated (it is on
        # 98 % of rows). The power basis is what lets its ratio read an expected RPE (E-S142).
        session_intent={"primary": "endurance", "structure": "continuous", "work_intensity_basis": "avg_power/ftp"},
        interval_summary="Bike: 60 min endurance @180w",
    )
    defaults.update(kw)
    activity = ActivityResult(**defaults)
    if compared is not None:
        _COMPARED[str(activity.id)] = compared
    return activity


def _compared(rows: list[ActivityResult]) -> dict[str, dict | None]:
    """The rows' comparisons by id, as ``flags_from_rows`` takes them."""
    return {str(a.id): _COMPARED.get(str(a.id)) for a in rows}


_INTERVALS = {"primary": "vo2max", "structure": "short_intervals"}


def _adherence(delta: float, target_metric: str = "power") -> dict:
    """Four 5-min reps each ``delta`` (a fraction) off a power target, or, with
    ``target_metric="heart_rate"``, off an LTHR-anchored one: as the comparator stores them."""
    if target_metric == "heart_rate":
        return stored_adherence([delta] * 4, of="lthr_bike", percent=95.0)
    return stored_adherence([delta] * 4)


def _clean(rows, completion=0.95):
    """flags_from_rows with wellness observed and clean."""
    return flags_from_rows(
        rows,
        persistent_wellness_rows=[],
        hrv_concern_rows=[],
        wellness_coverage=True,
        completion_rate=completion,
        comparisons=_compared(rows),
    )


def test_adherence_aggregate_reads_the_comparisons_sets_and_target_metric():
    """The mean of the sets' mean deltas, in PERCENT (the comparator states fractions:
    +8 % is 0.08), and the over/under bouts under the names the comparator writes them."""
    comparison = stored_adherence([0.08, 0.08, 0.08], [0.06, -0.06, -0.06])
    assert [s["mean_target_delta_pct"] for s in comparison["sets"]] == pytest.approx([0.08, -0.02])
    mean, over, under, metric = _adherence_aggregate(comparison)
    assert mean == pytest.approx(3.0)
    assert (over, under, metric) == (4, 2, "power")
    assert _adherence_aggregate(None) == (None, 0, 0, None)
    assert _adherence_aggregate({"applicable": False}) == (None, 0, 0, None)


def test_iso_weeks_in_window_spans_weeks():
    labels = iso_weeks_between(datetime.date(2026, 7, 1), datetime.date(2026, 7, 20))
    assert labels[0] == "2026-W27" and labels[-1] == "2026-W30" and len(labels) == 4


def test_mix_evidence_keeps_every_class_inside_the_cap():
    def rows(metric, n):
        return [
            EvidenceRow(date=datetime.date(2026, 7, d + 1), metric=metric, value=float(d))
            for d in range(n)
        ]

    mixed = _mix_evidence([rows("rpe_delta", 6), rows("target_delta_pct", 2), rows("hrv_trend:concern", 1)])
    assert len(mixed) == 6
    metrics = {r.metric for r in mixed}
    assert {"rpe_delta", "target_delta_pct", "hrv_trend:concern"} <= metrics


def test_headroom_flags_with_stale_anchor_and_confirmation():
    # 4 sessions across 2 ISO weeks beating power targets at low RPE; wellness
    # observed and clean; completion observed at 95%.
    rows = [
        _act(d, rpe=3, intensity_ratio=0.85, compared=_adherence(0.05))
        for d in (6, 8, 13, 15)
    ]
    by_name = {f.flag: f for f in _clean(rows)}
    headroom = by_name["headroom_candidate"]
    assert headroom.state == "confirmed" and headroom.sport == "bike"
    assert any(e.metric == "target_delta_pct" for e in headroom.evidence)
    stale = by_name["anchor_stale_low"]
    assert stale.state == "candidate" and "retest" in stale.summary


def test_headroom_confirmation_requires_observed_completion():
    rows = [
        _act(d, rpe=3, intensity_ratio=0.85, compared=_adherence(0.05))
        for d in (6, 8, 13, 15)
    ]
    flags = _clean(rows, completion=None)
    assert next(f for f in flags if f.flag == "headroom_candidate").state == "candidate"


def test_headroom_needs_wellness_coverage_and_clean_wellness():
    rows = [
        _act(d, rpe=3, intensity_ratio=0.85, compared=_adherence(0.05))
        for d in (6, 8, 13, 15)
    ]
    # No wellness data at all -> unknown, never clean -> no headroom flag.
    no_coverage = flags_from_rows(
        rows,
        persistent_wellness_rows=[],
        hrv_concern_rows=[],
        wellness_coverage=False,
        completion_rate=0.95,
        comparisons=_compared(rows),
    )
    assert "headroom_candidate" not in {f.flag for f in no_coverage}
    # A channel persistently adverse blocks it — sleep or resting HR as well as HRV.
    day = datetime.date(2026, 7, 10)
    adverse_day = [EvidenceRow(date=day, metric="sleep_duration_7d:low_mild", value=401.0)]
    with_adverse = flags_from_rows(
        rows,
        persistent_wellness_rows=adverse_day,
        hrv_concern_rows=[],
        wellness_coverage=True,
        completion_rate=0.95,
        comparisons=_compared(rows),
    )
    assert "headroom_candidate" not in {f.flag for f in with_adverse}


def test_anchor_stale_low_ignores_hr_fallback_targets():
    rows = [
        _act(d, rpe=3, intensity_ratio=0.85, compared=_adherence(0.05, target_metric="heart_rate"))
        for d in (6, 8, 13, 15)
    ]
    assert "anchor_stale_low" not in {f.flag for f in _clean(rows)}


def test_headroom_ignores_hr_fallback_targets():
    """OD-14 (science pre-review R1 item 10): headroom can lead Claude to raise load, so it rests
    on the evidence that can indict an anchor, the power- and pace-anchored overshoots. Four
    rides beating an LTHR target at RPE 3, wellness clean and completion 95 %, raised it; the
    same rides beating a power target still do."""
    hr_rows = [
        _act(d, rpe=3, intensity_ratio=0.85, compared=_adherence(0.05, target_metric="heart_rate"))
        for d in (6, 8, 13, 15)
    ]
    assert "headroom_candidate" not in {f.flag for f in _clean(hr_rows)}
    power_rows = [
        _act(d, rpe=3, intensity_ratio=0.85, compared=_adherence(0.05)) for d in (6, 8, 13, 15)
    ]
    headroom = next(f for f in _clean(power_rows) if f.flag == "headroom_candidate")
    assert headroom.state == "confirmed" and "4 sessions beat prescribed targets" in headroom.summary


def _under_target_rides(days: tuple[int, ...] = (6, 9, 12)) -> list[ActivityResult]:
    """Rides rated hard for their output (RPE 9 at 0.70: only an NP ratio carries an rpe_delta, the
    overreach rule's rating leg, E-S168), each 8 % under its power targets: the overreach fixture."""
    return [_act(d, rpe=9, intensity_ratio=0.70, compared=_adherence(-0.08)) for d in days]


def test_overreach_confirmation_requires_contemporaneous_hrv():
    rows = _under_target_rides()
    hrv_row = [EvidenceRow(date=datetime.date(2026, 7, 10), metric="hrv_trend:concern_candidate", value=48.0)]

    near = flags_from_rows(
        rows,
        persistent_wellness_rows=[],
        hrv_concern_rows=hrv_row,
        wellness_coverage=True,
        completion_rate=None,
        comparisons=_compared(rows),
    )
    over = next(f for f in near if f.flag == "overreach_candidate")
    assert over.state == "confirmed" and over.sport == "bike"
    assert any(e.metric.startswith("hrv_trend:") for e in over.evidence)  # the confirming row is exposed

    far_row = EvidenceRow(
        date=datetime.date(2026, 7, 28), metric="hrv_trend:concern_candidate", value=48.0
    )
    far = flags_from_rows(
        rows,
        persistent_wellness_rows=[],
        hrv_concern_rows=[far_row],
        wellness_coverage=True,
        completion_rate=None,
        comparisons=_compared(rows),
    )
    assert next(f for f in far if f.flag == "overreach_candidate").state == "candidate"


def _overreach(rows: list[ActivityResult]) -> list:
    return [f for f in flags_from_rows(rows, persistent_wellness_rows=[], hrv_concern_rows=[], wellness_coverage=True,
                                       completion_rate=None, comparisons=_compared(rows))
            if f.flag == "overreach_candidate"]


_LONG_STEADY_RIDE = {"primary": "endurance", "structure": "continuous", "work_intensity_basis": "avg_power/ftp",
                     "decoupling_basis": "power_hr"}


@pytest.mark.parametrize("intent", [_LONG_STEADY_RIDE, _INTERVALS | {"work_intensity_basis": "avg_power/ftp"}])
def test_long_rides_drifting_8_pct_beside_a_hard_rated_block_raise_no_overreach(intent):
    """WORKLOG D239 (E-S224, E-S225): no session's HR drift is overreach evidence. Two 3 h rides
    drifting 8 %, steady or not, beside a block rated harder than its output (a median rpe_delta at
    or above the band) and with no under-target session, raise no flag and leave no drift row;
    two under-target rides in their place still raise a candidate."""
    hard = [_act(d, rpe=9, intensity_ratio=0.70) for d in (6, 9, 12)]
    assert statistics.median(session_efficiency(a).rpe_delta for a in hard) >= RPE_DELTA_BAND
    drifting = [_act(d, duration_minutes=180, hr_pace_decoupling=8.0, session_intent=intent) for d in (7, 10)]
    assert _overreach(hard + drifting) == []
    flags = flags_from_rows(hard + drifting, persistent_wellness_rows=[], hrv_concern_rows=[], wellness_coverage=True,
                            completion_rate=None, comparisons=_compared(hard + drifting))
    assert [f.flag for f in flags] == ["neutral"]
    under = [_act(d, compared=_adherence(-0.08)) for d in (7, 10)]
    assert [f.state for f in _overreach(hard + under)] == ["candidate"]


@pytest.mark.parametrize(("stored", "intent"), [(5.2, {"decoupling_basis": "speed_hr"}), (5.27, {}),
                                                 (8.0, {"decoupling_basis": "hr_speed"})])
def test_a_rated_run_block_raises_no_overreach_whatever_its_drift(stored, intent):
    """Runs drifting past 5 % on either stored formula (item 29b, E-S160) raise nothing: a run has
    no rpe_delta (E-S168), and no drift is evidence (D239)."""
    rows = [
        _act(d, rpe=9, intensity_ratio=0.70, hr_pace_decoupling=stored, sport_type=SportType.RUN,
             session_intent={"primary": "endurance", "structure": "continuous",
                             "work_intensity_basis": "avg_speed/threshold_speed", **intent})
        for d in (6, 9, 12)
    ]
    assert _overreach(rows) == []


def test_the_under_target_leg_needs_two_sessions_beside_a_hard_rated_block():
    """The adverse-execution leg that stays: one under-target ride beside a block rated hard raises
    nothing; two at par raise nothing; two beside the hard block raise a candidate, never confirmed
    without a contemporaneous HRV concern (``_MIN_ADVERSE_SESSIONS``)."""
    hard = [_act(d, rpe=9, intensity_ratio=0.70) for d in (6, 9, 12)]
    at_par = [_act(d, rpe=5, intensity_ratio=0.78) for d in (6, 9, 12)]
    assert all(abs(session_efficiency(a).rpe_delta) < RPE_DELTA_BAND for a in at_par)

    def under(days: tuple[int, ...]) -> list[ActivityResult]:
        return [_act(d, compared=_adherence(-0.08)) for d in days]

    assert _overreach(hard + under((7,))) == []
    assert _overreach(at_par + under((7, 10))) == []
    assert [f.state for f in _overreach(hard + under((7, 10)))] == ["candidate"]


def test_reps_ridden_as_one_effort_are_under_target_sessions_beside_a_hard_rated_block():
    """A planned 4 x 10 min at tempo ridden wholly at endurance power gave four bouts, an interval
    analysis and a delta under target before WORKLOG D239's merge; now one continuous bout, no
    interval analysis and no delta, but rule 6b's verdict (``execution.reps_as_one_effort``). That
    session and a second one, beside a block rated harder than its output, raise the overreach
    candidate as before the merge, each an under-target row: no rep detected of 4 prescribed."""
    hard = [_act(6, rpe=9, intensity_ratio=0.70)]
    no_analysis = {"applicable": False, "reason": "no_interval_analysis"}
    merged = [_act(d, rpe=9, intensity_ratio=0.70, compared=no_analysis) for d in (9, 12)]
    rows = hard + merged
    assert statistics.median(session_efficiency(a).rpe_delta for a in rows) >= RPE_DELTA_BAND
    assert _overreach(rows) == []  # without the verdict: no under-target evidence

    flags = flags_from_rows(rows, persistent_wellness_rows=[], hrv_concern_rows=[], wellness_coverage=True,
                            completion_rate=None, comparisons=_compared(rows),
                            one_effort={str(a.id): 4 for a in merged})
    (over,) = [f for f in flags if f.flag == "overreach_candidate"]
    assert (over.state, over.sport) == ("candidate", "bike")
    assert "2 under-target sessions" in over.summary
    assert [e.agent_view() for e in over.evidence if e.metric == "reps_detected"] == [
        {"date": "2026-07-09", "metric": "reps_detected", "value": 0.0, "target": 4.0},
        {"date": "2026-07-12", "metric": "reps_detected", "value": 0.0, "target": 4.0},
    ]
    # Before the merge: the same rides' four endurance bouts, 20 % under their tempo targets.
    before = [_act(d, rpe=9, intensity_ratio=0.70, compared=_adherence(-0.20)) for d in (9, 12)]
    assert [f.state for f in _overreach(hard + before)] == ["candidate"]


def test_neutral_when_no_pattern():
    rows = [_act(6, rpe=6, intensity_ratio=0.78, compared=_adherence(0.005))]
    assert [f.flag for f in _clean(rows, completion=1.0)] == ["neutral"]


def test_the_words_week_review_publishes_speak_to_the_athletes_claude():
    """The MCP pivot (WP1) reworded the two agent-facing strings: no "mutation authority"
    (the agents' machinery), and no "block" (the season plan the pivot drops)."""
    from traen.analytics.execution_flags import ExecutionFlagsResult

    rows = [_act(d, rpe=3, intensity_ratio=0.85, compared=_adherence(0.05)) for d in (6, 8, 13, 15)]
    stale = next(f for f in _clean(rows) if f.flag == "anchor_stale_low")
    assert stale.summary.endswith("a retest would settle it before more sessions are targeted on it")
    assert "block" not in stale.summary
    view = ExecutionFlagsResult(as_of=datetime.date(2026, 7, 19), flags=[stale]).agent_view()
    confirmed = view["definitions"]["confirmed"]
    assert confirmed == (
        "an independent signal in the window already corroborates it — still one input, not a decision on its own"
    )
    assert "mutation" not in json.dumps(view)


# ---------------------------------------------------------------------------
# The stored delta is a fraction, the gates are percents (bug hunt BH-21)
# ---------------------------------------------------------------------------


def test_a_comparator_overshoot_is_evidence_in_percent_and_raises_headroom_and_a_stale_anchor():
    """Four sessions 8 % over their power targets, at RPE 3, across two ISO weeks, with
    completion observed at 95 %. The comparator stores each set's mean as 0.08; the flags gate
    a mean delta at ±3.0 PERCENT, so as stored nothing ever reached them."""
    adherence = stored_adherence([0.08] * 4)
    assert adherence["sets"][0]["mean_target_delta_pct"] == pytest.approx(0.08)
    assert adherence["sets"][0]["over_count"] == 4
    rows = [_act(d, rpe=3, intensity_ratio=0.85, compared=adherence) for d in (6, 8, 13, 15)]

    by_name = {f.flag: f for f in _clean(rows)}
    stale = by_name["anchor_stale_low"]
    assert [(e.metric, e.value, e.target) for e in stale.evidence] == [("target_delta_pct", 8.0, 3.0)] * 4
    assert "by 8.0% mean across 4 sessions" in stale.summary
    headroom = by_name["headroom_candidate"]
    assert headroom.state == "confirmed" and headroom.sport == "bike"
    assert {e.value for e in headroom.evidence if e.metric == "target_delta_pct"} == {8.0}


def test_a_comparator_undershoot_is_evidence_in_percent_and_supports_overreach():
    """Three rides 8 % under their power targets at RPE 9: under-target evidence, which the
    overreach rule needs twice. As a stored fraction (-0.08) it never reached -3.0. (Rides: the
    rule needs a median rpe_delta, which a run does not have, E-S168.)"""
    adherence = stored_adherence([-0.08] * 4, of="ftp", sport=SportType.BIKE)
    assert adherence["sets"][0]["under_count"] == 4
    rows = [
        _act(d, rpe=9, intensity_ratio=0.70, sport_type=SportType.BIKE,
             session_intent=_INTERVALS | {"work_intensity_basis": "avg_power/ftp"}, compared=adherence)
        for d in (6, 9, 12)
    ]
    flags = flags_from_rows(rows, persistent_wellness_rows=[], hrv_concern_rows=[], wellness_coverage=True,
                            completion_rate=None, comparisons=_compared(rows))
    over = next(f for f in flags if f.flag == "overreach_candidate")
    assert over.sport == "bike" and "3 under-target sessions" in over.summary
    assert {(e.metric, e.value, e.target) for e in over.evidence if e.metric == "target_delta_pct"} == {
        ("target_delta_pct", -8.0, -3.0)
    }


# ---------------------------------------------------------------------------
# Evidence dates and ISO weeks are the athlete's (bug hunt BH-58)
# ---------------------------------------------------------------------------

_CPH = ZoneInfo("Europe/Copenhagen")
_NYC = ZoneInfo("America/New_York")


def _at(local: dtt) -> dtt:
    """A local clock time as the naive-UTC instant ``started_at`` stores."""
    return local.astimezone(UTC).replace(tzinfo=None)


def _steady_hard_ride(local: dtt) -> ActivityResult:
    """A steady hour ride at RPE 9 for an output that costs about 4, 8 % under its power targets:
    the overreach rule's rating and under-target evidence, dated by the session (a ride: only an NP
    ratio carries an rpe_delta, E-S168)."""
    return _act(1, started_at=_at(local), rpe=9, intensity_ratio=0.70, compared=_adherence(-0.08))


def test_an_after_midnight_session_is_evidence_on_the_athletes_day_in_copenhagen():
    """00:30 on Monday 13 July in Copenhagen is 22:30 UTC on Sunday: the evidence is Monday's."""
    rows = [_steady_hard_ride(dtt(2026, 7, d, h, m, tzinfo=_CPH)) for d, h, m in ((13, 0, 30), (15, 7, 0), (17, 7, 0))]
    with use_athlete_zone(_CPH):
        flags = flags_from_rows(rows, persistent_wellness_rows=[], hrv_concern_rows=[], wellness_coverage=True,
                                completion_rate=None, comparisons=_compared(rows))
    over = next(f for f in flags if f.flag == "overreach_candidate")
    assert {e.date for e in over.evidence} == {datetime.date(2026, 7, d) for d in (13, 15, 17)}


def test_an_evening_session_is_evidence_on_the_athletes_day_in_new_york():
    """21:00 on Sunday 12 July in New York is 01:00 UTC on Monday: the evidence is Sunday's."""
    rows = [_steady_hard_ride(dtt(2026, 7, d, h, 0, tzinfo=_NYC)) for d, h in ((12, 21), (14, 7), (16, 7))]
    with use_athlete_zone(_NYC):
        flags = flags_from_rows(rows, persistent_wellness_rows=[], hrv_concern_rows=[], wellness_coverage=True,
                                completion_rate=None, comparisons=_compared(rows))
    over = next(f for f in flags if f.flag == "overreach_candidate")
    assert {e.date for e in over.evidence} == {datetime.date(2026, 7, d) for d in (12, 14, 16)}


def _overshoot_ride(local: dtt) -> ActivityResult:
    return _act(1, started_at=_at(local), rpe=3, intensity_ratio=0.85, compared=stored_adherence([0.08] * 4))


def test_headroom_confirms_on_the_athletes_iso_weeks_in_copenhagen():
    """Saturday, Sunday 23:30 and Monday 00:30 in Copenhagen: two ISO weeks (W28, W29) on the
    athlete's calendar, so the headroom is confirmed. On the UTC dates all three fell in W28."""
    rows = [_overshoot_ride(dtt(2026, 7, d, h, m, tzinfo=_CPH)) for d, h, m in ((11, 10, 0), (12, 23, 30), (13, 0, 30))]
    with use_athlete_zone(_CPH):
        headroom = next(f for f in _clean(rows) if f.flag == "headroom_candidate")
    assert headroom.state == "confirmed"
    assert max(e.date for e in headroom.evidence if e.metric == "target_delta_pct") == datetime.date(2026, 7, 13)


def test_headroom_stays_a_candidate_inside_one_new_york_week():
    """Saturday, Sunday morning and Sunday 21:00 in New York are one ISO week (W28) on the
    athlete's calendar: a candidate. On the UTC dates Sunday evening fell in W29 and confirmed it."""
    rows = [_overshoot_ride(dtt(2026, 7, d, h, 0, tzinfo=_NYC)) for d, h in ((11, 10), (12, 9), (12, 21))]
    with use_athlete_zone(_NYC):
        headroom = next(f for f in _clean(rows) if f.flag == "headroom_candidate")
    assert headroom.state == "candidate"
    assert max(e.date for e in headroom.evidence if e.metric == "target_delta_pct") == datetime.date(2026, 7, 12)


# ---------------------------------------------------------------------------
# The headroom gate's wellness veto: any one channel persistently adverse (WORKLOG D234)
# ---------------------------------------------------------------------------

_DAY = datetime.date(2026, 7, 10)


def _flag(metric: str, level: str, basis: str = "7d_mean", day: datetime.date = _DAY) -> WellnessFlag:
    return WellnessFlag(date=day, metric=metric, observed=1.0, z=1.2, level=level, basis=basis)


_HRV = _flag("overnight_hrv", "concern_candidate", basis="hrv_7d_trend")
_RHR = _flag("resting_hr", "high_mild")
_SLEEP = _flag("sleep_duration", "low_mild")


def _headroom(flags, ill_days: dict[datetime.date, str] | None = None) -> bool:
    """Whether four rides beating power targets at RPE 3 over two weeks, completion 95 % and the
    window's wellness covered, raise headroom beside these week-summary wellness flags: through
    ``wellness_evidence`` into ``flags_from_rows``, as ``build_execution_flags`` hands them."""
    rows = [_act(d, rpe=3, intensity_ratio=0.85, compared=_adherence(0.05)) for d in (6, 8, 13, 15)]
    persistent, hrv = wellness_evidence(flags, ill_days)
    found = flags_from_rows(rows, persistent_wellness_rows=persistent, hrv_concern_rows=hrv, wellness_coverage=True,
                            completion_rate=0.95, comparisons=_compared(rows), ill_days=ill_days)
    return "headroom_candidate" in {f.flag for f in found}


def test_headroom_fires_on_a_window_with_no_persistent_flag():
    assert _headroom([])


@pytest.mark.parametrize("flag", [_HRV, _flag("overnight_hrv", "alarm_candidate", basis="hrv_7d_trend"), _RHR,
                                  _SLEEP], ids=["hrv-concern", "hrv-alarm", "resting-hr-7d-high", "sleep-7d-low"])
def test_any_one_channel_persistently_adverse_withholds_headroom(flag):
    """The re-review of the adverse rule (E-S183): one channel alone vetoes headroom. The two-channel
    count it replaced fired on 22 real days, 21 of them HRV and resting HR, one overnight recording,
    and on shuffled weeks as often (E-S180)."""
    assert not _headroom([flag])
    (row,) = wellness_evidence([flag])[0]
    expected = f"hrv_trend:{flag.level}" if flag.basis == "hrv_7d_trend" else f"{flag.metric}_7d:{flag.level}"
    assert (row.date, row.metric) == (_DAY, expected)


def test_an_hrv_concern_inside_a_recorded_illness_still_withholds_headroom():
    """An ill week is no week of clean wellness: the concern's row carries the illness and still vetoes."""
    ill = {_DAY - datetime.timedelta(days=2): "i_ill0001"}
    persistent, hrv = wellness_evidence([_HRV], ill)
    assert [r.illness_id for r in persistent] == [r.illness_id for r in hrv] == ["i_ill0001"]
    assert not _headroom([_HRV], ill)


def test_headroom_fires_beside_a_good_direction_a_single_night_or_a_garmin_score():
    """A resting HR persistently LOW is the good direction; one night beyond the band is never a flag
    (the week summary emits none, E-S218), and Garmin's sleep score is no channel (E-S216): none of
    them is persistently adverse, so headroom still fires."""
    night = SimpleNamespace(date=_DAY, metric="resting_hr", observed=55.0, z=2.4, level="high_extreme",
                            basis="daily_point")
    for flag in (_flag("resting_hr", "low_mild"), night, _flag("sleep_score", "low_mild"),
                 _flag("sleep_duration", "high_strong")):
        assert persistent_channel(flag) is None
        assert _headroom([flag])
    with pytest.raises(ValidationError):
        _flag("resting_hr", "high_extreme", basis="daily_point")


def test_the_watch_composites_are_never_a_channel():
    """Stress and Body Battery are computed from the same heart-rate signal: never a channel, not even
    as a 7-day mean beside the HRV trend's concern, which alone vetoes."""
    watch = [_flag("stress_score", "high_strong"), _flag("body_battery_high", "low_strong")]
    assert [persistent_channel(f) for f in watch] == [None, None]
    assert [r.metric for r in wellness_evidence([_HRV, *watch])[0]] == ["hrv_trend:concern_candidate"]


def test_a_runs_overshoot_reads_a_stale_anchor_on_the_overshoot_alone():
    """A run has no rpe_delta (E-S168), so its anchor_stale_low reads the overshoot alone, as an
    unrated window does: four runs 8 % over their pace targets at RPE 9 read the stale anchor,
    and raise neither headroom nor overreach (both need a median delta)."""
    adherence = stored_adherence([0.08] * 4, of="threshold_pace", sport=SportType.RUN)
    rows = [
        _act(d, rpe=9, intensity_ratio=0.95, compared=adherence, sport_type=SportType.RUN,
             session_intent={"primary": "threshold", "structure": "short_intervals",
                             "work_intensity_basis": "avg_speed/threshold_speed"})
        for d in (6, 8, 13, 15)
    ]
    assert all(session_efficiency(a).rpe_delta is None for a in rows)
    flags = {f.flag for f in _clean(rows)}
    assert "anchor_stale_low" in flags
    assert not flags & {"headroom_candidate", "overreach_candidate"}
