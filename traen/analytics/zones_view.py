"""Training-zone projection over the candidates table.

Single read surface for "current FTP / LTHR / threshold pace / CSS" plus their
zone schemas, derived on demand from `ThresholdAnchorCandidate` via the same
selection pipeline as `get_threshold_state` / `active_anchors`. Synchronous.

Core invariant: every read here MUST go through `get_threshold_state` (or the
shared `select_anchor` helper that wraps it) so the tools and the resolver
cannot diverge on selection (`AGENTS.md`, "Thresholds only via the pipeline").

How it reads:
- No athlete_id filter: row-level security scopes every read to one athlete.
- One clock, and it is the ATHLETE'S: `normalise_as_of` returns the naive-UTC
  instant that ends an athlete-local day (`traen.timezone`), which is what a
  bound over `UTCDateTime` columns must be. See its docstring for why a
  day-number stamped with `time.max` was not that (issue #282).
- A read that scores an activity, or promises to equal what the transform
  stored, passes `scoring_horizon(day)` as its `as_of` instead of a day
  (`threshold_state.horizon`, where the rule is said); a day or None is the
  threshold now, which is the set every later day is scored on. `anchor_snapshot`
  reads each set at the horizon of the sessions it serves.
- Every zone set's bounds are fractions of its anchor (the defaults in
  `zone_defaults.py`); traen has no heart-rate-reserve (Karvonen) set, which
  would need a resting and a maximum heart rate it has no surface for.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine, exists, select
from sqlalchemy.orm import Session

from traen.analytics.forecast.models import ExecutedInstrument
from traen.analytics.prediction.snapshot import AnchorProvenance, AnchorSnapshot, DayInputs, ResolverInputs
from traen.analytics.threshold_state.horizon import ScoringHorizon, scoring_horizon
from traen.analytics.threshold_state.models import (
    AuthoritativeAnchor,
    SelectionStatus,
)
from traen.analytics.threshold_state.service import get_threshold_state
from traen.analytics.threshold_state.status import SELECTED_STATUSES, STALE_BANDS, stands_behind
from traen.analytics.threshold_state.vocabulary import FIELD_ANCHORS, SPORT_WORDS
from traen.analytics.wellness_view import RestingHrReading, observed_resting_hr
from traen.db.models import (
    ActivityResult,
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    ZoneMetricType,
    ZoneSport,
)
from traen.db.session import session_scope
from traen.timezone import athlete_day, athlete_today, naive_utc, utc_bounds_for_local_days
from traen.zone_defaults import get_defaults

# ---------------------------------------------------------------------------
# Anchor mapping (lifted from the deleted zone_service.py).
# ---------------------------------------------------------------------------

# Profile-style threshold field name -> (sport, metric, unit_for_TrainingZones).
THRESHOLD_TO_ZONE: dict[str, tuple[ZoneSport, ZoneMetricType, str]] = {
    "ftp": (ZoneSport.BIKE, ZoneMetricType.POWER, "watts"),
    "lthr_bike": (ZoneSport.BIKE, ZoneMetricType.HEART_RATE, "bpm"),
    "lthr_run": (ZoneSport.RUN, ZoneMetricType.HEART_RATE, "bpm"),
    "threshold_speed": (ZoneSport.RUN, ZoneMetricType.PACE, "m_per_sec"),
    "css": (ZoneSport.SWIM, ZoneMetricType.PACE, "m_per_sec"),
}

# Profile-style threshold field name -> (anchor sport, anchor id, canonical unit).
THRESHOLD_TO_ANCHOR: dict[str, tuple[AnchorSport, AnchorId, str]] = {
    "ftp": (AnchorSport.CYCLING, AnchorId.FTP, "W"),
    "lthr_bike": (AnchorSport.CYCLING, AnchorId.LTHR_CYCLING, "bpm"),
    "lthr_run": (AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, "bpm"),
    "threshold_speed": (AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, "m/s"),
    "css": (AnchorSport.SWIMMING, AnchorId.CSS, "m/s"),
}

# Extra anchors consumed by the sync transform: the individual lower boundaries
# session classification reads, and the per-sport HR maxima interval analytics
# reads (`time_above_90_hrmax_sec`). None is an independent TrainingZones
# surface, so they stay out of THRESHOLD_TO_ZONE / THRESHOLD_TO_ANCHOR above.
RESOLVER_TO_ANCHOR: dict[str, tuple[AnchorSport, AnchorId, str]] = {
    **THRESHOLD_TO_ANCHOR,
    "lt1_power": (AnchorSport.CYCLING, AnchorId.LT1_POWER, "W"),
    "lt1_speed": (AnchorSport.RUNNING, AnchorId.LT1_PACE, "m/s"),
    "lt1_swim_speed": (AnchorSport.SWIMMING, AnchorId.LT1_PACE_SWIM, "m/s"),
    "max_hr_bike": (AnchorSport.CYCLING, AnchorId.HR_MAX_CYCLING, "bpm"),
    "max_hr_run": (AnchorSport.RUNNING, AnchorId.HR_MAX_RUNNING, "bpm"),
}
# A field is PUBLISHED by its anchor's name (``vocabulary.field_name``: ``threshold_speed`` reads
# ``threshold_pace``), from the vocabulary's own copy of this map: the two are one map, or the
# import fails here rather than a field being published under its internal name.
assert {field: anchor_id for field, (_, anchor_id, _) in RESOLVER_TO_ANCHOR.items()} == FIELD_ANCHORS

# The selector marks every HR-max anchor `usable_for_zone_setting=False` and
# `usable_for_session_targeting=False` whatever its evidence, because nothing
# prescribes against an HR max — zones hang off LTHR and no session targets it.
# That flag is the right answer for exporters and is the wrong gate for the load
# dict: it left `time_above_90_hrmax_sec` null on every row ever transformed. An
# HR max is admitted here on the SAME confidence bar the flag encodes for the
# other anchors (moderate / high), minus the anchor-identity clause. The predicate
# is `threshold_state.status.stands_behind`, the one the anchor status reads too, so
# an anchor the targeting pass admits is exactly one whose status is `current`.

# The provisional LTHR (audit §2.5): a SUBMAX_MODEL estimate the pipeline reads
# out of ordinary sessions for an athlete with no stored LTHR candidate. The
# selector rates it PROVISIONAL / LOW / unusable, which is right for zones,
# exporters and session targets and wrong for the load dict — that athlete's
# alternative is a per-hour constant and `unclassified` on every session. It is
# admitted by the transform's stale-inclusive pass ONLY, for load and
# classification, and only for the two LTHR anchors it exists for.
_PROVISIONAL_LOAD_ANCHOR_IDS: frozenset[AnchorId] = frozenset({AnchorId.LTHR_CYCLING, AnchorId.LTHR_RUNNING})

# Which resolver fields give a sport a load anchor: a run is costed on HR or
# pace, a ride on power or HR. A sport with none of its fields set is on the
# duration fallback. No swim: its load is a flat rate on its full time
# (`traen/swim_load.py`), with or without a CSS.
LOAD_ANCHOR_FIELDS_BY_SPORT: dict[str, tuple[str, ...]] = {
    "bike": ("ftp", "lthr_bike"),
    "run": ("threshold_speed", "lthr_run"),
}
# Which fields give a sport's sessions an anchor at all, for load or for
# classification: the load anchors, and the CSS a swim's class reads its pace on.
# A run or ride with none of them is `unclassified`, and so is a swim without CSS.
# `load_anchor_state` is the one place "none of them" is derived — from the
# pipeline's own pass, never from candidates.
SESSION_ANCHOR_FIELDS_BY_SPORT: dict[str, tuple[str, ...]] = {**LOAD_ANCHOR_FIELDS_BY_SPORT, "swim": ("css",)}
# The field a run's or ride's summary-only session is classed on: its average heart rate
# against the LTHR (`domain_classifier.classify_summary_average`). Without it that session is
# `unclassified` even when an output anchor classes the sport's recorded ones.
SUMMARY_ANCHOR_FIELD_BY_SPORT: dict[str, str] = {"bike": "lthr_bike", "run": "lthr_run"}

# AnchorSport -> ZoneSport, used to align the two enum families: a zone sport is its activity
# sport's word (``vocabulary.SPORT_WORDS``).
ANCHOR_TO_ZONE_SPORT: dict[AnchorSport, ZoneSport] = {sport: ZoneSport(word) for sport, word in SPORT_WORDS.items()}

ZONE_TO_ANCHOR_SPORT: dict[ZoneSport, AnchorSport] = {v: k for k, v in ANCHOR_TO_ZONE_SPORT.items()}


# ---------------------------------------------------------------------------
# Pydantic value objects.
# ---------------------------------------------------------------------------


class ZoneBoundary(BaseModel):
    """A single zone band, its bounds fractions of the parent's ``threshold_value``."""

    model_config = ConfigDict(use_enum_values=False)

    name: str
    lower: float
    upper: float | None  # None = open-ended top zone


