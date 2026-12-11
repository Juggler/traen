"""The measured-data brief of one athlete (`athlete_overview`, run through `traen tool`).

What it must carry (the threshold pipeline's FTP, the volume and load history, the
wellness series, every recent session), what it must never carry (the declared
profile and plan, the athlete's own words), that it never writes, and that
the character budget is a hard ceiling.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid

import pytest
from typer.testing import CliRunner

from scripts.harness import domain_rules
from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from traen.cli import app
from traen.db.coach_models import PlanMacro
from traen.db.context import use_athlete
from traen.db.identity import Athlete
from traen.db.interactions_models import Answer, Question, SessionComment
from traen.db.models import (
    METRIC_ATTRIBUTES,
    ActivityResult,
    AnchorId,
    AnchorSport,
    ProtocolQuality,
    WellnessMetric,
    WellnessObservation,
    WellnessStatus,
)
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import LoadBasis, SportType
from traen.timezone import athlete_today

runner = CliRunner()

SUBJECT = "overview@example.com"

#: Text that lives ONLY in places the overview must never read. Any of them in the
#: output means a forbidden source leaked into the brief.
FORBIDDEN = {
    "profile": "PROFILE-SENTINEL-2b9c",
    "goal": "GOAL-SENTINEL-c41d",
    "answer": "ANSWER-SENTINEL-9e02",
    "comment": "COMMENT-SENTINEL-55aa",
    "note": "NOTE-SENTINEL-d00f",
    # The declared profile's one field that moved onto the athlete (`athletes.sex`, the MCP
    # pivot's D2): the brief reads the athlete row for its timezone, never this column.
    "sex": "SEX-SENTINEL-61e4",
}


def _activity(s, *, sport: SportType, start: dt.datetime, minutes: int, km: float | None = None,
              load: float = 40.0, provider: str = "garmin", **fields) -> ActivityResult:
    return add_activity(s, start, sport=sport, minutes=minutes, provider=provider, processed=False,
                        generated_by="test", distance_km=km, load_score=load, **fields)


def _seed(athlete: uuid.UUID, *, days: int = 120, ftp_age: int = 10) -> None:
    with use_athlete(athlete), open_session() as s:
        today = athlete_today()
        for back in range(days):
            day = today - dt.timedelta(days=back)
            at = dt.datetime.combine(day, dt.time(10, 0), tzinfo=dt.timezone.utc)
            _activity(
                s, sport=SportType.BIKE, start=at, minutes=60, km=30.0, load=55.0, avg_hr=135, max_hr=160,
                avg_power=200, weighted_power=215, intensity_ratio=0.74, load_basis=LoadBasis.POWER,
                interval_summary="Bike: 10 min WU, 3x10 min @260w, P. 3:00",
                session_intent={"primary": "tempo", "structure": "short_intervals"},
                zone_distribution={"Z1": 20.0, "Z2": 30.0, "Z3": 10.0},
                power_zone_distribution={"Z1": 10.0, "Z2": 35.0, "Z4": 15.0},
                intensity_histogram={"metric": "power", "unit": "watts", "bin_width": 5,
                                     "bins": {"<50": 200, "200": 1800, "300": 600}},
                peak_power_20min=270, peak_power_5min=310,
            )
            if back % 2 == 0:
                _activity(
                    s, sport=SportType.RUN, start=at + dt.timedelta(hours=6), minutes=45, km=8.5, load=45.0,
                    avg_hr=150, max_hr=172, intensity_ratio=0.8, load_basis=LoadBasis.PACE,
                    rpe=7, athlete_notes=FORBIDDEN["note"],
                )
            if back % 7 == 3:
                _activity(s, sport=SportType.SWIM, start=at + dt.timedelta(hours=8), minutes=60, km=2.5, load=30.0,
                          load_basis=LoadBasis.CSS, data_tier="volume_only")
            if back % 7 == 5:
                _activity(
                    s, sport=SportType.STRENGTH, start=at + dt.timedelta(hours=2), minutes=30, load=15.0,
                    provider="manual", load_basis=LoadBasis.PLANNED, data_tier="manual",
                    strength_sets=[
                        {"title": "Heel raise", "actual_reps": 8, "actual_load": 28.0, "load_unit": "kg",
                         "side": "each_side", "status": "done"},
                        {"title": "Heel raise", "actual_reps": 8, "actual_load": 28.0, "load_unit": "kg",
                         "side": "each_side", "status": "done"},
                    ],
                )
            for metric, value in (
                (WellnessMetric.OVERNIGHT_HRV, 62.0), (WellnessMetric.RESTING_HR, 42.0),
                (WellnessMetric.SLEEP_DURATION, 450.0), (WellnessMetric.WEIGHT, 76.4),
            ):
                unit, source_kind, tier = METRIC_ATTRIBUTES[metric]
                s.add(WellnessObservation(
                    date=day, metric=metric, value=value, unit=unit, status=WellnessStatus.OBSERVED,
                    source_kind=source_kind, evidence_tier=tier, quality={}, source_endpoint="test",
                ))
        add_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 287.0, "W", today - dt.timedelta(days=ftp_age),
                      derivation_method="test fixture", evidence_ref={"recorded_via": "test"},
                      protocol_quality=ProtocolQuality.ACCEPTABLE)
        s.add(PlanMacro(
            athlete_profile={"name": FORBIDDEN["profile"], "dob": "1990-01-01", "weight_kg": 70},
            goal_races=[{"id": "r_1", "date": "2027-06-13", "name": FORBIDDEN["goal"], "priority": "A"}],
            blocks=[{"name": FORBIDDEN["goal"], "start_date": "2026-01-01", "end_date": "2027-01-01"}],
            weekly_availability={"mon": 1.5}, revision=1,
        ))
        question = Question(
            id="q_overview01", prompt=f"How do you feel? {FORBIDDEN['answer']}", kind="text",
            active_from=today.isoformat(), active_to=today.isoformat(), cadence="once", source="agent",
            channel="card", created_at=today.isoformat(),
        )
        s.add(question)
        s.flush()
        s.add(Answer(question_id=question.id, answer_date=today.isoformat(), value=FORBIDDEN["answer"],
                     source="athlete", created_at=today.isoformat()))
        s.add(SessionComment(session_id="s_overview01", body=FORBIDDEN["comment"], source="athlete",
                             created_at=today.isoformat()))
        s.get(Athlete, athlete).sex = FORBIDDEN["sex"]


@pytest.fixture
def athlete() -> uuid.UUID:
    athlete_id = provision_user(SUBJECT)
    _seed(athlete_id)
    return athlete_id


def _brief(*args: str) -> dict:
    """The whole brief through `traen tool athlete_overview` (the `athlete_overview` tool)."""
    result = runner.invoke(app, ["tool", "athlete_overview", 'sections:=["all"]', *args],
                           env={"TRAEN_SUBJECT": SUBJECT})
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def _run(*args: str) -> str:
    return _brief(*args)["text"]


def test_the_brief_carries_the_measured_history_and_the_pipeline_ftp(athlete):
    text = _run()

    for heading in ("## 1. Data coverage", "## 2. Thresholds", "## 3. Training history by year",
                    "## 4. How load and IF were scored", "## 6. Weekly volume", "## 7. Intensity distribution",
                    "## 9. Wellness by month", "## 12. Every session"):
        assert heading in text
    # The FTP comes through the selection pipeline, with its one status and its evidence.
    assert "bike\tftp\tcurrent\t287 W\tprotocol_test" in text
    # Every sport's sessions reach the session list, strength with its logged sets.
    assert "Bike: 10 min WU, 3x10 min @260w" in text
    assert "Heel raise 2x8/side@28kg" in text
    assert "\thand-logged\t" in text  # a session logged on the dashboard says so
    # The whole-history power distribution reads every ride's per-second histogram on
    # today's FTP: 200 s coasting (Z1), 1 800 s at ~200 W (Z2), 600 s at ~300 W (Z5).
    assert "Coggan zones of today's FTP 287 W" in text
    assert "\t8%\t69%\t0%\t0%\t23%\t0%" in text
    # The wellness series reach the daily table (HRV 62, resting HR 42, 7.5 h sleep), the
    # overnight readings beside each other (WORKLOG D234).
    assert "\t62\t42\t7.5\t" in text
    # The daily table's wellness columns are the overnight readings and the weigh-in; the monthly
    # means add the endurance score and leave Garmin's composites (sleep efficiency and score, stress,
    # Body Battery) to the wellness tool, when named.
    assert "date\tdow\tsessions\tend\tmin\tload\tctl\tatl\ttsb\thrv\trhr\tsleep_h\tkg\n" in text
    assert "month\tdays\twi\thrv\trhr\tsleep_h\tkg\tendur\n" in text
    assert "bb_hi" not in text and "stress 0-100" not in text


def test_a_zone_table_caption_names_its_anchors_status_when_not_current():
    """D247: a stale-admitted FTP scores the power table as a current one would, so the caption says
    it is stale; the HR caption no longer calls its zones a different set from section 2's."""
    _seed(provision_user(SUBJECT), days=30, ftp_age=130)
    text = _run()
    assert "bike\tftp\tstale\t287 W" in text
    assert "Coggan zones of today's FTP 287 W, stale (Z1 " in text
    assert "a different set from section 2" not in text


