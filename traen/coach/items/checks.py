"""The item write's checks: the refusals with their codes, and the warnings (P2-FORMATS-SPEC §3).

Each check reads one item (or two contents of it, before and after) and returns a :class:`Fault`, or
None; the write (``traen.coach.items.write``) runs them in a fixed order, names the item, adds the
repair and refuses the whole call on the first fault. Codes are stable: tests and the athlete's Claude
read them. What each code means is the specification's table; here, which check owns it:

- ``MEASURE_NOT_ON_LIST``, a missing ``rests_on`` (``EPISODE_NO_FACT``) and a retired kind
  (``FORMAT``, with what replaces it): :func:`raw_faults`, on the raw content BEFORE the format parses
  it (the format would answer each with a bare ``FORMAT``).
- ``VERDICT_NO_EVIDENCE``: :func:`assessment_fault` too, for a session nobody recorded or described.
- ``VERDICT_NO_EVIDENCE``, ``REQUIRED_TEXT``, ``TEXT_CAP``: :func:`required_texts`, from the formats'
  ``missing_texts`` and ``text_faults``. A verdict text that is missing or blank is
  ``VERDICT_NO_EVIDENCE`` (the more specific code wins over ``REQUIRED_TEXT``); a text over its cap is
  ``TEXT_CAP`` only when no required text is missing. The exact string "not stated" is a text like
  any other, so it passes every required text (science must 8).
- ``PHASE_WEEKS``: :func:`phase_bounds`. ``PHASE_OVERLAP``: :func:`phase_overlap`, over the state
  after the whole call.
- ``FORMAT`` beside the format's own: :func:`closing_order`, :func:`born_before_today` and
  :func:`reached_by_today`, rules a stored item must keep parsing without.
- ``UNKNOWN_ID``: :func:`refs_exist` (inside the athlete's scope: another athlete's id is unknown), and
  :func:`rule_episode` for an id that is no injury or illness.
- ``EPISODE_NO_FACT``: :func:`episode_fact`. A goal's fact (``VERDICT_NO_EVIDENCE``): :func:`goal_fact`.
- ``WRONG_KIND``: :func:`wrong_kind`, for a rule the athlete set for themselves, and a fact's window.
- ``SEALED``: :func:`sealed` and :func:`closing_dated`. ``VERDICT_REWRITTEN``: :func:`verdict_rewritten`.
  All run before the frozen guard (``traen.coach.items.frozen``), whose refusal is ``FROZEN_PAST``.

Warnings never refuse: ``RESTATES_THRESHOLD`` (:func:`restates_threshold`), ``INTERVAL_PATTERN``
(:func:`interval_patterns`, the session gate's own patterns), ``DUPLICATE_TEXT`` (:func:`duplicate_texts`),
``SCHEDULE_ELSEWHERE`` (:func:`schedule_in_a_profile`) and ``SETTER_NOT_STATED`` (:func:`setter_not_stated`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.clock_text import clock_seconds
from traen.db.coach_models import PlanRevision, PlanSession
from traen.db.plan_item_models import PlanItem
from traen.plan.dates import monday_of
from traen.plan.validation import interval_pattern
from traen.schemas.plan_items import (
    ITEM_ID_PATTERN,
    MEASURE_NAMES,
    NOT_STATED,
    PHASE_MAX_DAYS,
    RETIRED_KINDS,
    VERDICT_STATUSES,
    VERDICT_TEXTS,
    ItemFormat,
    clip,
    is_item_id,
    item_texts,
    measure_faults,
    missing_texts,
    text_faults,
    verdict_text,
)
from traen.schemas.plan_vocabulary import is_session_id, session_ids_in

Code = Literal[
    "FORMAT", "NO_BRIEF", "STALE_BRIEF", "STALE_ITEM", "UNKNOWN_ID", "MEASURE_NOT_ON_LIST", "PHASE_WEEKS",
    "PHASE_OVERLAP", "SEALED", "VERDICT_NO_EVIDENCE", "VERDICT_REWRITTEN", "EPISODE_NO_FACT",
    "REQUIRED_TEXT", "FROZEN_PAST", "TEXT_CAP", "UNDO_CHAIN", "WRONG_KIND", "BUSY",
]
WarningCode = Literal[
    "RESTATES_THRESHOLD", "INTERVAL_PATTERN", "DUPLICATE_TEXT", "SCHEDULE_ELSEWHERE", "SETTER_NOT_STATED"]

#: An item id standing as its own token in a text (as ``plan_vocabulary``'s session id token).
_ITEM_ID_TOKEN = re.compile(rf"(?<!\w){ITEM_ID_PATTERN.strip('^$')}(?!\w)")


class Fault(BaseModel):
    """One refusal: its code and what is wrong, in words. The write names the item and the repair."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: Code
    message: str


