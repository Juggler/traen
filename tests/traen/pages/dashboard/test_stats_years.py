"""The Years chapter: year by year, months by year, and their agreement with ``athlete_overview``.

Read on Tue 2026-09-29 on a far calendar (Pacific/Kiritimati, UTC+14), over the ten synthetic years of
``years_seed``: three imported years whose load is the flat per-hour fallback, then recorded ones,
and two runs either side of the far New Year 2019/2020.
"""
from __future__ import annotations

import datetime as dt

import pytest
import time_machine
from sqlalchemy import select

from tests.traen.pages.dashboard.stats_seed import run_session, week
from tests.traen.pages.dashboard.years_seed import CLOCK, FAR, FIRST_YEAR, IMPORTED_YEARS, TODAY, seed_years
from traen.analytics.load_basis import load_basis_mix
from traen.analytics.overview.collect import collect
from traen.analytics.overview.prepare import prepare
from traen.analytics.period_volume import calendar_years
from traen.db.models import ActivityResult
from traen.db.session import open_session
from traen.enums import LoadBasis
from traen.memo import analytics_memo
from traen.pages.dashboard import build_dashboard_snapshot
from traen.pages.dashboard.years import year_sentence
from traen.schemas.dashboard import DashboardSnapshot, YearBar
from traen.timezone import athlete_day, use_athlete_zone

#: This week and next, drafted: what the current year's bar outlines after today.
DRAFTED = {
    "2026-W40": week("2026-W40", run_session("s_year000001", "sun", "Long run", 100.0, "long")),
    "2026-W41": week("2026-W41", run_session("s_year000002", "wed", "Run", 50.0)),
}

#: The snapshot of the ten years, built on the module's first use: no test here writes.
_SNAP: list[DashboardSnapshot] = []


@pytest.fixture(autouse=True)
def _far_tuesday():
    with use_athlete_zone(FAR), time_machine.travel(CLOCK, tick=False):
        yield


@pytest.fixture
def seeded(seed_coach_db):
    """The ten years in the database, for a test that reads them there."""
    seed_coach_db(weeks=DRAFTED)
    with open_session() as s:
        seed_years(s)


@pytest.fixture
def snap(request) -> DashboardSnapshot:
    """The dashboard snapshot over the ten years, each test its own copy of the one built."""
    if not _SNAP:
        request.getfixturevalue("seeded")  # this test's own seed, where it asked for one
        with open_session() as s, analytics_memo():
            _SNAP.append(build_dashboard_snapshot(s, as_of=TODAY, generated_at=CLOCK.astimezone(dt.UTC)))
    return _SNAP[0].model_copy(deep=True)

def _option(snap, view: str, key: str):
    return next(o for o in snap.views[view].options if o.key == key)

def _years(snap, key: str) -> dict[int, object]:
    return {bar.year: bar for bar in _option(snap, "vol.year_by_year", key).plot.years}

def _activities() -> list[ActivityResult]:
    with open_session() as s:
        return list(s.execute(select(ActivityResult)).scalars())

# ── year by year ─────────────────────────────────────────────────────────────

def test_a_bar_per_calendar_year_from_the_first_with_an_activity(snap):
    years = _years(snap, "hours.all")
    assert list(years) == list(range(FIRST_YEAR, TODAY.year + 1))
    assert [y for y, _s, _e in calendar_years(dt.date(FIRST_YEAR, 1, 15), TODAY)] == list(years)
    plot = _option(snap, "vol.year_by_year", "hours.all").plot
    assert plot.kind == "year_bars" and plot.unit == "h" and plot.today == TODAY

def test_the_far_new_year_puts_each_session_in_its_own_year(snap):
    """23:30 on the far 31 December is 2019's; 00:30 on the far 1 January, stored on the UTC 31
    December, is 2020's. The overview's table says the same (22.5 h and 22.7 h of running)."""
    runs = _years(snap, "hours.run")
    assert runs[2019].done == 22.5 and runs[2020].done == 22.7
    months = {row.year: row.months for row in _option(snap, "vol.months_by_year", "hours.run").plot.rows}
    assert months[2020][0] == round((55 * 2 + 40) / 60, 1)  # January 2020: two sessions and the night run
    assert months[2019][11] == round((55 * 2 + 30) / 60, 1)  # December 2019: two and the eve's

def test_this_year_is_so_far_and_its_drafted_weeks_are_outlined(snap):
    now = _years(snap, "hours.run")[TODAY.year]
    assert now.partial and not _years(snap, "hours.run")[TODAY.year - 1].partial
    assert now.planned == pytest.approx((100 + 50) / 60, abs=0.05)
    card = _option(snap, "vol.year_by_year", "hours.run")
    assert (card.value, card.unit, card.caption) == ("16", "h", "so far in 2026")
    assert _years(snap, "km.run")[TODAY.year].planned is None  # a plan states no distance to outline

def test_the_sentence_reads_the_last_whole_year_and_the_most(snap):
    assert _option(snap, "vol.year_by_year", "hours.all").takeaway == "2025: 94 h; the most was 95 h in 2020."
    assert _option(snap, "vol.year_by_year", "km.swim").takeaway == "2025 was the most, at 62 km."  # level since 2019


