"""``training_load`` and ``training_forecast`` on a week still being lived (BH-26, BH-27).

Driven through the handler ``/mcp`` runs, on Copenhagen-zoned clocks (a UTC-aware travel
sets the process zone to UTC and hides every process-zone defect).

- **BH-26.** Both tools compared part of a week with all of one: ``training_load``'s newest
  row runs to today while the row before it is whole (a flat load read -57 % on a
  Wednesday), and ``training_forecast``'s second week ramped against the remainder of this
  one (+75 % for the same flat load). Neither prints a ratio against the week before any more
  (WORKLOG D227); the open load row says how much of it is in, and the forecast's own week
  names its executed load beside what is still to come.
- **BH-27.** ``training_forecast`` projected from tomorrow and took today as already in the
  seed, so a session planned today and not yet done was in neither. It is projected on
  today; once done, it is counted once, as executed.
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

CPH = ZoneInfo("Europe/Copenhagen")
SUBJECT = "github|part-weeks"
#: Wednesday 2026-10-14 (2026-W42), midday in Copenhagen.
WEDNESDAY = dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH)
#: Saturday 2026-10-17 (2026-W42), 09:00 in Copenhagen: the long run is still ahead.
SATURDAY = dt.datetime(2026, 10, 17, 9, 0, tzinfo=CPH)
#: An hour at 75 % of threshold pace: 56.25 TSS (IF 0.75, squared, x 100), which a session
#: estimate rounds to 56.2.
HOUR_TSS = 56.25


@pytest.fixture
def athlete():
    aid = provision_user(SUBJECT)
    with use_athlete(aid), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
    return aid


def _ran(aid, day: dt.date, *, load: float, minutes: int = 60, at: dt.time = dt.time(7, 0),
         zone: ZoneInfo = CPH) -> None:
    """A synced run, started at ``at`` on the athlete's clock (``zone``, Copenhagen unless named)."""
    with use_athlete(aid), open_session() as s:
        add_activity(s, dt.datetime.combine(day, at, tzinfo=zone).astimezone(dt.timezone.utc), minutes=minutes,
                     key=f"part-{day.isoformat()}-{at.hour}-{at.minute}", distance_km=minutes / 5.0, load_score=load)


def _tool(name: str, args: dict, clock: dt.datetime):
    return mcp_call(SUBJECT, name, args, clock=clock)


def _rows(tsv: str) -> list[dict[str, str]]:
    header, *lines = tsv.splitlines()
    return [dict(zip(header.split("\t"), line.split("\t"), strict=True)) for line in lines]


def _week(payload: dict, iso: str) -> dict:
    return next(w for w in payload["weeks"] if w["iso_week"] == iso)


def _every_day(iso_week: str, prefix: str) -> str:
    days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    return week_yaml(iso_week, [
        endurance_session(sport="run", day=day, minutes=60, workout_type="easy", percent=75.0,
                          sid=f"{prefix}{i}", title=f"Easy {day}")
        for i, day in enumerate(days)
    ])


# ── BH-26: training_load's open week ─────────────────────────────────────────


def test_training_loads_open_week_says_how_much_of_it_is_in_and_prints_no_change(athlete):
    """Fifty a day, every day: on Wednesday the open week holds three days of it."""
    for i in range(40):
        _ran(athlete, WEDNESDAY.date() - dt.timedelta(days=i), load=50.0)
    payload = _tool("training_load", {"days": 21, "granularity": "week"}, WEDNESDAY)
    open_week, *whole = _rows(payload["rows"])
    assert open_week["period"] == "2026-10-12/2026-10-18"
    assert open_week["load_score"] == "150.0"
    assert whole and {row["load_score"] for row in whole} == {"350.0"}
    # No change against the week before, in any row (it read -57.1 here: three days against seven).
    assert not {column for column in open_week if "pct" in column or "acwr" in column}
    assert payload["partial_period"]["observed_days"] == 3
    (note,) = [n for n in payload["notes"] if "has not elapsed" in n]
    assert "monotony or strain" in note


# ── BH-26: training_forecast's next week ─────────────────────────────────────


