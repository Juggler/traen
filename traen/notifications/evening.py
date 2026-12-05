"""The evening reminder: one push when a check-in Today asks is still unanswered.

The Scaleway Job ``evening-push`` runs ``traen notify remind --all`` at 20:00 Europe/Copenhagen
(``infra/scaleway/jobs.tf``: the platform's cron keeps that wall time across daylight saving). For each
athlete, in their scope and on their own calendar day, it reads the check-ins Today asks
(``traen.interactions.store.due_check_ins``) and, when any has no answer for the day, sends ONE push
(``dispatch.notify_check_in_reminder``): one buzz however many are open, since a daily monitoring
demand lowers response rates over time (E-S125), and none when every one is answered or none is asked.

What counts is what Today shows unanswered: a session check-in counts on the day its session is on
Today, done or not. Whether it was done is not knowable here: a run after the afternoon sync is not
matched to its session by 20:00.

Once a day: a push already delivered for the athlete's day (``store.delivered_for``, the log row's
``source_id``) is not sent again, so a second run that day (by hand, after a failed fire) is not a
second buzz. Under the check-ins switch (``kinds.switch_for``).

Only in the athlete's own evening (:data:`EVENING_HOURS`, on their stored zone): the Job fires on
Copenhagen's clock, and an athlete whose clock is far from it would be pushed at night about a day
that has just begun; they are skipped, and said to be. The window also holds the push in the evening
should the platform's cron ever drift by an hour.

A later evening rule (an alert on the answers, say) is a second producer here with a kind of its own,
and a second line in the Job's slot (``cron/run.sh``).

Must be called inside the athlete scope (``use_athlete``), like every producer.
"""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel

from traen.db.session import open_session
from traen.interactions.store import due_check_ins
from traen.notifications import store
from traen.notifications.dispatch import NotifyOutcome, notify_check_in_reminder
from traen.notifications.kinds import NotificationKind
from traen.timezone import athlete_zone

#: The athlete's own hours (local, on their stored zone) in which the reminder may land.
EVENING_HOURS = range(18, 23)


class EveningOutcome(BaseModel):
    """What the evening reminder found and did for one athlete."""

    day: dt.date  # the athlete's own calendar day
    local_time: str  # their clock at the run, HH:MM
    asked: int = 0  # check-ins Today asks on that day
    open: int = 0  # of those, with no answer for the day
    # Why nothing was read or sent although it might have been: "not evening" (their clock is outside
    # EVENING_HOURS; nothing is read) or "already reminded" (a push for the day was delivered).
    skipped: str | None = None
    push: NotifyOutcome | None = None  # None when nothing was sent: nothing open, skipped, or a dry run


def remind_open_check_ins(*, dry_run: bool = False) -> EveningOutcome:
    """Push once a day when a check-in Today asks is still unanswered; ``dry_run`` reads and sends nothing."""
    now = dt.datetime.now(dt.timezone.utc).astimezone(athlete_zone())
    outcome = EveningOutcome(day=now.date(), local_time=now.strftime("%H:%M"))
    if now.hour not in EVENING_HOURS:
        outcome.skipped = "not evening"
        return outcome
    with open_session() as s:
        due = due_check_ins(s, outcome.day)
        reminded = store.delivered_for(s, NotificationKind.CHECK_IN_REMINDER, outcome.day.isoformat())
    prompts = [q.prompt for q, answer in due if answer is None]
    outcome.asked, outcome.open = len(due), len(prompts)
    if prompts and reminded:
        outcome.skipped = "already reminded"
    elif prompts and not dry_run:
        outcome.push = notify_check_in_reminder(prompts, outcome.day)
    return outcome
