"""The coach's tools: their definitions as an epoch freezes them, how each call runs, and the label the athlete sees.

Four kinds, in this fixed order in every epoch's list:

- **traen's published tools** (``ALL_TOOLS``), built by ``traen.app.mcp.toolspec.build_specs`` with
  ``caller="coach"``: the same handler ``/mcp`` runs (argument validation, the athlete's scope, every gate, the
  call record), so the coach's plan writes are labelled ``coach``;
- **the chat's own**: ``search_conversation`` and ``read_conversation``, over this thread; ``wake_ups``, when the
  coach is woken to look again (``traen.coach.wake_ups``); ``close_look``, which ends a look (``traen.chat.looks``);
- **read_training_evidence**: one theme of the plugin's evidence skill (``traen.chat.prompt``); and
  **run_subagent**: a fresh model that reads and reports (``traen.chat.subagent``);
- **PubMed** (``traen.chat.pubmed``): a search and a paper.

A call names its tool; a tool the epoch lists but this release no longer has answers an error, and the coach
goes on. Every call is recorded in ``tool_calls`` (caller ``coach``): traen's tools by their handler, the
others here, by name and outcome only.
"""

from __future__ import annotations

import datetime as dt
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, Literal

import anyio
import structlog
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import func, select

from traen.app.mcp.calls import INVALID_ARGUMENTS, CallClient, record_call
from traen.app.mcp.toolspec import ToolSpec, build_specs, schema_of, served_json, tool_error_text
from traen.app.tools.interactions import looks_off
from traen.chat import prompt, pubmed, store
from traen.coach import wake_ups
from traen.db.coach_chat_models import TURN_START_KINDS, CoachMessage
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.refusal import CodedRefused, Refused
from traen.schemas.storable import CANNOT_BE_STORED, all_storable
from traen.timezone import athlete_zone

logger = structlog.get_logger(__name__)

COACH_CALLER = "coach"

#: What the athlete sees while a call runs and after it, by tool. Any other name reads as its words.
LABELS = {
    "plan_brief": "Reading the plan",
    "athlete_overview": "Reading your overview",
    "sync_status": "Checking the Garmin sync",
    "sync_now": "Syncing from Garmin",
    "recent_activities": "Looking at recent activities",
    "activity_detail": "Reading an activity",
    "week_review": "Reviewing the week",
    "training_load": "Reading training load",
    "wellness": "Reading sleep and recovery",
    "training_forecast": "Forecasting training load",
    "thresholds": "Reading thresholds",
    "test_review": "Reviewing a test",
    "declare_threshold": "Recording a threshold",
    "record_estimate": "Recording an estimate",
    "session_context": "Reading a session",
    "session_structure": "Reading a session",
    "session_stats": "Reading a session",
    "query_training_data": "Querying your training data",
    "plan_items": "Reading the plan",
    "put_plan_items": "Updating the plan",
    "plan_week": "Reading the plan",
    "plan_session": "Reading a session",
    "plan_audit": "Checking the plan",
    "ask_second_opinion": "Asking for a second opinion",
    "second_opinion": "Reading the second opinion",
    "put_sessions": "Updating the plan",
    "plan_history": "Reading the plan's history",
    "plan_revert": "Undoing a plan change",
    "read_authoring_contract": "Reading the plan format",
    "log_activity": "Logging an activity",
    "record_session_report": "Recording a session report",
    "list_interactions": "Reading your check-ins",
    "create_check_in": "Adding a check-in",
    "update_check_in": "Updating a check-in",
    "answer_check_in": "Answering a check-in",
    "search_conversation": "Searching our conversation",
    "read_conversation": "Reading earlier messages",
    "read_training_evidence": "Reading training evidence",
    "run_subagent": "Research",
    "wake_ups": "Updating follow-ups",
    "close_look": "Finishing the look",
    "pubmed_search": "Searching PubMed",
    "pubmed_read": "Reading a paper",
    # Tools of earlier releases: the conversation holds their calls, which the screen still names.
    "pubmed_search_articles": "Searching PubMed",
    "pubmed_get_article_metadata": "Reading a paper's details",
    "pubmed_find_related_articles": "Finding related papers",
    "pubmed_lookup_article_by_citation": "Looking up a paper",
    "pubmed_convert_article_ids": "Looking up a paper",
    "pubmed_get_full_text_article": "Reading a paper",
    "pubmed_get_copyright_status": "Checking a paper's licence",
}


