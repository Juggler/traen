"""The ``activity_detail`` and ``plan_compare`` reads, beside the session toolkit's.

Here rather than in the tool modules so that a caller below the adapter (``traen db
retransform --dry-run``) never imports ``traen.app`` (the core does not reach up into the
adapter). Each callable takes the session the caller already holds, inside the athlete
scope, and returns exactly the dict the corresponding tool returns — the tools call these
same functions.

- ``activity_detail(session, activity_key)`` — deterministic for given rows:
  every field comes off the stored result, its splits, its stream and its
  post-session record, except ``interval_adherence``, which compares the activity
  with the session its week's matching gives it on the activity's own day and
  anchors; the efficiency baseline too is computed against the activity's own
  date, not the clock.
- ``plan_compare(session, iso_week, as_of)`` — deterministic ONLY with the
  athlete day pinned: the execution report's status ladder (today / planned /
  missed) reads ``as_of``, and its threshold and zone context resolve a pipeline
  horizon that defaults to the athlete's today. The tool therefore passes the
  day it reads on as ``as_of`` and this read hands that day to every
  clock-reading call.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy.orm import Session

__all__ = ["activity_detail", "plan_compare"]


def activity_detail(session: Session, *, activity_key: str) -> dict[str, Any]:
    """The ``activity_detail`` payload for one durable key (or a result-id handle).

    The envelope as the tool publishes it (``activity_view.published_detail``: one
    handle, one load), with sparse metrics dropped the way the tool drops them
    (presence = observed or derived), so this result IS the tool's result.
    The resolver still takes the id prefix the CLI prints; the refusal names only the
    key, the one handle the tools publish.
    """
    from traen.analytics.activity_view import activity_detail_view, published_detail, resolve_activity
    from traen.interactions.store import latest_comments
    from traen.plan.session_read import CoachReadError

    activity = resolve_activity(session, activity_key)
    if activity is None:
        raise CoachReadError(
            f"activity {activity_key!r} not found (or ambiguous) — pass the "
            "`activity_key` from recent_activities or week_review"
        )
    detail = published_detail(activity_detail_view(activity, session, comments=latest_comments))
    return {key: value for key, value in detail.items() if value not in (None, [], {})}


def plan_compare(session: Session, *, iso_week: str, as_of: str) -> dict[str, Any]:
    """The ``plan_compare`` payload for one week, as of one athlete day (ISO date).

    Every clock the report reads is pinned to ``as_of``: the status ladder, and
    the threshold and zone context it would otherwise resolve for today (the
    pipeline horizon inside ``build_threshold_dict`` / ``get_current_training_zones``
    defaults to the athlete's today) — so a later read of the same day is the same
    read, whatever anchor landed in between.
    """
    from traen.analytics.execution import build_week_execution_report
    from traen.analytics.zones_view import build_threshold_dict, get_current_training_zones, to_resolver_dict

    day = dt.date.fromisoformat(as_of)
    report = build_week_execution_report(
        session,
        iso_week,
        as_of=day,
        metrics=build_threshold_dict(session, as_of=day),
        zone_sets=to_resolver_dict(get_current_training_zones(session, as_of=day)),
    )
    return report.model_dump(mode="json", exclude_none=True)
