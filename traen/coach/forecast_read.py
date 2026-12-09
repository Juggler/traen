"""``training_forecast``'s DB-backed entry: the seed state, the anchors and the planned sessions
with a ``put_sessions`` payload laid over them (:func:`traen.coach.draft.overlay`, writing
nothing), handed to the forecast's pure assembler (``traen.analytics.forecast.projection``).

It sits above the analytics for the reason :mod:`traen.coach.audit_read` gives, and apart from it
because the forecast seeds from the load model (``traen.analytics.load``), which the audit's code
may not import (``audit-no-acwr``).
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.commitment_view import occurrences_for
from traen.analytics.executed_sessions import executed_session_ids
from traen.analytics.forecast.models import ForecastResult
from traen.analytics.forecast.projection import anchor_day_inputs, assemble_forecast, forecast_anchor_uses
from traen.analytics.load import seed_state, sport_seed_states
from traen.analytics.zones_view import day_inputs
from traen.coach.draft import overlay
from traen.db.models import ActivityResult
from traen.schemas.plan_sessions import PlanDraft


def build_forecast(
    session: Session,
    *,
    anchor_date: dt.date,
    draft: PlanDraft | None = None,
) -> ForecastResult:
    """DB-backed entry: the seed state, all sports' and each sport's (the rule the ``fitness``
    table's per-sport columns follow, ``sport_seed_states``), the anchors, the planned
    sessions from ``anchor_date`` with ``draft`` laid over them (writing nothing), the load
    executed so far this week, and the standing commitments' occurrences up to the horizon;
    then assemble.

    A seed has no warm-up: in the first 7 days of a sport's history, where the ``fitness``
    table's columns for it are still NULL (``compute_load_curve``'s ``warmup_days``), its seed is
    the state advanced from zero over those days, as the all-sport seed is in the athlete's first
    7, and the forecast projects from it.

    Of today's sessions, those the week summary's matcher (``executed_session_ids``, the
    read ``week_review`` gives) finds no activity for are due: projected on today, on the
    anchor day's own set (``zones_view.day_inputs``), as a write stores them. A done one is
    in the seed already (:func:`anchor_day_inputs`).

    Raises :class:`traen.coach.draft.DraftRefused` (a ``ValueError``) for a draft that
    cannot be laid over the plan."""
    inputs = day_inputs(session, as_of=anchor_date)
    profile, zone_sets = inputs.later
    plan = overlay(session, draft, first=anchor_date, last=None, anchors=inputs,
                   read_executed=lambda candidates: executed_session_ids(session, candidates))
    sessions = [(o.date, o.session) for o in plan.sessions if o.date > anchor_date]

    activities = list(session.execute(select(ActivityResult)).scalars().all())
    seed_ctl, seed_atl = seed_state(activities, anchor_date)
    due_today, executed_this_week = anchor_day_inputs(
        session, anchor_date, [o.session for o in plan.sessions if o.date == anchor_date], activities,
    )

    # The occurrences up to the horizon the assembler will use (the last planned
    # session), never over every stored day.
    horizon = max((day for day, _ in sessions), default=anchor_date)
    occurrences = occurrences_for(session, start=anchor_date, end=horizon)

    return assemble_forecast(
        anchor_date=anchor_date, seed_ctl=seed_ctl, seed_atl=seed_atl,
        profile=profile, zone_sets=zone_sets, sessions=sessions, occurrences=occurrences,
        due_today=due_today, executed_this_week=executed_this_week,
        anchors=forecast_anchor_uses(session, anchor_date), day_inputs=inputs,
        sport_seeds={sport.value: seed for sport, seed in sport_seed_states(activities, anchor_date).items()},
    )
