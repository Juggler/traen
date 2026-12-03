"""The Plan screen's page (``/api/plan``): the plan above the sessions, read from the item store.

Sections, in the screen's order (P3-SPEC, the owner's decision 2): what is due and open (an open
item's own day overdue, today or within ``plan_due.COMING_DAYS``, and the gaps: a coming week of the
current phase without a role, a goal no phase covers, a gap between phases); the season (the set
phases and the planned goals, the current phase with its purpose); the weeks of the current phase
(role, intent, the hours aimed for, how many sessions are drafted); the rules in force; the open
gates with their checks and measures; the open hypotheses; and the changes, item revisions newest
first.

**What it reads.** Items only through ``traen.plan.items_read``, and only of the kinds the screen
shows (``SHOWN_KINDS``) and an episode's due day, never its text: facts, reviews, notes and asks are
not read at all, so none of their text can reach the stored page (``page_cache.payload``). A change's
reason and values name the items and sessions they cite in words (``cited``): a hidden kind by its
kind alone. It imports neither the brief nor the measure printers (``plan_measures``;
``page-cache-reads``): the due and gap rules are ``plan_due``'s, held equal to the brief's by a test.
A measure prints what the item's latest stamp stored (a W/kg in ``weight_measures.w_per_kg_text``'s
wording); a threshold also prints what the pipeline selects today (``get_threshold_state``), and no
other measure is recomputed. The check-ins that wait on the athlete are the client's own read (trap 6).
No verdict: nothing here judges a gate, a rule or a week.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Iterator
from typing import Any

import structlog
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from traen.analytics.weight_measures import w_per_kg_text
from traen.db.errors import log_swallowed
from traen.pages.dashboard._text import THRESHOLDS_UNREADABLE, author_label
from traen.pages.dashboard.cited import cited_ids, cited_names, in_words, item_handle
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
    RevisionRow,
    episode_dues,
    has_plan_items,
    items_of_kinds,
    latest_stamps,
    recent_revisions,
)
from traen.plan.loader import session_counts
from traen.schemas.dashboard import (
    PlanChangeView,
    PlanDueRow,
    PlanFieldChange,
    PlanGateView,
    PlanGoalView,
    PlanHypothesisView,
    PlanMeasureView,
    PlanPhaseView,
    PlanRuleView,
    PlanScreenPayload,
    PlanSeasonView,
    PlanWeekView,
)
from traen.schemas.plan_items import NOT_STATED
from traen.timezone import athlete_day

#: The kinds whose items the screen reads whole. An episode is read for its due day and type alone
#: (``read.episode_dues``), never its text.
SHOWN_KINDS = ("goal", "phase", "week", "gate", "rule", "hypothesis")
#: The kinds whose revisions the Changes list shows (an episode's are not: its text is the Profile's).
CHANGE_KINDS = ("goal", "phase", "week", "gate", "rule", "hypothesis")
#: The changes the page carries: ten shown, the rest behind "All changes"; the total is counted.
CHANGES_CARRIED = 50

logger = structlog.get_logger(__name__)

#: An anchor's name on screen.
ANCHOR_LABELS = {
    "ftp": "FTP", "critical_power": "Critical power", "w_prime": "W′", "lt1_power": "LT1 power",
    "lthr_bike": "LTHR, bike", "hr_max_bike": "Max HR, bike", "threshold_pace": "Threshold pace",
    "critical_speed": "Critical speed", "d_prime": "D′", "lt1_pace": "LT1 pace", "lthr_run": "LTHR, run",
    "hr_max_run": "Max HR, run", "css": "CSS", "lt1_pace_swim": "LT1 pace, swim",
}
#: A measure's name on screen, by its ``measure``.
MEASURE_LABELS = {
    "test_result": "Test result", "load_model": "Fitness, fatigue and form (model)",
    "week_volume": "Week volume", "done_of_planned": "Done of planned", "session_rpe": "Session RPE",
    "efficiency_factor": "Efficiency factor", "hrv_7d": "HRV, 7-day average", "resting_hr": "Resting heart rate",
    "checkin_answers": "Check-in answers", "race_time": "Race time", "best_effort": "Best effort",
    "longest_session": "Longest session", "body_weight": "Body weight", "w_per_kg": "W/kg",
}
#: A changed field's name on screen; any other is its name in words.
FIELD_LABELS = {
    "on": "Day", "starts_on": "Starts", "ends_on": "Ends", "due_on": "Due", "review_on": "Review",
    "check_on": "Check", "if_pass": "If it passes", "if_not": "If not", "lifts_when": "Lifts when",
    "set_by": "Set by", "rule_class": "Class", "would_change": "Would change it", "planned_tests": "Planned tests",
}
#: Fields a change never lists: the envelope, the measures (named in the item), the stamp flag.
QUIET_FIELDS = frozenset({"id", "kind", "measures", "after_the_fact", "activity_key", "official_time_s"})


# ── values ───────────────────────────────────────────────────────────────────


def _clock(hours: float) -> str:
    """Hours as the screens write them: 8, 9:30, 2:05 (the client's ``hoursPart``), a half minute
    rounded up as the client's ``Math.round`` does (Python's ``round`` would round it to even)."""
    minutes = math.floor(hours * 60 + 0.5)
    return f"{minutes // 60}" if minutes % 60 == 0 else f"{minutes // 60}:{minutes % 60:02d}"


def _hours(minutes: float) -> str:
    return f"{_clock(minutes / 60)} h"


def _hours_range(low: float, high: float) -> str:
    """An hours range, "8–9:30 h", one figure when both ends agree: the client's ``hoursText``."""
    return f"{_clock(low)} h" if _clock(low) == _clock(high) else f"{_clock(low)}–{_clock(high)} h"


