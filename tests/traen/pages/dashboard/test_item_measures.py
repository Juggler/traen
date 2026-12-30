"""An item's measures as the screens print them (``traen.pages.dashboard.item_measures``): the stamp's value and,
for a threshold, today's, on one goal of the Plan. Made-up values only."""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select

from tests.traen.plan_items.examples import MINIMAL, ONGOING_GOAL
from tests.traen.plan_items.seed import seed_item
from traen.analytics.threshold_state.declare import declare_threshold_value
from traen.db.coach_models import new_write_id
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.session import session_scope
from traen.pages.dashboard.plan_page import build_plan_page

TODAY = dt.date(2026, 11, 25)
NOW = dt.datetime(2026, 11, 25, 9, 0, tzinfo=dt.UTC)
GOAL = "i_goalcss00001"


def _stamp(on: str) -> dict:
    return {"stamped_at": f"{on}T08:00:00+00:00", "athlete_today": on, "values": [{
        "ref": {"measure": "threshold", "anchor": "css"},
        "value": {"available": True, "measure": "threshold", "anchor": "css", "standing": "current",
                  "value": 1.0, "display_value": "1:22", "display_unit": "min/100m", "source_date": on},
    }, {
        "ref": {"measure": "longest_session", "sport": "bike"},
        "value": {"available": True, "measure": "longest_session", "sport": "bike", "starts_on": on, "ends_on": on,
                  "primary": "duration", "by_duration": {"day": on, "minutes": 125}},
    }]}


def seed_goal(session) -> None:
    """A goal with a threshold and another measure, stamped on 12 November."""
    seed_item(session, GOAL, {**MINIMAL["goal"], "measures": [
        {"measure": "threshold", "anchor": "css"}, {"measure": "longest_session", "sport": "bike"}]})
    session.execute(PlanItemRevision.__table__.update().where(PlanItemRevision.item_id == GOAL)
                    .values(measures=_stamp("2026-11-12")))


def _page(engine):
    with session_scope(engine) as s:
        return build_plan_page(s, as_of=TODAY, generated_at=NOW)


def _css(engine):
    return _page(engine).season.goals[0].measures[0]


def test_a_measure_reads_as_stamped_and_a_threshold_today_too(engine):
    with session_scope(engine) as s:
        seed_goal(s)
    css, longest = _page(engine).season.goals[0].measures
    assert (css.label, css.then, css.then_on, css.today) == ("CSS", "1:22 /100 m", dt.date(2026, 11, 12), None)
    assert (longest.label, longest.then, longest.today) == ("Longest session, bike", "2:05 h", None)


def test_a_threshold_reads_today_through_the_pipeline(engine):
    with session_scope(engine) as s:
        seed_goal(s)
        declare_threshold_value(s, sport="swim", anchor="css", value="1:21/100m", declared_date=TODAY, via="test")
    css = _css(engine)
    assert (css.then, css.today, css.today_on) == ("1:22 /100 m", "1:21 /100 m", TODAY)


def test_today_and_the_stamp_print_a_stale_threshold_by_one_rule(engine):
    """A threshold whose only test is old (stale): the stamp the write would store
    (``plan_measures.print_threshold``) and the page's today read it the same way on the same day,
    so the two columns agree."""
    from traen.analytics import plan_measures as printers
    from traen.schemas.plan_items import ThresholdMeasure

    old = TODAY - dt.timedelta(days=200)
    with session_scope(engine) as s:
        seed_goal(s)
        declare_threshold_value(s, sport="swim", anchor="css", value="1:30/100m", declared_date=old, via="test")
    with session_scope(engine) as s:
        printed = printers.print_threshold(s, ThresholdMeasure(measure="threshold", anchor="css"), on=TODAY)
        assert printed.standing == "stale" and printed.value is not None
        stamp = {"stamped_at": f"{TODAY}T08:00:00+00:00", "athlete_today": TODAY.isoformat(), "values": [
            {"ref": {"measure": "threshold", "anchor": "css"}, "value": printed.model_dump(mode="json")}]}
        s.execute(PlanItemRevision.__table__.update().where(PlanItemRevision.item_id == GOAL)
                  .values(measures=stamp))
    css = _css(engine)
    assert css.then == css.today == "1:30 /100 m"


