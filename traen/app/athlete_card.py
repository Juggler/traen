"""The athlete card: one page on who the athlete is and where they stand, written by code from what traen stores.

The in-app coach gets it with the day's first message (``traen.chat.card``). Hybrid on purpose: what most questions need
is there from the first word, and the rest stays a tool call away ("Effective context engineering for AI agents",
Anthropic, 2025-09-29).

**How it reaches the model.** As a tool's answer does, though no model calls it: :func:`card_for` reads inside the
athlete's scope, under row-level security, and records each build in ``tool_calls`` (``athlete_card``, caller
``coach``). So it lives here and not in the chat, whose own code may not read the plan store
(``chat-reads-through-tools``). It is no published tool: ``/mcp`` does not offer it.

**Who speaks.** Its role is ``user``, never ``system``: it quotes the athlete (their goals, rules and answers), and
nothing of theirs speaks as the operator (``traen.chat.clock``). Its first line says that traen wrote it. Every stored
text stands on one line, the coach's own page in a quote, so none of them reads as a heading of the card.

**What it is not.** No basis for a plan: the writes still need ``plan_brief``'s token. It calls no tool, so it closes no
event of a look (``traen.chat.looks``) and moves nothing the brief counts from.

**What it may claim.** Facts as the readers it shares with the brief and the screens give them: the weeks
(``coach.block``), the thresholds through the pipeline (``audit.anchors``), the week's sessions by the one completion
rule (``analytics.week``), their minutes as planned. A planned day no recording matched says just that, never that it
was missed, and a recording that matched none is counted. Each part has its own savepoint: one that cannot be read says
so and takes neither the others nor the message with it. What a part leaves out is counted.
"""

from __future__ import annotations

import datetime as dt
import time
from collections.abc import Callable, Iterable

import structlog
from sqlalchemy.orm import Session

from traen.app.mcp.calls import CallClient, record_call
from traen.clock_text import clock_text
from traen.db.context import current_athlete_id
from traen.db.identity import Athlete
from traen.db.session import open_session
from traen.memo import analytics_memo, bounded_reads
from traen.plan import items_read, profile_own
from traen.plan.dates import WEEKDAY_ABBRS, WEEKDAY_INDEX, iso_week_of, monday_of, weekday_name
from traen.plan.my_week import in_order, is_over, time_text, week_text
from traen.schemas.plan_items import (
    NOT_STATED,
    OPEN_STATUSES,
    OWN_NOTE_MAX_CHARS,
    USUAL_TIME,
    GoalFormat,
    ProfileFormat,
    ScheduleFormat,
)
from traen.timezone import athlete_day, athlete_local

#: The name its builds are recorded under (``tool_calls.tool``).
CARD_TOOL = "athlete_card"
logger = structlog.get_logger(__name__)

#: The parts a card is not worth sending without.
ESSENTIAL = frozenset({"What they want", "Now", "Their own limits", "Limits in force"})
#: What a part says when its read failed.
UNREAD = "(could not be read now)"
#: The most of each kind the card names; the rest are counted.
GOALS_SHOWN, PHASES_SHOWN, RULES_SHOWN, EPISODES_SHOWN, ENTRIES_SHOWN, CHECK_INS_SHOWN = 6, 4, 10, 4, 8, 4
#: The longest a stored text stands on the card; ``plan_items`` has it whole.
TEXT_MAX = 240
#: How far back a check-in's latest answer is named.
ANSWER_DAYS = 7
#: A week's role in words: the direction of its planned load, as the contract's ``week`` defines it.
ROLES = {"step": "planned as more load than the week before",
         "hold": "planned as about the same load as the week before",
         "unload": "planned as less load, to recover", "taper": "planned as a taper, less load before an event",
         "off": "no planned training"}
#: What the card leaves to the tools, said on it: a card that is silent on sleep must not read as good sleep.
NOT_HERE = "Not on this card: load, sleep and recovery, session comments, and whether the data is fresh."


def card_for(subject: str | None, *, caller: str, now: dt.datetime) -> str | None:
    """The card for the athlete in scope, its build recorded for ``subject``; None when it could not be built, or not
    one of its :data:`ESSENTIAL` parts: the message then goes without one and the next brings it, where a card of gaps
    would stand all day."""
    started = time.perf_counter()
    text, outcome = None, "error"
    try:
        with open_session() as s:
            text, unread = build(s, now=now)
        outcome = "error" if unread else "ok"
        if ESSENTIAL & set(unread):
            text = None
    except Exception as exc:  # the athlete's message goes out without it
        logger.warning("athlete_card_failed", error_type=type(exc).__name__)
    if subject:
        record_call(subject, tool=CARD_TOOL, caller=caller, outcome=outcome,
                    duration_ms=round((time.perf_counter() - started) * 1000), client=CallClient())
    return text