class ItemWarning(BaseModel):
    """One warning: the item stays written. ``path`` is the text's dotted path."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: WarningCode
    index: int | None = None
    id: str | None = None
    path: str
    message: str


# ── before the format: on the raw content ────────────────────────────────────


#: At most this many off-list measures are named in one refusal.
MEASURE_FAULTS_SHOWN = 5


def raw_faults(raw: dict) -> Fault | None:
    """``FORMAT`` for a kind on ``RETIRED_KINDS``, naming what replaces it; ``MEASURE_NOT_ON_LIST``
    for a measure off the closed list (an excluded name says so, a test protocol with no review rule
    names the threshold instead); ``EPISODE_NO_FACT`` for an episode with no ``rests_on``. Read on
    the raw content, before ``parse_item``."""
    retired = RETIRED_KINDS.get(raw.get("kind")) if isinstance(raw.get("kind"), str) else None
    if retired is not None:
        return Fault(code="FORMAT", message=retired)
    found = measure_faults(raw)
    if found:
        # The list itself is named once, by the refusal's repair.
        listed = f": {', '.join(MEASURE_NAMES)}"
        lines = [f"measures[{fault.index}]: {fault.message.removesuffix(listed)}" for fault in found]
        shown = lines[:MEASURE_FAULTS_SHOWN] + (
            [f"{len(lines) - MEASURE_FAULTS_SHOWN} more"] if len(lines) > MEASURE_FAULTS_SHOWN else [])
        return Fault(code="MEASURE_NOT_ON_LIST", message="; ".join(shown))
    if raw.get("kind") == "episode" and raw.get("rests_on") in (None, ""):
        return Fault(code="EPISODE_NO_FACT", message="an episode rests on a fact: rests_on names it")
    return None


# ── one item, as parsed ──────────────────────────────────────────────────────


def required_texts(item: ItemFormat) -> Fault | None:
    """The texts the item must state, and every text's cap. The text a verdict or a done ongoing goal rests on
    (``verdict_text``) left out or blank is ``VERDICT_NO_EVIDENCE``; any other required text left out or blank
    (a restriction's own texts, an answered ask's answer, a required text sent empty) is ``REQUIRED_TEXT``; a
    text over its cap is ``TEXT_CAP``."""
    faults = text_faults(item)
    blank = [fault.path for fault in faults if fault.fault == "empty"]
    missing = missing_texts(item)
    verdict = verdict_text(item)
    if verdict is not None and (verdict in missing or verdict in blank):
        return Fault(code="VERDICT_NO_EVIDENCE", message=(
            f"a {item.kind} that is {item.status} states its {verdict}"))
    lacking = list(dict.fromkeys([*missing, *blank]))
    if lacking:
        whose = " (a restriction states what it protects and what a missing report means)" if (
            item.kind == "rule" and item.rule_class == "restriction"
            and any(name in ("protects", "missing_report") for name in lacking)) else ""
        return Fault(code="REQUIRED_TEXT", message=f"{', '.join(lacking)} left out or empty{whose}")
    over = [fault for fault in faults if fault.fault == "over_cap"]
    if over:
        return Fault(code="TEXT_CAP", message="; ".join(
            f"{fault.path} is {fault.length} characters, over its cap of {fault.cap}" for fault in over))
    return None


def phase_bounds(item: ItemFormat) -> Fault | None:
    """A phase is whole weeks: ``starts_on`` a Monday, ``ends_on`` a Sunday, not before it, and at
    most ``PHASE_MAX_DAYS`` days. The message names the nearest Monday and Sunday."""
    if item.kind != "phase":
        return None
    starts_on, ends_on = item.starts_on, item.ends_on
    problems: list[str] = []
    if starts_on.weekday() != 0:
        before = monday_of(starts_on)
        problems.append(f"starts_on {starts_on} is not a Monday (nearest: {before} or {before + timedelta(days=7)})")
    if ends_on.weekday() != 6:
        before = monday_of(ends_on) - timedelta(days=1)
        problems.append(f"ends_on {ends_on} is not a Sunday (nearest: {before} or {before + timedelta(days=7)})")
    if ends_on < starts_on:
        problems.append(f"ends_on {ends_on} is before starts_on {starts_on}")
    elif (days := (ends_on - starts_on).days + 1) > PHASE_MAX_DAYS:
        problems.append(f"it spans {days} days, over the {PHASE_MAX_DAYS} a phase may")
    return Fault(code="PHASE_WEEKS", message="; ".join(problems)) if problems else None


def closing_order(item: ItemFormat) -> Fault | None:
    """An episode's dated ``closed_on``, the last day with symptoms, is never before its dated
    ``onset`` (``FORMAT``). Here, not in the format, so an episode stored before this check still
    parses and is read (how a reader counts its days: ``items_read.illness_spans``)."""
    if item.kind != "episode":
        return None
    onset, closed_on = item.onset, item.closed_on
    if isinstance(onset, date) and isinstance(closed_on, date) and closed_on < onset:
        return Fault(code="FORMAT", message=(
            f"closed_on {closed_on.isoformat()} is before onset {onset.isoformat()}: closed_on is the last day "
            "with symptoms, never before onset"))
    return None


#: Every field of a format (or a model nested in one) that names another item or a session, or holds
#: models that do: :func:`refs_exist` walks these by name.
REF_FIELDS = (
    "about", "episode", "phase", "superseded_by", "rests_on", "hypotheses", "facts", "changed", "session",
    "goal", "deviations", "lessons", "measures",
)


def _refs(model: BaseModel, fields: tuple[str, ...]) -> Iterator[str]:
    for name in type(model).model_fields:
        value = getattr(model, name)
        values = value if isinstance(value, list) else [value]
        for entry in values:
            if isinstance(entry, BaseModel):
                yield from _refs(entry, fields)
            elif name in fields and isinstance(entry, str):
                yield entry


def ref_ids(item: ItemFormat, fields: tuple[str, ...]) -> tuple[list[str], list[str]]:
    """The item ids and session ids ``item`` names in ``fields``, each once, in order."""
    refs = list(dict.fromkeys(_refs(item, fields)))
    return [ref for ref in refs if is_item_id(ref)], [ref for ref in refs if is_session_id(ref)]


def known_sessions(session: Session, ids: Iterable[str]) -> set[str]:
    """The ids among ``ids`` that name a session of this athlete: live, or with a revision (a removed
    session lives only there)."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        return set()
    known = set(session.execute(select(PlanSession.id).where(PlanSession.id.in_(ids))).scalars())
    known |= set(session.execute(select(PlanRevision.entity_id).where(
        PlanRevision.entity_kind == "session", PlanRevision.entity_id.in_(ids))).scalars())
    return known