class TrainingZones(BaseModel):
    """Replacement for the deleted `TrainingZoneSet` ORM row.

    Computed on read from the latest authoritative candidate plus the
    sport/metric defaults in `zone_defaults.py`.
    """

    model_config = ConfigDict(use_enum_values=False)

    sport: ZoneSport
    metric_type: ZoneMetricType
    threshold_value: float
    threshold_unit: str
    zones: list[ZoneBoundary] = Field(default_factory=list)
    source_date: date | None = None
    source_type: CandidateSourceType | None = None


# ---------------------------------------------------------------------------
# Date normalisation for selector queries.
# ---------------------------------------------------------------------------


#: What every read here takes as its ``as_of``: an athlete-local day, an instant, the
#: horizon a scoring read takes (``threshold_state.horizon.scoring_horizon``), or None
#: for the athlete's today.
AsOf = date | datetime | ScoringHorizon | None


def normalise_as_of(as_of: AsOf) -> datetime:
    """The pipeline horizon as a **naive-UTC instant**, from a day, an instant, or
    nothing (a scoring horizon's is its own ``as_of``; :func:`_activity_horizon_of`
    gives its other bound).

    `get_threshold_state` requires a `datetime` and compares it against
    `UTCDateTime` columns, which are naive UTC in Python (`traen/db/base.py`,
    #209). Callers pass mixtures of `date`, `datetime`, or `None`, and the two
    day-shaped ones mean an **athlete-local calendar day** — so the bound this
    returns is the instant that ENDS that day on the athlete's calendar, not
    `time.max` stamped onto the day-number.

    That distinction is the whole point (issue #282). Stamping `time.max` reads a
    local day-number as a UTC one, which puts the horizon `offset` hours away
    from the athlete's midnight in whichever direction their zone runs: an
    `America/New_York` athlete's own evening session sat ABOVE the bound every
    read between 20:00 and midnight local, so an anchor derived from it was
    invisible until UTC caught up. Converting through the zone puts the bound
    where the day actually ends on either side of UTC, and across a DST change,
    because `utc_bounds_for_local_days` converts each date with its own offset.

    The pipeline projects this instant back to the athlete's calendar for the
    `source_date` bounds and the recency counts (`threshold_state.horizon.read_day`,
    WORKLOG D252): its UTC date is one day later for a negative offset, which once
    aged every anchor of an athlete west of UTC a day early and dropped it from the
    365-day lookback a day early. A scoring read's activity bound is never projected:
    the pipeline compares it as an instant.
    """
    if isinstance(as_of, ScoringHorizon):
        return as_of.as_of
    if isinstance(as_of, datetime):
        # An instant, already: a caller that resolved its own bound (a stored
        # timestamp, `_anchor_horizon`) owns the conversion. Aware values are
        # converted to UTC, naive ones are UTC by the repo's convention.
        return naive_utc(as_of)
    # A day — the caller's explicit one, or the athlete's today. `None` resolves
    # to a DAY and not to `now()` on purpose: day-granular keeps the request
    # memo's `(sport, as_of)` keys hitting, where a microsecond-unique `now()`
    # re-ran the pipeline's 90-day workout scan once per consumer per request.
    day = as_of if as_of is not None else athlete_today()
    _, upper = utc_bounds_for_local_days(day, day)
    return upper.replace(tzinfo=None)


