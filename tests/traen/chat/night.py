"""The night after Sunday, as the weekly review's and its check's tests set it up: the hour, the switch, what the
chat's tables hold after a sweep, and a night stored by hand for what reads its record."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select, update

from traen.chat import store
from traen.db.coach_chat_models import CoachEpoch, CoachMessage, CoachThread, CoachTurn
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.timezone import athlete_zone


def next_monday_night(after: dt.datetime, hour: int = 3, minute: int = 30) -> dt.datetime:
    """The first Monday at ``hour``:``minute`` on the athlete's clock that is at least three hours after ``after``."""
    zone = athlete_zone()
    local = (after + dt.timedelta(hours=3)).astimezone(zone)
    day = local.date() + dt.timedelta(days=(7 - local.weekday()) % 7)
    night = dt.datetime.combine(day, dt.time(hour, minute), tzinfo=zone)
    if night < local:
        night += dt.timedelta(days=7)
    return night.astimezone(dt.timezone.utc)


def switch_on(athlete) -> None:
    with use_athlete(athlete), open_session() as s:
        s.execute(update(CoachThread).values(weekly_review=True))


def rows(athlete) -> list[tuple[str, str]]:
    with use_athlete(athlete), open_session() as s:
        return [(m.role, m.kind) for m in s.execute(select(CoachMessage).order_by(CoachMessage.seq)).scalars()]


def stamp(athlete, at: dt.datetime) -> None:
    """Date what the night wrote at the runtime's clock (the database stamps its own, today's)."""
    with use_athlete(athlete), open_session() as s:
        s.execute(update(CoachMessage).where(CoachMessage.kind.in_(("review", "check", "clock", "reply")),
                                             CoachMessage.seq > 3).values(created_at=at.replace(tzinfo=None)))


def epochs(athlete) -> list[str]:
    with use_athlete(athlete), open_session() as s:
        return [e.kind for e in s.execute(select(CoachEpoch).order_by(CoachEpoch.number)).scalars()]


def checked_review(athlete, at: dt.datetime, status: str | None, *, error: str | None = None,
                   points: int | None = None, findings: int | None = None, answer: str | None = None) -> None:
    """Store a review sent at ``at`` (UTC) and answered within five minutes, with its check's record; with
    ``answer``, also the message that took the findings to the coach, sent ten minutes after the review, and the turn
    of that status that answered it within five."""
    record = {"check_status": status, "check_error": error, "check_points": points, "check_findings": findings}
    with use_athlete(athlete), open_session() as s:
        thread = store.locked_thread(s, create=True)
        for kind, sent, ended, kept in (("review", at, "done", record),
                                        ("check", at + dt.timedelta(minutes=10), answer, {})):
            if ended is None:
                continue
            turn = CoachTurn(thread_id=thread.id, athlete_seq=store.last_seq(s, thread) + 1, status=ended,
                             created_at=sent, **kept,
                             finished_at=None if ended == "running" else sent + dt.timedelta(minutes=5))
            s.add(turn)
            s.flush()
            store.append(s, thread, role="user", kind=kind, content=[{"type": "text", "text": "My knee aches"}],
                         turn_id=turn.id)