def build(s: Session, *, now: dt.datetime) -> tuple[str, list[str]]:
    """The card for the athlete the session is scoped to, as of ``now``, and the parts of it that could not be read."""
    local = athlete_local(now)
    today = local.date()
    parts: list[str] = [f"[From traen, not from the athlete: the athlete card, written {_day(today)} at {local:%H:%M} "
                        "from what is stored.]"]
    unread: list[str] = []
    with analytics_memo(), bounded_reads():
        for title, read in _PARTS:
            try:
                with s.begin_nested():
                    lines = read(s, today)
            except Exception as exc:  # a card with a gap is better than no answer: the part says so
                logger.warning("athlete_card_part_failed", part=title, error_type=type(exc).__name__)
                lines = [UNREAD]
                unread.append(title)
            if lines:
                parts.append("\n".join([f"**{title}**", *lines]))
    return "\n\n".join([*parts, NOT_HERE]), unread


# ── words ────────────────────────────────────────────────────────────────────


def _one(text: object, limit: int = TEXT_MAX) -> str:
    line = " ".join(str(text).split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def _day(day: dt.date) -> str:
    return f"{weekday_name(day)} {day.isoformat()}"


def _dated(value: dt.date | str) -> str:
    return value.isoformat() if isinstance(value, dt.date) else _one(value)


def _ahead(day: dt.date, today: dt.date) -> str:
    """"in 17 weeks and 5 days", "tomorrow", "3 days ago"."""
    days = (day - today).days
    if days in (0, 1):
        return ("today", "tomorrow")[days]
    weeks, rest = divmod(abs(days), 7)
    said = [f"{n} {unit}{'' if n == 1 else 's'}" for n, unit in ((weeks, "week"), (rest, "day")) if n]
    return f"{' and '.join(said)} ago" if days < 0 else f"in {' and '.join(said)}"


def _some(lines: list[str], most: int, what: str) -> list[str]:
    """The first ``most`` lines, the rest counted."""
    left = len(lines) - most
    return lines if left <= 0 else [*lines[:most], f"- and {left} more {what} (plan_items)"]


def _open(s: Session, kind: str) -> tuple[list[items_read.ItemRow], int]:
    """The open items of ``kind``, and how many open ones no longer read: a limit that cannot be read is said, never
    left out in silence."""
    found = items_read.items_of_kinds(s, (kind,), statuses=tuple(sorted(OPEN_STATUSES[kind])))
    return found.rows, len(found.unreadable)


def _unread(count: int, one: str, more: str) -> list[str]:
    return [f"- {count} {one if count == 1 else more} could not be read."] if count else []


# ── parts ────────────────────────────────────────────────────────────────────


def _who(s: Session, today: dt.date) -> list[str]:
    from traen.analytics.weight_measures import NEAREST_WEIGHT_DAYS, wellness_readings
    from traen.db.identity import SEED_ATHLETE_NAME
    from traen.db.models import WellnessMetric
    from traen.pages.dashboard.profile import body_rows, you_line
    from traen.pages.dashboard.wellness import BodyFigure

    athlete = s.get(Athlete, current_athlete_id())
    declared = items_read.declared_values(s)
    weights = wellness_readings(s, "weight", days=NEAREST_WEIGHT_DAYS, end=today)
    last = max(weights, default=None)
    figures = {} if last is None else {
        WellnessMetric.WEIGHT: BodyFigure(value=weights[last], on=last, measured_on=last)}
    weight = next((row for row in body_rows(figures, declared) if row.label == "Weight"), None)
    said = [_one(athlete.name) if athlete is not None and athlete.name != SEED_ATHLETE_NAME else None,
            you_line(athlete, declared, today),
            f"{weight.value} {weight.unit}" + (f" ({weight.on.isoformat()})" if weight.on else "") if weight else None,
            _one(declared["descriptor"].value) if "descriptor" in declared else None]
    line = ", ".join(part for part in said if part)
    return [line or "Nothing stored yet."]


def _goal(goal: GoalFormat, today: dt.date) -> str:
    target = f'"{_one(goal.target)}"' if goal.target != NOT_STATED else None
    if goal.ongoing:
        head = f"{_one(goal.title)} ({goal.goal_type})"
        when = ("was due to be judged " if goal.review_on < today else "next judged ") + goal.review_on.isoformat()
    else:
        head = _one(goal.title)
        when = f"{_day(goal.on)}, {_ahead(goal.on, today)}, priority {goal.priority}"
    time = f"target time {clock_text(goal.target_time_s, hours=True)}" if goal.target_time_s is not None else None
    return "- " + ", ".join(part for part in (head, when, time) if part) + (f". {target}" if target else "") + (
        f". Role: {_one(goal.role)}" if goal.role != NOT_STATED else "")


def _goals(s: Session, today: dt.date) -> list[str]:
    rows, unread = _open(s, "goal")
    # By priority first, as the brief has them, so the cut never hides an A race behind nearer, smaller ones.
    goals = sorted((row.item for row in rows), key=lambda g: (g.ongoing, g.priority or "", items_read.goal_order(g)))
    return [*_some([_goal(goal, today) for goal in goals], GOALS_SHOWN, "goals"),
            *_unread(unread, "goal", "goals")] or ["No goal is stored."]


def _road(s: Session, today: dt.date) -> list[str]:
    lines = []
    for phase in items_read.set_phases(s):
        if phase.ends_on < today:
            continue
        line = (f"- {_one(phase.title)}, {phase.starts_on.isoformat()} to {phase.ends_on.isoformat()}: "
                f"{_one(phase.purpose)}")
        if phase.starts_on <= today:
            week, weeks = (today - phase.starts_on).days // 7 + 1, ((phase.ends_on - phase.starts_on).days + 1) // 7
            line += f" **Now: week {week} of {weeks}.**"
        lines.append(line)
    return _some(lines, PHASES_SHOWN, "phases") or ["No phase is stored from today on."]


def _thresholds(s: Session, today: dt.date) -> list[str]:
    from traen.analytics.audit.anchors import target_anchor_statuses
    from traen.coach.dose import LOAD_ANCHORS, anchors_line

    found = target_anchor_statuses(s, evidence_date=today)
    if not any(found.get(anchor) is not None and found[anchor].anchor is not None for anchor in LOAD_ANCHORS):
        return ["No FTP, threshold pace, threshold heart rate or CSS is known yet."]
    return [f"{anchors_line(found)} (each: value, the day of its evidence, status; unsupported: no usable evidence)"]


def _ill(s: Session, start: dt.date, today: dt.date) -> str:
    """" (ill 3 days)" for the week from ``start``, by the one rule of which days an illness covers; "at least" where
    one is resolved with no last day stated, which counts its first day alone (E-S199)."""
    window = items_read.illness_window(s, start, start + dt.timedelta(days=6), today=today)
    if window is None:
        return " (illness could not be read)"
    if not (days := len(window.days)):
        return ""
    least = "at least " if any(span.last_day is None and not span.is_open for span in window.spans) else ""
    return f" (ill {least}{days} day{'' if days == 1 else 's'})"


def _now(s: Session, today: dt.date) -> list[str]:
    """The last four weeks' hours, this week's sessions, the next week's role and hours."""
    from traen.coach.block import WEEKS_BEFORE, read_block

    rows, unread = read_block(s, today=today)
    broken = {line.split(":", 1)[0] for line in unread}
    this = iso_week_of(today)
    at = next(n for n, row in enumerate(rows) if row["week"] == this)
    monday = monday_of(today)

    def planned(row: dict[str, str], none: str) -> str:
        return "the plan could not be read" if row["week"] in broken else none

    past = []
    for n, row in enumerate(rows[:at]):
        against = (f" of {row['planned_h']}" if row["planned_h"] != "-" else
                   f" ({planned(row, 'no plan stored')})")
        past.append(f"{row['done_h']}{against}{_ill(s, monday - dt.timedelta(weeks=at - n), today)}")
    said = (f"- The last {WEEKS_BEFORE} weeks, hours recorded of planned (the plan as stored now), oldest first: "
            f"{', '.join(past)}.")
    if any(span.onset_in_words for span in items_read.illness_spans(s, today=today)):
        said += " An illness with no dated start is not counted."
    week = planned(rows[at], "") or _sessions(s, this, today)
    lines = [said, f"- This week, {monday.isoformat()} to {(monday + dt.timedelta(days=6)).isoformat()}"
                   f"{_role(rows[at])}. {week[:1].upper()}{week[1:]}"]
    if at + 1 < len(rows):
        row = rows[at + 1]
        stored = (f"{row['planned_h']} h of sessions planned so far" if row["planned_h"] != "-" else
                  planned(row, "no session planned yet"))
        lines.append(f"- Next week{_role(row)}: {stored}.")
    return lines


def _role(row: dict[str, str]) -> str:
    said = [ROLES.get(row["role"]), f"{row['hours']} h intended" if row["hours"] != "-" else None]
    return "".join(f", {part}" for part in said if part)


def _sessions(s: Session, iso_week: str, today: dt.date) -> str:
    """This week's planned sessions: done, still to come, and those whose day has passed with nothing recorded."""
    from traen.analytics.week import get_planned_summary, status_on
    from traen.plan.loader import readable_weeks
    from traen.schemas.plan_vocabulary import is_key_session

    summary = get_planned_summary(s, iso_week)
    if not summary.sessions:
        return f"{_one(summary.note)}." if summary.note else "No session is planned."
    key = {one.id for week in readable_weeks(s, [iso_week]) for one in week.sessions
           if is_key_session(one.sport, one.prescription.model_dump().get("general_info"))}
    said: dict[str, list[str]] = {"Done": [], "To come": [], "Planned, no recording matched": []}
    for one in sorted(summary.sessions, key=lambda e: (e.date, e.id)):
        status = status_on(one.date, one.executed, today)
        under = {"completed": "Done", "missed": "Planned, no recording matched"}.get(status, "To come")
        minutes = f", planned {one.duration_minutes:.0f} min" if one.duration_minutes else ""
        when = "today" if one.date == today else one.weekday
        said[under].append(f"{when} {one.sport} {_one(one.title, 80)}{minutes}{' (key)' if one.id in key else ''}")
    loose = summary.unplanned_count
    return " ".join([*(f"{name}: {'; '.join(found)}." for name, found in said.items() if found),
                     *([f"{loose} recording{' matches' if loose == 1 else 's match'} no planned session."]
                       if loose else [])])


def _last_key(s: Session, today: dt.date) -> list[str]:
    from traen.coach.assessments import brief_key_sessions

    counted, *assessed = brief_key_sessions(s, today=today)
    return [f"- Done {_one(counted, 300)}", *(f"- Latest assessed: {_one(line, 300)}" for line in assessed[:1])]


def _entry(entry: ScheduleFormat) -> str:
    if entry.schedule_type == "time":
        return f"Most training each day holds: {week_text(entry.day_minutes, time_text)}"
    if entry.schedule_type == "fixed":
        coached = ", set by someone else" if entry.coached else ""
        return (f"Every {WEEKDAY_ABBRS[WEEKDAY_INDEX[entry.weekday]]}: {_one(entry.title)}, {entry.sport} "
                f"{entry.minutes} min{coached}")
    days = (f"No day set ({_one(entry.when)})" if entry.starts_on is None else
            f"{entry.starts_on.isoformat()} to {entry.ends_on.isoformat() if entry.ends_on else 'open'}")
    said = [_one(entry.title)]
    if entry.sports_closed:
        said.append(f"no {', '.join(entry.sports_closed)}")
    if entry.minutes is not None and entry.minutes != USUAL_TIME:
        said.append(f"at most {entry.minutes} min a day" if entry.minutes else "no time to train")
    return f"{days}: {', '.join(said)}"


def _when(s: Session, today: dt.date) -> list[str]:
    rows, unread = _open(s, "schedule")
    standing = sorted((row.item for row in rows), key=in_order)
    lines = [f"- {_entry(entry)}" + (f" ({_one(entry.note)})" if entry.note else "")
             for entry in standing if not is_over(entry, today)]
    return [*_some(lines, ENTRIES_SHOWN, "entries"), *_unread(unread, "entry", "entries")] or ["They have not said."]


def _own(s: Session, *types: str) -> tuple[list[str], int]:
    """The athlete's own ``profile`` entries of ``types``, as the Profile lists them, a line each with its note whole;
    and how many of any type no longer read."""
    rows, unread = _open(s, "profile")
    entries: list[ProfileFormat] = [row.item for row in sorted(rows, key=lambda r: profile_own.in_order(
        r.item, r.created_at)) if row.item.profile_type in types]
    lines = [f"- {_one(e.title)}" + (f" ({_one(e.note, OWN_NOTE_MAX_CHARS)})" if e.note else "") for e in entries]
    return lines, unread


def _their_limits(s: Session, _today: dt.date) -> list[str]:
    lines, unread = _own(s, "limit")
    return [*_some(lines, RULES_SHOWN, "limits"), *_unread(unread, "entry", "entries")] or ["They have not said."]


def _their_ways(s: Session, _today: dt.date) -> list[str]:
    """How they want things done and what they have to train with. An entry that cannot be read is counted with their
    limits; here a silence beside one is never read as theirs (E-S26)."""
    parts = []
    for name, kind in (("Preferences", "preference"), ("Equipment", "equipment")):
        lines, unread = _own(s, kind)
        none = "none that could be read." if unread else "they have not said."
        parts += [f"{name}:", *_some(lines, ENTRIES_SHOWN, "entries")] if lines else [f"{name}: {none}"]
    return parts


def _limits(s: Session, today: dt.date) -> list[str]:
    """The open episodes, then the rules in force: a clinician's first, then the restrictions, so the cut never hides
    one behind a way to plan. One tied to a phase that is not current says so."""
    held, unread = _open(s, "rule")
    phase = items_read.phase_holding(items_read.set_phases(s), today)
    rules = []
    for row in sorted(held, key=lambda r: (r.item.set_by != "clinician", r.item.rule_class != "restriction", r.id)):
        rule = row.item
        sports = rule.sports if isinstance(rule.sports, str) else ", ".join(rule.sports)
        sports = "sports not stated" if sports == NOT_STATED else sports
        by = {"athlete": "set by the athlete", "clinician": "a clinician's"}.get(
            rule.set_by, "who set it is not stated")
        line = f"- {_one(rule.limit)} ({sports}; {by}) Lifts when: {_one(rule.lifts_when).rstrip('.')}."
        if rule.missing_report is not None:
            line += f" If no report: {_one(rule.missing_report).rstrip('.')}."
        if isinstance(rule.review_on, dt.date) and rule.review_on < today:
            line += f" Review was due {rule.review_on.isoformat()}; it still holds."
        if rule.phase is not None and (phase is None or rule.phase != phase.id):
            line += " It belongs to a phase that is not the current one."
        rules.append(line)
    open_ones, lost = _open(s, "episode")
    episodes = [
        f"- {row.item.episode_type.capitalize()}, {_one(row.item.site)}, {row.status}, "
        f"next check {_dated(row.item.next_check_on)}: {_one(row.item.current_state)}"
        for row in open_ones]
    return [*_some(episodes, EPISODES_SHOWN, "injuries and illnesses"),
            *_unread(lost, "injury or illness", "injuries or illnesses"), *_some(rules, RULES_SHOWN, "rules"),
            *_unread(unread, "rule", "rules")] or ["None recorded."]


def _check_ins(s: Session, today: dt.date) -> list[str]:
    from traen.interactions.store import active_check_ins, answers_between

    asked = active_check_ins(s, today)
    answers = answers_between(s, [q.id for q in asked], today - dt.timedelta(days=ANSWER_DAYS - 1), today)
    lines = []
    for question in asked:
        said = answers.get(question.id)
        answer = (f"{said[-1][0].isoformat()}: {_one(said[-1][1])}{'/10' if question.kind == 'scale_0_10' else ''}"
                  if said else f"no answer in {ANSWER_DAYS} days")
        lines.append(f'- "{_one(question.prompt, 120)}" {answer}')
    return lines if len(lines) <= CHECK_INS_SHOWN else [
        *lines[:CHECK_INS_SHOWN], f"- and {len(lines) - CHECK_INS_SHOWN} more (list_interactions)"]


def _page(s: Session, _today: dt.date) -> list[str]:
    found = items_read.coach_page(s)
    if found is None:
        return ["Not written yet."]
    page = found.item.text.strip()
    return [*(f"> {line}".rstrip() for line in page.splitlines()),
            f"(written {athlete_day(found.written_at).isoformat()}, {found.id})"]


def _also(s: Session, _today: dt.date) -> list[str]:
    counts = items_read.status_counts(s)

    def of(kind: str, status: str) -> int:
        return counts.get(kind, {}).get(status, 0)

    checks = sorted(row.due_on for row in _open(s, "hypothesis")[0] if row.due_on is not None)
    held: Iterable[tuple[int, str, str]] = (
        (of("fact", "standing"), "fact", "facts"), (of("hypothesis", "open"), "open hypothesis", "open hypotheses"),
        (of("ask", "open"), "open question", "open questions"),
        (of("assessment", "written"), "judged session", "judged sessions"),
        (of("review", "written"), "review", "reviews"))
    said = [f"{n} {one if n == 1 else more}" for n, one, more in held if n]
    if not said:
        return []
    return [", ".join(said) + "." + (f" The next hypothesis to check: {checks[0].isoformat()}." if checks else "")]


_PARTS: tuple[tuple[str, Callable[[Session, dt.date], list[str]]], ...] = (
    ("Who", _who), ("What they want", _goals), ("The road there", _road), ("Thresholds", _thresholds), ("Now", _now),
    ("Key sessions", _last_key), ("When they can train", _when), ("Their own limits", _their_limits),
    ("Limits in force", _limits), ("What they prefer and have", _their_ways),
    ("Latest check-in answers", _check_ins), ("Your own page on them", _page), ("Also in memory", _also),
)
