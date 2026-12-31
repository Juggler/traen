"""The Profile's goals: every open goal, with what the athlete aims at, what it is for and where its measures stand,
and the dropped goals that can still be brought back.

The Plan's season draws the same goals as marks and one line each (``plan_page``): their words and figures are here
alone, and here the athlete edits what is theirs in them (``traen.coach.items.goal_edit``). Every other field of a goal,
and a goal that is over, is its entry in Memory (``traen.app.memory``).

A race that is not an A race is shown under the A race it leads to, the first one on or after its day
(:func:`leads_to`). That is read off the days alone and stored nowhere, so a race that moves is under the right one at
once.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.orm import Session

from traen.pages.dashboard._text import THRESHOLDS_UNREADABLE, author_label
from traen.pages.dashboard.cited import cited_ids, cited_names, in_words
from traen.pages.dashboard.item_measures import Thresholds, measure_views
from traen.pages.dashboard.plan_page import SHOWN_KINDS
from traen.plan.goal_own import STANDS, GoalVersion, before_change, dropped_by, last_change, was
from traen.plan.items_read import ItemRow, goal_order, goal_versions, items_of_kinds
from traen.schemas.dashboard import DroppedGoal, GoalTouch, GoalWas, ProfileGoal, ProfileGoals
from traen.schemas.plan_items import NOT_STATED, RETIRED_KINDS
from traen.timezone import athlete_day


def _said(text: str | None, names: Mapping[str, str]) -> str | None:
    """A goal's text as the athlete reads it (``cited.in_words``); None where the plan states nothing."""
    return None if text is None or text == NOT_STATED else in_words(text, names)


def leads_to(goals: Sequence[ItemRow]) -> dict[str, ItemRow]:
    """The A race each other race lies before, by the race's id: the first one on or after its day. A race after the
    last A race, or in a season with none, leads to none."""
    races = [g for g in goals if not g.item.ongoing]
    lead = sorted((g for g in races if g.item.priority == "A"), key=lambda g: goal_order(g.item))
    out: dict[str, ItemRow] = {}
    for race in races:
        ahead = next((a for a in lead if a.item.on >= race.item.on), None) if race.item.priority != "A" else None
        if ahead is not None:
            out[race.id] = ahead
    return out


def _season(goals: Sequence[ItemRow], lead: Mapping[str, ItemRow]) -> list[ItemRow]:
    """The goals as the Profile lists them: in their own order (``items_read.goal_order``), each race that leads to an
    A race moved to stand after it, by day."""
    return sorted(goals, key=lambda g: (goal_order(lead.get(g.id, g).item), g.id in lead, goal_order(g.item)))


def _touch(versions: Sequence[GoalVersion], names: Mapping[str, str], *, today: dt.date) -> GoalTouch | None:
    if not versions:
        return None
    change = last_change(versions)
    return GoalTouch(
        by=author_label(change.author), on=athlete_day(change.ts), added=change.before is None,
        was=[GoalWas(label=called.capitalize(), text=_said(text, names)) for called, text in was(change)],
        undo=before_change(versions, today=today) is not None)


def _shown(goal: ItemRow) -> dict[str, Any]:
    """What every view of a goal carries."""
    item = goal.item
    return {"id": goal.id, "title": item.title, "goal_type": item.goal_type, "on": item.on, "priority": item.priority,
            "review_on": item.review_on, "revision": goal.revision}


def _dropped(goal: ItemRow, versions: Sequence[GoalVersion]) -> DroppedGoal:
    drop = dropped_by(versions)
    return DroppedGoal(**_shown(goal), by=author_label(drop.author), dropped_on=athlete_day(drop.ts))


def build_goals(session: Session, *, as_of: dt.date) -> ProfileGoals:
    """The athlete's goals on their day ``as_of``: the open ones as the Profile lists them (:func:`_season`), and the
    dropped ones that can still be brought back, a race only while its day has not passed."""
    read = items_of_kinds(session, ("goal",), statuses=tuple(sorted(STANDS)))
    rows = sorted(read.rows, key=lambda row: goal_order(row.item))
    goals = [row for row in rows if row.is_open]
    dropped = [row for row in rows if not row.is_open and (row.item.on is None or row.item.on >= as_of)]
    # Every goal has its revisions; one without any would show no last change, and take nothing else down.
    versions = goal_versions(session, [row.id for row in (*goals, *dropped)])
    replaced = [text for g in goals if g.id in versions for _, text in was(last_change(versions[g.id]))]
    thresholds = Thresholds(session, as_of)
    # A text may name what the Plan shows, and a retired kind's item it cited while that was shown (a gate, D260).
    names = cited_names(session, cited_ids([*(t for g in goals for t in (g.item.target, g.item.role)), *replaced]),
                        shown=(*SHOWN_KINDS, *RETIRED_KINDS))
    lead = leads_to(goals)
    shown = []
    for goal in _season(goals, lead):
        item, revisions = goal.item, versions.get(goal.id, [])
        stamped = [v.stamp for v in reversed(revisions) if v.stamp is not None]
        shown.append(ProfileGoal(
            **_shown(goal), target=_said(item.target, names), target_time_s=item.target_time_s,
            leads_to=lead[goal.id].id if goal.id in lead else None,
            touched=_touch(revisions, names, today=as_of), role=_said(item.role, names),
            measures=measure_views([m.model_dump(mode="json") for m in item.measures], stamped[-1] if stamped else None,
                                   thresholds, after_the_fact=item.after_the_fact,
                                   since_start=stamped if item.ongoing else ()),
        ))
    return ProfileGoals(goals=shown, goals_unreadable=read.unreadable.count("planned"),
                        dropped=[_dropped(goal, versions[goal.id]) for goal in dropped if goal.id in versions],
                        thresholds_note=THRESHOLDS_UNREADABLE if thresholds.unreadable else None)
