"""Resolve a relative IntensityTarget to absolute values via profile + zone sets.

Two things to know before reading it:

1. Its own IntensityTarget.
   The plan prescription models each define their own per-sport target
   (BikeIntensityTarget / RunIntensityTarget / SwimIntensityTarget) whose `of`
   Literal differs from this resolver's vocabulary (they say "threshold_pace",
   the threshold pipeline says "threshold_speed"). Rather than couple the
   resolver to five sport models, it carries a single minimal `IntensityTarget`
   (zone | percent | offset, plus `of`). The bridge produces plain dicts that
   are fed in as `IntensityTarget(**intensity_dict)`.

2. `threshold_pace` -> `threshold_speed` normalisation  (CHALLENGE B).
   The prescription models name the run-pace reference "threshold_pace"
   (BikeIntensityTarget.of / RunIntensityTarget.of Literal). The threshold
   pipeline (zones_view.build_threshold_dict / THRESHOLD_TO_ANCHOR) names the
   same quantity "threshold_speed" — the key present in the profile dict and in
   the zone_sets keys. `IntensityTarget` normalises "threshold_pace" to
   "threshold_speed" on construction so resolution lines up with the profile.

Profile dict keys (CHALLENGE B mapping) — supplied by
`zones_view.build_threshold_dict`, whose keys used by this resolver include:
    ftp, lthr_bike, lthr_run, threshold_speed, css   (all float | None)

zone_sets shape (CHALLENGE C) — supplied by `zones_view.to_resolver_dict`:
    dict[(sport_str, metric_str), list[{"name", "lower", "upper"}]]
e.g. {("bike", "power"): [{"name": "Z2", "lower": 0.55, "upper": 0.75}, ...]}
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, model_validator

from traen.intensity_domains import SUB_ZONE_SUFFIXES
from traen.zone_defaults import get_defaults

# The prescription models call the run-pace reference "threshold_pace"; the
# threshold pipeline (profile dict + zone_sets keys) calls it "threshold_speed".
_OF_ALIASES: dict[str, str] = {"threshold_pace": "threshold_speed"}


class IntensityTarget(BaseModel):
    """Minimal relative intensity prescription for the exporter resolver.

    Exactly one of zone / percent / offset must be set. `of` names the threshold
    reference and is normalised to the threshold-pipeline vocabulary
    ("threshold_pace" -> "threshold_speed") so it lines up with the profile dict.
    """

    model_config = ConfigDict(extra="ignore")

    zone: str | None = None
    percent: float | None = None
    of: str
    offset: str | None = None

    @model_validator(mode="after")
    def _normalise_and_check(self) -> IntensityTarget:
        # Normalise the threshold reference to the pipeline vocabulary.
        if self.of in _OF_ALIASES:
            self.of = _OF_ALIASES[self.of]
        modes = sum(1 for v in [self.zone, self.percent, self.offset] if v is not None)
        if modes != 1:
            raise ValueError("Exactly one of zone, percent, or offset must be set")
        return self


# Maps 'of' field to profile dict key.
_OF_TO_PROFILE: dict[str, str] = {
    "ftp": "ftp",
    "lthr_bike": "lthr_bike",
    "lthr_run": "lthr_run",
    "threshold_speed": "threshold_speed",
    "css": "css",
}

# Maps 'of' field to (sport, metric_type) for zone set lookup.
_OF_TO_ZONE_KEY: dict[str, tuple[str, str]] = {
    "ftp": ("bike", "power"),
    "lthr_bike": ("bike", "heart_rate"),
    "lthr_run": ("run", "heart_rate"),
    "threshold_speed": ("run", "pace"),
    "css": ("swim", "pace"),
}

# Maps the resolved metric (the second element of _OF_TO_ZONE_KEY) to the kind
# of target the exporters emit. "pace" is a SPEED quantity in m/s — Garmin and
# Zwift both express pace as speed — so it maps to "speed". Power and heart_rate
# pass through. This is the single source of truth for "what is this band?",
# consumed by the Garmin builder to pick the right targetType.
_METRIC_TO_KIND: dict[str, str] = {
    "power": "power",
    "heart_rate": "heart_rate",
    "pace": "speed",
}


def canonical_of(of: str | None) -> str | None:
    """The threshold-pipeline name for an ``of`` the prescription models use.

    ``IntensityTarget`` applies the same alias on construction; this exposes it
    for callers that need to compare two prescriptions' anchors WITHOUT
    resolving either (a plan may say ``threshold_pace`` in one step and
    ``threshold_speed`` in the next and mean one anchor).
    """
    if of is None:
        return None
    return _OF_ALIASES.get(of, of)


def kind_for(of: str) -> str:
    """Return the exporter target kind ("power" | "speed" | "heart_rate") for an `of`.

    Derived from _OF_TO_ZONE_KEY (sport, metric). The exporters use this to tag
    the resolved band with the correct Garmin target type instead of hard-coding
    one per sport — an HR-referenced run/bike step (of=lthr_run / lthr_bike) must
    export as heart.rate.zone, not speed/power.
    """
    metric = _OF_TO_ZONE_KEY[of][1]
    return _METRIC_TO_KIND[metric]


def anchor_zone_key(of: str) -> tuple[str, str]:
    """The ``(sport, metric)`` zone set an `of` reference's zones live in.

    Alias-normalised like `IntensityTarget.of` (``threshold_pace`` ->
    ``threshold_speed``), so a raw prescription value resolves. This is the
    anchor's OWN sport and metric — the zone set whose fractional bounds are
    fractions of that anchor — which is what a percent-of-anchor prescription
    must be labelled against (audit 2.8). KeyError for an unknown reference.
    """
    return _OF_TO_ZONE_KEY[_OF_ALIASES.get(of, of)]


def _get_threshold(profile: dict, of: str) -> float:
    field = _OF_TO_PROFILE[of]
    value = profile.get(field)
    if value is None:
        raise ValueError(f"Cannot resolve — {field} is not set on athlete profile")
    return float(value)


def _parse_sub_zone(zone_name: str) -> tuple[str, str | None]:
    """Split 'Z2-low' into ('Z2', 'low'). Returns (zone, None) if no sub-zone."""
    for suffix in SUB_ZONE_SUFFIXES:
        if zone_name.endswith(suffix):
            return zone_name[: -len(suffix)], suffix[1:]
    return zone_name, None


def _find_zone(zones: list[dict], zone_name: str) -> dict:
    for z in zones:
        if z["name"] == zone_name:
            return z
    raise ValueError(f"Zone '{zone_name}' not found in zone set")


def resolve(
    target: IntensityTarget,
    profile: dict,
    zone_sets: dict[tuple[str, str], list[dict]],
) -> dict:
    """Resolve an IntensityTarget to absolute values.

    Args:
        target: The relative intensity target.
        profile: Dict with athlete threshold values (ftp, lthr_bike, etc.).
        zone_sets: Dict mapping (sport, metric_type) to list of zone boundary dicts.

    Returns:
        For zone mode: {"lower": float, "upper": float | None, "kind": str}
        For percent mode: {"value": float, "kind": str}
        For offset mode: {"value": float, "kind": str} (speed in m/s)

    `kind` is the exporter target kind ("power" | "speed" | "heart_rate")
    derived from `of`; the Garmin builder tags the step's targetType from it so
    an HR-referenced band (of=lthr_run / lthr_bike) becomes heart.rate.zone
    rather than being mis-tagged as a speed/power target.
    """
    if target.zone is not None:
        result = _resolve_zone(target, profile, zone_sets)
    elif target.percent is not None:
        result = _resolve_percent(target, profile)
    elif target.offset is not None:
        result = _resolve_offset(target, profile)
    else:
        raise ValueError("IntensityTarget has no mode set")
    result["kind"] = kind_for(target.of)
    return result


def offset_resolvable(of: str | None) -> bool:
    """Whether an offset ("+5s/100m") can be read against ``of``.

    An offset is a pace band: seconds added to the anchor's pace. Only an anchor that is a
    speed (CSS, or a run's threshold pace) has a pace to add it to. Against power or heart
    rate it has no meaning, so every analysis reader (the forecast, the audit's
    distribution, the comparator, the session analysis) treats it as no target, never as a
    number. `resolve`, what the exporters send, is not changed by this.
    """
    zone_key = _OF_TO_ZONE_KEY.get(_OF_ALIASES.get(of, of)) if of else None
    return zone_key is not None and _METRIC_TO_KIND[zone_key[1]] == "speed"


def anchor_value(profile: dict, of: str) -> float | None:
    """The profile's value for an ``of`` reference, or None when it is unusable.

    ``of`` is alias-normalised like ``IntensityTarget.of``. The profile dict holds
    only the anchors the selection pipeline marked usable
    (``zones_view.build_threshold_dict``), so a missing key and a None value both
    mean "no usable anchor". KeyError for an unknown reference.
    """
    value = profile.get(_OF_TO_PROFILE[_OF_ALIASES.get(of, of)])
    return None if value is None else float(value)


def intensity_fraction(
    target: IntensityTarget,
    profile: dict,
    zone_sets: dict[tuple[str, str], list[dict]],
) -> float:
    """Return the intensity of `target` as a fraction of its threshold (an IF).

    A percent or zone target fixes its own fraction, so it needs no anchor
    value: percent mode is ``percent / 100``; zone mode is the zone's reading
    (:func:`zone_fraction`: the midpoint of the band the zone is read as, its two
    open ends each by a rule), sub-zones included.
    The zone's bounds come from ``zone_sets`` and, when the anchor's zone set is
    absent (an unusable anchor projects none), from the sport's default zones
    (``zone_defaults``), the bounds every projected zone set carries. Only offset
    mode reads the anchor, because a seconds-per-100 m offset is a fraction only
    relative to a known CSS; an offset on an anchor that is not a speed has no
    fraction at all (:func:`offset_resolvable`) and raises. `resolve`, what the
    exporters send to a device, still refuses every mode without a usable anchor,
    and sends a zone's own range.
    """
    if target.percent is not None:
        return target.percent / 100.0
    if target.zone is not None:
        zones = zone_sets.get(_OF_TO_ZONE_KEY[target.of]) or get_defaults(*_OF_TO_ZONE_KEY[target.of])
        return zone_fraction(target.zone, zones)
    if not offset_resolvable(target.of):
        raise ValueError(f"an offset is a pace band; {target.of} has no pace to add it to")
    resolved = resolve(target, profile, zone_sets)
    return resolved["value"] / _get_threshold(profile, target.of)


def zone_fraction(zone_name: str, zones: list[dict]) -> float:
    """The one fraction a zone target reads at, as a fraction of its anchor: the midpoint of
    the band the zone is read as. A zone bounded at both ends is read as its own band; each
    open end has its rule:

    - **the open top** (no upper bound: Z6, Z5c, swim Sprint) reads its lower bound;
    - **the open bottom** (a lower bound of 0.0: every Z1, and swim Recovery) is read as
      the band :func:`open_bottom_band` gives it.

    A sub-zone (``Z2-high``) is the third of that band it names. What the exporters send a
    device is the zone's own range (:func:`resolve`), which neither rule touches.
    """
    base_name, sub = _parse_sub_zone(zone_name)
    zone = _find_zone(zones, base_name)
    lower, upper = _bounds(zone)
    if upper is None:
        return lower  # the open top
    if _open_bottomed(lower, upper):
        lower, upper = open_bottom_band(zone, zones)
    lower, upper = _sub_zone_third(lower, upper, sub)
    return (lower + upper) / 2.0


def _open_bottomed(lower: float, upper: float | None) -> bool:
    return upper is not None and lower <= 0.0


def open_bottom_bounds(
    lower: float, upper: float, above: tuple[float, float | None] | None
) -> tuple[float, float]:
    """THE OPEN-BOTTOM RULE (BH-03, the owner's OD-10): the band an open-bottomed zone is
    read as, as wide as the next zone up and ending at the zone's own upper bound.
    ``above`` is that next zone's bounds, None when there is none.

    A zone whose lower bound is 0.0 bounds an intensity from above only, so its midpoint
    is no intensity anyone trains at: run-pace Z1 read 0.39 of threshold speed (10:15/km
    at a 4:00/km threshold), and every plan write stored a distance-mode Z1 step at about
    twice its real minutes. Read this way the default tables give run pace 0.68-0.78
    (it reads 0.73), bike power 0.35-0.55 (0.45), run HR 0.80-0.85 (0.825), bike HR
    0.72-0.81 (0.765) and swim Recovery 0.75-0.85 (0.80): accepted recovery intensities,
    every number taken from the table itself. It mirrors the open top, which reads its
    lower bound. On bounds, so both readers apply this one function: a zone set's zone
    (:func:`open_bottom_band`) and ``traen.rpe``'s RPE-rated bout in a bottom zone
    (``_representative``).

    A zone with no bounded zone above it has no width to borrow and keeps its own band, and
    the band never starts below the zone's own lower bound. Neither edge (a zone above wider
    than the bottom zone, no bounded zone above) is reached on a served table, which all come
    from ``zone_defaults``; the rule and both edges are heuristics (E-S148).
    """
    if above is None or above[1] is None:
        return lower, upper
    next_lower, next_upper = above
    return max(lower, upper - (next_upper - next_lower)), upper


def open_bottom_band(zone: dict, zones: list[dict]) -> tuple[float, float]:
    """The band an open-bottomed zone of ``zones`` is read as (:func:`open_bottom_bounds`),
    the next zone up being the lowest that starts at or above its upper bound."""
    lower, upper = _bounds(zone)
    if upper is None:
        raise ValueError(f"zone {zone['name']!r} is open-topped: it reads its lower bound, not a band")
    above = [z for z in zones if float(z["lower"]) >= upper]
    next_zone = _bounds(min(above, key=lambda z: float(z["lower"]))) if above else None
    return open_bottom_bounds(lower, upper, next_zone)


def _bounds(zone: dict) -> tuple[float, float | None]:
    return float(zone["lower"]), float(zone["upper"]) if zone["upper"] is not None else None


def _sub_zone_third(lower: float, upper: float, sub: str | None) -> tuple[float, float]:
    """The third of ``lower``-``upper`` a sub-zone names (``low``, ``mid``, ``high``); the
    whole band without one."""
    third = (upper - lower) / 3
    if sub == "low":
        upper = lower + third
    elif sub == "mid":
        lower, upper = lower + third, lower + 2 * third
    elif sub == "high":
        lower = lower + 2 * third
    return lower, upper


def _zone_band_fraction(zone_name: str, zones: list[dict]) -> tuple[float, float | None]:
    """A zone's own (lower, upper) as fractions of the anchor, sub-zones split in thirds:
    the range :func:`resolve` exports. An open bottom stays at 0.0 here."""
    base_name, sub = _parse_sub_zone(zone_name)
    lower, upper = _bounds(_find_zone(zones, base_name))
    if upper is None:
        return lower, None
    return _sub_zone_third(lower, upper, sub)


def _resolve_zone(target: IntensityTarget, profile: dict, zone_sets: dict) -> dict:
    threshold = _get_threshold(profile, target.of)
    zone_key = _OF_TO_ZONE_KEY[target.of]
    zones = zone_sets.get(zone_key)
    if zones is None:
        raise ValueError(f"No zone set found for {zone_key}")
    lower, upper = _zone_band_fraction(target.zone, zones)
    return {"lower": lower * threshold, "upper": upper * threshold if upper is not None else None}


def _resolve_percent(target: IntensityTarget, profile: dict) -> dict:
    # `percent` is a whole-number percent of the threshold (106 = 106% of FTP),
    # per the prescription contract — never a fraction.
    threshold = _get_threshold(profile, target.of)
    return {"value": (target.percent / 100.0) * threshold}


_OFFSET_PATTERN = re.compile(r"^([+-]\d+)s/100m$")


def _resolve_offset(target: IntensityTarget, profile: dict) -> dict:
    threshold_speed = _get_threshold(profile, target.of)
    match = _OFFSET_PATTERN.match(target.offset)
    if not match:
        raise ValueError(f"Invalid offset format: {target.offset}")

    offset_seconds = int(match.group(1))
    pace_per_100m = 100.0 / threshold_speed  # seconds per 100m
    adjusted_pace = pace_per_100m + offset_seconds
    if adjusted_pace <= 0:
        raise ValueError(f"Offset {target.offset} results in non-positive pace")
    return {"value": 100.0 / adjusted_pace}