def test_this_weeks_row_names_its_executed_load_beside_what_is_to_come(athlete):
    """The same easy hour planned every day of this week and next, and run Monday to
    Wednesday: this week's executed and planned load together are next week's."""
    with time_machine.travel(WEDNESDAY, tick=False), use_subject(SUBJECT):
        seed_week(_every_day("2026-W42", "s_partw4200"))
        seed_week(_every_day("2026-W43", "s_partw4300"))
    for day in (12, 13, 14):
        _ran(athlete, dt.date(2026, 10, day), load=HOUR_TSS)
    payload = _tool("training_forecast", {}, WEDNESDAY)
    this, after = _week(payload, "2026-W42"), _week(payload, "2026-W43")
    assert this["executed_through"] == "2026-10-14"
    assert this["executed_tss"] == pytest.approx(3 * HOUR_TSS, abs=0.1)
    assert this["session_tss"] == pytest.approx(4 * HOUR_TSS, abs=0.25)  # Thursday to Sunday
    assert after["session_tss"] == pytest.approx(this["executed_tss"] + this["session_tss"], abs=0.5)
    assert "ramp_pct" not in after and "executed_through" not in after
    assert any("2026-W42" in n and "executed" in n for n in payload["notes"])


# ── BH-27: today's session ───────────────────────────────────────────────────

LONG, RECOVERY = "s_partlong01", "s_partrecov1"


def _weekend(aid, *, zone: ZoneInfo = CPH, clock: dt.datetime = SATURDAY) -> None:
    """Three weeks of an easy hour a day behind, then Saturday's long run and Sunday's
    recovery run planned."""
    for i in range(1, 22):
        _ran(aid, SATURDAY.date() - dt.timedelta(days=i), load=HOUR_TSS, zone=zone)
    with time_machine.travel(clock, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml("2026-W42", [
            endurance_session(sport="run", day="sat", minutes=150, workout_type="long", percent=75.0, sid=LONG,
                              title="Long run"),
            endurance_session(sport="run", day="sun", minutes=30, workout_type="recovery", percent=70.0,
                              sid=RECOVERY, title="Recovery run"),
        ]))


def test_a_session_planned_today_and_not_yet_done_is_projected(athlete):
    _weekend(athlete)
    payload = _tool("training_forecast", {}, SATURDAY)
    week = _week(payload, "2026-W42")
    # 150 min at 0.75 is 140.6 and 30 min at 0.70 is 24.5. Before, only Sunday's 24.5.
    assert week["session_tss"] == pytest.approx(2.5 * HOUR_TSS + 0.5 * 0.70**2 * 100, abs=0.1)
    assert any("Long run" in n and "2026-10-17" in n for n in payload["notes"])


def test_a_session_done_today_is_counted_once_as_executed(athlete):
    """Done at 07:30, the long run is in the seed and the week's executed load, and not in
    its planned load; its projected CTL is the one the still-due run projected."""
    _weekend(athlete)
    due = _week(_tool("training_forecast", {}, SATURDAY), "2026-W42")
    _ran(athlete, SATURDAY.date(), load=2.5 * HOUR_TSS, minutes=150, at=dt.time(7, 30))
    payload = _tool("training_forecast", {}, SATURDAY)
    done = _week(payload, "2026-W42")
    assert done["session_tss"] == pytest.approx(0.5 * 0.70**2 * 100, abs=0.1)
    assert done["executed_tss"] == pytest.approx(due["executed_tss"] + 2.5 * HOUR_TSS, abs=0.1)
    assert done["end_ctl"] == pytest.approx(due["end_ctl"], abs=0.1)
    assert not any("Long run" in n and "no activity" in n for n in payload["notes"])


# ── BH-27 on the athlete's own day, at both ends of it ───────────────────────
# "Today" is the athlete's day, and "done" is what week_review reads: the forecast asks the
# week summary's matcher, so the two cannot disagree. Read at 00:30 and at 23:30 local, in
# Copenhagen and in New York, on Copenhagen-zoned clocks (the process zone is then not the
# New York athlete's): 00:30 on Saturday in Copenhagen is still Friday in UTC, and 23:30 on
# Saturday in New York is already Sunday in UTC and in Copenhagen.

NY = ZoneInfo("America/New_York")