def test_a_current_anchors_caption_names_no_status(athlete):
    text = _run()
    assert "Coggan zones of today's FTP 287 W (Z1 " in text


def test_a_session_imported_from_the_athletes_own_log_is_its_own_source(athlete):
    # `traen import-activities` writes through the manual path with source "import": a
    # duration and a distance from the athlete's own pre-device log, not a dashboard log.
    with use_athlete(athlete), open_session() as s:
        _activity(s, sport=SportType.RUN, start=dt.datetime(2017, 5, 7, 10, 0, tzinfo=dt.timezone.utc), minutes=50,
                  km=10.0, load=50.0, provider="manual", raw_data={"source": "import"}, data_tier="manual")
    text = _run()
    coverage = text[text.index("## 1. Data coverage"): text.index("## 2. Thresholds")]
    assert "1 imported from the athlete's own pre-device log (duration and distance only)" in coverage
    assert "run: " in coverage and "imported 1" in coverage
    yearly = text[text.index("## 3. Training history by year"): text.index("## 4. How load and IF")]
    assert "1 session from 2017 is imported from the athlete's own pre-device log" in yearly


def test_the_imported_note_counts_only_rows_with_a_distance():
    # An imported row's distance is optional (a strength session has none): the note says how
    # many carry one instead of claiming a distance for each (WP42, F1).
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        for sport, km, day in ((SportType.RUN, 10.0, 7), (SportType.STRENGTH, None, 8)):
            _activity(s, sport=sport, start=dt.datetime(2017, 5, day, 10, 0, tzinfo=dt.timezone.utc), minutes=50,
                      km=km, provider="manual", raw_data={"source": "import"}, data_tier="manual")
    yearly = _run()
    assert "2 sessions from 2017 are imported from the athlete's own pre-device log: a duration each, " \
           "a distance for 1 of them, no HR" in yearly
    assert "a duration and a distance each" not in yearly


