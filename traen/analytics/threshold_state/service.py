from __future__ import annotations

from datetime import date, datetime, timedelta

import structlog
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from traen.analytics.threshold_state.actions import build_action_flags
from traen.analytics.threshold_state.candidates import (
    PROVISIONAL_LTHR_ANCHORS,
    derive_provisional_lthr_candidates,
    evidence_end,
    holds_off_provisional_lthr,
    stored_candidate_rows,
    stored_candidates_for_sport,
    workout_candidates_for_sport,
)
from traen.analytics.threshold_state.config import PROTOCOL_LOOKBACK_DAYS
from traen.analytics.threshold_state.horizon import LOOKBACK_DAYS, lookback_leaves_on, read_day
from traen.analytics.threshold_state.models import (
    AnchorConfidence,
    AnchorFamily,
    AnchorId,
    AnchorSport,
    ConfidenceBlock,
    ConfidenceLevel,
    Interpretation,
    RawEvidence,
    SelectionStatus,
    SportThresholdState,
    ThresholdStateResult,
    UseCaseRecommendation,
)
from traen.analytics.threshold_state.selector import (
    TRUSTWORTHY_SOURCES,
    filter_candidates,
    score_confidence,
    select_authoritative,
)
from traen.analytics.threshold_state.status import STALE_BANDS
from traen.analytics.threshold_state.vocabulary import anchor_name, anchor_names, sport_word
from traen.db.errors import log_swallowed
from traen.db.models import ThresholdAnchorCandidate
from traen.memo import bulk_memo_reads, memoized, tenant_key

logger = structlog.get_logger(__name__)

# Sport -> first-class anchors
SPORT_ANCHORS: dict[AnchorSport, list[AnchorId]] = {
    AnchorSport.CYCLING: [
        AnchorId.FTP,
        AnchorId.CRITICAL_POWER,
        AnchorId.W_PRIME,
        AnchorId.LTHR_CYCLING,
        AnchorId.HR_MAX_CYCLING,
        AnchorId.LT1_POWER,
    ],
    AnchorSport.RUNNING: [
        AnchorId.THRESHOLD_PACE,
        AnchorId.CRITICAL_SPEED,
        AnchorId.D_PRIME,
        AnchorId.LTHR_RUNNING,
        AnchorId.HR_MAX_RUNNING,
        AnchorId.LT1_PACE,
    ],
    AnchorSport.SWIMMING: [AnchorId.CSS, AnchorId.LT1_PACE_SWIM],
}

_FAMILY_MEMBERSHIP: dict[AnchorFamily, set[AnchorId]] = {
    AnchorFamily.UPPER_BOUNDARY: {
        AnchorId.FTP,
        AnchorId.CRITICAL_POWER,
        AnchorId.THRESHOLD_PACE,
        AnchorId.CRITICAL_SPEED,
        AnchorId.CSS,
    },
    AnchorFamily.LOWER_BOUNDARY: {AnchorId.LT1_POWER, AnchorId.LT1_PACE, AnchorId.LT1_PACE_SWIM},
    AnchorFamily.INTERNAL_LOAD: {AnchorId.LTHR_CYCLING, AnchorId.LTHR_RUNNING},
    AnchorFamily.ANAEROBIC_CAPACITY: {AnchorId.W_PRIME, AnchorId.D_PRIME},
    AnchorFamily.MAXIMAL_INTERNAL: {AnchorId.HR_MAX_CYCLING, AnchorId.HR_MAX_RUNNING},
}

#: THE rule for the ``set_zones`` and ``session_targeting`` recommendations, per sport, in
#: order: the first anchor the anchor list itself calls usable (``usable_for_zone_setting``,
#: what ``thresholds`` publishes as ``usable_zones``) is recommended. The upper-boundary power
#: or pace anchors come first; where none of them is usable, the sport's LTHR sets HR zones
#: and HR targets (the toolkit evaluation's item 7: an athlete with a usable LTHR and a stale
#: FTP read ``usable_zones: true`` on the LTHR beside "no usable anchor"). Swim has no LTHR.
ZONE_ANCHOR_PRIORITY: dict[AnchorSport, tuple[AnchorId, ...]] = {
    sport: tuple(a for a in anchors if a in _FAMILY_MEMBERSHIP[AnchorFamily.UPPER_BOUNDARY])
    + tuple(a for a in anchors if a in _FAMILY_MEMBERSHIP[AnchorFamily.INTERNAL_LOAD])
    for sport, anchors in SPORT_ANCHORS.items()
}


