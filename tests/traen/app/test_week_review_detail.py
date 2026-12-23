"""``week_review(detail=true)``: each session judged as it was prescribed and executed.

Every call goes through the ``/mcp`` handler with the clock frozen at a Copenhagen-zoned
midday (a UTC-aware destination would set the process zone to UTC and hide a naive
conversion; the bug hunt's fix-plan, rule 3).

- **The anchors of the session's own day** (BH-24). The detail scored every past session on
  TODAY's anchors, while ``session_structure`` and the stored adherence use the session's own
  day: after a retest every earlier quality session read as under- or over-delivered, and the
  two tools gave opposite verdicts on the same rep.
- **The prescription's own zone system** (BH-25). A pace- or power-prescribed session was
  scored against its HEART-RATE zone minutes under shared labels ("Z2" of threshold pace
  against "Z2" of LTHR), so a run at exactly its prescribed pace could score intensity 0, and
  the week's roll-up added minutes of different systems together.
- **The athlete's rating, wherever they gave it** (BH-09, the report half). The report read
  only the post-session record, so a run the athlete rated on the watch carried no rating.
"""

from __future__ import annotations

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

import time_machine

from tests.traen import session_analysis_fixtures as fx
from tests.traen.activity_fixtures import add_activity
from tests.traen.mcp_calls import mcp_call
from tests.traen.plan_seed import seed_week
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, AnchorId, AnchorSport
from traen.db.session import open_session
from traen.db.tenancy import provision_user, resolve_athlete_id, use_subject
from traen.enums import SportType
from traen.transformers.histogram import compute_intensity_histogram

CPH = ZoneInfo("Europe/Copenhagen")
SUBJECT = "week-review-detail@example.invalid"


def _tool(subject: str, name: str, args: dict, clock: dt.datetime):
    return mcp_call(subject, name, args, clock=clock)


def _athlete() -> uuid.UUID:
    from traen.coach.athlete import set_athlete_timezone

    aid = provision_user(SUBJECT)
    with use_athlete(aid), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
    return aid


def _activity(aid, local: dt.datetime, *, key: str, sport: SportType, minutes: int, link: str | None,
              **fields) -> None:
    with use_athlete(aid), open_session() as s:
        add_activity(s, local.astimezone(dt.UTC).replace(tzinfo=None), sport=sport, minutes=minutes, key=key,
                     load_score=50.0, planned_session_id=link, **fields)


def _session_yaml(sid: str, day: str, sport: str, title: str, minutes: float, intensity: str) -> str:
    activity, workout_type = {"run": ("run", "easy"), "bike": ("ride", "endurance")}[sport]
    return f"""\
  - id: {sid}
    day: {day}
    sport: {sport}
    title: "{title}"
    purpose: steady aerobic
    prescription:
      description: steady
      general_info:
        title: "{title}"
        purpose: steady aerobic
        workout_type: {workout_type}
        estimated_duration_minutes: {minutes}
        difficulty: 4
      session_structure:
        - type: segment
          name: Steady
          intent: work
          activity: {activity}
          prescription:
            mode: time
            time_minutes: {minutes}
          targets:
            intensity: {intensity}
"""


WEEK = "2026-W42"  # Monday 12 .. Sunday 18 October 2026
THURSDAY = dt.datetime(2026, 10, 15, 12, 0, tzinfo=CPH)
PACE_RUN = _session_yaml("s_pacezone01", "tue", "run", "Steady pace run", 45.0, "{percent: 82, of: threshold_pace}")
POWER_RIDE = _session_yaml("s_powerzone1", "wed", "bike", "Z2 ride", 60.0, "{zone: Z2, of: ftp}")
#: Run at exactly 82 % of a 4.0 m/s threshold speed: 3.28 m/s for 45 minutes.
STEADY_SPEED_MS = 3.28


def _anchors(aid) -> None:
    with use_athlete(aid), open_session() as s:
        fx.anchor_candidate(s, sport=AnchorSport.RUNNING, anchor_id=AnchorId.THRESHOLD_PACE, value=4.0,
                            unit="m/s", day=dt.date(2026, 10, 10))
        fx.anchor_candidate(s, sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=250.0, unit="W",
                            day=dt.date(2026, 10, 10))


def _pace_run(aid, *, histogram: bool) -> None:
    """The steady run, its HR in run-HR Z1 throughout (135 bpm), and — when the watch recorded
    speed — the speed histogram the transform stores, from the transform's own function."""
    _activity(aid, dt.datetime(2026, 10, 13, 7, 0, tzinfo=CPH), key="g-pace-run", sport=SportType.RUN, minutes=45,
              link="s_pacezone01", distance_km=8.86, avg_hr=135, zone_distribution={"Z1": 45.0},
              intensity_histogram=(
                  compute_intensity_histogram([STEADY_SPEED_MS] * 45 * 60, metric="speed") if histogram else None
              ))


