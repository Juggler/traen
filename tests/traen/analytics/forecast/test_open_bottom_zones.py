"""An open-bottomed zone's step is timed and loaded at a realistic intensity (BH-03).

Every Z1, and swim Recovery, starts at 0.0. Read at its band's midpoint, run-pace Z1 was
0.39 of threshold speed, bike-power Z1 0.275 of FTP and swim Recovery 0.425 of CSS, so every
plan write stored a distance-mode Z1 step at about twice its real minutes (the derived value
replaces the authored one) and the forecast under-loaded every Z1 warm-up, cool-down and
recovery session. The open-bottom rule (the owner's OD-10,
``intensity_resolver.open_bottom_band``) reads such a zone as a band as wide as the next zone
up, ending at its own upper bound: run pace 0.73, bike power 0.45, swim Recovery 0.80.

The sessions are written in the authoring contract's shapes (``docs/mcp/authoring-contract.md``):
a distance-mode Z1 recovery run, distance-mode Z1 warm-up and cool-down around a threshold set,
a swim set in metres at Recovery, and a timed Z1 ride.
"""

from __future__ import annotations

import datetime as dt
import json
from zoneinfo import ZoneInfo

import pytest
import yaml
from sqlalchemy import select

from tests.traen.candidate_fixtures import seed_candidate
from tests.traen.mcp_calls import mcp_call
from traen.analytics.forecast.estimator import estimate_session_tss, minutes_to_store, session_duration_minutes
from traen.db.coach_models import PlanSession
from traen.db.context import use_athlete
from traen.db.models import AnchorId, AnchorSport
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.plan.schema import PlannedSession

pytestmark = pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)

#: 4:00/km, 1:20/100 m and 250 W.
THRESHOLD_SPEED = 1000 / 240
CSS = 100 / 80
FTP = 250.0
PROFILE = {"threshold_speed": THRESHOLD_SPEED, "css": CSS, "ftp": FTP}
#: The open-bottom rule's readings of the default tables (OD-10).
# Swim Recovery borrows Endurance's width, 0.05 since D256 (0.80-0.85), where it read 0.75-0.85 (0.80).
RUN_Z1, BIKE_Z1, SWIM_RECOVERY = 0.73, 0.45, 0.825

RECOVERY_RUN = """\
id: s_openbot001
day: '2026-10-16'
sport: run
title: "Recovery 8 km"
purpose: easy aerobic recovery the day after the long run
prescription:
  description: easy recovery run, conversational
  general_info:
    title: "Recovery 8 km"
    purpose: recover from the long run
    workout_type: recovery
    estimated_duration_minutes: 45.0
    difficulty: 2
  session_structure:
    - type: segment
      name: Easy
      intent: work
      activity: run
      prescription: {mode: distance, distance_meters: 8000}
      targets:
        intensity: {zone: Z1, of: threshold_pace}
"""

THRESHOLD_RUN = """\
id: s_openbot002
day: '2026-10-17'
sport: run
title: "Threshold 3x10"
purpose: raise sustainable threshold pace
prescription:
  description: threshold reps between an easy warm-up and cool-down
  general_info:
    title: "Threshold 3x10"
    purpose: raise sustainable threshold pace
    workout_type: threshold
    estimated_duration_minutes: 60.0
    difficulty: 7
  session_structure:
    - type: segment
      name: Warmup
      intent: warmup
      activity: jog
      prescription: {mode: distance, distance_meters: 2000}
      targets:
        intensity: {zone: Z1, of: threshold_pace}
    - type: repeat
      name: 3x10min
      intent: work
      repeat: {count: 3}
      children:
        - type: segment
          name: Threshold rep
          intent: work
          activity: run
          prescription: {mode: time, time_minutes: 10.0}
          targets:
            intensity: {percent: 98.0, of: threshold_pace}
        - type: segment
          name: Float
          intent: recovery
          activity: jog
          prescription: {mode: time, time_minutes: 2.0}
          recovery: {style: jog}
    - type: segment
      name: Cooldown
      intent: cooldown
      activity: jog
      prescription: {mode: distance, distance_meters: 2000}
      targets:
        intensity: {zone: Z1, of: threshold_pace}
"""

EASY_SWIM = """\
id: s_openbot003
day: '2026-10-16'
sport: swim
title: "Easy 400"
purpose: loosen up
prescription:
  description: easy continuous swim
  general_info:
    title: "Easy 400"
    purpose: loosen up
    workout_type: recovery
    estimated_duration_minutes: 12.0
    difficulty: 1
  session_structure:
    - type: segment
      name: 400 easy
      intent: warmup
      activity: easy_swim
      prescription: {mode: distance, distance_meters: 400}
      targets:
        intensity: {zone: Recovery, of: css}
"""

