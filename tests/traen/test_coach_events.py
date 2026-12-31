"""Which events ``traen.coach.events`` raises between two weekly reviews, and which it leaves alone (E-S336 to E-S341).

The world: Copenhagen, Wednesday 14 October 2026 at 10:00. A runner with a threshold run (key) every Tuesday and easy
runs on Mondays, Thursdays and Saturdays since late September, all recorded up to Sunday the 11th unless a test says
otherwise; this week is planned through Saturday. Ids and values are made up."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import update

from tests.traen.activity_fixtures import add_activity
from tests.traen.adherence_fixtures import METRICS, REP_S, rep_analysis, rep_structure_yaml
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_items.examples import MINIMAL, WEEK_TIME
from tests.traen.plan_items.measure_rows import seed_wellness
from tests.traen.plan_items.seed import seed_item
from tests.traen.plan_seed import seed_week
from tests.traen.session_analysis_fixtures import anchor_candidate
from traen.coach import events
from traen.coach.events import Event, Told, open_events
from traen.db.coach_models import PlanSession
from traen.db.garmin_models import GarminCredential
from traen.db.interactions_models import Answer, AthleteInput, Question, SessionComment
from traen.db.models import (
    AnchorId,
    AnchorSport,
    SyncRun,
    WellnessMetric,
    WellnessObservation,
)
from traen.db.plan_item_models import PlanItem
from traen.db.session_report_models import SessionReport
from traen.enums import SportType
from traen.interactions.levels import parse_level, reaches
from traen.plan.dates import WEEKDAY_CODES, iso_week_of
from traen.refusal import Refused

pytestmark = pytest.mark.usefixtures("copenhagen_midday")
CPH = ZoneInfo("Europe/Copenhagen")
TODAY = dt.date(2026, 10, 14)
NOW = dt.datetime(2026, 10, 14, 10, 0, tzinfo=CPH)
SUNDAY = dt.date(2026, 10, 18)
KEY = dt.date(2026, 10, 13)  # Tuesday's threshold run
FACT = "i_fact00000001"
AWAY = {**MINIMAL["schedule"], "title": "Away", "starts_on": "2026-10-10", "ends_on": "2026-10-20"}


def _sid(day: dt.date) -> str:
    return f"s_e{day:%Y%m%d}0"


def _utc(day: dt.date, hour: int, minute: int = 0) -> dt.datetime:
    """``hour`` on the athlete's clock on ``day``, as it is stored."""
    return dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=CPH).astimezone(dt.UTC).replace(tzinfo=None)


TYPES = {0: "easy", 1: "threshold", 3: "easy", 5: "easy"}
FIRST = dt.date(2026, 9, 21)


def _days(first: dt.date, last: dt.date) -> list[dt.date]:
    return [first + dt.timedelta(days=i) for i in range((last - first).days + 1)]


def _plan(types: dict[dt.date, str]) -> None:
    weeks: dict[str, list[str]] = {}
    for day, workout_type in sorted(types.items()):
        weeks.setdefault(iso_week_of(day), []).append(endurance_session(
            sport="run", day=WEEKDAY_CODES[day.weekday()], minutes=50, workout_type=workout_type, sid=_sid(day)))
    for week, sessions in weeks.items():
        seed_week(week_yaml(week, sessions))


def _planned(first: dt.date = FIRST, last: dt.date = SUNDAY) -> dict[dt.date, str]:
    return {day: TYPES[day.weekday()] for day in _days(first, last) if day.weekday() in TYPES}


def _run(s, day: dt.date, *, arrived: dt.datetime | None = None, minutes: int = 50, **fields):
    return add_activity(s, _utc(day, 7), sport=SportType.RUN, minutes=minutes, planned_session_id=_sid(day),
                        raw_fields={"ingested_at": arrived or _utc(day, 9)}, **fields)


@pytest.fixture
def world(db_session):
    """The runner of the module docstring, every planned day through Sunday the 11th recorded."""
    plan = _planned()
    _plan(plan)
    for day in plan:
        if day <= dt.date(2026, 10, 11):
            _run(db_session, day)
    return db_session


def _night(s, day: dt.date, value: float = 50, metric: WellnessMetric = WellnessMetric.RESTING_HR,
           at: dt.datetime | None = None) -> None:
    """A reading the watch gave for ``day``, stored at ``at``."""
    seed_wellness(s, metric, day, value)
    if at is not None:
        s.execute(update(WellnessObservation).where(WellnessObservation.date == day,
                                                    WellnessObservation.metric == metric).values(created_at=at))


