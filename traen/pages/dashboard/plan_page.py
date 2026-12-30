"""The Plan screen's page (``/api/plan``): the plan above the sessions, read from the item store.

Sections, in the screen's order: what is due and open (an open item's own day overdue, today or within
``plan_due.COMING_DAYS``, and the gaps: a coming week of the current phase without a role, a goal no phase
covers, a gap between phases); the season (the set phases and the planned goals, the current phase with its
purpose); the weeks of the current phase (role, intent, the hours aimed for, how many sessions are drafted);
and the rules in force, each by its limit. Everything else the store holds, every other field of these items
among it, is Memory's (``traen.app.memory``), where each row here opens its item.

**What it reads.** Items only through ``traen.plan.items_read``, and only of the kinds the screen shows
(``SHOWN_KINDS``; a hypothesis for its due line) and an episode's due day, never its text: facts, reviews, notes
and asks are not read at all, so none of their text can reach the stored page (``page_cache.payload``). It does
not import the brief: the due and gap rules are ``plan_due``'s, held equal to the brief's by a test. The
check-ins that wait on the athlete are the client's own read (trap 6). No verdict: nothing here judges a rule or
a week.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from traen.pages.dashboard._text import THRESHOLDS_UNREADABLE
from traen.pages.dashboard.cited import cited_ids, cited_names, in_words, item_handle
from traen.pages.dashboard.item_measures import Thresholds, measure_views
from traen.pages.dashboard.plan_due import (
    current_phase,
    due_state,
    phase_gaps,
    uncovered_goals,
    weeks_without_role,
)
from traen.plan.dates import iso_week_of, iso_weeks_between, week_monday
from traen.plan.items_read import (
    EpisodeDue,
    ItemRow,
    episode_dues,
    goal_order,
    goal_stamps,
    has_plan_items,
    items_of_kinds,
)
from traen.plan.loader import session_counts
from traen.schemas.dashboard import (
    PlanDueRow,
    PlanGoalView,
    PlanMeasureView,
    PlanPhaseView,
    PlanRuleView,
    PlanScreenPayload,
    PlanSeasonView,
    PlanWeekView,
)
from traen.schemas.plan_items import RETIRED_KINDS

#: The kinds whose items the screen reads whole. An episode is read for its due day and type alone
#: (``read.episode_dues``), never its text.
SHOWN_KINDS = ("goal", "phase", "week", "rule", "hypothesis")


# ── the sections ─────────────────────────────────────────────────────────────


def _is_ongoing(row: ItemRow) -> bool:
    return row.kind == "goal" and row.item.ongoing


def _due(rows: list[ItemRow], episodes: list[EpisodeDue], phases: list[tuple[dt.date, dt.date, str]],
         today: dt.date, phase_now: ItemRow | None, set_weeks: set[str]) -> list[PlanDueRow]:
    dated: list[PlanDueRow] = []
    for row in rows:
        if not row.is_open or row.kind not in ("hypothesis", "rule", "goal"):
            continue
        state = due_state(row.due_on, today)
        if state is None:
            continue
        dated.append(PlanDueRow(kind="goal_review" if _is_ongoing(row) else row.kind, state=state,
                                label=item_handle(row.kind, row.item.model_dump(mode="json")),
                                item_id=row.id, due_on=row.due_on, days=(row.due_on - today).days))
    for episode in episodes:
        state = due_state(episode.due_on, today) if episode.is_open else None
        if state is None:
            continue
        dated.append(PlanDueRow(kind="episode", state=state,
                                label="Illness" if episode.episode_type == "illness" else "Injury",
                                item_id=episode.id, due_on=episode.due_on, days=(episode.due_on - today).days))
    dated.sort(key=lambda d: (d.due_on, d.item_id or ""))
    gaps: list[PlanDueRow] = []
    if phase_now is not None:
        coming = iso_weeks_between(max(today, phase_now.item.starts_on), phase_now.item.ends_on)
        for iso_week in weeks_without_role(coming, set_weeks):
            gaps.append(PlanDueRow(kind="week", state="gap", label=f"Week {int(iso_week[6:])}, {iso_week[:4]}",
                                   iso_week=iso_week, due_on=week_monday(iso_week)))
    goals = {row.id: row for row in rows if row.kind == "goal" and row.is_open and not _is_ongoing(row)}
    for goal_id in uncovered_goals([(gid, g.item.on) for gid, g in goals.items()], phases):
        goal = goals[goal_id]
        gaps.append(PlanDueRow(kind="uncovered", state="gap",
                               label=item_handle("goal", goal.item.model_dump(mode="json")),
                               item_id=goal_id, due_on=goal.item.on))
    for _first, _second, start, end in phase_gaps(phases, today):
        gaps.append(PlanDueRow(kind="phase_gap", state="gap", label="No phase", gap_from=start, gap_to=end))
    return dated + gaps


def _season(rows: list[ItemRow], today: dt.date, phase_now: ItemRow | None, stamps: dict[str, list[dict]],
            thresholds: Thresholds, names: dict[str, str]) -> PlanSeasonView | None:
    phases = sorted((r for r in rows if r.kind == "phase" and r.is_open), key=lambda r: (r.item.starts_on, r.id))
    goals = sorted((r for r in rows if r.kind == "goal" and r.is_open), key=lambda r: goal_order(r.item))
    if not phases and not goals:
        return None
    days = [today, *(p.item.starts_on for p in phases), *(p.item.ends_on for p in phases),
            *(g.item.on for g in goals if not g.item.ongoing)]
    return PlanSeasonView(
        starts_on=min(days), ends_on=max(days),
        phases=[PlanPhaseView(
            id=p.id, title=p.item.title, starts_on=p.item.starts_on, ends_on=p.item.ends_on,
            weeks=len(iso_weeks_between(p.item.starts_on, p.item.ends_on)), current=p is phase_now,
            purpose=in_words(p.item.purpose, names) if p is phase_now else None,
        ) for p in phases],
        goals=[PlanGoalView(
            id=g.id, title=g.item.title, goal_type=g.item.goal_type, on=g.item.on, priority=g.item.priority,
            review_on=g.item.review_on, target=in_words(g.item.target, names), after_the_fact=g.item.after_the_fact,
            measures=_measures(g, stamps.get(g.id, []), thresholds),
        ) for g in goals],
    )


def _measures(goal: ItemRow, stamps: list[dict], thresholds: Thresholds) -> list[PlanMeasureView]:
    return measure_views([m.model_dump(mode="json") for m in goal.item.measures], stamps[-1] if stamps else None,
                         thresholds, after_the_fact=goal.item.after_the_fact,
                         since_start=stamps if goal.item.ongoing else ())


def _weeks(session: Session, phase_now: ItemRow | None, weeks: dict[str, ItemRow],
           today: dt.date, names: dict[str, str]) -> list[PlanWeekView]:
    if phase_now is None:
        return []
    iso_weeks = iso_weeks_between(phase_now.item.starts_on, phase_now.item.ends_on)
    drafted = session_counts(session, iso_weeks)
    this_week = iso_week_of(today)
    out: list[PlanWeekView] = []
    for number, iso_week in enumerate(iso_weeks, start=1):
        monday = week_monday(iso_week)
        week = weeks.get(iso_week)
        hours = week.item.hours if week is not None else None
        out.append(PlanWeekView(
            iso_week=iso_week, start_date=monday, end_date=monday + dt.timedelta(days=6), number=number,
            role=week.item.role if week is not None else None,
            intent=in_words(week.item.intent, names) if week is not None else None,
            hours_min=hours.min if hours is not None else None, hours_max=hours.max if hours is not None else None,
            sessions=drafted.get(iso_week, 0), current=iso_week == this_week,
        ))
    return out


def _rules(rows: list[ItemRow], names: dict[str, str]) -> list[PlanRuleView]:
    """The rules in force, the restrictions first, each by its title and the limit itself."""
    rules = sorted((r for r in rows if r.kind == "rule" and r.is_open),
                   key=lambda r: (r.item.rule_class != "restriction", r.id))
    return [PlanRuleView(id=r.id, title=r.item.title, limit=in_words(r.item.limit, names)) for r in rules]


#: The text of each shown kind that the screen sets, which may cite ids (``cited``).
SHOWN_TEXT = {"phase": "purpose", "goal": "target", "week": "intent", "rule": "limit"}


# ── the page ─────────────────────────────────────────────────────────────────


def build_plan_page(session: Session, *, as_of: dt.date, generated_at: dt.datetime) -> PlanScreenPayload:
    """The Plan screen for the athlete the session is scoped to, on their day ``as_of``."""
    read = items_of_kinds(session, SHOWN_KINDS)
    episodes = episode_dues(session)
    rows = read.rows
    phase_rows = [r for r in rows if r.kind == "phase" and r.is_open]
    phases = [(r.item.starts_on, r.item.ends_on, r.id) for r in phase_rows]
    now_id = current_phase(phases, as_of)
    phase_now = next((r for r in phase_rows if r.id == now_id), None)
    weeks = {r.item.week: r for r in rows if r.kind == "week" and r.is_open}
    stamps = goal_stamps(session, [r.id for r in rows if r.kind == "goal" and r.is_open and r.item.measures])
    thresholds = Thresholds(session, as_of)
    cited = cited_ids(getattr(r.item, SHOWN_TEXT[r.kind]) for r in rows if r.kind in SHOWN_TEXT and r.is_open)
    # A retired kind's item (a gate, D260) was shown, so a text that cites it still names it by title.
    names = cited_names(session, cited, shown=(*SHOWN_KINDS, *RETIRED_KINDS))
    return PlanScreenPayload(
        generated_at=generated_at, today=as_of, has_plan=has_plan_items(session),
        due=_due(rows, episodes, phases, as_of, phase_now, set(weeks)),
        season=_season(rows, as_of, phase_now, stamps, thresholds, names),
        current_phase=phase_now.item.title if phase_now is not None else None,
        weeks=_weeks(session, phase_now, weeks, as_of, names),
        rules=_rules(rows, names),
        unreadable=read.unreadable,
        thresholds_note=THRESHOLDS_UNREADABLE if thresholds.unreadable else None,
    )
