"""Spacing section — the hard sessions of the week and the week seam.

Lists the audited week's hard sessions beside the previous stored week's, so the
Sunday->Monday seam is visible. Numbers only: the section raises no flag. The whole-plan
check CONSECUTIVE_HARD_SESSIONS (one week at a time) that judged from these numbers had no
reader since WP29 step 6c and left in plan-store package 5 (E-S22); this section serves the
numbers.

The timeline is built from `is_hard_session` — the RECOVERY-COST classification —
so `hard_sessions` lists hard sessions and nothing else, sweet spot included in
that "nothing else" on purpose (issue #227).
Whether the week trains anything at all is a different question, answered by the
recovery section's quality count. `is_hard_session` reads the EFFECTIVE intensity
(session stimulus W1b), which the assembler derives onto both weeks it hands in: a
session labelled easy whose structure is hard is listed as hard.

EXPOSURE SCOPE: AUTHORED SESSIONS ONLY, and the section says so (issue #268).
Standing commitment occurrences are passed in for CONTEXT and are never added
to the timeline — a commitment carries no prescription and no intensity, so it
cannot be a hard session and cannot satisfy a quality requirement, and writing one
in would fabricate a structured workout out of a declaration (gap 22). The section's
note counts them.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Sequence

from traen.analytics.audit.common import dated_sessions, workout_type
from traen.analytics.audit.models import HardSessionRef, SpacingSection
from traen.plan.commitments import CommitmentOccurrence
from traen.plan.schema import PlannedSession, WeekFile
from traen.plan.validation import is_hard_session, is_quality_session


@dataclass(frozen=True)
class _Dated:
    date: dt.date
    session: PlannedSession
    from_prev: bool


def build_spacing_section(
    *,
    week: WeekFile,
    prev_week: WeekFile,
    occurrences: Sequence[CommitmentOccurrence] = (),
) -> SpacingSection:
    """The hard sessions of ``week`` and of ``prev_week`` before it. The seam is considered
    only when ``prev_week`` holds a stored session: an empty week has nothing to check it by."""
    timeline: list[_Dated] = [
        *(_Dated(d, s, True) for d, s in dated_sessions(prev_week)),
        *(_Dated(d, s, False) for d, s in dated_sessions(week)),
    ]
    hard = [t for t in timeline if is_hard_session(t.session)]
    hard.sort(key=lambda t: t.date)

    refs = [_ref(t) for t in hard]
    # The week's quality that is not hard (sweet spot), dated: the recovery section's quality count
    # less its hard count, by the same two classifications.
    quality = [_ref(t) for t in timeline if not t.from_prev and is_quality_session(t.session)
               and not is_hard_session(t.session)]
    notes: list[str] = []
    if occurrences:
        # Said once, at section level, so the section is read on the right scope
        # (issue #268).
        notes.append(
            f"EXPOSURE SCOPE authored_only: {len(occurrences)} standing-commitment occurrence(s) "
            "fall in this window and are NOT in any count or timeline here — a commitment has no "
            "prescription, so it is never a hard session and never satisfies a spacing rule. The "
            "ramp counts them; this section does not."
        )

    # Each gap ends on one of this week's hard sessions, so the seam's counts and the previous week's
    # own do not.
    gaps = [(later.date - earlier.date).days for earlier, later in zip(hard, hard[1:]) if not later.from_prev]
    return SpacingSection(
        hard_sessions=refs, seam_considered=bool(prev_week.sessions), notes=notes,
        quality_sessions=sorted(quality, key=lambda r: r.date), min_hard_gap_days=min(gaps, default=None),
    )


def _ref(t: _Dated) -> HardSessionRef:
    return HardSessionRef(
        session_id=t.session.id, title=t.session.title, sport=t.session.sport, date=t.date,
        workout_type=workout_type(t.session), from_previous_week=t.from_prev,
    )
