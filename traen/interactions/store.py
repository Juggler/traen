"""Interactive-layer data access (step 4b) — pure functions over a scoped Session.

Two adapters call these: the dashboard REST layer (browser) and the tools (the check-in
verbs). RLS scopes every row to the athlete on the connection, so nothing here names
``athlete_id`` — inserts let the column default fill it. A ``Session`` in; comments, timers,
answers and Today's state come back as plain dicts, a check-in as its ``Question`` row. The read
of the athlete's input, ``list_interactions``, is ``traen.interactions.athlete_input``.

The athlete's words are stored and nothing else: a dashboard comment (``add_comment``)
and a check-in written through the MCP verbs (``create_check_in``, ``update_check_in``,
``record_check_in_answer``). A check-in's answer has that one writer, whoever records
it: the tool ``answer_check_in`` and the dashboard's card (``source="dashboard"``) meet
the same gates. The athlete's own Claude reads the comments and answers through
``list_interactions``.
"""

from __future__ import annotations

import datetime as dt
import re
import secrets
from collections.abc import Collection

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from traen.db.interactions_models import (
    Answer,
    AnswerHistory,
    Question,
    SessionComment,
    SessionTimer,
)
from traen.interactions.input_log import APP, note_input
from traen.interactions.levels import parse_level
from traen.refusal import Refused
from traen.timezone import utc_stamp

# Completions retired (manual-completed-sessions): marking a session done now
# materialises a real manual ActivityResult row (traen/sync/manual.py), and
# "completed" is derived from activity rows everywhere — no overlay table.


# ── comments ─────────────────────────────────────────────────────────────────


def add_comment(s: Session, session_id: str, body: str) -> dict:
    """The athlete's comment on a session, from the dashboard (its one caller): noted as their input
    (``traen.interactions.input_log``)."""
    body = body.strip()
    if not body:
        raise Refused("empty comment")
    created_at = utc_stamp()
    row = SessionComment(session_id=session_id, body=body, source="athlete", created_at=created_at)
    s.add(row)
    s.flush()
    note_input(s, "comment", row.id)
    return {"id": row.id, "session_id": session_id, "body": body, "created_at": created_at}


def latest_comments(s: Session, session_ids: Collection[str]) -> dict[str, str]:
    """``{session id -> when the athlete last commented on it}`` (the stored UTC stamp), for those they
    commented on: whether a session has their words (``analytics.key_part``), and whether an assessment of it is
    older than they are (``coach.assessments``). Never the words."""
    if not session_ids:
        return {}
    rows = s.execute(
        select(SessionComment.session_id, func.max(SessionComment.created_at))
        .where(SessionComment.session_id.in_(sorted(session_ids)))
        .group_by(SessionComment.session_id)
    )
    return {session_id: created_at for session_id, created_at in rows}


# ── session stopwatch ────────────────────────────────────────────────────────
#
# The athlete starts the clock when the session starts and the save that ends the
# session stops it; the elapsed total then proposes the duration. Everything is
# derived from the stored ``started_at`` here rather than from the browser, so a
# dropped connection, a reload, or a skewed device clock costs nothing.


def _elapsed_seconds(row: SessionTimer, now: str) -> float:
    started = dt.datetime.fromisoformat(row.started_at)
    end = dt.datetime.fromisoformat(row.ended_at or now)
    return max(0.0, (end - started).total_seconds())


def _timer(row: SessionTimer, now: str | None = None) -> dict:
    return {
        "session_id": row.session_id,
        "started_at": row.started_at,
        "ended_at": row.ended_at,
        "running": row.ended_at is None,
        "elapsed_seconds": round(_elapsed_seconds(row, now or utc_stamp()), 1),
    }


def _timer_row(s: Session, session_id: str) -> SessionTimer | None:
    return s.execute(
        select(SessionTimer).where(SessionTimer.session_id == session_id)
    ).scalar_one_or_none()