RECOVERY_RIDE = """\
id: s_openbot004
day: '2026-10-18'
sport: bike
title: "Recovery spin"
purpose: flush the legs
prescription:
  description: easy spin, high cadence
  general_info:
    title: "Recovery spin"
    purpose: flush the legs
    workout_type: recovery
    estimated_duration_minutes: 60.0
    difficulty: 1
  session_structure:
    - type: segment
      name: Spin
      intent: work
      activity: recovery_spin
      prescription: {mode: time, time_minutes: 60.0}
      targets:
        intensity: {zone: Z1, of: ftp}
"""


def _session(text: str) -> PlannedSession:
    return PlannedSession.model_validate(yaml.safe_load(text))


def _minutes_at(fraction: float, meters: float, speed: float) -> float:
    return meters / (fraction * speed) / 60.0


# ── the derived minutes and the forecast load ────────────────────────────────


def test_an_8_km_z1_run_derives_the_minutes_it_takes():
    """At a 4:00/km threshold, 8 km in Z1 is 43.8 min (5:29/km). Read at the midpoint it
    was 82.1 min (10:15/km), nearly double the 45 the coach wrote."""
    result = session_duration_minutes(_session(RECOVERY_RUN), PROFILE, {})
    assert result.resolved
    assert 40.0 <= result.minutes <= 50.0
    assert result.minutes == pytest.approx(_minutes_at(RUN_Z1, 8000, THRESHOLD_SPEED), abs=0.01)
    assert minutes_to_store(_session(RECOVERY_RUN), PROFILE, {}) == pytest.approx(43.8, abs=0.05)


def test_a_distance_z1_warm_up_and_cool_down_add_their_real_minutes():
    """2 km each way at Z1 around 3 x (10 + 2) min: 57.9 min, where the midpoint made it 77."""
    easy = _minutes_at(RUN_Z1, 2000, THRESHOLD_SPEED)
    result = session_duration_minutes(_session(THRESHOLD_RUN), PROFILE, {})
    assert result.minutes == pytest.approx(2 * easy + 36.0, abs=0.01)
    assert minutes_to_store(_session(THRESHOLD_RUN), PROFILE, {}) == pytest.approx(57.9, abs=0.05)


def test_a_400_m_recovery_swim_derives_about_six_to_seven_minutes():
    """At CSS 1:20/100 m, Recovery is 1:37/100 m: 6.5 min, not the midpoint's 12.5."""
    result = session_duration_minutes(_session(EASY_SWIM), PROFILE, {})
    assert 6.0 <= result.minutes <= 7.0
    assert result.minutes == pytest.approx(_minutes_at(SWIM_RECOVERY, 400, CSS), abs=0.01)


def test_a_60_min_z1_ride_forecasts_a_recovery_ride_load():
    """An hour at 0.45 of FTP is 20.25 TSS; the midpoint's 0.275 forecast 7.6."""
    estimate = estimate_session_tss(_session(RECOVERY_RIDE), PROFILE, {})
    assert estimate.tss == pytest.approx(BIKE_Z1**2 * 100, abs=0.1)
    assert estimate.confidence == "ok"


def test_a_z1_distance_run_forecasts_its_load_over_its_real_minutes():
    """Load is hours x IF^2 x 100: at 0.73 for 43.8 min. The midpoint's slower pace and
    doubled minutes made 20.8."""
    estimate = estimate_session_tss(_session(RECOVERY_RUN), PROFILE, {})
    hours = _minutes_at(RUN_Z1, 8000, THRESHOLD_SPEED) / 60.0
    assert estimate.tss == pytest.approx(hours * RUN_Z1**2 * 100, abs=0.1)


# ── the plan write stores them ───────────────────────────────────────────────

SUBJECT = "github|open-bottom"
#: Wednesday 2026-10-14, midday in Copenhagen.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=ZoneInfo("Europe/Copenhagen"))


@pytest.fixture
def athlete():
    aid = provision_user(SUBJECT)
    anchored = CLOCK.date() - dt.timedelta(days=14)
    with use_athlete(aid):
        seed_candidate(AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, THRESHOLD_SPEED, "m/s", source_date=anchored)
        seed_candidate(AnchorSport.SWIMMING, AnchorId.CSS, CSS, "m/s", source_date=anchored)
    return aid


def _put_sessions(texts: list[str]) -> dict:
    """New sessions, each its YAML with ``base_revision: "new"``."""
    items = [{"session_yaml": text, "base_revision": "new"} for text in texts]
    return _tool("put_sessions", {"items": items, "reason": "plan the recovery days"})


def _stored_minutes(aid) -> dict[str, float]:
    with use_athlete(aid), open_session() as s:
        rows = s.execute(select(PlanSession)).scalars().all()
        return {row.id: row.prescription["general_info"]["estimated_duration_minutes"] for row in rows}


