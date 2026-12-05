"""The evening reminder: one push when a check-in Today asks is still unanswered.

The Scaleway Job ``evening-push`` runs ``traen notify remind --all`` at 20:00 Europe/Copenhagen
(``infra/scaleway/jobs.tf``: the platform's cron keeps that wall time across daylight saving). For each
athlete, in their scope and on their own calendar day, it reads the check-ins Today asks
(``traen.interactions.store.due_check_ins``) and, when any has no answer for the day, sends ONE push
(``dispatch.notify_check_in_reminder``): one buzz an evening however many are open, since a daily
monitoring demand lowers response rates over time (E-S125), and none when every one is answered or none
is asked. An athlete whose zone is not Copenhagen's gets it at the Job's hour, for their own day.

What counts is what Today shows unanswered: a session check-in counts on the day its session is on
Today, done or not. Whether it was done is not knowable here: a run after the afternoon sync is not
matched to its session by 20:00.

At most once an evening (``dispatch.REMINDER_ONCE_WINDOW``, from the log, so a second run the same
evening is not a second buzz), under the check-ins switch (``kinds.switch_for``).

A later evening rule (an alert on the answers, say) is a second producer here with a kind of its own,
and a second line in the Job's slot (``cron/run.sh``).

Must be called inside the athlete scope (``use_athlete``), like every producer.
"""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel

from traen.db.session import open_session
from traen.interactions.store import due_check_ins
from traen.notifications.dispatch import NotifyOutcome, notify_check_in_reminder
from traen.timezone import athlete_today


class EveningOutcome(BaseModel):
    """What the evening reminder found and did for one athlete."""

    day: dt.date  # the athlete's own calendar day
    asked: int  # check-ins Today asks on that day
    open: int  # of those, with no answer for the day
    push: NotifyOutcome | None = None  # None when nothing is open, or on a dry run


def remind_open_check_ins(*, dry_run: bool = False) -> EveningOutcome:
    """Push once when a check-in Today asks is still unanswered; ``dry_run`` reads and sends nothing."""
    day = athlete_today()
    with open_session() as s:
        due = due_check_ins(s, day)
    prompts = [q.prompt for q, answer in due if answer is None]
    outcome = EveningOutcome(day=day, asked=len(due), open=len(prompts))
    if prompts and not dry_run:
        outcome.push = notify_check_in_reminder(prompts, day)
    return outcome
