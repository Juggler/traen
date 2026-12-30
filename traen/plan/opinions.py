"""What a second opinion still asks of the coach, for the brief: points nobody answered, and what to watch for where
the coach kept its plan (``traen.opinion`` writes them; its tools give the whole).

A point answered ``changed`` asks nothing more: the plan holds what came of it. One ``partly`` answered or ``kept``
keeps what the reader said to watch for, until :data:`WATCH_AFTER` past the day it named, so that the coach that reads
the brief weeks later looks for it; so does a material point nobody answered, once it is no longer asked after. The
reader itself is never shown any of this (``traen.coach.items.brief`` leaves it out): it would judge the next plan by
an earlier reading of the last.
"""

from __future__ import annotations

import datetime as dt
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.second_opinion_models import SecondOpinion
from traen.timezone import athlete_day

#: An unanswered point is asked after for this long, and no opinion older than ``KEPT_FOR`` is read.
UNANSWERED_FOR = dt.timedelta(days=21)
WATCH_AFTER = dt.timedelta(days=7)
KEPT_FOR = dt.timedelta(days=120)


class Watch(NamedTuple):
    """What to watch for on a point the coach did not take whole, by the day the reader named or, with none, the last
    day the opinion covers."""

    opinion_id: str
    point: int
    did: str
    watch: str
    by: dt.date


class Unanswered(NamedTuple):
    """The points of one opinion that no answer names."""

    opinion_id: str
    decision: str
    starts_on: dt.date
    points: tuple[int, ...]


def still_open(s: Session, today: dt.date) -> tuple[list[Unanswered], list[Watch]]:
    """The unanswered points, newest opinion first, and what to watch for, soonest first."""
    since = dt.datetime.combine(today, dt.time()) - KEPT_FOR
    rows = s.scalars(select(SecondOpinion).where(SecondOpinion.status == "done", SecondOpinion.created_at >= since)
                     .order_by(SecondOpinion.created_at.desc(), SecondOpinion.id)).all()
    unanswered: list[Unanswered] = []
    watches: list[Watch] = []
    for row in rows:
        did = {one["point"]: one["did"] for one in row.answers}
        points = [p for p in row.report["points"] if not p.get("withdrawn_because")]
        left = tuple(p["n"] for p in points if p["n"] not in did)
        asked_after = bool(left) and athlete_day(row.created_at) + UNANSWERED_FOR >= today
        if asked_after:
            unanswered.append(Unanswered(row.id, row.decision, row.starts_on, left))
        for p in points:
            let_go = p["n"] in left and p["weight"] == "material" and not asked_after
            if not (let_go or did.get(p["n"]) in ("kept", "partly")) or not p.get("watch"):
                continue
            by = dt.date.fromisoformat(p["watch_by"]) if p.get("watch_by") else row.ends_on
            if today - WATCH_AFTER <= by:  # this way round: a far ``ends_on`` plus a week is no date
                watches.append(Watch(row.id, p["n"], did.get(p["n"], "not answered"), p["watch"], by))
    return unanswered, sorted(watches, key=lambda w: (w.by, w.opinion_id, w.point))
