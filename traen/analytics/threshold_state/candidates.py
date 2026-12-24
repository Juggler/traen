from __future__ import annotations

import math
import statistics
import uuid
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo

from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, defer, selectinload, undefer

from traen.analytics.threshold_state.conditions import (
    RawConditionFacts,
    raw_condition_facts,
    retest_conditions_for,
)
from traen.analytics.threshold_state.config import (
    COAST_MAX_SECONDS,
    COASTING_MATERIAL_SHARE,
    HIGH_OUTLIER_RATIO,
    LTHR_MAX_CV,
    MAX_MINUTE_BLOCK_CV,
    MAX_ZERO_SHARE,
    MIN_PROTOCOL_RPE,
    MIN_PROTOCOL_STREAM_COVERAGE,
    PACING_BLOCKS,
    PROTOCOL_EXTRACTION_RULES,
    PROTOCOL_LOOKBACK_DAYS,
    PROVISIONAL_LTHR_CITATION,
    PROVISIONAL_LTHR_FACTOR,
    PROVISIONAL_LTHR_LOOKBACK_DAYS,
    PROVISIONAL_LTHR_LOW_FRACTION_OF_PEAK,
    PROVISIONAL_LTHR_MAX_SCAN,
    PROVISIONAL_LTHR_MIN_SESSION_MINUTES,
    PROVISIONAL_LTHR_MIN_SESSIONS,
    PROVISIONAL_LTHR_PREFER_PAIRED_SENSOR,
    PROVISIONAL_LTHR_SCAN_LIMIT,
    PROVISIONAL_LTHR_TOP_SESSIONS,
    PROVISIONAL_LTHR_UNSTABLE_SPREAD_BPM,
    PROVISIONAL_LTHR_WINDOW_SECONDS,
    STALENESS_BANDS,
    ProtocolExtractionRule,
)
from traen.analytics.threshold_state.formatters import format_display as _format_display
from traen.analytics.threshold_state.horizon import LOOKBACK_DAYS, ScoringHorizon, read_day
from traen.analytics.threshold_state.maximality import credible_maximality
from traen.analytics.threshold_state.models import (
    AnchorCandidate,
    RetestConditions,
    StalenessBand,
)
from traen.analytics.threshold_state.vocabulary import SPORT_TYPES
from traen.db.models import (
    ATHLETE_FLAGGED,
    ActivityResult,
    ActivitySplit,
    ActivityStream,
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    OutlierStatus,
    ProtocolQuality,
    ThresholdAnchorCandidate,
)
from traen.enums import HrSource
from traen.memo import bulk_memo_reads, memo_active, memoized, tenant_key
from traen.plan.match_source import plan_sessions_for_links
from traen.schemas.streams import StreamPayload, decode_stream
from traen.timezone import athlete_day, athlete_zone
from traen.transformers.base import lap_splits


def _staleness_band_for(anchor_id: AnchorId, recency_days: int) -> StalenessBand:
    fresh, aging, stale = STALENESS_BANDS[anchor_id]
    if recency_days <= fresh:
        return StalenessBand.FRESH
    if recency_days <= aging:
        return StalenessBand.AGING
    if stale is None or recency_days <= stale:
        return StalenessBand.STALE
    return StalenessBand.VERY_STALE


def _to_pydantic(row: ThresholdAnchorCandidate, day: date) -> AnchorCandidate:
    """``row`` as read on the athlete-local ``day`` (``horizon.read_day``): its recency and band."""
    recency = max(0, (day - row.source_date).days)
    band = _staleness_band_for(row.anchor_id, recency)
    display_value, display_unit = _format_display(row.anchor_id, row.value, row.unit)
    return AnchorCandidate(
        anchor_id=row.anchor_id,
        value=row.value,
        unit=row.unit,
        display_value=display_value,
        display_unit=display_unit,
        source_type=row.source_type,
        source_date=row.source_date,
        recency_days=recency,
        staleness_band=band,
        derivation_method=row.derivation_method,
        evidence_ref=row.evidence_ref,
        evidence_summary=row.evidence_summary,
        protocol_quality=row.protocol_quality,
        outlier_status=row.outlier_status,
        supporting_efforts_count=row.supporting_efforts_count,
        sport_specificity_ok=row.sport_specificity_ok,
    )


#: The order stored candidates reach selection in: newest evidence first, and inside one
#: day the latest DECLARATION first, then the row id so the order is total. The SQL read
#: and the memo's in-memory read below must give the same order, because
#: ``select_authoritative`` sorts on ``_rank_key`` stably: two candidates that tie on every
#: rank component (same source tier, staleness, supporting count and date — a same-day
#: correction, "250 W, no, 260") are decided by this order. When it was ``source_date``
#: alone the SQL path put the correction first and the memo path, in insertion order, the
#: original — so ``declare_threshold``'s post-write read said 260 W was selected while
#: ``thresholds`` and every zone read served 250 W (MCP pivot WP4 review, F1). The athlete's
#: later statement is the one that stands, as ``maximality.resolve_maximality_rpe`` rules
#: for effort reports.
_STORED_ORDER = (
    ThresholdAnchorCandidate.source_date.desc(),
    ThresholdAnchorCandidate.created_at.desc(),
    ThresholdAnchorCandidate.id.desc(),
)


def load_stored_candidates(
    db: Session,
    sport: AnchorSport,
    anchor_ids: list[AnchorId],
    as_of: datetime,
    lookback_days: int = LOOKBACK_DAYS,
) -> list[AnchorCandidate]:
    day = read_day(as_of)
    cutoff = day - timedelta(days=lookback_days)
    stmt = (
        select(ThresholdAnchorCandidate)
        .where(
            ThresholdAnchorCandidate.sport == sport,
            ThresholdAnchorCandidate.anchor_id.in_(anchor_ids),
            ThresholdAnchorCandidate.source_date >= cutoff,
            ThresholdAnchorCandidate.source_date <= day,
        )
        .order_by(*_STORED_ORDER)
    )
    # Selection projections differ (one anchor, confidence, zones) but often
    # read the identical source set. Under a request memo the whole table is read
    # ONCE (`stored_candidate_rows`) and each date's set is that read, filtered and
    # ordered in memory exactly as the SQL below would return it — so a selection
    # replayed on several dates (the Stats threshold history) costs no read per
    # date. Outside a memo the per-date SQL runs as before. Candidate models stay
    # fresh for each interpretation and date either way.
    if bulk_memo_reads():
        rows = memoized(
            ("stored_candidate_selection", tenant_key(), sport, tuple(anchor_ids), cutoff, day),
            lambda: sorted(
                (
                    r for r in stored_candidate_rows(db)
                    if r.sport == sport and r.anchor_id in anchor_ids and cutoff <= r.source_date <= day
                ),
                key=lambda r: (r.source_date, r.created_at, r.id),
                reverse=True,
            ),
        )
    else:
        rows = db.execute(stmt).scalars().all()
    return [_to_pydantic(r, day) for r in rows]


def stored_candidate_rows(db: Session) -> list[ThresholdAnchorCandidate]:
    """Request-local source rows for selection at several dates and sports."""
    return memoized(
        ("stored_candidate_rows", tenant_key()),
        lambda: list(db.execute(select(ThresholdAnchorCandidate)).scalars()),
    )


def stored_candidates_for_sport(db: Session, sport: AnchorSport, as_of: datetime) -> list[AnchorCandidate]:
    """Every stored candidate of one sport, as models — one read per (tenant, sport, as_of) in a request.

    The service filters this superset to each caller's anchors in memory: ONE
    memo key, defined here, keeps every read of a request on one candidate set.
    """
    return memoized(
        ("stored_candidates", tenant_key(), sport, as_of),
        lambda: load_stored_candidates(db, sport, list(AnchorId), as_of),
    )


