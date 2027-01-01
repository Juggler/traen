"""What the screens show of a recorded illness (WORKLOG D221, design D2): the Overnight panel's one
dated line, the bands behind the body charts, Stats' Illness card and the Profile's end day. The
screens only read: every illness here is seeded as the athlete's Claude would store it (an episode of
type illness), and the counting is ``traen.plan.items_read``'s rule
(``tests/traen/plan_items/test_illness_days.py``). A role that cannot read the plan store shows no
illness and fails nothing. Made-up content only; the clocks are pinned.
"""
from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen.pages.dashboard import stats_seed
from tests.traen.pages.dashboard.stats_seed import add_wellness, option, snapshot
from tests.traen.pages.dashboard.test_readiness import AS_OF, _read, _seed_flat
from tests.traen.plan_items.seed import seed_item
from traen.db.models import WellnessMetric
from traen.db.session import open_session
from traen.pages import dashboard
from traen.pages.dashboard._text import day_span
from traen.pages.dashboard.illness import NO_ILLNESS
from traen.pages.dashboard.profile import build_profile_payload
from traen.plan import items_read

FACT = "i_illfact00001"


def _illness(onset: dt.date | str, closed_on: dt.date | str | None = None, *, status: str | None = None,
             site: str = "nose and throat", episode_type: str = "illness") -> dict:
    """An illness episode as the store holds it: open (active) without ``closed_on``, else resolved."""
    content = {
        "kind": "episode", "episode_type": episode_type, "site": site,
        "status": status or ("active" if closed_on is None else "resolved"),
        "onset": onset.isoformat() if isinstance(onset, dt.date) else onset, "next_check_on": "not stated",
        "rests_on": FACT, "current_state": "not stated",
    }
    if closed_on is not None:
        content["closed_on"] = closed_on.isoformat() if isinstance(closed_on, dt.date) else closed_on
    return content


def _store(**items: dict) -> None:
    with open_session() as s:
        for item_id, content in items.items():
            seed_item(s, item_id, content)


def _fenced(monkeypatch) -> None:
    """The connection's role cannot read the plan store, as the read-only role cannot
    (``items_read.items_readable``): each reader of the screens asks it, Stats once for its snapshot."""
    monkeypatch.setattr(items_read, "items_readable", lambda session: False)
    monkeypatch.setattr(dashboard, "items_readable", lambda session: False)


def _back(n: int, today: dt.date = AS_OF) -> dt.date:
    return today - dt.timedelta(days=n)


# ── Today, Overnight ─────────────────────────────────────────────────────────


def test_an_open_illness_is_one_line_from_its_first_day():
    _seed_flat()
    _store(i_illopen00001=_illness(_back(1)))
    view = _read()
    assert view.illness == "Ill since Wed 17 Jun"
    # A line of what was recorded: no mark on any figure, and the panel's own words are untouched.
    assert all(set(m.model_dump(exclude_defaults=True)) <= {"key", "label", "value", "as_of"} for m in view.metrics)
    assert "Ill" not in view.summary


def test_a_closed_illness_stays_while_its_last_night_is_in_the_7_day_readings():
    """Ill 8 to 11 June: its last night sits in the 7-day readings that end on the day read through
    17 June, and leaves them on the 18th."""
    _seed_flat(nights=90)
    _store(i_illshut00001=_illness(dt.date(2026, 6, 8), dt.date(2026, 6, 11)))
    for as_of in (dt.date(2026, 6, 12), dt.date(2026, 6, 17)):
        assert _read(as_of).illness == "Ill 8–11 Jun", as_of
    assert _read(dt.date(2026, 6, 18)).illness is None


def test_a_closed_illness_is_held_to_the_day_read_when_the_night_lags():
    """No night of the 17th or 18th synced yet: the panel reads the 16th, whose 7-day readings still
    hold the 10th."""
    _seed_flat(nights=90, end=_back(2))
    _store(i_illshut00002=_illness(_back(10), _back(8)))
    view = _read()
    assert view.read_day == _back(2)
    assert view.illness == "Ill 8–10 Jun"


