"""The screen gallery's synthetic athlete (milestone m003, ARCH-014).

One invented athlete, written through the app's own write paths so every screen
renders what production would hold. Its week is the one the redesign's reference
boards showed (the boards are retired), so every screen has the same week behind it:

- **thresholds** the selection pipeline can resolve: FTP 250 W, a run threshold pace
  of 4:30/km, a running LTHR of 168 bpm and a CSS of 1:50/100 m;
- **the season**: `synthetic_athlete.py`'s macro (an A race ten weeks out,
  one block around today);
- **the board week**, placed by offset from today so the week always holds done work,
  today's session and coming work, whatever the weekday:

  ====== ==================================================== =========
  offset session                                              state
  ====== ==================================================== =========
  -5     long ride, 90 min                                    done
  -4     sweet-spot ride: 10 + 3 x 10 min at 98% FTP, 5 min   done
         recoveries at 52%, 10
  -3     rest
  -2     easy aerobic run, 8 + 32 min in Z2 + 5               done
  -1     technique swim: 300 + 6 x 50 drill + 8 x 100 at CSS  done
         +5 s with 20 s rest + 400
  0      easy aerobic run, 8 + 32 min in Z2 + 5               today
  +1     the sweet-spot ride again                            planned
  +2     the technique swim again                             planned
  +3     mobility, 15 min                                     planned
  +4     long ride, 90 min                                    planned
  ====== ==================================================== =========

- **device activities** with streams and splits for the done sessions;
- **twelve weeks of history** before them (manual activities on synthetic_athlete's
  template, Mondays off);
- **a wellness feed and an open 0-10 check-in** the athlete's Claude scheduled.

`long_text=True` swaps in long titles and notes, for the long-text state; `rest_day=True` leaves
today's run out, for Today's rest day; `thresholds=False` plants no threshold, so every target
reads relative (FEAT-004's "no threshold" state). Four options shape the Week screen's states (TASK-012):

- `nine_sessions=True` adds sessions to this week until it holds nine (UX-009's fit: all seven
  days visible at 375 x 812). One empty day stays a rest day; the extras fill the other empty
  days first, then double up the days with the fewest sessions, earliest first.
- `empty_week=True` leaves this week unplanned: its sessions still to come move to next week and
  the ones already past are left out, so the week is empty and the way on leads somewhere.
- `fixed_weeks=True` writes two more weeks whose progress does not depend on today's weekday, so
  a measure of the Week screen holds on any day the suite runs. Each holds the board week's days as
  a Tuesday sees them: Monday's technique swim, Tuesday's easy run, Wednesday's sweet-spot ride,
  Thursday's technique swim, Friday's mobility, Saturday's long ride, Sunday rest, and the week's
  note; with `nine_sessions=True`, a recovery run on Monday, strength and mobility on Tuesday and a
  recovery spin on Wednesday bring each to nine. **The fresh week**, `FRESH_WEEKS` ahead (past the
  board's last day, and before the commitment week), has nothing done yet. **The progressed week**,
  `PROGRESSED_WEEKS` back (before the history begins, so no other activity lands in it), is all
  past, in every state a row can take: done, done in part, modified and missed,
  Thursday missed whole (`PROGRESSED_DONE`). `fixed_monday(email, which)` names either week's Monday
  for its route.
- `stats=True` adds what the Stats cards read and the rest of the seed never writes, so every card, chip
  and range draws a plot: two years of device activities before the board's days (a run, a ride, a swim
  and a strength session a week with its sets, with zones, heart rate, power and VO2max), the years before them by the
  month back to the tenth (the oldest four imported-style: a duration only, its load the flat per-hour
  fallback), peak efforts at five depths from three weeks to near three years back, thresholds that have
  moved twice, two years of the body's readings (the nights before the wellness feed's, the 7-day HRV
  and weight), and the coach's spend this month and last. Every value is invented.
  Its weekly runs and rides are steady aerobic sessions (`STEADY_AEROBIC`), the only ones the Efficiency
  card counts.
- `unplanned=True` adds a ride home with its stream on the board's rest day, which no session planned: what
  the activity page is for, since a recording of a planned session opens the session.
- `suggestion=True` stores one suggestion of the athlete's, so Suggest shows its filled list.
- `busy_day=True` gives today three sessions, as a training camp's day has them: the board's run, a
  strength session already done (`BUSY_STRENGTH`, matched to a recording of today's) whose long title
  runs past a card's width, and a key swim still to come (`BUSY_SWIM`, a CSS set). The gallery's
  `busy-day` state captures this day for the UI review, so a reviewer sees Today as it is used.
- `shoes=True` adds the shoe screens' states (WP45): three shoes (`SHOES`: one past the limit set, one retired),
  the job's pick on today's run, the athlete's on a tempo run tomorrow (`SHOE_TEMPO`), a threshold test the day
  after with none (`SHOE_TEST`), and a self-report kept beside a watch run on the board's rest day (`KEPT_KEY`).
  The history's runs since the daily trainer's first day, and the board's done run, have no shoe. The shoes and
  the picks are written as rows (the job that picks is not here, and a shoe's first day is not a write the
  athlete makes). The table's states (WP46): a pin on fast intervals, and the race row's pin ended by the old
  racer's retirement.
- `week_states=True` adds the row states the board week never shows. **Two weeks back**, planned
  against the history's manual activities (synthetic_athlete's template), with Wednesday and
  Thursday recorded on a watch instead (`STATES_RECORDED`: the status ladder judges a recording's
  minutes, never a self-report's): Monday's run missed (the history takes Mondays off), Tuesday's
  run done, Wednesday's ride modified (50 min planned, 75 ridden), Thursday's tempo run a key
  session done in part (50 min of tempo between its warm-up and cool-down, 35 run), Friday's swim
  unplanned, the weekend done. **The commitment week**, `COMMITMENT_WEEKS` ahead: two sessions and
  a bike commute the athlete declared for that week only, its standing row on Wednesday. The week
  sits where nothing else the seed writes reaches, whatever the weekday: past the board's last day,
  which falls in next week from a Thursday on, and after the fresh week, so it holds its own sessions
  only. (It held two sessions under an open health report until the dashboard stopped showing holds,
  in the final-design cleanup.) `week_monday(email, COMMITMENT_WEEKS)` names its Monday for its route.

Everything is dated relative to today, so no fixture date rots. Not a test
module: it defines no `test_*` function.
"""

from __future__ import annotations

import datetime as dt
import math

import yaml

