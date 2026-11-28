"""Session stimulus W3f (decision D6): the HR load model is the published convention.

Before W3f, ``_compute_hr_load_score`` called itself hrTSS and was neither TrainingPeaks'
hrTSS (a lookup of time in LTHR zones) nor Banister's TRIMP: it put LTHR where Banister
puts HRmax and used the men's weighting for everyone. D6 adopts the published convention
(GoldenCheetah's TRIMP(100), Elevate's and intervals.icu's HRSS): Banister's TRIMP with the
athlete's directly observed HRmax in the reserve fraction and the sex-specific weighting
(men 0.64·e^(1.92x), women 0.86·e^(1.67x)), normalised so one hour at LTHR = 100. Without
an observed HRmax, today's variant stays and is named: ``HrLoadModel.TRIMP_LTHR``.
"""

from __future__ import annotations

import math

import pytest

from tests.traen.transformers.fit_factory import make_bike_fit_data, make_run_fit_data
from traen.enums import HrLoadModel, LoadBasis
from traen.transformers.garmin import (
    TRIMP_WEIGHTING,
    GarminTransformer,
    _compute_hr_load_score,
    _trimp_scale,
    _trimp_weight,
    hr_load_model,
    summary_hr_load_score,
)

REST, LTHR, HRMAX = 50, 170, 190


def _banister(hrs: list[int], *, a: float, b: float, rest: float, top: float, lthr: float) -> float:
    """Banister's TRIMP over a 1 Hz stream, x on the reserve to ``top``, normalised to
    one hour at LTHR = 100 — written out from the published formula, independently."""

    def w(hr: float) -> float:
        x = max(0.0, min((hr - rest) / (top - rest), 1.0))
        return a * x * math.exp(b * x)

    return round(sum(w(hr) for hr in hrs) / (3600 * w(lthr)) * 100, 1)


def _variant(hrs: list[int], *, rest: float, lthr: float) -> float:
    """Today's variant, written out: LTHR in HRmax's place, the men's weighting, x capped at 1.5."""

    def w(hr: float) -> float:
        x = max(0.0, min((hr - rest) / (lthr - rest), 1.5))
        return 0.64 * x * math.exp(1.92 * x)

    return round(sum(w(hr) for hr in hrs) / (3600 * w(lthr)) * 100, 1)


# ── the model choice ─────────────────────────────────────────────────────────


def test_the_weightings_are_banisters():
    assert TRIMP_WEIGHTING[HrLoadModel.TRIMP_HRMAX_MEN] == (0.64, 1.92)
    assert TRIMP_WEIGHTING[HrLoadModel.TRIMP_HRMAX_WOMEN] == (0.86, 1.67)
    assert TRIMP_WEIGHTING[HrLoadModel.TRIMP_LTHR] == (0.64, 1.92)


@pytest.mark.parametrize(
    ("hr_max", "sex", "expected"),
    [
        (HRMAX, "Male", HrLoadModel.TRIMP_HRMAX_MEN),
        (HRMAX, "Female", HrLoadModel.TRIMP_HRMAX_WOMEN),
        (HRMAX, "female", HrLoadModel.TRIMP_HRMAX_WOMEN),
        (HRMAX, None, HrLoadModel.TRIMP_HRMAX_MEN),  # unstated sex: Banister's original weighting
        (HRMAX, "other", HrLoadModel.TRIMP_HRMAX_MEN),
        (None, "Female", HrLoadModel.TRIMP_LTHR),  # no observed HRmax: today's variant, named
        (LTHR, "Male", HrLoadModel.TRIMP_LTHR),  # an HRmax not above LTHR cannot anchor the reserve
        (160, None, HrLoadModel.TRIMP_LTHR),
    ],
)
def test_the_model_needs_an_observed_hrmax_above_lthr(hr_max, sex, expected):
    assert hr_load_model(lthr=LTHR, resting_hr=REST, hr_max=hr_max, sex=sex) == expected


# ── the formula ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("model", list(HrLoadModel))
def test_one_hour_at_lthr_is_100_on_every_model(model):
    hr_max = None if model == HrLoadModel.TRIMP_LTHR else HRMAX
    assert _compute_hr_load_score([LTHR] * 3600, LTHR, REST, model=model, hr_max=hr_max) == 100.0
    assert summary_hr_load_score(LTHR, LTHR, REST, 3600, model=model, hr_max=hr_max) == 100.0


@pytest.mark.parametrize(
    ("model", "a", "b"), [(HrLoadModel.TRIMP_HRMAX_MEN, 0.64, 1.92), (HrLoadModel.TRIMP_HRMAX_WOMEN, 0.86, 1.67)]
)
def test_the_published_model_is_banisters_trimp_on_the_observed_hrmax(model, a, b):
    hrs = [120 + (i % 80) for i in range(3600)]  # 120–199: easy to above the observed max
    got = _compute_hr_load_score(hrs, LTHR, REST, model=model, hr_max=HRMAX)
    assert got == _banister(hrs, a=a, b=b, rest=REST, top=HRMAX, lthr=LTHR)