@pytest.mark.parametrize("bike_first", [True, False])
def test_tied_sport_counts_print_in_name_order(bike_first):
    # One ride and one run: a tie, which `most_common` broke by which was inserted first (the
    # start time, then a random row id). Either seeding order prints the same lines (WP42, F24).
    athlete_id = provision_user(SUBJECT)
    order = (SportType.BIKE, SportType.RUN) if bike_first else (SportType.RUN, SportType.BIKE)
    with use_athlete(athlete_id), open_session() as s:
        today = athlete_today()
        for hour, sport in enumerate(order):
            _activity(s, sport=sport, minutes=40, km=10.0,
                      start=dt.datetime.combine(today, dt.time(8 + hour), tzinfo=dt.timezone.utc))
    text = _run()
    coverage = text[text.index("## 1. Data coverage"): text.index("## 2. Thresholds")]
    assert "by sport: bike 1, run 1" in coverage
    types = next(line for line in coverage.splitlines() if line.startswith("source activity types"))
    assert types.index("bike:") < types.index("run:")


def test_the_fixed_yardstick_legend_names_every_section_with_an_fx_column(athlete):
    """Section 4 says which sections carry the fixed yardstick. It once left out key sessions (10)
    and every session (12), so a reader could take those loads as stored ones (D-17); now every
    figure on the yardstick is an `fx_` column and a bare `load` is the stored one (WORKLOG D228)."""
    import re

    text = _run()
    sections = re.split(r"^## (\d+)\. ", text, flags=re.M)
    bodies = {int(number): body for number, body in zip(sections[1::2], sections[2::2])}
    with_fx = {
        number for number, body in bodies.items()
        if number != 4 and any(cell.startswith("fx_") for line in body.splitlines() if "\t" in line
                               for cell in line.split("\t"))
    }
    (named,) = re.findall(r"every fx_ column \(sections ([\d, and]+)\) re-scores", bodies[4])
    # the weekly and daily tables (6, 11) print the stored load alone (WORKLOG D228)
    assert {int(n) for n in re.findall(r"\d+", named)} == with_fx == {3, 5, 10}


