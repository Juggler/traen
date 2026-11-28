"""Multi-tenancy (step 2b): RLS scopes every read/write to the current athlete.

The app never writes ``WHERE athlete_id`` — ``session_scope`` stamps
``app.athlete_id`` from the ``use_athlete`` context and Postgres RLS does the
rest. These tests prove two athletes can hold the *same* natural keys
(``iso_week`` / ``slug``) and never see each other's rows.
"""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import select

from tests.traen.plan_rows import macro_row
from traen.db.coach import seed_athlete
from traen.db.coach_models import CoachMeta, PlanSession, PlanWeek
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.identity import Athlete
from traen.db.models import METRIC_ATTRIBUTES, WellnessMetric, WellnessObservation, WellnessStatus
from traen.db.scoped import get_week
from traen.db.session import get_engine, session_scope

OTHER = uuid.UUID("00000000-0000-0000-0000-0000000000bb")


def _seed_other_athlete(engine) -> None:
    """Create a second athlete and its coach_meta (as conftest seeds the default)."""
    with use_athlete(OTHER):
        with session_scope(engine) as s:
            if s.get(Athlete, OTHER) is None:
                s.add(Athlete(id=OTHER, name="other"))
        seed_athlete(engine)  # seeds OTHER's coach_meta (context is OTHER)


def test_same_iso_week_isolated_per_athlete():
    engine = get_engine()
    try:
        _seed_other_athlete(engine)

        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            s.add(PlanWeek(iso_week="2026-W40", notes="default", revision=1))
        with use_athlete(OTHER), session_scope(engine) as s:
            s.add(PlanWeek(iso_week="2026-W40", notes="other", revision=1))

        # Each athlete sees exactly one 2026-W40 — its own.
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            assert get_week(s, "2026-W40").notes == "default"
            assert len(s.execute(select(PlanWeek)).scalars().all()) == 1
        with use_athlete(OTHER), session_scope(engine) as s:
            assert get_week(s, "2026-W40").notes == "other"
            assert len(s.execute(select(PlanWeek)).scalars().all()) == 1
    finally:
        engine.dispose()


def test_same_session_id_isolated_per_athlete():
    """Two athletes can hold a plan session with the *same* id — the PK is
    composite (athlete_id, id), not the globally-unique id it used to be, so the
    second athlete's insert no longer collides (e.g. the same legacy coach.db
    cut over twice, or a reused stable id)."""
    engine = get_engine()
    try:
        _seed_other_athlete(engine)
        sid = "s_aaaaaaaaaa"
        for aid, label in ((DEFAULT_ATHLETE_ID, "default"), (OTHER, "other")):
            with use_athlete(aid), session_scope(engine) as s:
                s.add(PlanWeek(iso_week="2026-W41", notes=label, revision=1))
                s.flush()  # the session's composite FK points at this week
                s.add(PlanSession(id=sid, iso_week="2026-W41", ordinal=0,
                                  title=label, prescription={}, revision=1))

        # Each athlete sees exactly one s_aaaaaaaaaa — its own.
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            assert [r.title for r in s.execute(select(PlanSession)).scalars()] == ["default"]
        with use_athlete(OTHER), session_scope(engine) as s:
            assert [r.title for r in s.execute(select(PlanSession)).scalars()] == ["other"]
    finally:
        engine.dispose()


def test_same_wellness_date_metric_isolated_per_athlete():
    """Two athletes can hold the same (date, metric) wellness row — the unique
    key is (athlete_id, date, metric), so one athlete's sync can't collide with
    another athlete's identical (date, metric) that RLS hides from its SELECT."""
    engine = get_engine()
    try:
        _seed_other_athlete(engine)
        d, metric = date(2026, 7, 1), WellnessMetric.RESTING_HR
        unit, source_kind, evidence_tier = METRIC_ATTRIBUTES[metric]
        for aid, value in ((DEFAULT_ATHLETE_ID, 48.0), (OTHER, 55.0)):
            with use_athlete(aid), session_scope(engine) as s:
                s.add(WellnessObservation(
                    date=d, metric=metric, status=WellnessStatus.OBSERVED, value=value,
                    unit=unit, source_kind=source_kind, evidence_tier=evidence_tier,
                    quality={}, source_endpoint="test",
                ))

        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            assert [r.value for r in s.execute(select(WellnessObservation)).scalars()] == [48.0]
        with use_athlete(OTHER), session_scope(engine) as s:
            assert [r.value for r in s.execute(select(WellnessObservation)).scalars()] == [55.0]
    finally:
        engine.dispose()


def test_coach_meta_and_macro_are_per_athlete():
    engine = get_engine()
    try:
        _seed_other_athlete(engine)

        # Each athlete has its own coach_meta singleton; changing one is invisible
        # to the other.
        with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as s:
            s.execute(select(CoachMeta)).scalar_one().change_seq = 5
        with use_athlete(OTHER), session_scope(engine) as s:
            assert s.execute(select(CoachMeta)).scalar_one().change_seq == 0  # untouched
            assert macro_row(s) is None  # OTHER authored no macro
    finally:
        engine.dispose()
