"""The coach's monthly spend cap: what the ledger holds for the chat, its subagents, the check of its weekly review and
the second opinions (every ``coach:`` consumer) this calendar month (UTC), against the thread's ``monthly_cap_usd``.
NULL is no cap. A new thread takes ``coach_monthly_cap_usd`` (the owner's choice: 60 USD for a friend); ``traen chat
cap`` sets one thread's, or lifts it. At the cap a new message, a new second opinion and a new subagent are refused
(``COACH_CAP_REACHED``) until the month turns; a turn, or a subagent, already running finishes.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.config import get_settings
from traen.db.coach_chat_models import CoachThread
from traen.db.cost_models import LLMCostEvent

CONSUMER_PREFIX = "coach:"


def month_spend(s: Session, *, now: dt.datetime) -> float:
    start = now.astimezone(dt.timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return float(s.execute(select(func.coalesce(func.sum(LLMCostEvent.cost_usd), 0.0)).where(
        LLMCostEvent.consumer.like(CONSUMER_PREFIX + "%"), LLMCostEvent.occurred_at >= start.isoformat()
    )).scalar_one())


def reached(s: Session, thread: CoachThread | None, *, now: dt.datetime) -> bool:
    """Whether the month's spend is at the thread's cap; an athlete with no chat yet has a new thread's."""
    cap = Decimal(str(get_settings().coach_monthly_cap_usd)) if thread is None else thread.monthly_cap_usd
    return cap is not None and Decimal(str(month_spend(s, now=now))) >= cap