def _written(s, item_id: str, at: dt.datetime) -> None:
    s.execute(update(PlanItem).where(PlanItem.id == item_id).values(updated_at=at))


def _synced(s, at: dt.datetime) -> None:
    s.add(SyncRun(window_start=FIRST, window_end=TODAY, completed_at=at))


def _open(s, *, now: dt.datetime = NOW, until: dt.date = SUNDAY, told: tuple[Told, ...] = (), still_open=None):
    s.flush()
    return open_events(s, now=now, until=until, told=told, still_open=still_open or (lambda *_: True))


def _kinds(found: list[Event]) -> list[tuple[str, str]]:
    return [(e.kind, e.ref) for e in found]


def _record(found: list[Event]) -> list[tuple[str, str]]:
    return [(e.kind, e.ref) for e in found if e.kind in events.RECORD_KINDS]


# ── the athlete's words ───────────────────────────────────────────────────────────────────────────────────────
def _input(s, kind: str, ref: str, at: dt.datetime) -> None:
    s.add(AthleteInput(kind=kind, ref=ref, at=at))


def _question(s, ref: str, kind: str, look_when: str | None = None) -> None:
    s.add(Question(id=ref, prompt="made up", kind=kind, active_from="2026-10-01", active_to="2026-10-31",
                   cadence="daily", created_at="2026-10-01T08:00:00+00:00", look_when=look_when))
    s.flush()


def _answer(s, ref: str, value: str, at: dt.datetime) -> None:
    s.add(Answer(question_id=ref, answer_date=TODAY.isoformat(), value=value, source="dashboard",
                 created_at="2026-10-14T06:00:00+00:00"))
    _input(s, "answer", f"{ref}:{TODAY.isoformat()}", at)


def test_the_athletes_words_are_events_and_their_text_stays_out(db_session):
    s, at = db_session, _utc(TODAY, 8)
    s.add(SessionComment(id=71, session_id="s_madeup001", body="My calf aches", source="athlete",
                         created_at="2026-10-14T06:00:00+00:00"))
    _input(s, "comment", "71", at)
    _question(s, "q_words", "text")
    _answer(s, "q_words", "My calf aches", at)
    run = add_activity(s, _utc(TODAY, 7), key="act-1", minutes=40)
    report = SessionReport(raw_activity_id=run.raw_activity_id, notes="My calf aches", source="dashboard", words_at=at)
    s.add(report)
    s.flush()
    _input(s, "report", str(report.id), at)

    found = _open(s)

    assert _kinds(found) == [("answer", f"q_words:{TODAY}"), ("comment", "71"), ("report", str(report.id))]
    assert not any("aches" in str(e) for e in found)
    assert "session s_madeup001" in found[1].line and "activity act-1" in found[2].line


@pytest.mark.parametrize("words", [
    {}, {"notes": "fine"}, {"notes": "fine", "words_at": _utc(dt.date(2026, 10, 1), 8)},
])
def test_a_rating_a_tick_and_an_old_comment_are_no_events(db_session, words):
    """The rating is new and the note beside it, if any, is not: written before looks were, or weeks ago."""
    s = db_session
    run = add_activity(s, _utc(TODAY, 7), key="act-1", minutes=40)
    report = SessionReport(raw_activity_id=run.raw_activity_id, session_rpe=10, feel=1, source="dashboard", **words)
    s.add(report)
    s.add(SessionComment(id=72, session_id="s_madeup001", body="fine", source="athlete",
                         created_at="2026-10-01T06:00:00+00:00"))
    s.flush()
    _input(s, "report", str(report.id), _utc(TODAY, 8))
    _input(s, "activity", str(run.raw_activity_id), _utc(TODAY, 8))
    _input(s, "comment", "72", _utc(dt.date(2026, 10, 1), 8))

    assert _open(s) == []


@pytest.mark.parametrize(("kind", "level", "value", "raised"), [
    ("scale_0_10", ">=6", "6", True), ("scale_0_10", ">=6", "5", False), ("scale_0_10", "<=2", "2", True),
    ("scale_0_10", "<=2", "3", False), ("scale_0_10", None, "10", False), ("bool", "yes", "yes", True),
    ("bool", "yes", "no", False), ("bool", None, "yes", False),
])
def test_an_answer_is_an_event_only_at_the_level_its_coach_set(db_session, kind, level, value, raised):
    _question(db_session, "q_level", kind, level)
    _answer(db_session, "q_level", value, _utc(TODAY, 8))
    assert _kinds(_open(db_session)) == ([("level", f"q_level:{TODAY}")] if raised else [])


