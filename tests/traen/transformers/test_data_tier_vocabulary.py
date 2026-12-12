"""``ActivityResult.data_tier`` has one vocabulary (``traen.transformers.base.DATA_TIERS``, WORKLOG D264): every
tier a transformer writes is in it, ``TransformerResult`` refuses any other, and the training query's data
dictionary states each tier with its meaning from it. The dictionary listed three tiers and left out ``manual``,
the one every self-report and import is stored with. Made-up sessions, no database.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.transformers.fit_factory import make_run_fit_data
from traen.analytics.training_query.dictionary import table
from traen.enums import SportType
from traen.transformers.base import DATA_TIERS, TransformerResult
from traen.transformers.garmin import GarminTransformer
from traen.transformers.manual import ManualTransformer


def _run(**extra: float) -> dict:
    """A Garmin listing of a 10 km run in an hour, with whatever ``extra`` adds."""
    return {
        "activityId": 31500000101, "activityName": "Run", "activityType": {"typeKey": "running"},
        "startTimeGMT": "2026-03-19T06:00:00.0", "duration": 3600.0, "distance": 10000.0, **extra,
    }


def _dictionary_column():
    (column,) = [c for c in table("activities").columns if c.name == "data_tier"]
    return column


def test_every_tier_a_transformer_writes_is_one_the_dictionary_states():
    garmin = GarminTransformer()
    written = [
        garmin.transform(_run(averageHR=145.0), {}, make_run_fit_data(avg_hr=145, duration_s=3600)).data_tier,
        garmin.transform(_run(averageHR=145.0), {}, None).data_tier,
        garmin.transform(_run(), {}, None).data_tier,
        ManualTransformer().transform({
            "sport": "run", "title": "Logged run", "date": "2026-10-12", "duration_minutes": 40,
            "distance_km": 8.0, "source": "chat",
        }).data_tier,
    ]
    assert written == ["full", "partial", "volume_only", "manual"] == list(DATA_TIERS)

    column = _dictionary_column()
    assert column.allowed == ", ".join(DATA_TIERS)
    for tier, meaning in DATA_TIERS.items():
        assert f"{tier}: {meaning}" in column.meaning


def test_a_transformer_result_refuses_a_tier_outside_the_vocabulary():
    with pytest.raises(ValueError, match="DATA_TIERS"):
        TransformerResult(
            sport_type=SportType.RUN, started_at=dt.datetime(2026, 3, 19, 6, tzinfo=dt.UTC), duration_minutes=60,
            data_tier="summary",
        )