def test_the_sentence_says_when_this_year_has_passed_the_rest():
    """So far this year above every whole year: the sentence says so, rather than calling an earlier year
    the most beside a taller bar. With nothing in an earlier year it has nothing to compare."""
    said = lambda value: f"{value:,.0f} h"  # noqa: E731

    def bars(*done: float) -> list[YearBar]:
        return [YearBar(year=2023 + i, done=d, partial=i == len(done) - 1) for i, d in enumerate(done)]

    assert year_sentence(bars(180.0, 245.0, 293.0), said) == "Already past 2024's 245 h, the most of any earlier year."
    assert year_sentence(bars(180.0, 245.0, 245.0), said) == "2024 was the most, at 245 h."
    assert year_sentence(bars(250.0, 245.0, 100.0), said) == "2024: 245 h; the most was 250 h in 2023."
    assert year_sentence(bars(0.0, 0.0, 12.0), said) == "No earlier year recorded."
    assert year_sentence(bars(12.0), said) == "No earlier year recorded."

def test_the_years_totals_are_the_overviews(seeded, snap):
    """One source per question: each year's hours and distance per sport are what ``athlete_overview``'s
    yearly table sums (``period_volume``), year by year."""
    with open_session() as s:
        data = collect(s)
        prep = prepare(data)
    from traen.analytics.overview.prepare import period_totals

    for year, start, end in calendar_years(prep.first_day, data.today):
        p = period_totals(data, prep, label=str(year), start=start, end=end)
        for sport in ("run", "bike", "swim", "strength"):
            bar = _years(snap, f"hours.{sport}").get(year)
            assert (bar.done if bar else 0.0) == round(p.minutes.get(sport, 0.0) / 60, 1), (year, sport)
        for sport in ("run", "bike", "swim"):
            bar = _years(snap, f"km.{sport}").get(year)
            assert (bar.done if bar else 0.0) == round(p.km.get(sport, 0.0), 1), (year, sport)
        assert _years(snap, "tss.all")[year].done == round(p.load, 1), year

def test_a_load_measured_by_nothing_is_split_as_load_basis_mix_splits_it(seeded, snap):
    zone = FAR
    by_year: dict[int, list[ActivityResult]] = {}
    for a in _activities():
        by_year.setdefault(athlete_day(a.started_at, zone).year, []).append(a)
    years = _years(snap, "tss.all")
    for year, acts in by_year.items():
        duration = next((share.load_score for share in load_basis_mix(acts)
                         if share.basis == LoadBasis.DURATION.value), 0.0)
        assert years[year].estimated == pytest.approx(duration, abs=0.06), year
    assert all(years[year].estimated == years[year].done for year in IMPORTED_YEARS)
    assert all(years[year].estimated == 0.0 for year in range(2019, TODAY.year + 1))
    assert all(bar.estimated == 0.0 for bar in _years(snap, "hours.all").values())

def test_a_tss_option_notes_the_years_whose_load_is_mostly_estimated(snap):
    """The note is a load's alone: under each TSS option, for its own sport, and never under Hours or Km,
    nor on the card, where it would stand under every option."""
    note = "TSS in 2016–2018 is mostly estimated from duration, not measured."
    for view in ("vol.year_by_year", "vol.months_by_year"):
        assert snap.views[view].note is None
        notes = {option.key: option.note for option in snap.views[view].options}
        assert notes["tss.all"] == notes["tss.run"] == notes["tss.swim"] == notes["tss.strength"] == note
        assert notes["tss.bike"] is None  # no ride in the imported years
        assert all(text is None for key, text in notes.items() if not key.startswith("tss."))

def test_a_distance_is_never_for_all_or_strength(snap):
    for view in ("vol.year_by_year", "vol.months_by_year"):
        options = snap.views[view].options
        assert {o.chips["sport"] for o in options if o.chips["measure"] == "km"} == {"run", "bike", "swim"}
        rows = {row.key: [chip.key for chip in row.chips] for row in snap.views[view].rows}
        assert rows == {"sport": ["all", "run", "bike", "swim", "strength"], "measure": ["hours", "km", "tss"]}
        assert options[0].key == "hours.all"

# ── months by year ───────────────────────────────────────────────────────────

def test_months_by_year_is_a_year_a_row_with_the_months_to_come_empty(snap):
    card = _option(snap, "vol.months_by_year", "hours.all")
    plot = card.plot
    assert plot.kind == "month_grid" and plot.unit == "h"
    assert [row.year for row in plot.rows] == list(range(FIRST_YEAR, TODAY.year + 1))
    now = plot.rows[-1].months
    assert all(value is not None for value in now[: TODAY.month]) and now[TODAY.month:] == [None] * 3
    assert (card.value, card.unit, card.caption) == ("8", "h", "so far in September")  # 7:50 h
    assert card.takeaway == "The most in a month was 8 h, in Jan 2020."

def test_a_months_load_carries_its_estimated_part(snap):
    rows = {row.year: row for row in _option(snap, "vol.months_by_year", "tss.all").plot.rows}
    assert rows[2017].estimated == rows[2017].months
    assert set(rows[2021].estimated) == {0.0}
    assert _option(snap, "vol.months_by_year", "hours.all").plot.rows[0].estimated is None