def prime_threshold_reads(
    db: Session,
    horizons: Iterable[datetime | ScoringHorizon],
    *,
    anchor_ids: Collection[AnchorId] | None = None,
) -> None:
    """Read every threshold source a page's ``horizons`` need into the request memo, at once.

    A page reads the pipeline on several days (today's targets, each matched session's own
    day, each threshold-history replay day), and each day's stored candidates, protocol
    tests and provisional-LTHR pool used to cost their own statements per sport. Primed,
    the set costs a fixed number of statements however many days there are:

    - on a bounded screen, one read per source over every horizon's own window (each still
      gets its exact 365-, 120- and 90-day bounds; under the snapshot's whole-table memo
      these are one read each already);
    - the plan links of every window's linked activities, once;
    - one batch of evidence (:func:`_read_evidence`): every protocol test in any window, and
      the first page of each pool the provisional LTHR will read, which is where the page
      selects an LTHR (``anchor_ids``, None for every anchor) and none is stored;
    - the outlier caps' source rows, once.

    Every read still runs per horizon afterwards; it finds its sources here, and a horizon
    nobody primed takes its own path. Outside a request memo this does nothing, so the CLI
    and the tools read each date as they always have, and what any read returns is the same
    either way. A horizon is a ``zones_view.normalise_as_of`` instant, the memo's key, or the
    :class:`~traen.analytics.threshold_state.horizon.ScoringHorizon` a scoring read takes:
    its stored candidates are read at its ``as_of``, its activity windows to its evidence end.
    """
    if not memo_active():
        return
    reads = sorted({_evidence_bounds(horizon) for horizon in horizons})
    if not reads:
        return
    as_ofs = sorted({as_of for as_of, _ in reads})
    ends = sorted({end for _, end in reads})
    if not bulk_memo_reads():
        _prime_bounded_sources(db, as_ofs, ends)
    pools = list(dict.fromkeys(
        (sport, end)
        for sport, anchor in PROVISIONAL_LTHR_ANCHORS.items()
        if anchor_ids is None or anchor in anchor_ids
        for as_of, end in reads
        if anchor not in {c.anchor_id for c in stored_candidates_for_sport(db, sport, as_of)
                          if holds_off_provisional_lthr(c)}
    ))
    if pools and not bulk_memo_reads():
        _prime_bounded_pools(db, pools)
    windows = [(sport, end) for sport in _PROTOCOL_SPORTS for end in ends]
    _protocol_ids_for_links(db, {row.planned_session_id for sport, end in windows
                                 for row in _protocol_links(db, sport, end)})
    tests: dict[uuid.UUID, str] = {}
    for sport, end in windows:
        tests.update(_protocol_tests(db, sport, end))
    protocol, _ = _read_evidence(db, tests, [row.id for sport, end in pools
                                             for row in _first_pool_page(db, sport, end)])
    if any(protocol[activity_id] is not None for activity_id in tests):
        _stored_cap_rows(db)


def _evidence_bounds(horizon: datetime | ScoringHorizon) -> tuple[datetime, datetime]:
    """``(as_of, evidence end)`` of one horizon: a plain instant reads its activities to itself."""
    if isinstance(horizon, ScoringHorizon):
        return horizon.as_of, evidence_end(horizon.as_of, horizon.activity_horizon)
    return horizon, horizon


def evidence_end(as_of: datetime, activity_horizon: datetime | None) -> datetime:
    """The instant an activity-derived candidate reads activities to: a scoring read's
    ``activity_horizon`` (``horizon.scoring_horizon``, the rule), never later than ``as_of``;
    else ``as_of`` itself. Those sources' memo keys are this instant, so a read of the
    threshold now and a scoring read of the next day share them."""
    return as_of if activity_horizon is None else min(activity_horizon, as_of)


def _prime_bounded_sources(db: Session, as_ofs: list[datetime], ends: list[datetime]) -> None:
    """The stored candidates and their 120-day presence of every ``as_of``, and the protocol
    links of every evidence end, one statement each, seeded under the keys each per-date read
    looks up."""
    stamp = tenant_key()
    stored = list(db.scalars(select(ThresholdAnchorCandidate).where(or_(*(
        and_(ThresholdAnchorCandidate.source_date >= read_day(horizon) - timedelta(days=LOOKBACK_DAYS),
             ThresholdAnchorCandidate.source_date <= read_day(horizon))
        for horizon in as_ofs
    ))).order_by(*_STORED_ORDER)))
    # The service's presence flag deliberately has no upper bound. Preserve that
    # existing selection behavior with one grouped count, without materializing
    # intervening years when an old selected session and current display are far apart.
    presence = {row[0]: row[1:] for row in db.execute(select(
        ThresholdAnchorCandidate.sport,
        *(func.count().filter(ThresholdAnchorCandidate.source_date >= read_day(horizon) - timedelta(days=120))
          for horizon in as_ofs),
    ).where(
        ThresholdAnchorCandidate.source_date >= read_day(as_ofs[0]) - timedelta(days=120),
    ).group_by(ThresholdAnchorCandidate.sport)).all()}
    links = db.execute(_LINKS.where(
        ActivityResult.sport_type.in_([SPORT_TYPES[sport] for sport in _PROTOCOL_SPORTS]),
        _any_window(ends, PROTOCOL_LOOKBACK_DAYS),
    )).all()
    for horizon_index, horizon in enumerate(as_ofs):
        day = read_day(horizon)
        cutoff = day - timedelta(days=LOOKBACK_DAYS)
        for sport in AnchorSport:
            memoized(("stored_candidates", stamp, sport, horizon),
                     lambda sport=sport, cutoff=cutoff, day=day: [
                _to_pydantic(row, day) for row in stored
                if row.sport == sport and cutoff <= row.source_date <= day
            ])
            count = presence[sport][horizon_index] if sport in presence else 0
            memoized(("any_candidate_in_120", stamp, sport, horizon), lambda count=count: count)
    for end in ends:
        floor, _ = _window(end, PROTOCOL_LOOKBACK_DAYS)
        for sport in _PROTOCOL_SPORTS:
            memoized(("protocol_activity_links_window", stamp, sport, end),
                     lambda sport=sport, end=end, floor=floor: [
                         row for row in links if row.sport_type == SPORT_TYPES[sport]
                         and floor <= row.started_at <= end
                     ])


def _prime_bounded_pools(db: Session, pools: list[tuple[AnchorSport, datetime]]) -> None:
    """The provisional LTHR's pool for every (sport, evidence end) in ``pools``, one statement."""
    stamp = tenant_key()
    rows = db.execute(_POOL.where(
        ActivityResult.sport_type.in_({SPORT_TYPES[sport] for sport, _ in pools}),
        _any_window(sorted({end for _, end in pools}), PROVISIONAL_LTHR_LOOKBACK_DAYS),
    )).all()
    for sport, end in pools:
        floor, _ = _window(end, PROVISIONAL_LTHR_LOOKBACK_DAYS)
        memoized(("provisional_pool_window", stamp, sport, end),
                 lambda sport=sport, end=end, floor=floor: [
                     row for row in rows if row.sport_type == SPORT_TYPES[sport]
                     and floor <= row.started_at <= end
                 ])


def workout_candidates_for_sport(
    db: Session, sport: AnchorSport, as_of: datetime, activity_horizon: datetime | None = None,
) -> list[AnchorCandidate]:
    """:func:`derive_workout_candidates` under the request memo, once per (tenant, sport, as_of,
    evidence end).

    The 90-day workout scan is the pipeline's expensive read and the dashboard
    runs the pipeline once per consumer. Tenant-stamped like the stored read:
    the inbox's owner section runs several athletes' pipelines under one memo.
    Outside a memo it is a plain call.
    """
    return memoized(
        ("workout_candidates", tenant_key(), sport, as_of, evidence_end(as_of, activity_horizon)),
        lambda: derive_workout_candidates(db, sport, as_of, activity_horizon),
    )


# ---------------------------------------------------------------------------
# derive_workout_candidates — lazy, in-memory, lap-aware extraction
# NOTE: interval_detector.py exists in traen/transformers/ but its classify_splits
# routine requires zone sets and mutates SplitResult objects (not ActivitySplit ORM
# rows).  We use the split_type column already persisted on ActivitySplit instead of
# re-running classification, falling back to a raw metric-mean split when split_type
# is not populated.
# ---------------------------------------------------------------------------

#: Transform anomalies that disqualify an activity as protocol evidence outright:
#: the file did not parse, or the output channel the protocol measures is itself
#: suspect. Shared with the reviewed declaration so both paths refuse alike, and read
#: by the duration curve and the overview's credible runs as "every peak of this
#: activity is suspect".
#:
#: Two of the Garmin transformer's anomalies join (bug hunt WP2's review, decided in
#: WP7): ``multisport_fit`` — a multisport file is transformed whole against one leg,
#: every leg's records on it, with no leg cut yet — and ``unmapped_type_key`` — a type
#: key traen does not map took its Garmin parent's sport, and nobody has read what it
#: records (a future e-bike profile under the cycling parent would carry a motor's
#: help in its power). The cost is a real effort under a new key, which stays out of
#: the thresholds until the key is mapped. ``clock_jump`` does NOT block: the parser
#: cut the jump from the timeline and moved every later record, lap and length back
#: with it (``FitData.clock_jump_s``), so the samples and the lap offsets a window
#: reads are the recorded ones; and a row carries the anomaly only once its stream
#: was rebuilt that way. ``athlete_flagged`` joins in WP11 (WORKLOG D31): the athlete
#: says the recording is a glitch (``ActivityFlag``), which no transform can see.
BLOCKING_ANOMALIES: frozenset[str] = frozenset(
    {"fit_parse_failed", "power_spikes", "unrealistic_speed", "multisport_fit", "unmapped_type_key", ATHLETE_FLAGGED}
)


