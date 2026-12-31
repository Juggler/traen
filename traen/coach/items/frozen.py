"""The frozen-past guard for plan items: what may no longer change (P2-FORMATS-SPEC §4.3).

Pure: it reads two canonical contents (``traen.schemas.plan_items.canonical``) and the athlete's day,
which the write reads itself (``athlete_today()``), so no caller can hand it an earlier day. There is
no override: a test reaches a frozen state through the test seeds (direct inserts) or by moving the
clock, never through a flag, so ``past-done-override`` stays ``put_sessions``' alone.

The write runs the more specific refusals first (``SEALED`` for a fact's words or a hypothesis's
claim, ``VERDICT_REWRITTEN`` for a concluded hypothesis's verdict, ``traen.coach.items.checks``);
this guard then refuses everything else the table freezes, under ``FROZEN_PAST``. The undo's three
exemptions (withdrawing what the undone write created, reopening the verdict that write gave, and a
redo of one of these; ``traen.coach.items.undo``, WORKLOG D136) are the undo's own, never a parameter
here. The one way back for a past week is the item write's alone: :func:`corrects_undone_week`
(WORKLOG D158), which the revert and the undo never ask.
"""

from __future__ import annotations

from datetime import date

from traen.plan.dates import week_span
from traen.schemas.plan_items import VERDICT_STATUSES

#: What may still change on a fact after its creation (with ``status`` only toward these).
FACT_MUTABLE = frozenset({"status", "superseded_by", "context"})
FACT_STATUSES_AFTER = frozenset({"superseded", "withdrawn"})
#: A goal that is over. Beside a concluded hypothesis, what may be recorded after the fact.
GOAL_OVER = frozenset({"done", "did_not_finish", "did_not_start"})
#: The repair every refusal names: where the change goes instead.
_REPAIR = "Write the change as a new item instead, or put it in the week to come."


def _day(value: object) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def _past(content: dict, kind: str, today: date) -> bool:
    """A week whose Sunday is before today, a phase or a stretch of days whose ``ends_on`` is before today."""
    if kind == "week":
        return week_span(content["week"])[1] < today
    if kind == "phase" or (kind == "schedule" and content.get("ends_on") is not None):
        return _day(content["ends_on"]) < today
    return False


def _changed(before: dict, after: dict) -> list[str]:
    return sorted(key for key in before.keys() | after.keys() if before.get(key) != after.get(key))


def _history(content: dict, kind: str, today: date) -> bool:
    """Whether a create is a record of history: a week already past, a phase or a stretch of days already
    ended, a concluded hypothesis, a goal over (:data:`GOAL_OVER`) and dated before today, a review dated
    before today."""
    if kind == "hypothesis":
        return content.get("status") in VERDICT_STATUSES[kind]
    if kind == "goal":
        return content.get("status") in GOAL_OVER and _day(content["on"]) < today
    if kind == "review":
        return _day(content["on"]) < today
    return _past(content, kind, today)


def after_the_fact_refusal(after: dict, *, kind: str, today: date) -> str | None:
    """Why a create may not carry ``after_the_fact: true``, or None. The flag marks a record of history
    (no stamp, labelled; the design's "history goes in closed and unstamped", WORKLOG D151), so it is
    allowed only on what :func:`_history` names. Anywhere else it would let a live item escape its
    stamp for good (the write's ``FORMAT``)."""
    if not after.get("after_the_fact") or _history(after, kind, today):
        return None
    return ("after_the_fact: true marks history when it is created (a past week, an ended phase or stretch of "
            "days, a concluded hypothesis, a goal over or a review dated before today); this one is none of "
            "these, so leave the flag out")


def corrects_undone_week(before: dict | None, after: dict, *, kind: str) -> bool:
    """Whether an update corrects an undone past week, the one change :func:`refusal` is not asked
    about: a withdrawn ``after_the_fact`` week (only a past one carries the flag) set again for the
    same ISO week, still flagged, so still unstamped. The week's key is held by the withdrawn item,
    so without this an undone import could never be put right. Only the item write asks."""
    return (kind == "week" and before is not None
            and before.get("status") == "withdrawn" and after.get("status") == "set"
            and bool(before.get("after_the_fact")) and bool(after.get("after_the_fact"))
            and before.get("week") == after.get("week"))


def refusal(before: dict | None, after: dict, *, kind: str, today: date) -> str | None:
    """Why ``after`` may not replace ``before`` (None: a create) on ``today``, or None.

    - A **create** of a past week, an ended phase or an ended stretch of days (a ``schedule`` item) is refused
      unless ``after_the_fact`` is true (the import's way to record history: no stamp, labelled).
    - A **week** whose Sunday is before today, and a **phase** whose ``ends_on`` is, change in
      nothing; an update that would move either into the past is refused too.
    - A **stretch of days** that is over changes in nothing. One that ended early takes its real last day.
    - A **fact**: only ``status`` (to ``superseded`` or ``withdrawn``), ``superseded_by`` and
      ``context`` change.
    - A **hypothesis**: its ``claim`` never changes; once closed, nothing does.
    - A **review**: only ``status``, to ``withdrawn``.
    - A **goal** recorded after the fact never reopens: it is neither planned again nor moved to
      today or later (the other kinds that take the flag are closed for good by the rules above).
    """
    if before is None:
        if _past(after, kind, today) and not after.get("after_the_fact"):
            what = f"week {after['week']}" if kind == "week" else (
                f"a {'phase' if kind == 'phase' else 'stretch of days'} that ended on {after['ends_on']}")
            return (f"{what} is in the past; history is recorded with after_the_fact: true (no stamp), "
                    "or the plan goes in the week to come.")
        return None
    changed = _changed(before, after)
    if not changed:
        return None
    if kind in ("week", "phase") and (_past(before, kind, today) or _past(after, kind, today)):
        what = "a week" if kind == "week" else "a phase"
        return f"{what} in the past changes in nothing (changed: {', '.join(changed)}). {_REPAIR}"
    if kind == "schedule" and _past(before, kind, today):
        return f"a stretch of days that is over changes in nothing (changed: {', '.join(changed)}). {_REPAIR}"
    if kind == "fact":
        fixed = [name for name in changed if name not in FACT_MUTABLE]
        if fixed:
            return (f"a fact is kept as said; only its status, superseded_by and context change "
                    f"(changed: {', '.join(fixed)}). {_REPAIR}")
        if "status" in changed and after.get("status") not in FACT_STATUSES_AFTER:
            return f"a fact's status changes only to superseded or withdrawn, not {after.get('status')}. {_REPAIR}"
    if kind == "hypothesis":
        if "claim" in changed:
            return f"a hypothesis's claim is sealed from its creation. {_REPAIR}"
        if before.get("status") != "open":
            return (f"a closed hypothesis changes in nothing (it is {before.get('status')}; "
                    f"changed: {', '.join(changed)}). {_REPAIR}")
    if kind == "goal" and before.get("after_the_fact"):
        on = after.get("on")  # an ongoing goal dropped or withdrawn states none
        if after.get("status") == "planned" or (on is not None and _day(on) >= today):
            return f"a goal recorded after the fact never reopens (changed: {', '.join(changed)}). {_REPAIR}"
    if kind == "review":
        if any(name != "status" for name in changed) or after.get("status") != "withdrawn":
            return f"a review is kept as written; a correction is a new review (changed: {', '.join(changed)})."
    return None