def start_timer(s: Session, session_id: str) -> dict:
    """Start the clock for a session. A second tap while it is already running
    is a no-op that returns the running timer — the athlete pressing start twice
    must never lose the first press. A stopped clock goes on from what it had
    counted, the time it stood still left out: the sets done after a session was
    finished early belong to it. To begin from nothing, discard it."""
    row = _timer_row(s, session_id)
    if row is None:
        # ``ON CONFLICT DO NOTHING``: a concurrent first press makes this insert wait for it, then
        # land nothing; the timer it started is then read and returned, running.
        s.execute(
            pg_insert(SessionTimer).values(session_id=session_id, started_at=utc_stamp()).on_conflict_do_nothing()
        )
        return _timer(_timer_row(s, session_id))
    if row.ended_at is not None:
        now = utc_stamp()
        row.started_at = (dt.datetime.fromisoformat(now) - dt.timedelta(seconds=_elapsed_seconds(row, now))).isoformat()
        row.ended_at = None
        s.flush()
    return _timer(row)


def stop_timer(s: Session, session_id: str) -> dict | None:
    """Stop the clock and freeze the total. Idempotent — a stop on an already
    finished timer returns it unchanged rather than extending it. None when the
    session was never started."""
    row = _timer_row(s, session_id)
    if row is None:
        return None
    if row.ended_at is None:
        row.ended_at = utc_stamp()
        s.flush()
    return _timer(row)


def discard_timer(s: Session, session_id: str) -> bool:
    """Throw the clock away (a start left running overnight). True if one existed."""
    row = _timer_row(s, session_id)
    if row is None:
        return False
    s.delete(row)
    s.flush()
    return True


def list_timers(s: Session) -> dict[str, dict]:
    """Every session timer, keyed by session id — the dashboard restores its
    running clocks from this on load."""
    now = utc_stamp()
    return {
        row.session_id: _timer(row, now)
        for row in s.execute(select(SessionTimer)).scalars()
    }


# ── questions + answers ──────────────────────────────────────────────────────


def create_question(
    s: Session, prompt: str, kind: str, active_from: str, active_to: str, cadence: str,
    *, why: str | None = None, source: str = "agent", on_session: tuple[str, str | None] | None = None,
) -> Question:
    """Mint one question, a card on the dashboard — ``create_check_in``'s insert. ``source`` is
    who scheduled it: the calling surface's channel."""
    question = Question(
        id="q_" + secrets.token_hex(5), prompt=prompt, kind=kind, active_from=active_from, active_to=active_to,
        cadence=cadence, channel="card", why=why, source=source, created_at=utc_stamp(),
        on_sport=on_session[0] if on_session else None, on_workout_type=on_session[1] if on_session else None,
    )
    s.add(question)
    return question


def get_question(s: Session, question_id: str) -> Question | None:
    return s.execute(select(Question).where(Question.id == question_id)).scalar_one_or_none()


def end_check_in(question: Question, *, today: dt.date) -> str:
    """Stop a question appearing again: its window ends yesterday on the athlete's
    calendar (``today`` is theirs), or keeps an earlier end it already has. Answers are
    preserved. Returns the end the question now has.

    An end already before yesterday stays where it is. Moving it forward re-opened
    the days between, and a daily check-in reported each of them as MISSING — days
    it had stopped asking. ``active_to`` is a day on the ATHLETE'S calendar — the same
    calendar the card's window is matched against — so "yesterday" is theirs: taking
    it from the UTC date left a question ended at a Kiritimati athlete's local midday
    still showing on their dashboard (#206)."""
    yesterday = (today - dt.timedelta(days=1)).isoformat()
    question.active_to = min(question.active_to, yesterday)
    return question.active_to


# ── check-ins: the verbs of the MCP pivot ────────────────────────────────────
#
# A check-in is a question on the athlete's dashboard (``channel="card"``), asked every day
# of its window (``cadence="daily"``) or on its planned-session days (``cadence="sessions"``;
# which days: ``traen.interactions.schedule``). These verbs schedule, move, end and answer one
# for the athlete's own Claude, and the conversation that called them is the one reading the
# answers.

_TRAILING_MARKS = "?.!:;"