def _activity_horizon_of(as_of: AsOf) -> datetime | None:
    """The activity-derived evidence's earlier end a scoring horizon carries, else None (the
    pipeline then reads it to ``as_of``)."""
    return as_of.activity_horizon if isinstance(as_of, ScoringHorizon) else None


# ---------------------------------------------------------------------------
# Selector wrappers.
# ---------------------------------------------------------------------------


def select_anchor(
    db: Session,
    sport: AnchorSport,
    anchor_id: AnchorId,
    as_of: date | datetime | None = None,
) -> AuthoritativeAnchor | None:
    """Return the authoritative anchor for one (sport, anchor_id, as_of).

    Wraps `get_threshold_state` so callers inherit the lazy workout-derived
    candidates, the provisional LTHR, stale filtering and selector ordering
    (the candidate cap bounds only the evidence a caller asks to see, never
    selection). Returns None when no anchor is selected (status
    WITHHELD/UNSUPPORTED or value missing).

    Use this instead of calling `load_stored_candidates` + `select_authoritative`
    directly — those helpers miss the derived candidates and the stale filtering
    the full pipeline applies.
    """
    when = normalise_as_of(as_of)
    result = get_threshold_state(
        sports=[sport],
        anchor_ids=[anchor_id],
        anchor_families=None,
        as_of=when,
        include_candidates=False,
        max_candidates_per_anchor=5,
        include_stale_candidates=False,
        session=db,
        include_execution_flags=False,
    )
    state = result.sport_states.get(sport)
    if state is None:
        return None
    for anchor in state.interpretation.authoritative_anchors:
        if anchor.anchor_id != anchor_id:
            continue
        if anchor.selection_status not in SELECTED_STATUSES:
            return None
        if anchor.value is None:
            return None
        return anchor
    return None


# ---------------------------------------------------------------------------
# Zone projections.
# ---------------------------------------------------------------------------


def _build_boundaries(defaults: list[dict]) -> list[ZoneBoundary]:
    return [
        ZoneBoundary(
            name=b["name"], lower=float(b["lower"]), upper=float(b["upper"]) if b["upper"] is not None else None
        )
        for b in defaults
    ]


def _zones_from_anchor(
    threshold_field: str,
    anchor: AuthoritativeAnchor,
) -> TrainingZones:
    sport, metric, store_unit = THRESHOLD_TO_ZONE[threshold_field]
    _, _, canonical_unit = THRESHOLD_TO_ANCHOR[threshold_field]

    # Defensive guard: candidate writes already canonicalise CSS to m/s.
    # Re-converting on read would double-invert. We assert rather than rescue.
    if anchor.unit and anchor.unit != canonical_unit:
        raise ValueError(
            f"Anchor {anchor.anchor_id.value} has unit {anchor.unit!r}; "
            f"expected canonical {canonical_unit!r}. Canonicalisation is a "
            f"write-time responsibility (see zones_view docs)."
        )

    return TrainingZones(
        sport=sport,
        metric_type=metric,
        threshold_value=float(anchor.value),
        threshold_unit=store_unit,
        zones=_build_boundaries(get_defaults(sport.value, metric.value)),
        source_date=anchor.source_date,
        source_type=anchor.source_type,
    )


# ---------------------------------------------------------------------------
# Public read APIs.
# ---------------------------------------------------------------------------


