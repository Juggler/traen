"""Occurrences for a real athlete over a real window — the ONE composition point.

`traen.plan.commitments.expand_occurrences` is pure and takes
`unavailable_sports_by_day` as a required argument rather than importing gap 20's
resolver, because gap 20's decisions call a third input to availability precedence
"the signal to stop". This module is the caller that composes the two (the closures are a
standing fact's `window`, plan-store package 5), and it is the only one: every reader —
the forecast, the audit, the week view, the dose — goes through `occurrences_for`, so
"which occurrences happened in that window" has exactly one answer.

WHAT THIS MODULE DOES NOT DO, and must not learn to:

- It does not touch the budget. Commitment minutes join the PLANNED side of the
  availability comparison (the numerator), never the resolved ceiling. Subtracting
  them from the ceiling would be the third layer.
- It produces no verdict. An occurrence is an expectation; whether one happened is
  the activity mirror's business, and a work-from-home day is not non-compliance.
"""

from __future__ import annotations

import datetime as _dt

from sqlalchemy.orm import Session

from traen.plan.commitment_read import list_commitments
from traen.plan.commitments import (
    CommitmentOccurrence,
    StandingCommitment,
    expand_occurrences,
)
from traen.plan.items_read import closed_sports


def occurrences_for(
    session: Session,
    *,
    start: _dt.date,
    end: _dt.date,
    commitments: list[StandingCommitment] | None = None,
) -> list[CommitmentOccurrence]:
    """Every expected occurrence in `[start, end]`, both ends inclusive.

    A sport a standing fact's `window.sports_closed` closes on a day suppresses that day's
    occurrence of it (`traen.plan.items_read.closed_sports`; plan-store package 5). The facts are
    read only when the athlete has a commitment, so an athlete with none never reads the item store
    from here. `commitments` is an injection seam for callers that already loaded them.
    """
    rows = list_commitments(session) if commitments is None else commitments
    if not rows:
        return []
    return expand_occurrences(
        rows,
        start=start,
        end=end,
        unavailable_sports_by_day=closed_sports(session, start, end),
    )