def normalised_prompt(prompt: str) -> str:
    """A prompt as the duplicate guard compares it: case-folded, whitespace collapsed,
    closing punctuation dropped — "Left knee pain 0-10?" and "left knee  pain 0-10" are
    one question."""
    return " ".join(prompt.casefold().split()).rstrip(_TRAILING_MARKS).rstrip()


def check_in_status(active_from: str, active_to: str, *, today: dt.date) -> str:
    """Where a window stands on the athlete's ``today``: ``pending`` before it, ``active``
    inside it, ``ended`` after it."""
    day = today.isoformat()
    if active_to < day:
        return "ended"
    if active_from > day:
        return "pending"
    return "active"


def create_check_in(
    s: Session, *, prompt: str, kind: str, active_from: str, active_to: str, why: str | None, source: str,
    today: dt.date, on_session: tuple[str, str | None] | None = None, look_when: str | None = None,
) -> tuple[Question, bool]:
    """The check-in asking ``prompt`` — ``(row, created)`` — asked daily, or on the days the plan
    holds an ``on_session`` (sport, workout type or None) session.

    A retried call, or a second conversation that does not know the first scheduled it,
    must not put the same question on the dashboard twice: an active or pending check-in
    (daily or session) with the same normalised prompt and kind is returned as it stands
    (``created`` False), its window, its schedule and its ``look_when`` unchanged. An ended one does not count —
    asking again after a check-in ended is a new check-in. Two calls at once wait on one
    transaction-scoped advisory lock (the athlete's), so the second looks once the first has
    committed and finds its row."""
    key = func.hashtextextended(func.concat("traen.check_ins:", func.current_setting("app.athlete_id")), 0)
    s.execute(select(func.pg_advisory_xact_lock(key)))
    wanted = normalised_prompt(prompt)
    running = s.execute(
        select(Question)
        .where(Question.cadence.in_(("daily", "sessions")), Question.kind == kind,
               Question.active_to >= today.isoformat())
        .order_by(Question.created_at.desc(), Question.id.desc())
    ).scalars().all()
    existing = next((q for q in running if normalised_prompt(q.prompt) == wanted), None)
    if existing is not None:
        return existing, False
    created = create_question(
        s, prompt, kind, active_from, active_to, "sessions" if on_session else "daily", why=why, source=source,
        on_session=on_session,
    )
    created.look_when = look_when
    s.flush()
    return created, True


#: ``update_check_in``'s ``on_session`` when it is not changed (None means "back to daily").
UNCHANGED = object()


