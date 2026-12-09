"""A recorded illness in the execution flags (WORKLOG D221; the sport-science pre-review's "must
change" 1, E-S201).

Illness confounds overreaching, and diagnosing the overtraining syndrome requires excluding infection
(Meeusen 2013), so an HRV-trend concern inside a recorded illness does not count toward confirming
``overreach_candidate``: the flag stays a candidate, the concern shown beside it with its
``illness_id``. A concern is inside an illness when any night of its 7-night trend is ill, so the
week after the last ill day is inside it too (the post-review's "must change" 1). Every evidence row
inside an illness carries the mark, a 7-day mean's by its seven nights as well. An adverse wellness
day inside an illness still withholds ``headroom_candidate``.
The illness days are an input (``week_review`` reads and hands them in); the threshold pipeline's
read, which never passes them, reads no plan store at all.

The rides are ``test_execution_flags``'s overreach fixture: hard by rating, drifting, three of them.
Made-up numbers and content only.
"""

from __future__ import annotations

import datetime

import pytest

from tests.traen.analytics.test_execution_flags import _act, _adherence, _compared
from tests.traen.plan_items.seed import seed_item
from traen.analytics.execution_flags import (
    EvidenceRow,
    ExecutionFlagsResult,
    flag_illness,
    flags_from_rows,
    wellness_evidence,
)
from traen.analytics.week import WellnessFlag
from traen.db.session import open_session
from traen.plan import items_read
from traen.plan.items_read import illness_window

CONCERN_DAY = datetime.date(2026, 7, 10)
ILL = "i_illflags0001"


def _rides():
    return [_act(d, rpe=9, intensity_ratio=0.70, hr_pace_decoupling=7.5) for d in (6, 9, 12)]


def _concern(*days: datetime.date) -> list[EvidenceRow]:
    return [EvidenceRow(date=day, metric="hrv_trend:concern_candidate", value=48.0) for day in days or (CONCERN_DAY,)]


def _overreach(ill_days: dict | None, concerns: list[EvidenceRow] | None = None):
    flags = flags_from_rows(_rides(), adverse_wellness_rows=[], hrv_concern_rows=concerns or _concern(),
                            wellness_coverage=True, completion_rate=None, ill_days=ill_days)
    return next(f for f in flags if f.flag == "overreach_candidate")


def test_an_hrv_concern_inside_an_illness_leaves_the_overreach_a_candidate_with_the_illness_shown():
    over = _overreach({CONCERN_DAY: ILL, datetime.date(2026, 7, 9): ILL})
    assert over.state == "candidate"
    (hrv,) = [e for e in over.evidence if e.metric.startswith("hrv_trend:")]
    assert hrv.illness_id == ILL and hrv.agent_view()["illness_id"] == ILL
    assert "inside a recorded illness" in over.summary
    # The ride on the 9th lies inside the illness too: its rows carry the mark, the others none.
    marked = {e.date for e in over.evidence if e.illness_id == ILL}
    assert datetime.date(2026, 7, 9) in marked
    assert all(e.illness_id is None for e in over.evidence if e.date not in (CONCERN_DAY, datetime.date(2026, 7, 9)))


def test_the_same_concern_outside_any_illness_confirms_it():
    assert _overreach(None).state == "confirmed"
    assert _overreach({}).state == "confirmed"
    assert _overreach({datetime.date(2026, 7, 1): ILL}).state == "confirmed"  # an illness elsewhere


#: Ill 1-3 July; the rides fall on the 6th, 9th and 12th, each within 7 days of every concern below.
LAST_ILL = datetime.date(2026, 7, 3)
AFTER_ILLNESS = {LAST_ILL - datetime.timedelta(days=back): ILL for back in range(3)}


def _after(*days_after: int) -> list[EvidenceRow]:
    return _concern(*(LAST_ILL + datetime.timedelta(days=n) for n in days_after))