class ReasonRefs(BaseModel):
    """The ids a write's reason names, resolved against this athlete's plan (:func:`reason_refs`)."""

    model_config = ConfigDict(frozen=True)

    #: Every id it names, as ``reason_links`` stores them: ``{"kind": "session" | "item", "id": …}`` in
    #: order of first appearance; None when it names none.
    links: list[dict] | None = None
    #: The ids shaped like a session's, and like an item's, that name none of this athlete's, in order.
    unknown_sessions: list[str] = []
    unknown_items: list[str] = []


def reason_refs(session: Session, reason: str, *, creating: Iterable[str] = ()) -> ReasonRefs:
    """The session and plan-item ids ``reason`` names (``plan_vocabulary.session_ids_in``,
    :func:`item_ids_in`), each resolved: a session id must name a session of this athlete, live or with
    a revision (a removed session lives only there), or be among ``creating`` (an id the same write
    gives a session); an item id must name an item of this athlete. Inside the athlete's scope, so
    row-level security keeps another athlete's ids unknown. Ids only ever become known (a revision and
    an item are never deleted), so one resolution ahead of a write's transaction holds at commit.

    The one resolution both trails' writes make; each refuses an unknown id in its own words
    (``traen.coach.write.txn.reason_links``, ``traen.coach.items.write.reason_links``)."""
    sessions, items = session_ids_in(reason), item_ids_in(reason)
    if not sessions and not items:
        return ReasonRefs()
    known = known_sessions(session, sessions) | (set(creating) & set(sessions))
    known_ids = known_items(session, items)
    # By where each id stands as a word: ``reason.find`` would also find it inside a longer word.
    named = sorted([*sessions, *items], key=lambda token: re.search(rf"(?<!\w){token}(?!\w)", reason).start())
    return ReasonRefs(
        links=[{"kind": "item" if token in items else "session", "id": token} for token in named],
        unknown_sessions=[token for token in sessions if token not in known],
        unknown_items=[token for token in items if token not in known_ids],
    )


