"""HR provenance, served with what it licenses (gap 8 §2.2).

The value has been on the row since 2026-07-31 and reaches the agent surface as
a bare enum string. Three things were wrong with that and all three are fixed
here.

**A bare enum makes the reader supply the sports science.** `"wrist_optical"` is
only useful to someone who already knows that optical HR degrades with intensity
and arm movement. The repo's convention is that semantics travel with the thing
(a tool's docstring reaches every agent verbatim); a value's semantics should
too.

**NULL vanished.** The MCP layer strips `None`, so an unclassified activity
served no provenance field at all and the reader could not tell "nobody looked"
from "not applicable". Measured on 2026-08-09: `hr_source` is set on **7 of 2109**
activities for one athlete and **0 of 742** for the other, so the vanishing case
was the overwhelming majority and the labelled case was four recent runs.

**Provenance matters when sessions are COMPARED, not when one is read.** One
activity's sensor is nearly useless on its own. The failure that prompted this
gap was a cross-session read — a drift number on one run, interpreted against an
athlete's normal — so `hr_source_mix` exists to put one sentence on any list of
sessions saying how many sensors are in it.
"""

from __future__ import annotations

from collections.abc import Iterable

from traen.enums import HrSource
from traen.schemas.strap_hr import StrapHr
from traen.schemas.validity import HrProvenance, ValidityState

#: What each source licenses. Deliberately prose, deliberately no percentage —
#: see `traen/schemas/validity.py` ("Why there is no score") on why an error figure is not
#: shippable here.
_STATEMENTS: dict[HrSource, tuple[ValidityState, str]] = {
    # The WP47 science pre-review's sentence (section 7). The +/-20 bpm is Muggeridge 2021's Polar OH1, measured
    # against a Polar H10 chest strap, not ECG (E-S72); a strap agrees closely with ECG under controlled
    # conditions (E-S61) but reads high, low or erratically on dry electrodes or with static at the start (E-S60).
    HrSource.PAIRED_SENSOR: (
        ValidityState.OBSERVED_TRUSTED,
        "HR came from a paired external sensor: a chest strap or an optical armband, which the FIT cannot tell "
        "apart. A chest strap agrees closely with ECG once its electrodes are wet, but it can read too high, too "
        "low or erratically in the first minutes on dry skin or with static from a synthetic shirt. A validated "
        "optical armband ran to about +/-20 bpm against a chest strap. Treat it as evidence, not as exact, and "
        "check an early stretch against pace or power.",
    ),
    HrSource.WRIST_OPTICAL: (
        ValidityState.OBSERVED_CAVEATED,
        "HR came from the watch's wrist optical sensor. It is well behaved at low intensity "
        "and degrades exactly where it matters most - vigorous effort with arm movement, "
        "where cadence lock and dropouts are common. Use the HR, but do not attribute a "
        "high-intensity reading, a drift figure or a zone distribution to physiology "
        "without saying the sensor is a candidate explanation.",
    ),
    HrSource.UNKNOWN: (
        ValidityState.UNCLASSIFIED,
        "The FIT was read and did not identify an HR sensor. This is not a negative finding "
        "and must not be read as wrist optical.",
    ),
}

_UNCLASSIFIED = (
    "Sensor unclassified - this activity was recorded before FIT device parsing, or was "
    "self-reported, so nothing was inspected. Not a negative finding: it is not evidence "
    "of a wrist sensor, and it is not evidence of a strap. Treat HR-derived conclusions on "
    "this session as provisional, and do not read a difference against a session whose "
    "sensor IS known as a physiological difference."
)


#: What reads the seconds the strap rule discarded, and what does not.
_STRAP_REST = (
    "What the watch recorded for the rest (its wrist sensor, or the strap while its contact was poor or had just "
    "come back) was discarded, not repaired: it counts in no average, maximum, lap, zone, drift or trend here. "
    "Garmin's own training effect still counts it."
)


def _strap_provenance(source: HrSource | None, strap: StrapHr, *, whole: bool) -> HrProvenance:
    """A run whose recording says what its strap measured: the minutes, and with too few for a figure of the
    ``whole`` run, the figures of those minutes, which stand nowhere else."""
    if not strap.measured_s:
        said = f"The chest strap measured none of the run's {round(strap.timer_s / 60)} min with good skin contact."
    else:
        said = (f"HR is the chest strap's, {strap.minutes}: the seconds it measured with good skin contact, live or "
                "among the beats it stored itself.")
        if not whole:
            said += (f" Too few for an average of the run: over them it averaged {strap.avg} bpm and reached "
                     f"{strap.max}.")
    state = ValidityState.OBSERVED_TRUSTED if whole else ValidityState.OBSERVED_CAVEATED
    return HrProvenance(source=source, state=state, statement=f"{said} {_STRAP_REST}")


def hr_provenance(source: HrSource | None, *, has_hr: bool, strap: StrapHr | None = None) -> HrProvenance | None:
    """The provenance judgement for one activity, or None when there is no HR.

    An activity with no heart rate has no provenance question — a strength
    session without HR is not a provenance failure, and saying nothing is
    cheaper than saying "not applicable" on every row. ``strap`` is what a run's
    recording says its strap measured (``strap_hr_of``), and answers alone: a run
    can hold measured minutes and no figure of the whole.
    """
    if strap is not None:
        return _strap_provenance(source, strap, whole=has_hr)
    if not has_hr:
        return None
    if source is None:
        return HrProvenance(
            source=None, state=ValidityState.UNCLASSIFIED, statement=_UNCLASSIFIED
        )
    state, statement = _STATEMENTS[source]
    return HrProvenance(source=source, state=state, statement=statement)


def hr_source_mix(sources: Iterable[HrSource | None]) -> str | None:
    """One sentence describing the sensor mix across several sessions.

    ``sources`` is the per-activity `hr_source` for activities that HAVE heart
    rate; the caller filters. Returns None when there is nothing worth saying —
    fewer than two sessions, or every session sharing one known source.

    This is the sentence the 2026-08-08 report needed. A drift figure compared
    against "the athlete's normal" is comparing one labelled session against a
    baseline of unlabelled ones, and the comparison is only as good as the
    assumption that the sensor did not change.
    """
    counts: dict[str, int] = {}
    for src in sources:
        key = src.value if src is not None else "unclassified"
        counts[key] = counts.get(key, 0) + 1
    total = sum(counts.values())
    if total < 2 or len(counts) == 1 and "unclassified" not in counts:
        return None
    parts = ", ".join(f"{n} {name.replace('_', ' ')}" for name, n in sorted(counts.items()))
    if len(counts) == 1:
        return (
            f"HR sensor across these {total} sessions: {parts}. Nothing was inspected on any "
            f"of them, so a between-session HR difference here is not evidence of a "
            f"physiological change."
        )
    return (
        f"HR sensor across these {total} sessions: {parts}. These are not interchangeable "
        f"measurements - compare HR between them only with the sensor difference stated."
    )