def athlete_flagged(anomalies: object) -> bool:
    """Whether a recording's flag is active: its stored ``anomalies`` carry ``athlete_flagged`` (WP34, D63).

    The one predicate every reader of a recording's efforts calls, so none re-derives it. A reader that
    already refuses the whole of ``BLOCKING_ANOMALIES`` honours the flag through that set; a reader that
    honours a narrower set or none (the provisional LTHR pool, the LTHR review, the execution flags) adds
    this and nothing else, so its output for an athlete with no flagged recording is unchanged. Every
    transform of a flagged activity writes the code (``sync.transform.write_result``), so the row is all
    it reads. ``anomalies`` is the column's value: a list, or None.
    """
    return isinstance(anomalies, list) and ATHLETE_FLAGGED in anomalies


def population_cv(vals: list[float]) -> float:
    """Population coefficient of variation (0.0–1.0)."""
    if len(vals) < 2:
        return 0.0
    m = statistics.mean(vals)
    if m == 0:
        return 1.0
    return statistics.pstdev(vals) / m


def protocol_id_of(prescription: dict | None) -> str | None:
    """Read a validated protocol marker from one stored plan prescription."""
    if not isinstance(prescription, dict):
        return None
    general_info = prescription.get("general_info")
    if not isinstance(general_info, dict) or general_info.get("workout_type") != "test":
        return None
    protocol_id = general_info.get("test_protocol_id")
    return protocol_id if isinstance(protocol_id, str) else None


def main_protocol_split(
    splits: list[ActivitySplit],
    *,
    target_duration_seconds: int,
    duration_tolerance_seconds: int,
) -> tuple[ActivitySplit, int] | None:
    """Find one matching work lap with a wall-clock stream offset.

    ActivitySplit durations are timer time and exclude pauses. They cannot be
    accumulated to index the gap-filled wall-clock stream safely.

    Takes the two bounds rather than a rule object: the reviewed-LTHR path
    (``lthr_review.py``) matches the same effort against ``LthrWindowRule``, and
    "one unambiguous work lap of about this length" should have one definition.
    """
    ordered = sorted(splits, key=lambda split: split.split_order)
    matches: list[tuple[ActivitySplit, int]] = []
    for split in ordered:
        duration_error = abs(split.duration_seconds - target_duration_seconds)
        if (
            split.split_type == "work"
            and duration_error <= duration_tolerance_seconds
            and split.stream_offset_s is not None
        ):
            matches.append((split, split.stream_offset_s))
    return matches[0] if len(matches) == 1 else None


def lap_wall_clock_end(
    laps: list[ActivitySplit], lap: ActivitySplit, stream: StreamPayload | None
) -> tuple[int, bool | None]:
    """Where ``lap`` ends in the gap-filled stream, in its seconds, and whether the lap held a pause.

    A lap's ``stream_offset_s`` is wall clock — the gap-filled stream's index — and its
    ``duration_seconds`` is the TIMER, which a pause does not advance. So a lap ends where the
    next lap starts, and the last lap where the stream does: never at its offset plus its timer,
    which falls short by every paused second inside it, cutting the end off an FTP window and
    sliding Friel's final 20 minutes back into the ramp-up (bug hunt BH-69).

    The lap held a pause when its wall clock exceeds its timer by a whole stream bin: rounding the
    offsets and the timer moves an unpaused lap's span by a second or two, never by a bin. The last
    lap's end is known only to the bin — the bins round the stream's end up by as much as a bin,
    and its closing record is a second past the timer — so it held a pause only past two bins:
    read at one, an unmarked last-lap test with no pause lost its coasting to "the pause" in one
    file of five (WP7 review). When the next lap has no offset to read the end from, or the lap is
    the last and no stream is at hand, the end is the offset plus the timer, as before, and
    whether it paused is unknown (None). A caller that reads laps only (``stream`` None) gets the
    end and no judgement of a pause (None).
    """
    timer_end = lap.stream_offset_s + lap.duration_seconds
    binned = stream is not None and stream.step_s > 0
    later = [split for split in lap_splits(laps) if split.split_order > lap.split_order]
    if later:
        following = min(later, key=lambda split: split.split_order)
        if following.stream_offset_s is None:
            return timer_end, None
        end = max(timer_end, following.stream_offset_s)
        tolerance = stream.step_s if binned else None
    elif not binned:
        return timer_end, None
    else:
        end = max(timer_end, stream.samples * stream.step_s)
        tolerance = 2 * stream.step_s
    return end, (end - timer_end >= tolerance) if tolerance is not None else None


#: Channels on which a 0 is never a reading, whatever built the stream: no heart beats at 0 bpm.
_NEVER_ZERO_CHANNELS: frozenset[str] = frozenset({"hr"})


@dataclass(frozen=True)
class ProtocolWindow:
    """The readings one protocol window's mean is over, and what its zeros were read as.

    ``zero_share`` is the share of ``values`` at 0 — coasting on a ride, standing on a run —
    counted in the mean as readings, as a test's average counts them. It is None where a 0 is
    read as no reading: heart rate always, and an output channel on a stream stored before pause
    masking whose lap held a pause, when ``zeros_read_as_pause`` says so (:func:`protocol_window`).
    """

    values: list[float]
    zero_share: float | None
    zeros_read_as_pause: bool

    @property
    def sustained(self) -> bool:
        """At most ``config.MAX_ZERO_SHARE`` of the readings at 0: an effort the pacing gates can
        judge at all (the bug hunt's F7). Past it the window is an interval set with stopped
        recoveries, or a course with that much coasting, and is refused before any gate reads it.
        A window whose zeros were read as the pause (``zero_share`` None) holds none to count."""
        return self.zero_share is None or self.zero_share <= MAX_ZERO_SHARE


def protocol_window(
    stream: StreamPayload,
    *,
    channel: str,
    start_seconds: int,
    end_seconds: int,
    active_seconds: int,
    paused: bool | None,
) -> ProtocolWindow | None:
    """The well-covered readings of ``channel`` between two wall-clock offsets, or None.

    ``active_seconds`` is how much of the window the timer ran — a lap's timer, or a tail's
    length — and the coverage floor counts readings against it, so a pause inside the window
    (no readings, and no timer either) does not eat the floor.

    **What a 0 is (bug hunt BH-06).** A 20-minute test is the mean over the 20 minutes, coasting
    included — Garmin's own average and Coggan's protocol both count it — so a 0 W bin is a
    reading, and dropping them raised an outdoor FTP by its coasting share. The stored stream
    decides whether a 0 can be anything else:

    - **marked** (``StreamPayload.pause_masked``, every payload built since WP1): a pause second
      is None on the output channels, so every 0 is a reading;
    - **unmarked** (a payload stored before): the gap-fill's pause seconds sit there as 0, so in a
      lap that held a pause — or one whose pause cannot be read (``paused`` None) — a 0 cannot be
      told from the pause and is left out, as before, and ``zeros_read_as_pause`` says so; in a
      lap that held none every 0 is a coast.

    Heart rate is never 0 (``_NEVER_ZERO_CHANNELS``). A negative value is no reading anywhere.
    """
    series = stream.channels.get(channel)
    if not series or stream.step_s <= 0:
        return None
    never_zero = channel in _NEVER_ZERO_CHANNELS
    zeros_read_as_pause = not never_zero and not stream.pause_masked and paused is not False
    zero_is_gap = never_zero or zeros_read_as_pause
    start_index = max(0, round(start_seconds / stream.step_s))
    end_index = max(start_index, round(end_seconds / stream.step_s))
    expected_samples = max(1, round(active_seconds / stream.step_s))
    values = [
        float(value)
        for value in series[start_index:end_index]
        if value is not None and (value > 0 if zero_is_gap else value >= 0)
    ]
    if len(values) < expected_samples * MIN_PROTOCOL_STREAM_COVERAGE:
        return None
    zero_share = None if zero_is_gap else round(sum(1 for value in values if value == 0) / len(values), 4)
    return ProtocolWindow(values=values, zero_share=zero_share, zeros_read_as_pause=zeros_read_as_pause)


