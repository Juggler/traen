"""The content hash of every table and mapping a prediction applies (session stimulus W2c).

A prediction record (:mod:`traen.analytics.prediction.record`) carries, beside its
inputs, a content hash of each table the prediction was computed under, so that
"what was this computed with" stays answerable after a table changes. Each hash is
computed HERE, at import, from the table's own data: there is no version string to
forget to bump, so a changed table cannot keep an old version by accident.

The registry (:data:`REGISTERED_TABLES`) names, per table, the live objects the
prescription analysis, the forecast and the expected response read:

- ``domain_table``: the W4a one table (:data:`traen.intensity_domains.DOMAIN_TABLE`), the
  served zone systems' default bounds it is read against (``zone_defaults``), the
  stream-to-system map, and which system a sport's RPE, open and analysis readings band in
  (``audit.constants.DEFAULT_REFERENCE_FOR_SPORT``);
- ``workout_type_table``: the compatibility table, each workout type's compatible computed
  classes (:data:`traen.schemas.plan_vocabulary.WORKOUT_TYPE_TABLE`);
- ``prescription_rules``: the analysis's own policy (structure-hard, the fallback budget,
  the threshold/VO2max seam) and the band reader's rules it runs (the session
  classifier's minutes, weights and volume gate, and W4a's vo2max effort rule with its
  effort gap; the detector's sprint rule; the LT1 proxies);
- ``rpe_tables``: the one RPE module's bout and session tables and constants
  (:mod:`traen.rpe`);
- ``hr_correspondence``: the expected response's correspondence, its steadiness rule and
  the enabled sport and zone cells (:mod:`traen.analytics.response.expected`), and where and how
  the athlete's own range is read (:mod:`traen.analytics.response.own_hr`);
- ``drift_allowance``: the temperate drift allowance;
- ``load_model``: the forecast's load model (exponents, the swim's flat rate, fallbacks, cap,
  the rule that times a bout with no duration of its own from the authored total) and the HR
  load model's weighting.

A new table a prediction reads gets a row here; a test holds every row present on
every record.
"""

from __future__ import annotations

import dataclasses
import enum
import hashlib
import json
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel

from traen import rpe
from traen.analytics.audit.constants import DEFAULT_REFERENCE_FOR_SPORT, FALLBACK_BUDGET
from traen.analytics.forecast import estimator
from traen.analytics.prescription import analysis
from traen.analytics.response import expected, own_hr, personal
from traen.enums import SportType
from traen.intensity_domains import DOMAIN_TABLE, SCHEMA_FOR_STREAM
from traen.schemas.plan_vocabulary import WORKOUT_TYPE_TABLE
from traen.swim_load import SWIM_TSS_PER_HOUR
from traen.transformers import bout_detector, domain_classifier, garmin, threshold_resolver
from traen.transformers.swim_report import SWIM_LOAD_EXPONENT
from traen.tss import DURATION_FALLBACK_TSS_PER_HOUR
from traen.zone_defaults import get_defaults

#: The number of hex digits a record keeps of each SHA-256: 64 bits, ample to tell two
#: versions of one table apart, and short enough for the record's 4 KB budget.
HASH_DIGITS = 16


def canonical(data: Any) -> Any:
    """``data`` as plain JSON values in a fixed order: mappings with string keys (a tuple
    key joined by "/"), sets sorted, tuples as lists, models and dataclasses by their
    fields, enums by value."""
    if isinstance(data, BaseModel):
        return canonical(data.model_dump(mode="python"))
    if dataclasses.is_dataclass(data) and not isinstance(data, type):
        return canonical(dataclasses.asdict(data))
    if isinstance(data, enum.Enum):
        return canonical(data.value)
    if isinstance(data, (Mapping, MappingProxyType)):
        return {_key(k): canonical(v) for k, v in sorted(data.items(), key=lambda kv: _key(kv[0]))}
    if isinstance(data, (set, frozenset)):
        return sorted((canonical(v) for v in data), key=lambda v: json.dumps(v, sort_keys=True))
    if isinstance(data, (list, tuple)):
        return [canonical(v) for v in data]
    return data


def _key(key: Any) -> str:
    if isinstance(key, tuple):
        return "/".join(str(_key(k)) for k in key)
    if isinstance(key, enum.Enum):
        return str(key.value)
    return str(key)


def content_hash(data: Any) -> str:
    """The first :data:`HASH_DIGITS` hex digits of the SHA-256 of ``data``'s canonical JSON."""
    text = json.dumps(canonical(data), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:HASH_DIGITS]


