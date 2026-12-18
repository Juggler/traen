"""One planned session's minutes and load, read on every surface that shows them.

A changed prescription reaches the write's answer (``put_sessions``' dose), the draft that previews
it (``plan_audit`` with a draft), the brief, the plan reads, ``week_review``, the forecast, the query
snapshot, the session's prediction record and the dashboard's Today, Calendar, grid and Session
pages, each on its own path. Static checks prove each can reach the number; this proves they read one
meaning. One week, written through the handler ``/mcp`` runs and read through it and the app's routes:

- **The fact.** A run written for today as 6 km at 90 % of threshold pace, then rewritten as 8 km. Its
  distance is prescribed, so its minutes hang on the pace anchor as its load does: 8000 m at
  0.9 x 4.0 m/s is 37.0 min, and 0.617 h x 0.9^2 x 100 = 50.0 (TSS = hours x IF^2 x 100, Friel 2009).
- **A day boundary.** The athlete's calendar is New York and the clock 22:00 there, already Thursday
  in UTC: the run is today's on every surface that dates it, and the write took it (a session before
  today is refused).
- **Missing evidence.** A 1,500 m swim with no CSS on record: nothing can time it. The write stores the
  partial sum of its timed bouts, none, and names the step it left untimed (``minutes_to_store``,
  ``untimed_steps``); its load estimate is ``no_duration``. A surface states it unknown, or prints the
  stored partial sum; none claims a time or a load for it.

Each assertion names the surface and the field it read, so a failure says which one drifted. The
anchor, the sessions and the athlete are invented.
"""

from __future__ import annotations

import datetime as dt
import json
from zoneinfo import ZoneInfo

import pytest
import time_machine
from fastapi.testclient import TestClient

from tests.traen.analytics.prescription.builders import seg, session_dict
from tests.traen.candidate_fixtures import add_candidate
from tests.traen.mcp_calls import mcp_call
from traen.app.server import build_app
from traen.coach.athlete import set_athlete_timezone
from traen.coach.write.revisions import latest_revision_prediction
from traen.db.context import use_athlete
from traen.db.models import AnchorId, AnchorSport
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject

SUBJECT = "one-meaning-dose@example.invalid"
#: Wednesday 14 October 2026 (2026-W42), 22:00 in New York: 02:00 on Thursday in UTC.
CLOCK = dt.datetime(2026, 10, 14, 22, 0, tzinfo=ZoneInfo("America/New_York"))
WEEK = "2026-W42"
RUN, SWIM = "s_omdose0001", "s_omdose0002"
THRESHOLD_SPEED = 4.0  # m/s

#: The rewritten run's one meaning: 8 km at 90 % of the pace, to the tenth the write stores.
MINUTES = round(8000 / (0.9 * THRESHOLD_SPEED) / 60, 1)
LOAD = round(MINUTES / 60 * 0.9**2 * 100, 1)


def _run(metres: int) -> str:
    return json.dumps(session_dict("run", "threshold", seg(m=metres, pct=90), sid=RUN, day="2026-10-14",
                                   title="Tempo run"))


_SWIM = json.dumps(session_dict("swim", "aerobic_endurance", seg(m=1500, name="main"), sid=SWIM, day="2026-10-17",
                                title="Steady swim"))


def _tool(name: str, args: dict) -> dict:
    with use_subject(SUBJECT):
        return mcp_call(SUBJECT, name, args, clock=CLOCK)


def _tsv(text: str) -> list[dict[str, str]]:
    header, *rows = text.splitlines()
    return [dict(zip(header.split("\t"), row.split("\t"), strict=True)) for row in rows]


def _row(text: str, **match: str) -> dict[str, str]:
    (row,) = [r for r in _tsv(text) if all(r.get(k) == v for k, v in match.items())]
    return row


def _line(lines: list[str], start: str) -> str:
    (line,) = [line for line in lines if line.startswith(start)]
    return line


def _agree(expected: object, **surfaces: object) -> None:
    """Every surface reads ``expected``; a failure names each that drifted and what it read."""
    drifted = {surface: read for surface, read in surfaces.items() if read != expected}
    assert not drifted, f"expected {expected!r} on every surface; drifted: {drifted}"