def _session(view: dict, session_id: str) -> dict:
    return next(s for s in view["planned"]["sessions"] if s["session_id"] == session_id)


# ── BH-24: the session's own day's anchors ────────────────────────────────────


def test_a_session_before_a_retest_is_judged_on_the_ftp_of_its_own_day():
    """The 5 x 5 at 250 W was ridden on 9 July under an FTP of 250 W; an FTP of 300 W has
    been in force since 25 August. Read on 1 September, the detail and ``session_structure``
    agree on every rep — each on target — where the detail used to put every rep 17 % under."""
    fx.seed_five_by_five()
    with use_athlete(resolve_athlete_id(fx.SUBJECT)), open_session() as s:
        fx.anchor_candidate(s, sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=300.0, unit="W",
                            day=dt.date(2026, 9, 4))
    clock = dt.datetime(2026, 9, 1, 12, 0, tzinfo=CPH)
    detail = _tool(fx.SUBJECT, "week_review", {"iso_week": fx.ISO_WEEK, "detail": True}, clock)
    structure = _tool(fx.SUBJECT, "session_structure", {"activity_key": fx.KEY}, clock)

    session = _session(detail, fx.PLANNED_SESSION_ID)
    reps = [segment for segment in structure["segments"] if segment["id"].startswith("rep:")]
    assert [b["outcome"] for b in session["bouts"]] == [r["outcome"] for r in reps] == ["on_target"] * 5
    assert session["adherence_verdict"] == structure["alignment"]["verdict"] == "as_prescribed"
    assert session["adherence_score"] == structure["alignment"]["adherence_score"]


def test_a_done_sessions_page_reads_on_its_own_day_at_any_age(monkeypatch):
    """The same July ride and later FTP, on the session's own page eight weeks on: its planned watts, its
    comparison and its recording's efforts name one target, 100 % of July's 250 W. Older than the plan
    window the first two were read on September's tests, which name no FTP, beside a recording held to July's."""
    from fastapi.testclient import TestClient

    from traen.app.server import build_app

    fx.seed_five_by_five()
    with use_athlete(resolve_athlete_id(fx.SUBJECT)), open_session() as s:
        fx.anchor_candidate(s, sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=300.0, unit="W",
                            day=dt.date(2026, 9, 4))
    monkeypatch.setenv("DEV_SUBJECT", fx.SUBJECT)
    with time_machine.travel(dt.datetime(2026, 9, 1, 12, 0, tzinfo=CPH), tick=False), TestClient(build_app()) as client:
        page = client.get(f"/api/plan/sessions/{fx.PLANNED_SESSION_ID}").json()
    efforts = [p for p in page["recording"]["parts"] if p["kind"] == "effort"]
    assert [(p["target"]["value"], p["outcome"]) for p in efforts] == [(250.0, "on_target")] * 5
    assert [outcome for row in page["execution"]["sets"] for outcome in row["outcomes"]] == ["on_target"] * 5
    (work,) = [c for s in page["structure"]["steps"] for c in s.get("children") or [] if c["intent"] == "work"]
    assert "250 W" in str(work["intensity_target"]) and "300 W" not in str(page["structure"])


