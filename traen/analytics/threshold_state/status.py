"""One status per anchor, computed once, from what selection already knows.

The toolkit evaluation of 2026-10-17 (item 9) found one stale FTP treated three ways: the load
read used it as a fallback without saying so, the plan audit flagged the targets leaning on it,
and the forecast called it unusable. Each tool had asked the pipeline its own question. Now the
pipeline answers one: every anchor has exactly one :class:`AnchorStatus`, derived here and
nowhere else, and every tool that names an anchor states that status in the same words
(:meth:`AnchorStanding.use`, an :class:`AnchorUse`). A tool may still use an anchor in its own
way — the load model keeps a stale test as its fallback — but it names the status and says what
it did with it.

**The four statuses**, from the pipeline's two passes over the same day (``as_of``): the
targeting pass, which drops stale candidates before selecting (what zones and session targets
are built from), and the stale-inclusive pass, which selects among every candidate on record
(what the load model falls back on):

- ``current``: the targeting pass selects a value and stands behind it (:func:`stands_behind`):
  zones and session targets are built from it (an HR max, which sets no zone, feeds interval
  analytics on the same bar).
- ``stale``: the best evidence on record, by the pipeline's own ranking with stale candidates
  admitted, is past its staleness band (``STALENESS_BANDS``): nothing prescribes from it. It
  outranks a fresher bare number or estimate, so an aged-out test beside a number the athlete
  said since is ``stale``, and the number is named beside it.
- ``provisional``: the targeting pass selects a value it does not stand behind (a bare number, a
  vendor or model estimate, the pipeline's own LTHR estimate, or evidence in major disagreement):
  shown for reference; it sets no zone and no target.
- ``unsupported``: nothing on record the pipeline can select (no candidate in the year it reads,
  or every candidate flagged as an outlier or a sensor artifact).

The rule is :func:`classify`; :func:`standings` applies it to two pipeline results a caller
already holds, and :func:`anchor_statuses` runs the two passes itself (memoized per request like
every pipeline read). Thresholds are read only through ``get_threshold_state`` here, as
everywhere (the harness's ``threshold-pipeline`` guard).
"""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from traen.analytics.threshold_state.models import (
    AnchorConfidence,
    AnchorId,
    AnchorSport,
    AnchorStatus,
    AnchorUse,
    AuthoritativeAnchor,
    ConfidenceLevel,
    SelectionStatus,
    SportThresholdState,
    StalenessBand,
    ThresholdStateResult,
)
from traen.analytics.threshold_state.vocabulary import anchor_name, sport_word

__all__ = [
    "ALL_SPORTS",
    "HR_MAX_ANCHORS",
    "LOAD_USE",
    "SELECTED_STATUSES",
    "STALE_BANDS",
    "SWIM_LOAD_USE",
    "SYNC_USE",
    "AnchorStanding",
    "AnchorStatus",
    "AnchorUse",
    "anchor_statuses",
    "classify",
    "sport_standings",
    "standings",
    "stands_behind",
]


#: The HR maxima: the selector never marks one usable for zones or targets (nothing prescribes
#: against an HR max), so the pipeline stands behind one on the confidence bar the usable flag
#: encodes for every other anchor — moderate or high.
HR_MAX_ANCHORS: frozenset[AnchorId] = frozenset({AnchorId.HR_MAX_CYCLING, AnchorId.HR_MAX_RUNNING})
_STANDING_LEVELS: frozenset[ConfidenceLevel] = frozenset({ConfidenceLevel.MODERATE, ConfidenceLevel.HIGH})
SELECTED_STATUSES: frozenset[SelectionStatus] = frozenset({SelectionStatus.AUTHORITATIVE, SelectionStatus.PROVISIONAL})
STALE_BANDS: frozenset[StalenessBand] = frozenset({StalenessBand.STALE, StalenessBand.VERY_STALE})


def stands_behind(anchor_id: AnchorId, confidence: AnchorConfidence | None) -> bool:
    """Whether the pipeline stands behind a selected anchor: its usable flag (the anchor list's
    ``usable_zones``), or for an HR max the moderate-or-high bar that flag encodes. The one
    predicate the status, the targeting read (``zones_view``) and the load model share."""
    if confidence is None:
        return False
    if anchor_id in HR_MAX_ANCHORS:
        return confidence.confidence_level in _STANDING_LEVELS
    return confidence.usable_for_zone_setting