def _resolve_sports(
    db: Session,
    sports: list[AnchorSport] | None,
    as_of: datetime,
) -> list[AnchorSport]:
    if sports:
        return sports
    cutoff = read_day(as_of) - timedelta(days=LOOKBACK_DAYS)
    # The sports in the enum's order, whichever read found them: neither read orders its rows,
    # so the order they came back in would set the order of every per-sport list a tool prints.
    if bulk_memo_reads():
        found = {r.sport for r in stored_candidate_rows(db) if r.source_date >= cutoff}
    else:
        rows = db.execute(
            select(ThresholdAnchorCandidate.sport).where(ThresholdAnchorCandidate.source_date >= cutoff).distinct()
        )
        found = {r[0] for r in rows.all()}
    return [sport for sport in AnchorSport if sport in found] or list(AnchorSport)


def _resolve_anchor_ids(
    sport: AnchorSport,
    anchor_ids: list[AnchorId] | None,
    families: list[AnchorFamily] | None,
) -> list[AnchorId]:
    base = SPORT_ANCHORS[sport]
    if anchor_ids:
        return [a for a in anchor_ids if a in base]
    if families:
        members: set[AnchorId] = set()
        for f in families:
            members.update(_FAMILY_MEMBERSHIP.get(f, set()))
        return [a for a in base if a in members]
    return list(base)


def _overall_confidence(
    use_case_recs: list[UseCaseRecommendation],
    confidences: list[AnchorConfidence],
) -> ConfidenceLevel:
    """Operationally weighted rollup: confidence of the set_zones anchor.

    Returns INSUFFICIENT if no usable set_zones anchor exists.
    """
    chosen = next(
        (r.recommended_anchor for r in use_case_recs if r.use_case == "set_zones"),
        None,
    )
    if chosen is None:
        return ConfidenceLevel.INSUFFICIENT
    by_id = {c.anchor_id: c for c in confidences}
    c = by_id.get(chosen)
    return c.confidence_level if c else ConfidenceLevel.INSUFFICIENT


def _use_case_recommendations(anchors, confs, sport) -> list[UseCaseRecommendation]:
    """What each use case should be prescribed from, read off the anchor list's own usability
    flag (``ZONE_ANCHOR_PRIORITY`` names the order). A recommendation can therefore never name
    an anchor the list calls unusable, nor miss one the list calls usable."""
    cby = {c.anchor_id: c for c in confs}

    def _first_usable(priority) -> AnchorId | None:
        # The same flag the anchor list publishes as `usable_zones` — and nothing beside it: the
        # selector sets it only for a selected (authoritative or provisional) anchor.
        return next((aid for aid in priority if (c := cby.get(aid)) is not None and c.usable_for_zone_setting), None)

    priority = ZONE_ANCHOR_PRIORITY[sport]
    upper = [a for a in priority if a in _FAMILY_MEMBERSHIP[AnchorFamily.UPPER_BOUNDARY]]
    chosen = _first_usable(priority)
    if chosen is None:
        rationale = "no usable anchor"
    elif chosen in upper:
        rationale = f"{anchor_name(chosen)}: the first usable of {', '.join(anchor_names(upper))}"
    else:
        rationale = (
            f"{anchor_name(chosen)}: no usable {' or '.join(anchor_names(upper))}, so HR zones and HR targets "
            "from the LTHR"
        )
    recs: list[UseCaseRecommendation] = [
        UseCaseRecommendation(use_case=use_case, recommended_anchor=chosen, rationale=rationale)
        for use_case in ("set_zones", "session_targeting")
    ]

    # severe_domain_reasoning: prefer CP/CS, fall back to FTP/threshold_pace.
    if sport == AnchorSport.CYCLING:
        preferred, fallback = AnchorId.CRITICAL_POWER, AnchorId.FTP
    elif sport == AnchorSport.RUNNING:
        preferred, fallback = AnchorId.CRITICAL_SPEED, AnchorId.THRESHOLD_PACE
    else:
        preferred = fallback = None

    if preferred is not None:
        chosen = _first_usable([preferred])
        if chosen is not None:
            rationale = f"{anchor_name(preferred)} governs severe-domain decisions when available"
        else:
            chosen = _first_usable([fallback])
            if chosen is not None:
                rationale = (
                    f"no usable {anchor_name(preferred)}; using {anchor_name(fallback)} as a coarse "
                    "severe-domain proxy"
                )
            else:
                rationale = "no usable severe-domain anchor"
        recs.append(
            UseCaseRecommendation(
                use_case="severe_domain_reasoning",
                recommended_anchor=chosen,
                rationale=rationale,
            )
        )

    return recs