@pytest.mark.parametrize("days_after", [tuple(range(1, 7)), (1,), (6,)])
def test_a_concern_in_the_week_after_an_illness_holds_its_ill_nights_and_confirms_nothing(days_after):
    """The trend's seven nights keep the ill ones, so a concern from the day after the last ill day
    through six days after it is the illness's: marked with its id, and the flag stays a candidate."""
    over = _overreach(AFTER_ILLNESS, _after(*days_after))
    assert over.state == "candidate"
    hrv = [e for e in over.evidence if e.metric.startswith("hrv_trend:")]
    assert hrv and all(e.illness_id == ILL for e in hrv)
    assert "inside a recorded illness, so it does not count toward confirmation" in over.summary
    # The rides fall after the illness: their rows carry no mark.
    assert all(e.illness_id is None for e in over.evidence if not e.metric.startswith("hrv_trend:"))


def test_the_same_concern_seven_days_after_the_last_ill_day_confirms():
    """On the seventh day the trend's nights hold no ill one: the concern counts, unmarked."""
    for concerns in (_after(7), _after(*range(1, 8))):
        over = _overreach(AFTER_ILLNESS, concerns)
        assert over.state == "confirmed"
        assert [e.illness_id for e in over.evidence if e.metric.startswith("hrv_trend:")] == [None]
        assert "corroborates" in over.summary


def _concern_and_ill_days(content_status: str) -> dict:
    """The ill days of one recorded illness over the concern's week, read through the one reader."""
    with open_session() as s:
        seed_item(s, ILL, {
            "kind": "episode", "status": content_status, "episode_type": "illness", "site": "nose and throat",
            "onset": "2026-07-08", "closed_on": "2026-07-11", "next_check_on": "not stated",
            "rests_on": "i_illfact00002", "current_state": "not stated",
        })
        window = illness_window(s, datetime.date(2026, 7, 1), datetime.date(2026, 7, 28),
                                today=datetime.date(2026, 7, 28))
    assert window is not None
    return dict(window.days)


@pytest.mark.parametrize(("status", "state"), [("resolved", "candidate"), ("withdrawn", "confirmed")])
def test_a_withdrawn_illness_gives_the_confirmation_back(status, state):
    """The science's fixture: the same concern, the episode recorded, then withdrawn."""
    assert _overreach(_concern_and_ill_days(status)).state == state


def test_an_ill_adverse_day_still_withholds_headroom():
    rows = [_act(d, rpe=3, intensity_ratio=0.85, compared=_adherence(0.05)) for d in (6, 8, 13, 15)]
    adverse = [EvidenceRow(date=datetime.date(2026, 7, 14), metric="resting_hr_7d:high_strong", value=52.0,
                           illness_id=ILL)]

    def headroom(adverse_rows):
        return [f.flag for f in flags_from_rows(
            rows, adverse_wellness_rows=adverse_rows, hrv_concern_rows=[], wellness_coverage=True,
            completion_rate=0.95, comparisons=_compared(rows), ill_days={datetime.date(2026, 7, 14): ILL},
        ) if f.flag == "headroom_candidate"]

    assert headroom([]) == ["headroom_candidate"]
    assert headroom(adverse) == []


def test_the_wellness_evidence_rows_carry_the_illness():
    day = datetime.date(2026, 7, 14)
    flags = [
        WellnessFlag(date=day, metric="overnight_hrv", observed=48.0, z=-1.2, level="concern_candidate",
                     basis="hrv_7d_trend"),
        WellnessFlag(date=day, metric="resting_hr", observed=52.0, z=1.6, level="high_strong", basis="7d_mean"),
    ]
    adverse, hrv = wellness_evidence(flags, {day: ILL})
    assert [r.illness_id for r in adverse] == [ILL, ILL] and [r.illness_id for r in hrv] == [ILL]
    assert all(r.illness_id is None for r in wellness_evidence(flags)[0])