#: A pace unit as the screens write it (``wiki/ui-ux.md``, Copy: "4:18 /km", "1:38 /100 m").
PACE_UNITS = {"min/km": "/km", "min/100m": "/100 m", "min/mi": "/mi"}


def _shown(display_value: object, display_unit: object) -> str | None:
    """A threshold's value and unit as one text, a pace in the screens' form: the one rule for both
    the stamped value and today's."""
    if not display_value:
        return None
    unit = PACE_UNITS.get(str(display_unit or ""), str(display_unit or ""))
    return f"{display_value} {unit}".strip()


def _measure_label(ref: dict) -> str:
    measure = ref.get("measure")
    if measure == "threshold":
        return ANCHOR_LABELS.get(str(ref.get("anchor")), str(ref.get("anchor")))
    label = MEASURE_LABELS.get(str(measure), str(measure).replace("_", " ").capitalize())
    if measure == "w_per_kg":
        return f"W/kg ({ANCHOR_LABELS.get(str(ref.get('anchor')), ref.get('anchor'))})"
    if measure in ("longest_session", "week_volume", "best_effort", "efficiency_factor") and ref.get("sport"):
        label += f", {ref['sport']}"
    if measure == "best_effort" and ref.get("effort"):
        label += f" {ref['effort']}"
    if ref.get("iso_week"):
        label += f", {ref['iso_week']}"
    return label


def _threshold_text(value: dict) -> str | None:
    if not value.get("available"):
        return None
    return _shown(value.get("display_value"), value.get("display_unit"))


