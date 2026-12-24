"""Today's one question: how hard was a hard session's hardest part (D313)."""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.pages.dashboard.week_fixtures import NOW, TODAY
from traen.db.models import PeakEffort, RawActivity
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.enums import SportType
from traen.memo import analytics_memo
from traen.pages.build import build_page
from traen.pages.cache import PageName, PageRequest
from traen.pages.dashboard.effort_ask import ASK_DAYS, effort_ask
from traen.schemas.dashboard import EffortAsk


def _ride(s, ago: int, watts: float, *, key: str | None = None, **said) -> None:
    when = dt.datetime.combine(TODAY - dt.timedelta(days=ago), dt.time(10), tzinfo=dt.UTC)
    row = add_activity(s, when, sport=SportType.BIKE, key=key or f"ride-{ago}")
    s.add(PeakEffort(activity_result_id=row.id, sport_type=SportType.BIKE, recorded_at=when, effort_type="power",
                     duration_seconds=1200, value=watts))
    if said:
        s.add(SessionReport(raw_activity_id=row.raw_activity_id, source="dashboard", **said))


@pytest.fixture
def ridden(seed_coach_db):
    """An all-out 300 W a month ago over rides at 280: the curve of any morning since says 300."""
    seed_coach_db(weeks={})
    with open_session() as s:
        _ride(s, 30, 300.0, effort_label="all_out")
        for ago in (45, 40, 35, 25, 20, 15, 10):
            _ride(s, ago, 280.0)


def _asked() -> EffortAsk | None:
    with open_session() as s, analytics_memo():
        return effort_ask(s, as_of=TODAY)


def test_today_asks_about_the_latest_session_that_came_near_the_curve(ridden):
    with open_session() as s:
        _ride(s, ASK_DAYS, 280.0)  # too long ago to ask about
        _ride(s, 4, 280.0)
        _ride(s, 2, 276.0)
        _ride(s, 1, 266.0)  # 89 %
    ask = _asked()
    assert ask == EffortAsk(activity_key="ride-2", sport="bike", date=TODAY - dt.timedelta(days=2), effort="20 min",
                            percent=92)
    with open_session() as s:
        assert build_page(s, PageRequest(page=PageName.EFFORT_ASK), as_of=TODAY, generated_at=NOW).ask == ask


@pytest.mark.parametrize("said", [{"effort_label": "normal"}, {"minutes_in_reserve": 5}, {"fresh": False}])
def test_an_answer_ends_the_question_for_that_days_recordings(ridden, said):
    with open_session() as s:
        _ride(s, 2, 285.0, key="watch", session_rpe=8)
        _ride(s, 2, 284.0, key="bike computer")
    assert _asked().activity_key in ("watch", "bike computer")  # a rating alone answers another question
    with open_session() as s:
        watch = s.query(SessionReport).join(RawActivity, RawActivity.id == SessionReport.raw_activity_id).filter(
            RawActivity.provider_activity_id == "watch").one()
        for field, value in said.items():
            setattr(watch, field, value)
    assert _asked() is None


def test_nothing_is_asked_before_there_is_a_curve(seed_coach_db):
    seed_coach_db(weeks={})
    with open_session() as s:
        for ago in (20, 10, 1):
            _ride(s, ago, 300.0)
    assert _asked() is None