def test_the_activity_page_and_session_detail_judge_a_session_on_its_own_day_too(monkeypatch):
    """The 5 x 5 ridden at 270 W on 9 July under an FTP of 250 W: every rep 8 % over. A retest
    of 300 W dated 13 July disagrees with the test before it, so on Wednesday 15 July no FTP
    is usable at all. Read that day, with the ride's week still in the plan window, the
    activity page and the dashboard's session agree with ``week_review(detail)`` and
    ``session_structure``: every rep over. On today's anchors they had no power target and
    called every rep on target by its duration."""
    from fastapi.testclient import TestClient
    from sqlalchemy import update

    from traen.analytics.zones_view import build_threshold_dict
    from traen.app.server import build_app

    aid = fx.seed_five_by_five()
    with use_athlete(aid), open_session() as s:
        s.execute(update(ActivityResult).where(ActivityResult.planned_session_id == fx.PLANNED_SESSION_ID).values(
            interval_analysis=fx.five_by_five_interval_analysis(rep_w=270.0, dip=False)))
        fx.anchor_candidate(s, sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=300.0, unit="W",
                            day=dt.date(2026, 7, 23))  # dated ten days before: 13 July
    clock = dt.datetime(2026, 7, 15, 12, 0, tzinfo=CPH)
    with time_machine.travel(clock, tick=False), use_athlete(aid), open_session() as s:
        assert build_threshold_dict(s)["ftp"] is None  # the two tests disagree: no FTP today
        assert build_threshold_dict(s, as_of=fx.DAY)["ftp"] == 250.0
    detail = _tool(fx.SUBJECT, "week_review", {"iso_week": fx.ISO_WEEK, "detail": True}, clock)
    structure = _tool(fx.SUBJECT, "session_structure", {"activity_key": fx.KEY}, clock)
    monkeypatch.setenv("DEV_SUBJECT", fx.SUBJECT)
    with time_machine.travel(clock, tick=False), TestClient(build_app()) as client:
        page = client.get(f"/api/activity/{fx.KEY}").json()
        session_response = client.get(f"/api/plan/sessions/{fx.PLANNED_SESSION_ID}")
        assert session_response.status_code == 200, session_response.text
    # Today shows the present ISO week only (plan-store package 3), so it no longer reaches the anchor
    # rule's ended-plan exception (``in_plan_window``'s current week); its summary of the session is
    # read on the Sunday of the session's own week, where Today holds it.
    with time_machine.travel(dt.datetime(2026, 7, 12, 12, 0, tzinfo=CPH), tick=False), \
            TestClient(build_app()) as client:
        today = client.get("/api/today").json()

    over = ["over"] * 5
    assert [b["outcome"] for b in _session(detail, fx.PLANNED_SESSION_ID)["bouts"]] == over
    assert [r["outcome"] for r in structure["segments"] if r["id"].startswith("rep:")] == over
    assert [p["outcome"] for p in page["parts"] if p["kind"] == "effort"] == over
    (summary,) = [v for w in today["plan"]["weeks"] for v in w["sessions"] if v["id"] == fx.PLANNED_SESSION_ID]
    view = session_response.json()
    assert summary["status"] == view["status"]
    assert [outcome for row in view["execution"]["sets"] for outcome in row["outcomes"]] == over


# ── BH-25: the prescription's own zone system ─────────────────────────────────


def test_a_run_at_its_prescribed_pace_scores_full_intensity_on_its_pace_zones():
    """45 min at 82 % of threshold pace (pace Z2), HR in HR-Z1 throughout: in pace zones the run
    was exactly as prescribed. Scored against HR-Z1 under the pace plan's "Z2" label, it read 0."""
    aid = _athlete()
    _anchors(aid)
    with use_subject(SUBJECT):
        seed_week(f'iso_week: "{WEEK}"\nsessions:\n' + PACE_RUN)
    _pace_run(aid, histogram=True)

    run = _session(_tool(SUBJECT, "week_review", {"iso_week": WEEK, "detail": True}, THURSDAY), "s_pacezone01")
    assert run["scores"]["intensity"] == 100.0
    assert run["zones"] == [{"sport": "run", "metric": "pace", "zone": "Z2", "planned_min": 45.0, "actual_min": 45.0}]
    assert "zones_not_comparable" not in run.get("flags", [])


def test_without_a_speed_record_a_pace_prescription_is_not_comparable_never_zero():
    """No speed histogram: the run cannot be read in pace zones. Its intensity is not scored
    (the composite rests on the duration), the session says so, and its HR minutes keep their
    own key rather than standing in for pace."""
    aid = _athlete()
    _anchors(aid)
    with use_subject(SUBJECT):
        seed_week(f'iso_week: "{WEEK}"\nsessions:\n' + PACE_RUN)
    _pace_run(aid, histogram=False)

    run = _session(_tool(SUBJECT, "week_review", {"iso_week": WEEK, "detail": True}, THURSDAY), "s_pacezone01")
    assert "intensity" not in run["scores"]
    assert run["scores"]["weights"] == {"duration": 1.0}
    assert "zones_not_comparable" in run["flags"]
    assert run["zones"] == [
        {"sport": "run", "metric": "heart_rate", "zone": "Z1", "actual_min": 45.0},
        {"sport": "run", "metric": "pace", "zone": "Z2", "planned_min": 45.0},
    ]


def test_the_week_rollup_keeps_each_zone_system_apart():
    """A powered ride prescribed in power Z2 and the pace run: the roll-up's rows carry sport
    and metric, the ride's HR minutes are not added under its power labels, and the run's
    pace Z2 is not the ride's power Z2."""
    aid = _athlete()
    _anchors(aid)
    with use_subject(SUBJECT):
        seed_week(f'iso_week: "{WEEK}"\nsessions:\n' + PACE_RUN + POWER_RIDE)
    _pace_run(aid, histogram=True)
    _activity(aid, dt.datetime(2026, 10, 14, 7, 0, tzinfo=CPH), key="g-power-ride", sport=SportType.BIKE,
              minutes=60, link="s_powerzone1", distance_km=30.0, avg_power=170,
              power_zone_distribution={"Z2": 50.0, "Z3": 10.0}, zone_distribution={"Z1": 20.0, "Z2": 40.0})

    view = _tool(SUBJECT, "week_review", {"iso_week": WEEK, "detail": True}, THURSDAY)
    rollup = {(z["sport"], z["metric"], z["zone"]): z for z in view["planned"]["rollup"]["zones"]}
    assert rollup == {
        ("bike", "power", "Z2"): {"sport": "bike", "metric": "power", "zone": "Z2", "planned_min": 60.0,
                                  "actual_min": 50.0},
        ("bike", "power", "Z3"): {"sport": "bike", "metric": "power", "zone": "Z3", "actual_min": 10.0},
        ("run", "pace", "Z2"): {"sport": "run", "metric": "pace", "zone": "Z2", "planned_min": 45.0,
                                "actual_min": 45.0},
    }
    ride = _session(view, "s_powerzone1")
    assert ride["scores"]["intensity"] == round(100 * 50 / 60, 1)


