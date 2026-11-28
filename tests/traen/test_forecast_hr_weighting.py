"""The forecast's HR model takes the transform's weighting (session stimulus W3c/W3f; gap 14's
scope amendment of 2026-10-02, extended to the forecast on the owner's ruling "ok to the
woman part").

An HR-only bout (a ride with no FTP, even stale) is forecast on W3f's HR load model. The
transform weights that model by the athlete's stored sex when an observed HRmax exists, so
the forecast must too, or a female athlete's HR-only rides would be forecast on the men's
weighting and scored on the women's. The stored sex (``athletes.sex`` since the MCP pivot's
D2; the season plan's profile before) reaches the forecast through one read in the one
anchor snapshot and one hand-off in the estimator (the harness's ``life-stage-boundary``
guard), and it is never recorded: the prediction record and the audit name the model
(``hr_load_<model>``), never the field.
"""

from __future__ import annotations

import datetime as dt
import json
from datetime import UTC

import pytest
import time_machine
from sqlalchemy import select

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.candidate_fixtures import seed_candidate
from tests.traen.plan_rows import macro_row
from tests.traen.plan_seed import write_week
from traen.analytics.forecast.estimator import estimate_bout_tss
from traen.analytics.forecast.models import EXECUTED_INSTRUMENT_KEY
from traen.analytics.prediction.models import PredictionRecord
from traen.analytics.zones_view import anchor_snapshot, resolver_inputs
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.coach_models import PlanMacro, PlanRevision
from traen.db.context import current_athlete_id, use_athlete
from traen.db.identity import Athlete
from traen.db.models import AnchorId, AnchorSport
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import HrLoadModel, LoadBasis, SportType
from traen.sync.service import SyncService
from traen.transformers.garmin import GarminTransformer
from traen.transformers.plan_flattener import flatten_plan

SUBJECT = "weighting@example.com"
#: Monday 2026-09-21: the weekly author writes 2026-W40.
CLOCK = dt.datetime(2026, 9, 21, 12, 0, tzinfo=UTC)
TODAY = CLOCK.date()
NEXT_WEEK = "2026-W40"
LTHR, HRMAX = 160.0, 185.0

_HR_RIDE = (
    "        - type: segment\n"
    "          intent: work\n"
    "          name: steady\n"
    "          prescription: {mode: time, time_minutes: 60}\n"
    "          targets: {intensity: {percent: 80, of: lthr_bike}}\n"
)


def _record(sex: str | None) -> None:
    """The athlete's recorded sex, as `traen athlete set-sex` stores it."""
    with open_session() as s:
        s.get(Athlete, current_athlete_id()).sex = sex


def _season_profile(profile: dict | None) -> None:
    """The season plan's profile — which no longer decides the weighting (D2)."""
    with open_session() as s:
        macro = macro_row(s)
        if macro is None:
            s.add(PlanMacro(athlete_profile=profile, revision=1, updated_at="2026-09-01T00:00:00+00:00"))
        else:
            macro.athlete_profile = profile


def _athlete(sex: str | None, *, hr_max: bool = True):
    """An athlete with no FTP (so a ride is scored on HR), an LTHR, and optionally an
    observed cycling HRmax, dated against the test's clock, and ``sex`` recorded."""
    aid = provision_user(SUBJECT)
    with use_athlete(aid):
        dated = TODAY - dt.timedelta(days=14)
        seed_candidate(AnchorSport.CYCLING, AnchorId.LTHR_CYCLING, LTHR, "bpm", source_date=dated)
        if hr_max:
            seed_candidate(AnchorSport.CYCLING, AnchorId.HR_MAX_CYCLING, HRMAX, "bpm", source_date=dated)
        _record(sex)
    return aid


def _bout():
    (bout,) = flatten_plan(
        SportType.BIKE,
        [{
            "type": "segment", "intent": "work", "name": "steady",
            "prescription": {"mode": "time", "time_minutes": 60},
            "targets": {"intensity": {"of": "lthr_bike", "percent": 80}},
        }],
    )
    return bout


def _forecast_and_executed(aid) -> tuple[float, str, float, HrLoadModel]:
    """The plan side (the forecast of a 60-minute ride at 80 % LTHR, from the one anchor
    snapshot) and the executed side (the real transform of that ride, summary HR only,
    on the transform's own inputs)."""
    with use_athlete(aid), open_session() as s, time_machine.travel(CLOCK, tick=False):
        profile, zone_sets = resolver_inputs(s, as_of=TODAY)
        planned, reason = estimate_bout_tss(_bout(), profile, zone_sets, "bike")
        metrics = SyncService(s)._get_athlete_metrics(as_of=TODAY)
    raw = {
        "activityType": {"typeKey": "cycling"},
        "startTimeGMT": f"{TODAY.isoformat()}T06:00:00.0",
        "duration": 3600.0,
        "averageHR": 0.8 * LTHR,
    }
    result = GarminTransformer().transform(raw, metrics, fit_data=None)
    assert result.load_basis == LoadBasis.HR
    return planned, reason, result.load_score, result.hr_load_model