def test_a_put_sessions_write_stores_the_real_minutes_of_z1_and_recovery_steps(athlete):
    """The write derives every run, bike and swim session's minutes from its structure and
    stores them over what was authored, so the stored values are the rule's."""
    _put_sessions([RECOVERY_RUN, THRESHOLD_RUN, EASY_SWIM])
    stored = _stored_minutes(athlete)
    assert 40.0 <= stored["s_openbot001"] <= 50.0
    assert stored["s_openbot001"] == pytest.approx(43.8, abs=0.05)
    assert stored["s_openbot002"] == pytest.approx(57.9, abs=0.05)
    assert 6.0 <= stored["s_openbot003"] <= 7.0


# ── R5's premise: the next write refreshes such a row quietly ────────────────


def _tool(name: str, args: dict) -> dict:
    return mcp_call(SUBJECT, name, args, clock=CLOCK)


def _as_stored_before_the_rule(aid, session_id: str, minutes: float) -> None:
    """Make a row look as a write before the rule left it: the midpoint's minutes on the
    live row and on its revision."""
    from sqlalchemy import update

    from traen.db.coach_models import PlanRevision

    def midpoint(content: dict) -> dict:
        content = json.loads(json.dumps(content))
        content["general_info"]["estimated_duration_minutes"] = minutes
        return content

    with use_athlete(aid), open_session() as s:
        row = s.execute(select(PlanSession).where(PlanSession.id == session_id)).scalar_one()
        s.execute(update(PlanSession).where(PlanSession.id == session_id)
                  .values(prescription=midpoint(row.prescription)))
        revision = s.execute(select(PlanRevision).where(
            PlanRevision.entity_kind == "session", PlanRevision.entity_id == session_id,
        ).order_by(PlanRevision.revision.desc()).limit(1)).scalar_one()
        content = json.loads(json.dumps(revision.content))
        content["prescription"] = midpoint(content["prescription"])
        s.execute(update(PlanRevision).where(PlanRevision.id == revision.id).values(content=content))
        s.commit()


def _write_state(aid) -> tuple:
    """Revisions, each row's revision, and every session revision's recorded prediction."""
    from sqlalchemy import func

    from traen.db.coach_models import PlanRevision

    with use_athlete(aid), open_session() as s:
        revisions = s.execute(select(PlanRevision).where(PlanRevision.entity_kind == "session")).scalars().all()
        return (
            s.execute(select(func.count()).select_from(PlanRevision)).scalar_one(),
            {row.id: row.revision for row in s.execute(select(PlanSession)).scalars()},
            {(r.entity_id, r.revision): json.dumps(r.prediction, sort_keys=True) for r in revisions},
        )


def test_a_row_stored_at_the_midpoint_is_refreshed_quietly_by_its_next_write(athlete):
    """A session written before the rule stored 82.1 min for the 8 km. Its next write,
    the session resubmitted as plan_session hands it out, stores 43.8 as a derived-only
    change (``coach.derived``): ``changed`` false, no revision, and the
    prediction its revision recorded stays as recorded. R5 is that write, run ahead."""
    _put_sessions([RECOVERY_RUN])
    _as_stored_before_the_rule(athlete, "s_openbot001", 82.1)
    before = _write_state(athlete)
    read = _tool("plan_session", {"session_id": "s_openbot001"})
    assert yaml.safe_load(read["session_yaml"])["prescription"]["general_info"]["estimated_duration_minutes"] == 82.1
    result = _tool("put_sessions", {
        "items": [{"session_yaml": read["session_yaml"], "base_revision": read["base_revision"]}],
        "reason": "resubmit unchanged",
    })
    assert result["changed"] is False
    assert _write_state(athlete) == before
    assert _stored_minutes(athlete)["s_openbot001"] == pytest.approx(43.8, abs=0.05)


def test_a_put_sessions_write_records_a_z1_rides_load_at_the_rule_not_7_6(athlete):
    """The write's prediction record carries the forecast load it was issued with: an hour in
    Z1 of a 250 W FTP is 20.25 TSS (0.45 squared x 100), where the midpoint's 0.275 recorded 7.6."""
    from traen.db.coach_models import PlanRevision

    with use_athlete(athlete):
        seed_candidate(AnchorSport.CYCLING, AnchorId.FTP, FTP, "W", source_date=CLOCK.date() - dt.timedelta(days=14))
    _put_sessions([RECOVERY_RIDE])
    with use_athlete(athlete), open_session() as s:
        (revision,) = s.execute(select(PlanRevision).where(
            PlanRevision.entity_kind == "session", PlanRevision.entity_id == "s_openbot004",
        )).scalars().all()
        load = revision.prediction["load"]
    assert load["tss"] == pytest.approx(BIKE_Z1**2 * 100, abs=0.06)
    assert load["confidence"] == "ok"