def get_current_training_zones(
    db: Session,
    *,
    sport: str | None = None,
    as_of: AsOf = None,
) -> dict[tuple[ZoneSport, ZoneMetricType], TrainingZones]:
    """Return the current TrainingZones bundle for the athlete.

    Pure projection over `get_threshold_state`. `sport` accepts the short
    ZoneSport aliases ("bike"/"run"/"swim"); when omitted, all five
    (sport, metric) zone surfaces are returned where data exists.
    """
    when, activity_horizon = normalise_as_of(as_of), _activity_horizon_of(as_of)

    if sport is not None:
        zone_sport = ZoneSport(sport)
        anchor_sport = ZONE_TO_ANCHOR_SPORT[zone_sport]
        anchor_sports = [anchor_sport]
        # Fields whose ZoneSport matches the request.
        relevant_fields = [f for f, (zsport, _, _) in THRESHOLD_TO_ZONE.items() if zsport == zone_sport]
    else:
        anchor_sports = [AnchorSport.CYCLING, AnchorSport.RUNNING, AnchorSport.SWIMMING]
        relevant_fields = list(THRESHOLD_TO_ZONE.keys())

    result = get_threshold_state(
        sports=anchor_sports,
        anchor_ids=[THRESHOLD_TO_ANCHOR[f][1] for f in relevant_fields],
        anchor_families=None,
        as_of=when,
        include_candidates=False,
        max_candidates_per_anchor=5,
        include_stale_candidates=False,
        session=db,
        include_execution_flags=False,
        activity_horizon=activity_horizon,
    )

    out: dict[tuple[ZoneSport, ZoneMetricType], TrainingZones] = {}
    for field in relevant_fields:
        anchor_sport, anchor_id, _ = THRESHOLD_TO_ANCHOR[field]
        state = result.sport_states.get(anchor_sport)
        if state is None:
            continue
        anchor = next(
            (a for a in state.interpretation.authoritative_anchors if a.anchor_id == anchor_id),
            None,
        )
        confidence = next(
            (c for c in state.confidence.per_anchor if c.anchor_id == anchor_id),
            None,
        )
        if (
            anchor is None
            or anchor.value is None
            or confidence is None
            or not confidence.usable_for_zone_setting
            or anchor.selection_status not in SELECTED_STATUSES
        ):
            continue
        zsport, metric, _ = THRESHOLD_TO_ZONE[field]
        out[(zsport, metric)] = _zones_from_anchor(field, anchor)

    return out


def build_threshold_dict(
    db: Session,
    *,
    as_of: AsOf = None,
    include_stale: bool = False,
) -> dict[str, float | None]:
    """Extract usable upper and individual lower anchors for resolvers/exporters.

    Used by exporters and `sync._get_athlete_metrics`. CSS returned in m/s
    (canonical unit) — the caller is responsible for converting back if it
    needs s/100m for display.

    The default returns only anchors explicitly marked usable for session
    targeting (moderate/high confidence). `include_stale=True` adds one narrow
    fallback for retrospective load estimation: an authoritative stale anchor
    may estimate TSS/HR load when dropping it would produce zero load. It does not
    admit fresh low-confidence manual or disagreeing anchors, and exporters keep
    the default so those values cannot reach Garmin/Zwift prescriptions.

    ``max_hr_bike`` / ``max_hr_run`` are the per-sport HR maxima interval
    analytics reads for ``time_above_90_hrmax_sec``. The selector never marks an
    HR max usable (nothing prescribes against one), so they are admitted on the
    same moderate/high confidence bar directly — see ``status.stands_behind``. A
    bare manual declaration stays context-only, exactly as a manual FTP does.
    Exporters read only the five THRESHOLD_TO_ANCHOR keys and are unaffected.

    The fallback is a second pass that only FILLS anchors the default pass left
    empty — it never replaces the default's answer. Admitting stale candidates
    into the pipeline changes the confidence scoring of the fresh anchors too: an
    old protocol test that disagrees with the current one by more than the
    disagreement band reads as "major disagreement between trustworthy sources"
    and drops the FRESH anchor to low confidence, so a single stale-inclusive
    pass returned ``ftp: None`` for an athlete whose FTP was fresh, authoritative
    and usable. In production that ran the sync transform with no bike anchors
    for every ride between 2026-03 and 2026-09 (duration-fallback load, no power
    zones, no intent) while ``thresholds()`` reported the FTP as usable.

    The same fallback pass — and only it — admits the PROVISIONAL LTHR the
    pipeline reads out of ordinary sessions for an athlete with no stored LTHR
    candidate (``_PROVISIONAL_LOAD_ANCHOR_IDS``; audit §2.5): ``lthr_bike`` /
    ``lthr_run`` then carry a low-confidence, floor-biased estimate so the HR load and
    session classification can run at all. The default pass exporters and
    prescriptions read never returns it, and `get_current_training_zones` never
    projects it, so it cannot become a Garmin/Zwift target or an HR zone.
    ``sync._get_athlete_metrics`` hands this same dictionary, read at the
    activity day's ``scoring_horizon``, to ``adherence.classify``, and every live
    adherence read scores a matched session on it too, at the same horizon of the
    session's own day (``execution._session_execution_reports``: ``week_review``,
    the execution flags, ``activity_detail`` and the dashboard's plan window
    alike, and ``session_structure``'s subject; a dashboard week past the plan
    window reads today's anchors), so an
    ``of: lthr_*`` bout is scored against the provisional value, and a rep
    against a stale FTP, where the targeting set would score neither — that is
    what the candidate's sentence tells the coach. The copy the sync stored is
    served only when the live comparison fails.
    """
    when, activity_horizon = normalise_as_of(as_of), _activity_horizon_of(as_of)
    if include_stale:
        return _values_of(_stale_filled(db, when, activity_horizon=activity_horizon))
    return _usable_anchor_values(db, when, include_stale_candidates=False, activity_horizon=activity_horizon)


