"""Gap 8 — sensor validity: provenance, the mix sentence, and the grade share.

The statements are asserted as STRINGS, not just as types. Gap 6's coverage
model was correct while its CLI printed the wrong label, and the whole value of
this gap is in what the sentence says.
"""

from __future__ import annotations

import pytest

from traen.analytics.validity import (
    grade_context,
    hr_dropout,
    hr_provenance,
    hr_source_mix,
    technical_read_context,
)
from traen.analytics.validity.grade import _MIN_SAMPLES
from traen.enums import HrSource
from traen.schemas.strap_hr import StrapHr
from traen.schemas.validity import ValidityState
from traen.transformers.domain_classifier import DECOUPLING_MIN_PAIRS_PER_HALF

# --------------------------------------------------------------------------
# Provenance
# --------------------------------------------------------------------------


def test_no_hr_has_no_provenance_question():
    """A strength session without HR is not a provenance failure."""
    assert hr_provenance(None, has_hr=False) is None
    assert hr_provenance(HrSource.WRIST_OPTICAL, has_hr=False) is None


def test_a_run_its_strap_measured_part_of_says_which_part():
    """The minutes and that the rest counts nowhere; the figures only where the run has none of its own."""
    strap = StrapHr(measured_s=2880, timer_s=3660, avg=141, max=152, speed_ratio=1.01)
    part = hr_provenance(HrSource.PAIRED_SENSOR, has_hr=False, strap=strap)
    assert part.state is ValidityState.OBSERVED_CAVEATED
    assert "48 of 61 min" in part.statement and "averaged 141 bpm and reached 152" in part.statement
    whole = hr_provenance(HrSource.PAIRED_SENSOR, has_hr=True, strap=strap)
    assert whole.state is ValidityState.OBSERVED_TRUSTED
    assert "48 of 61 min" in whole.statement and "141" not in whole.statement
    none = StrapHr(measured_s=0, timer_s=3660, avg=None, max=None, speed_ratio=None)
    assert "none of the run's 61 min" in hr_provenance(None, has_hr=False, strap=none).statement


@pytest.mark.parametrize(
    ("source", "state"),
    [
        (HrSource.PAIRED_SENSOR, ValidityState.OBSERVED_TRUSTED),
        (HrSource.WRIST_OPTICAL, ValidityState.OBSERVED_CAVEATED),
        (HrSource.UNKNOWN, ValidityState.UNCLASSIFIED),
        (None, ValidityState.UNCLASSIFIED),
    ],
)
def test_every_source_maps_to_a_state(source, state):
    prov = hr_provenance(source, has_hr=True)
    assert prov.state is state
    assert prov.source is source
    assert prov.statement


def test_null_is_served_not_omitted():
    """The defect this design exists to prevent.

    The MCP read layer strips ``None`` from a tool response. A nullable
    "is this trustworthy" field therefore vanishes exactly when the answer is
    "nobody knows" — which, measured on 2026-08-09, is 99 % of this archive. The
    judgement must survive that filter.
    """
    prov = hr_provenance(None, has_hr=True)
    served = prov.model_dump(mode="json", exclude_none=True)
    assert served not in (None, {}, [])
    assert served["state"] == "unclassified"
    # `source` is legitimately absent; the STATE is what must not be.
    assert "source" not in served


def test_unclassified_is_not_a_negative_finding():
    """It must not be readable as "wrist optical" or as "no strap"."""
    statement = hr_provenance(None, has_hr=True).statement
    assert "Not a negative finding" in statement
    assert "not evidence of a wrist sensor" in statement
    assert "not evidence of a strap" in statement


def test_paired_sensor_does_not_claim_chest_strap():
    """The sentence the WP47 science pre-review wrote (section 7): the FIT cannot tell a strap from an
    armband; the armband's +/-20 bpm was measured against a chest strap, not ECG (E-S72); and the strap's own
    documented failure, the dry-electrode start, is named (E-S60, E-S61)."""
    provenance = hr_provenance(HrSource.PAIRED_SENSOR, has_hr=True)
    assert provenance.state is ValidityState.OBSERVED_TRUSTED
    assert provenance.statement == (
        "HR came from a paired external sensor: a chest strap or an optical armband, which the FIT cannot tell "
        "apart. A chest strap agrees closely with ECG once its electrodes are wet, but it can read too high, too "
        "low or erratically in the first minutes on dry skin or with static from a synthetic shirt. A validated "
        "optical armband ran to about +/-20 bpm against a chest strap. Treat it as evidence, not as exact, and "
        "check an early stretch against pace or power."
    )
    assert "against ECG" not in provenance.statement