_MEN, _WOMEN = HrLoadModel.TRIMP_HRMAX_MEN, HrLoadModel.TRIMP_HRMAX_WOMEN


def test_the_weight_at_half_the_reserve_is_the_published_one():
    """F41c (science pre-review R2 item 7). This checks the formula against Shaw et al. 2020's
    peer-reviewed statement of it (TRIMP = D × HRR × A × e^(B × HRR), A 0.64 / 0.86 and B 1.92 /
    1.67 for men / women; E-S34), not against a published worked result: none was read (Morton
    1990 unread). The per-minute weight A·x·e^(B·x) at a reserve fraction of 0.5 and of 1.0."""
    # Resting HR 0 and a reserve top of 100 bpm: x is the heart rate over 100.
    weight = [round(_trimp_weight(x * 100, 0.0, 100.0, model), 4) for x in (0.5, 1.0) for model in (_MEN, _WOMEN)]
    assert weight == [0.8357, 0.9911, 4.3654, 4.5685]


@pytest.mark.parametrize(
    ("model", "hr", "load"),
    [(_MEN, 150, 63.34), (_WOMEN, 150, 65.65), (_MEN, 185, 138.20), (_WOMEN, 185, 134.54)],
)
def test_the_stored_load_rests_on_the_exponent_alone(model, hr, load):
    """F41c (R2 item 7): normalised to one hour at LTHR, ``A`` cancels, so the stored load depends
    on ``B`` alone. Rest 50, HRmax 190, LTHR 170, 60 min at a steady HR, worked by hand from the
    formula as Shaw 2020 states it (not a published result)."""
    top, at_lthr = _trimp_scale(LTHR, REST, model, HRMAX)
    assert round(_trimp_weight(hr, REST, top, model) / at_lthr * 100, 2) == load
    assert _compute_hr_load_score([hr] * 3600, LTHR, REST, model=model, hr_max=HRMAX) == pytest.approx(load, abs=0.06)


def test_without_an_observed_hrmax_the_variant_is_unchanged():
    hrs = [120 + (i % 80) for i in range(3600)]
    assert _compute_hr_load_score(hrs, LTHR, REST) == _variant(hrs, rest=REST, lthr=LTHR)
    assert _compute_hr_load_score(hrs, LTHR, REST, model=HrLoadModel.TRIMP_LTHR) == _variant(hrs, rest=REST, lthr=LTHR)


def test_the_published_model_scores_easy_hours_higher_and_hard_hours_lower_than_the_variant():
    """The doc's measured direction (W3f): against Banister normalised to one hour at
    LTHR = 100, the variant scores easy hours lower and supra-threshold hours higher —
    and more so for a woman's weighting on the easy side."""
    easy, hard = [130] * 3600, [180] * 3600
    variant_easy = _compute_hr_load_score(easy, LTHR, REST)
    men_easy = _compute_hr_load_score(easy, LTHR, REST, model=HrLoadModel.TRIMP_HRMAX_MEN, hr_max=HRMAX)
    women_easy = _compute_hr_load_score(easy, LTHR, REST, model=HrLoadModel.TRIMP_HRMAX_WOMEN, hr_max=HRMAX)
    assert variant_easy < men_easy < women_easy
    assert _compute_hr_load_score(hard, LTHR, REST, model=HrLoadModel.TRIMP_HRMAX_MEN, hr_max=HRMAX) < (
        _compute_hr_load_score(hard, LTHR, REST)
    )


def test_the_summary_path_holds_the_average_hr_on_the_same_model():
    got = summary_hr_load_score(140, LTHR, REST, 5400, model=HrLoadModel.TRIMP_HRMAX_WOMEN, hr_max=HRMAX)
    assert got == pytest.approx(_banister([140] * 5400, a=0.86, b=1.67, rest=REST, top=HRMAX, lthr=LTHR), abs=0.1)


# ── through the transformer: the model is chosen per sport and named on the row ──


@pytest.fixture
def transformer():
    return GarminTransformer()


def _raw(type_key: str, **extra) -> dict:
    return {"activityType": {"typeKey": type_key}, "startTimeGMT": "2026-03-19T06:00:00.0", "duration": 3600.0, **extra}


def test_a_run_with_an_observed_hrmax_scores_its_hr_load_on_the_published_model(transformer):
    fit = make_run_fit_data(duration_s=3600, distance_m=10000.0, avg_hr=150)
    metrics = {"lthr_run": LTHR, "resting_hr": REST, "max_hr_run": HRMAX}
    result = transformer.transform(_raw("running", distance=10000.0), metrics, fit_data=fit)

    assert result.load_basis == LoadBasis.HR
    # No stored sex in the transform's inputs: Banister's original (men's) weighting, named.
    assert result.hr_load_model == HrLoadModel.TRIMP_HRMAX_MEN
    assert result.hr_load_score == _banister(
        [r.hr for r in fit.records], a=0.64, b=1.92, rest=REST, top=HRMAX, lthr=LTHR
    )
    assert result.load_score == result.hr_load_score