@pytest.mark.parametrize(("kind", "level", "before", "value", "raised"), [
    ("scale_0_10", ">=5", "5", "5", False), ("scale_0_10", ">=5", "5", "7", True),
    ("scale_0_10", ">=5", "7", "6", False), ("scale_0_10", ">=5", "3", "5", True),
    ("scale_0_10", "<=3", "3", "1", True), ("bool", "yes", "yes", "yes", False),
    ("bool", "yes", "no", "yes", True),
])
def test_a_level_reached_again_is_an_event_only_when_it_goes_further(db_session, kind, level, before, value, raised):
    """A pain that sits at its level is read over time (E-S23): one look, not one a day."""
    _question(db_session, "q_level", kind, level)
    db_session.add(Answer(question_id="q_level", answer_date=KEY.isoformat(), value=before, source="dashboard",
                          created_at="2026-10-13T06:00:00+00:00"))
    _answer(db_session, "q_level", value, _utc(TODAY, 8))
    assert _kinds(_open(db_session)) == ([("level", f"q_level:{TODAY}")] if raised else [])


def test_an_unanswered_check_in_never_reaches_a_level(db_session):
    _question(db_session, "q_level", "scale_0_10", "<=3")
    assert _open(db_session) == []


def test_a_level_fits_its_check_in():
    assert (parse_level("scale_0_10", " >= 7 "), parse_level("bool", "No")) == (">=7", "no")
    assert reaches("<=10", "10") and not reaches(">=3", "not a number")
    for kind, value in (("scale_0_10", "7"), ("scale_0_10", ">=11"), ("scale_0_10", "yes"), ("bool", ">=1"),
                        ("text", "yes")):
        with pytest.raises(Refused):
            parse_level(kind, value)


# ── a key session with no trace ───────────────────────────────────────────────────────────────────────────────
def test_a_key_session_has_no_trace_only_once_the_watch_has_reported_after_its_day(world):
    """A reading of the same day says the watch was worn, not that the day was over; the next night's says it was,
    once a sync has finished since."""
    _run(world, dt.date(2026, 10, 12))
    world.add(GarminCredential(api_key_enc="made-up", updated_at="2026-09-01T08:00:00+00:00"))
    _night(world, KEY, at=_utc(KEY, 22))
    _synced(world, _utc(TODAY, 9))
    assert _record(_open(world)) == []

    _night(world, TODAY, at=_utc(TODAY, 9, 5))
    assert _record(_open(world)) == [], "that sync ended before the reading was stored"

    _synced(world, _utc(TODAY, 9, 6))
    found = _open(world)
    assert _record(found) == [("no_trace", _sid(KEY))]
    assert found[0].at == _utc(TODAY, 9, 5)
    assert "missed" not in found[0].line and "No recording or log" in found[0].line


def test_without_a_watch_a_log_may_come_the_evening_after(world):
    _run(world, dt.date(2026, 10, 12))
    assert _record(_open(world)) == []
    later = NOW + dt.timedelta(days=1)
    assert _record(_open(world, now=later)) == [("no_trace", _sid(KEY))]


@pytest.mark.parametrize(("unrecorded", "raised"), [(1, True), (2, False)])
def test_no_trace_says_something_only_where_the_sport_is_usually_recorded(db_session, unrecorded, raised):
    """Of the four runs planned before it, three recorded are enough and two are not."""
    plan = _planned()
    _plan(plan)
    before = [day for day in plan if day < KEY]
    for day in [*before[:-4], *before[-4:][unrecorded:]]:
        _run(db_session, day)
    assert _record(_open(db_session, now=NOW + dt.timedelta(days=1))) == ([("no_trace", _sid(KEY))] if raised else [])


def test_no_trace_waits_for_the_review_when_nothing_is_planned_before_it(world):
    _run(world, dt.date(2026, 10, 12))
    for day in (dt.date(2026, 10, 15), dt.date(2026, 10, 17)):
        _run(world, day)
    assert _record(_open(world, now=dt.datetime(2026, 10, 17, 18, 0, tzinfo=CPH))) == []