def update_check_in(
    s: Session, question_id: str, *, active_from: str | None = None, active_to: str | None = None,
    end: bool = False, today: dt.date, on_session: object = UNCHANGED, look_when: str | None = None,
) -> Question:
    """Move a check-in's window, or end it (:func:`end_check_in`). Answers are kept.
    Ending stamps nothing else, so a repeat changes nothing.

    **An ended check-in is not re-opened over the days it stopped asking.** Moving an end
    that lies before yesterday later would put the days after it back in the window, and
    each would read as MISSING — days the dashboard never asked: the bug ``end`` once had
    (:func:`end_check_in`), through the window instead. Asking again is a new check-in
    (``create_check_in``, whose duplicate guard passes an ended one by). An end of
    yesterday may move: re-opening it loses no day.

    ``on_session`` changes on which days it is asked: a ``(sport, workout type or None)`` to
    ask it on those planned-session days, None to ask it daily. Only a check-in not yet asked
    (its first day is today or later), and only one written as a check-in (daily or session),
    not an older one-off. ``look_when`` (``traen.interactions.levels``; ``none`` clears it) may change
    at any time: it says what is done with an answer, never which day was asked."""
    q = get_question(s, question_id)
    if q is None:
        raise Refused(f"no check-in with id {question_id!r}")
    if end:
        if active_from is not None or active_to is not None or on_session is not UNCHANGED or look_when is not None:
            raise Refused("end stops the check-in on its own: pass end, or changes, not both")
        end_check_in(q, today=today)
        return q
    if active_from is None and active_to is None and on_session is UNCHANGED and look_when is None:
        raise Refused("nothing to change: pass active_from, active_to, on_session, look_when, or end=true")
    if look_when is not None:
        q.look_when = None if look_when.strip().casefold() == "none" else parse_level(q.kind, look_when)
        if active_from is None and active_to is None and on_session is UNCHANGED:
            return q
    if on_session is not UNCHANGED:
        if q.cadence not in ("daily", "sessions"):
            raise Refused(f"{question_id} is an older one-off, not a check-in: schedule one with create_check_in")
        if q.active_to < today.isoformat():
            raise Refused(f"{question_id} ended on {q.active_to}: schedule it again with create_check_in")
        # Changing the days of a check-in already asked would rewrite its past: days Today never
        # asked would read as missing, or missed days would vanish (the 2026-10-16 bug's shape).
        if q.active_from < today.isoformat():
            raise Refused(
                f"{question_id} has been asked since {q.active_from}: changing its days would rewrite those past "
                "days. End it (end=true) and schedule the new one with create_check_in."
            )
        sport, workout_type = on_session if on_session is not None else (None, None)  # type: ignore[misc]
        q.cadence = "sessions" if sport else "daily"
        q.on_sport, q.on_workout_type = sport, workout_type
        if active_from is None and active_to is None:
            return q
    new_from = active_from if active_from is not None else q.active_from
    new_to = active_to if active_to is not None else q.active_to
    if new_to < new_from:
        raise Refused(f"active_to {new_to} is before active_from {new_from}")
    if new_to > q.active_to and q.active_to < (today - dt.timedelta(days=1)).isoformat():
        raise Refused(
            f"{question_id} ended on {q.active_to}: moving its end later would list the days since as missing, and "
            "it never asked them. Schedule it again with create_check_in."
        )
    q.active_from, q.active_to = new_from, new_to
    return q


#: An ISO week with no day ("2026-W42"): ``fromisoformat`` reads it as the week's Monday,
#: so "through week 43" would end on that week's first day. A week names no day.
_WEEK_ONLY_RE = re.compile(r"\d{4}-?W\d{2}")


def iso_date(value: str, label: str) -> str:
    """``value`` as the canonical ISO date a check-in's days are stored as. ``fromisoformat``
    also reads ``20261016`` and ``2026-W42-5``; both are written back as ``2026-10-16``.
    A bare week is refused (:data:`_WEEK_ONLY_RE`), and so is anything that is not a day,
    with a plain reason naming ``label``."""
    if _WEEK_ONLY_RE.fullmatch(value):
        raise Refused(f"{label} must be a day, not a week (YYYY-MM-DD or YYYY-Www-D): {value!r}")
    try:
        return dt.date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise Refused(f"{label} must be an ISO date (YYYY-MM-DD): {value!r}") from exc


_BOOL_ANSWERS = {"yes": "yes", "y": "yes", "true": "yes", "1": "yes", "no": "no", "n": "no", "false": "no", "0": "no"}
_SCALE_RE = re.compile(r"\d{1,2}")


def answer_value(kind: str, value: str) -> str:
    """``value`` as the dashboard stores an answer of ``kind``: a whole number 0-10 for
    ``scale_0_10`` (the card's buttons send ``"0"``..``"10"``), ``yes``/``no`` for
    ``bool``, and the athlete's words, trimmed, for ``text``."""
    text = value.strip()
    if not text:
        raise Refused("empty answer")
    if kind == "scale_0_10":
        if not _SCALE_RE.fullmatch(text) or int(text) > 10:
            raise Refused(f"a 0-10 check-in takes a whole number from 0 to 10, not {value!r}")
        return str(int(text))
    if kind == "bool":
        answer = _BOOL_ANSWERS.get(text.casefold())
        if answer is None:
            raise Refused(f"a yes/no check-in takes yes or no, not {value!r}")
        return answer
    return text