@dataclass(frozen=True)
class PacingProfile:
    """The shape of one sustained effort, as the pacing gate sees it.

    ``block_means`` are the means of ``PACING_BLOCKS`` equal, contiguous slices
    of the window; ``cv`` is the coefficient of variation ACROSS those means;
    ``fade`` is the first-half mean minus the second-half mean, as a fraction of
    the first half (positive = the athlete faded); ``minute_cv`` is the CV
    across one-minute block means — the interval-set detector, since a periodic
    effort can hide inside identical quarters. Both paths that judge pacing —
    the automatic extractor and the reviewed declaration — read this one
    object, so "credibly paced" has a single definition and the reviewing agent
    sees exactly the numbers the gate judged.
    """

    block_means: tuple[float, ...]
    cv: float
    fade: float
    minute_cv: float


def _block_means(values: list[float], n_blocks: int) -> list[float]:
    """Means of ``n_blocks`` equal, contiguous slices (remainder spread evenly)."""
    if n_blocks <= 0 or len(values) < n_blocks:
        return []
    bounds = [round(i * len(values) / n_blocks) for i in range(n_blocks + 1)]
    return [statistics.mean(values[lo:hi]) for lo, hi in zip(bounds, bounds[1:])]


def pacing_profile(values: list[float], *, step_s: float) -> PacingProfile | None:
    """Quarter means, their CV, the half-to-half fade and the minute-block CV —
    or None when the window is too short to have a shape at all.

    ``step_s`` is the stream's sample spacing, so "one minute" is a fixed
    duration whatever the bin size.
    """
    blocks = _block_means(values, PACING_BLOCKS)
    if not blocks:
        return None
    midpoint = len(values) // 2
    first_half = statistics.mean(values[:midpoint])
    second_half = statistics.mean(values[midpoint:])
    if first_half <= 0:
        return None
    minutes = max(1, round(len(values) * step_s / 60)) if step_s > 0 else 1
    minute_blocks = _block_means(values, minutes) or [statistics.mean(values)]
    return PacingProfile(
        block_means=tuple(blocks),
        cv=population_cv(blocks),
        fade=(first_half - second_half) / first_half,
        minute_cv=population_cv(minute_blocks),
    )


def failed_pacing_gates(profile: PacingProfile, rule: ProtocolExtractionRule) -> list[str]:
    """The pacing gates a protocol window's ``profile`` fails, by name, in the order a review
    reports them; empty when the pacing is credible. THE bar both paths hold a test to: the
    extractor refuses a window that fails any gate, and the reviewed path
    (``output_review.pacing_refusals``) states one refusal per failed gate.

    - ``minute_cv``: the minute-block CV of an interval set wearing a time trial's lap;
    - ``cv``: uneven pacing across the quarter means;
    - ``fade``: a material first-half-to-second-half fade.

    Judged over the block means of :func:`pacing_profile`, never raw samples —
    ``config.PACING_BLOCKS`` records the test that a raw-sample CV refused — and over every
    reading, coasting included: a test ridden with enough coasting to swing them is refused,
    never averaged into a lower anchor (the bug hunt's F1 decision,
    ``config.COASTING_MATERIAL_SHARE``).
    """
    return [
        gate
        for gate, failed in (
            ("minute_cv", profile.minute_cv > MAX_MINUTE_BLOCK_CV),
            ("cv", profile.cv > rule.max_cv),
            ("fade", profile.fade > rule.max_positive_fade),
        )
        if failed
    ]


@dataclass(frozen=True)
class Coasting:
    """A window's readings at 0 — coasting on a ride, standing on a run — as a pacing refusal
    reads them: their ``share`` of the readings and the ``longest_s`` stretch of them."""

    share: float
    longest_s: int

    @property
    def material(self) -> bool:
        """Enough coasting to carry a pacing gate past its bar on its own
        (``config.COASTING_MATERIAL_SHARE``), and all of it in coasts: no stretch at 0 as long
        as the minute block the interval detector reads (``config.COAST_MAX_SECONDS``), which
        is an interval's recovery or a stop."""
        return self.share >= COASTING_MATERIAL_SHARE and self.longest_s < COAST_MAX_SECONDS


def coasting_in(values: list[float], *, step_s: float) -> Coasting:
    """The readings at 0 in a protocol window's ``values`` (:func:`protocol_window`'s)."""
    zeros = run = longest = 0
    for value in values:
        if value == 0:
            zeros += 1
            run += 1
            longest = max(longest, run)
        else:
            run = 0
    return Coasting(share=zeros / len(values) if values else 0.0, longest_s=round(longest * step_s))


def run_course_is_credible(split: ActivitySplit) -> bool:
    """Reject clearly hilly 30-minute tests while allowing missing treadmill elevation."""
    gain = split.elevation_gain_m
    loss = split.elevation_loss_m
    return not ((gain is not None and gain > 15) or (loss is not None and loss > 15))


#: The stored sources a derived test is held against: one more than ``HIGH_OUTLIER_RATIO`` above
#: the highest of them is a possible high outlier.
_CAP_SOURCES = (CandidateSourceType.PROTOCOL_TEST, CandidateSourceType.LAB_TEST)


def _stored_cap_rows(db: Session) -> list[tuple[AnchorSport, AnchorId, float, date]]:
    """Every stored lab or protocol-test value, with its sport, anchor and day: what the outlier
    caps are taken from. One read per request and tenant (a slice of the request's whole-table
    read under the snapshot's memo); outside a memo, one read per call."""
    def _read() -> list[tuple[AnchorSport, AnchorId, float, date]]:
        if bulk_memo_reads():
            return [
                (row.sport, row.anchor_id, row.value, row.source_date)
                for row in stored_candidate_rows(db) if row.source_type in _CAP_SOURCES
            ]
        return [
            tuple(row)
            for row in db.execute(
                select(ThresholdAnchorCandidate.sport, ThresholdAnchorCandidate.anchor_id,
                       ThresholdAnchorCandidate.value, ThresholdAnchorCandidate.source_date)
                .where(ThresholdAnchorCandidate.source_type.in_(_CAP_SOURCES))
            ).all()
        ]

    return memoized(("stored_protocol_cap_rows", tenant_key()), _read)


def _stored_protocol_caps(db: Session, day: date) -> dict[tuple[AnchorSport, AnchorId], float]:
    """The highest stored lab or protocol-test value per (sport, anchor) dated on or before
    ``day``: a reading is judged against the tests known on the day it is read, so a selection
    replayed on an earlier day (the Stats history) never holds it against a later test (survey
    C-13; E-S141). A reading's own declaration is dated its day, so it stays inside the cap."""
    def _caps() -> dict[tuple[AnchorSport, AnchorId], float]:
        caps: dict[tuple[AnchorSport, AnchorId], float] = {}
        for sport, anchor_id, value, source_date in _stored_cap_rows(db):
            if source_date <= day:
                caps[(sport, anchor_id)] = max(caps.get((sport, anchor_id), value), value)
        return caps

    return memoized(("stored_protocol_caps", tenant_key(), day), _caps)


def max_stored_protocol_value(
    db: Session,
    sport: AnchorSport,
    anchor_id: AnchorId,
    day: date,
) -> float | None:
    """The highest stored lab/protocol-test value for this anchor dated on or before ``day``, or
    None. A reviewed path passes the athlete's today: the day its declaration will be read on."""
    return _stored_protocol_caps(db, day).get((sport, anchor_id))


#: The sports an explicit test is read out of automatically (``PROTOCOL_EXTRACTION_RULES``).
_PROTOCOL_SPORTS: frozenset[AnchorSport] = frozenset(rule.sport for rule in PROTOCOL_EXTRACTION_RULES.values())

#: Light link metadata: a plan-linked activity, before any of its blobs, laps or reports.
_LINKS = select(
    ActivityResult.id, ActivityResult.planned_session_id, ActivityResult.started_at, ActivityResult.sport_type,
).where(ActivityResult.planned_session_id.is_not(None))


def _window(end: datetime, days: int) -> tuple[datetime, datetime]:
    """The ``days``-long evidence window that ends at ``end``, as ``(floor, end)``, both bounds
    inclusive: from midnight of the day ``days`` before ``end``, as every window here has always
    started, through ``end`` itself. Every activity window here takes both bounds from this one
    place, so a window that ends earlier (a scoring read's, ``horizon.scoring_horizon``) starts
    earlier by as much."""
    return datetime.combine((end - timedelta(days=days)).date(), datetime.min.time()), end


def _any_window(ends: list[datetime], days: int):
    """A ``started_at`` filter for every evidence end's ``days``-long window, for one batched read."""
    return or_(*(
        and_(ActivityResult.started_at >= floor, ActivityResult.started_at <= upper)
        for floor, upper in (_window(end, days) for end in ends)
    ))