def item_ids_in(text: str | None) -> list[str]:
    """The whole words of ``text`` shaped like an item id, in order of first appearance, each once:
    what a reason's links are read from, an item write's and a session write's alike."""
    return list(dict.fromkeys(_ITEM_ID_TOKEN.findall(text or "")))


def known_items(session: Session, ids: Iterable[str]) -> dict[str, str]:
    """``{id: kind}`` for the ids among ``ids`` that name an item of this athlete."""
    ids = list(dict.fromkeys(ids))
    if not ids:
        return {}
    return dict(session.execute(select(PlanItem.id, PlanItem.kind).where(PlanItem.id.in_(ids))).all())


def refs_exist(session: Session, item: ItemFormat) -> list[str]:
    """The ids ``item`` names (an item in ``about``, ``episode``, ``phase``, ``superseded_by``,
    ``rests_on``, ``hypotheses``, ``facts``, a lesson's ``changed``; a session in a deviation or a
    measure's ``session``; a measure's ``goal``) that name nothing of this athlete: ``UNKNOWN_ID``.
    Row-level security keeps another athlete's ids unknown."""
    items, sessions = ref_ids(item, REF_FIELDS)
    have_items = known_items(session, items)
    have_sessions = known_sessions(session, sessions)
    return [ref for ref in items if ref not in have_items] + [ref for ref in sessions if ref not in have_sessions]


def born_before_today(item: ItemFormat, *, today: date) -> Fault | None:
    """A fact that declares ``born_on`` declares a day before the athlete's ``today``
    (``FORMAT``); the format holds it after 1900-01-01. Here, not in the format, so a stored
    fact never reads differently as the clock moves."""
    declared = getattr(item, "declares", None)
    if declared is not None and declared.name == "born_on" and not declared.value < today:
        return Fault(code="FORMAT", message=f"declares born_on {declared.value.isoformat()}: a day of birth "
                                            "lies before today")
    return None


def reached_by_today(item: ItemFormat, *, today: date) -> Fault | None:
    """An ongoing goal is done on a day that has come (``FORMAT``). Here, not in the format, as
    :func:`born_before_today`."""
    if item.kind == "goal" and item.ongoing and item.status == "done" and item.on > today:
        return Fault(code="FORMAT", message=(
            f"on {item.on.isoformat()} has not come: it is the day the goal was reached or last held"))
    return None


def episode_fact(session: Session, item: ItemFormat) -> Fault | None:
    """An episode's ``rests_on`` names a fact (``EPISODE_NO_FACT``); an unknown id is
    :func:`refs_exist`'s."""
    if item.kind != "episode":
        return None
    kind = known_items(session, [item.rests_on]).get(item.rests_on)
    if kind is not None and kind != "fact":
        return Fault(code="EPISODE_NO_FACT", message=f"rests_on {item.rests_on} is a {kind}, not a fact")
    return None


def rule_episode(session: Session, item: ItemFormat, before: dict | None) -> Fault | None:
    """The ``episode`` of a rule in force names an injury or an illness that was not withdrawn (``UNKNOWN_ID``): it is
    what sets the rule, so any other id would take a limit of the athlete's own past :func:`wrong_kind`. Only where this
    write names it; an id that names nothing is :func:`refs_exist`'s."""
    if item.kind != "rule" or item.status != "in_force" or item.episode is None:
        return None
    if before is not None and before.get("episode") == item.episode:
        return None
    row = session.execute(select(PlanItem.kind, PlanItem.status).where(PlanItem.id == item.episode)).first()
    if row is None or (row.kind == "episode" and row.status != "withdrawn"):
        return None
    return Fault(code="UNKNOWN_ID", message=f"episode {item.episode} " + (
        "was withdrawn" if row.kind == "episode" else f"is of kind {row.kind}, not an injury or an illness"))


