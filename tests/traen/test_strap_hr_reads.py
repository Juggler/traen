"""A run whose strap measured part of it (WORKLOG D309), from the watch's file through the sync to what the athlete and
Claude read: the row, its trace, the activity screen, the tool's view, the monthly table's legend and the data query.
Invented data."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from tests.traen.test_sync_service import FakeGarmin
from tests.traen.transformers import fit_factory as ff
from traen.analytics.activity_view import activity_detail_view
from traen.analytics.training_query import snapshot
from traen.app import tools
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, ActivityStream
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import HrSource
from traen.pages.dashboard.activity_detail import build_activity_detail_payload
from traen.schemas.streams import decode_stream
from traen.sync.service import SyncService

SUBJECT = "strap-run@example.invalid"

pytestmark = pytest.mark.usefixtures("copenhagen_midday")

RUN_S, DRY_S = 3000, 1170  # and 30 s to settle: 1,800 of 3,000 s measured


@pytest.fixture
def athlete():
    """One synced run: the strap dry for its first 20 minutes, with the wrist's 171 bpm recorded, then 140."""
    athlete_id = provision_user(SUBJECT)
    shape = ff.run_with_strap_record(
        timer_s=RUN_S, hr=lambda t: 171 if t < DRY_S else 140, strap=lambda t: 140,
        contact=lambda t: 0 if t < DRY_S else 100,
    )
    with use_athlete(athlete_id), open_session() as s:
        SyncService(s).sync(FakeGarmin(activities=[shape.listing], fit_bytes=shape.fit_bytes), days=2)
    return athlete_id


def _run(s) -> ActivityResult:
    return s.execute(select(ActivityResult)).scalar_one()


def test_the_row_and_its_trace_hold_only_what_the_strap_measured(athlete):
    with use_athlete(athlete), open_session() as s:
        run = _run(s)
        assert run.strap_hr == {"measured_s": 1800, "timer_s": RUN_S, "avg": 140, "max": 140, "speed_ratio": 1.0}
        assert (run.avg_hr, run.max_hr, run.hr_source) == (None, None, HrSource.PAIRED_SENSOR)
        stream = s.execute(select(ActivityStream)).scalar_one()
        hr = decode_stream(stream.payload).channels["hr"]
        assert {round(v) for v in hr if v is not None} == {140} and hr[0] is None


def test_the_screen_and_the_tool_say_the_minutes(athlete):
    with use_athlete(athlete), open_session() as s:
        run = _run(s)
        stream = s.execute(select(ActivityStream)).scalar_one()
        headline = build_activity_detail_payload(run, key="1", stream_row=stream, peaks=[]).headline
        view = activity_detail_view(run, s)
    assert (headline.strap_hr.minutes, headline.strap_hr.avg, headline.avg_hr) == ("30 of 50 min", 140, None)
    assert headline.hr_dropout is None
    assert view["avg_hr"] is None and "30 of 50 min" in view["hr_provenance"]["statement"]


def test_the_query_and_the_monthly_table_say_which_runs_are_read_this_way(athlete):
    snapshot.clear_cache()
    with use_subject(SUBJECT):
        rows = tools.query_training_data("SELECT avg_hr_bpm, hr_measured_min FROM activities", 10)["rows"]
        brief = tools.athlete_overview(sections=["monthly"])
    snapshot.clear_cache()
    assert rows == [[None, 30.0]]
    assert "from 2026-10 a run's avg HR counts only what its chest strap measured well" in str(brief)