def _protocol_links(db: Session, sport: AnchorSport, end: datetime) -> list:
    """The sport's plan-linked activities in the protocol window ending at ``end``.

    Under the snapshot's whole-table memo one read serves every sport and date; on a
    bounded screen one read per window, unless :func:`prime_threshold_reads` seeded it.
    """
    floor, end = _window(end, PROTOCOL_LOOKBACK_DAYS)
    kind = SPORT_TYPES[sport]
    if bulk_memo_reads():
        # UTCDateTime returns naive UTC, including for aware input bounds.
        from traen.timezone import naive_utc

        linked = memoized(("protocol_activity_links", tenant_key()), lambda: db.execute(_LINKS.where(
            ActivityResult.sport_type.in_([SPORT_TYPES[s] for s in _PROTOCOL_SPORTS]),
        )).all())
        return [r for r in linked if r.sport_type == kind and floor <= r.started_at <= naive_utc(end)]
    return memoized(("protocol_activity_links_window", tenant_key(), sport, end), lambda: db.execute(_LINKS.where(
        ActivityResult.sport_type == kind, ActivityResult.started_at >= floor, ActivityResult.started_at <= end,
    )).all())


def _protocol_ids_for_links(db: Session, links: set[str]) -> dict[str, str | None]:
    """Each plan link's validated protocol id, None for an ordinary session or a dangling
    link: resolved once per link in a request, every horizon's links in one read when primed."""
    known: dict[str, str | None] = memoized(("protocol_by_link", tenant_key()), dict)
    missing = links - known.keys()
    if missing:
        sessions = plan_sessions_for_links(db, missing)
        for link in missing:
            row = sessions.get(link)
            known[link] = protocol_id_of(row.prescription if row is not None else None)
    return {link: known[link] for link in links}


def _protocol_tests(db: Session, sport: AnchorSport, end: datetime) -> dict[uuid.UUID, str]:
    """The protocol lookup for the window ending at ``end``: ``{activity id: protocol id}`` for
    every activity in it whose planned session is an explicit test of this sport the extractor
    reads. Established from link metadata alone: ordinary plan-linked training never qualifies,
    and costs no activity, lap or report load."""
    linked = _protocol_links(db, sport, end)
    if not linked:
        return {}
    protocols = _protocol_ids_for_links(db, {row.planned_session_id for row in linked})
    tests: dict[uuid.UUID, str] = {}
    for row in linked:
        protocol_id = protocols[row.planned_session_id]
        rule = PROTOCOL_EXTRACTION_RULES.get(protocol_id or "")
        if rule is not None and rule.sport == sport:
            tests[row.id] = protocol_id
    return tests


class _ProtocolReading(BaseModel):
    """One explicit test as its own data reads, whatever the day it is read on: the small
    result :func:`_read_evidence` keeps per activity and request, never the stream."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    activity_id: uuid.UUID
    #: The recording's own id, which a re-transform keeps (``activity_id`` is minted anew): what a
    #: same-start tie breaks on.
    raw_activity_id: uuid.UUID
    started_at: datetime
    planned_session_id: str
    protocol_id: str
    #: The day the test was ridden on the athlete's calendar, never the UTC date of its
    #: start (BH-59).
    source_date: date
    observed_mean: float
    block_means: tuple[float, ...]
    pacing_cv: float
    fade: float
    minute_cv: float
    zero_share: float | None
    zeros_read_as_pause: bool
    conditions: RetestConditions


class _SessionHr(BaseModel):
    """One pool session's heart rate as the provisional LTHR reads it: the highest 60-s mean
    and the hardest steady 20-minute mean (None when no window qualifies)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    peak: float | None
    best: float | None


#: How many activities' evidence one batch of :func:`_read_evidence` loads, of each kind: a
#: batch holds the stored payloads of at most twice this many and decodes one at a time.
_EVIDENCE_BATCH = 30


def _read_evidence(
    db: Session, tests: dict[uuid.UUID, str], pool_ids: Iterable[uuid.UUID],
) -> tuple[dict[uuid.UUID, _ProtocolReading | None], dict[uuid.UUID, _SessionHr | None]]:
    """Read each protocol test (``{activity id: protocol id}``) and provisional-LTHR pool
    session not yet read in this request, and return the request's readings.

    A test's reading depends on its own laps, report, stream and raw row alone, never on the
    day it is read on, so it is read once per request and tenant and every horizon's window
    reuses it (a ``None`` reading is a refused test, or a session with no HR stream). The
    evidence loads in batches of ``_EVIDENCE_BATCH``, one statement per source, and only the
    readings are kept. Outside a memo nothing is kept between calls.
    """
    protocol = memoized(("protocol_readings", tenant_key()), dict)
    pool = memoized(("pool_hr_readings", tenant_key()), dict)
    tests = {activity_id: protocol_id for activity_id, protocol_id in tests.items() if activity_id not in protocol}
    test_ids = list(tests)
    pool_ids = [activity_id for activity_id in dict.fromkeys(pool_ids) if activity_id not in pool]
    for start in range(0, max(len(test_ids), len(pool_ids)), _EVIDENCE_BATCH):
        batch = test_ids[start:start + _EVIDENCE_BATCH]
        _read_evidence_batch(db, {i: tests[i] for i in batch}, pool_ids[start:start + _EVIDENCE_BATCH],
                             protocol, pool)
    return protocol, pool


def _read_evidence_batch(
    db: Session, tests: dict[uuid.UUID, str], pool_ids: list[uuid.UUID],
    protocol: dict[uuid.UUID, _ProtocolReading | None], pool: dict[uuid.UUID, _SessionHr | None],
) -> None:
    from traen.analytics.activity_columns import HEAVY_ACTIVITY_COLUMNS
    from traen.db.scoped import session_reports_by_raw_id

    eligible: list[tuple[ActivityResult, str]] = []
    if tests:
        # `weather` stays loaded: the conditions block reads it (#138), and a
        # deferred column would cost one lazy load per eligible test instead.
        heavy = [defer(col) for col in HEAVY_ACTIVITY_COLUMNS if col.key != "weather"]
        # In the order the candidates leave in (`derive_workout_candidates`), so a batch reads alike.
        activities = db.execute(
            select(ActivityResult).where(ActivityResult.id.in_(list(tests)))
            .order_by(ActivityResult.started_at.desc(), ActivityResult.raw_activity_id.desc())
            .options(*heavy, selectinload(ActivityResult.splits))
        ).scalars().all()
        # Post-session records for these activities. On a device-synced test this is
        # the athlete's only durable effort rating, so the maximality gate has to see
        # it or a genuinely maximal test is refused for want of a report that exists.
        reports = session_reports_by_raw_id(db, [a.raw_activity_id for a in activities])
        eligible = [
            (activity, tests[activity.id]) for activity in activities
            if credible_maximality(activity, reports.get(activity.raw_activity_id))
        ]
    stream_ids = list(dict.fromkeys([activity.id for activity, _ in eligible] + pool_ids))
    rows = db.execute(
        select(ActivityStream).where(ActivityStream.activity_result_id.in_(stream_ids))
        .options(undefer(ActivityStream.payload))
    ).scalars() if stream_ids else []
    # Decoded one activity at a time, below: the batch holds the stored payloads only.
    payloads = {row.activity_result_id: row.payload for row in rows}
    facts = raw_condition_facts(db, [activity.raw_activity_id for activity, _ in eligible])
    zone = athlete_zone()
    readings: dict[uuid.UUID, _ProtocolReading | None] = dict.fromkeys(tests)
    for activity, protocol_id in eligible:
        payload = payloads.get(activity.id)
        readings[activity.id] = _read_protocol(
            activity, protocol_id, decode_stream(payload) if payload is not None else None,
            facts.get(activity.raw_activity_id), zone,
        )
    hr = {
        activity_id: _read_session_hr(decode_stream(payloads[activity_id]) if activity_id in payloads else None)
        for activity_id in pool_ids
    }
    # Kept only once the whole batch is read: a failure leaves nothing behind for a later
    # read of the same request to mistake for a refusal.
    protocol.update(readings)
    pool.update(hr)