def _selected(anchor: AuthoritativeAnchor | None) -> bool:
    return anchor is not None and anchor.value is not None and anchor.selection_status in SELECTED_STATUSES


def classify(
    targeting: AuthoritativeAnchor | None,
    confidence: AnchorConfidence | None,
    stale: AuthoritativeAnchor | None,
) -> AnchorStatus:
    """THE rule: one anchor's status from its targeting selection (with that selection's
    confidence) and its stale-inclusive selection. The order is the rule:

    1. current — the targeting pass selects it and stands behind it;
    2. stale — the stale-inclusive pass's choice, the best evidence on record, is stale or very
       stale (it outranks whatever fresh value the targeting pass found, or there is none);
    3. provisional — the targeting pass selects a value it does not stand behind;
    4. unsupported — nothing selectable on record.
    """
    if _selected(targeting) and stands_behind(targeting.anchor_id, confidence):
        return AnchorStatus.CURRENT
    if _selected(stale) and stale.staleness_band in STALE_BANDS:
        return AnchorStatus.STALE
    if _selected(targeting):
        return AnchorStatus.PROVISIONAL
    return AnchorStatus.UNSUPPORTED


class AnchorStanding(BaseModel):
    """One anchor's status and the selection it names, with that selection's confidence: the
    targeting pass's for ``current`` and ``provisional``, the stale-inclusive pass's for
    ``stale``, none for ``unsupported``. ``targeting`` is the targeting pass's own selection
    whatever the status, so a ``stale`` anchor can still name the fresher number that did not
    displace it."""

    model_config = ConfigDict(frozen=True)

    sport: AnchorSport
    anchor_id: AnchorId
    status: AnchorStatus
    anchor: AuthoritativeAnchor | None = None
    confidence: AnchorConfidence | None = None
    targeting: AuthoritativeAnchor | None = None

    @property
    def name(self) -> str:
        return anchor_name(self.anchor_id)

    @property
    def sport_word(self) -> str:
        return sport_word(self.sport)

    @property
    def display(self) -> str | None:
        a = self.anchor
        if a is None or a.value is None:
            return None
        return f"{a.display_value} {a.display_unit or ''}".strip()

    @property
    def unselected(self) -> str | None:
        """For a ``stale`` anchor: the fresher value the targeting pass selected and does not
        stand behind, in words, or None."""
        t = self.targeting
        if self.status is not AnchorStatus.STALE or not _selected(t):
            return None
        if t.candidate is not None:
            from traen.analytics.threshold_state.retest import source_label

            source = source_label(t.candidate)
        else:
            source = t.source_type.value if t.source_type else "unknown"
        shown = f"{t.display_value} {t.display_unit or ''}".strip()
        day = t.source_date.isoformat() if t.source_date else "undated"
        return f"{source} {shown} ({day}) not selected"

    def use(self, use: str) -> AnchorUse:
        """This standing as a tool publishes it, with what the tool did with the anchor."""
        a = self.anchor
        return AnchorUse(
            anchor=self.name,
            sport=self.sport_word,
            status=self.status,
            display=self.display,
            source=a.source_type.value if a is not None and a.source_type is not None else None,
            date=a.source_date if a is not None else None,
            use=use,
        )


