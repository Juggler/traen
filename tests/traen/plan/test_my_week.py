"""How much a day holds, what a planned day runs into, and which sports are closed (``traen.plan.my_week``). Pure, over
made-up entries. The rules are conventions (E-S342); that a day's time is a limit and never a target is E-S343's."""

from __future__ import annotations

import datetime as dt
from itertools import permutations
from typing import get_args

import pytest

from traen.plan import my_week
from traen.plan.commitments import CommitmentOccurrence
from traen.plan.dates import WEEKDAY_CODES
from traen.plan.my_week import OwnWeek, Planned
from traen.schemas.own_week import DayOutside, FixedNotPlanned
from traen.schemas.plan_items import ScheduleFormat, Weekday, parse_item

#: Monday 5 to Sunday 11 April 2027.
MONDAY = dt.date(2027, 4, 5)
TUESDAY = MONDAY + dt.timedelta(days=1)


def _entry(schedule_type: str, **fields) -> ScheduleFormat:
    return parse_item({"kind": "schedule", "status": "standing", "schedule_type": schedule_type, **fields})


USUAL = _entry("time", day_minutes={"mon": 60, "tue": 90, "wed": 60, "fri": 0, "sat": 150, "sun": 45})
CLUB = _entry("fixed", title="Rowing club", weekday="tue", sport="other", minutes=75, coached=True)


def _dates(first: str, last: str | None = None, **fields) -> ScheduleFormat:
    return _entry("dates", title=fields.pop("title", "Cabin week"), starts_on=first, ends_on=last, **fields)


def _on(*entries: ScheduleFormat) -> list[int | None]:
    times = [my_week.time_on(entries, MONDAY + dt.timedelta(days=n)) for n in range(7)]
    return [None if time is None else time.minutes for time in times]


# ── how much a day holds ──


def test_the_weekdays_are_the_ones_a_session_is_stored_on():
    assert get_args(Weekday) == WEEKDAY_CODES


def test_a_day_nobody_stated_has_no_time_which_is_neither_nothing_nor_its_neighbours():
    """Thursday is left out and Friday is 0: one is unknown, the other a day with no time."""
    assert _on(USUAL) == [60, 90, 60, None, 0, 150, 45]
    assert _on() == [None] * 7


def test_a_stretch_of_days_that_says_its_time_stands_over_the_usual_week():
    assert _on(USUAL, _dates("2027-04-07", "2027-04-09", minutes=20)) == [60, 90, 20, 20, 20, 150, 45]
    assert _on(USUAL, _dates("2027-04-10", minutes=0)) == [60, 90, 60, None, 0, 0, 0]  # no last day: it runs on


def test_a_closed_sport_takes_no_time_from_the_day():
    """A closed pool closes the pool, not the hours."""
    closed = _dates("2027-04-05", "2027-04-11", sports_closed=["swim"])
    assert _on(USUAL, closed) == _on(USUAL)
    assert my_week.closed_on([USUAL, closed], MONDAY + dt.timedelta(days=5), MONDAY + dt.timedelta(days=30)) == {
        dt.date(2027, 4, 10): {"swim"}, dt.date(2027, 4, 11): {"swim"}}


def test_a_trip_that_says_nothing_of_its_time_leaves_it_unknown():
    """The usual week's would be another day's number (E-S26), unless the athlete says it holds; a longer stretch that
    says its own time still does."""
    trip = _dates("2027-04-06", "2027-04-07")
    assert _on(USUAL, trip) == [60, None, None, None, 0, 150, 45]
    assert _on(USUAL, trip.model_copy(update={"minutes": "usual"})) == _on(USUAL)
    assert _on(USUAL, trip, _dates("2027-04-01", "2027-04-18", minutes=30)) == [30] * 7
    assert _on(USUAL, trip, _dates("2027-04-01", "2027-04-18", sports_closed=["bike"])) == _on(USUAL, trip)


def test_of_two_stretches_over_a_day_the_shorter_says_whatever_their_order():
    """A long weekend inside a holiday is what the athlete said of those days; two of one length give the lesser."""
    holiday, weekend = _dates("2027-04-01", "2027-04-18", minutes=30), _dates("2027-04-10", "2027-04-11", minutes=240)
    twin = _dates("2027-04-10", "2027-04-11", minutes=200)
    for entries in permutations([USUAL, holiday, weekend]):
        assert _on(*entries) == [30] * 5 + [240] * 2
    for entries in permutations([holiday, weekend, twin]):
        assert _on(*entries)[5:] == [200, 200]
    as_usual = weekend.model_copy(update={"minutes": "usual"})
    for entries in permutations([USUAL, holiday, as_usual]):
        assert _on(*entries) == [30] * 5 + [150, 45]