def _value_text(value: Any) -> str | None:
    """A stamped value as a short text, for the measures that have one plain number; None for the
    rest (their values are the brief's to print) and for a value that was not available."""
    if not isinstance(value, dict) or not value.get("available"):
        return None
    measure = value.get("measure")
    if measure == "threshold":
        return _threshold_text(value)
    if measure == "w_per_kg" and isinstance(value.get("w_per_kg"), int | float):
        return w_per_kg_text(value["w_per_kg"])
    if measure == "body_weight":
        mean = (value.get("window") or {}).get("mean_kg")
        return f"{mean:.1f} kg" if isinstance(mean, int | float) else None
    if measure == "hrv_7d" and isinstance(value.get("trend_7d_geomean_ms"), int | float):
        return f"{value['trend_7d_geomean_ms']:.0f} ms"
    if measure == "resting_hr" and isinstance(value.get("mean_7d"), int | float):
        return f"{value['mean_7d']:.0f} bpm"
    if measure == "best_effort" and isinstance(value.get("best"), str):
        return value["best"]
    if measure == "longest_session":
        primary = value.get("by_distance") if value.get("primary") == "distance" else value.get("by_duration")
        if isinstance(primary, dict):
            if value.get("primary") == "distance" and isinstance(primary.get("distance_km"), int | float):
                return f"{primary['distance_km']:.1f} km"
            if isinstance(primary.get("minutes"), int | float):
                return _hours(primary["minutes"])
    if measure == "race_time":
        for key in ("official", "watch_timer", "watch_elapsed", "moving"):
            line = value.get(key)
            if isinstance(line, dict) and isinstance(line.get("clock"), str):
                return line["clock"]
    if measure == "load_model":
        named = (("ctl", "fitness"), ("atl", "fatigue"), ("tsb", "form"))
        parts = [f"{name} {_whole(value[key])}" for key, name in named
                 if isinstance(value.get(key), int | float)]
        return ", ".join(parts) or None
    if measure == "week_volume":
        # A zero is a value: a week with nothing recorded reads "0 h".
        minutes = (value.get("total") or {}).get("minutes")
        return _hours(minutes) if isinstance(minutes, int | float) else None
    if measure == "done_of_planned":
        sports = [row for row in (value.get("by_sport") or {}).values() if isinstance(row, dict)]
        planned = sum(row.get("planned_minutes") or 0 for row in sports)
        done = sum(row.get("done_minutes") or 0 for row in sports)
        return f"planned {_hours(planned)}, done {_hours(done)}" if sports else None
    if measure == "session_rpe":
        rpes = [e.get("rpe") for e in value.get("entries") or [] if isinstance(e, dict)]
        return f"RPE {rpes[0]:g}" if len(rpes) == 1 and isinstance(rpes[0], int | float) else None
    if measure == "efficiency_factor" and isinstance(value.get("week_ef_median"), int | float):
        return f"{value['week_ef_median']:.2f}"
    return None


def _whole(value: float) -> str:
    """A number to the unit, half up as the client rounds, never "-0"."""
    n = math.floor(value + 0.5)
    return str(n if n != 0 else 0)


#: A stamped value the page cannot print as one plain figure (a test review, check-in answers).
NOT_SHOWN = "not shown here"


class _Thresholds:
    """Today's selected thresholds, read once through the pipeline when an item names one, by the
    stamp's own rule (``plan_measures.print_threshold``: ``anchor_statuses`` on the day, its
    selection, a stale one included), so the two columns differ only where the selection moved.
    A failed read leaves today's value out and says so (``unreadable``), never a 500 on the page,
    as the Profile does (m003 ARCH-005); a database failure surfaces."""

    def __init__(self, session: Session, today: dt.date) -> None:
        self._session, self._today = session, today
        self._read: dict[str, tuple[str | None, dt.date | None]] | None = None
        self.unreadable = False

    def get(self, anchor: str) -> tuple[str | None, dt.date | None]:
        if self._read is None:
            try:
                self._read = self._load()
            except SQLAlchemyError:
                raise
            except Exception as exc:  # noqa: BLE001 — see the docstring
                log_swallowed(logger, "plan_page: thresholds unavailable", exc)
                self._read, self.unreadable = {}, True
        return self._read.get(anchor, (None, None))

    def _load(self) -> dict[str, tuple[str | None, dt.date | None]]:
        from traen.analytics.threshold_state.status import anchor_statuses
        from traen.analytics.threshold_state.vocabulary import anchor_name
        from traen.analytics.zones_view import normalise_as_of

        out: dict[str, tuple[str | None, dt.date | None]] = {}
        for anchor_id, standing in anchor_statuses(self._session, as_of=normalise_as_of(self._today)).items():
            selected = standing.anchor
            if selected is None or selected.value is None or not selected.display_value:
                continue
            out[anchor_name(anchor_id)] = (_shown(selected.display_value, selected.display_unit), selected.source_date)
        return out