@pytest.fixture
def week(monkeypatch) -> dict:
    """The week written and read: the run and the swim created, a draft of the 8 km run audited, the
    run rewritten, then every surface read under the one clock."""
    aid = provision_user(SUBJECT)
    with use_athlete(aid), open_session() as s:
        set_athlete_timezone(s, "America/New_York")
        add_candidate(s, AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE, THRESHOLD_SPEED, "m/s", dt.date(2026, 9, 23))
        s.commit()
    created = _tool("put_sessions", {"items": [{"session_yaml": _run(6000), "base_revision": "new"},
                                               {"session_yaml": _SWIM, "base_revision": "new"}], "reason": "seed"})
    token = _tool("plan_session", {"session_id": RUN})["base_revision"]
    read: dict = {"created": created, "draft": _tool("plan_audit", {"draft": {"items": [_run(8000)]}})}
    read["written"] = _tool("put_sessions", {"items": [{"session_yaml": _run(8000), "base_revision": token}],
                                             "reason": "longer tempo"})
    read |= {
        "plan_session": _tool("plan_session", {"session_id": RUN}),
        "plan_week": _tool("plan_week", {}),
        "plan_audit": _tool("plan_audit", {}),
        "plan_brief": _tool("plan_brief", {}),
        "training_forecast": _tool("training_forecast", {}),
        "week_review": _tool("week_review", {}),
        "query": _tool("query_training_data", {"sql": "SELECT session_id, planned_min FROM planned_sessions"}),
    }
    with use_athlete(aid), open_session() as s:
        read["prediction"] = {sid: latest_revision_prediction(s, sid) for sid in (RUN, SWIM)}
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with time_machine.travel(CLOCK, tick=False), TestClient(build_app()) as client:
        read["today"] = client.get("/api/today").json()["plan"]
        read["calendar"] = client.get("/api/plan/weeks").json()
        read["grid"] = client.get("/api/plan/grid").json()
        read["session"] = {sid: client.get(f"/api/plan/sessions/{sid}").json() for sid in (RUN, SWIM)}
    return read


def _dashboard_sessions(read: dict) -> dict[str, dict[str, dict]]:
    """Each dashboard page's session entries, by page, then by session id."""
    (grid_week,) = [w for w in read["grid"]["weeks"] if w["iso_week"] == WEEK]
    return {
        "Today (weeks[0].sessions)": {s["id"]: s for s in read["today"]["weeks"][0]["sessions"]},
        "Calendar (weeks[0].sessions)": {s["id"]: s for s in read["calendar"]["weeks"][0]["sessions"]},
        "grid (weeks[].sessions)": {s["id"]: s for s in grid_week["sessions"]},
        "Session page": read["session"],
    }


def test_the_rewritten_run_reads_one_minutes_and_one_load_on_every_surface(week):
    """37.0 min and 50.0 load wherever the run's minutes or load are shown, to each surface's own
    rounding (the dose, the brief and week_review print whole numbers), and today's on every surface
    that dates it although UTC is a day ahead."""
    assert (MINUTES, LOAD) == (37.0, 50.0)
    dose = week["written"]["dose"]
    (dose_week,) = dose["weeks"]
    brief = week["plan_brief"]["brief"].splitlines()
    (grid_week,) = [w for w in week["grid"]["weeks"] if w["iso_week"] == WEEK]
    prediction = week["prediction"][RUN]
    dashboard = _dashboard_sessions(week)

    # The write's answer opens with what it changed: 6 km at the pace was 27.8 min, printed whole.
    assert _line(dose["changed"], f"{WEEK} run:").startswith(f"{WEEK} run: planned 28 → 37 min (+9)")
    day = f"Wed 2026-10-14 run {MINUTES:g} hard = {MINUTES:g} min, load {LOAD:g}"
    _agree(day, **{
        "put_sessions answer: dose.weeks[].days": _line(dose_week["days"], "Wed 2026-10-14"),
        "plan_brief: the dose's day line": _line(brief, "Wed 2026-10-14"),
    })

    _agree(MINUTES, **{
        "plan_session: general_info.estimated_duration_minutes":
            float(week["plan_session"]["session_yaml"].split("estimated_duration_minutes: ")[1].split()[0]),
        "plan_audit (draft): ramp.sports[run].planned_minutes":
            _row_of(week["draft"], "run")["planned_minutes"],
        "plan_audit (stored): ramp.sports[run].planned_minutes":
            _row_of(week["plan_audit"], "run")["planned_minutes"],
        "week_review: planned.sessions[].duration_minutes":
            _planned(week["week_review"], RUN)["duration_minutes"],
        "query_training_data: planned_sessions.planned_min":
            dict(week["query"]["rows"])[RUN],
        "prediction record: analysis.minutes": prediction["analysis"]["minutes"],
        **{f"{page}: duration_min": sessions[RUN]["duration_min"] for page, sessions in dashboard.items()},
        "grid: weeks[].figures.planned_minutes (the swim adds none)": grid_week["figures"]["planned_minutes"],
    })
    _agree(f"{MINUTES:g}", **{
        "put_sessions answer: dose sports[run].planned_min": _row(dose_week["sports"], sport="run")["planned_min"],
        "plan_brief: sports[run].planned_min": _brief_sports_row(brief, "run")["planned_min"],
        "week_review: totals.by_sport[run].planned_min":
            _row(week["week_review"]["totals"]["by_sport"], sport="run")["planned_min"],
        "plan_week: sessions[].minutes": _row(week["plan_week"]["sessions"], session_id=RUN)["minutes"],
    })

    _agree(LOAD, **{
        "plan_audit (draft): ramp.sports[run].planned_tss": _row_of(week["draft"], "run")["planned_tss"],
        "plan_audit (stored): ramp.sports[run].planned_tss": _row_of(week["plan_audit"], "run")["planned_tss"],
        "training_forecast: sports[run].planned_tss":
            float(_row(week["training_forecast"]["sports"], sport="run")["planned_tss"]),
        "prediction record: load.tss": prediction["load"]["tss"],
        "grid: weeks[].session_loads[run].planned": grid_week["session_loads"][RUN]["planned"],
        "grid: weeks[].figures.planned_tss": grid_week["figures"]["planned_tss"],
    })
    _agree(f"{LOAD:g} (pace)", **{
        "put_sessions answer: dose sports[run].planned_load": _row(dose_week["sports"], sport="run")["planned_load"],
        "plan_brief: sports[run].planned_load": _brief_sports_row(brief, "run")["planned_load"],
        "week_review: totals.by_sport[run].planned_load":
            _row(week["week_review"]["totals"]["by_sport"], sport="run")["planned_load"],
    })

    # The day boundary: today's, on every surface that dates it by status.
    _agree("today", **{
        "week_review: planned.sessions[].status": _planned(week["week_review"], RUN)["status"],
        **{f"{page}: status": sessions[RUN]["status"] for page, sessions in dashboard.items()},
    })
    _agree("2026-10-14", **{
        "put_sessions answer: sessions[].date": week["written"]["sessions"][0]["date"],
        "Today: today": week["today"]["today"],
        "Session page: today": week["session"][RUN]["today"],
        "week_review: the week's athlete today (execution_flags.as_of)":
            week["week_review"]["execution_flags"]["as_of"],
    })