def _read_protocol(
    activity: ActivityResult, protocol_id: str, stream: StreamPayload | None,
    facts: RawConditionFacts | None, zone: tzinfo,
) -> _ProtocolReading | None:
    """One explicit test through every gate the extractor holds it to, or None if refused."""
    rule = PROTOCOL_EXTRACTION_RULES[protocol_id]
    if BLOCKING_ANOMALIES.intersection(activity.anomalies or []):
        return None
    main = main_protocol_split(
        activity.splits,
        target_duration_seconds=rule.target_duration_seconds,
        duration_tolerance_seconds=rule.duration_tolerance_seconds,
    )
    if main is None:
        return None
    main_split, start_seconds = main
    if rule.sport == AnchorSport.RUNNING and not run_course_is_credible(main_split):
        return None
    if stream is None:
        return None
    end_seconds, paused = lap_wall_clock_end(activity.splits, main_split, stream)
    window = protocol_window(
        stream,
        channel=rule.output_channel,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        active_seconds=main_split.duration_seconds,
        paused=paused,
    )
    if window is None or not window.sustained:
        # Not sustained (F7): an interval set with 0 W recoveries, or that much coasting, is
        # no test, and it is refused before the pacing gates read it.
        return None
    values = window.values
    profile = pacing_profile(values, step_s=stream.step_s)
    if profile is None or failed_pacing_gates(profile, rule):
        return None
    return _ProtocolReading(
        activity_id=activity.id,
        raw_activity_id=activity.raw_activity_id,
        started_at=activity.started_at,
        planned_session_id=activity.planned_session_id,
        protocol_id=protocol_id,
        source_date=athlete_day(activity.started_at, zone),
        observed_mean=statistics.mean(values),
        block_means=profile.block_means,
        pacing_cv=profile.cv,
        fade=profile.fade,
        minute_cv=profile.minute_cv,
        zero_share=window.zero_share,
        zeros_read_as_pause=window.zeros_read_as_pause,
        # The conditions this administration was run in (#138), so
        # a repeat battery can be certified matched-condition.
        conditions=retest_conditions_for(activity, facts),
    )


def _read_session_hr(stream: StreamPayload | None) -> _SessionHr | None:
    """One pool session's heart rate, or None when it has no stream or no HR channel."""
    hr = stream.channels.get("hr") if stream is not None else None
    if not hr:
        return None
    return _SessionHr(
        peak=_peak_rolling_mean(hr, step_s=stream.step_s),
        best=_best_steady_window_mean(hr, step_s=stream.step_s),
    )


def derive_workout_candidates(
    db: Session,
    sport: AnchorSport,
    as_of: datetime,
    activity_horizon: datetime | None = None,
) -> list[AnchorCandidate]:
    """Extract candidates only from explicit, structurally valid test protocols.

    Ordinary threshold-labelled workouts remain observations. They do not prove
    maximality or identify a physiological threshold, regardless of lap stability.
    LTHR is never auto-derived as a PROTOCOL result because the stored activity
    does not prove a chest-strap source or preserve a validated protocol-specific
    tail window; the low-trust provisional estimate an anchorless athlete gets
    instead lives in :func:`derive_provisional_lthr_candidates`.

    Three steps, so a page that reads several days pays for each test once: the protocol
    lookup for the window ending at the evidence end (:func:`evidence_end`: ``as_of``, or a
    scoring read's earlier ``activity_horizon``; :func:`_protocol_tests`), each test's reading
    (:func:`_read_evidence`, once per request), and this date's own step: the recency and the
    outlier cap, both on ``as_of`` (:func:`_candidate_on`).
    """
    if sport == AnchorSport.SWIMMING:
        return []
    tests = _protocol_tests(db, sport, evidence_end(as_of, activity_horizon))
    if not tests:
        return []
    protocol, _ = _read_evidence(db, tests, ())
    readings = [reading for activity_id in tests if (reading := protocol[activity_id]) is not None]
    if not readings:
        return []
    caps = _stored_protocol_caps(db, read_day(as_of))
    # The candidates leave in this order, and it decides a same-day tie: the service sorts
    # by day and `select_authoritative` by rank, both stably, so of two tests one day the
    # one listed first is selected. The latest start first, then the higher recording id, so the
    # order is total, never a read's, and the same after a re-transform mints new result ids
    # (`_STORED_ORDER` is the stored rows' rule; `_provisional_pool` breaks its ties alike).
    readings.sort(key=lambda reading: (reading.started_at, reading.raw_activity_id), reverse=True)
    return [_candidate_on(reading, as_of, caps) for reading in readings]


def _candidate_on(
    reading: _ProtocolReading, as_of: datetime, caps: dict[tuple[AnchorSport, AnchorId], float],
) -> AnchorCandidate:
    """One test's candidate as read on ``as_of``: its recency and band, and the outlier cap."""
    rule = PROTOCOL_EXTRACTION_RULES[reading.protocol_id]
    mean_val = reading.observed_mean * rule.value_multiplier
    outlier = OutlierStatus.NONE
    stored_cap = caps.get((rule.sport, rule.anchor_id))
    if stored_cap is not None and mean_val > stored_cap * HIGH_OUTLIER_RATIO:
        outlier = OutlierStatus.POSSIBLE_HIGH_OUTLIER

    # Its recency counts from the same horizon day a stored candidate's does (`_to_pydantic`),
    # so a derived and a declared result of one day stand level.
    recency = max(0, (read_day(as_of) - reading.source_date).days)
    formula = f"{rule.value_multiplier:g} × {rule.target_duration_seconds // 60}-min mean {rule.output_channel}"
    return AnchorCandidate(
        anchor_id=rule.anchor_id,
        value=mean_val,
        unit=rule.unit,
        display_value=_format_display(rule.anchor_id, mean_val, rule.unit)[0],
        display_unit=_format_display(rule.anchor_id, mean_val, rule.unit)[1],
        source_type=CandidateSourceType.PROTOCOL_TEST,
        source_date=reading.source_date,
        recency_days=recency,
        staleness_band=_staleness_band_for(rule.anchor_id, recency),
        derivation_method=f"{reading.protocol_id}: {formula}",
        evidence_ref={
            "activity_id": str(reading.activity_id),
            "planned_session_id": reading.planned_session_id,
            "test_protocol_id": reading.protocol_id,
            "observed_mean": round(reading.observed_mean, 3),
            # The shape the pacing gate judged, so the candidate can be
            # audited against the same numbers the reviewed path shows.
            "block_means": [round(b, 1) for b in reading.block_means],
            "pacing_cv": round(reading.pacing_cv, 4),
            "fade": round(reading.fade, 4),
            "minute_cv": round(reading.minute_cv, 4),
            # What the window's zeros were read as (BH-06): the coasting share the
            # mean counts, or None where a 0 could not be told from a pause.
            "zero_share": reading.zero_share,
            "zeros_read_as_pause": reading.zeros_read_as_pause,
            # The conditions this administration was run in (#138), so
            # a repeat battery can be certified matched-condition.
            "conditions": reading.conditions.model_dump(mode="json"),
        },
        evidence_summary=(
            f"Explicit {reading.protocol_id} plan; one uninterrupted "
            f"{rule.target_duration_seconds // 60}-min effort; RPE≥{MIN_PROTOCOL_RPE}; "
            "stream coverage and pacing gates passed"
        ),
        # The planned protocol, stream coverage, RPE, and pacing are known;
        # environment and full protocol conduct are not independently
        # verified, so this automatic estimate must remain moderate.
        protocol_quality=ProtocolQuality.UNKNOWN,
        outlier_status=outlier,
        supporting_efforts_count=1,
        sport_specificity_ok=True,
    )


# ---------------------------------------------------------------------------
# derive_provisional_lthr_candidates — a floor-biased LTHR for the anchorless
# athlete, read out of ordinary sessions (audit §2.5)
# ---------------------------------------------------------------------------

#: The anchor the provisional estimate exists for, per HR sport. Public because
#: the SERVICE checks it before spending a memo slot: a sync/retransform walks
#: one `as_of` per activity day, so an athlete with an LTHR on file must pay
#: nothing per day rather than a call that returns [].
PROVISIONAL_LTHR_ANCHORS: dict[AnchorSport, AnchorId] = {
    AnchorSport.CYCLING: AnchorId.LTHR_CYCLING,
    AnchorSport.RUNNING: AnchorId.LTHR_RUNNING,
}


def holds_off_provisional_lthr(candidate: AnchorCandidate) -> bool:
    """Whether a stored candidate stands in the provisional LTHR's place (``stored_anchor_ids``).

    Every stored source does but a bare declaration (``MANUAL_ENTRY``: a number with no protocol;
    one naming a protocol or a reviewed recording is ``PROTOCOL_TEST``) and a vendor estimate
    (``VENDOR_ESTIMATE``). The estimate (``SUBMAX_MODEL``) outranks both on ``SOURCE_TIER``, and
    both are context-only for load, so letting either switch the estimate off left the sport
    costed per hour while ``declare_threshold`` answered that a bare number sets no zones, session
    targets or load (WP42, F43, and its science post-review's vendor case;
    ``tests/traen/analytics/test_zones_view.py``)."""
    return candidate.source_type not in _BELOW_THE_PROVISIONAL_LTHR


#: The stored sources the provisional LTHR outranks and that never score load: they do not hold it off.
_BELOW_THE_PROVISIONAL_LTHR = frozenset({CandidateSourceType.MANUAL_ENTRY, CandidateSourceType.VENDOR_ESTIMATE})