def _flags_after(days_after: int) -> list[WellnessFlag]:
    """An HRV-trend flag, a resting-HR 7-day mean flag and a resting-HR night flag, all dated
    ``days_after`` the last ill day."""
    day = LAST_ILL + datetime.timedelta(days=days_after)
    return [
        WellnessFlag(date=day, metric="overnight_hrv", observed=48.0, z=-1.2, level="concern_candidate",
                     basis="hrv_7d_trend"),
        WellnessFlag(date=day, metric="resting_hr", observed=52.0, z=1.6, level="high_strong", basis="7d_mean"),
        WellnessFlag(date=day, metric="resting_hr", observed=55.0, z=2.6, level="high_strong", basis="daily_point"),
    ]


@pytest.mark.parametrize(("days_after", "marked"), [(1, ILL), (6, ILL), (7, None)])
def test_a_windowed_row_is_inside_the_illness_while_its_nights_hold_an_ill_one(days_after, marked):
    """An HRV-trend row and a 7-day mean row read their seven nights; a night's row reads its own."""
    flags = _flags_after(days_after)
    adverse, hrv = wellness_evidence(flags, AFTER_ILLNESS)
    assert [r.illness_id for r in hrv] == [marked]
    assert {r.metric: r.illness_id for r in adverse} == {"hrv_trend:concern_candidate": marked,
                                                         "resting_hr_7d:high_strong": marked}
    night = flags[2]
    assert flag_illness(night, AFTER_ILLNESS) is None
    assert flag_illness(night.model_copy(update={"date": LAST_ILL}), AFTER_ILLNESS) == ILL


def test_the_definition_of_the_mark_shows_only_with_a_marked_row():
    over = _overreach({CONCERN_DAY: ILL})
    marked = ExecutionFlagsResult(as_of=datetime.date(2026, 7, 28), flags=[over]).agent_view()
    clean = ExecutionFlagsResult(as_of=datetime.date(2026, 7, 28), flags=[_overreach(None)]).agent_view()
    assert "illness_id" in marked["definitions"] and "illness_id" not in clean["definitions"]


def test_the_threshold_pipelines_read_never_touches_the_plan_store(monkeypatch):
    """``get_threshold_state``'s execution-flags hook (``chronic_overshoot_sports``) runs on the
    read-only role too: it passes no illness days and reads no plan store, so any read of the store
    through the one reader fails this test."""
    from traen.analytics.execution_flags import build_execution_flags, chronic_overshoot_sports

    def refuse(*_args, **_kwargs):
        raise AssertionError("the threshold pipeline read the plan store")

    for name in ("items_readable", "illness_spans", "illness_window"):
        monkeypatch.setattr(items_read, name, refuse)
    as_of = datetime.date(2026, 7, 28)
    with open_session() as s:
        assert chronic_overshoot_sports(s, as_of=as_of) == set()
        result = build_execution_flags(s, as_of=as_of)
    assert all(e.illness_id is None for f in result.flags for e in f.evidence)


@pytest.mark.parametrize(("days_after", "marked"), [(1, ILL), (6, ILL), (7, None)])
def test_week_reviews_wellness_flags_mark_a_windowed_flag_by_its_nights(days_after, marked):
    """``week_review``'s own wellness flags read the illness by the evidence's rule: an HRV-trend or
    7-day mean flag by any of its 7 nights, a night's flag by its own day (``execution_flags.flag_illness``)."""
    from traen.analytics.week import WeekSummary, WeekTotals

    flags = _flags_after(days_after)
    summary = WeekSummary.model_construct(
        week="2026-W28", start_date=flags[0].date, end_date=flags[0].date, days=[],
        totals=WeekTotals.model_construct(), wellness_flags=flags,
    )
    rows = summary._wellness_flags_view(AFTER_ILLNESS)
    assert [r.get("illness_id") for r in rows] == [marked, marked, None]
