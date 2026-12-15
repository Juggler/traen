"""Planned time-in-zone for one week.

Walks each endurance session's flattened bout list (the same flattener the
execution report uses), resolves every bout to a zone label in its
threshold-reference schema, and rolls the labels up to the 3-zone physiological
model through the one intensity table (:mod:`traen.intensity_domains`, session
stimulus W4a).

Resolution ladder per bout (mirrors the forecast estimator's philosophy):
  1. explicit zone label / percent-of-threshold / swim offset off CSS -> clean
     (an offset is a fraction only against a usable CSS: CSS pace /
     (CSS pace + offset); without one it falls to the steps below). A distance
     bout is timed at the fraction the plan write times it at, a zone label's
     by ``intensity_fraction`` (the open-bottom rule for Z1 and swim Recovery),
     so its minutes here are the minutes the write stored
  2. recovery/warmup/cooldown/technique with no intensity -> lowest zone, clean
     (their looseness is inherent, not an authoring gap)
  3. RPE -> the one RPE module's rule (traen.rpe.rated_bout_fraction), banded via
     the sport's default ref                              -> fallback
  4. open                                                 -> IF 0.65, fallback

A bout is timed by the plan write's rule (``forecast.estimator.bout_duration_hours``) at the
fraction above, a fallback's distance at its band's representative IF, on the sport's own speed
reference (a legacy target naming another sport's anchor names nothing, as validation's
TARGET_ANCHOR_WRONG_SPORT says). A swim rep on a send-off counts its swim, capped at its share of
the send-off, and the rest the clock leaves as a rest bout in the lowest band
(``estimator.send_off_rest_hours``, WORKLOG D178, E-S256); without a speed anchor nothing splits
the clock into swim and rest, so the share stays unresolved, as the prescription analysis leaves
it (the stored minutes still count it whole, E-S138). An HR fraction says nothing about speed
over ground, so a distance on an HR anchor is unresolved.

The flattener emits recovery segments as their own bouts AND mirrors them onto
the preceding work bout's recovery_seconds_after — we count the bouts and
deliberately ignore recovery_seconds_after to avoid double counting.

A session's unresolved minutes = estimated_duration_minutes minus what the
structure resolves; fallback+unresolved minutes above 15% of endurance volume
drop the section's confidence to "low".
"""

from __future__ import annotations

from traen.analytics.audit.common import SessionInputs, inputs_for, session_bouts, session_minutes
from traen.analytics.audit.constants import (
    DEFAULT_REFERENCE_FOR_SPORT,
    ENDURANCE_SPORTS,
    FALLBACK_BUDGET,
    LOOSE_INTENTS,
)
from traen.analytics.audit.models import (
    DistributionSection,
    SportDistribution,
    ZoneMinutes,
)
from traen.analytics.forecast.estimator import (
    DEFAULT_OPEN_IF,
    bout_duration_hours,
    implicit_rest,
    rpe_reading,
    send_off_rest_hours,
)
from traen.intensity_domains import DomainBand, band_at, base_zone_name, domain_bands
from traen.intensity_resolver import IntensityTarget, anchor_zone_key, intensity_fraction
from traen.plan.schema import WeekFile
from traen.schemas.interval_adherence import PlannedBout


def _band_representative_if(band: DomainBand) -> float:
    """A speed-representative IF for a band no prescription fixes a fraction in: a loose
    bout's bottom band, an RPE fallback's band, or a stored zone label the plan write
    cannot read (a lowercase name). A label it can read is timed as the write times it
    (:func:`_zone_fraction`).

    The arithmetic midpoint of a wide bottom band (swim Recovery = 0-85% of
    CSS -> 0.42) is far slower than anyone actually moves, which inflates
    distance->time badly; floor at the estimator's open-bout assumption.
    """
    lower = band.lower
    upper = band.upper
    mid = (lower + upper) / 2.0 if upper is not None else lower * 1.05
    return max(mid, DEFAULT_OPEN_IF)


class _Resolution:
    __slots__ = ("label", "schema_key", "band", "fallback", "fraction")

    def __init__(
        self, label: str, schema_key: tuple[str, str], band: DomainBand, fallback: bool, fraction: float | None = None
    ):
        self.label = label
        self.schema_key = schema_key
        self.band = band
        self.fallback = fallback
        # The prescribed fraction of the threshold, when the prescription fixes one (a zone
        # label the plan write reads, a percent, or an offset against CSS); None for a
        # fallback, which a distance bout is timed at its band's representative IF for.
        self.fraction = fraction