def test_a_failed_threshold_read_leaves_today_empty_and_a_database_failure_surfaces(engine, monkeypatch):
    """As the Profile's (m003 ARCH-005): the page still answers, with no value today; a database
    failure is never swallowed."""
    from sqlalchemy.exc import OperationalError

    from traen.analytics.threshold_state import status
    from traen.pages.dashboard._text import THRESHOLDS_UNREADABLE

    with session_scope(engine) as s:
        seed_goal(s)

    def broken(*_, **__):
        raise RuntimeError("made-up pipeline failure")

    monkeypatch.setattr(status, "anchor_statuses", broken)
    page = _page(engine)
    css = page.season.goals[0].measures[0]
    assert (css.then, css.today) == ("1:22 /100 m", None)
    assert page.thresholds_note == THRESHOLDS_UNREADABLE

    def db_down(*_, **__):
        raise OperationalError("select 1", {}, Exception("made up"))

    monkeypatch.setattr(status, "anchor_statuses", db_down)
    with pytest.raises(OperationalError):
        _page(engine)


def test_hours_round_a_half_minute_up_as_the_client_does():
    """Python rounds a half to even; the screens' ``Math.round`` rounds it up: the server follows."""
    from traen.pages.dashboard.item_measures import _hours, hours_range

    assert _hours(2.5) == "0:03 h" and _hours(120) == "2 h" and _hours(125) == "2:05 h"
    assert hours_range(8, 9.5) == "8–9:30 h" and hours_range(7.999, 8) == "8 h"


def test_today_skips_an_anchor_with_no_value_to_show(monkeypatch):
    """No today's day without today's value."""
    from types import SimpleNamespace

    from traen.analytics.threshold_state import status
    from traen.pages.dashboard.item_measures import Thresholds

    def standings(*_, **__):
        def anchor(shown, unit):
            return SimpleNamespace(value=1.0, display_value=shown, display_unit=unit, source_date=TODAY)

        from traen.db.models import AnchorId

        return {AnchorId.CSS: SimpleNamespace(anchor=anchor("", "min/100m")),
                AnchorId.FTP: SimpleNamespace(anchor=anchor("268", "W"))}

    monkeypatch.setattr(status, "anchor_statuses", standings)
    thresholds = Thresholds(None, TODAY)
    assert thresholds.get("css") == (None, None)
    assert thresholds.get("ftp") == ("268 W", TODAY)


@pytest.mark.parametrize(("value", "shown"), [
    ({"available": True, "measure": "load_model", "day": "2026-11-25", "ctl": 54.2, "atl": 60.4, "tsb": -6.2},
     "fitness 54, fatigue 60, form -6"),
    ({"available": True, "measure": "done_of_planned", "by_sport": {
        "run": {"planned_minutes": 240, "done_minutes": 185}, "bike": {"planned_minutes": 270, "done_minutes": None}}},
     "planned 8:30 h, done 3:05 h"),
    ({"available": True, "measure": "week_volume", "total": {"minutes": 370, "sessions": 6}}, "6:10 h"),
    ({"available": True, "measure": "session_rpe", "entries": [{"day": "2026-11-20", "rpe": 6}]}, "RPE 6"),
    ({"available": True, "measure": "efficiency_factor", "week_ef_median": 1.4234}, "1.42"),
    ({"available": True, "measure": "threshold", "display_value": "4:18", "display_unit": "min/km"}, "4:18 /km"),
    ({"available": True, "measure": "longest_session", "primary": "duration", "by_duration": {"minutes": 120}}, "2 h"),
    ({"available": True, "measure": "checkin_answers", "answers": []}, None),
    # A zero is a value; a model output rounds to "0", never "-0".
    ({"available": True, "measure": "week_volume", "total": {"minutes": 0, "sessions": 0}}, "0 h"),
    ({"available": True, "measure": "done_of_planned", "by_sport": {"run": {"planned_minutes": None,
                                                                            "done_minutes": None}}},
     "planned 0 h, done 0 h"),
    ({"available": True, "measure": "load_model", "day": "2026-11-25", "ctl": 0.4, "atl": 0.5, "tsb": -0.4},
     "fitness 0, fatigue 1, form 0"),
])
def test_a_stamped_value_prints_where_it_is_one_plain_figure(value, shown):
    from traen.pages.dashboard.item_measures import value_text

    assert value_text(value) == shown