def test_an_illness_closed_over_a_week_ago_has_no_line():
    _seed_flat(nights=90)
    _store(i_illshut00003=_illness(_back(20), _back(9)))
    assert _read().illness is None


def test_a_one_day_illness_reads_its_day_and_the_newest_of_two_speaks():
    _seed_flat(nights=90)
    _store(i_illshut00004=_illness(_back(3), _back(3)), i_illshut00005=_illness(_back(6), _back(5)))
    assert _read().illness == "Ill on Mon 15 Jun"


def test_a_closing_with_no_day_stated_reads_its_onset_day_while_that_is_in_the_7_day_readings():
    _seed_flat(nights=90)
    _store(i_illnoend0001=_illness(_back(3), "not stated"))
    assert _read().illness == "Ill on Mon 15 Jun"
    assert _read(AS_OF + dt.timedelta(days=4)).illness is None


def test_an_onset_in_words_or_no_illness_has_no_line():
    _seed_flat()
    assert _read().illness is None
    _store(i_illwords0001=_illness("the week before last"),
           i_injury000001=_illness(_back(2), episode_type="injury", site="left calf"))
    assert _read().illness is None


def test_the_line_shows_also_when_no_night_could_be_read():
    """The watch was off for a week: no night in the last three days, so no day read, and the
    figures are dated; the illness is still said."""
    _seed_flat(nights=40, end=_back(6))
    _store(i_illopen00002=_illness(_back(5)))
    view = _read()
    assert view.read_day is None and view.summary.startswith("No reading since")
    assert view.illness == "Ill since Sat 13 Jun"


def test_a_role_that_cannot_read_the_store_has_no_line_and_the_panel_stands(monkeypatch):
    _seed_flat()
    _store(i_illopen00003=_illness(_back(1)))
    _fenced(monkeypatch)
    view = _read()
    assert view is not None and view.illness is None and len(view.metrics) == 3


def test_no_reading_at_all_is_still_no_panel():
    _store(i_illopen00004=_illness(_back(1)))
    assert _read() is None


def test_a_span_of_days_is_written_as_the_screens_write_one():
    today = dt.date(2026, 12, 9)
    assert day_span(dt.date(2026, 12, 8), dt.date(2026, 12, 11), today=today) == "8–11 Dec"
    assert day_span(dt.date(2026, 11, 28), dt.date(2026, 12, 2), today=today) == "28 Nov – 2 Dec"
    assert day_span(dt.date(2025, 3, 8), dt.date(2025, 3, 11), today=today) == "8–11 Mar 2025"
    assert day_span(dt.date(2025, 12, 30), dt.date(2026, 1, 2), today=today) == "30 Dec 2025 – 2 Jan"
    assert day_span(dt.date(2026, 12, 8), dt.date(2026, 12, 8), today=today) == "Tue 8 Dec"
    assert day_span(dt.date(2025, 12, 8), dt.date(2025, 12, 8), today=today) == "8 Dec 2025"


# ── Stats, Body ──────────────────────────────────────────────────────────────

TODAY = stats_seed.TODAY  # Tue 29 Sep 2026


@pytest.fixture
def _clock():
    with time_machine.travel(stats_seed.CLOCK, tick=False):
        yield


def _nights(days: int) -> None:
    with open_session() as s:
        for back in range(days):
            day = TODAY - dt.timedelta(days=back)
            add_wellness(s, day, WellnessMetric.OVERNIGHT_HRV, 50.0 + back % 4)
            add_wellness(s, day, WellnessMetric.RESTING_HR, 48.0 + back % 3)
            add_wellness(s, day, WellnessMetric.SLEEP_DURATION, 430.0 + back % 40)


