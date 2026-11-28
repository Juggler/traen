"""The shoe tests' shared fixtures, for the pick job's tests and the routes and reads built on it.

From the job's tests (``test_shoe_pick_job.py``): the athlete's clock (``NOW``, Wednesday of
2026-W42) and subject, the planned weeks (``W42``, ``W42_FOUR``, ``W43``, built with ``_week`` and
``_run``), the seeding (``_seed``, ``_shoe``), a stand-in for the model (``_Client``, ``_never``),
one sweep (``_sweep``) and the reads of what it left (``_picks``, ``_jobs``, ``_session_pick``).
From the distance tests (``test_shoe_distance.py``): a Garmin run listing (``_listing``, synced with
``sync_listing``), that module's week (``WEEK``) and the self-reports (``_log``, ``_kept_report``).
From the routes' tests (``app/test_rest_repick_at_once.py``): ``_seeded``, that week job-picked, one
run confirmed, one in the athlete's own shoe and today's done.
The caller provisions the athlete; each helper enters the athlete's scope itself.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from types import SimpleNamespace

import anyio
from sqlalchemy import select

from tests.traen.activity_fixtures import garmin_listing, sync_listing
from tests.traen.plan_seed import seed_week
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.shoe_models import SessionShoe, Shoe, ShoePickJob
from traen.enums import ShoeType
from traen.llm.shoe_pick import RunKind
from traen.schemas.manual_activity import ManualActivityLog
from traen.shoes import pick_job
from traen.shoes.pick_job import ShoePickRegistry
from traen.shoes.store import set_session_shoe
from traen.sync.manual import log_manual_activity

SUBJECT = "wp45-job@example.invalid"

#: Wednesday 14 October 2026, 12:00 UTC (ISO week 2026-W42): the same calendar day in Copenhagen.
NOW = dt.datetime(2026, 10, 14, 12, 0, tzinfo=dt.timezone.utc)


def _run(session_id: str, day: str, title: str, workout: str, *, sport: str = "run") -> str:
    activity = {"run": "run", "bike": "ride"}[sport]
    return (
        f"  - id: {session_id}\n"
        f"    day: {day}\n"
        f"    sport: {sport}\n"
        f'    title: "{title}"\n'
        "    purpose: steady aerobic work\n"
        "    prescription:\n"
        "      description: as planned\n"
        "      general_info:\n"
        f'        title: "{title}"\n'
        "        purpose: steady aerobic work\n"
        f"        workout_type: {workout}\n"
        "        difficulty: 4\n"
        "      session_structure:\n"
        "        - type: segment\n"
        "          name: Main\n"
        "          intent: work\n"
        f"          activity: {activity}\n"
        "          prescription:\n"
        "            mode: time\n"
        "            time_minutes: 45\n"
    )


def _week(iso_week: str, *sessions: str) -> str:
    return f'iso_week: "{iso_week}"\nsessions:\n' + "".join(sessions)


#: Tuesday (yesterday), Wednesday (today) and a ride today in week 42; Wednesday (+7) and Thursday (+8) in 43.
W42 = _week("2026-W42", _run("s_yest000042", "tue", "Easy Run", "easy"),
            _run("s_today00042", "wed", "Easy Run", "easy"),
            _run("s_ride000042", "wed", "Endurance Ride", "endurance", sport="bike"))

W43 = _week("2026-W43", _run("s_plus700043", "wed", "Tempo Run", "tempo"),
            _run("s_plus800043", "thu", "Long Run", "long"))


def _seed(athlete_id, *weeks: str) -> None:
    with use_athlete(athlete_id):
        for week in weeks or (W42, W43):
            seed_week(week)


def _shoe(athlete_id, name: str, shoe_type: ShoeType, *, start_km: float = 0.0, warn: int | None = None) -> uuid.UUID:
    with use_athlete(athlete_id), open_session() as s:
        shoe = Shoe(name=name, shoe_type=shoe_type, starting_km=start_km, warn_at_km=warn,
                    counts_from=dt.date(2026, 10, 1))
        s.add(shoe)
        s.flush()
        return shoe.id


def _picks(athlete_id) -> dict[str, tuple]:
    with use_athlete(athlete_id), open_session() as s:
        return {p.session_id: (p.shoe_id, p.chosen_by, p.rule_row, p.content_hash)
                for p in s.execute(select(SessionShoe)).scalars()}


def _jobs(athlete_id) -> list[ShoePickJob]:
    with use_athlete(athlete_id), open_session() as s:
        rows = list(s.execute(select(ShoePickJob).order_by(ShoePickJob.created_at, ShoePickJob.id)).scalars())
        s.expunge_all()
        return rows


class _Client:
    """Stands in for AsyncAnthropic. ``answer`` maps a request to one reply (a row, or a ready reply object, or
    an exception to raise); every request is kept for inspection."""

    def __init__(self, answer):
        self._answer = answer
        self.calls: list[dict] = []
        self.messages = SimpleNamespace(parse=self._parse)

    async def _parse(self, **kwargs):
        self.calls.append(kwargs)
        reply = self._answer(kwargs)
        if isinstance(reply, BaseException):
            raise reply
        if isinstance(reply, SimpleNamespace):
            return reply
        return SimpleNamespace(parsed_output=RunKind(kind=reply), model="claude-haiku-5-5",
                               stop_reason="end_turn", usage=SimpleNamespace(input_tokens=900, output_tokens=12))

    def text(self, index: int = 0) -> str:
        call = self.calls[index]
        return json.dumps({"system": call["system"], "messages": call["messages"]}, ensure_ascii=False)


def _never(request):
    raise AssertionError("the model must not be called")


def _sweep(client) -> pick_job.SweepReport:
    return anyio.run(ShoePickRegistry(client=client).sweep_once)


def _repurpose(athlete_id, session_id: str, purpose: str) -> None:
    """Change one stored session's purpose (its content, not its title, so a matched run keeps its link)."""
    from sqlalchemy import update

    from traen.db.coach_models import PlanSession

    with use_athlete(athlete_id), open_session() as s:
        s.execute(update(PlanSession).where(PlanSession.id == session_id).values(purpose=purpose))


