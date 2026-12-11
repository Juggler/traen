"""Absolute targets and the intensity profile on every planned step (m003 TASK-008).

Each test seeds an athlete the way the product holds one: a week written through the
core plan write path (``tests.traen.plan_seed.seed_week``) and threshold anchors
planted as candidates (``anchor_candidate``) for the selection pipeline to choose —
never a hand-built threshold dict. The snapshot then resolves every target through
that pipeline, so a value asserted here is a value the pipeline produced.

- TEST-001 (FEAT-004, FIT-003): watts from FTP, pace per km from threshold pace,
  heart rate from LTHR (run and bike), pace per 100 m from a CSS offset or percent; a
  missing threshold, or one the pipeline does not trust, leaves the target relative and
  says so; a zone's label is written once, whatever the table calls it (Z2, Z5a,
  Endurance).
- The reading order (the owner's gate 1a, 2026-10-03): every range reads low number
  first, a pace from its faster end ("4:33–5:08"); watts and bpm are unchanged, and an
  open band keeps its form.
- TEST-002 (FEAT-005): the easy run is 8, 32 and 5 minutes; the sweet-spot block is
  10, 3 × 10 at 98 % with 2 × 5 at 52 %, 10; the swim's distance steps resolve with a
  CSS anchor and not without one; an open step and a strength session are unresolved.
- SEC-004: two athletes with different FTPs each read only their own watts.
- The failure path: a threshold read that raises leaves the snapshot rendering, every
  target relative, the error logged — never a 500.
- No query per step: a session of twenty steps costs what a session of one does.

Thresholds (all stored canonically, as ``zones_view`` requires): FTP 250 W, threshold
pace 4:00 /km (4.1667 m/s), run LTHR 168 bpm, bike LTHR 160 bpm, CSS 1:20 /100 m
(1.25 m/s).
"""

from __future__ import annotations

import datetime as dt

import pytest
import structlog
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine, event

from tests.traen.plan_seed import seed_week
from tests.traen.session_analysis_fixtures import anchor_candidate
from traen.analytics.threshold_state.declare import record_declared_candidate
from traen.analytics.zones_view import select_anchor
from traen.app.server import build_app
from traen.db.context import use_athlete
from traen.db.models import AnchorId, AnchorSport
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.pages.dashboard import plan_view as pv
from traen.plan.dates import iso_week_of
from traen.schemas.dashboard import IntensityTargetView, ProfileSegmentView, SessionView, StepView
from traen.timezone import athlete_today

pytestmark = pytest.mark.fail_closed  # tests the server (tests/traen/conftest.py, runs_fail_closed)