def test_each_illness_is_a_band_behind_the_three_night_charts_and_not_weight(_clock):
    _nights(60)
    with open_session() as s:
        add_wellness(s, TODAY, WellnessMetric.WEIGHT, 74.0)
    _store(i_illshut00010=_illness(dt.date(2026, 9, 1), dt.date(2026, 9, 4)),
           i_illopen00010=_illness(dt.date(2026, 9, 27)))
    snap = snapshot()
    for view in ("well.hrv", "well.rhr", "well.sleep"):
        bands = [(b.first, b.last) for b in option(snap, view).plot.illnesses]
        assert bands == [(dt.date(2026, 9, 1), dt.date(2026, 9, 4)), (TODAY - dt.timedelta(days=2), TODAY)], view
    assert option(snap, "well.weight").plot.illnesses == []


def test_a_band_reaches_back_as_far_as_the_weekly_means_and_two_illnesses_on_one_day_are_one_band(_clock):
    """Nights two years back: the 1y and 2y ranges draw each week's mean from the plot's weeks, and a
    band there is a span of days, so it holds. Two illnesses that overlap are each day once."""
    with open_session() as s:
        for back in range(0, 730, 3):
            add_wellness(s, TODAY - dt.timedelta(days=back), WellnessMetric.OVERNIGHT_HRV, 55.0)
    _store(i_illold000001=_illness(dt.date(2025, 2, 10), dt.date(2025, 2, 14)),
           i_illold000002=_illness(dt.date(2025, 2, 13), dt.date(2025, 2, 16)),
           i_illancient01=_illness(dt.date(2023, 1, 5), dt.date(2023, 1, 9)))
    plot = option(snapshot(), "well.hrv").plot
    assert plot.weeks is not None and plot.weeks.start < dt.date(2025, 2, 10) < plot.start
    assert [(b.first, b.last) for b in plot.illnesses] == [(dt.date(2025, 2, 10), dt.date(2025, 2, 16))]


def test_the_illness_card_counts_this_year_and_each_year_and_lists_each_newest_first(_clock):
    """An illness counts once, in its first day's year; its days where they fall: the one over the
    turn of 2025 adds 2 days to 2025 and 3 to 2026, and counts as one of 2025's."""
    _store(
        i_illopen00020=_illness(dt.date(2026, 9, 27), site="chest"),
        i_illshut00020=_illness(dt.date(2026, 3, 2), dt.date(2026, 3, 6), site="stomach"),
        i_illturn00020=_illness(dt.date(2025, 12, 30), dt.date(2026, 1, 3)),
        i_illshut00021=_illness(dt.date(2025, 2, 10), dt.date(2025, 2, 12), status="monitoring"),
        i_illwords0020=_illness("last winter", site="flu"),
        i_injury000020=_illness(dt.date(2026, 9, 1), episode_type="injury", site="left calf"),
        i_illwithdrawn=_illness(dt.date(2026, 5, 1), dt.date(2026, 5, 2), status="withdrawn"),
    )
    card = option(snapshot(), "well.illness")
    assert (card.value, card.unit, card.caption) == ("2", "illnesses", "This year, 11 days ill")
    assert card.takeaway == "Ill since Sun 27 Sep, 3 days so far."
    plot = card.plot
    assert plot.kind == "illnesses"
    assert [(y.year, y.illnesses, y.days) for y in plot.years] == [(2026, 2, 11), (2025, 2, 5)]
    assert [(r.id, r.first_day, r.last_day, r.ongoing, r.days, r.site) for r in plot.rows] == [
        ("i_illopen00020", dt.date(2026, 9, 27), None, True, 3, "chest"),
        ("i_illshut00020", dt.date(2026, 3, 2), dt.date(2026, 3, 6), False, 5, "stomach"),
        ("i_illturn00020", dt.date(2025, 12, 30), dt.date(2026, 1, 3), False, 5, "nose and throat"),
        ("i_illshut00021", dt.date(2025, 2, 10), dt.date(2025, 2, 12), False, 3, "nose and throat"),
        ("i_illwords0020", None, None, True, None, "flu"),  # active: ongoing, no day counted
    ]