def test_wrist_optical_is_served_not_suppressed():
    """The owner's rule and gap 6's lesson: flag it, never drop it."""
    statement = hr_provenance(HrSource.WRIST_OPTICAL, has_hr=True).statement
    assert "Use the HR" in statement
    assert "candidate explanation" in statement


# --------------------------------------------------------------------------
# The cross-session mix — the sentence the 2026-08-08 report needed
# --------------------------------------------------------------------------


def test_mix_is_silent_when_every_session_shares_one_KNOWN_sensor():
    assert hr_source_mix([HrSource.WRIST_OPTICAL] * 5) is None
    assert hr_source_mix([HrSource.PAIRED_SENSOR] * 2) is None


def test_mix_is_silent_on_a_single_session():
    assert hr_source_mix([HrSource.WRIST_OPTICAL]) is None
    assert hr_source_mix([]) is None


def test_mix_speaks_when_sensors_differ():
    note = hr_source_mix([HrSource.WRIST_OPTICAL] * 4 + [None] * 8)
    assert note is not None
    assert "12 sessions" in note
    assert "8 unclassified" in note
    assert "4 wrist optical" in note
    assert "not interchangeable measurements" in note


def test_mix_speaks_when_NOTHING_is_known():
    """All-unclassified is not the same as all-the-same, and must not be silent:
    it is the state of one athlete's entire archive."""
    note = hr_source_mix([None] * 9)
    assert note is not None
    assert "9 unclassified" in note
    assert "not evidence of a physiological change" in note


# --------------------------------------------------------------------------
# Grade context
# --------------------------------------------------------------------------


def _ramp(n: int, per_sample: float, start: float = 10.0) -> list[float]:
    return [start + i * per_sample for i in range(n)]


#: Bins per half of the made-up activities: 25 min at 5 s, so a whole one (50 min) clears the floor.
_HALF = 300
_TOP = 10.0 + 0.5 * _HALF  # where a half's 0.5 m-per-bin climb from 10 m ends


def test_no_altitude_channel_says_nothing():
    assert grade_context(None) is None
    assert grade_context([]) is None


def test_too_few_samples_says_nothing():
    """A caveat nobody can support is worse than silence."""
    assert grade_context(_ramp(50, 0.5)) is None


def test_the_sample_floor_is_the_decoupling_floor_in_5_s_bins():
    """The caveat qualifies a decoupling figure, which needs DECOUPLING_MIN_PAIRS_PER_HALF 1 Hz pairs
    per half: 2 x 1,200 s over 5 s bins is 480 bins, and the floor moves with the writer's."""
    assert _MIN_SAMPLES == 2 * DECOUPLING_MIN_PAIRS_PER_HALF // 5 == 480
    assert grade_context([10.0] * (_MIN_SAMPLES - 1)) is None
    assert grade_context([10.0] * _MIN_SAMPLES) is not None


def test_flat_activity_rules_gradient_out():
    ctx = grade_context([10.0] * (2 * _HALF))
    assert ctx is not None
    assert "effectively flat" in ctx.statement
    assert "does not explain" in ctx.statement


def test_late_climb_warns_against_reading_fatigue():
    ctx = grade_context([10.0] * _HALF + _ramp(_HALF, 0.5))
    assert ctx.second_half_climb_share == pytest.approx(1.0)
    assert "terrain rather than fatigue" in ctx.statement


def test_early_climb_says_the_drift_is_UNDERstated():
    """The direction matters: an easier second half biases drift downward, so a
    reading there understates. Reporting only the inflating direction would make
    the caveat a one-way ratchet."""
    ctx = grade_context(_ramp(_HALF, 0.5) + [_TOP] * _HALF)
    assert ctx.second_half_climb_share == pytest.approx(0.0)
    assert "understates rather than overstates" in ctx.statement