def goal_fact(session: Session, item: ItemFormat) -> Fault | None:
    """A goal's ``rests_on`` names a fact, and a skill is done only on a fact the athlete said
    (``VERDICT_NO_EVIDENCE``): no recording shows a skill, and what one session went like is not yet a skill
    (E-S324). An unknown id is :func:`refs_exist`'s."""
    if item.kind != "goal":
        return None
    needs_word = item.goal_type == "skill" and item.status == "done"
    if item.rests_on is None:
        return None if not needs_word else Fault(code="VERDICT_NO_EVIDENCE", message=(
            "a skill is done when the athlete says so: rests_on names the fact with their words"))
    row = session.execute(
        select(PlanItem.kind, PlanItem.status, PlanItem.content).where(PlanItem.id == item.rests_on)).first()
    if row is None:
        return None
    if row.kind != "fact":
        return Fault(code="VERDICT_NO_EVIDENCE", message=f"rests_on {item.rests_on} is a {row.kind}, not a fact")
    if needs_word and row.status != "standing":
        return Fault(code="VERDICT_NO_EVIDENCE", message=f"rests_on {item.rests_on} is a fact that is {row.status}")
    if needs_word and row.content.get("said_by") != "athlete":
        return Fault(code="VERDICT_NO_EVIDENCE", message=(
            f"rests_on {item.rests_on} is not the athlete's own word (said_by); a skill is done when they say so"))
    return None


def assessment_fault(item: ItemFormat, stamp: dict | None) -> Fault | None:
    """What a written assessment may not say, read off its own ``stamp`` (``traen.analytics.plan_measures.stamp``,
    computed in the write that lands it, so the facts judged and the facts stored are one read):

    - a session that is not done has nothing to judge (``FORMAT``): one missed is missed, never "not achieved";
    - a session with no recording and no word on how it went (``evidence`` ``none``: a tick, or a rating alone)
      takes ``cannot_tell`` only (``VERDICT_NO_EVIDENCE``, E-S314): missing data is no failure and no success."""
    if item.kind != "assessment" or item.status != "written":
        return None
    judged = (stamp or {}).get("assessment") or {}
    facts = judged.get("key_part")
    if facts is None:
        status = judged.get("status")
        return Fault(code="FORMAT", message=(
            f"session {item.session} is {status}; an assessment judges a session that was done" if status
            else f"session {item.session} is no longer in the plan"))
    if facts["evidence"] == "none" and item.outcome != "cannot_tell":
        return Fault(code="VERDICT_NO_EVIDENCE", message=(
            f"session {item.session} has no recording and no word from the athlete on how it went, so its outcome "
            "is cannot_tell"))
    return None


# ── what is the athlete's own, which has kinds of its own ────────────────────

#: A length of training as a text writes it: "90 min", "1.5 hours", "1:30 h", "a 45-minute …", "half an hour".
_LENGTH = (r"(?:\d+(?:[.,]\d+)?\s*-?\s*(?:min(?:ute)?s?|hrs?|hours?|h)\b|\b\d{1,2}:\d{2}\s*h\b"
           r"|\b(?:half(?:\s+an)?|an?|one|two|three|four)\s+(?:and\s+a\s+half\s+)?hours?\b)")
#: A length that is the gap between two sessions and says nothing of a day: "within 48 hours of", "24 h after". Before
#: or after work is the time a day has.
_GAP = re.compile(rf"\bwithin\s+{_LENGTH}\s+of\b"
                  rf"|{_LENGTH}['’]?\s+(?:of\s+)?(?:rest|recovery|between|apart|from|since|clear"
                  r"|(?:after|before)(?!\s+(?:work|school)))\b", re.IGNORECASE)
#: An amount taken in every hour, which is no length: "60 g of carbohydrate an hour".
_RATE = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:g|mg|kg|ml|cl|dl|l|kcal|kJ|km|grams?|lit(?:er|re)s?|gels?|bottles?)\b"
                   r"(?:\s+(?:of\s+)?[\w-]+){0,3}?\s+an?\s+hour\b", re.IGNORECASE)
