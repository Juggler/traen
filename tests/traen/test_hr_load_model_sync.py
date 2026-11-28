"""Session stimulus W3f (D6) through the sync: the observed HRmax comes from the threshold
pipeline, and the stored row names its HR model."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from tests.traen.candidate_fixtures import add_candidate
from tests.traen.plan_rows import macro_row
from tests.traen.test_sync_service import FakeGarmin, _activity
from traen.db.models import (
    ActivityResult,
    AnchorId,
    AnchorSport,
)
from traen.db.session import session_scope
from traen.enums import HrLoadModel, LoadBasis
from traen.sync.service import SyncService

RUN_DAY = date(2026, 6, 8)  # _activity's startTimeGMT


def _seed(session, *, hr_max: bool) -> None:
    add_candidate(session, AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, 170.0, "bpm", RUN_DAY - timedelta(days=7))
    if hr_max:
        add_candidate(session, AnchorSport.RUNNING, AnchorId.HR_MAX_RUNNING, 192.0, "bpm", RUN_DAY - timedelta(days=7))


def test_the_transform_inputs_carry_the_pipelines_observed_hrmax(engine):
    with session_scope(engine) as s:
        _seed(s, hr_max=True)
    with session_scope(engine) as s:
        metrics = SyncService(s)._get_athlete_metrics(as_of=RUN_DAY)
    assert metrics["lthr_run"] == 170.0
    assert metrics["max_hr_run"] == 192.0


@pytest.mark.parametrize(
    ("hr_max", "model"),
    [(True, HrLoadModel.TRIMP_HRMAX_MEN), (False, HrLoadModel.TRIMP_LTHR)],
)
def test_the_stored_run_names_its_hr_model(engine, hr_max, model):
    with session_scope(engine) as s:
        _seed(s, hr_max=hr_max)
    with session_scope(engine) as s:
        SyncService(s).sync(FakeGarmin(activities=[_activity("w3f-1")]), days=2)
    with session_scope(engine) as s:
        row = s.execute(select(ActivityResult)).scalar_one()
    assert row.load_basis == LoadBasis.HR
    assert row.hr_load_score is not None
    assert row.hr_load_model == model


# ── the weighting's input: the stored sex (gap 14's scope amendment, 2026-10-02) ─────────
# The owner's ruling on W3f (option 1): the athlete's stored sex is read once, in
# `_get_athlete_metrics`, and compared once, in `garmin.hr_load_model`'s weighting choice.
# It is a load formula's input, never a trigger for questions, domains or inferences.
# Since the MCP pivot's D2 it is the athlete's own record, `athletes.sex` (set by
# `traen athlete set-sex`), no longer the season plan's profile.


def _record(session, sex: str | None) -> None:
    """The athlete's recorded sex, as `traen athlete set-sex` (or the D2 migration) stores it."""
    from traen.db.context import current_athlete_id
    from traen.db.identity import Athlete

    session.get(Athlete, current_athlete_id()).sex = sex
    session.flush()


def _season_profile(session, profile: dict | None) -> None:
    """The season plan's profile — which no longer decides the weighting."""
    from traen.db.coach_models import PlanMacro
    

    macro = macro_row(session)
    if macro is None:
        session.add(PlanMacro(athlete_profile=profile, revision=1, updated_at="2026-06-01T00:00:00+00:00"))
    else:
        macro.athlete_profile = profile
    session.flush()


def test_the_transform_inputs_carry_the_stored_sex_and_nothing_when_none_is_stored(engine):
    with session_scope(engine) as s:
        _seed(s, hr_max=True)
    with session_scope(engine) as s:
        assert "sex" not in SyncService(s)._get_athlete_metrics(as_of=RUN_DAY)
        _record(s, "Female")
        assert SyncService(s)._get_athlete_metrics(as_of=RUN_DAY)["sex"] == "Female"
        _record(s, None)
        assert "sex" not in SyncService(s)._get_athlete_metrics(as_of=RUN_DAY)


@pytest.mark.parametrize(
    ("sex", "hr_max", "model"),
    [
        ("Female", True, HrLoadModel.TRIMP_HRMAX_WOMEN),
        ("female", True, HrLoadModel.TRIMP_HRMAX_WOMEN),  # a copied value keeps its spelling
        ("Male", True, HrLoadModel.TRIMP_HRMAX_MEN),
        ("other", True, HrLoadModel.TRIMP_HRMAX_MEN),  # an unknown value: the men's, as before
        (None, True, HrLoadModel.TRIMP_HRMAX_MEN),  # nothing recorded: the men's, named
        ("Female", False, HrLoadModel.TRIMP_LTHR),  # no HRmax: as before
    ],
)
def test_the_stored_sex_picks_the_weighting_only_on_an_observed_hrmax(engine, sex, hr_max, model):
    with session_scope(engine) as s:
        _seed(s, hr_max=hr_max)
        _record(s, sex)
    with session_scope(engine) as s:
        SyncService(s).sync(FakeGarmin(activities=[_activity("w3f-sex")]), days=2)
    with session_scope(engine) as s:
        row = s.execute(select(ActivityResult)).scalar_one()
    assert row.load_basis == LoadBasis.HR
    assert row.hr_load_model == model


@pytest.mark.parametrize(
    ("season_sex", "recorded", "model"),
    [
        ("Female", None, HrLoadModel.TRIMP_HRMAX_MEN),
        ("Male", "Female", HrLoadModel.TRIMP_HRMAX_WOMEN),
    ],
)
def test_the_season_plans_profile_no_longer_decides_the_weighting(engine, season_sex, recorded, model):
    """D2: the athlete's own record decides; a season plan written after the migration
    (which copied the value once) cannot move a stored HR load onto another weighting."""
    with session_scope(engine) as s:
        _seed(s, hr_max=True)
        _season_profile(s, {"name": "Test", "sex": season_sex})
        _record(s, recorded)
    with session_scope(engine) as s:
        SyncService(s).sync(FakeGarmin(activities=[_activity("w3f-season")]), days=2)
    with session_scope(engine) as s:
        row = s.execute(select(ActivityResult)).scalar_one()
    assert row.hr_load_model == model


def test_a_female_athlete_with_an_observed_hrmax_scores_on_the_womens_weighting(engine):
    """The figure, not only the name: the run scores Banister's women's weighting on the
    observed HRmax, which differs from the men's for the same run."""
    from traen.transformers.garmin import RESTING_HR_FALLBACK_RATIO, summary_hr_load_score

    with session_scope(engine) as s:
        _seed(s, hr_max=True)
        _record(s, "Female")
    with session_scope(engine) as s:
        SyncService(s).sync(FakeGarmin(activities=[_activity("w3f-women")]), days=2)
    with session_scope(engine) as s:
        row = s.execute(select(ActivityResult)).scalar_one()

    rest = int(170.0 * RESTING_HR_FALLBACK_RATIO)  # no observed resting HR in this fixture
    women, men = (
        summary_hr_load_score(150.0, 170.0, rest, 2700.0, model=model, hr_max=192.0)
        for model in (HrLoadModel.TRIMP_HRMAX_WOMEN, HrLoadModel.TRIMP_HRMAX_MEN)
    )
    assert women != men
    assert row.hr_load_model == HrLoadModel.TRIMP_HRMAX_WOMEN
    assert row.load_score == women