def test_a_swim_nothing_can_time_is_never_given_a_time_or_a_load(week):
    """No CSS, 1,500 m: the write names the step it left untimed and stores the partial sum (none); the
    prediction and the estimates call it ``no_duration``; the dose's day line prints it unknown (``?``),
    as the dose's module docstring says, never ``0 min``; the dashboard shows no time (the screen reads a
    missing or zero duration as "not timed in the plan", ``SessionRow.svelte``); the tables print the
    stored partial sum, the figure the write named untimed. No surface claims a load above nothing."""
    (outcome,) = [o for o in week["created"]["sessions"] if o["session_id"] == SWIM]
    assert outcome["untimed_steps"] == ["main"]
    prediction = week["prediction"][SWIM]
    assert "no_duration" in prediction["load"]["basis"] and prediction["analysis"]["minutes"] == 0.0

    (dose_week,) = week["written"]["dose"]["weeks"]
    brief = week["plan_brief"]["brief"].splitlines()
    _agree("Sat 2026-10-17 swim ? easy = ?, load ?", **{
        "put_sessions answer: dose.weeks[].days": _line(dose_week["days"], "Sat 2026-10-17"),
        "plan_brief: the dose's day line": _line(brief, "Sat 2026-10-17"),
    })
    assert "no_duration 1" in dose_week["week"], "put_sessions answer: dose.weeks[].week"
    for surface, notes in (("plan_audit: weeks[].notes", week["plan_audit"]["weeks"][0]["notes"]),
                           ("training_forecast: notes", week["training_forecast"]["notes"])):
        assert any("Steady swim (no_duration" in note for note in notes), surface

    _agree(None, **{f"{page}: duration_min": sessions[SWIM]["duration_min"]
                    for page, sessions in _dashboard_sessions(week).items()})
    _agree(0.0, **{
        "plan_session (the stored partial sum)": 0.0,  # the reference: minutes_to_store's partial sum
        "week_review: planned.sessions[].duration_minutes": _planned(week["week_review"], SWIM)["duration_minutes"],
        "query_training_data: planned_sessions.planned_min": dict(week["query"]["rows"])[SWIM],
        "plan_week: sessions[].minutes": float(_row(week["plan_week"]["sessions"], session_id=SWIM)["minutes"]),
        "prediction record: load.tss": prediction["load"]["tss"],
    })


def _row_of(audit: dict, sport: str) -> dict:
    (week_audit,) = audit["weeks"]
    (row,) = [r for r in week_audit["ramp"]["sports"] if r["sport"] == sport]
    return row


def _planned(review: dict, sid: str) -> dict:
    (entry,) = [p for p in review["planned"]["sessions"] if p["session_id"] == sid]
    return entry


def _brief_sports_row(brief: list[str], sport: str) -> dict[str, str]:
    """This week's sports row in the brief, under the column names it prints once."""
    header = next(i for i, line in enumerate(brief) if line.startswith("sport\tsessions\t"))
    columns = brief[header].split("\t")
    row = next(line for line in brief[header + 1:] if line.startswith(f"{sport}\t"))
    return dict(zip(columns, row.split("\t"), strict=True))