def test_the_dashboard_names_the_system_of_every_zone_row(monkeypatch):
    """The Z2-of-FTP ride recorded without a power meter: its planned power Z2 and its done HR
    minutes are rows of two systems. The dashboard's session carries each row's system (the SPA
    keys and labels its rows by it): two bare "Z2" rows read as one zone twice, and the SPA's rows
    are keyed by zone."""
    from fastapi.testclient import TestClient

    from traen.app.server import build_app

    aid = _athlete()
    _anchors(aid)
    with use_subject(SUBJECT):
        seed_week(f'iso_week: "{WEEK}"\nsessions:\n' + POWER_RIDE)
    _activity(aid, dt.datetime(2026, 10, 14, 7, 0, tzinfo=CPH), key="g-unpowered", sport=SportType.BIKE,
              minutes=60, link="s_powerzone1", distance_km=30.0, zone_distribution={"Z1": 20.0, "Z2": 40.0})
    rows = [
        {"sport": "bike", "metric": "heart_rate", "zone": "Z1", "planned_min": None, "actual_min": 20.0},
        {"sport": "bike", "metric": "heart_rate", "zone": "Z2", "planned_min": None, "actual_min": 40.0},
        {"sport": "bike", "metric": "power", "zone": "Z2", "planned_min": 60.0, "actual_min": None},
    ]
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with time_machine.travel(THURSDAY, tick=False), TestClient(build_app()) as client:
        session_response = client.get("/api/plan/sessions/s_powerzone1")
        assert session_response.status_code == 200, session_response.text
    view = session_response.json()
    assert view["execution"]["zones"] == rows


# ── BH-09: the rating the athlete gave on the watch ───────────────────────────

EASY_RUN = _session_yaml("s_watchrpe01", "mon", "run", "Easy run", 50.0, "{percent: 75, of: threshold_pace}")


def _watch_rated_run(aid) -> None:
    """A Monday run the athlete rated on the watch: RPE 3 and feel "normal", as the Garmin
    transform stores them (``directWorkoutRpe`` 30, ``directWorkoutFeel`` 50)."""
    with use_subject(SUBJECT):
        seed_week(f'iso_week: "{WEEK}"\nsessions:\n' + EASY_RUN)
    _activity(aid, dt.datetime(2026, 10, 12, 7, 0, tzinfo=CPH), key="g-watch-rated", sport=SportType.RUN,
              minutes=48, link="s_watchrpe01", distance_km=8.5, workout_rpe=30, feel=50)


def _report(aid) -> dict | None:
    view = _tool(SUBJECT, "week_review", {"iso_week": WEEK, "detail": True}, THURSDAY)
    return _session(view, "s_watchrpe01").get("report")


def test_a_watch_rated_run_with_no_record_reports_the_watchs_rating():
    aid = _athlete()
    _watch_rated_run(aid)
    assert _report(aid) == {"rpe": 3.0, "rpe_source": "watch", "feel": 3, "feel_source": "watch"}


def test_a_record_without_a_rating_still_reports_the_watchs():
    from traen.interactions.session_report_write import put_session_report
    from traen.schemas.session_report import SessionReportPatch

    aid = _athlete()
    _watch_rated_run(aid)
    with use_athlete(aid), open_session() as s:
        put_session_report(s, "g-watch-rated", SessionReportPatch(notes="heavy legs"), source="dashboard")
    assert _report(aid) == {"notes": "heavy legs", "rpe": 3.0, "rpe_source": "watch", "feel": 3,
                            "feel_source": "watch"}


def test_the_athletes_own_rating_wins_and_the_watchs_differing_one_shows_beside_it():
    from traen.interactions.session_report_write import put_session_report
    from traen.schemas.session_report import SessionReportPatch

    aid = _athlete()
    _watch_rated_run(aid)
    with use_athlete(aid), open_session() as s:
        put_session_report(s, "g-watch-rated", SessionReportPatch(session_rpe=5, feel=4), source="dashboard")
    assert _report(aid) == {"session_rpe": 5, "feel": 4, "watch_rpe": 3.0}
