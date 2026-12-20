"""The chat's monthly spend cap: what the ledger holds for the chat this calendar month (UTC), against the thread's
``monthly_cap_usd``. NULL is no cap. A new thread takes ``coach_monthly_cap_usd`` (the owner's choice: 60 USD for
a friend); ``traen chat cap`` sets one thread's, or lifts it. At the cap a new message is refused
(``COACH_CAP_REACHED``) until the month turns; a turn already running finishes.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.db.coach_chat_models import CoachThread
from traen.db.cost_models import LLMCostEvent

CONSUMER_PREFIX = "coach:"


def month_spend(s: Session, *, now: dt.datetime) -> float:
    start = now.astimezone(dt.timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return float(s.execute(select(func.coalesce(func.sum(LLMCostEvent.cost_usd), 0.0)).where(
        LLMCostEvent.consumer.like(CONSUMER_PREFIX + "%"), LLMCostEvent.occurred_at >= start.isoformat()
    )).scalar_one())


def reached(s: Session, thread: CoachThread, *, now: dt.datetime) -> bool:
    if thread.monthly_cap_usd is None:
        return False
    return Decimal(str(month_spend(s, now=now))) >= thread.monthly_cap_usd