def _zone_fraction(bout: PlannedBout, profile: dict, zone_sets: dict) -> float | None:
    """A zone label's fraction of its anchor, read as a plan write times the bout
    (``intensity_fraction``): a bounded zone's midpoint, a sub-zone's third, an open top's
    lower bound, and a zone starting at 0 (Z1, swim Recovery) by the open-bottom rule (the
    bug hunt's BH-03, the owner's OD-10). So a distance bout's minutes here are the minutes
    the write stored for it. None for a label the write cannot read either (a stored
    lowercase name), which keeps its band's representative IF."""
    try:
        return intensity_fraction(IntensityTarget(zone=bout.intensity_zone, of=bout.intensity_of), profile, zone_sets)
    except (ValueError, KeyError):
        return None


def _offset_fraction(bout: PlannedBout, profile: dict, zone_sets: dict) -> float | None:
    """An offset bout's fraction of its anchor, or None without a usable anchor."""
    try:
        target = IntensityTarget(offset=bout.intensity_offset, of=bout.intensity_of)
        return intensity_fraction(target, profile, zone_sets)
    except (ValueError, KeyError):
        return None


def _resolve_zone(bout: PlannedBout, sport: str, zone_sets: dict, profile: dict) -> _Resolution:
    modes = (bout.intensity_zone, bout.intensity_percent, bout.intensity_offset)
    schema_key = None
    if bout.intensity_of and any(m is not None for m in modes):
        try:
            schema_key = anchor_zone_key(bout.intensity_of)
        except KeyError:
            pass  # an unknown reference reads the ladder below
    if schema_key is not None:
        bands = domain_bands(schema_key, zone_sets)
        if bout.intensity_zone is not None:
            # A sub-zone (Z2-high) counts in its zone, as the resolver reads it. The name is
            # matched whatever its case: the store holds legacy lowercase names (``z4``),
            # which the exact match the resolver uses would read as the easy fallback, hard
            # work counted as easy (kept until production's are counted, code-quality round 3).
            wanted = base_zone_name(bout.intensity_zone).lower()
            for band in bands:
                if band.name.lower() == wanted:
                    return _Resolution(band.name, schema_key, band, False, _zone_fraction(bout, profile, zone_sets))
        if bout.intensity_percent is not None:
            # percent is a whole number (106 = 106%); bands are threshold fractions.
            fraction = float(bout.intensity_percent) / 100.0
            band = band_at(bands, fraction)
            return _Resolution(band.name, schema_key, band, False, fraction)
        if bout.intensity_offset is not None:
            fraction = _offset_fraction(bout, profile, zone_sets)
            if fraction is not None:
                band = band_at(bands, fraction)
                return _Resolution(band.name, schema_key, band, False, fraction)

    default_key = DEFAULT_REFERENCE_FOR_SPORT[sport]
    bands = domain_bands(default_key, zone_sets)
    if bout.intent in LOOSE_INTENTS and bout.rpe_min is None and bout.rpe_max is None:
        band = bands[0]
        return _Resolution(band.name, default_key, band, False)

    # The one RPE module's rule, as the forecast reads it (W2a): a work bout of 20 min or
    # more on the session table, a shorter one on the bout table in the sport's zones.
    fraction = rpe_reading(bout, sport, profile, zone_sets)
    if_value = fraction if fraction is not None else DEFAULT_OPEN_IF
    band = band_at(bands, if_value)
    return _Resolution(band.name, default_key, band, True)


def _timed(bout: PlannedBout, sport: str, profile: dict, zone_sets: dict) -> list[tuple[_Resolution, float]]:
    """``bout`` resolved with its seconds, then the rest a swim send-off leaves after its swim as a
    rest bout of its own (the module docstring); empty when the bout cannot be timed."""
    res = _resolve_zone(bout, sport, zone_sets, profile)
    # A prescribed fraction times the speed reference; a fallback its band's representative IF.
    if_value = None if res.schema_key[1] == "heart_rate" else (
        res.fraction if res.fraction is not None else _band_representative_if(res.band))
    own = bout.model_copy(update={"intensity_of": None})  # the sport's own speed reference
    if bout.send_off_share_seconds is not None and bout_duration_hours(
            own.model_copy(update={"send_off_share_seconds": None}), if_value, profile, sport) is None:
        return []  # no pace splits the send-off's clock into swim and rest (the module docstring)
    hours = bout_duration_hours(own, if_value, profile, sport)
    if hours is None:
        return []
    timed = [(res, hours * 3600.0)]
    rest = send_off_rest_hours(bout, hours)
    if rest > 0:
        timed.append((_resolve_zone(implicit_rest(bout, rest), sport, zone_sets, profile), rest * 3600.0))
    return timed


