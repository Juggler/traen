"""One intensity-domain table per sport (session stimulus W4a, decision D4).

Each sport's intensity domains come from its **served zone system**: the athlete's
own zone set where one is declared, else :mod:`traen.zone_defaults`. This module
maps every zone of every served zone set to exactly two things:

- its **domain** in the three-zone model (``low`` / ``mid`` / ``high``), which
  the audit's distribution section rolls planned minutes up to; and
- its **label**, the product label a session's work in that zone reads as
  (``endurance`` / ``tempo`` / ``threshold`` / ``vo2max`` / ``sprint``).

It is the ONE table. The executed band reader
(:mod:`traen.transformers.bout_detector`), the audit's distribution section
(:mod:`traen.analytics.audit.distribution`) and the plan-side prescription
analysis all read it; before W4a the band reader used one generic ratio table for
every sport (tempo from 0.82, threshold 0.95-1.05) and the audit a separate
``THREE_ZONE_ROLLUP``, and the two disagreed (the doc's P3).

**Bounds are not restated here.** They live in the zone set (the athlete's, or
:mod:`traen.zone_defaults`), as fractions of the sport's upper anchor, and are
read as half-open bands ``[lower, upper)`` so a published gap such as Coggan's
75/76 leaves no hole. The table carries only the two columns keyed by zone name,
so an athlete's zone set with moved bounds keeps its domains and labels.

Two rules sit beside the table, in the band reader, and do not live here: below
the lower boundary (the individual LT1 anchor, else its labelled proxy) a sample
is ``easy`` whatever zone it falls in, and a bout of at most 15 s peaking above
1.20 of the anchor is a sprint (the structural sprint rule). "Recovery" is never
a zone label: it is decided by the volume gate (duration, load, minutes above the
lower boundary) in :mod:`traen.transformers.domain_classifier`.

This is a leaf: it imports only :mod:`traen.zone_defaults` (which imports
nothing from ``traen``), so every layer — ``schemas`` included — may import it.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from types import MappingProxyType
from typing import Literal

from pydantic import BaseModel, ConfigDict

from traen.zone_defaults import get_defaults

IntensityDomain = Literal["low", "mid", "high"]
IntensityLabel = Literal["endurance", "tempo", "threshold", "vo2max", "sprint"]

#: A served zone system's key, as :mod:`traen.zone_defaults` names it:
#: ``(sport, metric)`` with metric ``power`` / ``heart_rate`` / ``pace``.
ZoneSchemaKey = tuple[str, str]

#: Every label, low to high.
INTENSITY_LABELS: tuple[IntensityLabel, ...] = ("endurance", "tempo", "threshold", "vo2max", "sprint")

#: Sub-zone suffixes an authored zone target may carry (``Z2-high``); the resolver
#: splits the zone in thirds (``intensity_resolver._zone_band_fraction``). A
#: sub-zone keeps its parent zone's domain and label.
SUB_ZONE_SUFFIXES: tuple[str, ...] = ("-low", "-mid", "-high")


class ZoneClass(BaseModel):
    """What one zone of a served zone system means: its domain and its label."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    domain: IntensityDomain
    label: IntensityLabel


