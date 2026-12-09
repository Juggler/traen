"""``plan_audit`` keys its executed history on the athlete's days (BH-28), and an unplanned
previous week is not a week of 0 minutes (BH-87).

Driven through the handler ``/mcp`` runs, on clocks zoned like the athlete (a UTC-aware
travel sets the process zone to UTC and hides every process-zone defect).

- **BH-28.** The history cutoff was the audited Monday stamped UTC, and the baselines keyed
  each activity on its UTC date. In Copenhagen a session in the audited Monday's first local
  hours counted as history before the week; west of UTC every Sunday-evening session moved
  into the next week and out of the history it belongs to.
- **BH-87.** ``prev_week_total_minutes`` summed the stored previous week, so a week with no
  stored plan read 0.0, a ramp from zero.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
import time_machine

from tests.traen.activity_fixtures import add_activity
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.mcp_calls import mcp_call
from tests.traen.plan_seed import seed_week
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType

SUBJECT = "github|audit-athlete-days"
CPH, NY = ZoneInfo("Europe/Copenhagen"), ZoneInfo("America/New_York")
EASY = "s_auditday01"


def _athlete(zone: ZoneInfo, clock: dt.datetime):
    aid = provision_user(SUBJECT)
    with use_athlete(aid), open_session() as s:
        set_athlete_timezone(s, zone.key)
    with time_machine.travel(clock, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml("2026-W42", [
            endurance_session(sport="run", day="thu", minutes=45, workout_type="easy", sid=EASY, title="Easy run"),
        ]))
    return aid


def _ran(aid, local: dt.datetime, minutes: int = 60) -> None:
    """A synced run started at ``local`` (an aware instant on the athlete's clock)."""
    with use_athlete(aid), open_session() as s:
        add_activity(s, local.astimezone(dt.timezone.utc), minutes=minutes, key=f"day-{local.isoformat()}",
                     distance_km=minutes / 5.0, load_score=float(minutes))


def _audit(clock: dt.datetime, **args) -> dict:
    return mcp_call(SUBJECT, "plan_audit", args, clock=clock)


def _run_ramp(report: dict, iso: str) -> dict:
    week = next(w for w in report["weeks"] if w["iso_week"] == iso)
    return next(s for s in week["ramp"]["sports"] if s["sport"] == "run")


# ── BH-28: the athlete's days ────────────────────────────────────────────────


def test_a_run_in_the_audited_mondays_first_local_hours_is_that_weeks_not_history():
    """00:30 on Monday 12 October in Copenhagen is 22:30Z on Sunday. Nothing was run in the
    28 days before W42, so W42's baselines are empty; the run is W43's history."""
    tuesday = dt.datetime(2026, 10, 13, 12, 0, tzinfo=CPH)
    aid = _athlete(CPH, tuesday)
    _ran(aid, dt.datetime(2026, 10, 12, 0, 30, tzinfo=CPH))
    w42 = _run_ramp(_audit(tuesday), "2026-W42")
    assert w42["baseline_weekly_minutes_28d"] == 0.0  # was 15.0
    assert w42.get("longest_executed_minutes_30d") is None  # was 60.0
    assert "longest_executed_minutes_90d" not in w42  # the 90-day longest only gates a note
    # W43 starts after today, so its baseline is projected (D175): the Monday run, and the
    # 45-minute run planned for Thursday as if done: (60 + 45) / 4 weeks.
    w43 = _run_ramp(_audit(tuesday, start="2026-10-19"), "2026-W43")
    assert w43["baseline_weekly_minutes_28d"] == 26.2
    assert w43["longest_executed_minutes_30d"] == 60.0
    assert (w43["baseline_planned_days"], w43["longest_planned_minutes_30d"]) == (5, 45.0)


def test_a_new_york_sunday_evening_run_stays_in_its_local_week():
    """21:00 on Sunday 11 October in New York is 01:00Z on Monday: it is W41's run, so it is
    in W42's history; on the UTC date it fell into W42 and out of the history."""
    tuesday = dt.datetime(2026, 10, 13, 12, 0, tzinfo=NY)
    aid = _athlete(NY, tuesday)
    _ran(aid, dt.datetime(2026, 10, 11, 21, 0, tzinfo=NY))
    w42 = _run_ramp(_audit(tuesday), "2026-W42")
    assert w42["baseline_weekly_minutes_28d"] == 15.0  # was 0.0
    assert w42["longest_executed_minutes_30d"] == 60.0  # was absent
    assert w42["weeks_higher_in_52"] == 1  # W41's hour is above the 45 planned


# ── BH-87: an unplanned previous week ────────────────────────────────────────


def test_an_unplanned_previous_week_has_no_total_and_says_so():
    """W41 has no stored session; the athlete ran it anyway. Its planned total is unknown,
    not 0.0."""
    tuesday = dt.datetime(2026, 10, 13, 12, 0, tzinfo=CPH)
    aid = _athlete(CPH, tuesday)
    for day in (6, 8, 10):
        _ran(aid, dt.datetime(2026, 10, day, 7, 0, tzinfo=CPH), minutes=100)
    ramp = next(w for w in _audit(tuesday)["weeks"] if w["iso_week"] == "2026-W42")["ramp"]
    assert ramp.get("prev_week_total_minutes") is None  # was 0.0
    assert any("2026-W41" in note and "prev_week_total_minutes" in note for note in ramp["notes"])


def test_a_planned_previous_week_keeps_its_total():
    tuesday = dt.datetime(2026, 10, 13, 12, 0, tzinfo=CPH)
    _athlete(CPH, tuesday)
    with time_machine.travel(tuesday, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml("2026-W41", [
            endurance_session(sport="run", day="sat", minutes=80, workout_type="long", sid="s_auditday02",
                              title="Long run"),
        ]))
    ramp = next(w for w in _audit(tuesday)["weeks"] if w["iso_week"] == "2026-W42")["ramp"]
    assert ramp["prev_week_total_minutes"] == 80.0
    assert not any("prev_week_total_minutes" in note for note in ramp["notes"])


# ── the baselines key every activity on the athlete's day ───────────────────


@pytest.mark.parametrize("zone", [CPH, NY])
def test_the_baselines_count_a_late_evening_run_on_its_local_day(zone):
    """``compute_baselines`` keys on ``athlete_day``: 23:30 local on the Sunday before the
    audited week is that Sunday, inside the history, in either zone."""
    from types import SimpleNamespace

    from traen.analytics.audit.baselines import compute_baselines

    sunday = dt.date(2026, 10, 11)
    late = SimpleNamespace(
        sport_type=SportType.RUN, started_at=dt.datetime(2026, 10, 11, 23, 30, tzinfo=zone).astimezone(dt.UTC),
        duration_minutes=60, load_score=60.0, distance_km=None,
    )
    early = SimpleNamespace(
        sport_type=SportType.RUN, started_at=dt.datetime(2026, 10, 12, 0, 30, tzinfo=zone).astimezone(dt.UTC),
        duration_minutes=90, load_score=90.0, distance_km=None,
    )
    run = compute_baselines([late, early], end_date=sunday, sports=["run"], zone=zone)["run"]
    assert run.weekly_avg_minutes_28d == 15.0  # the Sunday hour only
    assert run.longest_minutes_30d == 60.0
    assert run.weekly_minutes_52w[-1] == 60.0
