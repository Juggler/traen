"""Asking for a second opinion, waiting for it, answering it, and its limits, over ``second_opinions``.

Every function takes a session in the athlete's scope, but :func:`wait`, which opens a short one for each look: no
transaction is held while the reader works.

**The limits**, checked under one lock per athlete (:func:`ask`): one open at a time, :data:`MOST_IN_A_WEEK` in seven
days, and the coach's monthly cap (``traen.chat.cap``, whose ledger the reader's requests join). Each refusal has a
code and writes nothing. The same question asked again within the week gets the opinion it already has, so a client
that retries never buys a second one; one that failed is asked anew.

**What the coach did** (:func:`answer`) is added to, never changed: the latest answer to a point counts.
"""

from __future__ import annotations

import datetime as dt
import secrets
import threading
import time
import uuid
from collections.abc import Callable
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.app.surface import given_up
from traen.chat import cap
from traen.chat import store as chat_store
from traen.config import get_settings
from traen.db.cost_models import LLMCostEvent
from traen.db.second_opinion_models import OPEN_OPINION_STATUSES, OPINION_ANSWERS, SecondOpinion
from traen.db.session import open_session
from traen.opinion.report import Report
from traen.refusal import CodedRefused
from traen.timezone import athlete_day, athlete_local, athlete_today, naive_utc

#: The reader's name in the cost ledger: under ``coach:``, so the month's cap counts it.
CONSUMER = "coach:opinion"
#: The most opinions asked for in seven days, failed ones too: each costs money.
MOST_IN_A_WEEK = 3
WEEK = dt.timedelta(days=7)
MAX_WHY = 600
#: How often a waiting call looks at the row.
LOOK_EVERY_S = 2.0

#: Set while the process goes down, so that a call that waits answers at once (``runner``).
CLOSING = threading.Event()
#: The running app's runner, told of a row once it is committed; None where no app runs (the CLI, a test). The runner
#: sets it: this module may not import it (the tools import this one, and the reader is built from the tools).
_runner: Callable[[uuid.UUID, str], None] | None = None


def tell(runner: Callable[[uuid.UUID, str], None] | None) -> None:
    """Name the process's runner, or none."""
    global _runner
    _runner = runner


def queued(athlete_id: uuid.UUID, opinion_id: str) -> None:
    """Tell this process's runner, from any thread, that a committed row waits. With none, a sweep finds it."""
    if _runner is not None:
        _runner(athlete_id, opinion_id)


class Asked(BaseModel):
    """What a coach asked, as the runner reads it from the row."""

    model_config = ConfigDict(frozen=True)

    decision: str
    starts_on: dt.date
    ends_on: dt.date
    draft: str
    told: str
    reasons: str


class OpinionAnswer(BaseModel):
    """What you did with one point."""

    model_config = ConfigDict(extra="forbid")

    point: Annotated[int, Field(ge=1, description="Its n.")]
    did: Literal["changed", "partly", "kept"]
    why: Annotated[str, Field(min_length=1, max_length=MAX_WHY, description="What you changed, or why you kept it.")]


def ask(s: Session, *, caller: str, asked: Asked, now: dt.datetime) -> tuple[SecondOpinion, bool]:
    """A queued opinion on ``asked``, or the one this week already holds for the same question, and whether it is
    new."""
    settings = get_settings()
    if not settings.coach_opinion:
        raise CodedRefused("OPINION_OFF", "second opinions are switched off. Go on without one. Nothing was asked.")
    if asked.ends_on < asked.starts_on or asked.ends_on < athlete_today():
        raise CodedRefused("OPINION_DATES", "ends_on comes before starts_on or today. Nothing was asked.")
    key = func.concat("traen.second_opinion:", func.current_setting("app.athlete_id"))
    s.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0))))
    words = {"draft": asked.draft, "told": asked.told, "reasons": asked.reasons}
    week = s.scalars(select(SecondOpinion).where(SecondOpinion.created_at > naive_utc(now - WEEK))
                     .order_by(SecondOpinion.created_at)).all()
    for row in week:
        if row.status != "failed" and row.asked == words and (row.decision, row.starts_on, row.ends_on) == (
                asked.decision, asked.starts_on, asked.ends_on):
            return row, False
    if held := next((row for row in week if row.status in OPEN_OPINION_STATUSES), None):
        raise CodedRefused("OPINION_RUNNING", f"{held.id} is still being read, and one runs at a time. Nothing was "
                                              "asked.")
    if len(week) >= MOST_IN_A_WEEK:
        free = athlete_local(week[-MOST_IN_A_WEEK].created_at + WEEK)
        raise CodedRefused("OPINION_LIMIT", f"{len(week)} were asked for in the last 7 days, the most there can be. "
                                            f"The next can come after {free:%Y-%m-%d %H:%M}. Go on without one. "
                                            "Nothing was asked.")
    if cap.reached(s, chat_store.thread_of(s), now=now):
        raise CodedRefused("COACH_CAP_REACHED", "the coach's budget for this month is spent. Go on without one. "
                                                "Nothing was asked.")
    row = SecondOpinion(id=f"o_{secrets.token_hex(6)}", caller=caller, decision=asked.decision,
                        starts_on=asked.starts_on, ends_on=asked.ends_on, asked=words)
    s.add(row)
    s.flush()
    s.refresh(row)
    return row, True


def asked_of(row: SecondOpinion) -> Asked:
    return Asked(decision=row.decision, starts_on=row.starts_on, ends_on=row.ends_on, **row.asked)


