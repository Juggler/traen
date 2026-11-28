"""The swim-report tests' shared fixtures: the dashboard's press and its parse job, through the routes.

The weeks (``SWIM_WEEK_YAML`` holds ``SESSION``, a pool swim; ``RUN_WEEK_YAML`` a run) seeded with
``_seed_week``, a CSS to price a report on (``_seed_css``), the athlete's words (``SWIM_TEXT``,
``VAGUE_TEXT``) and the parses that stand in for the model on them (``_canned_report``,
``_vague_parse``), and the press followed to its end the way the dashboard polls (``press``,
``settle``). Moved here from ``app/test_rest_swim_report.py``, whose fixture ``swim_athlete`` is in
``app/conftest.py``.
"""

from __future__ import annotations

import datetime as dt
import time

from tests.traen.candidate_fixtures import add_candidate
from tests.traen.plan_seed import seed_week
from traen.db.context import use_athlete
from traen.schemas.swim_report import SwimReport, SwimSet

SWIM_WEEK_YAML = """\
iso_week: "2026-W28"
sessions:
  - id: s_2223abcd45
    day: wed
    sport: swim
    title: "CSS sets"
    purpose: aerobic threshold sets
    export_to_garmin: false
    prescription:
      description: aerobic swim
      general_info:
        title: "CSS sets"
        purpose: aerobic threshold sets
        workout_type: aerobic_endurance
        estimated_duration_minutes: 60.0
        estimated_distance_meters: 1400.0
        pool_length: "25m"
        difficulty: 4
      session_structure:
        - type: segment
          name: Warm-up
          intent: warmup
          activity: easy_swim
          prescription: {mode: distance, distance_meters: 400.0}
        - type: repeat
          name: Main
          intent: work
          repeat: {count: 8, label: "8 x 100"}
          children:
            - type: segment
              name: 100 swim
              activity: swim
              intent: work
              prescription: {mode: distance, distance_meters: 100.0}
            - type: segment
              name: Rest
              activity: rest
              intent: recovery
              recovery: {style: wall_rest, guidance: 15 s}
              prescription: {mode: time, time_seconds: 15.0}
"""

RUN_WEEK_YAML = """\
iso_week: "2026-W28"
sessions:
  - id: s_3333abcd45
    day: tue
    sport: run
    title: "Easy Run"
    purpose: easy aerobic run
    prescription:
      description: easy run, quiet feet
      general_info:
        title: "Easy Run"
        purpose: easy aerobic run
        workout_type: easy
        estimated_duration_minutes: 40.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy run
          intent: work
          activity: run
          prescription: {mode: time, time_minutes: 32.0}
"""

SWIM_TEXT = "30 min\n400 warm up\n8x100 on 1:40, holding 1:25\n200 down"

SESSION = "s_2223abcd45"

ACTIVE = {"queued", "running"}


def _seed_week(athlete_id, yaml_text: str) -> None:
    with use_athlete(athlete_id):
        seed_week(yaml_text, author="test", reason="seed")


def _seed_css(athlete_id, seconds_per_100m: float) -> None:
    """A CSS test before the session's week, through the candidate table the pipeline selects from:
    what a confirm prices its report on when no draft job froze one (``swim_jobs._server_css``)."""
    from traen.db.models import (
        AnchorId,
        AnchorSport,
    )
    from traen.db.session import open_session

    with use_athlete(athlete_id), open_session() as s:
        add_candidate(s, AnchorSport.SWIMMING, AnchorId.CSS, 100 / seconds_per_100m, "m/s", dt.date(2026, 7, 1),
                      derivation_method="test fixture",
                      evidence_ref={"declared_via": "test_fixture", "test_protocol_id": "css_400_200"})


def _canned_report(**overrides) -> SwimReport:
    """A clean three-set parse, standing in for the model.

    The work set's pace and send-off are the athlete's own numbers; the warm-up
    and cool-down times are the parser's. 1 505 s of swimming inside a stated
    30 min, so no envelope finding and no large dead time.
    """
    base = dict(
        text=SWIM_TEXT,
        total_minutes=30,
        pool_length_m=25,
        css_seconds_per_100m=85.0,
        sets=[
            SwimSet(order=1, label="400 warm up", intent="warmup",
                    reps=1, rep_distance_m=400, rep_seconds=480,
                    stated=["rep_distance_m"]),
            SwimSet(order=2, label="8x100 on 1:40, holding 1:25", intent="work",
                    reps=8, rep_distance_m=100, rep_seconds=85, send_off_seconds=100,
                    stated=["rep_distance_m", "rep_seconds", "send_off_seconds"]),
            SwimSet(order=3, label="200 down", intent="cooldown",
                    reps=1, rep_distance_m=200, rep_seconds=240,
                    stated=["rep_distance_m"]),
        ],
    )
    base.update(overrides)
    return SwimReport.model_validate(base)


def settle(client, session_id: str = SESSION, timeout: float = 5.0) -> dict:
    """The session's job once the pump has landed it — polled the way the
    dashboard polls, so a test reads exactly what the athlete would."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"/api/sessions/{session_id}/swim-report/job").json()["job"]
        if job is not None and job["status"] not in ACTIVE:
            return job
        time.sleep(0.02)
    raise AssertionError("the swim parse job never settled")


def press(client, text: str = SWIM_TEXT, session_id: str = SESSION) -> dict:
    """Send + wait: the athlete's one press, followed to its end."""
    r = client.post(f"/api/sessions/{session_id}/swim-report", json={"text": text})
    assert r.status_code in (200, 202), r.text
    if r.status_code == 200:  # the exact words were already recorded — no job
        return r.json()["job"]
    return settle(client, session_id)


VAGUE_TEXT = (
    "lots of 25s flat out, roughly 18 sec each, easy swimming for the rest, a few breaks. "
    "1800 m, 60 min total"
)


def _vague_parse(**overrides) -> SwimReport:
    """What the parse hands back for a vague description: what was said, and what
    is missing marked, nothing filled. Synthetic text and numbers."""
    base = dict(
        text=VAGUE_TEXT, total_minutes=60, total_distance_m=1800, breaks=True, pool_length_m=25,
        css_seconds_per_100m=120.0,
        sets=[
            SwimSet(order=1, label="lots of 25s flat out, roughly 18 sec each", intent="work",
                    reps=1, count_word="many", rep_distance_m=25, rep_seconds=18,
                    intensity=["sprint"], intensity_scope="set",
                    stated=["rep_distance_m", "rep_seconds", "intensity"]),
            SwimSet(order=2, label="easy swimming for the rest", intent="recovery",
                    intensity=["easy"], intensity_scope="set", stated=["intensity"]),
        ],
    )
    base.update(overrides)
    return SwimReport.model_validate(base)