# ── a gap ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_three_planned_days_with_nothing_recorded_are_one_event_until_training_is(world):
    """Monday, Tuesday and Thursday: one gap, named by its first day, and no second event for Tuesday's key run. It is
    the same event on Sunday, with Saturday empty too, and gone once anything is recorded."""
    friday = dt.datetime(2026, 10, 17, 10, 0, tzinfo=CPH)
    assert _record(_open(world, now=friday)) == [("gap", "2026-10-12")]
    assert "3 planned days" in _open(world, now=friday)[0].line
    later = _open(world, now=friday + dt.timedelta(days=2), until=dt.date(2026, 10, 25))
    assert [k for k in _record(later) if k[0] == "gap"] == [], "nothing is planned after it"

    add_activity(world, _utc(dt.date(2026, 10, 16), 18), sport=SportType.BIKE, minutes=30)
    assert [k for k in _record(_open(world, now=friday)) if k[0] == "gap"] == []


def test_the_gap_stays_one_event_as_it_grows(world):
    _plan(_planned(dt.date(2026, 10, 19), dt.date(2026, 10, 25)))
    sunday = dt.datetime(2026, 10, 19, 10, 0, tzinfo=CPH)
    found = _open(world, now=sunday, until=dt.date(2026, 10, 25))
    assert _record(found) == [("gap", "2026-10-12")]
    assert "4 planned days" in found[0].line


@pytest.mark.parametrize(("item", "content"), [
    ("i_illness00001", {**MINIMAL["episode"], "episode_type": "illness", "onset": "2026-10-11", "rests_on": FACT,
                        "next_check_on": "2026-10-30"}),
    ("i_illness00002", {**MINIMAL["episode"], "episode_type": "illness", "onset": "about a week ago", "rests_on": FACT,
                        "next_check_on": "2026-10-30"}),
    ("i_injury000001", {**MINIMAL["episode"], "onset": "2026-10-11", "rests_on": FACT, "next_check_on": "2026-10-30"}),
    ("i_window000001", {**MINIMAL["fact"], "window": {"starts_on": "2026-10-10", "ends_on": "2026-10-20",
                                                      "sports_closed": ["run"]}}),
    ("i_closure00001", {**AWAY, "minutes": None, "sports_closed": ["run"]}),
    ("i_notime000001", {**AWAY, "minutes": 0, "sports_closed": []}),
    ("i_ended0000001", {**AWAY, "minutes": 0, "sports_closed": [], "status": "ended"}),
])
def test_an_illness_an_active_injury_a_closed_sport_and_days_without_time_explain_an_empty_day(world, item, content):
    seed_item(world, FACT, MINIMAL["fact"])
    seed_item(world, item, content)
    world.flush()
    _written(world, item, _utc(dt.date(2026, 10, 17), 8))
    saturday = dt.datetime(2026, 10, 17, 10, 0, tzinfo=CPH)
    assert _record(_open(world, now=saturday)) == []


def test_a_weekday_whose_usual_time_is_nothing_explains_no_empty_day(world):
    """It names no date, so a session planned on it was meant to be done; nor does a trip that says nothing."""
    seed_item(world, "i_usual0000001", {**WEEK_TIME, "day_minutes": dict.fromkeys(WEEK_TIME["day_minutes"], 0)})
    seed_item(world, "i_trip00000001", {**AWAY, "minutes": None, "sports_closed": []})
    assert _record(_open(world, now=dt.datetime(2026, 10, 17, 10, 0, tzinfo=CPH))) == [("gap", "2026-10-12")]


@pytest.mark.parametrize(("written", "raised"), [(KEY, False), (dt.date(2026, 10, 12), True)])
def test_an_injury_explains_an_empty_day_only_until_its_episode_was_last_written(world, written, raised):
    """Most overuse problems do not stop training (E-S341): a session still planned after the coach wrote of the
    injury is meant to be done."""
    seed_item(world, FACT, MINIMAL["fact"])
    seed_item(world, "i_injury000001", {**MINIMAL["episode"], "onset": "2026-10-12", "rests_on": FACT,
                                        "next_check_on": "2026-10-30"})
    world.flush()
    _written(world, "i_injury000001", _utc(written, 20))
    thursday = dt.datetime(2026, 10, 15, 10, 0, tzinfo=CPH)
    assert _record(_open(world, now=thursday)) == ([("no_trace", _sid(KEY))] if raised else [])