def test_the_sentence_compares_with_last_year_else_names_the_newest(_clock):
    _store(i_illshut00030=_illness(dt.date(2026, 3, 2), dt.date(2026, 3, 6)))
    card = option(snapshot(), "well.illness")
    assert (card.value, card.unit, card.caption) == ("1", "illness", "This year, 5 days ill")
    assert card.takeaway == "Last ill 2–6 Mar, 5 days."
    _store(i_illshut00031=_illness(dt.date(2025, 6, 1), dt.date(2025, 6, 1)))
    assert option(snapshot(), "well.illness").takeaway == "5 days ill this year, 1 in 2025."


def test_a_resolved_illness_with_no_last_day_stated_counts_its_first_day(_clock):
    _store(i_illnoend0030=_illness(dt.date(2026, 9, 8), "not stated"))
    card = option(snapshot(), "well.illness")
    assert (card.value, card.unit, card.caption) == ("1", "illness", "This year, 1 day ill")
    assert [(y.year, y.illnesses, y.days) for y in card.plot.years] == [(2026, 1, 1)]
    assert [(r.first_day, r.last_day, r.ongoing, r.days) for r in card.plot.rows] == [
        (dt.date(2026, 9, 8), None, False, 1)]
    assert card.takeaway == "Last ill Tue 8 Sep, 1 day."


def test_an_illness_given_only_in_words_is_listed_with_no_day(_clock):
    _store(i_illwords0030=_illness("in the spring"))
    card = option(snapshot(), "well.illness")
    assert (card.value, card.caption) == ("0", "This year, 0 days ill")
    assert card.plot.years == [] and [(r.first_day, r.days) for r in card.plot.rows] == [(None, None)]
    assert card.takeaway == "1 recorded, date not stated."


def test_with_no_illness_the_card_says_so_and_no_chart_has_a_band(_clock):
    _nights(30)
    snap = snapshot()
    card = option(snap, "well.illness")
    assert card.plot is None and card.value is None and card.takeaway == NO_ILLNESS
    assert option(snap, "well.hrv").plot.illnesses == []


def test_a_role_that_cannot_read_the_store_has_no_bands_and_no_illness_card(_clock, monkeypatch):
    _nights(30)
    _store(i_illopen00040=_illness(dt.date(2026, 9, 27)))
    _fenced(monkeypatch)
    snap = snapshot()
    assert "well.illness" not in snap.views
    assert option(snap, "well.hrv").plot.illnesses == []
    assert list(snap.views)[list(snap.views).index("well.weight") + 1] == "vol.year_over_year"


def test_the_illness_card_follows_the_weight_card(_clock):
    views = list(snapshot().views)
    assert views[views.index("well.weight") + 1] == "well.illness"


# ── Profile ──────────────────────────────────────────────────────────────────


def test_the_profile_lists_injuries_and_illnesses_each_with_its_end_day():
    _store(
        i_illshut00050=_illness(dt.date(2026, 3, 2), dt.date(2026, 3, 6)),
        i_illopen00050=_illness(dt.date(2026, 9, 27), site="chest"),
        i_illnotsaid01=_illness("last winter", "not stated", site="flu"),
        i_injury000050=_illness(dt.date(2026, 8, 1), episode_type="injury", site="left calf"),
    )
    with open_session() as s:
        rows = build_profile_payload(s, as_of=TODAY, figures={}).injuries
    assert [(r.location, r.kind, r.status, r.onset, r.ended) for r in rows] == [
        ("chest", "illness", "active", "2026-09-27", None),
        ("left calf", "injury", "active", "2026-08-01", None),
        ("flu", "illness", "resolved", "last winter", "not stated"),
        ("nose and throat", "illness", "resolved", "2026-03-02", "2026-03-06"),
    ]