_HAS_LENGTH = re.compile(_LENGTH, re.IGNORECASE)
#: A day of the week. Its short form counts with a capital only: "sat" and "sun" are words of their own.
_NAMES_WEEKDAY = re.compile(r"\b(?i:(?:mon|tues|wednes|thurs|fri|satur|sun)days?|week(?:day|end|night)s?"
                            r"|work(?:ing)?\s?days?)\b|\b(?:Mon|Tues?|Wed|Thu(?:rs?)?|Fri|Sat|Sun)\b")
_PER_DAY = re.compile(r"\b(?:(?:a|any|each|every|one|per)\s+(?:single\s+)?day|daily)\b|/\s*day\b", re.IGNORECASE)
_AT_MOST = re.compile(r"\b(?:at\s+most|more\s+than|longer\s+than|max(?:imum)?|up\s+to|over|above|beyond"
                      r"|exceed(?:s|ing)?|cap(?:s|ped)?|limit(?:s|ed)?)\b|[≤<]", re.IGNORECASE)
#: A test keeps its own day and its own minutes, whatever the athlete's week holds.
_ON_A_TEST = re.compile(r"\b(?:re-?)?tests?\b|\bprotocols?\b", re.IGNORECASE)
_NAMES_SPORT = re.compile(r"\b(?:runs?|running|rid(?:es?|ing)|bik(?:es?|ing)|cycling|swims?|swimming|strength|lifting"
                          r"|gym)\b", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.;!?])\s+|\n+")


def _time_of_a_day(text: str) -> str | None:
    """The first sentence of ``text`` that says how much of a day the athlete has: a weekday with a length of training
    ("Tue and Thu 50 min", "an hour on weekdays"), or the most a day holds ("at most 80 minutes a day"), but for one
    sport's, which is a limit on that sport. None for a gap between two sessions, an amount an hour, a test, a weekday
    with no length and a length with no day."""
    for sentence in _SENTENCE_END.split(text):
        said = _RATE.sub(" ", _GAP.sub(" ", sentence))
        if _ON_A_TEST.search(said) or not _HAS_LENGTH.search(said):
            continue
        if _NAMES_WEEKDAY.search(said) or (
                _PER_DAY.search(said) and _AT_MOST.search(said) and not _NAMES_SPORT.search(said)):
            return " ".join(sentence.split())
    return None


def wrong_kind(item: ItemFormat, before: dict | None) -> Fault | None:
    """``WRONG_KIND``: what the item says belongs to another kind, which the fault names.

    - A rule in force that the athlete set for themselves (``RuleFormat.athletes_own``): they can read and change it
      only on the kinds their Profile shows. The fault names the way by an episode first, for a limit kept because
      something hurts: the episode has the day it is looked at again, and an entry of their own has none (E-S23). Only
      where this write makes it so: a rule stored before those kinds were may be reviewed, or lifted, as it stands. One
      whose setter nobody stated is written and warned (:func:`setter_not_stated`): a refusal would keep a protection
      out, or have the setter guessed.
    - A new fact's ``window``, whose sports were closed there before the athlete's week had a kind of its own. A stored
      one still closes them (``items_read.OwnItems``) and is never changed (the frozen guard)."""
    if item.kind == "fact" and before is None and item.window is not None:
        return Fault(code="WRONG_KIND", message=(
            "a fact holds the athlete's words, and no window: a stretch of days is a schedule item (dates: a trip, a "
            "closure), which a planned day is read against"))
    if item.kind != "rule" or item.status != "in_force" or not item.athletes_own:
        return None
    if before is not None and all(before.get(name) == getattr(item, name) for name in _A_RULE_STANDS_BY):
        return None
    return Fault(code="WRONG_KIND", message=(
        "set_by athlete and no episode: if something hurts or they are ill, write the fact, then the episode, then "
        "this rule with its id in episode; if not, it is theirs, a profile item (limit, preference, equipment), or a "
        "schedule item (time, fixed, dates) for what they can do when"))


#: What says that a stored rule stands as it did: its state, its words, and who or what sets it.
_A_RULE_STANDS_BY = ("status", "title", "limit", "set_by", "episode")


