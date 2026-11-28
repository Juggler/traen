"""The derived effective intensity (session stimulus W1b, decisions D1 and D7).

The prescription analysis reads a session's effective intensity: the stricter of its
label's word and its structure's (W1 item 4). The spacing rules, the quality and VO2max
counts and key-session identity read that word, so it is DERIVED once and stored in
``general_info.effective_intensity``, as ``estimated_duration_minutes`` is. Every plan
write derives it (``traen.coach.write``) against the same single anchor read that derives
the minutes, so the two come from one snapshot and agree. The audit derives it here for a
draft week, and for a stored week too, so a report reads the anchors in force today.

Reading it from ``general_info`` keeps ``is_key_session(sport, general_info)`` and its
readers pure, and ``traen.plan.validation.is_hard_session`` a read of the session alone.

When the write's anchor read failed, the write derives against no anchors (W3e's rule), so
a bout that needs one (a distance rep without its pace anchor) cannot be timed: the
structure's word is unknown, the session is ``unresolved``, and the label's word stands.
The additive key rule then adds nothing. The write is never refused over it.
"""

from __future__ import annotations

from collections.abc import Mapping

from traen.analytics.prescription.analysis import analyse_session
from traen.analytics.prescription.models import PrescriptionAnalysis
from traen.plan.schema import PlannedSession, WeekFile
from traen.schemas.plan_vocabulary import EFFECTIVE_INTENSITY_FIELD, EffectiveIntensity


def derived_intensity(
    session: PlannedSession, profile: dict, zone_sets: dict, *, tss: float | None = None
) -> EffectiveIntensity | None:
    """The effective intensity a write stores for ``session``; None for a sport the
    analysis does not read (strength, other), which carries no field."""
    analysis = analyse_session(session, profile, zone_sets, tss=tss)
    return None if analysis is None else analysis.effective_intensity


def with_intensity(session: PlannedSession, value: EffectiveIntensity | None) -> PlannedSession:
    """A copy of ``session`` carrying ``value`` as its derived field (the session itself when
    it has no ``general_info`` to carry one)."""
    info = getattr(session.prescription, "general_info", None)
    if info is None or value is None:
        return session
    prescription = session.prescription.model_copy(
        update={"general_info": info.model_copy(update={EFFECTIVE_INTENSITY_FIELD: value})}
    )
    return session.model_copy(update={"prescription": prescription})


def derive_week(
    week: WeekFile,
    profile: dict,
    zone_sets: dict,
    *,
    analyses: Mapping[int, PrescriptionAnalysis | None] | None = None,
) -> WeekFile:
    """A copy of ``week`` whose run, bike and swim sessions carry the derived field, as a
    write would store it against these anchors. ``analyses`` (keyed by ``id(session)``)
    reuses analyses the caller already has; a session without one is analysed here."""
    sessions = []
    for session in week.sessions:
        if analyses is not None and id(session) in analyses:
            analysis = analyses[id(session)]
            value = None if analysis is None else analysis.effective_intensity
        else:
            value = derived_intensity(session, profile, zone_sets)
        sessions.append(with_intensity(session, value))
    return week.model_copy(update={"sessions": sessions})