def get_threshold_state(
    *,
    sports: list[AnchorSport] | None,
    anchor_ids: list[AnchorId] | None,
    anchor_families: list[AnchorFamily] | None,
    as_of: datetime,
    include_candidates: bool,
    max_candidates_per_anchor: int,
    include_stale_candidates: bool,
    session: Session,
    include_execution_flags: bool = True,
    activity_horizon: datetime | None = None,
) -> ThresholdStateResult:
    """The sanctioned threshold read (see the module docstring).

    ``max_candidates_per_anchor`` (clamped to 1-10) bounds only the newest-first
    ``raw_evidence.candidate_sets`` a caller asked for (``include_candidates``): every
    selection, confidence and flag is computed over all of an anchor's candidates, so two
    readers with different caps select the same values. ``include_stale_candidates`` does
    change the selection: the targeting read drops stale evidence before it selects.

    ``activity_horizon`` ends the activity-derived candidates (protocol extraction, the
    provisional LTHR) at that instant instead of ``as_of``; the stored candidates and every
    recency stay on ``as_of``. A read that scores an activity passes the one
    ``horizon.scoring_horizon`` gives (the rule is said there); None, every other read,
    keeps ``as_of``.

    Memoized per request on the full argument set: the dashboard's builders run
    this pipeline once per consumer with identical arguments (zones_view alone
    is called from five builders), and within one request none of its inputs
    can change. Result objects are shared — callers read them, never mutate.

    Anchor/zone-only projections disable execution flags: the trailing-week
    review enriches retest actions, never anchor selection or confidence.
    Full coaching reads retain that enrichment by default.
    """
    end = evidence_end(as_of, activity_horizon)
    key = (
        "threshold_state",
        tenant_key(),
        tuple(sports) if sports is not None else None,
        tuple(anchor_ids) if anchor_ids is not None else None,
        tuple(anchor_families) if anchor_families is not None else None,
        as_of,
        end,
        include_candidates,
        max_candidates_per_anchor,
        include_stale_candidates,
        include_execution_flags,
    )
    return memoized(
        key,
        lambda: _get_threshold_state_uncached(
            sports=sports,
            anchor_ids=anchor_ids,
            anchor_families=anchor_families,
            as_of=as_of,
            evidence_until=end,
            include_candidates=include_candidates,
            max_candidates_per_anchor=max_candidates_per_anchor,
            include_stale_candidates=include_stale_candidates,
            session=session,
            include_execution_flags=include_execution_flags,
        ),
    )


def latest_test_day(session: Session, sport: AnchorSport, as_of: datetime) -> date | None:
    """The newest day a lab test, a protocol test or a race measured the sport's power or pace threshold, whichever
    evidence is selected: selection ranks the stronger and the better repeated before the newer. None with no test in
    the year the pipeline reads."""
    found = [*stored_candidates_for_sport(session, sport, as_of), *workout_candidates_for_sport(session, sport, as_of)]
    return max((c.source_date for c in filter_candidates(found) if c.source_type in TRUSTWORTHY_SOURCES
                and c.anchor_id in _FAMILY_MEMBERSHIP[AnchorFamily.UPPER_BOUNDARY]), default=None)