def setter_not_stated(item: ItemFormat, before: dict | None) -> list[ItemWarning]:
    """``SETTER_NOT_STATED``, a warning: a rule in force that no episode explains and nobody is named to have set. What
    is not known is no one's in particular, never read as the athlete's own (E-S26, E-S344). Only where this write makes
    it so."""
    if item.kind != "rule" or item.status != "in_force" or item.set_by != NOT_STATED or item.episode is not None:
        return []
    if before is not None and all(before.get(name) == getattr(item, name) for name in ("status", "set_by", "episode")):
        return []
    return [ItemWarning(code="SETTER_NOT_STATED", path="set_by", message=(
        "who set it is not stated: ask, and keep the limit until you know"))]


def schedule_in_a_profile(item: ItemFormat, before: dict | None) -> list[ItemWarning]:
    """``SCHEDULE_ELSEWHERE``, a warning: a ``limit`` or a ``preference`` of the athlete's whose name or note says how
    much of a day they have (:func:`_time_of_a_day`), which no planned day is read against there. Never a refusal: "the
    long ride on Saturdays, three hours or more" is how they want it done. Only where this write states it."""
    if item.kind != "profile" or item.status != "standing" or item.profile_type == "equipment":
        return []
    if before is not None and all(before.get(name) == getattr(item, name) for name in ("status", "title", "note")):
        return []
    for path in ("title", "note"):
        said = _time_of_a_day(getattr(item, path) or "")
        if said is not None:
            return [ItemWarning(code="SCHEDULE_ELSEWHERE", path=path, message=(
                f"{path} may say what the athlete can do when ({clip(said)!r}); a planned day is read against a "
                "schedule item, not against this"))]
    return []


# ── two contents of one item: before and after ──────────────────────────────

#: A fact's words and who said them when; a hypothesis's claim; the session an assessment judges. Sealed from
#: creation.
SEALED_FIELDS: Mapping[str, tuple[str, ...]] = {
    "fact": ("quote", "said_on", "said_by", "relayed"),
    "hypothesis": ("claim",),
    "assessment": ("session",),
}


def sealed(before: dict, after: dict, *, kind: str) -> Fault | None:
    """``SEALED`` when a sealed field changed. The repair is a new item: a new fact with
    ``superseded_by`` on the old one, a new hypothesis that links the old, an assessment of the other session."""
    changed = [name for name in SEALED_FIELDS.get(kind, ()) if before.get(name) != after.get(name)]
    if changed:
        return Fault(code="SEALED", message=f"a {kind}'s {', '.join(changed)} is sealed from its creation")
    return None


def closing_dated(before: dict, after: dict, *, kind: str) -> Fault | None:
    """``FORMAT`` when an episode's stated closing day is replaced by "not stated", which fills a
    silence only. ``SEALED`` when an episode's undated closing (``closed_on`` "not stated") gets a day or is
    taken out: a day learned later makes a new fact (E-S106). Not :func:`sealed`'s, whose fields are
    sealed from creation: this one is sealed once written, so the undo of the write that wrote it
    may still put back what stood before, and does not run this check."""
    if kind == "episode" and after.get("closed_on") == NOT_STATED and before.get("closed_on") not in (
            None, NOT_STATED):
        return Fault(code="FORMAT", message='closed_on states a day, which "not stated" never replaces')
    if kind == "episode" and before.get("closed_on") == NOT_STATED and after.get("closed_on") != NOT_STATED:
        return Fault(code="SEALED", message=(
            "an episode's undated closing is sealed; a day learned later makes a new fact"))
    return None


def verdict_rewritten(before: dict, after: dict, *, kind: str) -> Fault | None:
    """``VERDICT_REWRITTEN`` when a concluded hypothesis has its status or outcome changed. (An undo of
    the write that closed it may reopen it: the undo's own exemption.)"""
    if before.get("status") not in VERDICT_STATUSES.get(kind, ()):  # open or withdrawn: no verdict
        return None
    changed = [name for name in ("status", VERDICT_TEXTS[kind]) if before.get(name) != after.get(name)]
    if changed:
        return Fault(code="VERDICT_REWRITTEN", message=(
            f"this {kind} is {before.get('status')}; its {' and '.join(changed)} stay as decided"))
    return None


# ── over the state after the call ────────────────────────────────────────────