FTP = (AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W")
THRESHOLD_PACE = (AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, 1000.0 / 240.0, "m/s")
LTHR_RUN = (AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, 168.0, "bpm")
LTHR_BIKE = (AnchorSport.CYCLING, AnchorId.LTHR_CYCLING, 160.0, "bpm")
CSS = (AnchorSport.SWIMMING, AnchorId.CSS, 100.0 / 80.0, "m/s")
ALL_ANCHORS = (FTP, THRESHOLD_PACE, LTHR_RUN, LTHR_BIKE, CSS)

#: The board-matching week (plan TASK-002), plus a heart-rate run and a CSS percent swim.
WEEK_YAML = """\
iso_week: "__ISO_WEEK__"
sessions:
  - id: s_easyrun001
    day: mon
    sport: run
    title: Easy run
    purpose: aerobic base at a conversational effort
    prescription:
      description: easy aerobic run
      general_info: {title: Easy run, purpose: aerobic base, workout_type: easy, difficulty: 3}
      session_structure:
        - {type: segment, name: Warm-up, intent: warmup, activity: jog,
           prescription: {mode: time, time_minutes: 8},
           targets: {intensity: {zone: Z2, of: threshold_pace}}}
        - {type: segment, name: Steady, intent: work, activity: run,
           prescription: {mode: time, time_minutes: 32},
           targets: {intensity: {zone: Z2, of: threshold_pace}}}
        - {type: segment, name: Cool-down, intent: cooldown, activity: jog,
           prescription: {mode: time, time_minutes: 5},
           targets: {intensity: {zone: Z2, of: threshold_pace}}}
  - id: s_sweetspot1
    day: tue
    sport: bike
    title: Sweet spot three by ten
    purpose: raise sustainable power just under threshold
    prescription:
      description: sweet spot intervals
      general_info: {title: Sweet spot, purpose: sustainable power, workout_type: sweet_spot, difficulty: 7}
      session_structure:
        - {type: segment, name: Warm-up, intent: warmup, activity: easy_spin,
           prescription: {mode: time, time_minutes: 10},
           targets: {intensity: {zone: Z2, of: ftp}}}
        - type: block
          name: Main set
          intent: work
          children:
            - {type: segment, name: Sweet spot 1, intent: work, activity: ride,
               prescription: {mode: time, time_minutes: 10}, targets: {intensity: {percent: 98, of: ftp}}}
            - {type: segment, name: Easy 1, intent: recovery, activity: easy_spin,
               prescription: {mode: time, time_minutes: 5}, targets: {intensity: {percent: 52, of: ftp}}}
            - {type: segment, name: Sweet spot 2, intent: work, activity: ride,
               prescription: {mode: time, time_minutes: 10}, targets: {intensity: {percent: 98, of: ftp}}}
            - {type: segment, name: Easy 2, intent: recovery, activity: easy_spin,
               prescription: {mode: time, time_minutes: 5}, targets: {intensity: {percent: 52, of: ftp}}}
            - {type: segment, name: Sweet spot 3, intent: work, activity: ride,
               prescription: {mode: time, time_minutes: 10}, targets: {intensity: {percent: 98, of: ftp}}}
        - {type: segment, name: Cool-down, intent: cooldown, activity: easy_spin,
           prescription: {mode: time, time_minutes: 10}, targets: {rpe: {min: 2, max: 3}}}
  - id: s_techswim01
    day: wed
    sport: swim
    title: Technique swim
    purpose: catch drills and CSS pacing
    prescription:
      description: technique and pacing
      general_info: {title: Technique swim, purpose: catch and pacing, workout_type: drill,
        difficulty: 4, pool_length: "25m"}
      session_structure:
        - {type: segment, name: Warm-up, intent: warmup, activity: easy_swim,
           prescription: {mode: distance, distance_meters: 300},
           targets: {intensity: {zone: Endurance, of: css}}}
        - type: repeat
          name: Drills
          intent: technique
          repeat: {count: 6, label: "6 × 50"}
          children:
            - {type: segment, name: Catch drill, intent: technique, activity: drill,
               prescription: {mode: distance, distance_meters: 50}}
        - type: repeat
          name: Main set
          intent: work
          repeat: {count: 8, label: "8 × 100"}
          children:
            - {type: segment, name: Hold CSS plus five, intent: work, activity: swim,
               prescription: {mode: distance, distance_meters: 100},
               targets: {intensity: {offset: "+5s/100m", of: css}}}
            - {type: segment, name: Rest, intent: recovery, activity: rest,
               recovery: {style: wall_rest},
               prescription: {mode: time, time_seconds: 20}}
        - {type: segment, name: Cool-down, intent: cooldown, activity: easy_swim,
           prescription: {mode: distance, distance_meters: 400},
           targets: {rpe: {min: 1, max: 2}}}
  - id: s_hrrun00001
    day: thu
    sport: run
    title: Hill run by heart rate
    purpose: aerobic durability with one controlled climb
    prescription:
      description: steady by heart rate, then the climb
      general_info: {title: Hill run, purpose: durability, workout_type: hills, difficulty: 5}
      session_structure:
        - {type: segment, name: Steady, intent: work, activity: run,
           prescription: {mode: time, time_minutes: 50},
           targets: {intensity: {zone: Z2, of: lthr_run}}}
        - {type: segment, name: Surge, intent: work, activity: run,
           prescription: {mode: time, time_minutes: 3},
           targets: {intensity: {zone: Z5a, of: lthr_run}}}
        - {type: segment, name: Climb, intent: work, activity: hill_rep,
           prescription: {mode: open, open_instruction: to the top of the hill},
           targets: {intensity: {zone: Z3, of: threshold_pace}}}
  - id: s_strength01
    day: fri
    sport: strength
    title: Lower strength
    purpose: durability
    prescription:
      description: heavy lower-body maintenance dose
      general_info: {title: Lower strength, purpose: durability, workout_type: lower,
        estimated_duration_minutes: 20.0, difficulty: 5, equipment_needed: [barbell, rack]}
      blocks:
        - block_type: main
          title: Main lifts
          format: {kind: straight_sets}
          items:
            - type: exercise
              title: Back squat
              priority: must_do
              program_exercise_id: back-squat
              prescription_id: lower-a-back-squat
              dose: {mode: reps, sets: 4, reps: {min: 5, max: 5}, rest_after_item_seconds: 150, side: bilateral}
              effort_target: {mode: rir, min: 2, max: 2}
              load_prescription: {mode: kg, min: 85, max: 95}
  - id: s_longride01
    day: sat
    sport: bike
    title: Long ride
    purpose: aerobic endurance by heart rate
    prescription:
      description: long steady ride by heart rate
      general_info: {title: Long ride, purpose: endurance, workout_type: endurance, difficulty: 4}
      session_structure:
        - {type: segment, name: Endurance, intent: work, activity: ride,
           prescription: {mode: time, time_minutes: 90},
           targets: {intensity: {zone: Z2, of: lthr_bike}}}
  - id: s_mobility01
    day: sun
    sport: other
    title: Mobility
    purpose: keep the hips and ankles moving
    prescription:
      description: mobility routine
      duration_minutes: 15
      effort: easy
      activity_type: mobility
  - id: s_cssswim001
    day: sun
    sport: swim
    title: CSS steady
    purpose: hold a steady pace just under CSS
    prescription:
      description: steady swim just under CSS
      general_info: {title: CSS steady, purpose: steady pace, workout_type: threshold_css,
        difficulty: 5, pool_length: "25m"}
      session_structure:
        - {type: segment, name: Steady, intent: work, activity: swim,
           prescription: {mode: distance, distance_meters: 400},
           targets: {intensity: {percent: 95, of: css}}}
"""


def _seed(subject: str, anchors=ALL_ANCHORS, *, week_yaml: str = WEEK_YAML) -> str:
    """One athlete: the week through the core write path, the anchors as candidates."""
    aid = provision_user(subject)
    with use_athlete(aid):
        today = athlete_today()
    with use_subject(subject):  # the write path resolves its athlete from the subject
        seed_week(week_yaml.replace("__ISO_WEEK__", iso_week_of(today)), reason="seed the TASK-008 week")
    with use_athlete(aid), open_session() as session:
        for sport, anchor_id, value, unit in anchors:
            anchor_candidate(session, sport=sport, anchor_id=anchor_id, value=value, unit=unit, day=today)
    return aid


def _sessions(aid: str) -> dict[str, SessionView]:
    with use_athlete(aid), open_session() as session:
        today = athlete_today()
        payload = pv.build_plan_payload(session, as_of=today, requested_weeks=[iso_week_of(today)])
    return {view.id: view for week in payload.weeks for view in week.sessions}


def _steps(view: SessionView) -> dict[str, StepView]:
    """Every work and rest step by name, a group's children once."""
    out: dict[str, StepView] = {}

    def walk(steps: list[StepView]) -> None:
        for step in steps:
            if step.kind == "group":
                walk(step.children)
            else:
                out[step.name] = step

    walk(view.structure.steps)
    return out


def _profile(steps: list[StepView]) -> list[ProfileSegmentView]:
    """The session's profile as a client draws it: each work and rest step's segment
    in order, a group's children repeated ``count`` times (a block's once)."""
    out: list[ProfileSegmentView] = []
    for step in steps:
        if step.kind == "group":
            out += _profile(step.children) * (step.count or 1)
        else:
            out.append(step.profile)
    return out


def _absolute(step: StepView) -> tuple[str | None, str | None, str, str | None]:
    target = step.intensity_target
    assert target is not None
    return target.value, target.unit, target.relative, target.threshold


# ── TEST-001: absolute targets ───────────────────────────────────────────────


def test_bike_watts_from_ftp():
    ride = _sessions(_seed("ftp@example.invalid"))["s_sweetspot1"]
    steps = _steps(ride)
    # STORY-002's example: the work target reads 245 W (98% FTP).
    assert _absolute(steps["Sweet spot 1"]) == ("245", "W", "98% FTP", "FTP 250 W")
    assert steps["Sweet spot 1"].intensity_target.is_relative is False
    assert steps["Sweet spot 1"].targets[0] == "98% ftp"  # the chip today's screens read, kept first
    assert _absolute(steps["Easy 1"]) == ("130", "W", "52% FTP", "FTP 250 W")
    # A zone: the Coggan band of the athlete's own table, 55–75 % of 250 W.
    assert _absolute(steps["Warm-up"]) == ("138–188", "W", "Z2", "FTP 250 W")
    # RPE only: there is no threshold target to make absolute.
    assert steps["Cool-down"].intensity_target is None
    assert steps["Cool-down"].rpe == "RPE 2–3"


def test_run_pace_from_threshold_pace():
    run = _sessions(_seed("pace@example.invalid"))["s_easyrun001"]
    for step in _steps(run).values():
        # Z2 is 78–88 % of threshold SPEED: 4:33 /km to 5:08 /km, the faster pace first.
        assert _absolute(step) == ("4:33–5:08", "/km", "Z2", "Threshold pace 4:00 /km")


def test_heart_rate_from_lthr_run_and_bike():
    sessions = _sessions(_seed("hr@example.invalid"))
    run = _steps(sessions["s_hrrun00001"])
    assert _absolute(run["Steady"]) == ("143–151", "bpm", "Z2", "LTHR 168 bpm")
    # Friel's Z5a — a zone the Z1–Z7 assumption would miss.
    assert _absolute(run["Surge"]) == ("168–173", "bpm", "Z5a", "LTHR 168 bpm")
    ride = _steps(sessions["s_longride01"])
    assert _absolute(ride["Endurance"]) == ("130–144", "bpm", "Z2", "LTHR 160 bpm")


def test_swim_pace_per_100_m_from_a_css_offset_and_a_percent():
    sessions = _sessions(_seed("css@example.invalid"))
    swim = _steps(sessions["s_techswim01"])
    # STORY-002: "8 × 100 m", the absolute pace per 100 m, and the rest.
    main_set = sessions["s_techswim01"].structure.steps[2]
    assert (main_set.label, main_set.count, main_set.set_total) == ("8 × 100", 8, "800 m")
    assert _absolute(swim["Hold CSS plus five"]) == ("1:25", "/100 m", "CSS +5 s/100 m", "CSS 1:20 /100 m")
    assert swim["Rest"].measure == "20 s" and swim["Rest"].intensity_target is None
    # A named CSS band: 85–90 % of CSS speed (D256), 1:29 to 1:34 per 100 m, the faster pace first.
    assert _absolute(swim["Warm-up"]) == ("1:29–1:34", "/100 m", "Endurance", "CSS 1:20 /100 m")
    steady = _steps(sessions["s_cssswim001"])["Steady"]
    assert _absolute(steady) == ("1:24", "/100 m", "95% CSS", "CSS 1:20 /100 m")


def test_missing_threshold_keeps_the_target_relative_and_labelled():
    # FTP only: the ride resolves, everything the athlete has no threshold for stays
    # relative — said so, with no number invented in its place.
    sessions = _sessions(_seed("ftponly@example.invalid", (FTP,)))
    assert _steps(sessions["s_sweetspot1"])["Sweet spot 1"].intensity_target.is_relative is False
    expected = {
        ("s_easyrun001", "Steady"): ("Z2", "threshold_pace"),
        ("s_hrrun00001", "Steady"): ("Z2", "lthr_run"),
        ("s_longride01", "Endurance"): ("Z2", "lthr_bike"),
        ("s_techswim01", "Hold CSS plus five"): ("CSS +5 s/100 m", "css"),
        ("s_cssswim001", "Steady"): ("95% CSS", "css"),
    }
    for (session_id, name), (relative, of) in expected.items():
        step = _steps(sessions[session_id])[name]
        assert step.intensity_target == IntensityTargetView(of=of, relative=relative, is_relative=True)
    # The profile still draws a target that fixes its own share of the threshold (the owner,
    # 2026-10-05): a percent is percent / 100, a zone its band's midpoint, with no threshold
    # value needed. An offset is a fraction only of a known CSS, so it stays unresolved.
    assert _steps(sessions["s_cssswim001"])["Steady"].profile.intensity == 0.95
    for session_id, name in (("s_easyrun001", "Steady"), ("s_hrrun00001", "Steady"), ("s_longride01", "Endurance")):
        assert 0 < _steps(sessions[session_id])[name].profile.intensity < 1, (session_id, name)
    assert _steps(sessions["s_techswim01"])["Hold CSS plus five"].profile.intensity is None


def test_a_css_offset_of_zero_reads_as_css_alone():
    # "CSS +0 s/100 m" said a change that is not there (the design critic of 2026-12-02).
    assert pv._relative_label({"of": "css", "offset": "+0s/100m"}) == "CSS"
    assert pv._relative_label({"of": "css", "offset": "-0s/100m"}) == "CSS"
    assert pv._relative_label({"of": "css", "offset": "+5s/100m"}) == "CSS +5 s/100 m"
    assert pv._relative_label({"of": "css", "offset": "-3s/100m"}) == "CSS -3 s/100 m"


def test_a_relative_target_draws_at_the_same_share_with_or_without_its_threshold():
    """The profile's shape does not depend on whether the athlete has the threshold yet: a
    percent or zone target is drawn at its own share either way (FEAT-005, the owner's
    decision at gate 2)."""
    with_all = _sessions(_seed("relall@example.invalid"))
    ftp_only = _sessions(_seed("relftp@example.invalid", (FTP,)))
    for session_id, name in (("s_easyrun001", "Steady"), ("s_cssswim001", "Steady"), ("s_longride01", "Endurance")):
        resolved = _steps(with_all[session_id])[name]
        relative = _steps(ftp_only[session_id])[name]
        assert resolved.intensity_target.is_relative is False and relative.intensity_target.is_relative is True
        assert relative.profile.intensity == resolved.profile.intensity, (session_id, name)


def test_watts_follow_the_pipelines_verdict_not_a_stored_row():
    """FIT-003: a number reaches a target only when the selection pipeline trusts it. A
    bare self-declared FTP (no protocol) is a stored candidate the pipeline rates unusable
    — the Profile reads it as "not setting targets" — so the ride's targets stay relative."""
    aid = _seed("declared@example.invalid", ())
    with use_athlete(aid), open_session() as session:
        record_declared_candidate(
            session, AnchorSport.CYCLING, AnchorId.FTP, 250.0, athlete_today() - dt.timedelta(days=10),
            via="test_fixture",
        )
    with use_athlete(aid), open_session() as session:
        selected = select_anchor(session, AnchorSport.CYCLING, AnchorId.FTP)
    assert selected is not None and selected.value == 250.0  # stored and selected, just not trusted
    rep = _steps(_sessions(aid)["s_sweetspot1"])["Sweet spot 1"]
    assert rep.intensity_target == IntensityTargetView(of="ftp", relative="98% FTP", is_relative=True)


def test_no_thresholds_at_all_leaves_every_target_relative():
    ride = _sessions(_seed("none@example.invalid", ()))["s_sweetspot1"]
    rep = _steps(ride)["Sweet spot 1"]
    assert rep.intensity_target == IntensityTargetView(of="ftp", relative="98% FTP", is_relative=True)
    # Time still counts, and "98% FTP" is drawn at 0.98 with no FTP: the share is the
    # prescription's own, not an estimate (the owner, 2026-10-05).
    # Its zone too is the prescription's own: 98 % of FTP is Coggan's Z4, with or without an FTP.
    assert rep.profile == ProfileSegmentView(duration_s=600.0, intensity=0.98, zone_rank=4)


def test_a_zone_label_is_written_once():
    sessions = _sessions(_seed("zones@example.invalid"))
    zone_steps = [
        _steps(sessions["s_easyrun001"])["Steady"],
        _steps(sessions["s_sweetspot1"])["Warm-up"],
        _steps(sessions["s_hrrun00001"])["Surge"],
        _steps(sessions["s_techswim01"])["Warm-up"],
    ]
    for step in zone_steps:
        target = step.intensity_target
        assert target.relative in {"Z2", "Z5a", "Endurance"}
        written = [target.relative, target.value, target.unit, target.threshold]
        assert sum(target.relative in part for part in written) == 1, written
        assert not any("ZZ" in part for part in written + step.targets)
        assert step.targets[0] == target.relative  # the legacy chip a client showing the target skips


#: Each zone table walked from its open bottom, through Z2, to its open top: run pace,
#: run heart rate, watts and swim pace.
LADDER_WEEK_YAML = """\
iso_week: "__ISO_WEEK__"
sessions:
  - id: s_runladder1
    day: mon
    sport: run
    title: Run ladder
    purpose: every run band's reading order
    prescription:
      description: one step per band
      general_info: {title: Run ladder, purpose: reading order, workout_type: mixed, difficulty: 5}
      session_structure:
        - {type: segment, name: Pace Z1, intent: work, activity: run,
           prescription: {mode: time, time_minutes: 10}, targets: {intensity: {zone: Z1, of: threshold_pace}}}
        - {type: segment, name: Pace Z2, intent: work, activity: run,
           prescription: {mode: time, time_minutes: 10}, targets: {intensity: {zone: Z2, of: threshold_pace}}}
        - {type: segment, name: Pace Z5c, intent: work, activity: run,
           prescription: {mode: time, time_minutes: 1}, targets: {intensity: {zone: Z5c, of: threshold_pace}}}
        - {type: segment, name: HR Z1, intent: work, activity: run,
           prescription: {mode: time, time_minutes: 10}, targets: {intensity: {zone: Z1, of: lthr_run}}}
        - {type: segment, name: HR Z2, intent: work, activity: run,
           prescription: {mode: time, time_minutes: 10}, targets: {intensity: {zone: Z2, of: lthr_run}}}
        - {type: segment, name: HR Z5c, intent: work, activity: run,
           prescription: {mode: time, time_minutes: 1}, targets: {intensity: {zone: Z5c, of: lthr_run}}}
  - id: s_bikeladder
    day: tue
    sport: bike
    title: Bike ladder
    purpose: every power band's reading order
    prescription:
      description: one step per band
      general_info: {title: Bike ladder, purpose: reading order, workout_type: mixed, difficulty: 5}
      session_structure:
        - {type: segment, name: Watts Z1, intent: work, activity: ride,
           prescription: {mode: time, time_minutes: 10}, targets: {intensity: {zone: Z1, of: ftp}}}
        - {type: segment, name: Watts Z2, intent: work, activity: ride,
           prescription: {mode: time, time_minutes: 10}, targets: {intensity: {zone: Z2, of: ftp}}}
        - {type: segment, name: Watts Z6, intent: work, activity: ride,
           prescription: {mode: time, time_minutes: 1}, targets: {intensity: {zone: Z6, of: ftp}}}
  - id: s_swimladder
    day: wed
    sport: swim
    title: Swim ladder
    purpose: every CSS band's reading order
    prescription:
      description: one step per band
      general_info: {title: Swim ladder, purpose: reading order, workout_type: mixed, difficulty: 5,
        pool_length: "25m"}
      session_structure:
        - {type: segment, name: CSS Recovery, intent: work, activity: swim,
           prescription: {mode: distance, distance_meters: 100}, targets: {intensity: {zone: Recovery, of: css}}}
        - {type: segment, name: CSS Endurance, intent: work, activity: swim,
           prescription: {mode: distance, distance_meters: 100}, targets: {intensity: {zone: Endurance, of: css}}}
        - {type: segment, name: CSS Sprint, intent: work, activity: swim,
           prescription: {mode: distance, distance_meters: 50}, targets: {intensity: {zone: Sprint, of: css}}}
"""


def _ends(written: str) -> tuple[float, float]:
    """A closed range's two numbers, an m:ss read as seconds: "4:33–5:08" → (273, 308)."""

    def number(part: str) -> float:
        minutes, _, seconds = part.rpartition(":")
        return int(minutes or 0) * 60 + float(seconds)

    first, last = written.split("–")
    return number(first), number(last)


def test_every_range_reads_low_number_first_and_an_open_band_keeps_its_form():
    """The reading order the owner chose at gate 1a (2026-10-03): a range reads low to
    high, as a runner reads it. A pace's faster end has the smaller m:ss, so it comes
    first; watts and bpm already started from the lower number and are unchanged. An
    open band keeps its form: a pace this slow or slower is "≥", this fast or faster
    "≤"; watts and bpm are "<" under a bound and "≥" over one."""
    sessions = _sessions(_seed("ladder@example.invalid", week_yaml=LADDER_WEEK_YAML))
    steps = {name: step for view in sessions.values() for name, step in _steps(view).items()}
    written = {name: (step.intensity_target.value, step.intensity_target.unit) for name, step in steps.items()}
    assert written == {
        "Pace Z1": ("≥5:08", "/km"), "Pace Z2": ("4:33–5:08", "/km"), "Pace Z5c": ("≤3:36", "/km"),
        "CSS Recovery": ("≥1:34", "/100 m"), "CSS Endurance": ("1:29–1:34", "/100 m"),
        "CSS Sprint": ("≤1:14", "/100 m"),
        "Watts Z1": ("<138", "W"), "Watts Z2": ("138–188", "W"), "Watts Z6": ("≥300", "W"),
        "HR Z1": ("<143", "bpm"), "HR Z2": ("143–151", "bpm"), "HR Z5c": ("≥178", "bpm"),
    }
    # The rule itself, on every closed range of every unit: its first number is its lower.
    closed = {name: value for name, (value, _unit) in written.items() if "–" in value}
    assert set(closed) == {"Pace Z2", "CSS Endurance", "Watts Z2", "HR Z2"}
    for name, value in closed.items():
        first, last = _ends(value)
        assert first < last, (name, value)


def test_the_schema_refuses_a_half_resolved_target():
    with pytest.raises(ValidationError):
        IntensityTargetView(of="ftp", relative="98% FTP", is_relative=True, value="245")
    with pytest.raises(ValidationError):
        IntensityTargetView(of="ftp", relative="98% FTP", is_relative=False, value="245", unit="W")
    with pytest.raises(ValidationError):
        ProfileSegmentView(duration_s=600.0, unresolved="open_step")
    with pytest.raises(ValidationError):
        ProfileSegmentView(intensity=0.83)


# ── TEST-002: the intensity profile ──────────────────────────────────────────


def test_easy_run_profile_is_8_32_and_5_minutes():
    run = _sessions(_seed("easy@example.invalid"))["s_easyrun001"]
    # Z2 of threshold speed is 78–88 %: its midpoint, as the forecast estimator reads it.
    assert _profile(run.structure.steps) == [
        ProfileSegmentView(duration_s=480.0, intensity=0.83, zone_rank=2),
        ProfileSegmentView(duration_s=1920.0, intensity=0.83, zone_rank=2),
        ProfileSegmentView(duration_s=300.0, intensity=0.83, zone_rank=2),
    ]
    assert run.structure.profile_unresolved is None


def test_sweet_spot_profile_follows_the_block():
    ride = _sessions(_seed("block@example.invalid"))["s_sweetspot1"]
    segments = _profile(ride.structure.steps)
    assert [s.duration_s for s in segments] == [600.0, 600.0, 300.0, 600.0, 300.0, 600.0, 600.0]
    # Z2's midpoint, then the block at its own percentages, then an RPE-only cool-down
    # whose intensity is not guessed.
    assert [s.intensity for s in segments] == [0.65, 0.98, 0.52, 0.98, 0.52, 0.98, None]
    # Each in the colour of its zone: Z2, the block's Z4 and its Z1 recoveries; none guessed for the RPE.
    assert [s.zone_rank for s in segments] == [2, 4, 1, 4, 1, 4, None]


def test_swim_distance_steps_resolve_with_a_css_anchor():
    swim = _sessions(_seed("swim@example.invalid"))["s_techswim01"]
    segments = _profile(swim.structure.steps)
    assert len(segments) == 1 + 6 + 2 * 8 + 1
    assert all(s.unresolved is None for s in segments)
    warm_up, drill, rep, rest, cool_down = segments[0], segments[1], segments[7], segments[8], segments[-1]
    # 300 m at Endurance's 87.5 % (0.85-0.90 since D256).
    assert warm_up == ProfileSegmentView(duration_s=274.3, intensity=0.875, zone_rank=2)
    assert drill == ProfileSegmentView(duration_s=61.5)                      # untargeted: the estimator's default
    # 1:25 /100 m is 94 % of CSS speed: the Tempo zone (0.90-0.95 since D256, E-S249), in Z3's colour.
    assert rep == ProfileSegmentView(duration_s=85.0, intensity=0.941, zone_rank=3)
    assert rest == ProfileSegmentView(duration_s=20.0)
    # RPE 1–2: the estimator's RPE pace in the swim's own zone system (session stimulus
    # W2a), as the derived duration times it. The range reads its midpoint, 1.5, Coggan's L1
    # (E-S129): 400 m at 82.5 % of CSS speed, the Recovery zone read by the open-bottom rule
    # (0.80-0.85 since D256; at the range's top it read Endurance).
    assert cool_down == ProfileSegmentView(duration_s=387.9)


def test_swim_distance_steps_are_unresolved_without_a_css_anchor():
    swim = _sessions(_seed("nocss@example.invalid", (FTP,)))["s_techswim01"]
    segments = _profile(swim.structure.steps)
    distance = [s for s in segments if s.duration_s is None]
    assert len(distance) == 1 + 6 + 8 + 1
    assert {s.unresolved for s in distance} == {"distance_without_speed_anchor"}
    assert [s.duration_s for s in segments if s.duration_s is not None] == [20.0] * 8  # the rests still count


def test_open_step_and_strength_session_are_unresolved():
    sessions = _sessions(_seed("open@example.invalid"))
    climb = _steps(sessions["s_hrrun00001"])["Climb"]
    # No duration to draw, but the intensity it can resolve is kept (Z3: 88–94 %).
    assert climb.profile == ProfileSegmentView(intensity=0.91, zone_rank=3, unresolved="open_step")
    strength = sessions["s_strength01"].structure
    assert strength.kind == "strength" and strength.profile_unresolved == "strength"
    assert strength.steps == []
    assert sessions["s_mobility01"].structure.profile_unresolved == "no_steps"
    for session_id in ("s_easyrun001", "s_sweetspot1", "s_techswim01", "s_hrrun00001", "s_longride01"):
        assert sessions[session_id].structure.profile_unresolved is None


# ── SEC-004: athlete scope ───────────────────────────────────────────────────


def _rep_target(client: TestClient, *, detail: bool = False) -> dict:
    if detail:
        response = client.get("/api/plan/sessions/s_sweetspot1")
        assert response.status_code == 200, response.text
        return response.json()["structure"]["steps"][1]["children"][0]["intensity_target"]
    response = client.get("/api/today")
    assert response.status_code == 200, response.text
    sessions = {s["id"]: s for week in response.json()["plan"]["weeks"] for s in week["sessions"]}
    return sessions["s_sweetspot1"]["preview"]["steps"][1]["children"][0]["intensity_target"]


def test_two_athletes_each_see_only_their_own_watts(monkeypatch):
    _seed("alice@example.invalid", (FTP,))
    _seed("bob@example.invalid", ((AnchorSport.CYCLING, AnchorId.FTP, 300.0, "W"),))
    with TestClient(build_app()) as client:
        monkeypatch.setenv("DEV_SUBJECT", "alice@example.invalid")
        alice = _rep_target(client)
        assert _rep_target(client, detail=True) == alice
        monkeypatch.setenv("DEV_SUBJECT", "bob@example.invalid")
        bob = _rep_target(client)
        assert _rep_target(client, detail=True) == bob
    assert (alice["value"], alice["threshold"]) == ("245", "FTP 250 W")
    assert (bob["value"], bob["threshold"]) == ("294", "FTP 300 W")


# ── The failure path ─────────────────────────────────────────────────────────


def test_a_failing_threshold_read_renders_relative_targets_and_is_logged(monkeypatch):
    _seed("failing@example.invalid")

    def _raise(*_args, **_kwargs):
        raise RuntimeError("threshold service down")

    monkeypatch.setattr(pv, "build_threshold_dict", _raise)
    monkeypatch.setenv("DEV_SUBJECT", "failing@example.invalid")
    with TestClient(build_app()) as client, structlog.testing.capture_logs() as logs:
        target = _rep_target(client)  # asserts the 200
    assert target == {
        "of": "ftp", "relative": "98% FTP", "is_relative": True,
        "value": None, "unit": None, "threshold": None,
    }
    warnings = [e for e in logs if e["event"] == "dashboard thresholds unavailable; session targets shown relative"]
    assert len(warnings) == 1
    assert warnings[0]["log_level"] == "warning" and isinstance(warnings[0]["exc_info"], RuntimeError)
    assert warnings[0]["error_type"] == "RuntimeError"


def test_the_whole_threshold_service_failing_is_never_a_500_on_today_or_the_snapshot(monkeypatch):
    """ARCH-005's failure clause, for every reader: with the selection pipeline itself
    raising, `/api/today` and the snapshot still answer 200, the session targets read relative, and the
    threshold history says plainly that the thresholds could not be read."""
    import traen.analytics.threshold_state.service as service
    import traen.analytics.zones_view as zones_view
    import traen.pages.dashboard.progress as progress

    _seed("down@example.invalid")

    def _raise(*_args, **_kwargs):
        raise RuntimeError("threshold service down")

    # Every way the dashboard reaches the pipeline: the service module (read at call
    # time by profile.py) and the two modules that import its function by name.
    for module in (service, zones_view, progress):
        monkeypatch.setattr(module, "get_threshold_state", _raise)
    monkeypatch.setenv("DEV_SUBJECT", "down@example.invalid")
    with TestClient(build_app()) as client:
        today = client.get("/api/today")
        response = client.get("/api/snapshot")
    assert today.status_code == 200, today.text
    assert response.status_code == 200, response.text
    body = response.json()
    sessions = {s["id"]: s for week in today.json()["plan"]["weeks"] for s in week["sessions"]}
    rep = sessions["s_sweetspot1"]["preview"]["steps"][1]["children"][0]["intensity_target"]
    assert rep["is_relative"] is True and rep["value"] is None
    (card,) = body["views"]["perf.threshold_history"]["options"]
    assert card["takeaway"] == progress.THRESHOLDS_UNREADABLE and card["plot"] is None


# ── No query per step ────────────────────────────────────────────────────────


def _one_session_week(segments: int) -> str:
    step = (
        "        - {type: segment, name: Rep %d, intent: work, activity: ride,\n"
        "           prescription: {mode: time, time_minutes: 2}, targets: {intensity: {percent: 90, of: ftp}}}\n"
    )
    return (
        'iso_week: "__ISO_WEEK__"\n'
        "sessions:\n"
        "  - id: s_stepcost01\n"
        "    day: tue\n"
        "    sport: bike\n"
        "    title: Step cost\n"
        "    purpose: count the reads\n"
        "    prescription:\n"
        "      description: steady\n"
        "      general_info: {title: Step cost, purpose: count, workout_type: tempo, difficulty: 5}\n"
        "      session_structure:\n" + "".join(step % i for i in range(segments))
    )


def _statements(aid: str) -> int:
    count = {"n": 0}

    def _count(*_args):
        count["n"] += 1

    event.listen(Engine, "before_cursor_execute", _count)
    try:
        _sessions(aid)
    finally:
        event.remove(Engine, "before_cursor_execute", _count)
    return count["n"]


def test_targets_and_profile_cost_no_query_per_step():
    one = _seed("one@example.invalid", (FTP,), week_yaml=_one_session_week(1))
    twenty = _seed("twenty@example.invalid", (FTP,), week_yaml=_one_session_week(20))
    _statements(one), _statements(twenty)  # a first build warms whatever it caches
    assert _statements(twenty) == _statements(one)
    steps = _steps(_sessions(twenty)["s_stepcost01"])
    assert len(steps) == 20 and {s.intensity_target.value for s in steps.values()} == {"225"}