def test_the_days_after_an_illness_are_asked_about_and_the_ill_ones_are_not(world):
    """Ill from 12 to 22 October, then a key run with no trace; and three empty days after it, begun more than ten days
    before today, are one gap that holds no ill day."""
    _plan(_planned(dt.date(2026, 10, 19), dt.date(2026, 11, 1)))
    seed_item(world, FACT, MINIMAL["fact"])
    seed_item(world, "i_illness00001", {
        **MINIMAL["episode"], "episode_type": "illness", "status": "resolved", "onset": "2026-10-12",
        "closed_on": "2026-10-22", "rests_on": FACT})
    world.flush()
    _written(world, "i_illness00001", _utc(dt.date(2026, 10, 23), 8))
    until = dt.date(2026, 11, 1)

    ran = _run(world, dt.date(2026, 10, 24))
    _run(world, dt.date(2026, 10, 26))
    found = _open(world, now=dt.datetime(2026, 10, 29, 10, 0, tzinfo=CPH), until=until)
    assert _record(found) == [("no_trace", _sid(dt.date(2026, 10, 27)))]

    for row in world.query(type(ran)).filter(type(ran).started_at > _utc(dt.date(2026, 10, 12), 0)):
        world.delete(row)
    found = _open(world, now=dt.datetime(2026, 10, 29, 10, 0, tzinfo=CPH), until=until)
    assert _record(found) == [("gap", "2026-10-24")] and "3 planned days" in found[0].line


def test_a_gap_nobody_raises_any_more_still_names_its_key_sessions(world):
    """Twenty days in: the gap was told long ago, and a key session inside it is no second event."""
    _plan(_planned(dt.date(2026, 10, 19), dt.date(2026, 11, 8)))
    now = dt.datetime(2026, 11, 5, 10, 0, tzinfo=CPH)
    assert _record(_open(world, now=now, until=dt.date(2026, 11, 8))) == []


# ── what arrives late, and what is recorded short ─────────────────────────────────────────────────────────────
def test_a_recording_of_a_session_a_look_was_told_had_none_is_an_event(world):
    looked = _utc(TODAY, 9)
    _run(world, dt.date(2026, 10, 12), arrived=_utc(TODAY, 9, 30))
    _run(world, KEY, arrived=_utc(TODAY, 9, 30))
    assert _record(_open(world)) == [], "nobody was told that they had none"
    assert _record(_open(world, told=(Told("no_trace", _sid(KEY), looked),))) == [("late", _sid(KEY))]
    gap = Told("gap", "2026-10-12", looked)
    assert _record(_open(world, told=(gap,))) == [("late", _sid(dt.date(2026, 10, 12))), ("late", _sid(KEY))]


def test_a_key_session_recorded_short_is_an_event_until_it_is_judged(world):
    _run(world, dt.date(2026, 10, 12))
    _run(world, KEY, minutes=20)
    found = _open(world)
    assert _record(found) == [("short", _sid(KEY))]
    assert "key part" in found[0].line
    seed_item(world, "i_judged000001", {**MINIMAL["assessment"], "session": _sid(KEY)})
    world.flush()
    assert _record(_open(world)) == []


@pytest.mark.parametrize(("minutes", "easy"), [(44, False), (50, False), (20, True)])
def test_a_session_done_within_the_band_or_an_easy_one_cut_short_is_no_event(world, minutes, easy):
    """The blind spot the docstring names: 44 of 50 minutes read done, whatever its reps held."""
    _run(world, dt.date(2026, 10, 12), minutes=20 if easy else 50)
    _run(world, KEY, minutes=50 if easy else minutes)
    assert _record(_open(world)) == []


@pytest.mark.parametrize(("reps", "raised"), [
    ([REP_S] * 5, False), ([REP_S * 0.56] * 5, True), ([REP_S] * 3, True), ([REP_S * 0.9] * 5, False),
])
def test_short_easy_minutes_around_whole_reps_are_no_shortfall(world, reps, raised):
    """Five reps of five minutes, 35 of 80 planned minutes recorded: whole reps leave the easy minutes short, reps cut
    to about half their length or left out are what the session was for."""
    monday = dt.date(2026, 10, 19)
    now = dt.datetime(2026, 10, 21, 10, 0, tzinfo=CPH)
    anchor_candidate(world, sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=METRICS["ftp"], unit="W",
                     day=FIRST)
    tuesday, saturday = monday + dt.timedelta(days=1), dt.date(2026, 10, 24)
    easy = ("        - type: segment\n          intent: recovery\n          name: easy\n"
            "          prescription: {mode: time, time_minutes: 40}\n")
    structure = rep_structure_yaml([0.0] * 5) + easy
    seed_week(week_yaml(iso_week_of(monday), [
        endurance_session(sport="bike", day="tue", minutes=80, workout_type="threshold", sid=_sid(tuesday),
                          structure_yaml=structure),
        endurance_session(sport="run", day="sat", minutes=50, workout_type="easy", sid=_sid(saturday)),
    ]))
    analysis = rep_analysis([0.0] * len(reps))
    for bout, seconds in zip(analysis["sets"][0]["bouts"], reps, strict=True):
        bout["duration_sec"], bout["end_sec"] = seconds, bout["start_sec"] + seconds
    add_activity(world, _utc(tuesday, 7), sport=SportType.BIKE, minutes=35, planned_session_id=_sid(tuesday),
                 raw_fields={"ingested_at": _utc(tuesday, 9)}, interval_analysis=analysis)
    assert _record(_open(world, now=now, until=dt.date(2026, 10, 25))) == ([("short", _sid(tuesday))] if raised else [])