def build_distribution_section(
    *, week: WeekFile, profile: dict, zone_sets: dict, inputs_of: SessionInputs | None = None,
) -> DistributionSection:
    """The week's planned minutes by zone, each session's on ``inputs_of(session)`` when given."""
    on = inputs_for(inputs_of, profile, zone_sets)
    zones_by_sport: dict[str, dict[str, float]] = {}
    rollup_by_sport: dict[str, dict[str, float]] = {}
    unresolved_by_sport: dict[str, float] = {}
    fallback_by_sport: dict[str, float] = {}
    excluded_minutes = 0.0
    approx_minutes = 0.0  # fallback-resolved + unresolved, clamped per session
    endurance_planned = 0.0
    notes: list[str] = []

    for session in week.sessions:
        est_minutes = session_minutes(session)
        if session.sport not in ENDURANCE_SPORTS:
            excluded_minutes += est_minutes
            continue
        endurance_planned += est_minutes
        bouts = session_bouts(session)
        if not bouts:
            unresolved_by_sport[session.sport] = unresolved_by_sport.get(session.sport, 0.0) + est_minutes
            approx_minutes += est_minutes
            continue

        resolved_minutes = 0.0
        fallback_in_session = 0.0
        session_profile, session_zones = on(session)
        for bout in bouts:
            # A bout that cannot be timed adds nothing: it surfaces in the session's unresolved gap below.
            for res, seconds in _timed(bout, session.sport, session_profile, session_zones):
                minutes = seconds / 60.0
                resolved_minutes += minutes
                if res.fallback:
                    fallback_in_session += minutes
                zones = zones_by_sport.setdefault(session.sport, {})
                zones[res.label] = zones.get(res.label, 0.0) + minutes
                rollup = rollup_by_sport.setdefault(session.sport, {})
                key = res.band.domain
                rollup[key] = rollup.get(key, 0.0) + minutes

        fallback_by_sport[session.sport] = fallback_by_sport.get(session.sport, 0.0) + fallback_in_session
        gap = max(0.0, est_minutes - resolved_minutes)
        if gap > 0.5:
            unresolved_by_sport[session.sport] = unresolved_by_sport.get(session.sport, 0.0) + gap
        # A structure can resolve to more minutes than the session's own
        # estimate; the approximation share it contributes is still capped by
        # what was planned.
        approx_minutes += min(est_minutes, fallback_in_session + gap)

    sports: list[SportDistribution] = []
    for sport in ENDURANCE_SPORTS:
        if sport not in zones_by_sport and sport not in unresolved_by_sport:
            continue
        rollup = rollup_by_sport.get(sport, {})
        sports.append(SportDistribution(
            sport=sport,
            zones=[
                ZoneMinutes(zone=z, minutes=round(m, 1))
                for z, m in sorted(zones_by_sport.get(sport, {}).items())
            ],
            low_minutes=round(rollup.get("low", 0.0), 1),
            mid_minutes=round(rollup.get("mid", 0.0), 1),
            high_minutes=round(rollup.get("high", 0.0), 1),
            unresolved_minutes=round(unresolved_by_sport.get(sport, 0.0), 1),
            fallback_minutes=round(fallback_by_sport.get(sport, 0.0), 1),
        ))

    low = sum(s.low_minutes for s in sports)
    mid = sum(s.mid_minutes for s in sports)
    high = sum(s.high_minutes for s in sports)
    resolved_total = low + mid + high

    shares: dict[str, float] | None = None
    if resolved_total > 0:
        shares = {
            "low": round(low / resolved_total, 3),
            "mid": round(mid / resolved_total, 3),
            "high": round(high / resolved_total, 3),
        }

    confidence = "ok"
    if endurance_planned > 0 and approx_minutes / endurance_planned > FALLBACK_BUDGET:
        confidence = "low"
        notes.append(
            f"{approx_minutes:.0f} of {endurance_planned:.0f} endurance minutes resolved via "
            "RPE/open fallback or not resolvable — zone shares are approximate."
        )

    return DistributionSection(
        sports=sports,
        low_share=shares["low"] if shares else None,
        mid_share=shares["mid"] if shares else None,
        high_share=shares["high"] if shares else None,
        excluded_minutes=round(excluded_minutes, 1),
        confidence=confidence,
        notes=notes,
    )
