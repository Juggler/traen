"""When the athlete card comes (``traen.app.athlete_card``): with the day's first message.

That is the first message whose epoch holds no card from the athlete's today (:func:`due`), so a day that begins with a
compaction, the one after a weekly review included, still starts with a fresh one. It is a message of its own (kind
``card``) after the message that starts the turn and before the clock line: it stands beside the question, never breaks
the cached prefix and is as old as the day, where a card in the system prompt would be as old as the last compaction.
Its role is ``user``, never ``system``, since it quotes the athlete (``traen.chat.clock``). The athlete's screen and
the conversation's search leave it out.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.chat import store
from traen.db.coach_chat_models import CoachMessage, CoachThread
from traen.timezone import athlete_day


def due(s: Session, thread: CoachThread | None, *, now: dt.datetime) -> bool:
    """Whether the next message brings a card: none from the athlete's today is in the current epoch's context."""
    epoch = store.current_epoch(s, thread) if thread is not None else None
    if epoch is None:
        return True
    latest = s.execute(select(CoachMessage.created_at).where(
        CoachMessage.thread_id == epoch.thread_id, CoachMessage.kind == "card", CoachMessage.seq >= epoch.first_seq)
        .order_by(CoachMessage.seq.desc()).limit(1)).scalar_one_or_none()
    return latest is None or athlete_day(latest) != athlete_day(now)
