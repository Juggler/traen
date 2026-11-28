"""What a running-dynamics number licenses (gap 16, consuming gap 8's package).

**Why this lives in gap 8's package rather than a new one.** Gap 8 asks "is the
number that IS present a reading of the thing it claims to be", and publishes the
answer beside the value. That is exactly the question gap 16 has about cadence,
ground contact and vertical oscillation, so this consumes `validity/` rather than
growing a parallel vocabulary next to it. Gap 16 owns no store and no column; it
owns this statement and the doctrine paragraph it supports.

**The live failure this exists to prevent, measured 2026-08-15.** An athlete
record claimed gait symmetry as "objectively confirmed" from a ground-contact
balance reading, and later read a run-to-run change in it as a recovery sign.
Those were careful, useful sentences resting on a signal whose actual state was:

- the balance field was present on a few percent of the athlete's runs, all of
  them recent, so **there was no earlier baseline to compare with**;
- ground contact time and vertical oscillation were present on about one run in
  eight, while cadence and stride length, which the watch derives from the wrist
  alone, were present on nearly all;
- another athlete had **none** of the sensor-dependent fields across years of runs.

So the series is not a continuous record, and a comparison between two runs may
be comparing an observation against an absence. Nothing said so.

**What this module refuses to do, and it is gap 16's whole refusal.** It does not
identify a technical fault, and nothing else in this system does either. These
columns describe *how the athlete moved*; naming what is wrong with how he moved
is an assessment, and an assessment enters from a person — the athlete, the
coach, or an outside analysis the athlete obtained — never from a device column.
Computing a fault here would be gap 1's `readiness` conflation in a new unit.

**And no error term is invented.** Nothing in this system has established a
test-retest error for these fields, so a difference between two runs is not
established as a real change — gap 6's distinction, stated rather than modelled.
"""

from __future__ import annotations

from traen.schemas.validity import TechnicalReadContext, ValidityState

#: Fields the watch derives from the wrist alone — near-universal in the archive.
_WRIST_DERIVED = ("avg_cadence", "max_cadence", "avg_stride_length_cm", "steps")

#: Fields requiring a capable external sensor (running-dynamics pod / HRM-Pro).
#: Present on a minority of runs for one athlete and on none for the other.
_SENSOR_DEPENDENT = (
    "avg_gct_ms",
    "gct_balance_pct",
    "avg_vertical_oscillation_cm",
    "avg_vertical_ratio_pct",
)

_STATEMENT = (
    "These are movement OUTPUTS, not a technical assessment: they say how the athlete moved and "
    "they do not identify a fault. Nothing in this system computes a technical fault, and a form "
    "or equipment judgement enters only from the athlete, from your own observation, or from an "
    "outside assessment the athlete obtained."
)

_SENSOR_CAVEAT = (
    " {names} require an external sensor the athlete wears on some sessions and not others, so "
    "this is not a continuous series - a difference against another session may be a difference "
    "in whether the sensor was worn. No test-retest error has been established for these fields "
    "on this athlete, so a change between two sessions is not established as a real change."
)

_HUMAN = {
    "avg_gct_ms": "ground contact time",
    "gct_balance_pct": "ground contact balance",
    "avg_vertical_oscillation_cm": "vertical oscillation",
    "avg_vertical_ratio_pct": "vertical ratio",
}


def technical_read_context(present: dict[str, object]) -> TechnicalReadContext | None:
    """What this activity's technical columns do and do not license.

    ``present`` is the field-name → value mapping for the running-dynamics
    columns on one activity; ``None`` values count as absent. Returns None when
    the activity carries none of them — an activity with no technical output has
    no technical question, the same shape `hr_provenance` uses for HR.
    """
    have = {k for k, v in present.items() if v is not None}
    if not have:
        return None

    sensor_fields = sorted(have & set(_SENSOR_DEPENDENT))
    statement = _STATEMENT
    if sensor_fields:
        names = ", ".join(_HUMAN.get(f, f) for f in sensor_fields)
        statement += _SENSOR_CAVEAT.format(names=names.capitalize())

    return TechnicalReadContext(
        wrist_derived=sorted(have & set(_WRIST_DERIVED)),
        sensor_dependent=sensor_fields,
        # A sensor-dependent field is caveated; a wrist-derived one still carries
        # the "output, not assessment" statement, which is the load-bearing half.
        state=ValidityState.OBSERVED_CAVEATED if sensor_fields else ValidityState.OBSERVED_TRUSTED,
        statement=statement,
    )