def _session_pick(athlete_id, session_id: str):
    from traen.shoes.store import read_pins, shown_session_picks

    with use_athlete(athlete_id), open_session() as s:
        shoes = s.execute(select(Shoe)).scalars().all()
        shown = shown_session_picks(s, [session_id], shoes=shoes, pins=read_pins(s)).get(session_id)
        return None if shown is None else (shown[0].shoe_id, shown[0].chosen_by, shown[0].rule_row)


def _run_today(athlete_id) -> str:
    """A recording of today's planned easy run, matched to it: the session is done."""
    return sync_listing(athlete_id, _listing(9200000002, "2026-10-14 06:00:00", seconds=2700.0))


#: Today (Wed), Thursday, Friday and Saturday: four easy runs in the window.
W42_FOUR = _week("2026-W42", _run("s_today00042", "wed", "Easy Run", "easy"),
                 _run("s_thu0000042", "thu", "Easy Run", "easy"),
                 _run("s_fri0000042", "fri", "Easy Run", "easy"),
                 _run("s_sat0000042", "sat", "Easy Run", "easy"))


def _test_run(session_id: str, day: str) -> str:
    return _run(session_id, day, "Threshold Test", "test").replace(
        "        workout_type: test\n", "        workout_type: test\n        test_protocol_id: threshold_pace_20min\n")


def _run_session(session_id: str, day: str, title: str, workout: str, minutes: float) -> str:
    return (
        f"  - id: {session_id}\n"
        f"    day: {day}\n"
        "    sport: run\n"
        f'    title: "{title}"\n'
        "    purpose: a run\n"
        "    prescription:\n"
        "      description: a run\n"
        "      general_info:\n"
        f'        title: "{title}"\n'
        "        purpose: a run\n"
        f"        workout_type: {workout}\n"
        f"        estimated_duration_minutes: {minutes}\n"
        "        difficulty: 4\n"
        "      session_structure:\n"
        "        - type: segment\n"
        "          name: Run\n"
        "          intent: work\n"
        "          activity: run\n"
        "          prescription:\n"
        "            mode: time\n"
        f"            time_minutes: {minutes - 5}\n"
    )


#: Monday's easy run and Tuesday's tempo run of week 42.
WEEK = 'iso_week: "2026-W42"\nsessions:\n' + _run_session("s_easy000042", "mon", "Easy Run", "easy", 50.0) \
    + _run_session("s_tempo00042", "tue", "Tempo Run", "tempo", 50.0)


def _listing(activity_id: int, start_gmt: str, *, type_key: str = "running", seconds: float = 3000.0,
             distance_m: float | None = 9000.0) -> dict:
    """A 50-minute watch run's listing row (``activity_fixtures.garmin_listing``)."""
    return garmin_listing(activity_id, start_gmt, type_key=type_key, seconds=seconds, name="Copenhagen Running",
                          distance_m=distance_m, avg_hr=140.0)


def _log(athlete_id, day: dt.date, *, minutes: int = 50, km: float | None = None,
         start: dt.time | None = None) -> str:
    with use_athlete(athlete_id), open_session() as s:
        return log_manual_activity(s, ManualActivityLog(
            sport="run", title="Run", date=day, duration_minutes=minutes, distance_km=km, start_time=start,
            source="mcp",
        ), allow_duplicate=True).activity_key


def _kept_report(athlete_id, *, distinct: bool = False) -> str:
    """A time-less 60-minute self-report: a 20-minute watch run on its day does not corroborate it, so the
    sync keeps both (``traen.sync.supersession``) unless the athlete said it was a separate session."""
    with use_athlete(athlete_id), open_session() as s:
        return log_manual_activity(s, ManualActivityLog(
            sport="run", title="Run", date=dt.date(2026, 10, 13), duration_minutes=60, distance_km=10.0,
            source="mcp", confirmed_distinct=distinct,
        ), allow_duplicate=True).activity_key


def _seeded(athlete_id):
    """Four easy runs this week and a tempo run next Wednesday (five in the window), each job-picked; the
    Thursday run confirmed by the athlete, the Saturday run in the athlete's own shoe, today's run done."""
    _seed(athlete_id, W42_FOUR, W43)
    shoes = {"daily": _shoe(athlete_id, "Grey pair", ShoeType.DAILY),
             "cushion": _shoe(athlete_id, "Soft pair", ShoeType.MAX_CUSHION),
             "race": _shoe(athlete_id, "Fast pair", ShoeType.RACE)}
    _sweep(_Client(lambda request: "tempo" if "Tempo" in request["messages"][0]["content"] else "easy"))
    with use_athlete(athlete_id), open_session() as s:
        set_session_shoe(s, "s_thu0000042", shoes["cushion"])  # confirmed
        set_session_shoe(s, "s_sat0000042", shoes["daily"])  # the athlete's own
    _run_today(athlete_id)  # done in the job-picked cushion pair
    return shoes
