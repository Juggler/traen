"""Derived values on a plan session, and the one comparison every plan write makes
(session stimulus W3e and W1b; the owner's ruling of 2026-10-02).

Two values a write stores are DERIVED, not authored: the minutes the structure costs
(``general_info.estimated_duration_minutes``, when the ladder ``estimator.minutes_to_store``
computes them; W3e) and the effective intensity (``general_info.effective_intensity``;
W1b). Both are recomputed on every write against the write's one anchor read, so they
move whenever the anchors or zone sets in force change what a structure reads, with
nothing authored about the session moving.

**A derived value is not content** (the owner, 2026-10-02: "no, does not need to count as
change"). So a write compares what it stores with the stored session AS THIS WRITE WOULD
STORE IT, unchanged: :func:`baseline` re-derives the stored content under the write's own
anchors, exactly as a faithful resubmission is derived. Against that baseline:

- a write whose only difference from the stored row is a derived value changes nothing
  (``traen.plan.session_change.change_kind`` is ``"derived"``): no revision, ``changed=False``,
  no push. The row takes the refreshed values in place, unless it is the record, dated before
  today or done, which keeps the values it holds (the rule is ``traen.coach.past_guard``'s);
- W2c's prediction record reads the same baseline: a revision whose prediction input
  (``prediction.record.same_inputs``) is unchanged against it carries the record in force
  forward, and a derived-only write cuts no revision at all.

``estimated_duration_minutes`` is derived only where the ladder computes it. A typed value
the ladder leaves standing (an unresolved structure) survives the re-derivation byte for
byte on both sides, so changing it is an authored change. The authored content of a
session is everything else: its day, sport, title, purpose, export flags and the whole
prescription tree.

What ``plan.drift`` compares a live row with is its revisions, and a quiet refresh cuts
none, so the drift read takes a row's derived values from its latest revision
(:data:`~traen.schemas.plan_vocabulary.DERIVED_SESSION_FIELDS`).
"""

from __future__ import annotations

import copy

import structlog
from pydantic import ValidationError

from traen.analytics.forecast.estimator import minutes_to_store
from traen.analytics.prescription.derive import derived_intensity
from traen.plan.schema import PlannedSession
from traen.schemas.plan_vocabulary import EFFECTIVE_INTENSITY_FIELD

#: ``(profile, zone_sets)``: the athlete's usable anchors and current zone sets, as one
#: write's anchor read returned them (``traen.coach.write.AnchorReader``).
WriteAnchors = tuple[dict, dict]

log = structlog.get_logger(__name__)


def derive_duration_into(
    model: PlannedSession, raw_prescription: dict | None, anchors: WriteAnchors | None
) -> None:
    """Derive and store the session total from its structure, in BOTH the model
    (so validation reads it) and the raw prescription dict (so it is persisted).

    Every write path runs this (session stimulus W3e): ``put_sessions`` and a session
    ``revert``, whoever calls them — the tools and the test suite's seeds — against the
    anchors its caller's reader returns
    (``traen.coach.write.txn.write_anchors``). The ladder is ``estimator.minutes_to_store``;
    an authored value it leaves standing is left byte for byte. Only run/bike/swim are
    derived; strength/other are untouched.
    """
    if anchors is None:
        return
    value = minutes_to_store(model, *anchors)
    if value is None:
        return
    model.prescription.general_info.estimated_duration_minutes = value
    if isinstance(raw_prescription, dict):
        gi_raw = raw_prescription.get("general_info")
        if isinstance(gi_raw, dict):
            gi_raw["estimated_duration_minutes"] = value


def derive_intensity_into(
    model: PlannedSession, raw_prescription: dict | None, anchors: WriteAnchors | None
) -> None:
    """Derive and store the session's EFFECTIVE intensity (session stimulus W1b), in BOTH
    the model (so validation's spacing reads it) and the raw prescription dict (so it is
    persisted, and the key-session rule, ``plan_vocabulary.is_key_session``, reads it).

    Runs after :func:`derive_duration_into`, against the SAME anchors: the write's one
    anchor read, so the minutes and the intensity come from one snapshot and agree. When
    that read failed, the anchors are the empty fallback, so a bout that needs an anchor
    cannot be timed and the label's word stands: the structure adds nothing to the key
    rule, and the write is never refused over it. The value is recomputed on every write;
    strength and other carry no field.

    An analysis that RAISES is the same case (a derived value never costs the write): it
    is logged at warning, and the session stores no field, so the label's word stands
    (the phase 3 review, P3-01).
    """
    if anchors is None:
        return
    try:
        value = derived_intensity(model, *anchors)
    except Exception as exc:  # noqa: BLE001 — a derived value never costs the write
        log.warning("plan write intensity derivation failed", session_id=model.id, error=type(exc).__name__,
                    exc_info=exc)
        info = getattr(model.prescription, "general_info", None)
        if info is not None:
            info.effective_intensity = None
        gi_raw = raw_prescription.get("general_info") if isinstance(raw_prescription, dict) else None
        if isinstance(gi_raw, dict):
            gi_raw.pop(EFFECTIVE_INTENSITY_FIELD, None)  # a reverted revision's value is not today's
        return
    if value is None:
        return
    model.prescription.general_info.effective_intensity = value
    if isinstance(raw_prescription, dict):
        gi_raw = raw_prescription.get("general_info")
        if isinstance(gi_raw, dict):
            gi_raw[EFFECTIVE_INTENSITY_FIELD] = value


def baseline(stored: dict | None, anchors: WriteAnchors | None) -> dict | None:
    """The stored session as this write would store it if it were resubmitted unchanged:
    its derived values recomputed under the write's ``anchors``, everything else as stored.

    ``stored`` is revision-shaped (``id``, ``iso_week``, ``ordinal``, ``day``, ``sport``,
    ``title``, ``purpose``, the export flags, ``prescription``). The stored effective
    intensity is dropped first, as the round-trip reads drop it, and the minutes go through
    the ladder as the stored row holds them: a structure that resolves derives them again,
    and one that does not keeps them, which is what a faithful resubmission stores.

    ``None`` in, ``None`` out. With no anchors (the write authors no run, bike or swim
    session, so it read none) or a stored content that no longer validates against today's
    schema, the stored content is the baseline unchanged: the comparison is then the
    stored row's, as before.
    """
    if stored is None or anchors is None:
        return stored
    out = copy.deepcopy(stored)
    prescription = out.get("prescription")
    general = prescription.get("general_info") if isinstance(prescription, dict) else None
    if isinstance(general, dict):
        general.pop(EFFECTIVE_INTENSITY_FIELD, None)
    try:
        model = PlannedSession.model_validate({k: v for k, v in out.items() if k not in ("iso_week", "ordinal")})
    except ValidationError:
        return stored
    derive_duration_into(model, prescription, anchors)
    derive_intensity_into(model, prescription, anchors)
    return out