def test_a_stretch_with_no_day_set_covers_no_day():
    loose = _entry("dates", title="Moving house", when="some time in May", minutes=0, sports_closed=["bike"])
    assert not my_week.covers(loose, MONDAY)
    assert _on(USUAL, loose) == _on(USUAL)
    assert my_week.closed_on([loose], MONDAY, MONDAY) == {}
    assert my_week.without_time([loose], MONDAY, MONDAY) == set()


def test_only_a_stretch_of_days_leaves_a_date_without_time():
    """Friday's usual 0 names no date, so it explains no empty day; and a shorter stretch with time stands over one
    with none."""
    away = _dates("2027-04-07", "2027-04-09", minutes=0)
    hour = _dates("2027-04-08", "2027-04-08", minutes=60)
    sunday = MONDAY + dt.timedelta(days=6)
    assert my_week.without_time([USUAL], MONDAY, sunday) == set()
    assert my_week.without_time([USUAL, away, hour], MONDAY, sunday) == {dt.date(2027, 4, 7), dt.date(2027, 4, 9)}


# ── what a planned day runs into ──


def _outside(entries, sessions, *, commitments=(), closed=None, today: dt.date = MONDAY) -> list[DayOutside]:
    planned = [Planned(*session) for session in sessions]
    return my_week.days_outside(OwnWeek(entries, closed or {}), planned, commitments, today=today)


def _over(planned: float, time: int | None) -> int | None:
    """What a Monday holding ``planned`` minutes counts, where that is over its ``time``."""
    found = _outside([] if time is None else [_entry("time", day_minutes={"mon": time})], [(MONDAY, "run", planned)])
    return found[0].counted_min if found else None


@pytest.mark.parametrize("planned, time, counted", [
    (60, 60, None), (64.4, 60, None), (65, 60, 65), (90.0, 60, 90), (90, None, None), (20, 0, 20), (0, 0, None),
])
def test_a_day_is_over_its_time_from_five_minutes(planned, time, counted):
    assert _over(planned, time) == counted


def _commute(*, inside: bool) -> CommitmentOccurrence:
    return CommitmentOccurrence(label="Ride to the office", sport="bike", day=MONDAY, ordinal=1, load_basis="device",
                                duration_minutes=40, consumes_availability=inside)


def test_every_session_counts_and_a_commitment_only_inside_the_athletes_time():
    """Strength and rehab are sessions like any other. A ride to work counts where the athlete said it does."""
    sessions = [(MONDAY, "run", 50.0), (MONDAY, "strength", 30.0), (TUESDAY, "run", 45.0)]
    assert _outside([USUAL], sessions, commitments=[_commute(inside=False)]) == [
        DayOutside(date=MONDAY, counted_min=80, time_min=60)]
    assert _outside([USUAL], sessions, commitments=[_commute(inside=True)]) == [
        DayOutside(date=MONDAY, counted_min=120, time_min=60)]
    assert _outside([USUAL], sessions[:1], commitments=[_commute(inside=False)]) == []


def test_a_session_of_unknown_length_says_a_day_is_over_only_when_the_rest_is():
    assert _outside([USUAL], [(MONDAY, "swim", 0.0), (MONDAY, "run", 45.0)]) == []
    assert _outside([USUAL], [(MONDAY, "swim", 0.0), (MONDAY, "run", 70.0)]) == [
        DayOutside(date=MONDAY, counted_min=70, time_min=60)]


def test_a_club_night_the_plan_does_not_hold_yet_counts_and_is_named():
    run = (TUESDAY, "run", 60.0)
    assert _outside([USUAL, CLUB], [run]) == [DayOutside(
        date=TUESDAY, counted_min=135, time_min=90, not_planned=[FixedNotPlanned(title="Rowing club", minutes=75)])]
    assert _outside([USUAL, CLUB], [run, (TUESDAY, "other", 75.0)]) == [
        DayOutside(date=TUESDAY, counted_min=135, time_min=90)], "planned, it counts once"
    assert _outside([USUAL, CLUB], [run], closed={TUESDAY: ["other"]}) == [], "its hall is closed"
    assert _outside([USUAL, CLUB], [(MONDAY, "run", 60.0)]) == [], "a Tuesday's club is no Monday's"
    assert _outside([_entry("time", day_minutes={"tue": 45}), CLUB], []) == [], "a day with nothing planned"


