"""Session stimulus W3b (D3): the execution report's run load delta compares like with like.

The planned run load is a pace forecast (IF² off threshold pace). Before D3 the executed
side scored a run with HR first, so the delta compared a predicted external load with an
observed internal one (problem P6b). Here a run carrying HR, an LTHR and a threshold pace
is transformed by the real transformer, and the delta's actual is its pace load, named
`pace`; the HR figure is not what the delta reads.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from tests.traen.analytics.execution_week import ISO_WEEK, PLAN_WEEK_YAML, link_for, week_report, write_plan_week
from tests.traen.prediction_fixtures import issue_predictions
from tests.traen.transformers.fit_factory import make_run_fit_data
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import get_engine, session_scope
from traen.enums import LoadBasis
from traen.transformers.garmin import GarminTransformer

METRICS = {"lthr_run": 170, "resting_hr": 50, "threshold_speed": 3.5}


def test_the_run_load_delta_reads_the_pace_load_the_plan_was_forecast_on(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    data_root = tmp_path / "athlete"
    write_plan_week(data_root, ISO_WEEK, PLAN_WEEK_YAML)
    issue_predictions(ISO_WEEK, {"threshold_speed": 3.5, "lthr_run": 170.0},
                      at=datetime(2026, 6, 7, 12, 0, tzinfo=UTC))
    run_id = link_for(ISO_WEEK, PLAN_WEEK_YAML, sport="run")

    raw_payload = {
        "activityType": {"typeKey": "running"},
        "startTimeGMT": "2026-06-08 07:00:00",
        "duration": 3300.0,
        "distance": 10000.0,
        "averageHR": 165.0,
    }
    tr = GarminTransformer().transform(
        raw_payload, METRICS, fit_data=make_run_fit_data(duration_s=3300, distance_m=10000.0, avg_hr=165)
    )
    assert tr.load_basis == LoadBasis.PACE
    assert tr.hr_load_score is not None and abs(tr.hr_load_score - tr.load_score) > 5  # two instruments

    engine = get_engine()
    with session_scope(engine) as session:
        raw = RawActivity(
            provider="garmin", provider_activity_id=str(uuid.uuid4()), raw_data=raw_payload, generated_by="test"
        )
        session.add(raw)
        session.flush()
        session.add(
            ActivityResult(
                raw_activity_id=raw.id,
                sport_type=tr.sport_type,
                started_at=datetime(2026, 6, 8, 7, 0, tzinfo=UTC),
                duration_minutes=tr.duration_minutes,
                distance_km=tr.distance_km,
                load_score=tr.load_score,
                load_basis=tr.load_basis,
                hr_load_score=tr.hr_load_score,
                data_tier="full",
                generated_by="test",
                planned_session_id=run_id,
            )
        )

    run = next(s for s in week_report(ISO_WEEK)["sessions"] if s["sport"] == "run")
    load = next(d for d in run["deltas"] if d["metric"] == "load")

    assert load["planned"] is not None  # the IF² pace forecast
    assert load["actual"] == round(tr.load_score, 1)
    assert load["actual"] != round(tr.hr_load_score, 1)
    assert load["actual_basis"] == "pace"
    duration = next(d for d in run["deltas"] if d["metric"] == "duration_min")
    assert duration.get("actual_basis") is None  # the basis rides on the load metric only