#: How the transform's stale-inclusive set admitted one anchor: ``fresh`` (the default,
#: targeting pass set it), ``provisional_estimate`` (the fallback filled it with the
#: submax-model LTHR, audit §2.5) or ``stale_admitted`` (the fallback filled it with an
#: authoritative stale anchor).
TransformStatus = Literal["fresh", "provisional_estimate", "stale_admitted"]


def _stale_filled(
    db: Session, when: datetime, *, activity_horizon: datetime | None = None, default: _AnchorPass | None = None
) -> dict[str, tuple[_AnchorPass, TransformStatus]]:
    """``build_threshold_dict(include_stale=True)``'s merge of its two passes, the one place it
    is written: per resolver field it sets, the pass whose value it takes and how. The stale
    pass only FILLS what the default pass left empty, never replacing its answer. ``default``
    is the default pass, at the same horizon, when the caller already holds it."""
    default = default or _anchor_pass(db, when, include_stale_candidates=False, activity_horizon=activity_horizon)
    fallback = _anchor_pass(db, when, include_stale_candidates=True, activity_horizon=activity_horizon)
    out: dict[str, tuple[_AnchorPass, TransformStatus]] = {}
    for field in RESOLVER_TO_ANCHOR:
        if default.values.get(field) is not None:
            out[field] = (default, "fresh")
        elif fallback.values.get(field) is not None:
            out[field] = (fallback, "provisional_estimate" if field in fallback.provisional_fields
                          else "stale_admitted")
    return out


def _values_of(filled: dict[str, tuple[_AnchorPass, TransformStatus]]) -> dict[str, float | None]:
    """The resolver dictionary of a :func:`_stale_filled` merge (every field, None where unset)."""
    return {field: filled[field][0].values[field] if field in filled else None for field in RESOLVER_TO_ANCHOR}


class LoadAnchorState(BaseModel):
    """What the transform's threshold dictionary says about each sport's load.

    Three states, from one pipeline pass: ``anchorless`` — no load or
    classification anchor at all, so a run or ride is left ``unclassified`` and
    costed on the flat duration fallback, and a swim is ``unclassified`` too (its
    load needs no anchor, ``traen/swim_load.py``); ``provisional`` — the
    sport's ONLY anchor is the estimated LTHR the pipeline reads out of ordinary
    sessions (audit §2.5), so its load and classification exist but rest on an
    estimate; and the unnamed remainder, anchored by something measured. Beside
    them, ``no_lthr``: a run or ride anchored by its output alone, whose
    summary-only sessions are ``unclassified`` (``SUMMARY_ANCHOR_FIELD_BY_SPORT``).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    anchorless: frozenset[str] = Field(default_factory=frozenset)
    provisional: frozenset[str] = Field(default_factory=frozenset)
    no_lthr: frozenset[str] = Field(default_factory=frozenset)


def load_anchor_state(
    db: Session,
    *,
    as_of: AsOf = None,
) -> LoadAnchorState:
    """Per sport ("bike" / "run" / "swim"), what its load rests on.

    Derived from the transform's own two passes — the dictionary
    ``build_threshold_dict(include_stale=True)`` hands ``sync._get_athlete_
    metrics``, plus which of its fields the fallback filled with a provisional
    LTHR. A day (or None, today) reads it now, at that day's end with its own
    activities, which is the state a session of that sport on any LATER day is
    costed under; handed ``scoring_horizon(day)`` it is exactly the state a session
    on that day was costed under (E-S185). The reads that
    say so (``training_load``, ``week_review``,
    ``benchmarks``) take it from here rather than from candidates: the selection
    pipeline is the only reader of those rows (the ``threshold-pipeline``
    harness check).

    It is ONE snapshot, at ``as_of``, and not a statement about the window's
    history: a transform costs each activity against the anchors of that
    activity's OWN day, so a window can hold older rows that were costed against
    an anchor this call reports as absent (and vice versa). That is why the line
    the reads emit dates itself — "no usable run anchors today", "as of
    2026-08-30" — rather than implying the whole window.
    """
    filled = _stale_filled(db, normalise_as_of(as_of), activity_horizon=_activity_horizon_of(as_of))
    values = _values_of(filled)
    provisional_fields = {field for field, (_, status) in filled.items() if status == "provisional_estimate"}

    anchorless: set[str] = set()
    provisional: set[str] = set()
    for sport, fields in SESSION_ANCHOR_FIELDS_BY_SPORT.items():
        present = [field for field in fields if values.get(field) is not None]
        if not present:
            anchorless.add(sport)
        elif all(field in provisional_fields for field in present):
            # Nothing measured anchors this sport — an FTP beside a provisional
            # LTHR means the bike's load is power-based and says nothing here.
            provisional.add(sport)
    no_lthr = {
        sport for sport, field in SUMMARY_ANCHOR_FIELD_BY_SPORT.items()
        if sport not in anchorless and values.get(field) is None
    }
    return LoadAnchorState(
        anchorless=frozenset(anchorless), provisional=frozenset(provisional), no_lthr=frozenset(no_lthr)
    )


class TransformAnchor(BaseModel):
    """One anchor of the transform's stale-inclusive set, with how the pipeline admitted it
    (``status``, :data:`TransformStatus`)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    value: float
    status: TransformStatus
    source: str | None = None
    #: The selected candidate's own date.
    source_date: date | None = None
    #: The selected candidate's staleness band on the read day (``fresh``, ``aging``, ``stale``, ``very_stale``):
    #: an aging LTHR is admitted ``fresh`` (the targeting pass stands behind it), so a reader that names the
    #: anchor beside its age reads both (the dose's intensity done, ``traen.analytics.intensity_done``).
    staleness_band: str | None = None


