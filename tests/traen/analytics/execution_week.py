"""One planned week and what was done in it, as the execution report's tests seed them.

``write_plan_week`` imports a week's text the raw way (``plan_import``: no predictions, no write
ids), so a test issues its own predictions; ``link_for`` is the id a synced activity links to;
``seed_activity`` stores a done activity; ``week_report`` reads the report back. Made-up rows only.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from tests.traen.activity_fixtures import add_activity
from traen.analytics.execution import build_week_execution_report
from traen.db.models import ActivitySplit
from traen.db.session import get_engine, open_session, session_scope
from traen.enums import SportType


def week_report(iso_week: str) -> dict:
    """The week's report as JSON, without the per-bout tables (one session's entry has them)."""
    with open_session() as s:
        return build_week_execution_report(s, iso_week).model_dump(
            mode="json", exclude={"sessions": {"__all__": {"bouts"}}},
        )


#: The week ``PLAN_WEEK_YAML`` plans: Monday 2026-06-08 to Sunday 06-14.
ISO_WEEK = "2026-W24"


#: A threshold run on Monday and an endurance ride on Wednesday.
PLAN_WEEK_YAML = """\
iso_week: "2026-W24"
sessions:
  - id: s_cmp0000001
    day: mon
    sport: run
    title: 3x4min Threshold
    purpose: threshold development
    prescription:
      description: 3x4min at threshold intensity.
      general_info:
        title: 3x4min
        purpose: threshold
        workout_type: threshold
        estimated_duration_minutes: 55.0
        difficulty: 7
      session_structure:
        - type: segment
          name: Warm-up
          intent: warmup
          activity: run
          prescription:
            mode: time
            time_minutes: 15.0
        - type: repeat
          name: 3x4min
          intent: work
          repeat:
            count: 3
          children:
            - type: segment
              name: 4min hard
              intent: work
              activity: run
              prescription:
                mode: time
                time_minutes: 4.0
              targets:
                intensity:
                  percent: 100.0
                  of: threshold_pace
            - type: segment
              name: 2min jog
              intent: recovery
              activity: jog
              prescription:
                mode: time
                time_minutes: 2.0
              recovery:
                style: jog
  - id: s_cmp0000002
    day: wed
    sport: bike
    title: Z2 Endurance Ride
    purpose: aerobic base
    prescription:
      description: Long aerobic ride.
      general_info:
        title: Z2 Ride
        purpose: aerobic base
        workout_type: endurance
        estimated_duration_minutes: 90.0
        difficulty: 4
      session_structure:
        - type: segment
          name: Steady Z2
          intent: work
          activity: ride
          prescription:
            mode: time
            time_minutes: 80.0
          targets:
            intensity:
              zone: Z2
              of: ftp
"""


def write_plan_week(data_root: Path, iso_week: str, yaml_text: str) -> None:
    """Write the week text under ``data_root/plan`` and import it into the database the CLI reads."""
    from tests.traen.plan_import import import_files
    from traen.db.coach import seed_athlete
    from traen.db.session import get_engine

    weeks = data_root / "plan" / "weeks"
    weeks.mkdir(parents=True, exist_ok=True)
    (weeks / f"{iso_week}.yaml").write_text(yaml_text, encoding="utf-8")
    seed_athlete(get_engine())  # the default athlete + its coach_meta; the schema is at head
    import_files(get_engine(), data_root / "plan", allow_empty=True)


def link_for(iso_week: str, yaml_text: str, *, sport: str) -> str:
    """The link the sync stores for the fixture's ``sport`` session: its ``s_`` id."""
    import yaml as _yaml

    from traen.plan.match_source import planned_session_to_dict
    from traen.plan.schema import WeekFile

    wf = WeekFile.model_validate(_yaml.safe_load(yaml_text))
    for s in wf.sessions:
        if s.sport == sport:
            return planned_session_to_dict(iso_week, s)["id"]
    raise AssertionError(f"no {sport} session in fixture")


def seed_activity(
    *,
    started_at: datetime,
    sport: SportType,
    planned_session_id: str | None,
    duration_minutes: int = 55,
    interval_analysis: dict | None = None,
    interval_adherence: dict | None = None,
    interval_summary: str | None = None,
    zone_distribution: dict | None = None,
    power_zone_distribution: dict | None = None,
    provider: str = "garmin",
    generated_by: str = "test",
    distance_km: float | None = 9.0,
    splits: list[dict] | None = None,
) -> str:
    engine = get_engine()
    with session_scope(engine) as session:
        act = add_activity(
            session, started_at, sport=sport, minutes=duration_minutes, provider=provider,
            generated_by=generated_by, distance_km=distance_km, load_score=80.0,
            data_tier="full" if provider == "garmin" else "manual", planned_session_id=planned_session_id,
            interval_analysis=interval_analysis, interval_adherence=interval_adherence,
            interval_summary=interval_summary, zone_distribution=zone_distribution,
            power_zone_distribution=power_zone_distribution,
        )
        for order, lap in enumerate(splits or [], start=1):
            session.add(
                ActivitySplit(
                    activity_result_id=act.id,
                    split_order=order,
                    lap_trigger="manual",
                    **lap,
                )
            )
        session.flush()
        return str(act.id)