def test_a_w_per_kg_reads_as_the_profile_prints_it():
    """F-11: one wording for a W/kg, two decimals, on the Plan page and the Profile
    (``test_profile.py::test_the_ftp_ratio_is_over_the_measured_week_to_the_test_when_there_is_one``)."""
    from traen.pages.dashboard.item_measures import value_text

    assert value_text({"available": True, "measure": "w_per_kg", "w_per_kg": 4.07}) == "4.07 W/kg"
    assert value_text({"available": True, "measure": "w_per_kg", "w_per_kg": 3.8}) == "3.80 W/kg"


# ── an ongoing goal: where it began, and what has happened since ─────────────

PULL_UP = {"measure": "exercise_best", "exercise": "pull_up"}
WEEKLY = ONGOING_GOAL["measures"][0]


def _weeks(on: str, days: list[int]) -> dict:
    """A stamp of three training days a week, ``days`` in the whole weeks up to the one before ``on``."""
    day = dt.date.fromisoformat(on)
    first = day - dt.timedelta(days=day.weekday() + 7 * len(days))
    whole = []
    for n, count in enumerate(days):
        year, week, _ = (first + dt.timedelta(weeks=n)).isocalendar()
        whole.append({"iso_week": f"{year}-W{week:02d}", "days": count, "sessions": count, "minutes": 40 * count,
                      "reads": "kept" if count >= 3 else "short"})
    ref = {**WEEKLY, "per": "day", "weeks": 8}
    return {"athlete_today": on, "values": [
        {"ref": ref, "value": {**ref, "available": True, "whole": whole, "store_read": True}}]}


def _bests(on: str, sets: list[tuple[str, int]]) -> dict:
    sessions = [{"day": day, "bests": [{"form": "body_weight", "side": "both", "reps": reps}]} for day, reps in sets]
    starts_on = (dt.date.fromisoformat(on) - dt.timedelta(days=83)).isoformat()
    return {"athlete_today": on, "values": [
        {"ref": PULL_UP, "value": {**PULL_UP, "available": True, "sessions": sessions, "starts_on": starts_on,
                                   "ends_on": on}}]}


CSS = {"measure": "threshold", "anchor": "css"}
EFFORT = {"measure": "best_effort", "sport": "run", "effort": "5km"}


def _css_stamp(on: str, value: str, source: str) -> dict:
    return {"athlete_today": on, "values": [{"ref": CSS, "value": {
        **CSS, "available": True, "display_value": value, "display_unit": "/100 m", "source_date": source}}]}


def _five_km(on: str, best: str, day: str) -> dict:
    starts_on = (dt.date.fromisoformat(on) - dt.timedelta(days=83)).isoformat()
    return {"athlete_today": on, "values": [{"ref": EFFORT, "value": {
        **EFFORT, "available": True, "best": best, "activity_day": day, "starts_on": starts_on, "ends_on": on}}]}


def _seed_ongoing(session, measure: dict, stamps: list[dict]) -> None:
    """An ongoing goal written once for each of ``stamps``, oldest first."""
    content = {**ONGOING_GOAL, "measures": [measure]}
    seed_item(session, GOAL, content, revision=len(stamps))
    stored = session.get(PlanItem, (session.scalars(select(PlanItem.athlete_id)).one(), GOAL)).content
    for revision, stamp in enumerate(stamps, start=1):
        if revision < len(stamps):
            session.add(PlanItemRevision(item_id=GOAL, revision=revision, content=stored, author="mcp",
                                         reason="made up", write_id=new_write_id(), ts=NOW))
            session.flush()
        session.execute(PlanItemRevision.__table__.update().where(
            PlanItemRevision.item_id == GOAL, PlanItemRevision.revision == revision).values(measures=stamp))