def _planned(review: dict, session_id: str) -> dict:
    return next(s for s in review["planned"]["sessions"] if s["session_id"] == session_id)


@pytest.mark.parametrize("done", [False, True], ids=["due", "done"])
@pytest.mark.parametrize("local_time", [dt.time(0, 30), dt.time(23, 30)], ids=["00:30", "23:30"])
@pytest.mark.parametrize("zone", [CPH, NY], ids=["copenhagen", "new-york"])
def test_todays_session_is_the_athletes_and_done_is_what_week_review_reads(zone, local_time, done):
    saturday = SATURDAY.date()
    clock = dt.datetime.combine(saturday, local_time, tzinfo=zone).astimezone(CPH)
    aid = provision_user(SUBJECT)
    with use_athlete(aid), open_session() as s:
        set_athlete_timezone(s, zone.key)
    _weekend(aid, zone=zone, clock=clock)
    # Done: a short run just after midnight, or the long run itself in the evening. Either
    # is Saturday's on the athlete's calendar, whatever day it is in UTC.
    minutes, at = (20, dt.time(0, 5)) if local_time.hour == 0 else (150, dt.time(21, 0))
    if done:
        _ran(aid, saturday, load=minutes / 60 * HOUR_TSS, minutes=minutes, at=at, zone=zone)

    forecast = _tool("training_forecast", {}, clock)
    review = _tool("week_review", {}, clock)
    week = _week(forecast, "2026-W42")
    assert review["week"] == "2026-W42"
    assert week["executed_through"] == saturday.isoformat()
    recovery_tss = 0.5 * 0.70**2 * 100
    due_note = any("Long run" in n and saturday.isoformat() in n for n in forecast["notes"])
    if done:
        # Done either way; the 20-minute run is short of the 150-minute long run (D297).
        assert _planned(review, LONG)["status"] == ("partial" if minutes < 150 else "completed")
        assert week["session_tss"] == pytest.approx(recovery_tss, abs=0.1)  # counted once, as executed
        assert week["executed_tss"] == pytest.approx(5 * HOUR_TSS + minutes / 60 * HOUR_TSS, abs=0.1)
        assert not due_note
    else:
        assert _planned(review, LONG)["status"] == "today"
        assert week["session_tss"] == pytest.approx(2.5 * HOUR_TSS + recovery_tss, abs=0.1)
        assert week["executed_tss"] == pytest.approx(5 * HOUR_TSS, abs=0.1)  # Monday to Friday
        assert due_note


# ── WORKLOG D227: no ratio against a baseline in any load tool's answer ───────


def _keys_and_headers(value) -> set[str]:
    """Every key of ``value``, and every column of a TSV string in it."""
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys_and_headers(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys_and_headers(v)}
    if isinstance(value, str) and "\t" in value:
        return set(value.splitlines()[0].split("\t"))
    return set()


def test_no_load_tool_answers_with_a_ratio_field(athlete):
    """`training_load` (every granularity, narrowed or not), `training_forecast` and `plan_audit`
    on two planned weeks and forty days of history: no key and no column is a ratio field
    (`audit-no-acwr`'s `RATIO_FIELD`), the guard's static rule seen from the answers."""
    from scripts.harness.domain_rules import RATIO_FIELD

    with time_machine.travel(WEDNESDAY, tick=False), use_subject(SUBJECT):
        seed_week(_every_day("2026-W42", "s_ratio4200"))
        seed_week(_every_day("2026-W43", "s_ratio4300"))
    for i in range(40):
        _ran(athlete, WEDNESDAY.date() - dt.timedelta(days=i), load=50.0)
    answers = [
        *(_tool("training_load", {"days": 60, "granularity": g}, WEDNESDAY) for g in ("day", "week", "month")),
        _tool("training_load", {"days": 60, "sports": ["run"]}, WEDNESDAY),
        _tool("training_forecast", {}, WEDNESDAY),
        _tool("plan_audit", {"start": "2026-10-12", "end": "2026-10-25"}, WEDNESDAY),
    ]
    found = {key for answer in answers for key in _keys_and_headers(answer)}
    assert {"ctl", "planned_tss", "planned_minutes"} <= found  # the answers were read
    assert not {key for key in found if RATIO_FIELD.search(key)}