class DomainBand(BaseModel):
    """One zone of a served zone system with its bounds (fractions of the anchor)."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    name: str
    lower: float
    upper: float | None
    domain: IntensityDomain
    label: IntensityLabel


def _z(domain: IntensityDomain, label: IntensityLabel) -> ZoneClass:
    return ZoneClass(domain=domain, label=label)


# The Friel 7-zone systems (run pace, run HR, bike HR) share one mapping, zone for
# zone: Z5a (1.01-1.03 of threshold speed, 1.00-1.03 of LTHR) is threshold work by
# convention (97-103 % of threshold is threshold; the doc's V-C6) but sits above LT2,
# so its domain is high; Z5c is vo2max by label and a sprint only by the structural rule.
# On heart rate the low/mid edge (0.90 of LTHR) sits near VT1 at group level (E-S205).
_FRIEL_SEVEN: Mapping[str, ZoneClass] = {
    "Z1": _z("low", "endurance"),
    "Z2": _z("low", "endurance"),
    "Z3": _z("mid", "tempo"),
    "Z4": _z("mid", "threshold"),
    "Z5a": _z("high", "threshold"),
    "Z5b": _z("high", "vo2max"),
    "Z5c": _z("high", "vo2max"),
}

#: The table: served zone system -> zone name -> domain and label.
DOMAIN_TABLE: Mapping[ZoneSchemaKey, Mapping[str, ZoneClass]] = MappingProxyType({
    # Coggan 6-zone, % of FTP. Sweet spot straddles Z3/Z4 and is not a zone; Z4 stays
    # mid (90 % FTP is not above-threshold time, #227), though its top, to 1.05 of FTP, lies
    # above most riders' MLSS (E-S255: the domains go by zone number). Z6 is vo2max by label.
    ("bike", "power"): MappingProxyType({
        "Z1": _z("low", "endurance"),
        "Z2": _z("low", "endurance"),
        "Z3": _z("mid", "tempo"),
        "Z4": _z("mid", "threshold"),
        "Z5": _z("high", "vo2max"),
        "Z6": _z("high", "vo2max"),
    }),
    ("bike", "heart_rate"): MappingProxyType(dict(_FRIEL_SEVEN)),
    ("run", "heart_rate"): MappingProxyType(dict(_FRIEL_SEVEN)),
    ("run", "pace"): MappingProxyType(dict(_FRIEL_SEVEN)),
    # CSS 6-zone, % of CSS speed. Tempo (0.90-0.95 of CSS) is heavy-domain work below MLSS, mid
    # like Coggan's Z3 (WORKLOG D256, E-S249). The swim Sprint zone is sprint by label.
    ("swim", "pace"): MappingProxyType({
        "Recovery": _z("low", "endurance"),
        "Endurance": _z("low", "endurance"),
        "Tempo": _z("mid", "tempo"),
        "Threshold": _z("mid", "threshold"),
        "VO2max": _z("high", "vo2max"),
        "Sprint": _z("high", "sprint"),
    }),
})

#: The executed band reader's ``(sport, metric)`` (metric ``power`` / ``speed`` /
#: ``heart_rate``, as ``threshold_resolver.ResolvedThresholds`` names it) -> the
#: served zone system it reads. A speed is read against the pace zones, which
#: ``zone_defaults`` already states as fractions of threshold SPEED.
SCHEMA_FOR_STREAM: Mapping[tuple[str, str], ZoneSchemaKey] = MappingProxyType({
    ("bike", "power"): ("bike", "power"),
    ("bike", "heart_rate"): ("bike", "heart_rate"),
    ("run", "speed"): ("run", "pace"),
    ("run", "heart_rate"): ("run", "heart_rate"),
    ("swim", "speed"): ("swim", "pace"),
})


def base_zone_name(zone_name: str) -> str:
    """``Z2-high`` -> ``Z2``: the zone a sub-zone target belongs to."""
    for suffix in SUB_ZONE_SUFFIXES:
        if zone_name.endswith(suffix):
            return zone_name[: -len(suffix)]
    return zone_name


def zone_class(key: ZoneSchemaKey, zone_name: str) -> ZoneClass:
    """The domain and label of ``zone_name`` in the served zone system ``key``.

    The name is matched exactly, as the resolver and the exporters match it, after
    a sub-zone suffix is stripped. KeyError for an unknown system or a name the
    system does not hold — the harness check ``taught-zones-resolve`` keeps the
    served doctrine from teaching one.
    """
    return DOMAIN_TABLE[key][base_zone_name(zone_name)]


def served_zones(key: ZoneSchemaKey, zone_sets: Mapping[ZoneSchemaKey, list] | None = None) -> list[dict]:
    """The served zone system's bounds: the athlete's zone set for ``key`` where
    ``zone_sets`` holds one, else the sport's defaults. Each item is
    ``{"name", "lower", "upper"}`` (fractions of the anchor; ``upper`` None on top)."""
    declared = (zone_sets or {}).get(key)
    if declared:
        return [_as_dict(zone) for zone in declared]
    return [dict(zone) for zone in get_defaults(*key)]


def _as_dict(zone) -> dict:
    if isinstance(zone, dict):
        return {"name": zone["name"], "lower": zone["lower"], "upper": zone.get("upper")}
    return {"name": zone.name, "lower": zone.lower, "upper": zone.upper}


def domain_bands(
    key: ZoneSchemaKey, zone_sets: Mapping[ZoneSchemaKey, list] | None = None
) -> tuple[DomainBand, ...]:
    """The served zone system for ``key`` with each zone's domain and label, low to high.

    KeyError when the zone set holds a zone name the table does not know.
    """
    if not (zone_sets or {}).get(key):
        return _default_bands(key)
    return _bands_of(key, served_zones(key, zone_sets))


@lru_cache(maxsize=None)
def _default_bands(key: ZoneSchemaKey) -> tuple[DomainBand, ...]:
    return _bands_of(key, served_zones(key))


def _bands_of(key: ZoneSchemaKey, zones: list[dict]) -> tuple[DomainBand, ...]:
    table = DOMAIN_TABLE[key]
    out = []
    for zone in zones:
        klass = table[str(zone["name"])]
        out.append(
            DomainBand(
                name=str(zone["name"]),
                lower=float(zone["lower"]),
                upper=float(zone["upper"]) if zone["upper"] is not None else None,
                domain=klass.domain,
                label=klass.label,
            )
        )
    return tuple(sorted(out, key=lambda band: band.lower))


def band_at(bands: tuple[DomainBand, ...], fraction: float) -> DomainBand:
    """The band a fraction of the anchor falls in, half-open ``[lower, upper)``.

    Below the lowest band's lower bound reads the lowest band; at or above an
    open top reads the top band.
    """
    for band in bands:
        if band.upper is None or fraction < band.upper:
            return band
    return bands[-1]