def transform_anchors(db: Session, *, as_of: AsOf = None) -> dict[str, TransformAnchor]:
    """``build_threshold_dict(include_stale=True)``'s anchors, each with its status and the
    provenance the pipeline returned, by resolver field (absent fields left out).

    The same two passes and the same fill-empties merge. A day (or None, today) reads them now,
    the set an activity of any later day is scored on; ``scoring_horizon(day)`` reads the set an
    activity of that day was scored on (E-S185), which is the one a rater view of a labelled
    activity reads (session stimulus W4b, the owner's E/H3): an agent rater discounts a
    provisional or stale anchor in its best-judgement label.
    """
    out: dict[str, TransformAnchor] = {}
    for field, (chosen, status) in _stale_filled(
        db, normalise_as_of(as_of), activity_horizon=_activity_horizon_of(as_of),
    ).items():
        provenance = chosen.provenance.get(field)
        out[field] = TransformAnchor(
            value=float(chosen.values[field]), status=status,
            source=provenance.source if provenance is not None else None,
            source_date=provenance.date if provenance is not None else None,
            staleness_band=chosen.bands.get(field),
        )
    return out


class _AnchorPass(BaseModel):
    """One pipeline pass: the resolver dictionary it produced, which of its fields were
    admitted only as the provisional LTHR (audit §2.5) — the reads' "this load rests on
    an estimate" line is that set, never a candidate read — and, per field it set, the
    provenance the pipeline returned (source, date, confidence; session stimulus W2c)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    values: dict[str, float | None]
    provisional_fields: frozenset[str]
    provenance: dict[str, AnchorProvenance] = Field(default_factory=dict)
    #: Per field it set, the selected candidate's staleness band (``StalenessBand``'s value).
    bands: dict[str, str] = Field(default_factory=dict)


def _usable_anchor_values(
    db: Session, when: datetime, *, include_stale_candidates: bool, activity_horizon: datetime | None = None,
) -> dict[str, float | None]:
    """One pipeline pass → ``{resolver field: value}`` for the anchors it deems usable.

    With ``include_stale_candidates`` the pass additionally admits an
    AUTHORITATIVE anchor whose own staleness band is stale/very stale — the load
    fallback ``build_threshold_dict`` documents — and the PROVISIONAL LTHR
    (``_PROVISIONAL_LOAD_ANCHOR_IDS``) for load and classification. Fresh
    anchors are judged on their confidence exactly as in the default pass.
    """
    return _anchor_pass(
        db, when, include_stale_candidates=include_stale_candidates, activity_horizon=activity_horizon,
    ).values


def _anchor_pass(
    db: Session, when: datetime, *, include_stale_candidates: bool, activity_horizon: datetime | None = None,
) -> _AnchorPass:
    """``_usable_anchor_values``, plus the provisional-LTHR fields it admitted."""
    result = get_threshold_state(
        sports=[AnchorSport.CYCLING, AnchorSport.RUNNING, AnchorSport.SWIMMING],
        anchor_ids=[RESOLVER_TO_ANCHOR[f][1] for f in RESOLVER_TO_ANCHOR],
        anchor_families=None,
        as_of=when,
        include_candidates=False,
        max_candidates_per_anchor=5,
        include_stale_candidates=include_stale_candidates,
        session=db,
        include_execution_flags=False,
        activity_horizon=activity_horizon,
    )
    out: dict[str, float | None] = {f: None for f in RESOLVER_TO_ANCHOR}
    provisional_fields: set[str] = set()
    provenance: dict[str, AnchorProvenance] = {}
    bands: dict[str, str] = {}
    for field, (anchor_sport, anchor_id, _) in RESOLVER_TO_ANCHOR.items():
        state = result.sport_states.get(anchor_sport)
        if state is None:
            continue
        anchor = next(
            (a for a in state.interpretation.authoritative_anchors if a.anchor_id == anchor_id),
            None,
        )
        confidence = next(
            (c for c in state.confidence.per_anchor if c.anchor_id == anchor_id),
            None,
        )
        stale_load_fallback = (
            include_stale_candidates
            and anchor is not None
            and anchor.selection_status == SelectionStatus.AUTHORITATIVE
            and anchor.staleness_band in STALE_BANDS
        )
        # The provisional LTHR: load and classification only, and only in the
        # transform's pass. Keyed on the SOURCE, not the status — a manual or
        # vendor LTHR is PROVISIONAL too and stays context-only, exactly as a
        # manual FTP does.
        provisional_load_fallback = (
            include_stale_candidates
            and anchor is not None
            and anchor_id in _PROVISIONAL_LOAD_ANCHOR_IDS
            and anchor.selection_status == SelectionStatus.PROVISIONAL
            and anchor.source_type == CandidateSourceType.SUBMAX_MODEL
        )
        confident = stands_behind(anchor_id, confidence)
        if (
            anchor is not None
            and anchor.value is not None
            and (confident or stale_load_fallback or provisional_load_fallback)
            and anchor.selection_status in SELECTED_STATUSES
        ):
            out[field] = float(anchor.value)
            if provisional_load_fallback and not confident:
                provisional_fields.add(field)
            provenance[field] = AnchorProvenance(
                value=float(anchor.value),
                source=anchor.source_type.value if anchor.source_type is not None else None,
                date=anchor.source_date,
                confidence=confidence.confidence_level.value if confidence is not None else None,
            )
            if anchor.staleness_band is not None:
                bands[field] = anchor.staleness_band.value
    return _AnchorPass(values=out, provisional_fields=frozenset(provisional_fields), provenance=provenance,
                       bands=bands)


def to_resolver_dict(
    zones: dict[tuple[ZoneSport, ZoneMetricType], TrainingZones],
) -> dict[tuple[str, str], list[dict]]:
    """Adapter so `IntensityResolver` keeps its `dict` signature unchanged.

    Resolver expects `dict[(sport_str, metric_str), list[{"name", "lower", "upper"}]]`.
    """
    out: dict[tuple[str, str], list[dict]] = {}
    for (sport, metric), tz in zones.items():
        out[(sport.value, metric.value)] = [{"name": b.name, "lower": b.lower, "upper": b.upper} for b in tz.zones]
    return out


def resolver_inputs(db: Session, *, as_of: AsOf = None) -> ResolverInputs:
    """``(profile, zone_sets)``: the athlete's usable anchors (None dropped) and current
    zone sets in resolver form — what a planned session's minutes are derived and its
    load forecast against — as ONE set of :func:`anchor_snapshot`, of which this is the
    resolver form, so it and the plan write (through :func:`anchor_reader`) cannot disagree.
    ``plan_compare``'s planned side is the prediction record a write issued (W2c).

    A day (or None, today) answers for the sessions after it; a reader that costs one
    session on its own day passes ``scoring_horizon(day)`` (a dashboard completion's frozen
    load, ``sync.manual._planned_estimate``). A reader that costs many days at once, the
    read day among them, takes :func:`day_inputs` instead.

    ``profile`` also carries, under ``forecast.models.EXECUTED_INSTRUMENT_KEY``, the
    :class:`~traen.analytics.forecast.models.ExecutedInstrument` (session stimulus W3c):
    the instrument the sync transform would score a run or a ride with, chosen from the
    transform's own stale-inclusive set (``build_threshold_dict(include_stale=True)``) at
    the same horizon as the anchors, and the resting HR it would use
    (``wellness_view.observed_resting_hr``). Only that choice reads the transform's set;
    the anchors in ``profile`` are the targeting (default) pass's.
    """
    return anchor_snapshot(db, as_of=as_of, same_day="never").resolver()


def day_inputs(db: Session, *, as_of: date | datetime | None = None) -> DayInputs:
    """A reader's resolver inputs by day: :func:`anchor_snapshot` as of ``as_of`` (None, today)
    for a reader that projects many days at once (the audit and the ``put_sessions`` dose it
    answers with, the forecast, Stats), its read-day set read ``if_active``. Each session is
    costed on ``.on(its date)``, as the write derives it (``coach.write.txn.AnchorRead``)."""
    return anchor_snapshot(db, as_of=as_of, same_day="if_active").by_day()


#: When :func:`anchor_snapshot` reads the read day's own set (:attr:`AnchorSnapshot.same_day`):
#: ``always``, ``if_active`` (only when an activity started that day) or ``never``.
SameDayRead = Literal["always", "if_active", "never"]


def anchor_snapshot(
    db: Session, *, as_of: AsOf = None, build: str | None = None, same_day: SameDayRead = "always",
) -> AnchorSnapshot:
    """The one anchor read a plan write derives from (session stimulus W2c): the usable
    (targeting-pass) anchors, each with the provenance the selection pipeline returned
    (source, date, confidence), the current zone sets, the executed instrument and
    resting HR (W3c), and the content hash of every table a prediction applies.
    :func:`resolver_inputs` is its resolver form, so the two cannot disagree. ``build`` is
    the running build's commit, which only the adapter may read (``traen.build_info``).

    The instrument also carries the athlete's stored sex (``athletes.sex``, the MCP
    pivot's D2), under its one key, as the HR load's weighting input
    (``ExecutedInstrument.hr_load_inputs``): the forecast of an HR-only bout then takes
    the weighting the transform will score it with. This is the field's one read on the
    plan side, gap 14's scope amendment of 2026-10-02 as the owner extended it to the
    forecast the same day; the harness's ``life-stage-boundary`` guard keeps it to its
    declared files and ``hr_load_model``'s one comparison. It is a
    load formula's input, never a trigger for questions, domains or inferences, and it is
    never recorded.

    **One horizon per session** (E-S185). A session is scored at its own day's
    ``scoring_horizon``, so each set here is read at one horizon, its anchors, zone sets and
    instrument together. A session after the read day is scored on every activity up to now,
    which is the read day's threshold now, ``as_of`` itself: the snapshot. A session ON the
    read day is scored before that day's activities: :attr:`AnchorSnapshot.same_day`, read at
    ``scoring_horizon(read day)``, and :meth:`AnchorSnapshot.for_day` picks. So a plan written
    after a test this morning forecasts tomorrow's ride on the FTP the test set and this
    evening's on the one before it, as the sync will store them. Recency is counted on the read
    day for every later session, as a read of the threshold now counts it.

    ``same_day`` says when that set is read. A write reads it ``always`` (:func:`anchor_reader`;
    ``coach.write.txn.AnchorRead`` routes each session): it stores what it derives, and the two
    sets can differ with no activity on the read day, at the lookback's edge (an activity window
    that ends at the scoring horizon starts a day earlier, ``candidates._window``), so a session
    written for tonight is stored on the set the sync will score it on. A reader that projects
    many days at once (:func:`day_inputs`) reads it ``if_active``, only when an activity started
    on the read day, and else costs a read-day session on the snapshot itself: the lookback
    edge's difference is accepted for display, and saves the reads a second pass would take on
    nearly every page and audit. ``never`` is the one set (:func:`resolver_inputs`). Handed a
    ``ScoringHorizon``, it is the one set at that horizon (a completion costed as its day is
    scored, ``sync.manual._planned_estimate``)."""
    from traen.db.context import current_athlete_id
    from traen.db.identity import Athlete

    athlete = db.get(Athlete, current_athlete_id())
    weighting = {k: v for k, v in {"sex": athlete.sex if athlete is not None else None}.items() if v is not None}
    if isinstance(as_of, ScoringHorizon):
        return _snapshot_at(db, as_of, athlete_day(as_of.as_of), build, weighting)
    day = _day_of(as_of)
    later = _snapshot_at(db, as_of, day, build, weighting)
    if same_day == "never" or (same_day == "if_active" and not _activity_started_on(db, day)):
        return later
    return later.model_copy(update={"same_day": _snapshot_at(db, scoring_horizon(day), day, build, weighting)})


def _snapshot_at(db: Session, horizon: AsOf, day: date, build: str | None, weighting: dict) -> AnchorSnapshot:
    """:func:`anchor_snapshot`'s one set, every part at ``horizon``: the targeting pass's anchors,
    the zone sets, and the instrument chosen from the stale-inclusive merge of the same pass, carrying
    the HR load's ``weighting`` its caller read once."""
    from traen.analytics.prediction.tables import TABLE_HASHES  # heavy; only a write needs it

    when, activity_horizon = normalise_as_of(horizon), _activity_horizon_of(horizon)
    targeting = _anchor_pass(db, when, include_stale_candidates=False, activity_horizon=activity_horizon)
    transform_set = _values_of(_stale_filled(db, when, activity_horizon=activity_horizon, default=targeting))
    instrument = executed_instrument_from(transform_set, observed_resting_hr(db, day))
    return AnchorSnapshot(
        read_on=day,
        anchors=dict(targeting.provenance),
        zone_sets=to_resolver_dict(get_current_training_zones(db, as_of=horizon)),
        instrument=instrument.model_copy(update={"hr_load_inputs": weighting}),
        tables=dict(TABLE_HASHES),
        build=build,
    )


