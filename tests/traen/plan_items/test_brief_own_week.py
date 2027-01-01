"""The athlete's own week in the brief (``brief.their_week``): how each entry reads, what a silence reads as, and what
is left out, cut or counted. Their limits, which follow it, are ``test_brief_own_profile``'s, and its size on the
fullest day is ``test_brief``'s. Invented content only."""

from __future__ import annotations

import datetime as dt

from tests.traen.plan_items.examples import FIXED_SESSION, MINIMAL, WEEK_TIME
from tests.traen.plan_items.seed import seed_item
from traen.analytics import plan_measures as pm
from traen.coach.items.brief import LINE_MAX, OWN_WEEK_CHARS, OWN_WEEK_HEADING, build_brief
from traen.db.session import session_scope

#: A Wednesday; its week begins on Monday 23 November.
TODAY = dt.date(2026, 11, 25)
STRETCH = {"kind": "schedule", "status": "standing", "schedule_type": "dates"}


def _sections(engine, *entries: dict) -> dict[str, list[str]]:
    """The brief's sections as lines, by heading, with ``entries`` stored, the first ``i_entry0000001``."""
    with session_scope(engine) as s:
        for n, entry in enumerate(entries, start=1):
            seed_item(s, f"i_entry{n:07d}", entry)
        text = build_brief(s, today=TODAY, measure_reader=pm.print_measure, dose_reader=lambda *_, **__: [],
                           block_reader=lambda *_, **__: [], key_reader=lambda *_, **__: []).text
    heads = [part.split(" ==\n", 1) for part in text.split("\n\n== ")[1:]]
    return {head: body.splitlines() for head, body in heads}


def _week(engine, *entries: dict) -> list[str]:
    return _of_the_week(_sections(engine, *entries))


def _of_the_week(sections: dict[str, list[str]]) -> list[str]:
    """The week's own lines: what follows them is the athlete's limits, none stated here."""
    *week, limits = sections[OWN_WEEK_HEADING]
    assert limits == "not stated: limits"
    return week


def test_each_entry_reads_as_one_line_the_usual_week_first(engine):
    assert _week(
        engine,
        {**STRETCH, "title": "Lake warm\nenough", "when": "some time in May", "minutes": "usual"},
        {**STRETCH, "title": "Moving house", "starts_on": "2027-01-11", "ends_on": "2027-01-13", "minutes": 0},
        {**STRETCH, "title": "Cabin week", "starts_on": "2026-11-28", "ends_on": "2026-12-06", "minutes": 45,
         "sports_closed": ["bike", "swim"], "note": "A rowing machine\nin the cellar."},
        FIXED_SESSION,
        {**FIXED_SESSION, "title": "Climbing evening", "weekday": "mon", "sport": "strength", "coached": False},
        WEEK_TIME,
        {**STRETCH, "title": "Pool works", "starts_on": "2026-11-24", "sports_closed": ["swim"]},
        {**STRETCH, "title": "Course", "starts_on": "2027-02-08", "ends_on": "2027-02-09"},
    ) == [
        "i_entry0000006 each day: Mon 45 min, Tue 60 min, Wed 45 min, Thu not stated, Fri no time, Sat 150 min, "
        "Sun not stated",
        "i_entry0000005 every Mon: Climbing evening · strength 75 min",
        "i_entry0000004 every Tue: Rowing club · other 75 min, coached",
        "i_entry0000007 2026-11-24 to open: Pool works · closed: swim",
        "i_entry0000003 2026-11-28 to 2026-12-06: Cabin week · closed: bike, swim · 45 min a day · A rowing machine in "
        "the cellar.",
        "i_entry0000002 2027-01-11 to 2027-01-13: Moving house · no time",
        "i_entry0000008 2027-02-08 to 2027-02-09: Course · time not stated",
        "i_entry0000001 no day set, some time in May: Lake warm enough · time as usual",
    ]


def test_a_time_each_day_nobody_stated_is_said_not_left_out(engine):
    """A coach that reads nothing of it would plan as if there were no limit, or never ask."""
    assert _week(engine) == ["each day: not stated"]


def test_without_a_time_each_day_the_other_entries_follow_that_it_is_not_stated(engine):
    assert _week(engine, FIXED_SESSION) == [
        "each day: not stated", "i_entry0000001 every Tue: Rowing club · other 75 min, coached"]


def test_a_stretch_reads_until_its_week_is_past_and_is_history_after_it(engine):
    """This week's Monday is the line, as for a fact's window: a review of the week still needs the trip it held."""
    sections = _sections(
        engine,
        {**STRETCH, "title": "Up to Monday", "starts_on": "2026-11-20", "ends_on": "2026-11-23", "minutes": 30},
        {**STRETCH, "title": "Up to Sunday", "starts_on": "2026-11-20", "ends_on": "2026-11-22", "minutes": 30},
        {**STRETCH, "title": "Called off", "starts_on": "2026-11-28", "status": "ended"},
        MINIMAL["note"],
    )
    assert [line.split(" · ")[0] for line in _of_the_week(sections)] == [
        "each day: not stated", "i_entry0000001 2026-11-20 to 2026-11-23: Up to Monday"]
    assert sections["index"] == ["i_entry0000004 note open · Shoes",
                                 "history: 1 past stretch of the athlete's days (plan_items, open or kind)"]


def test_a_note_is_cut_only_where_the_stretch_lies_past_next_week(engine):
    note = "made-up words " * 20
    near, far = _week(
        engine,
        {**STRETCH, "title": "Next Sunday", "starts_on": "2026-12-06", "minutes": 30, "note": note},
        {**STRETCH, "title": "The Monday after", "starts_on": "2026-12-07", "minutes": 30, "note": note},
    )[1:]
    assert near.endswith(note.strip()) and len(near) > LINE_MAX
    assert far.endswith("…") and len(far) == LINE_MAX


def test_the_lines_end_at_their_mark_the_nearest_first_and_the_index_lists_the_rest(engine):
    entries = [{**STRETCH, "title": f"Trip {n}", "starts_on": f"2027-0{n}-01", "ends_on": f"2027-0{n}-03",
                "minutes": 30, "note": "made-up words " * 20} for n in range(1, 10)]
    sections = _sections(engine, *entries)
    _, *shown, more = _of_the_week(sections)
    assert sum(len(line) + 1 for line in shown) <= OWN_WEEK_CHARS
    assert [line.split(": ")[1].split(" · ")[0] for line in shown] == [f"Trip {n}" for n in range(1, len(shown) + 1)]
    assert more == f"{9 - len(shown)} more: plan_items, kind schedule" and len(shown) < 9
    assert [line.split(" · ")[-1] for line in sections["index"]] == [f"Trip {n}" for n in range(len(shown) + 1, 10)]


def test_what_the_brief_says_never_adds_the_days_up(engine):
    days = dict(zip(("mon", "tue", "wed", "thu", "fri", "sat", "sun"), range(61, 68), strict=True))
    lines = _week(engine, {**WEEK_TIME, "day_minutes": days})
    assert lines == ["i_entry0000001 each day: Mon 61 min, Tue 62 min, Wed 63 min, Thu 64 min, Fri 65 min, Sat 66 min, "
                     "Sun 67 min"]
