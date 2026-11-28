"""The readers that take measured seconds only, or withhold (WP47 PR 1, item 4).

A recording with a correction carries ``hr_layer`` and the ``hr_not_measured`` anomaly. Its maximum is the
measured one (a lower bound), its efficiency comes from measured seconds or is left out, its load-gap check
reads the measured-only heart-rate load, and it gives no evidence to the provisional LTHR or an LTHR review.
A recording without a correction reads exactly as before. Pure: transient rows, no database.
"""

from __future__ import annotations

from traen.db.models import ActivityResult
from traen.enums import LoadBasis, SportType


def _layer(**over) -> dict:
    from traen.hr_quality.layer import HrLayerSummary

    base = HrLayerSummary(
        estimated_s=600, no_reading_s=0, measured_s=3000, avg_hr=131, measured_max_hr=163,
        measured_hr_load=48.2, ef_eligible=True, ef_measured_minutes=46.0, ef_output=3.4, ef_hr=136.0,
    )
    return base.model_copy(update=over).model_dump(mode="json")


def _run(**over) -> ActivityResult:
    fields = dict(
        sport_type=SportType.RUN, duration_minutes=60, distance_km=12.0, avg_hr=152, max_hr=181,
        moving_duration_s=3600.0, anomalies=None, hr_layer=None,
    )
    fields.update(over)
    return ActivityResult(**fields)


def test_without_a_layer_efficiency_reads_as_before():
    from traen.analytics.efficiency import efficiency_factor

    a = _run()
    assert efficiency_factor(a) == (12000.0 / 3600.0) / 152


def test_with_an_eligible_layer_efficiency_comes_from_measured_seconds():
    from traen.analytics.efficiency import efficiency_factor, trend_efficiency_factor

    a = _run(hr_layer=_layer(), anomalies=["hr_not_measured"], avg_grade_adjusted_speed_ms=3.5)
    assert efficiency_factor(a) == 3.4 / 136.0
    assert trend_efficiency_factor(a) == (3.4 / 136.0, False)  # measured speed: no summary grade adjustment


def test_with_an_ineligible_layer_efficiency_is_left_out():
    from traen.analytics.efficiency import efficiency_factor, trend_efficiency_factor

    a = _run(hr_layer=_layer(ef_eligible=False), anomalies=["hr_not_measured"])
    assert efficiency_factor(a) is None and trend_efficiency_factor(a) is None


def test_the_maximum_is_the_measured_one():
    from traen.hr_quality.reads import measured_max_hr

    assert measured_max_hr(_run()) == 181
    assert measured_max_hr(_run(hr_layer=_layer(), anomalies=["hr_not_measured"])) == 163


def test_the_load_gap_reads_the_measured_only_heart_rate_load():
    from traen.hr_quality.reads import gap_hr_load

    plain = _run(hr_load_score=61.0, load_score=55.0, load_basis=LoadBasis.PACE)
    assert gap_hr_load(plain) == 61.0
    layered = _run(
        hr_load_score=57.0, load_score=55.0, load_basis=LoadBasis.PACE, hr_layer=_layer(measured_hr_load=None),
        anomalies=["hr_not_measured"],
    )
    assert gap_hr_load(layered) is None  # under 80 % measured: withheld


def test_a_layered_recording_gives_no_provisional_lthr_evidence():
    from traen.analytics.threshold_state.candidates import _PROVISIONAL_LTHR_BLOCKING_ANOMALIES
    from traen.hr_quality.layer import HR_NOT_MEASURED

    assert HR_NOT_MEASURED in _PROVISIONAL_LTHR_BLOCKING_ANOMALIES


def test_an_lthr_review_refuses_a_layered_recording():
    from traen.hr_quality.reads import hr_not_measured, hr_not_measured_refusal

    assert hr_not_measured(["hr_not_measured"]) and not hr_not_measured(None) and not hr_not_measured(["hr_dropouts"])
    assert "estimated" in hr_not_measured_refusal() and "not measured" in hr_not_measured_refusal()


#: Every reader item 4 binds outside the transform, and the helper each must call (a census, as the flag's
#: ``FLAG_READERS`` is): a reader that stopped calling it would read an estimated or withheld second again.
MEASURED_ONLY_READERS = {
    "traen.analytics.efficiency:efficiency_factor": "measured_efficiency(",
    "traen.analytics.efficiency:trend_efficiency_factor": "hr_not_measured(",
    "traen.analytics.overview.prepare:aerobic_ef": "measured_efficiency(",
    "traen.analytics.overview.sections_context:_hr_maxima": "measured_max_hr(",
    "traen.analytics.activity_view:activity_detail_view": "hr_load_score=gap_hr_load(",
    "traen.sync.retransform_dry_run:retransform_dry_run": "hr_load_score=gap_hr_load(",
    "traen.analytics.threshold_state.lthr_review:review_lthr_window": "hr_not_measured(activity.anomalies)",
}


def test_every_measured_only_reader_calls_its_helper():
    import importlib
    import inspect

    for target, call in MEASURED_ONLY_READERS.items():
        module, name = target.split(":")
        source = inspect.getsource(getattr(importlib.import_module(module), name))
        assert call in source, target