def find(s: Session, opinion_id: str | None, *, lock: bool = False) -> SecondOpinion:
    """The opinion ``opinion_id``, or the latest."""
    query = select(SecondOpinion).order_by(SecondOpinion.created_at.desc(), SecondOpinion.id).limit(1)
    if opinion_id is not None:
        query = query.where(SecondOpinion.id == opinion_id)
    row = s.scalars(query.with_for_update() if lock else query).one_or_none()
    if row is None:
        raise CodedRefused("UNKNOWN_OPINION", "there is no such second opinion." if opinion_id else
                           "no second opinion was ever asked for.")
    return row


def answer(s: Session, opinion_id: str | None, answers: list[OpinionAnswer], *, by: str, now: dt.datetime) -> None:
    """Record what the coach did with each point: added after what is there, and counted by each point's latest."""
    row = find(s, opinion_id, lock=True)
    if row.status != "done":
        raise CodedRefused("OPINION_NOT_READ", f"{row.id} holds no points: it is {row.status}. Nothing was recorded.")
    numbers = {p.n for p in Report.model_validate(row.report).points if p.stands}
    if unknown := sorted({a.point for a in answers} - numbers):
        raise CodedRefused("UNKNOWN_POINT", f"{row.id} has no open point {', '.join(map(str, unknown))}. Nothing "
                                            "was recorded.")
    latest = latest_answers(row)
    added = [{"point": a.point, "did": a.did, "why": a.why, "at": now.isoformat(timespec="seconds"), "by": by}
             for a in answers if (latest.get(a.point, {}).get("did"), latest.get(a.point, {}).get("why"))
             != (a.did, a.why)]
    if not added:
        return
    row.answers = [*row.answers, *added]
    did = [one["did"] for one in latest_answers(row).values()]
    for name in OPINION_ANSWERS:
        setattr(row, name, did.count(name))
    s.flush()


def latest_answers(row: SecondOpinion) -> dict[int, dict[str, Any]]:
    """Each answered point's latest answer."""
    return {one["point"]: one for one in row.answers}


def wait(opinion_id: str, limit_s: float, *, clock: Callable[[], float] = time.monotonic) -> None:
    """Return once the opinion is settled, ``limit_s`` has passed, the caller gave up (the chat's Stop,
    ``traen.app.surface.given_up``) or the process goes down."""
    until = clock() + limit_s
    while clock() < until and not given_up() and not CLOSING.is_set():
        with open_session() as s:
            status = s.execute(select(SecondOpinion.status).where(SecondOpinion.id == opinion_id)).scalar_one()
        if status not in OPEN_OPINION_STATUSES:
            return
        CLOSING.wait(LOOK_EVERY_S)


def view(row: SecondOpinion) -> dict[str, Any]:
    """The opinion as a coach reads it: facts, each point with what was answered."""
    out: dict[str, Any] = {"id": row.id, "status": row.status, "decision": row.decision,
                           "starts_on": row.starts_on.isoformat(), "ends_on": row.ends_on.isoformat()}
    if row.status == "failed":
        out["error"] = row.error
    if row.report is None:
        return out
    report, answers = Report.model_validate(row.report), latest_answers(row)
    out["own_view_before_the_draft"] = report.own_view.model_dump()
    out["points"] = [{**p.model_dump(mode="json", exclude_none=True, exclude={"withdrawn_because"}),
                      **({"answer": {k: answers[p.n][k] for k in ("did", "why")}} if p.n in answers else {})}
                     for p in report.points if p.stands]
    if gone := [p for p in report.points if not p.stands]:
        out["withdrawn"] = [{"n": p.n, "about": p.about, "because": p.withdrawn_because} for p in gone]
    if not report.reasons_read:
        out["reasons_read"] = False
    out["checked"], out["not_verified"] = report.checked, report.not_verified
    return out


#: How many opinions ``traen chat status`` lists.
STATUS_SHOWN = 8


def status_lines(s: Session) -> list[str]:
    """The latest opinions, oldest first, a line each: the day, who asked, about what, how it ended, how many points
    stood and were settled by the reasons, and what the coach did with them; then what every one cost, from the ledger.
    Counts from the columns the read-only role may read. How often a coach changes its plan says nothing of whether the
    reader was right (E-S334), so nothing here scores it."""
    rows = s.execute(select(
        SecondOpinion.created_at, SecondOpinion.caller, SecondOpinion.decision, SecondOpinion.status,
        SecondOpinion.error, SecondOpinion.material, SecondOpinion.choices, SecondOpinion.withdrawn,
        SecondOpinion.changed, SecondOpinion.partly, SecondOpinion.kept)
        .order_by(SecondOpinion.created_at.desc(), SecondOpinion.id).limit(STATUS_SHOWN)).all()
    if not rows:
        return []
    spent = s.execute(select(func.coalesce(func.sum(LLMCostEvent.cost_usd), 0.0)).where(
        LLMCostEvent.consumer == CONSUMER)).scalar_one()
    count = s.execute(select(func.count()).select_from(SecondOpinion)).scalar_one()
    lines = [f"second opinions: {count}, {float(spent):.2f} USD in all; the latest {STATUS_SHOWN}:"]
    for row in reversed(rows):
        line = f"  {athlete_day(row.created_at)}: {row.decision}, asked by {row.caller}, {row.status}"
        if row.error:
            line += f" ({row.error})"
        if row.status == "done":
            open_points = row.material + row.choices - row.changed - row.partly - row.kept
            line += (f", {row.material} material, {row.choices} choice, {row.withdrawn} withdrawn; changed "
                     f"{row.changed}, partly {row.partly}, kept {row.kept}, unanswered {max(open_points, 0)}")
        lines.append(line)
    return lines
