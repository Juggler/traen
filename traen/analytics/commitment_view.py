"""Occurrences for a real athlete over a real window — the ONE composition point.

`traen.plan.commitments.expand_occurrences` is pure and takes
`unavailable_sports_by_day` as a required argument rather than importing gap 20's
resolver, because gap 20's decisions call a third input to availability precedence
"the signal to stop". This module is the caller that composes the two (the closures are the
athlete's own week's, `traen.plan.items_read.closed_sports`), and it is the only one: every
reader — the forecast, the audit, the week view, the dose — goes through `occurrences_for`,
so "which occurrences happened in that window" has exactly one answer.

WHAT THIS MODULE DOES NOT DO, and must not learn to:

- It does not touch the athlete's time for a day. A commitment inside it joins the
  PLANNED side of that comparison (`traen.plan.my_week.days_outside`), never the time.
- It produces no verdict. An occurrence is an expectation; whether one happened is
  the activity mirror's business, and a work-from-home day is not non-compliance.
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Collection, Mapping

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
    closed: Mapping[_dt.date, Collection[str]] | None = None,
) -> list[CommitmentOccurrence]:
    """Every expected occurrence in `[start, end]`, both ends inclusive.

    A sport that is closed on a day suppresses that day's occurrence of it
    (`traen.plan.items_read.closed_sports`). The closures are read only when the athlete has a
    commitment, so an athlete with none never reads the item store from here. `commitments` and
    `closed` are injection seams for callers that already loaded them.
    """
    rows = list_commitments(session) if commitments is None else commitments
    if not rows:
        return []
    return expand_occurrences(
        rows,
        start=start,
        end=end,
        unavailable_sports_by_day=closed_sports(session, start, end) if closed is None else closed,
    )