def _measures(row: ItemRow, stamps: dict[str, dict], thresholds: _Thresholds) -> list[PlanMeasureView]:
    """The item's measures: each as its latest stamp printed it and, a threshold only, today."""
    stamp = stamps.get(row.id) or {}
    stamped_on = _a_day(stamp.get("athlete_today"))
    values = {repr(_key(pair.get("ref"))): pair.get("value")
              for pair in stamp.get("values", []) if isinstance(pair, dict)}
    out: list[PlanMeasureView] = []
    for model in getattr(row.item, "measures", None) or []:
        ref = model.model_dump(mode="json", exclude_none=True)
        stored = values.get(repr(_key(ref)))
        then = None if row.item.after_the_fact else _value_text(stored)
        # A stamped value that is there but no plain figure: said, never a bare dash.
        note = NOT_SHOWN if then is None and isinstance(stored, dict) and stored.get("available") else None
        today, today_on = (None, None)
        if ref.get("measure") == "threshold":
            today, today_on = thresholds.get(str(ref.get("anchor")))
        out.append(PlanMeasureView(label=_measure_label(ref), then=then, then_note=note,
                                   then_on=stamped_on if then else None, today=today, today_on=today_on))
    return out


def _key(ref: Any) -> Any:
    return tuple(sorted(ref.items())) if isinstance(ref, dict) else ref


def _a_day(value: Any) -> dt.date | None:
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


# ── the sections ─────────────────────────────────────────────────────────────


def _due(rows: list[ItemRow], episodes: list[EpisodeDue], phases: list[tuple[dt.date, dt.date, str]],
         today: dt.date, phase_now: ItemRow | None, set_weeks: set[str]) -> list[PlanDueRow]:
    dated: list[PlanDueRow] = []
    for row in rows:
        if not row.is_open or row.kind not in ("gate", "hypothesis", "rule", "goal"):
            continue
        state = due_state(row.due_on, today)
        if state is None:
            continue
        dated.append(PlanDueRow(kind=row.kind, state=state,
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
    goals = {row.id: row for row in rows if row.kind == "goal" and row.is_open}
    for goal_id in uncovered_goals([(gid, g.item.on) for gid, g in goals.items()], phases):
        goal = goals[goal_id]
        gaps.append(PlanDueRow(kind="uncovered", state="gap",
                               label=item_handle("goal", goal.item.model_dump(mode="json")),
                               item_id=goal_id, due_on=goal.item.on))
    for _first, _second, start, end in phase_gaps(phases, today):
        gaps.append(PlanDueRow(kind="phase_gap", state="gap", label="No phase", gap_from=start, gap_to=end))
    return dated + gaps


def _season(rows: list[ItemRow], today: dt.date, phase_now: ItemRow | None, stamps: dict[str, dict],
            thresholds: _Thresholds) -> PlanSeasonView | None:
    phases = sorted((r for r in rows if r.kind == "phase" and r.is_open), key=lambda r: (r.item.starts_on, r.id))
    goals = sorted((r for r in rows if r.kind == "goal" and r.is_open), key=lambda r: (r.item.on, r.id))
    if not phases and not goals:
        return None
    days = [today, *(p.item.starts_on for p in phases), *(p.item.ends_on for p in phases), *(g.item.on for g in goals)]
    return PlanSeasonView(
        starts_on=min(days), ends_on=max(days),
        phases=[PlanPhaseView(
            id=p.id, title=p.item.title, starts_on=p.item.starts_on, ends_on=p.item.ends_on,
            weeks=len(iso_weeks_between(p.item.starts_on, p.item.ends_on)), current=p is phase_now,
            purpose=p.item.purpose if p is phase_now else None,
        ) for p in phases],
        goals=[PlanGoalView(
            id=g.id, title=g.item.title, on=g.item.on, priority=g.item.priority, target=g.item.target,
            measures=_measures(g, stamps, thresholds), after_the_fact=g.item.after_the_fact,
        ) for g in goals],
    )


def _weeks(session: Session, phase_now: ItemRow | None, weeks: dict[str, ItemRow],
           today: dt.date) -> list[PlanWeekView]:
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
            role=week.item.role if week is not None else None, intent=week.item.intent if week is not None else None,
            hours_min=hours.min if hours is not None else None, hours_max=hours.max if hours is not None else None,
            sessions=drafted.get(iso_week, 0), current=iso_week == this_week,
        ))
    return out