#: Table name -> the live data it hashes. Read at import, so the hash is of what this
#: process applies.
REGISTERED_TABLES: Mapping[str, Any] = MappingProxyType({
    "domain_table": {
        "table": DOMAIN_TABLE,
        "served_defaults": {key: get_defaults(*key) for key in DOMAIN_TABLE},
        "stream_schema": SCHEMA_FOR_STREAM,
        "sport_reference": DEFAULT_REFERENCE_FOR_SPORT,
    },
    "workout_type_table": WORKOUT_TYPE_TABLE,
    "prescription_rules": {
        "hard_classes": analysis.HARD_CLASSES,
        "hard_high_minutes": analysis.HARD_HIGH_MINUTES,
        "hard_threshold_minutes": analysis.HARD_THRESHOLD_MINUTES,
        # WORKLOG D255: an approximate session's work authored at this RPE or more, on
        # hard_high_minutes of it, is hard.
        "hard_authored_rpe": analysis.HARD_AUTHORED_RPE,
        "fallback_budget": FALLBACK_BUDGET,
        "seam": (analysis.SEAM_LOW, analysis.SEAM_HIGH),
        "classifier": {
            "band_weights": domain_classifier.BAND_WEIGHTS,
            "band_to_label": domain_classifier._BAND_TO_LABEL,
            "trivial_bout_fraction": domain_classifier._TRIVIAL_BOUT_FRACTION,
            "recovery": (
                domain_classifier._RECOVERY_MAX_DURATION_S,
                domain_classifier._RECOVERY_MAX_LOAD,
                domain_classifier._RECOVERY_MAX_ABOVE_LOWER_MIN,
            ),
            "minutes": (domain_classifier._MIN_PRIMARY_MINUTES, domain_classifier._MIN_SECONDARY_MINUTES),
            "mixed": (
                domain_classifier._SECONDARY_THRESHOLD,
                domain_classifier._MIXED_THRESHOLD,
                domain_classifier._MIXED_MIN_SECOND_MINUTES,
            ),
            # W4a's effort rule: above-threshold work counts toward vo2max only in efforts
            # of at most this many minutes, an effort being unbroken by a dip shorter than
            # the gap that ends a bout.
            "vo2max_max_effort_minutes": domain_classifier.VO2MAX_MAX_EFFORT_MINUTES,
            "effort_gap_seconds": bout_detector._MIN_RECOVERY_GAP,
        },
        "detector": {
            "sprint": (bout_detector._SPRINT_MAX_DURATION, bout_detector._SPRINT_INTENSITY_FACTOR),
            "min_bout": bout_detector._MIN_BOUT_DURATION,
            "band_for_label": bout_detector._BAND_FOR_LABEL,
        },
        "lt1_proxy": {
            "power": threshold_resolver._LOWER_PROXY_FRACTION_POWER,
            "bike_hr": threshold_resolver._LOWER_PROXY_FRACTION_BIKE_HR,
            "run_hr": threshold_resolver._LOWER_PROXY_FRACTION_RUN_HR,
            "run_speed": threshold_resolver._LOWER_PROXY_FRACTION_RUN_SPEED,
            "swim": threshold_resolver._LOWER_PROXY_FRACTION_SWIM,
        },
    },
    "rpe_tables": {
        "bout": rpe.BOUT_RPE_TABLE,
        "session": rpe.SESSION_RPE_TABLE,
        "session_if_cap": (rpe.SESSION_IF_CAP_MINUTES, rpe.SESSION_IF_CAP),
        "session_rating_minutes": rpe.SESSION_RATING_MINUTES,
        "manual_discount_points": rpe.MANUAL_RPE_DISCOUNT_POINTS,
        "scale": (rpe.RPE_MIN, rpe.RPE_MAX),
        # Rules, not data: string markers so a record says which reading it was issued under
        # (the precedent is load_model's "untimed_bouts"). 2026-11-23, the easy-end fix.
        "authored_range": "midpoint",
        "all_day_level": rpe.ALL_DAY_LEVEL,
        "duration_floor": "all_day_reading",
        # WORKLOG D255(b): L5 only above this rating; 6 reads L4.
        "vo2max_above": rpe.VO2MAX_ABOVE_RPE,
    },
    "hr_correspondence": {
        "coggan_hr_for_power": expected.COGGAN_HR_FOR_POWER,
        "enabled": expected.EXPECTED_HR_ENABLED,
        "min_steady_seconds": expected.MIN_STEADY_SECONDS,
        "scored_from_seconds": expected.SCORED_FROM_SECONDS,
        "heat_mark_c": expected.HEAT_MARK_C,
        "own_range": {
            "cell": (own_hr.SPORT, own_hr.ZONE),
            "limits": (own_hr.LONGEST_BOUT_S, own_hr.LATEST_END_S, own_hr.FURTHEST_AHEAD_DAYS),
            "share": personal.RANGE_SHARE,
            "floor_sd": personal.FLOOR_SD,
            "zone_points": personal.ZONE_POINTS,
            "drift_minutes": personal.DRIFT_MINUTES,
            "settings": personal.Settings(),
        },
    },
    "drift_allowance": {
        "from_seconds": expected.DRIFT_FROM_SECONDS,
        "per_30_min": expected.DRIFT_PER_30_MIN,
    },
    "load_model": {
        "exponents": {"run": 2, "bike": 2},
        # A swim's load is its minutes times one rate. The cube is a reading: an RPE as a CSS
        # fraction, and what the planned class's volume gate reads on a swim.
        "swim_tss_per_hour": SWIM_TSS_PER_HOUR,
        "swim_reading_exponent": SWIM_LOAD_EXPONENT,
        "other_tss_per_hour": DURATION_FALLBACK_TSS_PER_HOUR[SportType.OTHER],
        "strength_tss_per_hour": DURATION_FALLBACK_TSS_PER_HOUR[SportType.STRENGTH],
        "structureless_endurance_tss_per_hour": estimator.STRUCTURELESS_ENDURANCE_TSS_PER_HOUR,
        "default_open_if": estimator.DEFAULT_OPEN_IF,
        "max_plausible_if": estimator._MAX_PLAUSIBLE_IF,
        # 2026-10-04: an untimed bout shares the authored total's remainder by distance / IF.
        "untimed_bouts": "authored_remainder_by_distance_over_if",
        "trimp_weighting": garmin.TRIMP_WEIGHTING,
        "trimp_x_cap": garmin._TRIMP_X_CAP,
        "resting_hr_fallback_ratio": garmin.RESTING_HR_FALLBACK_RATIO,
    },
})

#: Table name -> its content hash, computed once, at import, from the data above.
TABLE_HASHES: Mapping[str, str] = MappingProxyType(
    {name: content_hash(data) for name, data in REGISTERED_TABLES.items()}
)