def label(name: str) -> str:
    return LABELS.get(name) or name.replace("_", " ").capitalize()


class SearchConversation(BaseModel):
    """search_conversation's input."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500, description="Words to find; each must appear.")
    who: Literal["athlete", "coach", "any"] = Field("any", description="Whose messages to search.")
    since: dt.date | None = Field(None, description="Only messages on or after this day (ISO date).")
    until: dt.date | None = Field(None, description="Only messages on or before this day (ISO date).")
    limit: int = Field(10, ge=1, le=30, description="How many hits to return, best first.")


class ReadConversation(BaseModel):
    """read_conversation's input: one message and its neighbours, or one day."""

    model_config = ConfigDict(extra="forbid")

    message: int | None = Field(None, ge=1, description="A message number, as search_conversation returns it.")
    day: dt.date | None = Field(None, description="A day to read whole (ISO date), when no message is given.")
    before: int = Field(4, ge=0, le=40, description="Messages to include before it.")
    after: int = Field(4, ge=0, le=40, description="Messages to include after it.")


#: The themes ``read_training_evidence`` takes: the evidence skill's files (``prompt.evidence_themes``), which
#: ``test_search_and_clock`` holds this to, so a new theme is named here with its gloss below.
EvidenceTheme = Literal[
    "block-design", "durability-multisport", "environment", "fuelling", "illness", "injury", "intensity-zones",
    "interruptions", "interval-formats", "motivation", "ongoing-goals", "recovery-readiness", "strength", "swimming",
    "taper-racing",
]


class ReadTrainingEvidence(BaseModel):
    """read_training_evidence's input."""

    model_config = ConfigDict(extra="forbid")

    theme: EvidenceTheme = Field(description=(
        "Designing the training: block-design, intensity-zones (distribution, easy days, thresholds), "
        "interval-formats, durability-multisport (long sessions, sport split, bricks), swimming, strength, "
        "ongoing-goals (goals without a race: tests, skills, habits). Preparing for an event: taper-racing (taper, "
        "pacing, prediction), fuelling, environment (heat, altitude, cold, hills). "
        "When life or the body interferes: interruptions (short weeks, breaks, comebacks), motivation, "
        "recovery-readiness (HRV, resting HR, sleep, feel), illness, injury."
    ))


#: The tool that starts a subagent. The screen draws its call as a line of its own (``traen.chat.display``).
SUBAGENT_TOOL = "run_subagent"