#: A session whose HR channel is itself suspect is not evidence about heart
#: rate: the file did not parse, or the transform saw a sustained HR gap. A
#: recording flagged as a glitch is left out too (``_hr_evidence``, through
#: :func:`athlete_flagged`); the rest of ``BLOCKING_ANOMALIES`` is not read here.
_PROVISIONAL_LTHR_BLOCKING_ANOMALIES: frozenset[str] = frozenset({"fit_parse_failed", "hr_dropouts"})

#: The "highest HR seen" the plausibility fraction is measured against — a
#: 60-second rolling mean, so one optical spike cannot set it.
_PEAK_WINDOW_SECONDS = 60


@dataclass(frozen=True)
class _SessionBest:
    """One scanned session's contribution: its hardest steady window, and what
    produced it. ``hr_source`` is the ``HrSource`` value (or ``unclassified``
    when the transform never decided), which is what the paired-sensor
    preference and the reported sensor mix both read."""

    bpm: float
    started_at: datetime
    activity_id: str
    hr_source: str


class ProvisionalLthrEvidence(BaseModel):
    """What one provisional LTHR rests on — the candidate's ``evidence_ref``.

    Everything a reviewer needs to audit the number against the same sessions:
    the recipe, the per-session bests it was taken from, which sensor produced
    them, whether the strap-only subset was used, and the two plausibility
    readings the sentence is built from. ``sessions_scanned`` counts every
    eligible session the paged scan actually read, which is the population the
    ``peak_60s_hr_bpm`` fraction is measured against — ``sessions_qualifying``
    is the smaller set that yielded a steady window at all.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    recipe: str
    window_seconds: int
    factor: float
    sessions_scanned: int
    sessions_qualifying: int
    session_bests_bpm: list[float]
    contributing_activity_ids: list[str]
    hr_sources: dict[str, int]
    sensor_basis: str
    spread_bpm: float
    unstable: bool
    peak_60s_hr_bpm: float | None
    fraction_of_peak: float | None
    floor_suspected: bool
    citation: str


def _rolling_mean_stats(
    values: list[float | None], *, step_s: int, window_seconds: int
) -> list[tuple[float, float]]:
    """``(mean, cv)`` of every well-covered ``window_seconds`` window over the series.

    One pass with prefix sums, so a three-hour stream costs the same per sample
    as a thirty-minute one. Samples that are ``None`` or non-positive are
    missing, not zero: they leave the sums and the count alike, and a window
    with fewer than ``MIN_PROTOCOL_STREAM_COVERAGE`` of its samples present is
    not reported at all (the same coverage floor the protocol extractor uses).
    """
    if step_s <= 0 or not values:
        return []
    width = max(1, round(window_seconds / step_s))
    if len(values) < width:
        return []
    count = [0]
    total = [0.0]
    squares = [0.0]
    for value in values:
        valid = value is not None and value > 0
        count.append(count[-1] + (1 if valid else 0))
        total.append(total[-1] + (float(value) if valid else 0.0))
        squares.append(squares[-1] + (float(value) ** 2 if valid else 0.0))
    floor = width * MIN_PROTOCOL_STREAM_COVERAGE
    out: list[tuple[float, float]] = []
    for start in range(0, len(values) - width + 1):
        end = start + width
        n = count[end] - count[start]
        if n < floor:
            continue
        mean = (total[end] - total[start]) / n
        if mean <= 0:
            continue
        variance = max(0.0, (squares[end] - squares[start]) / n - mean * mean)
        out.append((mean, math.sqrt(variance) / mean))
    return out


def _best_steady_window_mean(values: list[float | None], *, step_s: int) -> float | None:
    """The hardest STEADY 20-minute window of one session, or None when none is.

    Steady means a CV at or below ``LTHR_MAX_CV`` across the window — the same
    bound the reviewed LTHR path uses to tell a sustained effort from an
    interval set. An interval session with no continuous hard 20 minutes
    contributes nothing, which is the point: its average would be a number
    about the recoveries as much as about the work.
    """
    steady = [
        mean
        for mean, cv in _rolling_mean_stats(values, step_s=step_s, window_seconds=PROVISIONAL_LTHR_WINDOW_SECONDS)
        if cv <= LTHR_MAX_CV
    ]
    return max(steady) if steady else None


def _peak_rolling_mean(values: list[float | None], *, step_s: int) -> float | None:
    """The highest 60-second mean HR of one session (any steadiness)."""
    stats = _rolling_mean_stats(values, step_s=step_s, window_seconds=_PEAK_WINDOW_SECONDS)
    return max((mean for mean, _ in stats), default=None)


#: The provisional LTHR's pool, as light metadata: every session long enough, with an
#: average HR (a run its strap measured too little of has none, `StrapHr`) and a stored
#: stream (`activity_streams.activity_result_id` is unique, so the join adds no duplicate rows).
_POOL = (
    select(
        ActivityResult.id,
        ActivityResult.raw_activity_id,
        ActivityResult.started_at,
        ActivityResult.hr_source,
        ActivityResult.anomalies,
        ActivityResult.avg_hr,
        ActivityResult.sport_type,
    )
    .join(ActivityStream, ActivityStream.activity_result_id == ActivityResult.id)
    .where(
        ActivityResult.duration_minutes >= PROVISIONAL_LTHR_MIN_SESSION_MINUTES,
        ActivityResult.avg_hr.is_not(None),
    )
)


def _provisional_pool(db: Session, sport: AnchorSport, end: datetime) -> list:
    """The sport's pool in the lookback ending at ``end``, in the order it is read: the
    highest whole-session mean HR first, then the latest, then the higher RAW id, a total
    order so a page boundary is stable. The raw id, never the result's: every transform mints
    a new result id, so two tied sessions ordered on it could swap places between two passes
    of one retransform, and the estimate with them.

    Under the snapshot's whole-table memo one read serves every sport and date; on a
    bounded screen one read per window, unless :func:`prime_threshold_reads` seeded it.
    """
    floor, end = _window(end, PROVISIONAL_LTHR_LOOKBACK_DAYS)
    kind = SPORT_TYPES[sport]
    if bulk_memo_reads():
        # UTCDateTime returns naive UTC, including for aware input bounds.
        from traen.timezone import naive_utc

        rows = memoized(("provisional_pool", tenant_key()), lambda: db.execute(_POOL.where(
            ActivityResult.sport_type.in_([SPORT_TYPES[s] for s in PROVISIONAL_LTHR_ANCHORS]),
        )).all())
        rows = [r for r in rows if r.sport_type == kind and floor <= r.started_at <= naive_utc(end)]
    else:
        rows = memoized(("provisional_pool_window", tenant_key(), sport, end), lambda: db.execute(_POOL.where(
            ActivityResult.sport_type == kind, ActivityResult.started_at >= floor,
            ActivityResult.started_at <= end,
        )).all())
    return sorted(rows, key=lambda r: (r.avg_hr, r.started_at, r.raw_activity_id), reverse=True)


def _hr_evidence(page: list) -> list:
    """A page's sessions whose HR is evidence: an HR-suspect session is not, nor a recording
    flagged as a glitch (:func:`athlete_flagged`), and neither costs a stream decode, so each is
    dropped before the payloads are fetched. A dropped session leaves its place in the page, so
    the page fills from deeper in the pool exactly as for an HR-suspect one."""
    return [
        row for row in page
        if not _PROVISIONAL_LTHR_BLOCKING_ANOMALIES.intersection(row.anomalies or [])
        and not athlete_flagged(row.anomalies)
    ]


def _first_pool_page(db: Session, sport: AnchorSport, end: datetime) -> list:
    """The sessions every provisional read to evidence ``end`` decodes: its pool's first page."""
    return _hr_evidence(_provisional_pool(db, sport, end)[:PROVISIONAL_LTHR_SCAN_LIMIT])