@pytest.mark.parametrize(("measure", "stamps", "label", "said"), [
    (WEEKLY, [_weeks("2026-10-07", [1, 3, 2, 3])], "Weeks trained, at least 3 days", (None, "2 of 4 weeks")),
    # Four of the later stamp's weeks were over before the goal began, so they count for nothing since.
    (WEEKLY, [_weeks("2026-10-07", [1, 3, 2, 3]), _weeks("2026-11-18", [1, 3, 2, 3, 0, 3, 3, 1, 3, 3])],
     "Weeks trained, at least 3 days", ("2 of 4 weeks", "4 of 5 weeks since")),
    # Set eleven weeks ago, and the stamp holds the last four.
    (WEEKLY, [_weeks("2026-09-02", [3]), _weeks("2026-11-18", [1, 3, 3, 3])],
     "Weeks trained, at least 3 days", ("1 of 1 week", "3 of the latest 4 weeks")),
    (WEEKLY, [_weeks("2026-10-07", [3]), _weeks("2026-10-09", [3])], "Weeks trained, at least 3 days",
     ("1 of 1 week", "no full week since")),
    (PULL_UP, [_bests("2026-10-07", [("2026-10-05", 4)]), _bests("2026-11-18", [("2026-10-05", 4), ("2026-11-16", 6)])],
     "Best logged set, pull up", ("4 reps", "6 reps since")),
    (PULL_UP, [_bests("2026-10-07", [("2026-10-05", 4)]), _bests("2026-11-18", [("2026-10-05", 4)])],
     "Best logged set, pull up", ("4 reps", "nothing new since")),
    # Set on the goal's own day: the first stamp held no set of it, so it came after; one it did hold did not.
    (PULL_UP, [_bests("2026-10-07", [("2026-10-05", 4)]), _bests("2026-11-18", [("2026-10-05", 4), ("2026-10-07", 5)])],
     "Best logged set, pull up", ("4 reps", "5 reps since")),
    (PULL_UP, [_bests("2026-10-07", [("2026-10-07", 4)]), _bests("2026-11-18", [("2026-10-07", 4)])],
     "Best logged set, pull up", ("4 reps", "nothing new since")),
    # The window begins after the goal did: what lies between is not in the value.
    (PULL_UP, [_bests("2026-08-01", [("2026-07-30", 4)]), _bests("2026-11-18", [("2026-11-16", 6)])],
     "Best logged set, pull up", ("4 reps", "6 reps in the latest 84 days")),
    # Set with nothing logged: the first value there was is the beginning, and never progress too.
    (PULL_UP, [{"athlete_today": "2026-10-01", "values": [{"ref": PULL_UP, "value": {**PULL_UP, "available": False}}]},
               _bests("2026-10-12", [("2026-10-10", 4)]), _bests("2026-11-18", [("2026-10-10", 4)])],
     "Best logged set, pull up", ("4 reps", "nothing new since")),
    (CSS, [_css_stamp("2026-10-07", "1:26", "2026-09-20"), _css_stamp("2026-11-18", "1:26", "2026-09-20")],
     "CSS", ("1:26 /100 m", "nothing new since")),
    (CSS, [_css_stamp("2026-10-07", "1:26", "2026-09-20"), _css_stamp("2026-11-18", "1:22", "2026-11-10")],
     "CSS", ("1:26 /100 m", "1:22 /100 m since")),
    # Newer runs may exist: the best alone is known, and none of them beat it.
    (EFFORT, [_five_km("2026-10-07", "21:10", "2026-10-03"), _five_km("2026-11-18", "21:10", "2026-10-03")],
     "Best effort, run 5km", ("21:10", "none better since")),
])
def test_an_ongoing_goals_measure_says_where_it_began_and_only_what_came_after(engine, measure, stamps, label, said):
    with session_scope(engine) as s:
        _seed_ongoing(s, measure, stamps)
    (shown,) = _page(engine).season.goals[0].measures
    assert (shown.label, (shown.began, shown.then)) == (label, said)
    assert (shown.began_on is None) == (shown.began is None)


def test_todays_threshold_is_left_out_where_it_is_older_than_the_goal(engine):
    """Today's value rests on the evidence the goal began with, so "today" would read as a change that nobody tested."""
    stamps = [_css_stamp("2026-10-07", "1:26", "2026-09-20"), _css_stamp("2026-11-18", "1:26", "2026-09-20")]
    with session_scope(engine) as s:
        _seed_ongoing(s, CSS, stamps)
        declare_threshold_value(s, sport="swim", anchor="css", value="1:26/100m", declared_date=dt.date(2026, 9, 20),
                                via="test")
    (shown,) = _page(engine).season.goals[0].measures
    assert (shown.began, shown.then, shown.today) == ("1:26 /100 m", "nothing new since", None)
    with session_scope(engine) as s:
        declare_threshold_value(s, sport="swim", anchor="css", value="1:21/100m", declared_date=dt.date(2026, 11, 20),
                                via="test")
    (shown,) = _page(engine).season.goals[0].measures
    assert (shown.then, shown.today) == ("nothing new since", "1:21 /100 m")
