"""The Profile's goals: every open goal, with what the athlete aims at, what it is for and where its measures stand.

The Plan's season draws the same goals as marks and one line each (``plan_page``): their words and figures are here
alone. Every other field of a goal, and a goal that is done or dropped, is its entry in Memory
(``traen.app.memory``), which each row opens.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy.orm import Session

from traen.pages.dashboard._text import THRESHOLDS_UNREADABLE
from traen.pages.dashboard.cited import cited_ids, cited_names, in_words
from traen.pages.dashboard.item_measures import Thresholds, measure_views
from traen.pages.dashboard.plan_page import SHOWN_KINDS
from traen.plan.items_read import goal_order, goal_stamps, items_of_kinds
from traen.schemas.dashboard import ProfileGoal
from traen.schemas.plan_items import NOT_STATED, RETIRED_KINDS


@dataclass(frozen=True, slots=True)
class Goals:
    """The open goals in order, how many open ones no longer parse, and what is said when a goal names a
    threshold and today's could not be read."""

    rows: list[ProfileGoal]
    unreadable: int
    thresholds_note: str | None


def _said(text: str | None, names: Mapping[str, str]) -> str | None:
    """A goal's text as the athlete reads it (``cited.in_words``); None where the plan states nothing."""
    return None if text is None or text == NOT_STATED else in_words(text, names)


def build_goals(session: Session, *, as_of: dt.date) -> Goals:
    """The open goals, the events by day, then the ongoing ones by review (``items_read.goal_order``)."""
    read = items_of_kinds(session, ("goal",), open_only=True)
    goals = sorted(read.rows, key=lambda row: goal_order(row.item))
    stamps = goal_stamps(session, [g.id for g in goals if g.item.measures])
    thresholds = Thresholds(session, as_of)
    # A text may name what the Plan shows, and a retired kind's item it cited while that was shown (a gate, D260).
    names = cited_names(session, cited_ids(text for g in goals for text in (g.item.target, g.item.role)),
                        shown=(*SHOWN_KINDS, *RETIRED_KINDS))
    rows = []
    for goal in goals:
        item, stamped = goal.item, stamps.get(goal.id, [])
        rows.append(ProfileGoal(
            id=goal.id, title=item.title, goal_type=item.goal_type, on=item.on, priority=item.priority,
            review_on=item.review_on, target=_said(item.target, names), role=_said(item.role, names),
            measures=measure_views([m.model_dump(mode="json") for m in item.measures], stamped[-1] if stamped else None,
                                   thresholds, after_the_fact=item.after_the_fact,
                                   since_start=stamped if item.ongoing else ()),
        ))
    return Goals(rows=rows, unreadable=read.unreadable,
                 thresholds_note=THRESHOLDS_UNREADABLE if thresholds.unreadable else None)