def test_balanced_climb_rules_gradient_out_between_halves():
    middle = 10.0 + 0.4 * _HALF
    ctx = grade_context(_ramp(_HALF, 0.4) + [middle] + _ramp(_HALF - 1, 0.4, start=middle))
    assert 0.35 < ctx.second_half_climb_share < 0.65
    assert "comparably graded" in ctx.statement


def test_the_statement_always_names_what_the_metric_cannot_see():
    for altitude in ([10.0] * (2 * _HALF), [10.0] * _HALF + _ramp(_HALF, 0.5), _ramp(2 * _HALF, 0.3)):
        assert "blind to gradient" in grade_context(altitude).statement


def test_share_is_invariant_to_the_channels_absolute_scale():
    """The property the whole design rests on.

    Gap 7 measured the stored elevation columns against these same 5 s streams
    at 0.62x for one athlete and 0.23x for the other, and gap 8's census found
    ascent no better (0.627 / 0.285). Absolute metres off this channel are not a
    cross-athlete quantity — a SHARE over one stream is, because a
    multiplicative scale factor cancels. If this ever fails, the reported number
    has become a per-athlete artefact and must be withdrawn, not rescaled.
    """
    profile = _ramp(240, 0.4) + _ramp(360, 0.15, start=106.0)
    baseline = grade_context(profile).second_half_climb_share
    for factor in (0.285, 0.535, 0.627, 2.0):
        scaled = grade_context([a * factor for a in profile]).second_half_climb_share
        assert scaled == pytest.approx(baseline)