def _get_threshold_state_uncached(
    *,
    sports: list[AnchorSport] | None,
    anchor_ids: list[AnchorId] | None,
    anchor_families: list[AnchorFamily] | None,
    as_of: datetime,
    evidence_until: datetime,
    include_candidates: bool,
    max_candidates_per_anchor: int,
    include_stale_candidates: bool,
    session: Session,
    include_execution_flags: bool,
) -> ThresholdStateResult:
    db = session
    sports = _resolve_sports(db, sports, as_of)

    # Execution-driven staleness (signals spec Phase 4): a sport whose recent
    # executions chronically beat their prescribed targets gets an
    # execution_exceeds_zones retest flag, independent of anchor age. Advisory
    # enrichment — its failure must never break the threshold read itself. A database error
    # surfaces, as every threshold reader expects: swallowed, it would leave the transaction
    # aborted and the reads below would fail in its place.
    try:
        from traen.analytics.execution_flags import chronic_overshoot_sports

        overshoot_map = {"bike": AnchorId.FTP, "run": AnchorId.THRESHOLD_PACE, "swim": AnchorId.CSS}
        overshoot_anchor_ids = {
            overshoot_map[s]
            for s in (chronic_overshoot_sports(db, as_of=read_day(as_of)) if include_execution_flags else ())
            if s in overshoot_map
        }
    except SQLAlchemyError:
        raise
    except Exception as exc:  # noqa: BLE001 — enrichment only; the read must survive it
        log_swallowed(logger, "threshold state: overshoot enrichment failed", exc)
        overshoot_anchor_ids = set()
    if anchor_ids and anchor_families:
        anchor_families = None  # explicit ids win

    sport_states: dict[AnchorSport, SportThresholdState] = {}

    for sport in sports:
        relevant = _resolve_anchor_ids(sport, anchor_ids, anchor_families)
        # Stored candidates: one superset read per (sport, as_of) within a
        # request, filtered to the caller's anchors in memory — consumers ask
        # with several different anchor sets, and each used to run its own SQL.
        # Both memo-aware reads are defined in `candidates.py`, so every read in
        # a request shares their keys.
        stored_all = stored_candidates_for_sport(db, sport, as_of)
        wanted_anchors = set(relevant)
        stored = [c for c in stored_all if c.anchor_id in wanted_anchors]
        # The 90-day workout scan is the pipeline's expensive read, and the
        # dashboard runs the pipeline once per consumer — memoized per
        # (tenant, sport, as_of, evidence end) within a request (traen.memo; a no-op elsewhere).
        derived = workout_candidates_for_sport(db, sport, as_of, evidence_until)
        # The provisional LTHR (audit §2.5): only for an anchor with no stored
        # candidate that holds it off (every source but a bare declaration and a
        # vendor estimate, `holds_off_provisional_lthr`), which is why it takes the anchors the stored read
        # found — the exclusion is a function of the same memo key. The check is
        # made HERE as well as inside the deriver, because a sync/retransform
        # walks one `as_of` per activity DAY: an athlete with an LTHR on file
        # must not pay so much as a memo miss per day, and one without pays a
        # single scan per day under an active memo (the key is day-granular —
        # every caller normalises `as_of` to end-of-day, and a scoring read's evidence
        # end to the end of the day before). Outside a memo the
        # scan repeats per `get_threshold_state` call exactly as the 90-day
        # workout scan above does, and for the same reason: the sync path enters
        # no `analytics_memo`.
        stored_anchor_ids = frozenset(c.anchor_id for c in stored_all if holds_off_provisional_lthr(c))
        lthr_anchor = PROVISIONAL_LTHR_ANCHORS.get(sport)
        # Only when the caller asked for the LTHR anchor: the grouping below drops
        # every candidate of an unrequested anchor, so a scan nobody reads is pure
        # cost — and a selection replayed on several days (the Stats threshold
        # history) would pay it per day.
        provisional = (
            memoized(
                ("provisional_lthr_candidates", tenant_key(), sport, as_of, evidence_until),
                lambda: derive_provisional_lthr_candidates(
                    db, sport, as_of, stored_anchor_ids=stored_anchor_ids, activity_horizon=evidence_until,
                ),
            )
            if lthr_anchor is not None and lthr_anchor in wanted_anchors and lthr_anchor not in stored_anchor_ids
            else []
        )
        all_cands = stored + derived + provisional

        # group by anchor
        by_anchor: dict[AnchorId, list] = {a: [] for a in relevant}
        for c in all_cands:
            if c.anchor_id in by_anchor:
                by_anchor[c.anchor_id].append(c)
        # The lookback notice (D252) is a STORED row's: one is read for LOOKBACK_DAYS from its own date. A derived
        # recorded test is re-derived from the last PROTOCOL_LOOKBACK_DAYS of workouts on every read, so it leaves
        # on its own clock, the day after its 90th: it gives no notice, and holds a stored row's off only while it
        # is still read on the day that row leaves (a newer one gone at day 91 silenced the stored row's for good;
        # the code review).
        stored_ids = {id(c) for c in stored}

        def read_until(c) -> date:
            if id(c) in stored_ids:
                return lookback_leaves_on(c.source_date)
            return c.source_date + timedelta(days=PROTOCOL_LOOKBACK_DAYS + 1)

        def leaves_alone(a) -> bool:
            """Whether the selected stored ``a`` leaves the lookback with nothing newer still read."""
            gone = lookback_leaves_on(a.source_date)
            return not any(
                c.anchor_id == a.anchor_id and c.source_type in TRUSTWORTHY_SOURCES
                and c.source_date > a.source_date and read_until(c) > gone
                for c in all_cands
            )

        # Order newest first and, for a targeting read, drop stale evidence. Selection, confidence,
        # retest readiness and the action flags see every remaining candidate; the caller's
        # cap bounds only what `candidate_sets` publishes (survey C-1: a cap applied before
        # selection let five newer bare entries push the protocol test out of reach, and
        # Profile, reading with cap 1, selected whatever was newest).
        for aid in by_anchor:
            by_anchor[aid].sort(key=lambda c: c.source_date, reverse=True)
            if not include_stale_candidates:
                by_anchor[aid] = [c for c in by_anchor[aid] if c.staleness_band not in STALE_BANDS]

        anchors = []
        confidences = []
        for aid in relevant:
            sel = select_authoritative(aid, by_anchor[aid], as_of)
            anchors.append(sel)
            confidences.append(score_confidence(aid, sel, by_anchor[aid], as_of))

        def _count_in_120() -> int:
            if bulk_memo_reads():
                cutoff = read_day(as_of) - timedelta(days=120)
                return sum(r.sport == sport and r.source_date >= cutoff for r in stored_candidate_rows(db))
            return (
                db.execute(
                    select(func.count())
                    .select_from(ThresholdAnchorCandidate)
                    .where(
                        ThresholdAnchorCandidate.sport == sport,
                        ThresholdAnchorCandidate.source_date >= read_day(as_of) - timedelta(days=120),
                    )
                ).scalar()
                or 0
            )

        any_in_120 = memoized(("any_candidate_in_120", tenant_key(), sport, as_of), _count_in_120) > 0

        leaves = {
            a.anchor_id: lookback_leaves_on(a.source_date)
            for a in anchors
            if a.selection_status is SelectionStatus.AUTHORITATIVE
            and a.candidate is not None and id(a.candidate) in stored_ids
            and a.source_date is not None and leaves_alone(a)
        }
        actions = build_action_flags(
            anchors,
            confidences,
            data_gap_sport=None if any_in_120 else sport_word(sport),
            execution_overshoot_anchors=overshoot_anchor_ids,
            read_day=read_day(as_of),
            lookback_leaves=leaves,
        )

        use_case_recs = _use_case_recommendations(anchors, confidences, sport)
        cap = max(1, min(10, max_candidates_per_anchor))
        raw = RawEvidence(
            candidate_sets={aid: cands[:cap] for aid, cands in by_anchor.items()} if include_candidates else {},
            candidates_included=include_candidates,
        )
        interp = Interpretation(
            authoritative_anchors=anchors,
            recommended_anchor_by_use_case=use_case_recs,
            action_flags=actions,
        )
        conf_block = ConfidenceBlock(
            overall_confidence=_overall_confidence(use_case_recs, confidences),
            per_anchor=confidences,
            global_limitations=[],
        )
        sport_states[sport] = SportThresholdState(
            raw_evidence=raw,
            interpretation=interp,
            confidence=conf_block,
        )

    return ThresholdStateResult(
        as_of=as_of,
        requested_sports=sports,
        sport_states=sport_states,
    )