def _activity_started_on(db: Session, day: date) -> bool:
    """Whether any activity started on the athlete's ``day``: only then does a reader read that
    day's own set (:func:`anchor_snapshot`, ``if_active``)."""
    lower, upper = utc_bounds_for_local_days(day, day)
    return bool(db.execute(select(exists().where(
        ActivityResult.started_at >= naive_utc(lower), ActivityResult.started_at <= naive_utc(upper),
    ))).scalar())


def executed_instrument_from(
    transform_set: dict[str, float | None], resting_hr: RestingHrReading | None
) -> ExecutedInstrument:
    """The instrument choice on the transform's anchor set: pace with a threshold pace,
    power with an FTP, fresh or stale-admitted; else HR (session stimulus W3c)."""
    choice = ExecutedInstrument.judged_on(transform_set)
    if resting_hr is None:
        return choice
    return choice.model_copy(update={"resting_hr": resting_hr.value, "resting_hr_observed_on": resting_hr.observed_on})


def _day_of(as_of: date | datetime | None) -> date:
    """The athlete's calendar day a resolver read is as of: the day itself, an instant's
    local day, or the athlete's today."""
    if as_of is None:
        return athlete_today()
    if isinstance(as_of, datetime):
        return athlete_day(as_of)  # naive is UTC, by the repo's convention
    return as_of


def anchor_reader(engine: Engine, *, build: str | None = None) -> Callable[[], AnchorSnapshot]:
    """The reader every plan write is handed (``traen.coach.write``'s ``read_anchors``):
    :func:`anchor_snapshot` as of the athlete's today, its read-day set always read, over
    ``engine``, in its own short session. The write calls it only when it authors a run,
    bike or swim session, and derives those sessions' minutes (W3e), effective intensity
    (W1b) and prediction records (W2c) from what it returns. The write cannot build this itself: see
    ``traen.coach.write.AnchorReader``. Each adapter that writes passes ``build``
    (``traen.build_info.build_commit()``), the commit a prediction record names. It also carries
    the athlete's own heart-rate line, which a record's expected heart rate reads and nothing else.
    """
    from traen.analytics.response.own_hr import read_own_hr

    def _read() -> AnchorSnapshot:
        with session_scope(engine) as db:
            snapshot = anchor_snapshot(db, as_of=athlete_today(), build=build, same_day="always")
            own = {"own_hr": read_own_hr(db)}
            same_day = snapshot.same_day and snapshot.same_day.model_copy(update=own)
            return snapshot.model_copy(update={**own, "same_day": same_day})

    return _read
