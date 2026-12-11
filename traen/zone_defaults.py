"""Default zone boundary percentages for each training zone system.

Each zone is a dict: {"name": str, "lower": float, "upper": float | None}.
Boundaries are fractions of the relevant threshold (FTP, LTHR, threshold speed, CSS speed).
Upper bound is None for the highest zone (open-ended).
"""

from __future__ import annotations

ZoneBoundary = dict[str, float | str | None]

# Coggan 6-zone, % of FTP
BIKE_POWER_DEFAULTS: list[ZoneBoundary] = [
    {"name": "Z1", "lower": 0.0, "upper": 0.55},
    {"name": "Z2", "lower": 0.55, "upper": 0.75},
    {"name": "Z3", "lower": 0.75, "upper": 0.90},
    {"name": "Z4", "lower": 0.90, "upper": 1.05},
    {"name": "Z5", "lower": 1.05, "upper": 1.20},
    {"name": "Z6", "lower": 1.20, "upper": None},
]

# Friel 7-zone, % of LTHR (bike)
BIKE_HR_DEFAULTS: list[ZoneBoundary] = [
    {"name": "Z1", "lower": 0.0, "upper": 0.81},
    {"name": "Z2", "lower": 0.81, "upper": 0.90},
    {"name": "Z3", "lower": 0.90, "upper": 0.94},
    {"name": "Z4", "lower": 0.94, "upper": 1.00},
    {"name": "Z5a", "lower": 1.00, "upper": 1.03},
    {"name": "Z5b", "lower": 1.03, "upper": 1.06},
    {"name": "Z5c", "lower": 1.06, "upper": None},
]

# Friel 7-zone, % of LTHR (run)
RUN_HR_DEFAULTS: list[ZoneBoundary] = [
    {"name": "Z1", "lower": 0.0, "upper": 0.85},
    {"name": "Z2", "lower": 0.85, "upper": 0.90},
    {"name": "Z3", "lower": 0.90, "upper": 0.95},
    {"name": "Z4", "lower": 0.95, "upper": 1.00},
    {"name": "Z5a", "lower": 1.00, "upper": 1.03},
    {"name": "Z5b", "lower": 1.03, "upper": 1.06},
    {"name": "Z5c", "lower": 1.06, "upper": None},
]

# Friel 7-zone, % of threshold speed (NOT pace)
RUN_PACE_DEFAULTS: list[ZoneBoundary] = [
    {"name": "Z1", "lower": 0.0, "upper": 0.78},
    {"name": "Z2", "lower": 0.78, "upper": 0.88},
    {"name": "Z3", "lower": 0.88, "upper": 0.94},
    {"name": "Z4", "lower": 0.94, "upper": 1.01},
    {"name": "Z5a", "lower": 1.01, "upper": 1.03},
    {"name": "Z5b", "lower": 1.03, "upper": 1.11},
    {"name": "Z5c", "lower": 1.11, "upper": None},
]

# CSS-based 6-zone, % of CSS speed (WORKLOG D256; E-S249, E-S250, E-S43). The first lactate threshold sits
# near 0.89 of critical speed, swimming 5 % below it is already the heavy domain and MLSS sits near 0.95 of
# CSS, so 0.90-0.95 is Tempo (mid), neither Endurance (low) nor Threshold; at CSS a continuous swim is
# severe and an intermittent one steady, so Threshold is 0.95-1.02, its top 1.02 kept from the five-zone
# table, a convention (the speed at VO2max sits near 1.04 of CS, E-S250). Five zones until D256.
SWIM_PACE_DEFAULTS: list[ZoneBoundary] = [
    {"name": "Recovery", "lower": 0.0, "upper": 0.85},
    {"name": "Endurance", "lower": 0.85, "upper": 0.90},
    {"name": "Tempo", "lower": 0.90, "upper": 0.95},
    {"name": "Threshold", "lower": 0.95, "upper": 1.02},
    {"name": "VO2max", "lower": 1.02, "upper": 1.08},
    {"name": "Sprint", "lower": 1.08, "upper": None},
]


#: Each zone name's intensity RANK, not its row index: Z5a and Z5b are the domain Z5 is, Z5c and
#: Coggan's Z6 the one above it, and the swim's Tempo and Threshold sit where Z3 and Z4 sit. Ranking
#: rather than counting is what makes one colour mean one intensity on every screen, across tables
#: of 6 and 7 bands (the Profile's zone tables, a session's intensity profile; ``web/src/lib/zones.js`` reads
#: the same ranks, and ``tests/traen/fixtures/zone_ranks.json`` holds both sides to them).
ZONE_RANKS: dict[str, int] = {
    "Z1": 1, "Z2": 2, "Z3": 3, "Z4": 4, "Z5": 5, "Z5a": 5, "Z5b": 5, "Z5c": 6, "Z6": 6,
    "Recovery": 1, "Endurance": 2, "Tempo": 3, "Threshold": 4, "VO2max": 5, "Sprint": 6,
}


def zone_containing(fraction: float, zones: list[ZoneBoundary]) -> str | None:
    """The name of the zone a fraction of its threshold falls in: the highest zone whose lower bound
    it reaches (a bound belongs to the zone above it, as time in zone counts it in
    ``transformers/zones.py``: change the two together; E-S198), an open top holds everything over
    it. None for no zones."""
    reached = [z for z in zones if float(z["lower"]) <= fraction]
    return str(max(reached, key=lambda z: float(z["lower"]))["name"]) if reached else None


_DEFAULTS_MAP: dict[tuple[str, str], list[ZoneBoundary]] = {
    ("bike", "power"): BIKE_POWER_DEFAULTS,
    ("bike", "heart_rate"): BIKE_HR_DEFAULTS,
    ("run", "heart_rate"): RUN_HR_DEFAULTS,
    ("run", "pace"): RUN_PACE_DEFAULTS,
    ("swim", "pace"): SWIM_PACE_DEFAULTS,
}


def get_defaults(sport: str, metric_type: str) -> list[ZoneBoundary]:
    """Return default zone boundaries for a sport/metric combination."""
    key = (sport, metric_type)
    if key not in _DEFAULTS_MAP:
        raise ValueError(f"No default zones for {sport}/{metric_type}")
    return _DEFAULTS_MAP[key]