from tests.traen import session_analysis_fixtures as fx
from tests.traen.activity_fixtures import lifted_set
from tests.traen.e2e import synthetic_athlete as synth
from tests.traen.plan_seed import seed_macro, seed_week
from traen.analytics import ai_estimates
from traen.app.surface import use_tool_caller
from traen.db.context import use_athlete
from traen.db.models import (
    METRIC_ATTRIBUTES,
    ActivitySplit,
    AnchorId,
    AnchorSport,
    HrSource,
    PeakEffort,
    SportType,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.db.tenancy import provision_user, use_subject
from traen.enums import LoadBasis
from traen.swim_load import swim_load
from traen.timezone import athlete_today
from traen.tss import DURATION_FALLBACK_TSS_PER_HOUR

FTP_W = 250.0
#: Speed anchors are stored canonically in m/s (`zones_view` refuses anything else).
THRESHOLD_PACE_M_PER_S = 1000.0 / 270.0  # 4:30 per km
LTHR_RUN_BPM = 168.0
CSS_M_PER_S = 100.0 / 110.0  # 1:50 per 100 m

#: Planned-session ids: "s_" plus ten lowercase hex digits, the shape `new_session_id` mints (the plan and
#: the API's session routes accept any ten lowercase alphanumerics, `is_session_id`). Each hashes as the
#: readable id it replaced did (`hash` in web/src/lib/photos.js), so the gallery's photos stayed.
TODAY_RUN = "s_bfc9a0039e"
DONE_RUN = "s_b3ab200862"
DONE_RIDE = "s_72e0f00ae0"
DONE_SWIM = "s_3cf5f04813"
DONE_LONG_RIDE = "s_efe4900228"
PLANNED_RIDE = "s_fc49400452"
PLANNED_SWIM = "s_7240900dbd"
MOBILITY = "s_981de01c9b"
PLANNED_LONG_RIDE = "s_1d646025b0"

#: Today's two more sessions on a busy day (`busy_day=True`) and the recording of the done one.
BUSY_STRENGTH = "s_b05d000001"
BUSY_SWIM = "s_b05d000002"
BUSY_STRENGTH_KEY = "7300000009"
BUSY_STRENGTH_TITLE = "Strength A - squat, split squat, calf raises and core"

#: The nine-session week's extra sessions (`nine_sessions=True`), in the order they are placed.
EXTRA_IDS = ("s_16b1300b67", "s_16b1300b64", "s_16b1300b65", "s_16b1300b62", "s_16b1300b63")
NINE = 9

#: The fixed weeks (`fixed_weeks=True`), in weeks from this one: far enough out that nothing else the
#: seed writes reaches them, whatever the weekday. The fresh week comes before the commitment week
#: (`COMMITMENT_WEEKS`, below). The progressed week sits before the history's first
#: week (`HISTORY_WEEKS`, below), so it holds only its own activities.
FRESH_WEEKS = 2
PROGRESSED_WEEKS = -14
FIXED_WEEKS = {"fresh": FRESH_WEEKS, "progressed": PROGRESSED_WEEKS}
#: Each fixed week's session ids, in the order `fixed_sessions` writes them; the last three only with
#: `nine_sessions=True`.
FIXED_IDS = {
    "fresh": ("s_c5f0c003ab", "s_c5f0c003aa", "s_16b58015d3", "s_16b58015d4", "s_c5f0c003af", "s_c5f0c003ae",
              "s_c5f0c003ad", "s_ea6690119d", "s_ea6690119e"),
    "progressed": ("s_ecbf400032", "s_ecbf400031", "s_ecbf400030", "s_ecbf400037", "s_ecbf400036", "s_ecbf400035",
                   "s_ecbf400034", "s_20fe400483", "s_20fe400482"),
}
#: The progressed week's done sessions, by their place in FIXED_IDS: the sport and minutes of the
#: activity that did it ("laps": the board's swim, laps and all). A session not here is missed.
PROGRESSED_DONE = {
    0: ("swim", "laps"),  # Monday's technique swim, done
    1: ("run", 27),  # Tuesday's 45 min easy run, done in part
    2: ("bike", 95),  # Wednesday's hour of sweet spot, ridden long: modified, or in part without its intervals
    4: ("strength", 15),  # Friday's mobility, done
    5: ("bike", 90),  # Saturday's long ride, done
    7: ("strength", 15),  # Tuesday's strength and mobility, done
    8: ("bike", 30),  # Wednesday's recovery spin, done
}

#: The states weeks' sessions (`week_states=True`): two weeks back, then the commitment week.
STATES_MISSED = "s_f17f301602"
STATES_DONE = "s_f17f301601"
STATES_MODIFIED = "s_f17f301600"
STATES_PARTIAL = "s_f17f301607"
STATES_LONG = "s_f17f301606"
STATES_SUNDAY = "s_f17f301605"
STATES_COMMITMENT_RUN = "s_f17f301604"
STATES_COMMITMENT_RIDE = "s_38d6e0154a"
#: The states week's sessions a watch recorded (``week_states=True``), by day from its Monday: the
#: session, the sport and the minutes recorded. The history logs every other day by hand.
STATES_RECORDED = {2: (STATES_MODIFIED, "bike", 75), 3: (STATES_PARTIAL, "run", 35)}
#: The commitment week (`week_states=True`), in weeks from this one: the last week the seed writes,
#: past the fresh week, and the board's last day never reaches it (four days on lands in next week at
#: most), so it holds its own sessions only.
COMMITMENT_WEEKS = 3

#: Device activity keys for the done sessions.
RUN_KEY = "7300000001"
RIDE_KEY = "7300000002"
SWIM_KEY = "7300000003"
LONG_RIDE_KEY = "7300000004"
#: The ride home no session planned (`unplanned=True`).
UNPLANNED_RIDE_KEY = "7300000008"

HISTORY_WEEKS = 12

LONG_TITLE = "Easy aerobic run along the coast path with a relaxed, conversational effort throughout"
LONG_NOTE = (
    "Keep it easy today. Yesterday's swim and Tuesday's sweet-spot ride were both on target, and your "
    "resting heart rate is back at baseline this morning, so nothing changes. Hold the steady part in "
    "Zone 2 even if the legs feel fresh, because Saturday's long ride is the session that matters most "
    "this week and it needs you to arrive rested."
)


def _seg(name: str, intent: str, activity: str, prescription: dict, *, targets: dict | None = None,
         **extra) -> dict:
    step = {"type": "segment", "name": name, "intent": intent, "activity": activity,
            "prescription": prescription}
    if targets:
        step["targets"] = targets
    step.update(extra)
    return step


def _minutes(m: float) -> dict:
    return {"mode": "time", "time_minutes": float(m)}


def _metres(m: float) -> dict:
    return {"mode": "distance", "distance_meters": float(m)}


def _envelope(session_id: str, day: dt.date, sport: str, title: str, purpose: str, prescription: dict) -> dict:
    return {
        "id": session_id, "day": day.isoformat(), "sport": sport, "title": title, "purpose": purpose,
        "prescription": prescription,
    }


def easy_run(session_id: str, day: dt.date, *, title: str = "Easy aerobic run",
             description: str = "a comfortable, conversational effort; keep the breathing easy") -> dict:
    purpose = "build aerobic endurance with a steady, easy effort"
    return _envelope(session_id, day, "run", title, purpose, {
        "description": description,
        "general_info": {"title": title, "purpose": purpose, "workout_type": "easy",
                         "estimated_duration_minutes": 45.0, "difficulty": 3},
        "session_structure": [
            _seg("Warm-up", "warmup", "jog", _minutes(8)),
            _seg("Steady run", "work", "run", _minutes(32),
                 targets={"intensity": {"zone": "Z2", "of": "threshold_pace"}}),
            _seg("Cool-down", "cooldown", "jog", _minutes(5)),
        ],
    })


def sweet_spot_ride(session_id: str, day: dt.date) -> dict:
    title = "Sweet-spot intervals"
    purpose = "accumulate controlled work at a steady power"

    def work(n: int) -> dict:
        return _seg(f"Work {n}", "work", "ride", _minutes(10),
                    targets={"intensity": {"percent": 98, "of": "ftp"}})

    def recovery() -> dict:
        return _seg("Recovery", "recovery", "easy_spin", _minutes(5),
                    targets={"intensity": {"percent": 52, "of": "ftp"}}, recovery={"style": "easy_spin"})

    return _envelope(session_id, day, "bike", title, purpose, {
        "description": "three controlled sweet-spot blocks with easy spinning between",
        "general_info": {"title": title, "purpose": purpose, "workout_type": "sweet_spot",
                         "estimated_duration_minutes": 60.0, "difficulty": 6},
        "session_structure": [
            _seg("Warm-up", "warmup", "easy_spin", _minutes(10),
                 targets={"intensity": {"percent": 60, "of": "ftp"}}),
            {"type": "block", "name": "Main set", "intent": "work",
             "children": [work(1), recovery(), work(2), recovery(), work(3)]},
            _seg("Cool-down", "cooldown", "easy_spin", _minutes(10),
                 targets={"intensity": {"percent": 50, "of": "ftp"}}),
        ],
    })


def technique_swim(session_id: str, day: dt.date) -> dict:
    title = "Technique swim"
    purpose = "keep the stroke controlled through the main set"
    return _envelope(session_id, day, "swim", title, purpose, {
        "description": "technique first, then a controlled main set",
        "general_info": {"title": title, "purpose": purpose, "workout_type": "aerobic_endurance",
                         "pool_length": "25m", "difficulty": 4},
        "session_structure": [
            _seg("Warm-up", "warmup", "easy_swim", _metres(300)),
            {"type": "repeat", "name": "Drills", "intent": "technique", "repeat": {"count": 6},
             "children": [_seg("Catch-up drill", "technique", "drill", _metres(50),
                               drill_info={"drill_name": "Catch-up", "focus_cue": "reach long before you pull",
                                           "drill_family": "catch_and_water_feel"})]},
            {"type": "repeat", "name": "Main set", "intent": "work", "repeat": {"count": 8},
             "children": [
                 _seg("Main rep", "work", "swim", _metres(100),
                      targets={"intensity": {"offset": "+5s/100m", "of": "css"}}),
                 _seg("Rest", "recovery", "rest", {"mode": "time", "time_seconds": 20.0}),
             ]},
            _seg("Cool-down", "cooldown", "easy_swim", _metres(400)),
        ],
    })


def css_swim(session_id: str, day: dt.date) -> dict:
    """A key swim: threshold work at CSS is a hard workout type, so the plan marks it key."""
    title = "CSS swim"
    purpose = "hold CSS pace evenly through the main set"
    return _envelope(session_id, day, "swim", title, purpose, {
        "description": "a full warm-up, then even 200s at CSS",
        "general_info": {"title": title, "purpose": purpose, "workout_type": "threshold_css",
                         "pool_length": "25m", "difficulty": 7},
        "session_structure": [
            _seg("Warm-up", "warmup", "easy_swim", _metres(400)),
            {"type": "repeat", "name": "Main set", "intent": "work", "repeat": {"count": 6},
             "children": [
                 _seg("CSS 200", "work", "swim", _metres(200),
                      targets={"intensity": {"offset": "+0s/100m", "of": "css"}}),
                 _seg("Rest", "recovery", "rest", {"mode": "time", "time_seconds": 20.0}),
             ]},
            _seg("Cool-down", "cooldown", "easy_swim", _metres(200)),
        ],
    })


def long_ride(session_id: str, day: dt.date) -> dict:
    title = "Long ride"
    purpose = "aerobic durability on a steady, easy ride"
    return _envelope(session_id, day, "bike", title, purpose, {
        "description": "steady endurance riding; fuel early",
        "general_info": {"title": title, "purpose": purpose, "workout_type": "endurance",
                         "estimated_duration_minutes": 90.0, "difficulty": 4},
        "session_structure": [
            _seg("Endurance", "work", "ride", _minutes(90), targets={"intensity": {"zone": "Z2", "of": "ftp"}}),
        ],
    })


def mobility(session_id: str, day: dt.date, *, title: str = "Mobility") -> dict:
    purpose = "keep the hips and ankles moving between sessions"

    def item(name: str, slug: str) -> dict:
        return {"type": "exercise", "title": name, "program_exercise_id": slug, "prescription_id": f"mob-a-{slug}",
                "priority": "must_do",
                "dose": {"mode": "reps", "sets": 2, "reps": {"min": 8, "max": 8}, "side": "each_side",
                         "rest_after_item_seconds": 30}}

    return _envelope(session_id, day, "strength", title, purpose, {
        "description": "a short mobility routine",
        "general_info": {"title": title, "purpose": purpose, "workout_type": "mobility",
                         "estimated_duration_minutes": 15.0, "equipment_needed": ["mat"], "difficulty": 2},
        "blocks": [{"block_type": "main", "title": "Mobility", "format": {"kind": "flow"}, "items": [
            item("Hip airplane", "hip-airplane"),
            item("Ankle rocker", "ankle-rocker"),
            item("World's greatest stretch", "worlds-greatest-stretch"),
            item("Calf raise", "calf-raise"),
        ]}],
    })


def short_run(session_id: str, day: dt.date, *, title: str, minutes: float) -> dict:
    purpose = "keep the legs turning over without adding fatigue"
    return _envelope(session_id, day, "run", title, purpose, {
        "description": "relaxed running; stop well before it feels like work",
        "general_info": {"title": title, "purpose": purpose, "workout_type": "recovery",
                         "estimated_duration_minutes": float(minutes), "difficulty": 2},
        "session_structure": [
            _seg("Easy run", "work", "run", _minutes(minutes),
                 targets={"intensity": {"zone": "Z1", "of": "threshold_pace"}}),
        ],
    })


def easy_spin(session_id: str, day: dt.date, *, title: str, minutes: float) -> dict:
    purpose = "recover with light pedalling"
    return _envelope(session_id, day, "bike", title, purpose, {
        "description": "light spinning, high cadence",
        "general_info": {"title": title, "purpose": purpose, "workout_type": "recovery",
                         "estimated_duration_minutes": float(minutes), "difficulty": 1},
        "session_structure": [
            _seg("Spin", "work", "easy_spin", _minutes(minutes),
                 targets={"intensity": {"percent": 50, "of": "ftp"}}),
        ],
    })


def tempo_run(session_id: str, day: dt.date, *, minutes: float) -> dict:
    """A key run: tempo is a hard workout type, so the plan marks it key."""
    title = "Tempo run"
    purpose = "hold a steady, comfortably hard pace"
    return _envelope(session_id, day, "run", title, purpose, {
        "description": "settle into the tempo pace after a full warm-up",
        "general_info": {"title": title, "purpose": purpose, "workout_type": "tempo",
                         "estimated_duration_minutes": float(minutes), "difficulty": 7},
        "session_structure": [
            _seg("Warm-up", "warmup", "jog", _minutes(15)),
            _seg("Tempo", "work", "run", _minutes(minutes - 25),
                 targets={"intensity": {"zone": "Z3", "of": "threshold_pace"}}),
            _seg("Cool-down", "cooldown", "jog", _minutes(10)),
        ],
    })


def _commitment_monday(today: dt.date) -> dt.date:
    """The commitment week's Monday (``week_states=True``): its sessions and its commitment."""
    return today - dt.timedelta(days=today.weekday()) + dt.timedelta(weeks=COMMITMENT_WEEKS)


def _states_monday(today: dt.date) -> dt.date:
    """The past states week's Monday (``week_states=True``): two weeks back."""
    return today - dt.timedelta(days=today.weekday()) - dt.timedelta(weeks=2)


def _states_recorded_days(today: dt.date) -> frozenset[dt.date]:
    """The days of the past states week a watch recorded (``STATES_RECORDED``)."""
    return frozenset(_states_monday(today) + dt.timedelta(days=offset) for offset in STATES_RECORDED)


def _states_sessions(today: dt.date) -> list[dict]:
    """The row states the board week never shows (``week_states=True``; see the module docstring)."""
    past = _states_monday(today)
    commitment = _commitment_monday(today)

    def on(start: dt.date, offset: int) -> dt.date:
        return start + dt.timedelta(days=offset)

    return [
        easy_run(STATES_MISSED, on(past, 0)),
        easy_run(STATES_DONE, on(past, 1)),
        easy_spin(STATES_MODIFIED, on(past, 2), title="Endurance ride", minutes=50),
        tempo_run(STATES_PARTIAL, on(past, 3), minutes=75),
        easy_spin(STATES_LONG, on(past, 5), title="Long ride", minutes=120),
        short_run(STATES_SUNDAY, on(past, 6), title="Long run", minutes=70),
        easy_run(STATES_COMMITMENT_RUN, on(commitment, 1)),
        sweet_spot_ride(STATES_COMMITMENT_RIDE, on(commitment, 3)),
    ]


def _seed_states_context(aid, today: dt.date) -> None:
    """The commitment week's standing commitment (``week_states=True``)."""
    from traen.coach.commitments import put_commitment
    from traen.plan.commitments import StandingCommitment

    monday = _commitment_monday(today)
    with use_athlete(aid), open_session() as s:
        put_commitment(s, StandingCommitment.model_validate({
            "label": "Bike commute", "sport": "bike", "active_from": monday,
            "active_to": monday + dt.timedelta(days=6),
            "recurrence": {"days": ["wed"], "times_per_day": 2},
            "expected": {"duration_minutes": 25.0, "distance_km": 9.0, "estimated_load": 15.0},
            "load_basis": "device", "consumes_availability": False,
            "match_rule": {"duration_minutes_min": 15, "duration_minutes_max": 40,
                           "distance_km_min": 6.0, "distance_km_max": 12.0},
        }), today=today)


def _extra_sessions(today: dt.date, board: list[dict]) -> list[dict]:
    """The sessions that bring this ISO week to nine (``nine_sessions=True``; see the module docstring)."""
    monday = today - dt.timedelta(days=today.weekday())
    days = [monday + dt.timedelta(days=i) for i in range(7)]
    held = {d: sum(1 for s in board if s["day"] == d.isoformat()) for d in days}
    rest = next((d for d in days if not held[d]), None)
    makers = [
        lambda sid, d: short_run(sid, d, title="Recovery run", minutes=25),
        lambda sid, d: mobility(sid, d, title="Strength and mobility"),
        lambda sid, d: easy_spin(sid, d, title="Recovery spin", minutes=30),
        lambda sid, d: short_run(sid, d, title="Strides", minutes=20),
        lambda sid, d: easy_spin(sid, d, title="Openers", minutes=40),
    ]
    extras = []
    for sid, make in zip(EXTRA_IDS, makers, strict=True):
        if sum(held.values()) >= NINE:
            break
        day = min((d for d in days if d != rest), key=lambda d: (held[d], d))
        held[day] += 1
        extras.append(make(sid, day))
    assert sum(held.values()) == NINE, "the board week left too few sessions in this week to reach nine"
    return extras


def fixed_sessions(which: str, monday: dt.date, *, nine_sessions: bool) -> list[dict]:
    """A fixed week's sessions (``fixed_weeks=True``; see the module docstring)."""
    ids = FIXED_IDS[which]

    def day(offset: int) -> dt.date:
        return monday + dt.timedelta(days=offset)

    sessions = [
        technique_swim(ids[0], day(0)),
        easy_run(ids[1], day(1)),
        sweet_spot_ride(ids[2], day(2)),
        technique_swim(ids[3], day(3)),
        mobility(ids[4], day(4)),
        long_ride(ids[5], day(5)),
    ]
    if nine_sessions:
        sessions += [
            short_run(ids[6], day(0), title="Recovery run", minutes=25),
            mobility(ids[7], day(1), title="Strength and mobility"),
            easy_spin(ids[8], day(2), title="Recovery spin", minutes=30),
        ]
    return sessions


def fixed_monday(email: str, which: str) -> str:
    """The Monday of a fixed week (``"fresh"`` or ``"progressed"``) for ``email``'s athlete, as the
    Week screen's route names it."""
    return week_monday(email, FIXED_WEEKS[which])


def board_sessions(today: dt.date, *, long_text: bool = False, rest_day: bool = False,
                   busy_day: bool = False) -> list[dict]:
    """The board week's sessions with their dates (see the module docstring's table); with
    ``rest_day``, without today's run; with ``busy_day``, two more today."""
    def day(offset: int) -> dt.date:
        return today + dt.timedelta(days=offset)

    sessions = [
        long_ride(DONE_LONG_RIDE, day(-5)),
        sweet_spot_ride(DONE_RIDE, day(-4)),
        easy_run(DONE_RUN, day(-2)),
        technique_swim(DONE_SWIM, day(-1)),
        easy_run(TODAY_RUN, day(0), title=LONG_TITLE if long_text else "Easy aerobic run",
                 **({"description": LONG_NOTE} if long_text else {})),
        sweet_spot_ride(PLANNED_RIDE, day(1)),
        technique_swim(PLANNED_SWIM, day(2)),
        mobility(MOBILITY, day(3)),
        long_ride(PLANNED_LONG_RIDE, day(4)),
    ]
    if busy_day:
        strength = mobility(BUSY_STRENGTH, day(0), title=BUSY_STRENGTH_TITLE)
        # Half an hour, so it is a card of its own rather than a line of the daily work.
        strength["prescription"]["general_info"] |= {"workout_type": "strength", "estimated_duration_minutes": 30.0}
        sessions[5:5] = [strength, css_swim(BUSY_SWIM, day(0))]
    return [s for s in sessions if not (rest_day and s["id"] == TODAY_RUN)]


def _iso_week(day: dt.date) -> str:
    iso = day.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _fixed_mondays(today: dt.date) -> dict[str, dt.date]:
    monday = today - dt.timedelta(days=today.weekday())
    return {which: monday + dt.timedelta(weeks=weeks) for which, weeks in FIXED_WEEKS.items()}


def _week_sessions(today: dt.date, *, long_text: bool, rest_day: bool, nine_sessions: bool,
                   empty_week: bool, week_states: bool = False, fixed_weeks: bool = False,
                   busy_day: bool = False) -> list[dict]:
    """The board week, shaped for the state asked for (see the module docstring)."""
    sessions = board_sessions(today, long_text=long_text, rest_day=rest_day, busy_day=busy_day)
    if week_states:
        sessions += _states_sessions(today)
    this_week = _iso_week(today)
    if nine_sessions:
        in_week = [s for s in sessions if _iso_week(dt.date.fromisoformat(s["day"])) == this_week]
        sessions += _extra_sessions(today, in_week)
    if fixed_weeks:
        for which, monday in _fixed_mondays(today).items():
            sessions += fixed_sessions(which, monday, nine_sessions=nine_sessions)
    if empty_week:
        kept = []
        for s in sessions:
            day = dt.date.fromisoformat(s["day"])
            if _iso_week(day) != this_week:
                kept.append(s)
            elif day >= today:
                kept.append(s | {"day": (day + dt.timedelta(days=7)).isoformat()})
        sessions = kept
    return sorted(sessions, key=lambda s: s["day"])


def _write_board_weeks(today: dt.date, *, long_text: bool, rest_day: bool, nine_sessions: bool = False,
                       empty_week: bool = False, week_states: bool = False, fixed_weeks: bool = False,
                       shoes: bool = False, busy_day: bool = False) -> None:
    weeks: dict[str, list[dict]] = {}
    sessions = _week_sessions(today, long_text=long_text, rest_day=rest_day, nine_sessions=nine_sessions,
                              empty_week=empty_week, week_states=week_states, fixed_weeks=fixed_weeks,
                              busy_day=busy_day)
    if shoes:
        sessions += [tempo_shoe_run(SHOE_TEMPO, today + dt.timedelta(days=1)),
                     threshold_test(SHOE_TEST, today + dt.timedelta(days=2))]
    for session in sorted(sessions, key=lambda s: s["day"]):
        weeks.setdefault(_iso_week(dt.date.fromisoformat(session["day"])), []).append(session)
    noted = {_iso_week(today)} | ({_iso_week(m) for m in _fixed_mondays(today).values()} if fixed_weeks else set())
    for iso_week, sessions in sorted(weeks.items()):
        doc: dict = {"iso_week": iso_week, "sessions": sessions}
        if iso_week in noted:
            doc["notes"] = LONG_NOTE if long_text else "Three easy sessions around one bike session."
        seed_week(yaml.safe_dump(doc, sort_keys=False), reason="gallery seed")


def _swim_laps(s, swim) -> None:
    """The technique swim's laps, as a done swim records them: warm-up, drills, main set, cool-down."""
    offset = 0
    for order, (kind, seconds, metres) in enumerate(
        [("warmup", 360, 300.0), ("work", 420, 300.0), ("work", 1080, 800.0), ("cooldown", 480, 400.0)], start=1,
    ):
        s.add(ActivitySplit(activity_result_id=swim.id, split_order=order, duration_seconds=seconds,
                            distance_meters=metres, split_type=kind, lap_trigger="manual", stream_offset_s=offset))
        offset += seconds


def _ride_channels() -> dict[str, list[float | None]]:
    """The done sweet-spot ride, 5 s bins: 10 min at 150 W, then 10 min work at
    245 W and 5 min at 130 W, three times without the last recovery, then 10 min at 120 W."""
    plan = [(600, 150.0), (600, 246.0), (300, 130.0), (600, 245.0), (300, 130.0), (600, 244.0), (600, 120.0)]
    power: list[float | None] = []
    hr: list[float | None] = []
    for seconds, watts in plan:
        bins = seconds // fx.STEP_S
        for b in range(bins):
            power.append(watts)
            base = 118.0 + (watts - 120.0) * 0.18
            hr.append(round(base + (6.0 * b / bins if watts > 200 else 0.0), 1))
    n = len(power)
    speed = 8.4
    return {
        "hr": hr, "power": power, "speed": [speed] * n, "cadence": [88.0] * n, "altitude": [30.0] * n,
        "distance": [round(speed * fx.STEP_S * (b + 1), 1) for b in range(n)],
    }


def _seed_done_activities(aid, today: dt.date) -> None:
    with use_athlete(aid), open_session() as s:
        run = fx.raw_and_result(
            s, key=RUN_KEY, sport=SportType.RUN, day=today - dt.timedelta(days=2), minutes=45,
            title="Easy aerobic run", distance_km=7.5, avg_hr=140, max_hr=151, load_score=42.0,
            hr_source=HrSource.WRIST_OPTICAL, planned_session_id=DONE_RUN,
            # Rated on the watch, as a run usually is (effort 3 as CR10 x 10, feel 4 on the 0-100 grid):
            # its record shows these as the answers and asks nothing.
            workout_rpe=30, feel=75,
        )
        fx.add_stream(s, run, fx.steady_run_channels(n=540, hr=140.0, speed=1000.0 / 360.0))
        offset = 0
        for order, seconds in enumerate((905, 900, 895), start=1):  # 6:02, 6:00, 5:58 per km
            s.add(ActivitySplit(activity_result_id=run.id, split_order=order, duration_seconds=seconds,
                                distance_meters=2500.0, split_type="work", lap_trigger="distance",
                                stream_offset_s=offset))
            offset += seconds
        # A run with a power meter stores both kinds of peak (``transformers/garmin.py``): its Curve tab
        # draws the pace curve only. Pace about 6:00 /km, slower than every Stats best effort.
        for metres, seconds in ((400.0, 136.0), (1000.0, 352.0), (5000.0, 1795.0)):
            s.add(PeakEffort(activity_result_id=run.id, sport_type=SportType.RUN, effort_type="pace",
                             distance_meters=metres, value=seconds, recorded_at=run.started_at))
        for seconds, watts in ((5, 330.0), (60, 268.0), (1200, 236.0)):
            s.add(PeakEffort(activity_result_id=run.id, sport_type=SportType.RUN, effort_type="power",
                             duration_seconds=seconds, value=watts, recorded_at=run.started_at))

        ride = fx.raw_and_result(
            s, key=RIDE_KEY, sport=SportType.BIKE, day=today - dt.timedelta(days=4), minutes=60,
            title="Sweet-spot intervals", distance_km=30.2, avg_hr=146, max_hr=162, avg_power=196,
            weighted_power=214, load_score=68.0, hr_source=HrSource.PAIRED_SENSOR, planned_session_id=DONE_RIDE,
        )
        fx.add_stream(s, ride, _ride_channels())
        offset = 0
        laps = [("warmup", 600, 150), ("work", 600, 246), ("recovery", 300, 130), ("work", 600, 245),
                ("recovery", 300, 130), ("work", 600, 244), ("cooldown", 600, 120)]
        for order, (kind, seconds, watts) in enumerate(laps, start=1):
            s.add(ActivitySplit(activity_result_id=ride.id, split_order=order, duration_seconds=seconds,
                                distance_meters=round(8.4 * seconds, 1), avg_power=watts, split_type=kind,
                                lap_trigger="manual", stream_offset_s=offset))
            offset += seconds

        swim = fx.raw_and_result(
            s, key=SWIM_KEY, sport=SportType.SWIM, day=today - dt.timedelta(days=1), minutes=45,
            title="Technique swim", distance_km=1.8, load_score=35.0, planned_session_id=DONE_SWIM,
        )
        _swim_laps(s, swim)

        long = fx.raw_and_result(
            s, key=LONG_RIDE_KEY, sport=SportType.BIKE, day=today - dt.timedelta(days=5), minutes=90,
            title="Long ride", distance_km=42.0, avg_hr=131, max_hr=145, avg_power=176, weighted_power=181,
            load_score=92.0, hr_source=HrSource.PAIRED_SENSOR, planned_session_id=DONE_LONG_RIDE,
        )
        fx.add_stream(s, long, fx.fade_ride_channels(minutes=90, power_w=180.0, fade_w=168.0,
                                                  hr_start=124.0, hr_end=138.0, speed=7.8))


def _seed_unplanned_ride(aid, today: dt.date) -> None:
    with use_athlete(aid), open_session() as s:
        ride = fx.raw_and_result(
            s, key=UNPLANNED_RIDE_KEY, sport=SportType.BIKE, day=today - dt.timedelta(days=3), minutes=60,
            title="Ride home", distance_km=28.1, avg_hr=127, max_hr=141, avg_power=178, weighted_power=180,
            load_score=48.0, hr_source=HrSource.PAIRED_SENSOR,
        )
        fx.add_stream(s, ride, fx.fade_ride_channels(minutes=60, power_w=180.0, fade_w=172.0,
                                                  hr_start=122.0, hr_end=134.0, speed=7.8))


def _seed_progressed_activities(aid, today: dt.date, *, nine_sessions: bool) -> None:
    """The progressed week's device activities (``fixed_weeks=True``): one for each done session in
    ``PROGRESSED_DONE``, on its day and linked to it."""
    monday = _fixed_mondays(today)["progressed"]
    sessions = {s["id"]: s for s in fixed_sessions("progressed", monday, nine_sessions=nine_sessions)}
    with use_athlete(aid), open_session() as s:
        for n, (sport, minutes) in PROGRESSED_DONE.items():
            session = sessions.get(FIXED_IDS["progressed"][n])
            if session is None:
                continue
            laps = minutes == "laps"
            row = fx.raw_and_result(
                s, key=f"73000002{n:02d}", sport=SportType(sport), day=dt.date.fromisoformat(session["day"]),
                minutes=45 if laps else minutes, title=session["title"], planned_session_id=session["id"],
                **({"distance_km": 1.8} if laps else {}),
            )
            if laps:
                _swim_laps(s, row)


def _seed_states_recordings(aid, today: dt.date) -> None:
    """The past states week's watch recordings (``STATES_RECORDED``): a device activity on each
    day, linked to its session, in place of the history's log for that day."""
    monday = _states_monday(today)
    with use_athlete(aid), open_session() as s:
        for offset, (session_id, sport, minutes) in STATES_RECORDED.items():
            fx.raw_and_result(
                s, key=f"73000004{offset:02d}", sport=SportType(sport), day=monday + dt.timedelta(days=offset),
                minutes=minutes, planned_session_id=session_id,
            )


def _seed_history(email: str, aid, today: dt.date, *, recorded: frozenset[dt.date] = frozenset()) -> None:
    """The history's manual activities, every day but Mondays and the days in ``recorded``."""
    from traen.app import tools

    first = today - dt.timedelta(weeks=HISTORY_WEEKS)
    last = today - dt.timedelta(days=7)
    with use_subject(email), use_athlete(aid), use_tool_caller("chat"):
        cursor = first
        while cursor <= last:
            if cursor.weekday() != 0 and cursor not in recorded:  # Mondays off
                sport, title, minutes, _wt, rpe, km = synth.WEEK_TEMPLATE[synth.DAYS[cursor.weekday()]]
                tools.log_activity(sport=sport, title=title, date=cursor.isoformat(), duration_minutes=minutes,
                                   start_time="07:00", distance_km=km, rpe=rpe)
            cursor += dt.timedelta(days=1)


#: The weeks of device activities behind the Stats cards (``stats=True``): two years of them, so every
#: range up to 2y reaches back over them, the first a week and a day before today (past the board's
#: first day, so no board session gains an unplanned row beside it).
STATS_WEEKS = 104
STATS_FIRST_BACK = 8
#: The calendar years Stats holds, this one included: before the weekly rows they go back by the
#: month to the tenth (WP24's Years chapter).
STATS_YEARS = 10
#: The oldest of those years are imported-style, as a spreadsheet of old training arrives: a duration
#: and nothing measured, so each row's load is the flat per-hour fallback (``load_basis`` duration)
#: and it has no distance. The Years cards stripe that load and their note names those years.
IMPORTED_YEARS = 4
#: The body's readings reach past the 2y range's start, and its week of grace.
BODY_DAYS = 2 * 365 + 21
#: A sport's peak efforts: bike watts by seconds, run seconds by metres.
#: What the bout detector stores on one continuous aerobic effort (``efficiency.steady_aerobic_session``):
#: the only sessions the Stats Efficiency card counts (E-S36).
STEADY_AEROBIC = {"session_intent": {"structure": "continuous", "work_intensity_basis": "avg_hr/lthr"},
                  "intensity_ratio": 0.82}
BIKE_PEAKS = {5: 900.0, 30: 600.0, 60: 450.0, 180: 360.0, 300: 330.0, 720: 300.0, 1200: 285.0, 3600: 250.0}
RUN_PEAKS = {400.0: 80.0, 800.0: 170.0, 1000.0: 220.0, 1609.0: 360.0, 3000.0: 720.0, 5000.0: 1230.0, 10000.0: 2600.0}
#: Days back to a ride with the curve's efforts (a run the day after), and how much better than the
#: most recent its efforts are: each range from 3m to 2y, and all time, has a best of its own.
PEAK_DAYS = ((20, 1.0), (150, 1.02), (300, 1.05), (600, 1.08), (1000, 1.1))


#: The lifts of the weekly strength session and today's weight, 2.5 kg up a quarter: one more for the legs than the
#: Strength card lists.
STATS_LIFTS = (
    ("Back squat", 100), ("Front squat", 80), ("Romanian deadlift", 90), ("Hip thrust", 110), ("Leg press", 160),
    ("Hack squat", 120), ("Leg extension", 60), ("Seated leg curl", 50), ("Bench press", 70), ("Seated cable row", 60),
)


def _stats_activities(s, today: dt.date) -> None:
    """A week of training at a time, varying a little week to week and block to block, so a plot has a
    shape: a run, a ride, a swim and a strength session each week."""
    rows = []
    key = 7300001000
    for week in range(STATS_WEEKS):
        back = STATS_FIRST_BACK + 7 * week
        lift = week % 4
        block = 10 * ((week // 13) % 2)  # thirteen weeks heavier, thirteen lighter
        for row in (
            {"sport": SportType.RUN, "back": back, "minutes": 50 + 10 * lift + block, "distance_km": 10.0 + lift,
             "avg_hr": 148 - lift, "vo2max": 50.0 + week % 3, "load_score": 55.0 + 5 * lift + block,
             "zone_distribution": {"Z1": 20.0, "Z2": 25.0 + 5 * lift, "Z3": 5.0}, **STEADY_AEROBIC},
            {"sport": SportType.BIKE, "back": back + 1, "minutes": 90 + 15 * lift + 2 * block,
             "distance_km": 35.0 + 5 * lift, "avg_hr": 136, "weighted_power": 190.0 + 3 * (week % 5),
             "vo2max": 54.0 + week % 2, "load_score": 80.0 + 8 * lift + block,
             "power_zone_distribution": {"Z2": 70.0 + 10 * lift, "Z4": 15.0, "Z5": 5.0}, **STEADY_AEROBIC},
            # A swim's week in tenths of a kilometre: 1.8 to 2.4 km.
            {"sport": SportType.SWIM, "back": back + 2, "minutes": 45, "distance_km": 1.8 + 0.2 * lift,
             "load_score": 35.0},
            {"sport": SportType.STRENGTH, "back": back + 3, "minutes": 40, "load_score": 25.0,
             "strength_sets": [
                 lifted_set(n, load - week // 13 * 2.5, 5, title=title, exercise=title.lower().replace(" ", "-"))
                 for n, (title, load) in enumerate(STATS_LIFTS, start=1)]},
        ):
            key += 1
            rows.append({"key": str(key), "sport": row["sport"], "day": today - dt.timedelta(days=row["back"]),
                         "minutes": row["minutes"], "title": "Stats history",
                         **{k: v for k, v in row.items() if k not in ("sport", "back", "minutes")}})
    fx.raw_and_results(s, rows)


def _stats_earlier_years(s, today: dt.date) -> None:
    """The years before the weekly rows, back to the tenth, by the month: a run, a ride and a swim on
    each month's 15th, some years more than others. The oldest are imported-style (``IMPORTED_YEARS``)."""
    first_weekly = today - dt.timedelta(days=STATS_FIRST_BACK + 7 * (STATS_WEEKS - 1) + 3)
    first_year = today.year - (STATS_YEARS - 1)
    rows = []
    key = 7300002000
    for year in range(first_year, today.year + 1):
        imported = year < first_year + IMPORTED_YEARS
        more = 1.0 + 0.15 * (year % 3)
        for month in range(1, 13):
            day = dt.date(year, month, 15)
            if day >= first_weekly:
                break
            for sport, minutes, km in ((SportType.RUN, 240, 40.0), (SportType.BIKE, 300, 90.0),
                                       (SportType.SWIM, 120, 6.0)):
                key += 1
                minutes = round(minutes * more)
                fields = (
                    {"load_score": (swim_load(minutes * 60.0) if sport == SportType.SWIM
                                    else round(minutes / 60 * DURATION_FALLBACK_TSS_PER_HOUR[sport], 1)),
                     "load_basis": LoadBasis.DURATION}
                    if imported else {"distance_km": round(km * more, 1), "load_score": round(minutes / 60 * 55.0, 1)}
                )
                rows.append({"key": str(key), "sport": sport, "day": day, "minutes": minutes,
                             "title": "Stats history", **fields})
    fx.raw_and_results(s, rows)


def _stats_peaks(s, today: dt.date) -> None:
    """The curve's efforts, on a ride and a run (the day after) at each of ``PEAK_DAYS``."""
    plan = [(sport, back + offset, edge) for back, edge in PEAK_DAYS
            for sport, offset in ((SportType.BIKE, 0), (SportType.RUN, 1))]
    made = fx.raw_and_results(s, [
        {"key": str(7300003000 + n), "sport": sport, "day": today - dt.timedelta(days=back), "minutes": 120,
         "distance_km": 60.0 if sport is SportType.BIKE else 21.0, "load_score": 120.0, "title": "Stats best efforts"}
        for n, (sport, back, _edge) in enumerate(plan)
    ])
    for row, (sport, _back, edge) in zip(made, plan, strict=True):
        ride = sport is SportType.BIKE
        for anchor, value in (BIKE_PEAKS if ride else RUN_PEAKS).items():
            s.add(PeakEffort(
                activity_result_id=row.id, sport_type=sport, effort_type="power" if ride else "pace",
                duration_seconds=anchor if ride else None, distance_meters=None if ride else anchor,
                value=value * edge if ride else value / edge, recorded_at=row.started_at,
            ))
    # The latest two of each were all out, so the best efforts card draws what they could hold now (D310, D312) and
    # the AI curve has efforts to stand beside (D318).
    s.add_all([SessionReport(raw_activity_id=row.raw_activity_id, source="dashboard", effort_label="all_out")
               for row, (_sport, back, _edge) in zip(made, plan, strict=True) if back <= 151])


#: How far each agent stands from the seed's curve, as a share: they agree within a few per cent.
AI_AGENTS = {"opus-1": -0.015, "opus-2": 0.0, "opus-3": 0.02}
#: Weeks back with an estimate: most of a year, eight weeks of it silent, and one week alone before that.
AI_WEEKS = (*range(18), *range(26, 44), 60)


def _stats_ai_estimates(s, today: dt.date) -> None:
    """Three AI agents' estimates of the curve and the zones each week, slowly rising to today (D318)."""
    size = {"bike": BIKE_PEAKS | {7200: 225.0},
            "run": {m: t / m * 1000 for m, t in RUN_PEAKS.items()} | {21097.5: 274.0, 42195: 292.0}}
    zones = {"bike": [138.0, 188.0, 225.0, 262.0], "run": [345.0, 300.0, 281.0, 259.0]}
    for back in AI_WEEKS:
        for source, off in AI_AGENTS.items():
            for sport, points in ai_estimates.POINTS.items():
                # Fitter each week, and one agent never quite sure of itself.
                level = 0.97 * (1 - back * 0.0012) * (1 + off * (1 + back % 3) / 3)
                scale = level if sport == "bike" else 1 / level
                ai_estimates.save(
                    s, sport=sport, source=source, evidence="Invented.", day=today - dt.timedelta(weeks=back),
                    curve={name: size[sport][at] * scale for name, at in points.items()},
                    zones=[limit * scale for limit in zones[sport]])


def _stats_body(s, today: dt.date) -> None:
    """The body's readings for ``BODY_DAYS``: the nights before the wellness feed's, and what the feed
    leaves out (the 7-day HRV and weight), with a season's swell in them."""
    def add(day: dt.date, metric: WellnessMetric, value: float) -> None:
        unit, kind, tier = METRIC_ATTRIBUTES[metric]
        s.add(WellnessObservation(date=day, metric=metric, value=round(value, 1), unit=unit,
                                  status=WellnessStatus.OBSERVED, source_kind=kind, evidence_tier=tier, quality={},
                                  source_endpoint="gallery"))

    for back in range(0, BODY_DAYS):
        day = today - dt.timedelta(days=back)
        season = math.sin(2 * math.pi * back / 365)
        add(day, WellnessMetric.HRV_7DAY_AVG, synth.BASELINE_HRV_MS + 3 * season)
        if back > synth.WELLNESS_HISTORY_DAYS:  # the feed holds the nights since
            add(day, WellnessMetric.OVERNIGHT_HRV, synth.BASELINE_HRV_MS + 3 * season + (back % 5) - 2)
            add(day, WellnessMetric.RESTING_HR, synth.BASELINE_RESTING_HR - 2 * season + back % 2)
            add(day, WellnessMetric.SLEEP_DURATION, synth.BASELINE_SLEEP_MIN + 15 * season + 5 * (back % 4))
        if back % 6 == 0:
            add(day, WellnessMetric.WEIGHT, 74.0 + season + (back % 18) / 10)


def _stats_illnesses(s, today: dt.date) -> None:
    """Three recorded illnesses (WORKLOG D221), so the Illness card has a list and the body charts their
    bands: one this year, closed weeks ago (so Today's Overnight panel says nothing of it), one last
    winter and one the year before. Made-up words only."""
    from tests.traen.plan_items.seed import seed_item

    def day(back: int) -> str:
        return (today - dt.timedelta(days=back)).isoformat()

    fact = "i_galillfact01"
    seed_item(s, fact, {"kind": "fact", "status": "standing", "said_by": "athlete", "quote": "made-up words",
                        "said_on": day(40)})
    for item_id, first, last, site in (("i_galillness01", 40, 36, "nose and throat"),
                                       ("i_galillness02", 300, 296, "chest"),
                                       ("i_galillness03", 560, 557, "stomach")):
        seed_item(s, item_id, {"kind": "episode", "status": "resolved", "episode_type": "illness", "site": site,
                               "onset": day(first), "closed_on": day(last), "next_check_on": "not stated",
                               "rests_on": fact, "current_state": "made-up words"})


def coach_cost_months() -> list[tuple[str, str]]:
    """The Coach cost card's month chips for ``_stats_coach_cost``'s rows, the newest first: key and label."""
    this = dt.datetime.now(dt.UTC).date().replace(day=1)
    last = (this - dt.timedelta(days=1)).replace(day=1)
    return [(f"{m:%Y-%m}", f"{m:%b}") for m in (this, last)]


def _stats_coach_cost(s) -> None:
    """The in-app coach's spend, in the ledger (``traen.app.coach_cost``): three days of last month and today
    (its first second, UTC, the card's calendar), so both month chips draw a line. Invented amounts."""
    from traen.db.cost_models import LLMCostEvent

    now = dt.datetime.now(dt.UTC)
    last = (now.replace(day=1) - dt.timedelta(days=1)).replace(day=1, hour=9, minute=0, second=0, microsecond=0)
    stamps = [(last.replace(day=d), usd) for d, usd in ((3, 1.84), (12, 0.62), (24, 3.15))]
    stamps.append((now.replace(hour=0, minute=0, second=1, microsecond=0), 2.47))
    for i, (stamp, usd) in enumerate(stamps):
        s.add(LLMCostEvent(id=f"ce_gallery{i:04d}", occurred_at=stamp.isoformat(), consumer="coach:turn",
                           model="claude-opus-5-5", cost_usd=usd, cost_source="computed"))


def _seed_stats_evidence(aid, today: dt.date) -> None:
    """What the Stats cards read and the rest of the seed never writes (``stats=True``)."""
    with use_athlete(aid), open_session() as s:
        _stats_activities(s, today)
        _stats_coach_cost(s)
        _stats_earlier_years(s, today)
        _stats_peaks(s, today)
        _stats_ai_estimates(s, today)
        _stats_body(s, today)
        _stats_illnesses(s, today)
        # Thresholds that have moved, a year and more back and again three months back, so each chip's
        # step line has steps and every range of it has something to draw.
        for back, lower in ((400, 2.0), (90, 1.0)):
            before = today - dt.timedelta(days=back)
            fx.anchor_candidate(s, sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=FTP_W - 15.0 * lower,
                                unit="W", day=before)
            fx.anchor_candidate(s, sport=AnchorSport.RUNNING, anchor_id=AnchorId.THRESHOLD_PACE,
                                value=THRESHOLD_PACE_M_PER_S - 0.15 * lower, unit="m/s", day=before)
            fx.anchor_candidate(s, sport=AnchorSport.SWIMMING, anchor_id=AnchorId.CSS, value=CSS_M_PER_S - 0.04 * lower,
                                unit="m/s", day=before)


def _seed_declared(aid, today: dt.date) -> None:
    """What the athlete said of themselves, standing facts (``FactFormat.declares``): the height and the day of birth
    the Profile's "You" line reads, a weight with no day, which stands there until one is measured, and a descriptor,
    which only Memory shows. Made-up."""
    from tests.traen.plan_items.seed import seed_item

    said = (today - dt.timedelta(days=40)).isoformat()
    fact = {"kind": "fact", "status": "standing", "said_by": "athlete", "quote": "made-up words"}
    with use_athlete(aid), open_session() as s:
        seed_item(s, "i_galdescr0001", {**fact, "said_on": said, "declares": {
            "name": "descriptor", "value": "Age-group triathlete, an evaluation seed"}})
        seed_item(s, "i_galheight001", {**fact, "said_on": said, "declares": {"name": "height_cm", "value": 171}})
        seed_item(s, "i_galborn00001", {**fact, "said_on": said,
                                        "declares": {"name": "born_on", "value": "1987-03-14"}})
        seed_item(s, "i_galweight001", {**fact, "said_on": "not stated",
                                        "declares": {"name": "weight_kg", "value": 70}})
        s.commit()


def _seed_plan_items(aid, today: dt.date) -> None:
    """The plan above the sessions (``plan_items=True``), dated from the athlete's today: a current
    phase of five weeks (this week its second), a phase after a gap of a week, three week items
    (last, this and next week), two events (one inside the phase, one no phase covers) and two ongoing
    goals (a set of pull-ups written again since it began, a habit), an overdue
    gate with a stamped threshold and a stamped longest ride, a restriction due for review, a
    standing plan rule, a hypothesis past its check and one to come, and this week's role changed
    in a second revision by the athlete's Claude. Made-up words only."""
    from sqlalchemy import update

    from tests.traen.plan_items.seed import seed_item
    from traen.db.coach_models import new_write_id
    from traen.db.plan_item_models import PlanItemRevision

    monday = today - dt.timedelta(days=today.weekday())
    first = monday - dt.timedelta(weeks=1)
    end = first + dt.timedelta(weeks=5, days=-1)
    later = end + dt.timedelta(days=8)
    day = lambda d: d.isoformat()  # noqa: E731
    week = lambda d: f"{d.isocalendar().year}-W{d.isocalendar().week:02d}"  # noqa: E731
    base, build = "i_galphasebas1", "i_galphasebld1"
    with use_athlete(aid), open_session() as s:
        seed_item(s, base, {"kind": "phase", "status": "set", "title": "Base 2", "starts_on": day(first),
                            "ends_on": day(end), "purpose": "Raise the aerobic floor on the bike; hold the run; "
                            "two swims a week for CSS.", "rhythm": "Two steps, then an unload.",
                            "method": {"bike": "Long rides grow by 15 min a week.", "run": "Easy volume held."}})
        seed_item(s, build, {"kind": "phase", "status": "set", "title": "Build 1", "starts_on": day(later),
                             "ends_on": day(later + dt.timedelta(weeks=8, days=-1)), "purpose": "Threshold work.",
                             "rhythm": "Three up, one down.", "method": {"all": "Two key sessions a week."}})
        seed_item(s, "i_galweekprev1", {"kind": "week", "status": "set", "week": week(first), "role": "step",
                                        "intent": "More bike time; the run unchanged.", "hours": {"min": 7, "max": 8}})
        seed_item(s, "i_galweeknext1", {"kind": "week", "status": "set", "week": week(monday + dt.timedelta(weeks=1)),
                                        "role": "step", "intent": "Long ride to 3:30 h."})
        this_week = {"kind": "week", "status": "set", "week": week(monday), "role": "hold",
                     "intent": "Travel from Thursday to Sunday: the step is held back.",
                     "hours": {"min": 7.5, "max": 8}}
        seed_item(s, "i_galweekthis1", this_week, revision=2, reason="Travel cuts two sessions; the step moves a week.")
        s.add(PlanItemRevision(item_id="i_galweekthis1", revision=1, author="mcp", reason="The week's first draft.",
                               write_id=new_write_id(), ts=dt.datetime.now(dt.UTC) - dt.timedelta(days=3),
                               content={**this_week, "role": "step", "intent": "Raise the long ride to 3:15 h.",
                                        "hours": {"min": 8, "max": 9}, "after_the_fact": False}))
        s.execute(update(PlanItemRevision).where(PlanItemRevision.item_id == "i_galweekthis1",
                                                 PlanItemRevision.revision == 2).values(author="mcp"))
        seed_item(s, "i_galgoal10k01", {"kind": "goal", "status": "planned", "title": "10 km road race",
                                        "on": day(end - dt.timedelta(days=6)), "priority": "B",
                                        "target": "A pace check inside the phase.", "role": "a test of run form"})
        seed_item(s, "i_galgoalhalf1", {"kind": "goal", "status": "planned", "title": "Half-distance triathlon",
                                        "on": day(today + dt.timedelta(days=200)), "priority": "A",
                                        "target": "The bike at 78 to 80 % of FTP; the run off feel.",
                                        "role": "the season's A race",
                                        "measures": [{"measure": "threshold", "anchor": "ftp"}]})
        pull_up = {"measure": "exercise_best", "exercise": "pull_up"}
        pulls = {"kind": "goal", "status": "planned", "goal_type": "performance", "title": "Ten pull-ups in one set",
                 "review_on": day(today + dt.timedelta(days=9)), "target": "From a dead hang, chin over the bar.",
                 "role": "kept beside the bike", "measures": [pull_up],
                 "supports": [{"capability": "Pulling strength near failure", "why": "The last reps are missing."},
                              {"capability": "A shoulder that tolerates hanging", "why": "The hang gives out first."}]}
        seed_item(s, "i_galgoalpull1", pulls, revision=2, reason="A better set logged.")
        s.add(PlanItemRevision(item_id="i_galgoalpull1", revision=1, author="mcp", reason="A new goal.", content=pulls,
                               write_id=new_write_id(), ts=dt.datetime.now(dt.UTC) - dt.timedelta(days=40)))
        s.flush()
        for revision, back, sets in ((1, 40, [(42, 4)]), (2, 4, [(42, 4), (18, 5), (5, 6)])):
            logged = [{"day": day(today - dt.timedelta(days=n)),
                       "bests": [{"form": "body_weight", "side": "both", "reps": reps}]} for n, reps in sets]
            s.execute(update(PlanItemRevision).where(
                PlanItemRevision.item_id == "i_galgoalpull1", PlanItemRevision.revision == revision).values(measures={
                    "athlete_today": day(today - dt.timedelta(days=back)),
                    "values": [{"ref": pull_up, "value": {**pull_up, "available": True, "sessions": logged}}]}))
        seed_item(s, "i_galgoalhabt1", {"kind": "goal", "status": "planned", "goal_type": "habit",
                                        "title": "Train three days a week through the winter",
                                        "review_on": day(today + dt.timedelta(days=37)), "role": "the floor under all",
                                        "target": "Three days with a session in most weeks, whatever the sport."})
        seed_item(s, "i_galhypexit01", {"kind": "hypothesis", "status": "open",
                                        "claim": "Base 2 ends with CSS at 1:20 /100 m or faster on the test, and a "
                                                 "2:30 h ride with less than 5 % drift.",
                                        "check_on": day(today - dt.timedelta(days=5)), "evidence": "Made up.",
                                        "would_change": "One more base week; Build 1 moves a week.",
                                        "measures": [{"measure": "threshold", "anchor": "css"},
                                                     {"measure": "longest_session", "sport": "bike"}]})
        stamped = day(today - dt.timedelta(days=12))
        s.execute(update(PlanItemRevision).where(PlanItemRevision.item_id == "i_galhypexit01").values(measures={
            "stamped_at": f"{stamped}T08:00:00+00:00", "athlete_today": stamped, "values": [
                {"ref": {"measure": "threshold", "anchor": "css"},
                 "value": {"available": True, "measure": "threshold", "anchor": "css", "standing": "current",
                           "value": 1.22, "display_value": "1:22", "display_unit": "min/100m", "source_date": stamped}},
                {"ref": {"measure": "longest_session", "sport": "bike"},
                 "value": {"available": True, "measure": "longest_session", "sport": "bike", "starts_on": stamped,
                           "ends_on": stamped, "primary": "duration",
                           "by_duration": {"day": stamped, "minutes": 125}}}]}))
        seed_item(s, "i_galrulerest1", {"kind": "rule", "status": "in_force", "title": "No downhill run repeats",
                                        "rule_class": "restriction", "set_by": "clinician", "sports": ["run"],
                                        "review_on": day(today + dt.timedelta(days=4)), "limit": "Flat or uphill only.",
                                        "reason": "Made-up reason.", "lifts_when": "Two weeks of hill runs without "
                                        "pain above 2 of 10.", "protects": "Made up.", "missing_report": "Made up."})
        seed_item(s, "i_galruleplan1", {"kind": "rule", "status": "in_force", "title": "Friday evenings stay free",
                                        "rule_class": "plan", "set_by": "athlete", "sports": "all",
                                        "review_on": "standing", "limit": "Made up.", "reason": "Made up.",
                                        "lifts_when": "Not stated"})
        seed_item(s, "i_galhypcss001", {"kind": "hypothesis", "status": "open", "claim": "Two swims a week hold CSS "
                                        "through Base.", "check_on": day(today - dt.timedelta(days=4)),
                                        "evidence": "Made up.",
                                        "would_change": "CSS slower than 1:24 /100 m on a test.",
                                        "measures": [{"measure": "threshold", "anchor": "css"}]})
        seed_item(s, "i_galhypsad001", {"kind": "hypothesis", "status": "open", "claim": "The lower saddle cuts the "
                                        "ache on long rides.", "check_on": day(today + dt.timedelta(days=17)),
                                        "evidence": "Made up.",
                                        "would_change": "Ache reported after two rides over 2 h."})


#: What Memory's athlete has told the coach (``memory=True``): made-up words, each with the days back it was said
#: and the context the coach kept with it, or None.
MEMORY_FACTS = (
    (1, "The long run felt easy until the last hill, then the calf went tight.", "Said after Sunday's long run."),
    (3, "I would rather swim before work than after it.", None),
    (6, "No training on the 14th, we are moving house.", "The day moved once already."),
    (9, "The new saddle is better, but my left hand still goes numb after two hours.", "Second ride on it."),
    (15, "I sleep badly the night after a late club swim.", None),
    (22, "Give me the numbers first and the reasons after.", "How to write to me."),
    (30, "I can do ten hours in a normal week and twelve in a good one.", None),
    (41, "My best half marathon was on four runs a week, never five.", "Asked about the best block I have had."),
    (63, "The pool is closed on public holidays.", None),
    (88, "I raced with a stitch from the 30th kilometre because I drank too late.", "The spring race."),
)
MEMORY_NOTE = (
    "What has held over four blocks.\n\nThe run takes load in steps of about ten minutes a week and no more: two of "
    "the three calf spells came the week after a step of thirty. The bike takes twice that without a sign.\n\n"
    "Heat costs about ten watts at the same heart rate from 26 degrees up, so a hot week is read by heart rate.\n\n"
    "Before the next block: look at how the long ride's last hour held against its first."
)


def _seed_memory(aid, today: dt.date) -> None:
    """What only Memory shows (``memory=True``), beside the plan's items: the athlete's words, a superseded one
    among them, an injury resting on one, two notes and a closed one, two reviews, a question waiting and one
    answered, a rule lifted, a hypothesis concluded, a goal raced, a gate from before the kind was retired, a
    check-in that ended with its answers, and the chat's summary. Made-up words only."""
    from tests.traen.plan_items.examples import STORED_GATE
    from tests.traen.plan_items.seed import seed_gate, seed_item
    from traen.chat import compaction, store
    from traen.db.interactions_models import Answer, Question
    from traen.timezone import utc_stamp

    day = lambda back: (today - dt.timedelta(days=back)).isoformat()  # noqa: E731
    week = lambda back: (today - dt.timedelta(days=back)).strftime("%G-W%V")  # noqa: E731
    fact = lambda n: f"i_galmemfact{n:02d}"  # noqa: E731
    with use_athlete(aid), open_session() as s:
        for n, (back, quote, context) in enumerate(MEMORY_FACTS):
            seed_item(s, fact(n), {"kind": "fact", "status": "standing", "said_by": "athlete", "said_on": day(back),
                                   "quote": quote, "context": context})
        seed_item(s, fact(20), {"kind": "fact", "status": "standing", "said_by": "clinician", "relayed": True,
                                "said_on": day(12), "quote": "Keep the runs flat for two weeks, then try a hill.",
                                "window": {"starts_on": day(12), "ends_on": day(-9), "sports_closed": ["strength"]}})
        seed_item(s, fact(21), {"kind": "fact", "status": "superseded", "said_by": "athlete", "said_on": day(200),
                                "quote": "I can train eight hours a week.", "superseded_by": fact(6)})
        seed_item(s, "i_galmeminjury", {"kind": "episode", "status": "monitoring", "episode_type": "injury",
                                        "site": "left calf", "onset": day(12), "next_check_on": day(-3),
                                        "rests_on": fact(0),
                                        "current_state": "Tight on the last hill of the long run, gone the next "
                                                         "morning. Flat runs only until the check."})
        seed_item(s, "i_galmemnote01", {"kind": "note", "status": "open", "title": "What the athlete's body tells us",
                                        "text": f"{MEMORY_NOTE} It rests on {fact(0)} and {fact(7)}."})
        seed_item(s, "i_galmemnote02", {"kind": "note", "status": "open", "title": "Kit for a hot race",
                                        "about": "i_galgoalhalf1", "on": day(20),
                                        "text": "Two bottles on the frame, one behind the saddle. Ice in the suit at "
                                                "the second transition."})
        seed_item(s, "i_galmemnote03", {"kind": "note", "status": "closed", "title": "Camp packing list",
                                        "text": "Trainer tyre, spare cleats, the short wetsuit."})
        for n, (back, text) in enumerate((
            (5, "Eight of nine sessions done and 8:40 h, a step of 40 min on the week before.\n\nThe long ride held "
                "its last hour within 2 % of its first. The Thursday run was cut short for work."),
            (12, "A quiet week as planned: 6:10 h, no hard run."))):
            seed_item(s, f"i_galmemrevw{n:02d}", {
                "kind": "review", "status": "written", "about": week(back + 2), "on": day(back), "what_happened": text,
                "deviations": [{"session": None, "cause": "life", "note": "Thursday's run stopped at 25 min."}]
                if n == 0 else [],
                "lessons": [{"text": "A key run does not go on a Thursday.", "changed": "i_galruleplan1"}]
                if n == 0 else [], "facts": [fact(0), fact(1)] if n == 0 else []})
        seed_item(s, "i_galmemask001", {"kind": "ask", "status": "open", "waits_on": "athlete", "due_on": day(-6),
                                        "question": "Which day can the long ride move to in the camp week?"})
        seed_item(s, "i_galmemask002", {"kind": "ask", "status": "answered", "waits_on": "clinician",
                                        "question": "Are hills safe again?", "answer": "From two weeks pain free."})
        seed_item(s, "i_galmemrule01", {"kind": "rule", "status": "lifted", "title": "One rest day after a race",
                                        "rule_class": "plan", "set_by": "athlete", "sports": "all",
                                        "review_on": "not stated", "limit": "No training the day after a race.",
                                        "reason": "Asked for after the spring race.", "lifts_when": "Not needed now."},
                  reason="The athlete said it goes without saying.")
        seed_item(s, "i_galmemhypo01", {"kind": "hypothesis", "status": "supported", "check_on": day(30),
                                        "claim": "Two strength sessions a week leave the long run untouched.",
                                        "evidence": "Six weeks with two.", "would_change": "Back to one.",
                                        "outcome": "The long run's pace and heart rate held in all six weeks."})
        seed_item(s, "i_galmemgoal01", {"kind": "goal", "status": "done", "title": "Spring middle-distance race",
                                        "on": day(210), "priority": "A", "target": "Under 4:40 h.",
                                        "role": "the season's first A race", "official_time_s": 16_572,
                                        "course": "Flat bike, two loops; the run on gravel."})
        seed_gate(s, "i_galmemgate01", {**STORED_GATE, "status": "withdrawn", "about": "i_galphasebas1"})
        question = Question(id="q_00000ca1f1", prompt="How is the left calf this morning, from 0 to 10?",
                            kind="scale_0_10", active_from=day(12), active_to=day(3), cadence="daily", channel="card",
                            why="so the flat runs stop as soon as they can", source="mcp", created_at=utc_stamp())
        s.add(question)
        s.flush()
        for back, value in ((11, "4"), (10, "3"), (9, "3"), (7, "2"), (5, "1"), (4, "0")):
            s.add(Answer(question_id=question.id, answer_date=day(back), value=value, source="dashboard",
                         created_at=utc_stamp()))
        thread = store.locked_thread(s, create=True)
        config = compaction.Config("made-up-model", "high", "made up", [], "made up")
        compaction.new_epoch(s, thread, number=1, kind="nightly", config=config, first_seq=1, summary={
            "type": "compaction", "content": "**Said**\n\n- The half-distance race is the season's A race.\n"
            "- Mornings suit best; Thursdays are often lost to work.\n\n**Decided**\n\n- The long ride grows by "
            "15 min a week through Base 2.\n\n**Open**\n\n- Whether the camp week moves the long ride to Friday."})
        s.commit()


def _seed_check_in(email: str, today: dt.date) -> None:
    """An open 0-10 check-in, scheduled by the athlete's Claude (``create_check_in`` on the
    ``mcp`` surface): the card Today shows."""
    from traen.app import tools

    with use_subject(email), use_tool_caller("mcp"):
        tools.create_check_in(
            "How did your left calf feel on yesterday's swim, from 0 to 10?", "scale_0_10",
            active_to=(today + dt.timedelta(days=6)).isoformat(),
            why="so tomorrow's ride can stay as planned",
        )


#: The shoes' planned runs (``shoes=True``): a tempo run tomorrow in the athlete's own pick, a test the day after.
SHOE_TEMPO = "s_5b0e500001"
SHOE_TEST = "s_5b0e500002"
#: The kept pair's watch recording (``shoes=True``), three days back: the board's rest day.
KEPT_KEY = "7300000005"
#: The shoes (``shoes=True``): name -> (type, km already run, warn-at, days back its counting starts, first
#: choice, retired). The max-cushion pair is past the limit set; the race shoe is retired.
SHOES = {
    "Daily trainer": ("daily", 320.0, None, 30, True, False),
    "Cushion pair": ("max_cushion", 812.0, 800, 0, False, False),
    "Old racer": ("race", 640.0, None, 60, False, True),
}


def tempo_shoe_run(session_id: str, day: dt.date) -> dict:
    return tempo_run(session_id, day, minutes=55)


def threshold_test(session_id: str, day: dt.date) -> dict:
    title = "Threshold pace test"
    purpose = "set the run threshold pace"
    return _envelope(session_id, day, "run", title, purpose, {
        "description": "a full warm-up, then 20 minutes as hard as you can hold evenly",
        "general_info": {"title": title, "purpose": purpose, "workout_type": "test",
                         "test_protocol_id": "threshold_pace_20min", "estimated_duration_minutes": 50.0,
                         "difficulty": 8},
        "session_structure": [
            _seg("Warm-up", "warmup", "jog", _minutes(20)),
            _seg("Test", "work", "run", _minutes(20)),
            _seg("Cool-down", "cooldown", "jog", _minutes(10)),
        ],
    })


def _seed_shoes(aid, today: dt.date) -> None:
    """The shoes (``shoes=True``): ``SHOES``; the job's pick on today's run, the athlete's on tomorrow's tempo
    run, none on the test; and a self-report kept beside a watch run three days back (the board's rest day)."""
    from sqlalchemy import select

    from traen.db.coach_models import PlanSession
    from traen.db.shoe_models import SessionShoe, Shoe, ShoePickJob, ShoePin
    from traen.llm.shoe_pick import PROMPT_REVISION
    from traen.schemas.manual_activity import ManualActivityLog
    from traen.shoes.store import session_content_hash, shoes_fingerprint
    from traen.sync.manual import log_manual_activity

    with use_athlete(aid), open_session() as s:
        ids = {}
        for name, (kind, km, warn, back, first, retired) in SHOES.items():
            shoe = Shoe(name=name, shoe_type=kind, starting_km=km, warn_at_km=warn, first_choice=first,
                        counts_from=today - dt.timedelta(days=back),
                        retired_at=dt.datetime.combine(today - dt.timedelta(days=5), dt.time(9), tzinfo=dt.UTC)
                        if retired else None)
            s.add(shoe)
            s.flush()
            ids[name] = shoe.id
        # The table's states (WP46 PR 2): a pinned row (fast intervals in the daily trainer) and a row whose
        # pin ended when its shoe was retired (race: the old racer); tempo is a stand-in. Written before the
        # job's pick, whose fingerprint carries the open pins.
        retired_at = dt.datetime.combine(today - dt.timedelta(days=5), dt.time(9), tzinfo=dt.UTC)
        s.add(ShoePin(rule_row="race", shoe_id=ids["Old racer"], set_at=retired_at - dt.timedelta(days=20),
                      ended_at=retired_at, end_reason="retired"))
        s.add(ShoePin(rule_row="fast_intervals", shoe_id=ids["Daily trainer"]))
        s.flush()
        picks =((TODAY_RUN, "Cushion pair", "job"), (SHOE_TEMPO, "Daily trainer", "athlete"))
        for session_id, shoe, chosen_by in picks:
            row = s.execute(select(PlanSession).where(PlanSession.id == session_id)).scalar_one()
            # The job's pick carries the hashes of the content and the shoes it was made from, as the job
            # stores them: a screen shows a job pick only while both are current (``store.shown_session_picks``).
            s.add(SessionShoe(session_id=session_id, shoe_id=ids[shoe], chosen_by=chosen_by,
                              rule_row="easy" if chosen_by == "job" else None, content_hash=session_content_hash(row),
                              shoes_hash=shoes_fingerprint(s) if chosen_by == "job" else None))
            if chosen_by == "job":  # the job row it came from: the model's reading, "traen's reading" (WP46 PR 3)
                s.add(ShoePickJob(id=f"spk_{session_id[2:14]}", session_id=session_id,
                                  content_hash=session_content_hash(row), status="done", attempts=1,
                                  outcome="picked", rule_row="easy", prompt_revision=PROMPT_REVISION,
                                  finished_at=dt.datetime.now(dt.UTC)))
        kept_day = today - dt.timedelta(days=3)
        fx.raw_and_result(s, key=KEPT_KEY, sport=SportType.RUN, day=kept_day, minutes=20, title="Lunch run",
                           distance_km=4.0)
        log_manual_activity(s, ManualActivityLog(
            sport="run", title="Run", date=kept_day, duration_minutes=60, distance_km=10.0, source="mcp",
        ), allow_duplicate=True)


def shoe_ids(email: str) -> dict[str, str]:
    """The gallery athlete's shoes by name (``shoes=True``), as the routes name them."""
    from sqlalchemy import select

    from traen.db.shoe_models import Shoe

    aid = provision_user(email)
    with use_athlete(aid), open_session() as s:
        return {name: str(shoe_id) for name, shoe_id in s.execute(select(Shoe.name, Shoe.id)).all()}


def claude_writes(email: str, content: dict, base: str = "new") -> str:
    """``email``'s Claude writes an item of their plan, by its own write; the item's id."""
    from traen.analytics import plan_measures as pm
    from traen.coach.items.write import put_items
    from traen.db.session import get_engine
    from traen.schemas.plan_items import ItemPut

    with use_athlete(provision_user(email)):
        put = put_items(get_engine(), [ItemPut(item_yaml=yaml.safe_dump(content), base_revision=base)],
                        reason="As the athlete said.", author="mcp", stamp_measures=pm.stamp,
                        print_measure=pm.print_measure)
    return put.items[0].id


def week_monday(email: str, weeks: int = 0) -> str:
    """The Monday of this week (or ``weeks`` from it) for ``email``'s athlete, by the athlete's own
    clock, as the Week screen's route names a week (``#/calendar/<monday>``)."""
    aid = provision_user(email)
    with use_athlete(aid):
        today = athlete_today()
    return (today - dt.timedelta(days=today.weekday()) + dt.timedelta(weeks=weeks)).isoformat()


def seed_gallery_athlete(email: str, *, long_text: bool = False, rest_day: bool = False,
                         nine_sessions: bool = False, empty_week: bool = False,
                         thresholds: bool = True, week_states: bool = False, fixed_weeks: bool = False,
                         stats: bool = False, suggestion: bool = False, shoes: bool = False,
                         plan_items: bool = False, history: bool = True, busy_day: bool = False,
                         unplanned: bool = False, memory: bool = False) -> None:
    """Seed the whole gallery athlete for ``email``; ``plan_items`` adds the plan above the sessions
    (``_seed_plan_items``), which shows the Plan tab, and ``memory``, beside it, the rest of what the coach
    keeps (``_seed_memory``). ``history=False`` leaves out the twelve weeks of
    self-reports (``_seed_history``, most of the seed's time), for a test whose screens show none of them."""
    aid = provision_user(email, name="Gallery Athlete")
    with use_athlete(aid):
        today = athlete_today()
    with use_subject(email):
        seed_macro(synth.macro_yaml(today), reason="gallery seed: the season")
    _seed_declared(aid, today)
    # The thresholds before the weeks, as an athlete has them: the write derives each session's
    # duration from its structure and the thresholds it can read, so a swim written before its CSS
    # would count only its timed rests (3 min for the technique swim).
    if thresholds:
        with use_athlete(aid), open_session() as s:
            fx.anchor_candidate(s, sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=FTP_W, unit="W",
                                day=today)
            fx.anchor_candidate(s, sport=AnchorSport.RUNNING, anchor_id=AnchorId.THRESHOLD_PACE,
                                value=THRESHOLD_PACE_M_PER_S, unit="m/s", day=today)
            fx.anchor_candidate(s, sport=AnchorSport.RUNNING, anchor_id=AnchorId.LTHR_RUNNING,
                                value=LTHR_RUN_BPM, unit="bpm", day=today)
            fx.anchor_candidate(s, sport=AnchorSport.SWIMMING, anchor_id=AnchorId.CSS, value=CSS_M_PER_S,
                                unit="m/s", day=today)
    with use_subject(email):
        _write_board_weeks(today, long_text=long_text, rest_day=rest_day, nine_sessions=nine_sessions,
                           empty_week=empty_week, week_states=week_states, fixed_weeks=fixed_weeks, shoes=shoes,
                           busy_day=busy_day)
    if week_states:
        _seed_states_context(aid, today)
        _seed_states_recordings(aid, today)
    _seed_done_activities(aid, today)
    if unplanned:
        _seed_unplanned_ride(aid, today)
    if busy_day:
        with use_athlete(aid), open_session() as s:
            fx.raw_and_result(s, key=BUSY_STRENGTH_KEY, sport=SportType.STRENGTH, day=today, minutes=28,
                              title=BUSY_STRENGTH_TITLE, avg_hr=104, max_hr=131, load_score=14.0,
                              hr_source=HrSource.WRIST_OPTICAL, planned_session_id=BUSY_STRENGTH)
    if fixed_weeks:
        _seed_progressed_activities(aid, today, nine_sessions=nine_sessions)
    if history:
        _seed_history(email, aid, today, recorded=_states_recorded_days(today) if week_states else frozenset())
    synth.wellness_feed(aid, today)
    if shoes:
        _seed_shoes(aid, today)
    if stats:
        _seed_stats_evidence(aid, today)
    _seed_check_in(email, today)
    if plan_items:
        _seed_plan_items(aid, today)
    if memory:
        _seed_memory(aid, today)
    if suggestion:
        from traen.feedback import store

        with use_athlete(aid), open_session() as s:
            store.add_suggestion(s, "Show the week's total distance on the Week screen.", "idea")