class RunSubagent(BaseModel):
    """run_subagent's input."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=80, description=(
        "What it looks into, in a few words in the athlete's language: they read it while it runs."))
    brief: str = Field(min_length=1, max_length=10_000, description=(
        "Everything it needs, since it sees nothing else: the question and what the answer is for; what you know "
        "already, with dates, ids and figures; what the athlete said that bears on it; what to leave out; what the "
        "report should hold. Give it the question, not the answer you expect."))


class WakeUp(BaseModel):
    """A wake-up to set (``traen.coach.wake_ups``): its latest day, and at most one thing that wakes it sooner."""

    model_config = ConfigDict(extra="forbid")

    note: str = Field(min_length=1, max_length=500, description="What to look at then, and what it settles.")
    latest: dt.date = Field(description=(
        "The day that wakes you whatever has come (ISO date), from tomorrow to 28 days ahead."))
    athlete_waits: bool = Field(description=(
        "Whether you tell the athlete that you will look: they are told once you have, also when nothing changes."))
    session: str | None = Field(None, description=(
        "Sooner, once this planned session (its id) has a recording or log; it may be moved meanwhile."))
    next_session: str | None = Field(None, description=(
        'Sooner, once the next session of a kind is in: "run" or "run/long" (sport/its workout_type).'))
    check_in: str | None = Field(None, description="Sooner, once this check-in (its id) is answered.")
    answer: str | None = Field(None, description=(
        'With check_in: only an answer that reaches this, ">=N", "<=N", "yes" or "no".'))

    @model_validator(mode="after")
    def _one_trigger(self) -> WakeUp:
        if sum(one is not None for one in (self.session, self.next_session, self.check_in)) > 1:
            raise ValueError("a wake-up takes one of session, next_session and check_in")
        if self.answer is not None and self.check_in is None:
            raise ValueError("answer goes with check_in")
        return self

    def trigger(self) -> wake_ups.Trigger | None:
        named = {"session": self.session, "next": self.next_session, "answer": self.check_in}
        return next((wake_ups.Trigger(kind, ref, self.answer) for kind, ref in named.items() if ref is not None), None)


class WakeUps(BaseModel):
    """wake_ups's input: neither field lists what is open."""

    model_config = ConfigDict(extra="forbid")

    set: WakeUp | None = Field(None, description="A wake-up to set.")
    close: list[str] = Field(default_factory=list, max_length=20, description=(
        "Ids of wake-ups that are no longer needed."))


class CloseLook(BaseModel):
    """close_look's input."""

    model_config = ConfigDict(extra="forbid")

    mattered: list[int] = Field(description="Numbers of the listed events that bore on your decision; may be empty.")
    asks_athlete: bool = Field(description="Whether your answer, or a check-in you added, asks the athlete something.")


CHAT_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "search_conversation",
        "description": (
            "Find earlier messages of this conversation, the athlete's and yours, by their words: every message "
            "ever written here is kept, including what a summary left out. Returns the best hits first, each "
            "with its message number, who wrote it, its local date and time and a snippet, and how many "
            "matched. Read a hit in context with read_conversation."
        ),
        "input_schema": schema_of(SearchConversation),
    },
    {
        "name": "read_conversation",
        "description": (
            "Read earlier messages of this conversation as they were written: a message by its number with the "
            "messages around it, or a whole day. Each comes with its number, who wrote it and its local date "
            "and time; your replies show the tools they used."
        ),
        "input_schema": schema_of(ReadConversation),
    },
    {
        "name": "read_training_evidence",
        "description": (
            "Read one theme of traen's sports science reviews: graded findings with their PMIDs and where the "
            "evidence stops. Read the theme before a decision or an answer rests on it."
        ),
        "input_schema": schema_of(ReadTrainingEvidence),
    },
    {
        "name": SUBAGENT_TOOL,
        "description": (
            "Hand one piece of research to a subagent: a fresh model that reads and reports, and can change nothing. "
            "It has traen's reading tools, read_training_evidence and the pubmed tools, and nothing of this "
            "conversation; you get its report, and what it read stays out of this conversation. Use it for work that "
            "reads much and answers little: a deep look into the athlete's recordings, such as laps or samples across "
            "many sessions, or a question to the literature that takes several searches and papers. A run takes "
            "minutes while the athlete waits, and its cost counts in the month's budget, so do yourself what a "
            "handful of calls would answer. Up to three run in one reply, one after the other, and a run ends after "
            "15 minutes. The report is another model's reading: build on it without reading it all again, and look up "
            "a figure yourself before a change to the plan rests on it. Before a new block, a taper or a return, "
            "ask_second_opinion is what looks at your draft."
        ),
        "input_schema": schema_of(RunSubagent),
    },
    {
        "name": "wake_ups",
        "description": (
            "Have traen wake you, once, to look at something again. A wake-up sends you your note on its latest day, "
            "or sooner once the one thing it waits for has come: between 06:00 and 22:00, one a day, or two where the "
            "athlete waits for the second. Set one when a session, an answer or a day still to come settles what you "
            "leave open now, and whenever you tell the athlete that you will look; close one that you have settled "
            "before it wakes you, or you are woken for it all the same. Returns every open wake-up, with what traen "
            "holds of what it waits for, and how many more may be open; with no argument it only lists them, and "
            "close and set in one call replace one. The athlete reads them in Memory, where they are called "
            "follow-ups. An episode's next_check_on, a hypothesis's check_on and an answer at a check-in's look_when "
            "wake you by themselves."
        ),
        "input_schema": schema_of(WakeUps),
    },
    {
        "name": "close_look",
        "description": (
            "End a look between two weekly reviews (a message traen sends): which of its events mattered, and whether "
            "you ask the athlete something. Call it once, by itself, after your last write. Returns what this look "
            "changed in the plan, as stored: say no more than that. In any other turn it does nothing."
        ),
        "input_schema": schema_of(CloseLook),
    },
]