class PhaseSpan(BaseModel):
    """A phase with status ``set``, as the state after the call holds it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    starts_on: date
    ends_on: date


def phase_overlap(phase: PhaseSpan, others: Iterable[PhaseSpan]) -> Fault | None:
    """``PHASE_OVERLAP`` when ``phase`` shares a day with another set phase."""
    for other in sorted(others, key=lambda p: (p.starts_on, p.id)):
        if other.id != phase.id and other.starts_on <= phase.ends_on and phase.starts_on <= other.ends_on:
            return Fault(code="PHASE_OVERLAP", message=(
                f"it overlaps phase {other.id} ({other.starts_on} to {other.ends_on})"))
    return None


# ── warnings ─────────────────────────────────────────────────────────────────


class AnchorShown(BaseModel):
    """A selected threshold as it is displayed (``display_value``, ``display_unit``)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    anchor: str
    display_value: str
    display_unit: str


_CLOCK = r"([0-9]{1,2}:[0-9]{2})"  # ASCII digits only, as `clock_seconds` reads them
_NUMBER = r"(\d+(?:\.\d+)?)"
#: How a number in each display unit is written in a text.
_UNIT_PATTERNS: Mapping[str, str] = {
    "W": rf"(?<![\d.]){_NUMBER}\s*(?:W|watts?)\b",
    "bpm": rf"(?<![\d.]){_NUMBER}\s*bpm\b",
    "min/km": rf"(?<![\d:]){_CLOCK}\s*(?:min\s*)?/\s*km\b",
    "min/100m": rf"(?<![\d:]){_CLOCK}\s*(?:min\s*)?/\s*100\s*m\b",
}


def _number(text: str) -> float | None:
    if ":" in text:
        return clock_seconds(text)
    try:
        return float(text)
    except ValueError:
        return None


#: A text's number "restates" a threshold within this share of its display value. A text-match
#: tolerance (J), not the smallest worthwhile change (E-S29): it catches a threshold copied into
#: prose, where the stored value moves on and the text does not.
RESTATES_TOLERANCE = 0.01


def restates_threshold(item: ItemFormat, anchors: Iterable[AnchorShown]) -> list[ItemWarning]:
    """``RESTATES_THRESHOLD``: a text holds a number within ±1 % of a selected anchor's display
    value, written in that anchor's unit."""
    out: list[ItemWarning] = []
    anchors = list(anchors)
    for path, text in item_texts(item):
        for anchor in anchors:
            target = _number(anchor.display_value)
            pattern = _UNIT_PATTERNS.get(
                anchor.display_unit, rf"(?<![\d.]){_NUMBER}\s*{re.escape(anchor.display_unit)}(?!\w)")
            if not target:
                continue
            for match in re.finditer(pattern, text, re.IGNORECASE):
                value = _number(match.group(1))
                if value is not None and abs(value - target) <= RESTATES_TOLERANCE * target:
                    out.append(ItemWarning(code="RESTATES_THRESHOLD", path=path, message=(
                        f"{path} restates {anchor.anchor} ({anchor.display_value} {anchor.display_unit}); name "
                        "the measure (threshold) so the brief prints it then and now")))
                    break
    return out


def interval_patterns(item: ItemFormat) -> list[ItemWarning]:
    """``INTERVAL_PATTERN``: a text matches the session gate's set or rest pattern
    (``traen.plan.validation.interval_pattern``); a set belongs in a session's structure."""
    out: list[ItemWarning] = []
    for path, text in item_texts(item):
        found = interval_pattern(text)
        if found is not None:
            what = "a set (NxM)" if found == "set" else "a prescribed rest"
            out.append(ItemWarning(code="INTERVAL_PATTERN", path=path, message=(
                f"{path} reads as {what}; a session's sets and rests go in its structure (put_sessions)")))
    return out


def duplicate_texts(item: ItemFormat, others: Mapping[str, str]) -> list[ItemWarning]:
    """``DUPLICATE_TEXT``: a text equal to a text of another open item (``others``: text to that
    item's id). The exact "not stated" is left out, being meant to repeat, and so is the name of an entry in the
    athlete's week: a club that meets twice a week is two entries."""
    out: list[ItemWarning] = []
    for path, text in item_texts(item):
        if item.kind == "schedule" and path == "title":
            continue
        other = others.get(text.strip())
        if other is not None and other != item.id and text.strip() != NOT_STATED:
            out.append(ItemWarning(code="DUPLICATE_TEXT", path=path, message=f"{path} repeats a text of {other}"))
    return out