def test_a_club_night_belongs_to_the_usual_week():
    """Away, the athlete is not at the club: a stretch that says its own time, or none, takes the club night with it."""
    run = (TUESDAY, "run", 40.0)
    for away in (_dates("2027-04-05", "2027-04-11", minutes=45), _dates("2027-04-05", "2027-04-11")):
        assert _outside([USUAL, CLUB, away], [run]) == []
    home = _dates("2027-04-05", "2027-04-11", minutes="usual")
    assert [day.counted_min for day in _outside([USUAL, CLUB, home], [run])] == [115]


def test_a_stretch_of_days_is_named_where_the_time_is_its_own():
    assert _outside([USUAL, _dates("2027-04-05", "2027-04-11", minutes=30)], [(MONDAY, "run", 60.0)]) == [
        DayOutside(date=MONDAY, counted_min=60, time_min=30, stretch="Cabin week")]


def test_a_session_of_a_closed_sport_is_said_whatever_the_days_time():
    closed = {MONDAY: ["bike", "swim"]}
    assert _outside([], [(MONDAY, "swim", 45.0), (MONDAY, "run", 30.0), (TUESDAY, "swim", 45.0)], closed=closed) == [
        DayOutside(date=MONDAY, closed=["swim"])]
    assert _outside([USUAL], [(MONDAY, "swim", 75.0)], closed=closed) == [
        DayOutside(date=MONDAY, counted_min=75, time_min=60, closed=["swim"])]


def test_a_closed_gym_does_not_stop_rehab():
    """Rehab is done at home (E-S207). Its time counts, and a class of its sport the plan holds as rehab counts once."""
    shut, rehab = {MONDAY: ["strength"]}, (MONDAY, "strength", 15.0, True)
    assert _outside([USUAL], [rehab], closed=shut) == []
    assert _outside([USUAL], [rehab, (MONDAY, "strength", 30.0)], closed=shut) == [
        DayOutside(date=MONDAY, closed=["strength"])]
    assert _outside([USUAL], [rehab, (MONDAY, "run", 50.0)], closed=shut) == [
        DayOutside(date=MONDAY, counted_min=65, time_min=60)]
    physio = _entry("fixed", title="Physio class", weekday="mon", sport="strength", minutes=50)
    assert _outside([USUAL, physio], [(MONDAY, "strength", 50.0, True)]) == []


def test_a_day_before_today_says_nothing():
    """The time per day carries no date, so a change of it today would otherwise judge last week."""
    over = [(MONDAY, "run", 90.0), (TUESDAY, "run", 120.0)]
    assert [day.date for day in _outside([USUAL], over)] == [MONDAY, TUESDAY]
    assert [day.date for day in _outside([USUAL], over, closed={MONDAY: ["run"]}, today=TUESDAY)] == [TUESDAY]


# ── in words ──


def test_the_entries_stand_in_the_order_the_athlete_reads_them():
    gym = _entry("fixed", title="Gym", weekday="mon", sport="strength", minutes=60)
    loose = _entry("dates", title="Moving house", when="some time in May")
    spring, autumn = _dates("2027-04-05"), _dates("2027-10-01")
    assert sorted([loose, autumn, CLUB, spring, gym, USUAL], key=my_week.in_order) == [
        USUAL, gym, CLUB, spring, autumn, loose]


@pytest.mark.parametrize("day_minutes, text", [
    (dict.fromkeys(WEEKDAY_CODES, 60), "Mon to Sun 1 h"),
    ({"mon": 50, "tue": 50, "wed": 50, "thu": 50, "fri": 50, "sat": 240, "sun": 240},
     "Mon to Fri 50 min, Sat and Sun 4 h"),
    (USUAL.day_minutes, "Mon 1 h, Tue 1:30 h, Wed 1 h, Fri 0 min, Sat 2:30 h, Sun 45 min"),
    ({"mon": None, "tue": None, "wed": 65}, "Mon and Tue not set, Wed 1:05 h"),
    ({"mon": 60, "wed": 60}, "Mon 1 h, Wed 1 h"),  # Tuesday is not stated, so the two are no run
    ({}, ""),
])
def test_a_weeks_time_in_words(day_minutes, text):
    assert my_week.week_text(day_minutes) == text