def _locked_answer(s: Session, question_id: str, answer_date: str) -> Answer | None:
    """The stored answer for one question and day, locked: a second change to the same answer
    waits for this transaction, then reads what it stored, so each replaced value is kept once
    and a double tap keeps none twice."""
    return s.execute(
        select(Answer).where(Answer.question_id == question_id, Answer.answer_date == answer_date)
        .with_for_update()
    ).scalar_one_or_none()


def record_check_in_answer(
    s: Session, question_id: str, value: str, answer_date: str, *, source: str, today: dt.date,
) -> dict:
    """Record the athlete's answer for one day.

    ``answer_date`` must be a day (:func:`iso_date`; ``20261016`` is stored as
    ``2026-10-16``), lie in the check-in's window and not after ``today`` (the athlete's),
    and the value must fit the check-in's kind (:func:`answer_value`). The gates compare
    dates, so how the caller spelled the day cannot pass one. One answer per question and
    day, as the dashboard keeps them: the same value again changes nothing (``changed``
    False), a different one replaces it and says what it replaced. The replaced value, its
    source and its ``created_at`` are kept as one ``answer_history`` row (:class:`AnswerHistory`),
    stored as they were and never interpreted; nothing reads that row yet. Two first answers for
    one day at once are the same: the later one meets the earlier as stored. An answer from the app
    (``source`` ``input_log.APP``) that changed what was stored is noted as the athlete's input."""
    q = get_question(s, question_id)
    if q is None:
        raise Refused(f"no check-in with id {question_id!r}")
    day = dt.date.fromisoformat(iso_date(answer_date, "date"))
    answer_date = day.isoformat()
    if day > today:
        raise Refused(f"{answer_date} has not happened yet on the athlete's calendar (today is {today})")
    if not dt.date.fromisoformat(q.active_from) <= day <= dt.date.fromisoformat(q.active_to):
        raise Refused(f"{answer_date} is outside the check-in's window {q.active_from}..{q.active_to}")
    stored = answer_value(q.kind, value)
    row = _locked_answer(s, question_id, answer_date)
    previous, changed = None, True
    if row is None:
        # The day's first answer. ``ON CONFLICT DO NOTHING``: a concurrent first answer for the
        # same day makes this insert wait for it, then land nothing; the answer it stored is then
        # read under the lock and compared or replaced below, as any stored answer is.
        landed = s.execute(
            pg_insert(Answer)
            .values(question_id=question_id, answer_date=answer_date, value=stored, source=source,
                    created_at=utc_stamp())
            .on_conflict_do_nothing(constraint="uq_answer_question_date")
            .returning(Answer.id)
        ).scalar_one_or_none()
        if landed is None:
            row = _locked_answer(s, question_id, answer_date)
    if row is not None and row.value == stored:
        changed = False
    elif row is not None:
        previous, changed = row.value, True
        # The replaced answer is kept as stored, in this transaction, and flushed before the
        # row is overwritten: the two land or fail together.
        s.add(AnswerHistory(question_id=row.question_id, answer_date=row.answer_date, value=row.value,
                            source=row.source, answered_at=row.created_at))
        s.flush()
        row.value, row.source, row.created_at = stored, source, utc_stamp()
    s.flush()
    if changed and source == APP:
        note_input(s, "answer", f"{question_id}:{answer_date}")
    out = {"question_id": question_id, "date": answer_date, "value": stored, "prompt": q.prompt, "kind": q.kind,
           "changed": changed}
    if previous is not None:
        out["previous"] = previous
    return out


#: A 0-10 answer as :func:`answer_value` stores it: ASCII digits only (``\d`` also takes other scripts' digits).
_STORED_SCALE_RE = re.compile(r"[0-9]{1,2}")


def answer_figure(kind: str, value: str) -> str | None:
    """A stored answer a reader may print as it stands: a 0-10 score or ``yes``/``no`` in the form
    :func:`answer_value` stores for ``kind``. None for a ``text`` answer and for any value outside its
    kind's form (no writer stores one), since those words are the athlete's own."""
    if kind == "scale_0_10" and _STORED_SCALE_RE.fullmatch(value) and int(value) <= 10:
        return value
    if kind == "bool" and value in ("yes", "no"):
        return value
    return None