# ── tests, races and days a coach set ─────────────────────────────────────────────────────────────────────────
def test_a_test_done_names_the_threshold_traen_holds(db_session):
    plan = _planned()
    _plan(plan)
    for day in plan:
        if day <= KEY:
            _run(db_session, day)
    row = db_session.query(PlanSession).filter(PlanSession.id == _sid(KEY)).one()
    info = {**row.prescription["general_info"], "workout_type": "test"}
    row.prescription = {**row.prescription, "general_info": info}
    anchor_candidate(db_session, sport=AnchorSport.RUNNING, anchor_id=AnchorId.THRESHOLD_PACE, value=4.0, unit="m/s",
                     day=TODAY)
    found = _open(db_session)
    assert _kinds(found) == [("test", _sid(KEY))]
    assert "The threshold traen holds now: " in found[0].line and "2026-10-04" in found[0].line


def test_a_race_is_an_event_once_its_day_is_over_with_a_recording(world):
    _run(world, dt.date(2026, 10, 12))
    seed_item(world, "i_race00000001", {**MINIMAL["goal"], "on": KEY.isoformat()})
    world.flush()
    assert "race" not in [e.kind for e in _open(world)]
    add_activity(world, _utc(KEY, 10), minutes=95, raw_fields={"ingested_at": _utc(KEY, 13)})
    assert "race" not in [e.kind for e in _open(world, now=dt.datetime(2026, 10, 13, 20, 0, tzinfo=CPH))]
    assert ("race", "i_race00000001") in _kinds(_open(world))


def test_a_day_a_coach_set_is_an_event_until_the_item_is_written_again(db_session):
    s = db_session
    seed_item(s, FACT, MINIMAL["fact"])
    seed_item(s, "i_hypothesis01", {**MINIMAL["hypothesis"], "check_on": TODAY.isoformat()})
    seed_item(s, "i_episode00001", {**MINIMAL["episode"], "onset": "2026-10-05", "rests_on": FACT,
                                    "next_check_on": KEY.isoformat()})
    for ref in ("i_hypothesis01", "i_episode00001"):
        _written(s, ref, _utc(dt.date(2026, 10, 9), 12))
    assert _kinds(_open(s)) == [("due", "i_episode00001"), ("due", "i_hypothesis01")]
    _written(s, "i_episode00001", _utc(TODAY, 8))
    assert _kinds(_open(s)) == [("due", "i_hypothesis01")]


# ── what is no event ──────────────────────────────────────────────────────────────────────────────────────────
def test_no_night_and_no_run_of_nights_is_an_event(world):
    """HRV low and resting heart rate high for two weeks: read in the weekly review, never a look of its own."""
    _run(world, dt.date(2026, 10, 12))
    _run(world, KEY)
    for day in _days(dt.date(2026, 9, 21), TODAY):
        bad = day >= dt.date(2026, 10, 1)
        _night(world, day, 35 if bad else 70, WellnessMetric.OVERNIGHT_HRV)
        _night(world, day, 62 if bad else 46)
    assert _open(world) == []


def test_what_is_dealt_with_is_not_raised_again(world):
    """``still_open`` is asked with the moment traen could first tell: here a coach who read the week at 09:30."""
    _run(world, dt.date(2026, 10, 12))
    _run(world, KEY, minutes=20, arrived=_utc(TODAY, 9))
    read = _utc(TODAY, 9, 30)
    assert _record(_open(world, still_open=lambda _kind, _ref, _day, at: at > read)) == []
    before = read - dt.timedelta(hours=1)
    assert _record(_open(world, still_open=lambda _kind, _ref, _day, at: at > before)) != []