def _reasons(reason: str | None) -> set[str]:
    return set(reason.split(",")) if reason else set()


# ── the forecast equals the executed score ───────────────────────────────────


def test_a_female_athletes_hr_only_ride_forecasts_on_the_womens_weighting_as_it_is_scored():
    aid = _athlete("Female")
    planned, reason, executed, model = _forecast_and_executed(aid)
    assert model == HrLoadModel.TRIMP_HRMAX_WOMEN
    assert f"hr_load_{HrLoadModel.TRIMP_HRMAX_WOMEN.value}" in _reasons(reason)
    assert planned == pytest.approx(executed, abs=0.05)


@pytest.mark.parametrize(
    ("sex", "hr_max", "model"),
    [
        ("Male", True, HrLoadModel.TRIMP_HRMAX_MEN),
        ("other", True, HrLoadModel.TRIMP_HRMAX_MEN),  # an unknown value: the men's, as before
        (None, True, HrLoadModel.TRIMP_HRMAX_MEN),  # nothing recorded: the men's, named
        ("Female", False, HrLoadModel.TRIMP_LTHR),  # no HRmax: as before
    ],
)
def test_otherwise_the_forecast_reads_as_before_and_still_matches(sex, hr_max, model):
    aid = _athlete(sex, hr_max=hr_max)
    planned, reason, executed, scored = _forecast_and_executed(aid)
    assert scored == model
    assert f"hr_load_{model.value}" in _reasons(reason)
    assert planned == pytest.approx(executed, abs=0.05)


def test_the_womens_and_mens_forecasts_differ_for_the_same_ride():
    """The weighting is not a no-op: the figure moves, not only the name."""
    women = _forecast_and_executed(_athlete("Female"))[0]
    with use_athlete(provision_user(SUBJECT)):
        _record("Male")
    men = _forecast_and_executed(provision_user(SUBJECT))[0]
    assert women != pytest.approx(men, abs=0.05)


def test_the_season_plans_profile_no_longer_decides_the_forecast():
    """D2: a season plan saying Female beside nothing recorded forecasts on the men's
    weighting, as the transform scores it; the athlete's own record decides both."""
    aid = _athlete(None)
    with use_athlete(aid):
        _season_profile({"name": "Test", "sex": "Female"})
    planned, reason, executed, model = _forecast_and_executed(aid)
    assert model == HrLoadModel.TRIMP_HRMAX_MEN
    assert f"hr_load_{HrLoadModel.TRIMP_HRMAX_MEN.value}" in _reasons(reason)
    assert planned == pytest.approx(executed, abs=0.05)


# ── the input is never recorded or served ────────────────────────────────────


def test_the_snapshot_never_serialises_the_input():
    aid = _athlete("Female")
    with use_athlete(aid), open_session() as s, time_machine.travel(CLOCK, tick=False):
        snapshot = anchor_snapshot(s, as_of=TODAY)
    assert snapshot.instrument.hr_load_inputs  # carried for the forecast ...
    dumped = snapshot.model_dump_json() + snapshot.instrument.model_dump_json() + repr(snapshot)
    assert "Female" not in dumped  # ... but never serialised
    assert "sex" not in dumped


def test_no_raw_sex_in_the_prediction_record_or_the_audit_payload():
    aid = _athlete("Female")
    with use_athlete(aid):
        _season_profile({"name": "Test"})  # a season plan on record; the sex is the athlete's
    session = endurance_session(sport="bike", day="thu", minutes=60, workout_type="endurance",
                                sid="s_weighting1", structure_yaml=_HR_RIDE)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT), use_tool_caller("chat"):
        write_week(week_yaml(NEXT_WEEK, [session]), base_revision="new", reason="the athlete asked for next week")
        audit = tools.plan_audit(start="2026-09-28")  # NEXT_WEEK's Monday
    with use_athlete(aid), open_session() as s:
        (stored,) = s.execute(
            select(PlanRevision.prediction).where(
                PlanRevision.entity_kind == "session", PlanRevision.entity_id == "s_weighting1"
            )
        ).scalars().all()
    record = PredictionRecord.model_validate(stored)
    assert record.status == "predicted"
    raw_record = json.dumps(stored)
    # The record names the model ...
    assert f"hr_load_{HrLoadModel.TRIMP_HRMAX_WOMEN.value}" in raw_record
    # ... never the field or its value.
    assert "Female" not in raw_record and '"sex"' not in raw_record
    raw_audit = json.dumps(audit, default=str)
    assert "Female" not in raw_audit and '"sex"' not in raw_audit


def test_the_profile_carries_the_input_only_inside_the_instrument():
    aid = _athlete("Female")
    with use_athlete(aid), open_session() as s, time_machine.travel(CLOCK, tick=False):
        profile, _ = resolver_inputs(s, as_of=TODAY)
    assert "sex" not in profile
    assert profile[EXECUTED_INSTRUMENT_KEY].hr_load_inputs