def answers_between(
    s: Session, question_ids: list[str], first: dt.date, last: dt.date,
) -> dict[str, list[tuple[dt.date, str]]]:
    """Each of ``question_ids``' answers for the days ``first`` … ``last``, oldest first, as
    ``(day, value as stored)``; a question with none there is left out. One statement."""
    if not question_ids:
        return {}
    rows = s.execute(
        select(Answer.question_id, Answer.answer_date, Answer.value).where(
            Answer.question_id.in_(question_ids),
            Answer.answer_date >= first.isoformat(), Answer.answer_date <= last.isoformat(),
        ).order_by(Answer.question_id, Answer.answer_date)
    ).all()
    out: dict[str, list[tuple[dt.date, str]]] = {}
    for question_id, day, value in rows:
        out.setdefault(question_id, []).append((dt.date.fromisoformat(day), value))
    return out


def latest_answer_day(s: Session, start: dt.date, end: dt.date) -> dt.date | None:
    """The latest day in ``start`` … ``end`` any check-in holds an answer for, or None: a date only,
    never the answer (the session write's answer, ``traen.coach.dose``)."""
    day = s.execute(select(func.max(Answer.answer_date)).where(
        Answer.answer_date >= start.isoformat(), Answer.answer_date <= end.isoformat(),
    )).scalar_one_or_none()
    return dt.date.fromisoformat(day) if day else None


# ── dashboard state (comments + due questions for a date) ───────────────────


def active_check_ins(s: Session, day: dt.date) -> list[Question]:
    """Every check-in whose window holds ``day`` (``check_in_status`` ``active``), oldest first, asked
    on it or not: which of them Today asks is :func:`due_check_ins`."""
    for_date = day.isoformat()
    return list(s.execute(
        select(Question)
        .where(Question.active_from <= for_date, Question.active_to >= for_date)
        .order_by(Question.created_at.asc(), Question.id.asc())
    ).scalars())


def due_check_ins(s: Session, day: dt.date) -> list[tuple[Question, str | None]]:
    """The check-ins Today asks on ``day``, oldest first, each with that day's answer (None when
    unanswered). Which day is asked is the schedule's alone (``traen.interactions.schedule``). Three
    readers: Today's card (:func:`get_state`), the evening reminder (``traen.notifications.evening``),
    so the reminder counts what the card shows unanswered, and the brief's "no answer today"
    (``traen.coach.items.brief.check_in_lines``)."""
    from traen.interactions.schedule import asked_today

    for_date = day.isoformat()
    asked = [q for q in active_check_ins(s, day) if q.channel == "card" and asked_today(s, q, today=day)]
    answers = dict(s.execute(
        select(Answer.question_id, Answer.value).where(
            Answer.question_id.in_([q.id for q in asked]), Answer.answer_date == for_date,
        )
    ).all()) if asked else {}
    return [(q, answers.get(q.id)) for q in asked]


def get_state(s: Session, for_date: str) -> dict:
    """Today's overlay for ``for_date``, any ISO form ``fromisoformat`` reads: it is compared and
    returned as the stored ``YYYY-MM-DD``, so ``20261016`` reads the same day as ``2026-10-16``."""
    day = dt.date.fromisoformat(for_date)
    for_date = day.isoformat()
    comments: dict[str, list] = {}
    for c in s.execute(select(SessionComment).order_by(SessionComment.created_at.asc())).scalars():
        comments.setdefault(c.session_id, []).append({"id": c.id, "body": c.body, "created_at": c.created_at})

    # Today shows the check-ins asked on this day, with the day's answer: the payload carries no
    # cadence or channel for the browser to decide it again.
    due_questions = [
        {"id": q.id, "prompt": q.prompt, "kind": q.kind, "answer": answer, "why": q.why}
        for q, answer in due_check_ins(s, day)
    ]
    return {
        # The day the due questions are for: the dashboard answers a check-in for this day,
        # so the card and the write agree on which day's answer it is.
        "date": for_date,
        "comments": comments,
        "due_questions": due_questions,
        "timers": list_timers(s),
    }
