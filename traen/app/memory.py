"""Memory (``GET /api/memory``, the owner's ask 12-25): everything the coaching Claudes keep about the athlete and
read back.

The read holds all of it, for the search and for a link to an entry. The screen's overview lists the coach's own work
and the athlete's words (``web/src/lib/memoryScreen.js``): what the athlete has on their Profile, and a rule, which the
Plan lists, have no card there (the owner, 2026-12-30).

**What it holds**, one :class:`~traen.schemas.memory.MemoryEntry` each:

- every item of the plan store, whatever its kind and status (``items_read.every_item``), a retired kind's row
  and one whose content no format takes any more among them;
- every check-in with the athlete's answers;
- every second opinion a coach asked for (``traen.opinion``): what was asked, what the reader said, and what the
  coach did with each point (:func:`_opinion`);
- every wake-up the in-app coach set for itself (``traen.coach.wake_ups``), which the app calls a follow-up: what it
  means to look at, by when, and how it ended (:func:`_follow_up`);
- what the in-app coach carries of the chat so far: the current epoch's summary (``traen.chat.compaction``);

and the store's latest revisions as the changes list. The athlete's words about a session (comments, reports)
stand on that session's screen.

**Nothing stored is left out.** An entry is made from the item's stored content, not from a list of the fields a
screen knows: :data:`SHAPES` names the title, the text and the day of each kind, and every other field that says
something becomes a labelled field (:meth:`_Words.fields`), so a field a format gains later shows without a change
here. ``not stated``, an empty value and a ``False`` say nothing and are not drawn. An id a text cites reads as
what it names (``cited.in_words``), and the entries it names are listed under it ("Mentions").

**Read as it is served, never stored.** The check-ins, the second opinions, the wake-ups and the chat are on
``traen.pages.cache.UNREAD_TABLES``, and the store's health text has no second copy at rest in ``page_cache``: hence
this module's place in ``traen.app``, beside ``coach_cost``. It judges nothing: ``in_use`` says only whether an entry
still counts.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import Any, NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.chat import compaction
from traen.chat import store as chat_store
from traen.clock_text import clock_text
from traen.coach.assessments import NEXT_WORDS, OUTCOME_WORDS
from traen.db.coach_chat_models import CoachWakeUp
from traen.db.interactions_models import Answer, Question
from traen.db.second_opinion_models import SecondOpinion
from traen.interactions import schedule
from traen.interactions.store import check_in_status
from traen.opinion.report import Report
from traen.opinion.store import latest_answers
from traen.pages.dashboard._text import THRESHOLDS_UNREADABLE, author_label, day_span
from traen.pages.dashboard.cited import ID_TOKEN, cited_ids, cited_names, in_words, item_handle, week_name
from traen.pages.dashboard.item_measures import Thresholds, a_day, hours_range, measure_views
from traen.plan.dates import WEEKDAY_CODES, WEEKDAY_INDEX, WEEKDAY_NAMES, monday_of, week_monday
from traen.plan.items_read import RevisionRow, StoredItem, every_item, goal_stamps, latest_stamps, recent_revisions
from traen.plan.my_week import time_text, week_text
from traen.plan.profile_own import says_only_a_value
from traen.schemas.key_part import KeyPartFacts
from traen.schemas.memory import (
    MemoryAnswer,
    MemoryChange,
    MemoryEntry,
    MemoryField,
    MemoryFieldChange,
    MemoryPayload,
    MemoryTouch,
)
from traen.schemas.plan_items import ITEM_FORMATS, NOT_STATED, RETIRED_KINDS, USUAL_TIME
from traen.timezone import athlete_day

#: The changes the read carries; the total is counted.
CHANGES_CARRIED = 50
#: How much of an entry's title stands for it inside another's sentence.
NAME_CHARS = 60


class Shape(NamedTuple):
    """Which of a kind's fields are its title, its text, its day and the last day of its span; and whether the
    list runs from the newest day back. A kind with no title field is named by ``item_handle`` or its own rule."""

    title: str | None = None
    body: str | None = None
    on: str | None = None
    until: str | None = None
    newest_first: bool = False


SHAPES: dict[str, Shape] = {
    "goal": Shape("title", "target", "on"),
    "schedule": Shape("title", "note", "starts_on", "ends_on"),
    "profile": Shape("title", "note"),
    "rule": Shape("title", "limit"),
    "episode": Shape("site", "current_state", "onset", "closed_on", newest_first=True),
    "hypothesis": Shape("claim", "outcome", "check_on"),
    "ask": Shape("question", "answer", "due_on"),
    "fact": Shape("quote", "context", "said_on", newest_first=True),
    "note": Shape("title", "text", "on", newest_first=True),
    "review": Shape(None, "what_happened", "on", newest_first=True),
    "assessment": Shape(None, "why", newest_first=True),
    "phase": Shape("title", "purpose", "starts_on", "ends_on"),
    "week": Shape(None, "intent"),
    # Retired (D260): its rows are history.
    "gate": Shape("title", "check"),
}


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


#: A field's name on screen; any other is its name in words.
FIELD_LABELS = {
    "on": "Day", "starts_on": "Starts", "ends_on": "Ends", "review_on": "Review", "check_on": "Check",
    "due_on": "Due", "next_check_on": "Next check", "closed_on": "Ended", "lifts_when": "Lifts when",
    "set_by": "Set by", "rule_class": "Type", "episode_type": "Type", "limit": "The rule", "reason": "Why",
    "missing_report": "If nothing is reported", "would_change": "Would change it", "planned_tests": "Planned tests",
    "said_on": "Said", "said_by": "Said by", "relayed": "Retold, not word for word", "quote": "The words",
    "window": "Applies", "declares": "Sets on your profile", "superseded_by": "Replaced by", "rests_on": "Rests on",
    "episode": "Injury or illness", "current_state": "State", "what_happened": "What happened",
    "waits_on": "Waits on", "official_time_s": "Official time", "target_time_s": "Target time",
    "after_the_fact": "Written afterwards",
    "hypotheses": "Tests", "facts": "What you said", "lessons": "Learned", "deviations": "Went otherwise",
    "next": "Next time", "next_note": "How", "goal_type": "Type", "supports": "Your coach builds",
    "day_minutes": "At most", "minutes": "Time", "coached": "With a coach", "sports_closed": "Can't train",
    "card": "Your coach's page about you", "profile_type": "Type",
}
#: Fields never listed by name: the envelope, and what the entry carries in a place of its own.
QUIET_FIELDS = frozenset({"id", "kind", "measures", "activity_key"})
WHO = {"athlete": "You", "clinician": "Clinician", "planner": "Your Claude", "other": "Someone else"}
#: The stored words the screen says otherwise, by field.
VALUE_WORDS: dict[str, Mapping[str, str]] = {
    "set_by": WHO, "said_by": WHO, "waits_on": WHO,
    "rule_class": {"restriction": "Restriction", "plan": "Plan rule"},
    "sports": {"all": "All sports"},
    "outcome": {key: _capital(said) for key, said in OUTCOME_WORDS.items()},
    "next": {key: _capital(said) for key, said in NEXT_WORDS.items()},
    "minutes": {USUAL_TIME: "As usual"},
}
#: The profile values a fact declares, in words.
DECLARED = {"descriptor": ("Who you are", ""), "born_on": ("Born", ""), "height_cm": ("Height", " cm"),
            "weight_kg": ("Weight", " kg"), "resting_hr": ("Resting HR", " bpm"), "hrv_ms": ("HRV", " ms")}
#: The kind of an entry whose fact states a value the Profile shows and nothing else
#: (``profile_own.says_only_a_value``): a figure, apart from what the athlete told their coach.
STATED_VALUE = "stated_value"
#: The statuses that go without saying while an item counts.
PLAIN_STATUSES = frozenset({"set", "planned", "in_force", "standing", "open", "written"})
ANSWERED_WITH = {"scale_0_10": "0 to 10", "bool": "Yes or no", "text": "Your words"}

_ITEM_ID = re.compile(r"i_[a-z0-9]{12}")
_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_ISO_WEEK = re.compile(r"\d{4}-W\d{2}")


def _clip(text: str) -> str:
    return text if len(text) <= NAME_CHARS else text[:NAME_CHARS].rsplit(" ", 1)[0].rstrip(",.;:") + "…"


def _says_nothing(value: Any) -> bool:
    return value is None or value is False or value == NOT_STATED or value in ("", [], {})


def declared_text(declared: dict, words: _Words) -> str | None:
    """A profile value a fact declares, in words ("Height: 171 cm"); None for a name ``DECLARED`` does not hold.
    Memory is the only screen that shows a descriptor."""
    if declared.get("name") not in DECLARED:
        return None
    label, unit = DECLARED[declared["name"]]
    return f"{label}: {words.value('', declared.get('value'))}{unit}"


class _Words:
    """Stored values as the athlete reads them. ``handles`` names an item or a check-in by its id; ``names`` is
    what an id inside a sentence reads as."""

    def __init__(self, today: dt.date, handles: dict[str, str], sessions: dict[str, str]) -> None:
        self.today = today
        self.handles = handles
        self.names = {**{key: f"“{_clip(handle)}”" for key, handle in handles.items()}, **sessions}

    def prose(self, text: str) -> str:
        return in_words(text, self.names)

    def day(self, value: dt.date) -> str:
        return day_span(value, value, today=self.today)

    def fields(self, content: dict, leave: Iterable[str] = ()) -> dict[str, MemoryField]:
        """Every field of ``content`` that says something, by its name: one that holds ids as the entries it
        names, a dict of texts (a phase's ``method``) as one field each, the rest as text."""
        out: dict[str, MemoryField] = {}
        for name, value in content.items():
            if name in QUIET_FIELDS or name in leave or _says_nothing(value):
                continue
            label = FIELD_LABELS.get(name, _capital(name.replace("_", " ")))
            ids = value if isinstance(value, list) else [value]
            if all(isinstance(v, str) and _ITEM_ID.fullmatch(v) for v in ids):
                out[name] = MemoryField(label=label, items=ids)
            elif name == "method" and isinstance(value, dict):
                for sport, text in value.items():
                    out[f"{name}.{sport}"] = MemoryField(
                        label=f"{label} ({'all sports' if sport == 'all' else sport})", text=self.value(name, text))
            else:
                out[name] = MemoryField(label=label, text=self.value(name, value))
        return out

    def value(self, name: str, value: Any) -> str:
        """One stored value as text, whatever its shape: a shape no line below knows reads as it is stored."""
        said = VALUE_WORDS.get(name, {})
        if isinstance(value, list):
            if name == "deviations":
                return "\n".join(self._deviation(v) for v in value)
            if all(isinstance(v, str) for v in value):
                return _capital(", ".join(value))
            return "\n".join(self.value(name, v) for v in value)
        if isinstance(value, dict):
            return self._record(name, value)
        if isinstance(value, bool):
            return "Yes" if value else "No"
        if isinstance(value, int) and name == "minutes":
            return time_text(value) if value else "No time"
        if isinstance(value, int | float):
            return clock_text(value, hours=True) if name in ("official_time_s", "target_time_s") else f"{value:g}"
        text = str(value)
        if text in said:
            return said[text]
        if _ISO_DAY.fullmatch(text) and (day := a_day(text)):
            return self.day(day)
        if _ISO_WEEK.fullmatch(text):
            return week_name(text)
        return _capital(text.replace("_", " ") if name == "status" else self.prose(text))

    def _record(self, name: str, value: dict) -> str:
        if set(value) == {"min", "max"}:
            return hours_range(value["min"], value["max"])
        if name == "window" and (first := a_day(value.get("starts_on"))):
            last = a_day(value.get("ends_on"))
            span = day_span(first, last, today=self.today) if last else f"From {self.day(first)}"
            closed = ", ".join(value.get("sports_closed") or [])
            return f"{span}, no {closed}" if closed else span
        if name == "declares" and (said := declared_text(value, self)) is not None:
            return said
        if name == "day_minutes" and set(value) <= set(WEEKDAY_CODES) and all(type(v) is int for v in value.values()):
            return week_text(value)
        if name == "lessons" and isinstance(value.get("text"), str):
            return self.prose(value["text"])
        if name == "supports":
            return self.prose(f"{_capital(str(value.get('capability') or ''))}: {value.get('why') or ''}")
        return "; ".join(f"{_capital(k.replace('_', ' '))}: {self.value(k, v)}"
                         for k, v in value.items() if not _says_nothing(v))

    def _deviation(self, value: Any) -> str:
        if not isinstance(value, dict):
            return self.value("", value)
        cause = str(value.get("cause") or "").replace("_", " ")
        about = self.names.get(str(value.get("session")))
        lead = f"{about}, {cause}" if about else _capital(cause)
        return f"{lead}: {self.prose(str(value.get('note') or ''))}"


# ── the plan store's items ───────────────────────────────────────────────────


def _past(kind: str, content: dict, today: dt.date) -> bool:
    """Whether an open item's own span has gone by: the week over, the phase ended, the fact's window or the athlete's
    own stretch of days ended before this week. The brief reads the same items as history
    (``traen.coach.items.brief``, part 10)."""
    monday = monday_of(today)
    if kind == "week":
        first = _monday(content)
        return first is not None and first < monday
    if kind == "phase":
        return (a_day(content.get("ends_on")) or dt.date.max) < today
    if kind == "fact" and isinstance(content.get("window"), dict):
        return (a_day(content["window"].get("ends_on")) or dt.date.max) < monday
    if kind == "schedule":
        return (a_day(content.get("ends_on")) or dt.date.max) < monday
    return False


def _monday(content: dict) -> dt.date | None:
    try:
        return week_monday(str(content.get("week")))
    except ValueError:
        return None


def _in_use(item: StoredItem, today: dt.date) -> bool:
    # A review or an assessment is never open: it stays what it says once written.
    counts = item.is_open or (item.kind in ("review", "assessment") and item.status == "written")
    return counts and item.kind not in RETIRED_KINDS and not _past(item.kind, item.content, today)


def _state(item: StoredItem, in_use: bool, today: dt.date) -> str | None:
    """The one word that tells the entry apart: a week's role, an event's priority or an ongoing goal's type, a fixed
    session's weekday, whether an entry of theirs is a limit, a preference or equipment, the phase that runs now, who
    said what the athlete did not, an episode's state, and why an entry no longer counts."""
    if item.status in PLAIN_STATUSES:
        if item.kind == "week":
            return _capital(str(item.content.get("role") or "")) or None
        if not in_use:
            return "Past" if item.kind not in RETIRED_KINDS else "Retired"
        if item.kind == "goal":
            priority = item.content.get("priority")
            return f"Priority {priority}" if priority else _capital(str(item.content.get("goal_type") or "")) or None
        if item.kind == "schedule" and (weekday := item.content.get("weekday")) in WEEKDAY_CODES:
            return f"Every {WEEKDAY_NAMES[WEEKDAY_INDEX[weekday]]}"
        if item.kind == "profile":
            return _capital(str(item.content.get("profile_type") or "")) or None
        if item.kind == "phase":
            return "Now" if (a_day(item.content.get("starts_on")) or dt.date.max) <= today else None
        if item.kind == "fact" and item.content.get("said_by") != "athlete":
            return WHO.get(str(item.content.get("said_by")))
        return None
    return _capital(item.status.replace("_", " "))


def _entry(item: StoredItem, words: _Words, stamp: dict | None, thresholds: Thresholds,
           since_start: Sequence[dict] = ()) -> MemoryEntry:
    content, shape = item.content, SHAPES.get(item.kind, Shape("title"))
    in_use = _in_use(item, words.today)
    used = {"status"}

    def take(name: str | None) -> Any:
        """A field with a place of its own on the entry; the rest are listed."""
        value = content.get(name) if name else None
        if _says_nothing(value):
            return None
        used.add(name)
        return value

    on, until = (a_day(content.get(name)) if name else None for name in (shape.on, shape.until))
    used |= {name for name, day in ((shape.on, on), (shape.until, until)) if day}
    title, body = take(shape.title), take(shape.body)
    if item.kind == "week":
        used |= {"week", "role"}
        on = _monday(content)
        until = on + dt.timedelta(days=6) if on else None
    if item.kind == "goal" and content.get("goal_type") == "event":
        used.add("goal_type")
    if item.kind == "schedule":  # what it states says its type; its weekday is its state
        used |= {"schedule_type", "weekday"}
    if item.kind == "profile" and in_use:  # its type is its state while it counts
        used.add("profile_type")
    if item.kind == "review" and not _ITEM_ID.fullmatch(str(content.get("about"))):
        used.add("about")
    judged = (stamp or {}).get("assessment") if item.kind == "assessment" else None
    if item.kind == "assessment":
        used.add("session")
        on = a_day((judged or {}).get("day"))
    fields = words.fields(content, used)
    if judged:
        fields |= _judged_on(judged)
    named = {i for field in fields.values() for i in field.items} | {item.id}
    mentions = [i for i in _ids(content) if i in words.handles and i not in named]
    if mentions:
        fields["mentions"] = MemoryField(label="Mentions", items=mentions)
    refs = [m for m in content.get("measures") or [] if isinstance(m, dict)]
    return MemoryEntry(
        id=item.id, kind=STATED_VALUE if item.kind == "fact" and says_only_a_value(content) else item.kind,
        title=_capital(words.prose(str(title))) if title else words.handles[item.id],
        body=words.prose(str(body)) if body else None,
        state=_state(item, in_use, words.today), in_use=in_use, on=on, until=until, fields=list(fields.values()),
        measures=measure_views(refs, stamp, thresholds, after_the_fact=bool(content.get("after_the_fact")),
                               since_start=since_start),
        activity=content.get("activity_key") or None,
        changed=MemoryTouch(on=athlete_day(item.ts), author=author_label(item.author),
                            reason=words.prose(item.reason or ""), version=item.revision) if item.ts else None,
    )


def _judged_on(judged: dict) -> dict[str, MemoryField]:
    """What an assessment was judged on, as its stamp kept it: the session's purpose and the facts of its key part."""
    facts = judged.get("key_part") or {}
    lines = [line for name in KeyPartFacts.model_fields if name != "evidence" and (said := facts.get(name))
             for line in ([said] if isinstance(said, str) else said)]
    said = {"purpose": ("Meant for", str(judged.get("purpose") or "")), "judged_on": ("Judged on", "\n".join(lines))}
    return {name: MemoryField(label=label, text=text) for name, (label, text) in said.items() if text}


def _texts(value: Any) -> Iterator[str]:
    """Every text inside a stored value. Never its JSON, where a line break ahead of an id is the letter ``n`` and
    hides it."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict | list):
        for inner in value.values() if isinstance(value, dict) else value:
            yield from _texts(inner)


def _ids(content: dict) -> list[str]:
    """The ids a content cites, in the order it cites them."""
    return list(dict.fromkeys(token for text in _texts(content) for token in ID_TOKEN.findall(text)))


def _listed(entries: list[MemoryEntry]) -> list[MemoryEntry]:
    """The entries as the screen lists them: a kind's in SHAPES' order; in it what still counts by its day (the
    kind's own direction, an undated one last), then the rest, the latest changed first."""
    kinds = {kind: n for n, kind in enumerate(
        [*SHAPES, STATED_VALUE, "second_opinion", "wake_up", "check_in", "conversation"])}

    def key(entry: MemoryEntry) -> tuple:
        shape = SHAPES.get(entry.kind, Shape(newest_first=entry.kind != "wake_up"))
        touched = entry.changed.on if entry.changed else entry.until
        day = entry.on or (touched if entry.kind == "note" else None)
        if not entry.in_use:
            day, newest = touched, True
        else:
            newest = shape.newest_first
        n = day.toordinal() if day else None
        return (kinds.get(entry.kind, len(kinds)), not entry.in_use, n is None, (-n if newest else n) if n else 0,
                entry.title)

    return sorted(entries, key=key)


# ── the check-ins, the follow-ups and the chat ───────────────────────────────


def _session_kind(label: str) -> str:
    """A kind of session as the athlete says it: ``run/long`` is "long run"."""
    sport, _, kind = label.partition("/")
    return f"{kind.replace('_', ' ')} {sport}" if kind else sport


def _asked(question: Question) -> str:
    """How a check-in is asked, for the athlete: "Every day", "On long run days"."""
    label = schedule.on_session_label(question)
    if label:
        return f"On {_session_kind(label)} days"
    return "Every day" if schedule.asked_on(question) == "daily" else "Once"


def _check_in(question: Question, answers: list[MemoryAnswer], words: _Words) -> MemoryEntry:
    status = check_in_status(question.active_from, question.active_to, today=words.today)
    fields = [MemoryField(label=label, text=text) for label, text in (
        ("Why", _capital(words.prose(question.why or ""))), ("Asked", _asked(question)),
        ("Answered with", ANSWERED_WITH.get(question.kind))) if text]
    return MemoryEntry(
        id=question.id, kind="check_in", title=words.prose(question.prompt), in_use=status != "ended",
        state={"ended": "Ended", "pending": "Not started"}.get(status),
        on=a_day(question.active_from), until=a_day(question.active_to), fields=fields, answers=answers,
    )


def _answers(s: Session, questions: list[Question]) -> dict[str, list[MemoryAnswer]]:
    """Each check-in's answers, the newest day first: a yes or no as a word, any other as it was given."""
    yes_no = {q.id for q in questions if q.kind == "bool"}
    out: dict[str, list[MemoryAnswer]] = {}
    for answer in s.execute(select(Answer).order_by(Answer.answer_date.desc(), Answer.id.desc())).scalars():
        day = a_day(answer.answer_date)
        if day:
            text = _capital(answer.value) if answer.question_id in yes_no else answer.value
            out.setdefault(answer.question_id, []).append(MemoryAnswer(on=day, text=text))
    return out


#: How a follow-up ended: the coach looked, dropped it, or a weekly review had settled it.
FOLLOWED_UP = {"sooner": "Followed up", "latest": "Followed up", "closed": "Closed",
               "reviewed": "Settled in the weekly review"}


def _sooner(row: CoachWakeUp, words: _Words) -> str | None:
    """What brings a follow-up forward, or None where it waits for its day alone."""
    if row.sooner == "session":
        return words.prose(f"After {row.sooner_ref}")
    if row.sooner == "next":
        return f"After the next {_session_kind(row.sooner_ref)} session"
    if row.sooner == "answer":
        level = row.sooner_level or ""
        bound = {">=": " or more", "<=": " or less"}.get(level[:2])
        said = f" {level[2:]}{bound}" if bound else f" {level}" if level else ""
        return words.prose(f"Once {row.sooner_ref} is answered{said}")
    return None


def _follow_up(row: CoachWakeUp, words: _Words) -> MemoryEntry:
    """A wake-up the coach set for itself: its note, the latest day it looks (once it has ended, the day it did), what
    brings it forward, and when the athlete hears of it."""
    ended = athlete_day(row.ended_at) if row.ended_at is not None else None
    hears = "Yes, your coach said it would look" if row.awaited else "If it changes your plan or asks you something"
    fields = [MemoryField(label=label, text=text) for label, text in (
        ("Sooner", _sooner(row, words)), ("You hear back", hears),
        ("Set", words.day(athlete_day(row.created_at))), ("Latest day", words.day(row.latest) if ended else None))
        if text]
    return MemoryEntry(
        id=row.id, kind="wake_up", title=_capital(words.prose(row.note)), in_use=ended is None,
        state=FOLLOWED_UP.get(row.ended), on=ended or row.latest, until=ended, fields=fields)


#: What a second opinion was about, and the words for what came of each point.
DECISION_WORDS = {"block": "A training block", "taper": "A taper", "return": "A return to training"}
DID_WORDS = {"changed": "Changed the plan", "partly": "Changed part of it", "kept": "Kept the plan"}
#: Who read it: said on every opinion, as a reading by a model is easily taken for more.
READ_BY = "An AI model that had not seen the conversation. It can be wrong."


def _opinion(row: SecondOpinion, words: _Words) -> MemoryEntry:
    """A second opinion, whole: its points first, each with what the coach did, then the reader's own view, what it
    checked and could not, and what the coach asked. Its row says how many points of each kind there were."""
    fields: list[MemoryField] = []

    def field(label: str, *lines: str | None) -> None:
        if text := "\n".join(words.prose(line) for line in lines if line):
            fields.append(MemoryField(label=label, text=text))

    report = Report.model_validate(row.report) if row.report is not None else None
    points = report.points if report else []
    answers = latest_answers(row)
    standing = [p for p in points if p.stands]
    for p in standing:
        did = answers.get(p.n)
        by = f", by {words.day(p.watch_by)}" if p.watch_by else ""
        field("Problem raised" if p.weight == "material" else "Weaker point" if p.short_of else "Another way", p.about)
        field("Rests on", p.read, p.dose, p.evidence)
        field("At stake", p.stake)
        field("Could change", p.smallest_change)
        field("Watch for", p.watch and f"{p.watch.rstrip('.')}{by}")
        field("Your coach", f"{DID_WORDS[did['did']]}: {did['why']}" if did else "No answer yet")
    for p in points:
        if not p.stands:
            field("Settled", p.about, _capital(p.withdrawn_because or ""))
    if report:
        view = report.own_view
        field("Its own view", view.stands, view.aim, view.load, view.key_sessions)
        field("Would ask", *view.unknown)
        field("Checked", *report.checked)
        field("Could not check", *report.not_verified)
        if points and not report.reasons_read:
            field("Not read", "Your coach's reasons")
    field("Asked by", author_label(row.caller))
    field("The draft", row.asked.get("draft"))
    field("The reasons", row.asked.get("reasons"))
    field("Passed on", row.asked.get("told"))
    field("Read by", READ_BY)
    counts = [(sum(p.weight == "material" for p in standing), "problem raised", "problems raised"),
              (sum(p.short_of is not None for p in standing), "weaker point", "weaker points"),
              (sum(p.weight == "choice" and not p.short_of for p in standing), "other way to do it", "")]
    found = ", ".join(f"{n} {one if n == 1 else more}" for n, one, more in counts if n)
    nothing = "All it raised was settled by your coach's reasons" if points else "No problem raised"
    body = {"queued": "Waiting to be read", "running": "Being read",
            "failed": "It could not be finished. Your coach goes on without it."}.get(
                row.status, found or nothing)
    unanswered = sum(p.n not in answers for p in standing)
    return MemoryEntry(
        id=row.id, kind="second_opinion", title=DECISION_WORDS[row.decision], body=body,
        state=f"{unanswered} not answered" if unanswered else None, in_use=row.ends_on >= words.today,
        on=row.starts_on, until=row.ends_on, fields=fields)


def _conversation(s: Session) -> tuple[str, dt.date] | None:
    """What the in-app coach carries of the chat so far, and the day it was written; None before the first
    summary."""
    thread = chat_store.thread_of(s)
    epoch = chat_store.current_epoch(s, thread) if thread is not None else None
    text = compaction.summary_text(epoch.summary) if epoch is not None else None
    return (text, athlete_day(epoch.started_at)) if text else None


# ── the changes ──────────────────────────────────────────────────────────────


def _change(rev: RevisionRow, words: _Words) -> MemoryChange:
    def shown(field: MemoryField | None) -> str | None:
        if field is None:
            return None
        return field.text if field.text is not None else ", ".join(words.handles.get(i, "") for i in field.items)

    fields: list[MemoryFieldChange] = []
    if rev.before is not None:
        before, after = words.fields(rev.before), words.fields(rev.content)
        for name, field in (after | before).items():
            # Compared as shown: a value that reads the same before and after is no change on screen.
            was, now = shown(before.get(name)), shown(after.get(name))
            if was != now:
                fields.append(MemoryFieldChange(field=field.label, before=was, after=now))
    return MemoryChange(
        on=athlete_day(rev.ts), author=author_label(rev.author), item_id=rev.item_id,
        label=words.handles[rev.item_id], reason=words.prose(rev.reason),
        created=rev.revision == 1, withdrawn=rev.item_status == "withdrawn", fields=fields,
    )


# ── the read ─────────────────────────────────────────────────────────────────


def build_memory(s: Session, *, as_of: dt.date, generated_at: dt.datetime) -> MemoryPayload:
    """Memory for the athlete the session is scoped to, on their day ``as_of``."""
    # The changes before the items: a write landing between the two reads adds an item, never a change of one the
    # read does not hold.
    changes, total = recent_revisions(s, (*ITEM_FORMATS, *RETIRED_KINDS), limit=CHANGES_CARRIED)
    items = every_item(s)
    questions = list(s.execute(select(Question).order_by(Question.created_at.desc(), Question.id)).scalars())
    opinions = list(s.scalars(select(SecondOpinion).order_by(SecondOpinion.created_at.desc(), SecondOpinion.id)))
    follow_ups = list(s.scalars(select(CoachWakeUp).order_by(CoachWakeUp.id)))
    conversation = _conversation(s)

    handles = {i.id: item_handle(i.kind, i.content) for i in items}
    for review in (i for i in items if i.kind == "review"):
        about = str(review.content.get("about"))
        handles[review.id] = f"Review of {handles.get(about) or week_name(about)}"
    handles |= {q.id: " ".join(q.prompt.split()) for q in questions}
    texts = _texts([*([i.content, i.reason] for i in items), *([c.before, c.reason] for c in changes),
                    *(q.why for q in questions), *([o.asked, o.report, o.answers] for o in opinions),
                    *([w.note, w.sooner_ref] for w in follow_ups), *(conversation or ())[:1]])
    sessions = cited_names(s, {i for i in cited_ids(texts) if i.startswith("s_")}, shown=())
    handles |= {i.id: f"Assessment of {sessions.get(str(i.content.get('session')), 'a removed session')}"
                for i in items if i.kind == "assessment"}
    words = _Words(as_of, handles, sessions)

    stamps = latest_stamps(s, [i.id for i in items if i.content.get("measures") or i.kind == "assessment"])
    thresholds = Thresholds(s, as_of)
    answers = _answers(s, questions)
    # An ongoing goal's every stamp: its measures say where they began too.
    begun = goal_stamps(s, [i.id for i in items if i.content.get("goal_type", "event") != "event"])
    entries = [_entry(i, words, stamps.get(i.id), thresholds, begun.get(i.id, ())) for i in items]
    entries += [_check_in(q, answers.get(q.id, []), words) for q in questions]
    entries += [_opinion(o, words) for o in opinions]
    entries += [_follow_up(w, words) for w in follow_ups]
    if conversation:
        text, day = conversation
        entries.append(MemoryEntry(id="conversation", kind="conversation", title="The chat so far",
                                   body=words.prose(text), on=day))
    return MemoryPayload(
        generated_at=generated_at, today=as_of, entries=_listed(entries),
        changes=[_change(c, words) for c in changes], changes_total=total,
        thresholds_note=THRESHOLDS_UNREADABLE if thresholds.unreadable else None,
    )