@pytest.mark.parametrize(
    ("sex", "hr_max", "model", "weighting"),
    [
        ("Female", HRMAX, HrLoadModel.TRIMP_HRMAX_WOMEN, (0.86, 1.67)),
        ("Male", HRMAX, HrLoadModel.TRIMP_HRMAX_MEN, (0.64, 1.92)),
        ("Female", None, HrLoadModel.TRIMP_LTHR, None),
    ],
)
def test_the_transform_hands_the_stored_sex_to_the_weighting_choice(transformer, sex, hr_max, model, weighting):
    """Gap 14's scope amendment (2026-10-02): the transform's inputs carry the stored sex
    (``sync._get_athlete_metrics``), and the transform hands it to ``hr_load_model``."""
    fit = make_run_fit_data(duration_s=3600, distance_m=10000.0, avg_hr=150)
    metrics = {"lthr_run": LTHR, "resting_hr": REST, "sex": sex}
    if hr_max is not None:
        metrics["max_hr_run"] = hr_max
    result = transformer.transform(_raw("running", distance=10000.0), metrics, fit_data=fit)

    hrs = [r.hr for r in fit.records]
    assert result.hr_load_model == model
    if weighting is None:
        assert result.hr_load_score == _variant(hrs, rest=REST, lthr=LTHR)
    else:
        a, b = weighting
        assert result.hr_load_score == _banister(hrs, a=a, b=b, rest=REST, top=HRMAX, lthr=LTHR)


def test_a_pace_scored_run_names_the_model_of_the_hr_load_beside_it(transformer):
    metrics = {"lthr_run": LTHR, "resting_hr": REST, "max_hr_run": HRMAX, "threshold_speed": 3.5}
    result = transformer.transform(_raw("running", distance=10000.0, averageHR=150.0), metrics, fit_data=None)

    assert result.load_basis == LoadBasis.PACE
    assert result.hr_load_model == HrLoadModel.TRIMP_HRMAX_MEN
    assert result.hr_load_score == pytest.approx(
        _banister([150] * 3600, a=0.64, b=1.92, rest=REST, top=HRMAX, lthr=LTHR), abs=0.1
    )


def test_a_run_without_an_observed_hrmax_names_todays_variant(transformer):
    fit = make_run_fit_data(duration_s=3600, distance_m=10000.0, avg_hr=150)
    result = transformer.transform(
        _raw("running", distance=10000.0), {"lthr_run": LTHR, "resting_hr": REST}, fit_data=fit
    )

    assert result.hr_load_model == HrLoadModel.TRIMP_LTHR
    assert result.hr_load_score == _variant([r.hr for r in fit.records], rest=REST, lthr=LTHR)


def test_a_ride_on_hr_reads_the_cycling_hrmax_never_the_running_one(transformer):
    fit = make_bike_fit_data(duration_s=3600, avg_hr=140)
    hrs = [r.hr for r in fit.records]
    only_run_max = {"lthr_bike": 160, "resting_hr": REST, "max_hr_run": 195}
    result = transformer.transform(_raw("cycling", distance=30000.0), only_run_max, fit_data=fit)
    assert result.load_basis == LoadBasis.HR
    assert result.hr_load_model == HrLoadModel.TRIMP_LTHR
    assert result.load_score == _variant(hrs, rest=REST, lthr=160)

    with_bike_max = {**only_run_max, "max_hr_bike": 185}
    result = transformer.transform(_raw("cycling", distance=30000.0), with_bike_max, fit_data=fit)
    assert result.hr_load_model == HrLoadModel.TRIMP_HRMAX_MEN
    assert result.load_score == _banister(hrs, a=0.64, b=1.92, rest=REST, top=185, lthr=160)


def test_a_power_scored_ride_carries_no_hr_model(transformer):
    fit = make_bike_fit_data(duration_s=3600, avg_hr=140)
    metrics = {"ftp": 250, "lthr_bike": 160, "resting_hr": REST, "max_hr_bike": 185}
    result = transformer.transform(_raw("cycling", distance=30000.0), metrics, fit_data=fit)
    assert result.load_basis == LoadBasis.POWER
    assert result.hr_load_model is None


def test_the_served_hr_definition_names_the_variant_beside_banisters():
    """Phase 1 review P1-17: without an observed HRmax, which is every production row today,
    the HR load is the LTHR variant, which the doc says is not Banister's TRIMP. The
    definition `training_load` serves says which is which instead of calling it Banister's."""
    from traen.analytics.load_basis import LOAD_BASIS_DEFINITION

    hr = LOAD_BASIS_DEFINITION.split(" hr = ", 1)[1].split(", pace = ", 1)[0]
    assert hr.startswith("HR TRIMP")
    assert "Banister's on an observed HRmax" in hr and "LTHR variant" in hr and "hr_load_model" in hr


def test_no_hr_figure_means_no_hr_model(transformer):
    result = transformer.transform(
        _raw("running", distance=10000.0), {"resting_hr": REST, "max_hr_run": HRMAX}, fit_data=None
    )
    assert result.hr_load_score is None and result.hr_load_model is None