def _rules(rows: list[ItemRow], titles: dict[str, str]) -> list[PlanRuleView]:
    rules = sorted((r for r in rows if r.kind == "rule" and r.status == "in_force"),
                   key=lambda r: (r.item.rule_class != "restriction", r.id))
    out: list[PlanRuleView] = []
    for row in rules:
        rule = row.item
        review_on = rule.review_on if isinstance(rule.review_on, dt.date) else None
        out.append(PlanRuleView(
            id=row.id, title=rule.title, rule_class=rule.rule_class, set_by=rule.set_by,
            sports=list(rule.sports) if isinstance(rule.sports, list) else [], all_sports=rule.sports == "all",
            lifts_when=rule.lifts_when, review_on=review_on,
            review="date" if review_on is not None else ("standing" if rule.review_on == "standing" else "not stated"),
            phase_title=titles.get(rule.phase) if rule.phase else None,
        ))
    return out


def _gates(rows: list[ItemRow], titles: dict[str, str], stamps: dict[str, dict],
           thresholds: _Thresholds) -> list[PlanGateView]:
    gates = sorted((r for r in rows if r.kind == "gate" and r.status == "open"),
                   key=lambda r: (r.item.due_on or dt.date.max, r.id))
    return [PlanGateView(
        id=r.id, title=r.item.title, due_on=r.item.due_on, about=titles.get(r.item.about),
        check=r.item.check, if_pass=r.item.if_pass, if_not=r.item.if_not,
        measures=_measures(r, stamps, thresholds), after_the_fact=r.item.after_the_fact,
    ) for r in gates]


def _hypotheses(rows: list[ItemRow], stamps: dict[str, dict], thresholds: _Thresholds) -> list[PlanHypothesisView]:
    open_ = sorted((r for r in rows if r.kind == "hypothesis" and r.status == "open"),
                   key=lambda r: (r.item.check_on if isinstance(r.item.check_on, dt.date) else dt.date.max, r.id))
    return [PlanHypothesisView(
        id=r.id, claim=r.item.claim, check_on=r.item.check_on if isinstance(r.item.check_on, dt.date) else None,
        would_change=r.item.would_change, measures=_measures(r, stamps, thresholds),
        after_the_fact=r.item.after_the_fact,
    ) for r in open_]


#: Fields that name another item by id: a change shows that item's title, or leaves the field out.
REF_FIELDS = frozenset({"about", "episode", "phase", "rests_on", "superseded_by"})
#: Who set a rule, as the screen says it.
SET_BY_WORDS = {"athlete": "You", "clinician": "Clinician", "planner": "Your Claude"}


def _text(value: Any, name: str = "") -> str | None:
    """A field's value as a change shows it: a word list joined, an hours range, a number, a status
    or class in words; None for not stated."""
    if value is None or value == NOT_STATED:
        return None
    if name == "set_by":
        return SET_BY_WORDS.get(str(value), str(value))
    if name in ("status", "rule_class") and isinstance(value, str):
        return value.replace("_", " ")
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) or None
    if isinstance(value, dict) and set(value) == {"min", "max"}:
        return _hours_range(value["min"], value["max"])
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _field_label(name: str) -> str:
    head, _, sport = name.partition(".")
    label = FIELD_LABELS.get(head, head.replace("_", " ").capitalize())
    return f"{label} ({sport})" if sport else label