def test_nothing_declared_planned_or_said_reaches_the_brief(athlete):
    text = _run()

    leaked = {source: marker for source, marker in FORBIDDEN.items() if marker in text}
    assert leaked == {}
    # The athlete's own ratings are not columns either.
    assert "\trpe\t" not in text and "\tnotes\t" not in text


def test_the_budget_is_a_hard_ceiling_and_shrinks_the_windows_first(athlete):
    default = _run()
    assert len(default.rstrip("\n")) <= 50_000

    roomy = _brief()
    assert roomy["chars"] == len(roomy["text"]) <= 50_000

    tight = _brief("max_chars=20000")
    assert tight["chars"] <= 20_000 and tight["chars"] < roomy["chars"]

    cut = _brief("max_chars=5000")
    assert cut["chars"] <= 5_000
    assert cut["text"].rstrip().endswith("[overview truncated at the character budget]")


def test_the_overview_writes_nothing(athlete, monkeypatch):
    """No statement the brief sends, on any engine, writes: it is a read like every tool.
    (`traen overview` ran it on a read-only engine; `traen tool` runs it as /mcp does, and
    production reads go through the read-only role, `scripts/prod/traen_prod.py`.)

    The handler `traen tool` shares with /mcp records every call after the tool has finished
    (`traen.app.mcp.calls`): one insert into `tool_calls`, which is the handler's, not the
    overview's. The statements the recorder sends are set apart while it runs, and are held
    to being exactly that insert; every other statement is held to writing nothing."""
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    import traen.app.mcp.toolspec as toolspec

    verbs: list[str] = []
    recorder: list[str] = []
    recording = [False]
    real_record = toolspec.record_call

    def record_call(*args, **kwargs):  # noqa: ANN002, ANN003
        recording[0] = True
        try:
            real_record(*args, **kwargs)
        finally:
            recording[0] = False

    def record(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        (recorder if recording[0] else verbs).append(statement)

    monkeypatch.setattr(toolspec, "record_call", record_call)
    event.listen(Engine, "before_cursor_execute", record)
    try:
        out = _run()
    finally:
        event.remove(Engine, "before_cursor_execute", record)

    assert "## 2. Thresholds" in out
    writes = {"INSERT", "UPDATE", "DELETE", "MERGE", "CREATE", "DROP", "ALTER", "TRUNCATE", "COPY"}
    first = {statement.lstrip().split(None, 1)[0].upper() for statement in verbs}
    assert first & writes == set(), sorted(first)
    recorder_writes = [s for s in recorder if s.lstrip().split(None, 1)[0].upper() in writes]
    assert len(recorder_writes) == 1 and recorder_writes[0].lstrip().upper().startswith("INSERT INTO TOOL_CALLS")


def test_the_harness_guard_holds_on_the_package_and_fails_on_a_planted_read(tmp_path):
    assert domain_rules.check_overview_measured_only().ok
    (tmp_path / "planted.py").write_text("from traen.plan.loader import load_all_weeks_in\n", encoding="utf-8")
    result = domain_rules.check_overview_measured_only(tmp_path)
    assert not result.ok and "traen.plan.loader" in result.detail
    (tmp_path / "planted.py").write_text("def note(a):\n    return a.athlete_notes\n", encoding="utf-8")
    result = domain_rules.check_overview_measured_only(tmp_path)
    assert not result.ok and ".athlete_notes" in result.detail


def test_the_overview_prints_a_missing_anaerobic_te_as_a_dash():
    """BH-77: a run with an aerobic training effect and none recorded for the anaerobic one
    prints its TE pair with a dash, never a 0 or "None"."""
    from zoneinfo import ZoneInfo

    import time_machine

    from traen.app import tools
    from traen.db.tenancy import use_subject

    cph = ZoneInfo("Europe/Copenhagen")
    clock = dt.datetime(2026, 10, 14, 12, 0, tzinfo=cph)
    with time_machine.travel(clock, tick=False):
        athlete = provision_user(SUBJECT)
        _seed(athlete, days=5)
        with use_athlete(athlete), open_session() as s:
            _activity(s, sport=SportType.RUN, start=dt.datetime.combine(
                clock.date() - dt.timedelta(days=1), dt.time(7, 0), tzinfo=cph), minutes=35, km=6.0, load=30.0,
                title="TE run", load_basis=LoadBasis.PACE, avg_hr=140, aerobic_te=3.2, anaerobic_te=None)
        with use_subject(SUBJECT):
            text = tools.athlete_overview(sections=["activities"])["text"]

    row = next(line for line in text.splitlines() if "\tTE run\t" in line)
    assert "\t3.2/–\t" in row, row


def test_a_commute_ride_is_listed_and_the_commitment_never_named(athlete):
    """The overview reads nothing declared: a standing commitment neither folds the rides it
    matches nor appears itself, so each commute ride is a session row of its own."""
    from traen.coach.commitments import put_commitment
    from traen.plan.commitments import StandingCommitment

    with use_athlete(athlete), open_session() as s:
        yesterday = athlete_today() - dt.timedelta(days=1)
        for hour in (6, 15):
            _activity(s, sport=SportType.BIKE, start=dt.datetime.combine(yesterday, dt.time(hour, 30),
                      tzinfo=dt.timezone.utc), minutes=30, km=13.2, load=20.0, title="Ballerup Cykling",
                      avg_hr=128)
        put_commitment(s, StandingCommitment.model_validate({
            "label": "Bike commute", "sport": "bike", "active_from": yesterday - dt.timedelta(days=400),
            "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], "times_per_day": 2},
            "expected": {"duration_minutes": 30.0, "distance_km": 13.2, "estimated_load": 20.0},
            "load_basis": "device", "consumes_availability": False,
            "match_rule": {"duration_minutes_min": 20, "duration_minutes_max": 45,
                           "distance_km_min": 10.0, "distance_km_max": 17.0},
        }))

    text = _run()
    assert "Ballerup Cykling" in text
    assert "standing commitments" not in text and "Bike commute" not in text


def test_each_day_names_when_its_last_session_ended_and_a_log_with_no_clock_time_has_none():
    """WORKLOG D237: the daily table's ``end`` is the clock time the day's last session ended, ``+1`` past
    midnight, its elapsed time counted (the 60-minute run paused for 15 ends at 19:15); a self-report or import
    given no clock time is stored at noon as a placeholder, so it neither ends a day nor prints a start in the
    session list (before D237 an import printed its noon and a log given a clock time printed none)."""
    from traen.timezone import athlete_local, athlete_zone

    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        today, zone = athlete_today(), athlete_zone()

        def local(day: dt.date, hour: int, minute: int = 0) -> dt.datetime:
            return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=zone)

        one, two, three = (today - dt.timedelta(days=n) for n in (1, 2, 3))
        _activity(s, sport=SportType.RUN, start=local(one, 18), minutes=60, raw_data={"elapsedDuration": 4500.0})
        _activity(s, sport=SportType.STRENGTH, start=local(one, 12), minutes=600, provider="manual",
                  raw_data={"source": "dashboard"}, data_tier="manual")
        _activity(s, sport=SportType.RUN, start=local(two, 12), minutes=50, km=10.0, provider="manual",
                  raw_data={"source": "import"}, data_tier="manual")
        _activity(s, sport=SportType.SWIM, start=local(three, 19, 30), minutes=40, provider="manual",
                  raw_data={"source": "dashboard", "start_time": "19:30"}, data_tier="manual")
        _activity(s, sport=SportType.SWIM, start=local(three, 23, 10), minutes=70)
        assert athlete_local(local(one, 18), zone).strftime("%H:%M") == "18:00"
    text = _run()
    head = "date\tdow\tsessions\tend\t"
    table = text[text.index(head):text.index("## 12. Every session")].splitlines()
    ends = {cells[0]: cells[3] for cells in (row.split("\t") for row in table[1:]) if len(cells) > 3}
    assert (ends[one.isoformat()], ends[two.isoformat()], ends[three.isoformat()]) == ("19:15", "", "00:20+1")
    listed = text[text.index("## 12. Every session"):]
    starts = sorted((cells[0], cells[2], cells[1]) for cells in (row.split("\t") for row in listed.splitlines())
                    if len(cells) > 3 and cells[0][:4].isdigit())
    assert starts == [(three.isoformat(), "swim", "19:30"), (three.isoformat(), "swim", "23:10"),
                      (two.isoformat(), "run", ""), (one.isoformat(), "run", "18:00"),
                      (one.isoformat(), "strength", "")]