def sport_standings(
    sport: AnchorSport, targeting: SportThresholdState, stale: SportThresholdState | None
) -> dict[AnchorId, AnchorStanding]:
    """One sport's anchors with their status (:func:`classify`). ``targeting`` is the sport's
    state from a pass with stale candidates excluded, ``stale`` the same read with them
    admitted; without ``stale`` no anchor reads stale (an aged-out one reads unsupported)."""
    confidence = {c.anchor_id: c for c in targeting.confidence.per_anchor}
    stale_by_id = {a.anchor_id: a for a in stale.interpretation.authoritative_anchors} if stale else {}
    stale_confidence = {c.anchor_id: c for c in stale.confidence.per_anchor} if stale else {}
    out: dict[AnchorId, AnchorStanding] = {}
    for anchor in targeting.interpretation.authoritative_anchors:
        c = confidence.get(anchor.anchor_id)
        on_record = stale_by_id.get(anchor.anchor_id)
        status = classify(anchor, c, on_record)
        if status is AnchorStatus.STALE:
            named, named_confidence = on_record, stale_confidence.get(anchor.anchor_id)
        elif status is AnchorStatus.UNSUPPORTED:
            named, named_confidence = None, None
        else:
            named, named_confidence = anchor, c
        out[anchor.anchor_id] = AnchorStanding(
            sport=sport, anchor_id=anchor.anchor_id, status=status, anchor=named,
            confidence=named_confidence, targeting=anchor,
        )
    return out


def standings(
    targeting: ThresholdStateResult, stale: ThresholdStateResult | None
) -> dict[AnchorId, AnchorStanding]:
    """Every anchor of ``targeting``'s sports with its status: :func:`sport_standings` over two
    pipeline results a caller already holds, the targeting pass and the stale-inclusive one."""
    out: dict[AnchorId, AnchorStanding] = {}
    for sport, state in targeting.sport_states.items():
        out |= sport_standings(sport, state, stale.sport_states.get(sport) if stale is not None else None)
    return out


#: What the load model did with an anchor, by the sync transform's own status for it
#: (``zones_view.TransformAnchor.status``; ``None``: the transform's set does not hold it). One
#: wording for every surface that says it — ``training_load`` and the overview's load table —
#: beside the anchor's status: a stale test the load still scores with reads "stale; load uses it
#: as a fallback", never one without the other.
LOAD_USE: dict[str | None, str] = {
    "fresh": "load uses it",
    "stale_admitted": "load uses it as a fallback",
    "provisional_estimate": "load uses it as an estimate",
    None: "load does not use it",
}
#: What ``training_load`` says the load does with a CSS, whatever the transform's status for it.
SWIM_LOAD_USE = "load does not use it: a swim's load is a flat rate on its full time, with or without a CSS"
#: The same for an anchor the sync scores with that is no load anchor: an LT1 or a CSS (session
#: classification) or an HR max (the time above 90 % of it).
SYNC_USE: dict[str | None, str] = {
    "fresh": "the sync uses it",
    "stale_admitted": "the sync uses it as a fallback",
    "provisional_estimate": "the sync uses it as an estimate",
    None: "the sync does not use it",
}


#: Every sport the pipeline holds anchors for, in its order.
ALL_SPORTS: tuple[AnchorSport, ...] = (AnchorSport.CYCLING, AnchorSport.RUNNING, AnchorSport.SWIMMING)


def anchor_statuses(
    session: Session,
    *,
    as_of: dt.datetime,
    sports: tuple[AnchorSport, ...] = ALL_SPORTS,
    anchor_ids: list[AnchorId] | None = None,
) -> dict[AnchorId, AnchorStanding]:
    """Every anchor's status on the day ``as_of`` ends (a naive-UTC instant, as every pipeline
    read takes it: ``zones_view.normalise_as_of``), from the two passes every consumer runs on
    the same day, so they select what zones, targets and the load model select. Under a
    request memo both passes share the candidate reads and the 90-day workout scan with every
    other pipeline read of that day; with none active (a CLI, the audit and the forecast) they
    share them with each other, inside a memo that lives for this call only. ``sports`` and
    ``anchor_ids`` narrow the read (selection is per anchor, so a narrowed read selects the same
    values)."""
    from traen.analytics.threshold_state.service import get_threshold_state
    from traen.memo import analytics_memo, memo_active

    if not memo_active():
        with analytics_memo():
            return anchor_statuses(session, as_of=as_of, sports=sports, anchor_ids=anchor_ids)

    def _pass(include_stale: bool) -> ThresholdStateResult:
        return get_threshold_state(
            sports=list(sports),
            anchor_ids=anchor_ids,
            anchor_families=None,
            as_of=as_of,
            include_candidates=False,
            max_candidates_per_anchor=5,
            include_stale_candidates=include_stale,
            session=session,
            include_execution_flags=False,
        )

    return standings(_pass(False), _pass(True))