def _flat(content: dict, titles: dict[str, str]) -> dict[str, Any]:
    """The content's named fields, one level of a text dict (a phase's ``method``) spread out; a
    field naming another item by id shows its title, or is left out when that item is not shown."""
    out: dict[str, Any] = {}
    for name, value in content.items():
        if name in QUIET_FIELDS:
            continue
        if name in REF_FIELDS:
            if isinstance(value, str) and value in titles:
                out[name] = titles[value]
            continue
        if isinstance(value, dict) and set(value) != {"min", "max"}:
            out.update({f"{name}.{key}": sub for key, sub in value.items()})
        else:
            out[name] = value
    return out


def _value_words(value: Any, name: str, names: dict[str, str]) -> str | None:
    """A field's value as the change shows it: in words (``_text``), the ids its text cites too."""
    text = _text(value, name)
    return in_words(text, names) if text else text


def _cited_texts(rev: RevisionRow) -> Iterator[str | None]:
    """The texts of a change that may cite ids: its reason and its fields' values, not the fields
    that hold an id by design (``REF_FIELDS``, ``QUIET_FIELDS``)."""
    yield rev.reason
    for content in (rev.content, rev.before or {}):
        yield from (str(v) for k, v in content.items() if k not in QUIET_FIELDS and k not in REF_FIELDS)


def _change(rev: RevisionRow, titles: dict[str, str], names: dict[str, str]) -> PlanChangeView:
    after = _flat(rev.content, titles)
    fields: list[PlanFieldChange] = []
    if rev.before is not None:
        before = _flat(rev.before, titles)
        for name in [*after, *(n for n in before if n not in after)]:
            # Compared as shown: a value that reads the same before and after is no change on screen.
            was, now = _value_words(before.get(name), name, names), _value_words(after.get(name), name, names)
            if was != now:
                fields.append(PlanFieldChange(field=_field_label(name), before=was, after=now))
    return PlanChangeView(
        on=athlete_day(rev.ts),
        author=author_label(rev.author),
        item_id=rev.item_id, kind=rev.kind, label=item_handle(rev.kind, rev.content),
        reason=in_words(rev.reason, names),
        created=rev.revision == 1, withdrawn=rev.item_status == "withdrawn", fields=fields,
    )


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
    titles = {r.id: r.item.title for r in rows if r.kind in ("phase", "goal", "rule") and hasattr(r.item, "title")}
    stamps = latest_stamps(session, [r.id for r in rows if getattr(r.item, "measures", None) and r.is_open])
    thresholds = _Thresholds(session, as_of)
    changes, total = recent_revisions(session, CHANGE_KINDS, limit=CHANGES_CARRIED)
    names = cited_names(session, cited_ids(t for rev in changes for t in _cited_texts(rev)), shown=SHOWN_KINDS)
    return PlanScreenPayload(
        generated_at=generated_at, today=as_of, has_plan=has_plan_items(session),
        due=_due(rows, episodes, phases, as_of, phase_now, set(weeks)),
        season=_season(rows, as_of, phase_now, stamps, thresholds),
        current_phase=phase_now.item.title if phase_now is not None else None,
        weeks=_weeks(session, phase_now, weeks, as_of),
        rules=_rules(rows, titles),
        gates=_gates(rows, titles, stamps, thresholds),
        hypotheses=_hypotheses(rows, stamps, thresholds),
        changes=[_change(rev, titles, names) for rev in changes], changes_total=total,
        unreadable=read.unreadable,
        thresholds_note=THRESHOLDS_UNREADABLE if thresholds.unreadable else None,
    )