class ToolOutcome(BaseModel):
    """What one call answered: the text the model reads, and whether it is an error."""

    model_config = ConfigDict(frozen=True)

    text: str
    is_error: bool = False


def _when(value: dt.datetime) -> str:
    local = (value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)).astimezone(athlete_zone())
    return f"{local:%a} {local:%Y-%m-%d %H:%M}"


def _who(row: CoachMessage) -> str:
    return {"athlete": "athlete", "review": "traen (the scheduled weekly review)",
            "check": "traen (the check of the weekly review)",
            "look": "traen (a look between two weekly reviews)"}.get(row.kind, "coach")


def _snippet(text: str, terms: list[str], width: int = 600) -> str:
    lowered = text.lower()
    at = min((lowered.find(t) for t in terms if lowered.find(t) >= 0), default=0)
    start = max(0, at - width // 3)
    piece = text[start:start + width]
    return ("…" if start else "") + piece + ("…" if start + width < len(text) else "")


def _day_bounds(day: dt.date) -> tuple[dt.datetime, dt.datetime]:
    zone = athlete_zone()
    start = dt.datetime.combine(day, dt.time.min, tzinfo=zone).astimezone(dt.timezone.utc)
    return start, start + dt.timedelta(days=1)


def search_conversation(thread_id: uuid.UUID, args: SearchConversation) -> dict[str, Any]:
    """Full-text hits (``simple`` configuration, every word), ranked by relevance and then recency; when the
    index finds nothing, every word as a substring instead (a part of a word, a number)."""
    terms = [t.lower() for t in args.query.split() if t.strip()]
    with open_session() as s:
        base = select(CoachMessage).where(CoachMessage.thread_id == thread_id, CoachMessage.search_text.is_not(None))
        if args.who == "athlete":
            base = base.where(CoachMessage.kind == "athlete")
        elif args.who == "coach":
            base = base.where(CoachMessage.kind != "athlete")
        if args.since:
            base = base.where(CoachMessage.created_at >= _day_bounds(args.since)[0])
        if args.until:
            base = base.where(CoachMessage.created_at < _day_bounds(args.until)[1])
        tsquery = func.plainto_tsquery("simple", args.query)
        ranked = base.where(CoachMessage.search_vector.op("@@")(tsquery))
        total = s.execute(select(func.count()).select_from(ranked.subquery())).scalar_one()
        rows = list(s.execute(ranked.order_by(func.ts_rank(CoachMessage.search_vector, tsquery).desc(),
                                              CoachMessage.seq.desc()).limit(args.limit)).scalars())
        if not rows and terms:
            loose = base.where(*[CoachMessage.search_text.ilike(f"%{_escaped(t)}%", escape="\\") for t in terms])
            total = s.execute(select(func.count()).select_from(loose.subquery())).scalar_one()
            rows = list(s.execute(loose.order_by(CoachMessage.seq.desc()).limit(args.limit)).scalars())
        hits = [{"message": r.seq, "who": _who(r), "when": _when(r.created_at),
                 "snippet": _snippet(r.search_text or "", terms)} for r in rows]
    return {"matched": total, "hits": hits}


def _escaped(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _shown(row: CoachMessage) -> dict[str, Any]:
    item: dict[str, Any] = {"message": row.seq, "who": _who(row), "when": _when(row.created_at)}
    text = row.search_text or ""
    if text:
        item["text"] = text
    if isinstance(row.content, list):
        used = [b.get("name") for b in row.content if isinstance(b, dict) and b.get("type") == "tool_use"]
        if used:
            item["tools_used"] = used
    return item


def read_conversation(thread_id: uuid.UUID, args: ReadConversation) -> dict[str, Any]:
    """The athlete's messages, those traen sent (the weekly reviews, what a check of one found, the looks between
    them) and the coach's replies (tool results and clock lines are not shown)."""
    with open_session() as s:
        shown = select(CoachMessage).where(CoachMessage.thread_id == thread_id,
                                           CoachMessage.kind.in_((*TURN_START_KINDS, "reply")))
        if args.message is not None:
            before = list(s.execute(shown.where(CoachMessage.seq < args.message).order_by(
                CoachMessage.seq.desc()).limit(args.before)).scalars())
            rest = list(s.execute(shown.where(CoachMessage.seq >= args.message).order_by(
                CoachMessage.seq).limit(args.after + 1)).scalars())
            rows = [*reversed(before), *rest]
        elif args.day is not None:
            start, end = _day_bounds(args.day)
            rows = list(s.execute(shown.where(CoachMessage.created_at >= start, CoachMessage.created_at < end)
                                  .order_by(CoachMessage.seq).limit(200)).scalars())
        else:
            return {"error": "name a message or a day"}
        return {"messages": [_shown(r) for r in rows if r.search_text or isinstance(r.content, list)]}


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


#: What the tool says where nobody looks between reviews.
NOTHING_WAKES = "looks between reviews are off: nothing wakes you, and the system line names what is due"


def _wake_ups(_thread_id: uuid.UUID, args: WakeUps) -> dict[str, Any]:
    """Close, then set, then list, in one transaction: a refusal changes nothing."""
    now = _now()
    with open_session() as s:
        store.locked_thread(s)
        out: dict[str, Any] = {}
        if args.close:
            out["closed"] = wake_ups.close(s, args.close, now=now)
            if ended := sorted(set(args.close) - set(out["closed"])):
                out["had_ended"] = ended
        if args.set is not None:
            out["set"] = wake_ups.add(s, note=args.set.note, latest=args.set.latest, awaited=args.set.athlete_waits,
                                      trigger=args.set.trigger(), now=now).id
        still = [wake_ups.view(one) for one in wake_ups.standing(s, now=now)]
        out |= {"open": still, "room_for": wake_ups.AT_ONCE - len(still)}
        if looks_off(s):
            out["note"] = NOTHING_WAKES
        s.commit()
    return out


def _close_look(thread_id: uuid.UUID, args: CloseLook) -> dict[str, Any]:
    from traen.chat import looks  # it reads the thread through this module's labels

    with open_session() as s:
        closed = looks.close(s, thread_id, mattered=args.mattered, asks_athlete=args.asks_athlete)
        s.commit()
    return closed or {"error": "no look is running: traen sent none in this turn"}


class CoachTools:
    """One athlete's tools for one epoch: definitions in, calls out. ``subagent`` runs ``run_subagent``: the running
    turn's own (``traen.chat.subagent.Subagents``), None where only the definitions are read."""

    def __init__(self, *, athlete_id: uuid.UUID, subject: str | None, thread_id: uuid.UUID, pubmed_url: str,
                 subagent: Callable[[RunSubagent], Awaitable[ToolOutcome]] | None = None):
        self.athlete_id = athlete_id
        self.subject = subject
        self.thread_id = thread_id
        self.pubmed_url = pubmed_url
        self.subagent = subagent
        self._specs: dict[str, ToolSpec] | None = None

    def traen_specs(self) -> dict[str, ToolSpec]:
        if self._specs is None:
            self._specs = {spec.name: spec for spec in build_specs(self.subject or "", caller=COACH_CALLER)} \
                if self.subject else {}
        return self._specs

    def traen_definitions(self) -> list[dict[str, Any]]:
        return [{"name": spec.name, "description": spec.description, "input_schema": spec.json_schema}
                for spec in self.traen_specs().values()]

    def definitions(self) -> list[dict[str, Any]]:
        """Every definition, in the fixed order: traen's, the chat's, PubMed's."""
        return [*self.traen_definitions(), *CHAT_DEFINITIONS, *pubmed.DEFINITIONS]

    def _record(self, name: str, outcome: str, started: float, refusal_code: str | None = None) -> None:
        if not self.subject:
            return
        record_call(self.subject, tool=name, caller=COACH_CALLER, outcome=outcome,  # type: ignore[arg-type]
                    duration_ms=round((time.perf_counter() - started) * 1000), client=CallClient(),
                    refusal_code=refusal_code)

    async def call(self, name: str, arguments: Any) -> ToolOutcome:
        """Run one call. Never raises: a failure is an error result the coach reads."""
        if not isinstance(arguments, dict):
            return ToolOutcome(text=f"ERROR: {name} takes an object of arguments.", is_error=True)
        spec = self.traen_specs().get(name)
        if spec is not None:
            result = await spec.handler(arguments)
            return ToolOutcome(text=result.output, is_error=result.is_error)
        started = time.perf_counter()
        try:
            if not all_storable(arguments):  # as traen's tools refuse it (toolspec), before any SQL
                raise CodedRefused("FORMAT", f"an argument holds {CANNOT_BE_STORED}. Nothing was written.")
            outcome = await self._own(name, arguments)
        except ValidationError as exc:
            await anyio.to_thread.run_sync(self._record, name, "refused", started, INVALID_ARGUMENTS)
            return ToolOutcome(text=f"ERROR: invalid arguments for {name}: {exc}", is_error=True)
        except Refused as exc:
            await anyio.to_thread.run_sync(self._record, name, "refused", started, exc.code)
            return ToolOutcome(text=tool_error_text(name, exc), is_error=True)
        except Exception as exc:  # a tool failure is the coach's to read, not the turn's end
            logger.warning("coach_tool_failed", tool=name, error_type=type(exc).__name__)
            await anyio.to_thread.run_sync(self._record, name, "error", started)
            return ToolOutcome(text=f"ERROR: {name} failed ({type(exc).__name__}).", is_error=True)
        if outcome is None:
            return ToolOutcome(text=f"ERROR: there is no tool {name!r} in this release.", is_error=True)
        await anyio.to_thread.run_sync(self._record, name, "error" if outcome.is_error else "ok", started)
        return outcome

    async def _own(self, name: str, arguments: dict[str, Any]) -> ToolOutcome | None:
        if name == "search_conversation":
            args = SearchConversation.model_validate(arguments)
            return ToolOutcome(text=served_json(await self._scoped(search_conversation, args)))
        if name == "read_conversation":
            args = ReadConversation.model_validate(arguments)
            return ToolOutcome(text=served_json(await self._scoped(read_conversation, args)))
        if name == "read_training_evidence":
            args = ReadTrainingEvidence.model_validate(arguments)
            return ToolOutcome(text=prompt.evidence_text(args.theme))
        if name == SUBAGENT_TOOL and self.subagent is not None:
            return await self.subagent(RunSubagent.model_validate(arguments))
        if name == "wake_ups":
            return ToolOutcome(text=served_json(await self._scoped(_wake_ups, WakeUps.model_validate(arguments))))
        if name == "close_look":
            closed = await self._scoped(_close_look, CloseLook.model_validate(arguments))
            return ToolOutcome(text=served_json(closed), is_error="error" in closed)
        if name.startswith(pubmed.PREFIX):
            answer = await pubmed.call(self.pubmed_url, name, arguments)
            return None if answer is None else ToolOutcome(text=answer[0], is_error=answer[1])
        return None

    async def _scoped(self, fn, args):
        def run():
            with use_athlete(self.athlete_id):
                return fn(self.thread_id, args)

        return await anyio.to_thread.run_sync(run)