def test_a_flat_run_does_not_divide_by_a_tiny_denominator():
    """Sensor noise on a flat course must not produce a confident share."""
    noise = [10.0, 10.02, 9.99, 10.01] * (_HALF // 2)
    ctx = grade_context(noise)
    assert "effectively flat" in ctx.statement


# --------------------------------------------------------------------------
# HR dropout (gap 8 §2.3, adjudicated on §2.6's corpus)
# --------------------------------------------------------------------------


def _stream(hr_values, n=40):
    """`n` samples of HR, padded with a plausible working HR."""
    return list(hr_values) + [140.0] * (n - len(hr_values))


def test_no_second_signal_means_SILENCE_not_a_clean_bill():
    """The whole point of §2.6: without an independent signal, nothing was checked.

    Reporting "no dropout" from HR alone would claim an adjudication that did not
    happen — and 40 bpm on a rest day is a real reading, not a fault.
    """
    assert hr_dropout(_stream([40.0] * 40), has_hr=True, step_s=5) is None
    assert hr_dropout(_stream([40.0] * 40), has_hr=True, power=[None] * 40, speed=None, step_s=5) is None


def test_sustained_low_hr_at_working_power_is_a_dropout():
    hr = [40.0] * 20 + [140.0] * 20
    power = [200.0] * 40
    out = hr_dropout(hr, power=power, has_hr=True, step_s=5)
    assert out is not None
    assert out.adjudicated_by == "power"
    assert out.longest_run_seconds == 100
    assert out.affected_samples == 20
    assert out.working_samples == 40


def test_a_stray_sample_is_not_a_dropout():
    """The archive's episodes are 5-20 s or 27-38 min. A 10 s blip is the former."""
    hr = [40.0, 40.0] + [140.0] * 38
    assert hr_dropout(hr, power=[200.0] * 40, has_hr=True, step_s=5) is None


def test_low_hr_while_NOT_working_is_not_a_dropout():
    """A stop, a walk break or a coasting descent has a real low HR.

    This is the finding that inverted §2.3: without conditioning on the second
    signal the rule fires on 46 of 60 runs, and those firings are real.
    """
    hr = [40.0] * 20 + [140.0] * 20
    power = [0.0] * 20 + [200.0] * 20
    assert hr_dropout(hr, power=power, has_hr=True, step_s=5) is None


def test_walking_does_not_count_as_running():
    """2.5 m/s is the floor; 1.5 m/s is a walk and a low HR there is real."""
    hr = [40.0] * 20 + [140.0] * 20
    assert hr_dropout(hr, speed=[1.5] * 40, has_hr=True, step_s=5) is None
    out = hr_dropout(hr, speed=[3.0] * 40, has_hr=True, step_s=5)
    assert out is not None and out.adjudicated_by == "speed"


def test_power_is_preferred_over_speed_when_both_exist():
    """Speed on an indoor ride comes from the same unit that reports the HR."""
    hr = [40.0] * 20 + [140.0] * 20
    out = hr_dropout(hr, power=[200.0] * 40, speed=[3.0] * 40, has_hr=True, step_s=5)
    assert out is not None and out.adjudicated_by == "power"


def test_the_run_must_be_UNBROKEN_to_fire():
    """Ten separate 10 s blips are not one broken sensor."""
    hr = []
    for _ in range(10):
        hr += [40.0, 40.0, 140.0, 140.0]
    assert hr_dropout(hr, has_hr=True, power=[200.0] * len(hr), step_s=5) is None


def test_the_statement_says_nothing_was_corrected():
    """Silently repairing avg_hr would put a computed value where an observation is claimed."""
    out = hr_dropout([40.0] * 20 + [140.0] * 20, power=[200.0] * 40, has_hr=True, step_s=5)
    assert out is not None
    assert "has been corrected" in out.statement
    assert "interpolat" in out.statement
    assert out.state is ValidityState.OBSERVED_CAVEATED


def test_step_s_scales_the_duration_floor():
    """Four samples at 30 s each is 2 minutes and DOES fire; at 5 s it is 20 s and does not."""
    hr = [40.0] * 4 + [140.0] * 36
    assert hr_dropout(hr, power=[200.0] * 40, has_hr=True, step_s=5) is None
    out = hr_dropout(hr, power=[200.0] * 40, has_hr=True, step_s=30)
    assert out is not None and out.longest_run_seconds == 120


def test_an_activity_with_NO_hr_is_absence_not_a_dropout():
    """The trap the first production replay found, pinned.

    A bike computer with no HR sensor connected records the channel as zeros
    rather than nulls. That fired on 313 activities of which 311 were this —
    every one carrying `avg_hr IS NULL`. Absence is `hr_provenance`'s subject.
    """
    dead = [0.0] * 40
    assert hr_dropout(dead, has_hr=False, power=[200.0] * 40, step_s=5) is None


def test_a_wholly_dead_channel_is_absence_even_with_a_stored_avg_hr():
    """Guard 2, independent of the summary column.

    Guard 1 trusts `avg_hr`; this one only trusts the stream, so a spurious
    summary value over a dead channel cannot resurrect the false positive.
    """
    dead = [0.0] * 40
    assert hr_dropout(dead, has_hr=True, power=[200.0] * 40, step_s=5) is None


def test_the_two_real_production_dropouts_still_fire_through_both_guards():
    """81 % and 67 % implausible with a valid remainder — the shape that survives.

    Modelled on 2025-10-04 (452 of 558 working samples) so the guards are pinned
    against the cases they must NOT eat.
    """
    hr = [40.0] * 452 + [140.0] * 106
    out = hr_dropout(hr, has_hr=True, power=[200.0] * 558, step_s=5)
    assert out is not None
    assert out.affected_samples == 452
    assert out.working_samples == 558


# --------------------------------------------------------------------------
# Technical read context (gap 16)
# --------------------------------------------------------------------------


def test_an_activity_with_no_technical_columns_says_nothing():
    """A swim carries none of these — and 412 of them exist in the archive."""
    assert technical_read_context({"avg_gct_ms": None, "avg_cadence": None}) is None


def test_the_statement_refuses_to_name_a_fault():
    """Gap 16's whole refusal: nothing in this system computes a technical fault."""
    out = technical_read_context({"avg_cadence": 162.0})
    assert out is not None
    assert "do not identify a fault" in out.statement
    assert "outside assessment" in out.statement


def test_a_sensor_dependent_field_carries_the_continuity_caveat():
    """gct_balance is present on 19 of 805 runs, all since 2026-07-01."""
    out = technical_read_context({"gct_balance_pct": 49.74, "avg_cadence": 162.0})
    assert out is not None
    assert out.sensor_dependent == ["gct_balance_pct"]
    assert out.wrist_derived == ["avg_cadence"]
    assert "not a continuous series" in out.statement
    assert "test-retest error" in out.statement
    assert out.state is ValidityState.OBSERVED_CAVEATED


def test_wrist_only_fields_do_not_claim_a_sensor_caveat_they_do_not_need():
    """Cadence and stride are on ~800 of 805 runs — caveating them would be noise."""
    out = technical_read_context({"avg_cadence": 162.0, "avg_stride_length_cm": 105.0})
    assert out is not None
    assert out.sensor_dependent == []
    assert "not a continuous series" not in out.statement
    assert out.state is ValidityState.OBSERVED_TRUSTED


# --------------------------------------------------------------------------
# Grade context on the derived grade channel (#319)
# --------------------------------------------------------------------------


def _grade_for(altitude: list[float]) -> list[float | None]:
    """The stream's own derivation over the same bins: 5 s at 2 m/s, 10 m each."""
    from traen.transformers.stream_builder import derive_grade

    return derive_grade(altitude, [10.0 * i for i in range(len(altitude))])


def test_a_grade_channel_turns_the_caveat_into_a_measurement():
    """Flat first half, a 5 % climb in the second: the statement carries the
    two half means — a measurement — the basis says so, and the polarity is
    the share path's: a late climb inflates positive drift."""
    altitude = [10.0] * _HALF + _ramp(_HALF, 0.5)
    ctx = grade_context(altitude, _grade_for(altitude))
    assert ctx.basis == "grade_channel"
    assert ctx.first_half_mean_grade_pct == pytest.approx(0.0, abs=0.2)
    assert ctx.second_half_mean_grade_pct == pytest.approx(5.0, abs=0.3)
    assert ctx.second_half_climb_share == pytest.approx(1.0)
    assert "blind to gradient" in ctx.statement
    assert "+5.0 %" in ctx.statement and "grade channel" in ctx.statement
    assert "terrain rather than fatigue" in ctx.statement


def test_an_easier_second_half_reads_understated_on_the_grade_basis():
    """The other direction is measured too: a late descent biases the drift
    downward and the statement says so — never a one-way ratchet."""
    altitude = _ramp(_HALF, 0.5) + [_TOP - 0.5 * i for i in range(_HALF)]
    ctx = grade_context(altitude, _grade_for(altitude))
    assert ctx.basis == "grade_channel"
    assert ctx.second_half_mean_grade_pct < ctx.first_half_mean_grade_pct
    assert "understates rather than overstates" in ctx.statement


def test_comparable_halves_on_the_grade_basis():
    altitude = _ramp(2 * _HALF, 0.3)  # one steady 3 % climb throughout
    ctx = grade_context(altitude, _grade_for(altitude))
    assert ctx.basis == "grade_channel"
    assert abs(ctx.second_half_mean_grade_pct - ctx.first_half_mean_grade_pct) < 1.0
    assert "comparably graded" in ctx.statement


def test_without_a_grade_channel_the_share_basis_is_kept():
    """A row whose distance channel cannot support a slope keeps the caveat it
    had, and says so through `basis` rather than through a missing number."""
    ctx = grade_context([10.0] * _HALF + _ramp(_HALF, 0.5))
    assert ctx.basis == "climb_share"
    assert ctx.first_half_mean_grade_pct is None and ctx.second_half_mean_grade_pct is None
    assert "terrain rather than fatigue" in ctx.statement


def test_a_thin_grade_channel_falls_back_to_the_share():
    """A handful of grade bins is not a half-mean: with too few present samples
    in a half the reading is the share's."""
    altitude = [10.0] * _HALF + _ramp(_HALF, 0.5)
    ctx = grade_context(altitude, [None] * (2 * _HALF - 10) + [5.0] * 10)
    assert ctx.basis == "climb_share"


def test_a_flat_run_stays_flat_with_a_grade_channel():
    altitude = [10.0, 10.02, 9.99, 10.01] * (_HALF // 2)
    ctx = grade_context(altitude, _grade_for(altitude))
    assert "effectively flat" in ctx.statement
    assert ctx.basis == "grade_channel"
    assert ctx.first_half_mean_grade_pct == pytest.approx(0.0, abs=0.1)