def derive_provisional_lthr_candidates(
    db: Session,
    sport: AnchorSport,
    as_of: datetime,
    *,
    stored_anchor_ids: set[AnchorId] | frozenset[AnchorId],
    activity_horizon: datetime | None = None,
) -> list[AnchorCandidate]:
    """A provisional LTHR for the sport, read out of ordinary sessions — or nothing.

    Exists for the athlete with no protocol test: without it every session is
    ``unclassified`` and every load a per-hour constant, forever. It is emitted
    ONLY when the anchor has no stored candidate that holds it off (``stored_anchor_ids``
    is what the pipeline loaded for the sport, through :func:`holds_off_provisional_lthr`),
    so a protocol, lab, race or workout row always takes precedence by construction
    rather than by ranking; ``SOURCE_TIER`` dominates it a second time for the trustworthy
    sources. A bare declaration or a vendor estimate does not hold it off: each ranks below the
    estimate and is context-only for load.

    The recipe (constants and their sources in ``config``): the hardest sessions
    of the ``PROVISIONAL_LTHR_LOOKBACK_DAYS`` days that end at the evidence end
    (:func:`evidence_end`: ``as_of``, or a scoring read's ``activity_horizon``, so the
    session being scored is never in its own pool) by whole-session average
    HR (at least ``PROVISIONAL_LTHR_MIN_SESSION_MINUTES`` long, with a stored HR
    stream and no blocking anomaly) each yield their best STEADY 20-minute mean
    HR; the estimate is ``PROVISIONAL_LTHR_FACTOR`` (1.0) times the median of the
    top ``PROVISIONAL_LTHR_TOP_SESSIONS`` of those, and needs at least
    ``PROVISIONAL_LTHR_MIN_SESSIONS`` qualifying sessions to exist at all. When
    ``PROVISIONAL_LTHR_MIN_SESSIONS`` of the qualifying sessions carry a PAIRED
    sensor, the estimate is taken from those alone: a wrist cadence-lock is
    flatter than a real effort, so the steadiness bound cannot see it.

    That pool is ordered by whole-session mean HR — a proxy an interval session
    wins and a steady session loses — so it is read a page at a time
    (``PROVISIONAL_LTHR_SCAN_LIMIT``) until enough sessions qualify or
    ``PROVISIONAL_LTHR_MAX_SCAN`` have been read. A single page let twelve
    interval or HR-suspect sessions crowd out the steady ones beneath them and
    left a hard-training athlete with nothing. The first page is always read in
    full, so the common case is one batch of streams and the same answer as before.
    The pool itself is light metadata (:func:`_provisional_pool`), and each
    session's HR is read once per request whatever the number of dates
    (:func:`_read_evidence`).

    What it is and is not: a FLOOR-biased estimate. A true maximal 20-30-minute
    effort sits only ~3 % above the MLSS/45-60-min heart rate (Vobejda 2023;
    Quittmann 2023), so the number can barely read high, but it reads low by
    exactly as much as the athlete's hardest sustained effort fell short of
    threshold — which nothing in a training log can measure. Wrist-optical HR
    is admissible here precisely because the anchor is provisional: it never
    sets a zone or a session target (``usable_for_zone_setting`` is False by
    the selector's low-trust rule), and the sensor mix is written into the
    derivation so a reader knows what produced it. ``ProtocolQuality.POOR``
    rather than ``UNKNOWN``: the quality of the protocol is not unknown, there
    was no protocol — the value must never be mistaken for a conducted test,
    and the only consumers of the field never reach the branch where it would
    have mattered.
    """
    anchor_id = PROVISIONAL_LTHR_ANCHORS.get(sport)
    if anchor_id is None or anchor_id in stored_anchor_ids:
        return []

    pool = _provisional_pool(db, sport, evidence_end(as_of, activity_horizon))
    bests: list[_SessionBest] = []
    peak: float | None = None
    scanned = 0
    for offset in range(0, PROVISIONAL_LTHR_MAX_SCAN, PROVISIONAL_LTHR_SCAN_LIMIT):
        page = pool[offset:offset + PROVISIONAL_LTHR_SCAN_LIMIT]
        if not page:
            break
        rows = _hr_evidence(page)
        _, readings = _read_evidence(db, {}, [row.id for row in rows])
        for row in rows:
            reading = readings[row.id]
            if reading is None:
                continue
            scanned += 1
            if reading.peak is not None:
                peak = reading.peak if peak is None else max(peak, reading.peak)
            if reading.best is None:
                continue
            bests.append(
                _SessionBest(
                    bpm=reading.best,
                    started_at=row.started_at,
                    activity_id=str(row.id),
                    hr_source=row.hr_source.value if row.hr_source is not None else "unclassified",
                )
            )
        # The page is always finished before this: the estimate is the median of
        # the best three of a page, not of the first three that happened to
        # qualify. A short page means the pool is exhausted.
        if len(bests) >= PROVISIONAL_LTHR_MIN_SESSIONS or len(page) < PROVISIONAL_LTHR_SCAN_LIMIT:
            break
    if len(bests) < PROVISIONAL_LTHR_MIN_SESSIONS:
        return []

    # The strap-only subset when there is one (see PROVISIONAL_LTHR_PREFER_
    # PAIRED_SENSOR): a cadence-locked wrist trace is flat, plausible, and
    # invisible to every other gate here.
    paired = [b for b in bests if b.hr_source == HrSource.PAIRED_SENSOR.value]
    if PROVISIONAL_LTHR_PREFER_PAIRED_SENSOR and len(paired) >= PROVISIONAL_LTHR_MIN_SESSIONS:
        considered, sensor_basis = paired, HrSource.PAIRED_SENSOR.value
    else:
        considered, sensor_basis = bests, "mixed"

    considered = sorted(considered, key=lambda b: b.bpm, reverse=True)
    top = considered[:PROVISIONAL_LTHR_TOP_SESSIONS]
    value = float(round(statistics.median(b.bpm for b in top) * PROVISIONAL_LTHR_FACTOR))
    spread = round(top[0].bpm - top[-1].bpm, 1)
    unstable = spread > PROVISIONAL_LTHR_UNSTABLE_SPREAD_BPM
    fraction = round(value / peak, 3) if peak else None
    floor_suspected = fraction is not None and fraction < PROVISIONAL_LTHR_LOW_FRACTION_OF_PEAK

    sources: dict[str, int] = {}
    for best_session in top:
        sources[best_session.hr_source] = sources.get(best_session.hr_source, 0) + 1
    source_mix = ", ".join(f"{name} {n}" for name, n in sorted(sources.items(), key=lambda kv: (-kv[1], kv[0])))
    window_minutes = PROVISIONAL_LTHR_WINDOW_SECONDS // 60
    recipe = (
        f"median of top-{len(top)} best steady {window_minutes}-min mean HR x {PROVISIONAL_LTHR_FACTOR:g} "
        f"over {len(considered)} sessions"
    )
    evidence = ProvisionalLthrEvidence(
        recipe=recipe,
        window_seconds=PROVISIONAL_LTHR_WINDOW_SECONDS,
        factor=PROVISIONAL_LTHR_FACTOR,
        sessions_scanned=scanned,
        sessions_qualifying=len(bests),
        session_bests_bpm=[round(b.bpm, 1) for b in top],
        contributing_activity_ids=[b.activity_id for b in top],
        hr_sources=sources,
        sensor_basis=sensor_basis,
        spread_bpm=spread,
        unstable=unstable,
        peak_60s_hr_bpm=round(peak, 1) if peak is not None else None,
        fraction_of_peak=fraction,
        floor_suspected=floor_suspected,
        citation=PROVISIONAL_LTHR_CITATION,
    )
    sentence = (
        f"provisional LTHR estimated from ordinary sessions, not a test — the median of the {len(top)} "
        f"hardest steady {window_minutes}-min HR windows in {len(considered)} sessions ({source_mix}); "
        "for load and session classification, never a zone, a prescription or an export target, while "
        "adherence and the session reads score an `of: lthr_*` bout against it; a floor if no hard "
        "sustained effort occurred; replace it with a threshold test (test_review, then declare_threshold)"
    )
    if unstable:
        sentence += f"; the {len(top)} hardest sessions disagree by {spread:g} bpm"
    if floor_suspected:
        sentence += (
            f"; it is only {fraction * 100:.0f} % of the highest 60-s HR in the {scanned} sessions "
            "scanned, so read it as a floor"
        )

    # The newest session it rests on, on the athlete's calendar (BH-59).
    source_date = athlete_day(max(b.started_at for b in top))
    recency = max(0, (read_day(as_of) - source_date).days)
    return [
        AnchorCandidate(
            anchor_id=anchor_id,
            value=value,
            unit="bpm",
            display_value=_format_display(anchor_id, value, "bpm")[0],
            display_unit=_format_display(anchor_id, value, "bpm")[1],
            source_type=CandidateSourceType.SUBMAX_MODEL,
            source_date=source_date,
            recency_days=recency,
            staleness_band=_staleness_band_for(anchor_id, recency),
            derivation_method=f"provisional: {recipe} ({source_mix}) [{PROVISIONAL_LTHR_CITATION}]",
            evidence_ref=evidence.model_dump(mode="json"),
            evidence_summary=sentence,
            protocol_quality=ProtocolQuality.POOR,
            outlier_status=OutlierStatus.NONE,
            # The efforts the value actually rests on — the strap-only subset
            # when the preference above took it, else every qualifying session.
            supporting_efforts_count=len(considered),
            sport_specificity_ok=True,
        )
    ]
