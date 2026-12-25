"""The toolkit evaluation's activity and input reads (TK-B of
``b5ff3d60:wiki/overall-project/toolkit-eval-2026-10/plan.md``, 2026-10-17).

An agent using the published ``/mcp`` tools evaluated them live on 17 October 2026. Every test
here drives the handler ``/mcp`` runs (``build_specs(subject, caller="mcp")``), with fixtures in
the production census's shapes and no athlete data:

- **#6, one load.** A Zwift ride showed ``garmin_load: 138`` beside ``load: 33.6`` in
  ``activity_detail``, two scales with nothing saying so. The tool serves traen's load and
  zones; Garmin's training effect stays, under a key that says whose it is. The values stay
  stored, and the dashboard shows them as before.
- **#1, one handle.** ``activity_detail`` echoed the analytics row's uuid beside the
  ``activity_key``.
- **#4, typed inputs.** ``record_session_report``'s report and ``log_activity``'s strength
  sets were JSON inside strings: no schema could check them, and the escaping broke easily.
- **#10, sync health only.** ``sync_status`` answered ``ok: false`` because a planned session
  was skipped (PLANNED_NOT_RECORDED), which is adherence.
- **The gap.** ``recent_activities`` took only ``limit``: finding a 19 August FTP test meant
  pulling 130 rows.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import get_args
from zoneinfo import ZoneInfo

import pytest
import time_machine
from jsonschema import Draft202012Validator
from sqlalchemy import Engine, event, select

from tests.traen.activity_fixtures import add_activity, add_raw
from tests.traen.mcp_calls import ToolError, mcp_call
from tests.traen.plan_seed import seed_week
from traen.app.mcp.toolspec import build_specs, validated_arguments
from traen.app.tools import reads
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, RawActivity, SyncRun
from traen.db.session import open_session
from traen.db.session_report_models import SessionReport
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.schemas.session_report import SessionReportPatch
from traen.schemas.strength import StrengthSetActual
from traen.sync.service import SyncService

SUBJECT = "toolkit-tk-b@example.invalid"
CPH = ZoneInfo("Europe/Copenhagen")
NYC = ZoneInfo("America/New_York")
#: Wednesday 14 October 2026, midday in Copenhagen, the zone production runs in.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH)
RIDE_KEY = "21900000601"


def _spec(name: str, subject: str = SUBJECT):
    (spec,) = build_specs(subject, caller="mcp", allow={name})
    return spec


def _mcp(name: str, *, subject: str = SUBJECT, clock: dt.datetime = CLOCK, **args) -> dict:
    return mcp_call(subject, name, args, clock=clock)


def _rows(payload: dict) -> list[dict]:
    """The TSV block back as dicts, as a model reads it: column by header name."""
    lines = payload["activities"].splitlines()
    header = lines[0].split("\t")
    return [dict(zip(header, line.split("\t"), strict=True)) for line in lines[1:]]


def _keys(payload: dict) -> list[str]:
    return [row["activity_key"] for row in _rows(payload)]


@pytest.fixture
def athlete():
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
        # A sync that completed an hour ago: the mirror itself is fresh.
        s.add(SyncRun(window_start=CLOCK.date(), window_end=CLOCK.date(), status="ok",
                      completed_at=CLOCK.astimezone(dt.UTC) - dt.timedelta(hours=1)))
    return athlete_id


# ── #6 and #1: activity_detail ──────────────────────────────────────────────


def _virtual_ride() -> dict:
    """A Zwift ride's Garmin listing in the census's key set. traen scores it; Garmin's own
    figures ride along: its training load on Garmin's scale, its minutes in the watch's own HR
    and power zones, and its training effect."""
    return {
        "activityId": int(RIDE_KEY),
        "activityName": "Zwift - Watopia",
        "activityType": {"typeId": 152, "typeKey": "virtual_ride", "parentTypeId": 2},
        "eventType": {"typeId": 9, "typeKey": "uncategorized"},
        "startTimeGMT": "2026-10-13 16:00:00",
        "duration": 2760.0,
        "elapsedDuration": 2790.0,
        "movingDuration": 2750.0,
        "distance": 21400.0,
        "averageSpeed": 7.75,
        "averageHR": 128.0,
        "maxHR": 151.0,
        "avgPower": 162.0,
        "normPower": 171.0,
        "maxPower": 402.0,
        "calories": 520.0,
        "activityTrainingLoad": 138.0,
        "aerobicTrainingEffect": 2.4,
        "anaerobicTrainingEffect": 0.6,
        "trainingEffectLabel": "AEROBIC_BASE",
        "aerobicTrainingEffectMessage": "IMPROVING_AEROBIC_BASE_8",
        "anaerobicTrainingEffectMessage": "MINOR_ANAEROBIC_BASE_3",
        "hrTimeInZone_1": 600.0,
        "hrTimeInZone_2": 1800.0,
        "hrTimeInZone_3": 360.0,
        "powerTimeInZone_1": 420.0,
        "powerTimeInZone_2": 1980.0,
        "powerTimeInZone_3": 360.0,
    }


def _seed_ride(athlete_id) -> ActivityResult:
    """The ride through the real transform, as the sync stores it."""
    with use_athlete(athlete_id), open_session() as s:
        add_raw(s, key=RIDE_KEY, raw_data=_virtual_ride(), detail_data={}, weather_data={}, processed=False)
        s.commit()
        with time_machine.travel(CLOCK, tick=False):
            SyncService(s).retransform()
        s.commit()
        row = s.execute(
            select(ActivityResult).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(RawActivity.provider_activity_id == RIDE_KEY)
        ).scalar_one()
        s.expunge(row)
        return row


def test_activity_detail_serves_one_load_and_labels_garmins_training_effect(athlete):
    """#6. traen's load is the one load: Garmin's training load and its own zone splits are on
    Garmin's scales and zones, and served beside traen's they read as a second answer to the
    same question. Garmin's training effect has no traen counterpart, so it stays, under a key
    that says whose it is."""
    stored = _seed_ride(athlete)
    assert stored.garmin_load == 138.0 and stored.garmin_hr_zones and stored.garmin_power_zones

    detail = _mcp("activity_detail", activity_key=RIDE_KEY)

    assert detail["load"] == stored.load_score
    for garmins in ("garmin_load", "garmin_hr_zones", "garmin_power_zones"):
        assert garmins not in detail, garmins
    assert detail["garmin_training_effect"] == {
        "aerobic": 2.4, "anaerobic": 0.6, "label": "AEROBIC_BASE",
        "aerobic_message": "IMPROVING_AEROBIC_BASE_8", "anaerobic_message": "MINOR_ANAEROBIC_BASE_3",
    }
    for bare in ("aerobic_te", "anaerobic_te", "te_label", "aerobic_te_message", "anaerobic_te_message"):
        assert bare not in detail, bare


def test_garmins_figures_stay_stored_and_the_dashboard_still_shows_them(athlete):
    """The tool's output changes; nothing stored does, and the dashboard's own payload (a typed
    schema of its own, not the tool's envelope) keeps Garmin's load and training effect. One time in
    zone stands on a screen: traen's."""
    from traen.pages.dashboard.activity_detail import build_activity_detail_payload

    _seed_ride(athlete)
    with use_athlete(athlete), open_session() as s:
        ride = s.execute(
            select(ActivityResult).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(RawActivity.provider_activity_id == RIDE_KEY)
        ).scalar_one()
        assert (ride.garmin_load, ride.aerobic_te) == (138.0, 2.4)
        payload = build_activity_detail_payload(ride, key=RIDE_KEY, stream_row=None, peaks=[])
    assert (payload.headline.garmin_load, payload.headline.aerobic_te) == (138.0, 2.4)


#: Any uuid, the analytics row's or another row's.
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)


def _keys_at_every_depth(node) -> set[str]:
    if isinstance(node, dict):
        return set(node) | set().union(*(_keys_at_every_depth(value) for value in node.values()))
    if isinstance(node, list):
        return set().union(*(_keys_at_every_depth(value) for value in node))
    return set()


def test_activity_detail_publishes_no_internal_uuid(athlete):
    """#1 and #6, at every depth. The analytics row's id is re-minted by every transform and no
    write takes it; the activity_key is the one handle. Nothing in the payload is a uuid, the
    nested blocks (the athlete's record, the internal load) included, and no key anywhere is one
    of Garmin's but its training effect."""
    stored = _seed_ride(athlete)
    _mcp("record_session_report", activity_key=RIDE_KEY, report={"session_rpe": 6, "notes": "steady", "carbs_g": 40})

    detail = _mcp("activity_detail", activity_key=RIDE_KEY)

    assert detail["activity_key"] == RIDE_KEY and {"session_report", "internal_load"} <= set(detail)
    assert "id" not in detail
    assert str(stored.id) not in json.dumps(detail) and not UUID.search(json.dumps(detail))
    keys = _keys_at_every_depth(detail)
    assert {key for key in keys if key.startswith("garmin_")} == {"garmin_training_effect"}


# ── #4: typed inputs ────────────────────────────────────────────────────────


def _report_schema() -> dict:
    return _spec("record_session_report").json_schema["properties"]["report"]


def test_the_report_is_a_typed_object_the_published_schema_checks():
    """#4. The schema says what a report is: an object of the patch's fields, closed, with the
    ratings' scales. A JSON string is no longer the shape, and neither is a rating off its scale."""
    schema = _report_schema()
    assert schema["type"] == "object" and schema["additionalProperties"] is False
    assert set(schema["properties"]) == set(SessionReportPatch.model_fields)
    check = Draft202012Validator(schema)
    assert check.is_valid({"session_rpe": 7, "notes": "hot", "carbs_g": 60})
    assert check.is_valid({"notes": None})  # null clears
    assert check.is_valid({})
    for bad in ('{"session_rpe": 7}', {"session_rpe": 11}, {"feel": 6}, {"gi_severity": -1}, {"rpe": 7},
                {"notes": 3}, [{"session_rpe": 7}]):
        assert not check.is_valid(bad), bad


def test_the_report_object_keeps_the_patchs_three_states(athlete):
    """Behaviour is the patch's, as it was: a field left out is untouched, a value is written,
    an explicit null clears, an empty object writes nothing."""
    _seed_ride(athlete)

    first = _mcp("record_session_report", activity_key=RIDE_KEY,
                 report={"session_rpe": 7, "notes": "hot", "carbs_g": 60, "gi_severity": 0})
    assert first["recorded"] is True and first["activity_key"] == RIDE_KEY
    assert (first["session_rpe"], first["notes"], first["fuelling"]["gi_severity"]) == (7, "hot", 0)

    second = _mcp("record_session_report", activity_key=RIDE_KEY, report={"feel": 4})
    assert (second["session_rpe"], second["feel"], second["notes"]) == (7, 4, "hot")
    assert second["fuelling"]["carbs_g"] == 60

    third = _mcp("record_session_report", activity_key=RIDE_KEY, report={"notes": None})
    assert "notes" not in third and (third["session_rpe"], third["feel"]) == (7, 4)

    assert _mcp("record_session_report", activity_key=RIDE_KEY, report={}) == {
        "recorded": False, "note": "nothing was supplied, so nothing was written",
    }
    with use_athlete(athlete), open_session() as s:
        record = s.query(SessionReport).one()
        assert (record.session_rpe, record.feel, record.notes, record.carbs_g) == (7, 4, None, 60)


@pytest.mark.parametrize("bad, said", [
    ('{"session_rpe": 7}', "report"),  # JSON inside a string is not the shape any more
    ({"session_rpe": 11}, "session_rpe"),  # the bounds are the database's
    ({"gi_severity": -1}, "gi_severity"),
    ({"rpe": 7}, "rpe"),  # not a report field: refused, never ignored
    ([{"session_rpe": 7}], "report"),
])
def test_a_report_the_patch_refuses_is_refused_before_anything_is_written(athlete, bad, said):
    _seed_ride(athlete)
    with pytest.raises(ToolError, match=rf"invalid arguments for record_session_report(?s:.*){said}"):
        _mcp("record_session_report", activity_key=RIDE_KEY, report=bad)
    with use_athlete(athlete), open_session() as s:
        assert s.query(SessionReport).count() == 0


#: One performed set, in the authoring contract's format.
SET = {
    "block_index": 0, "item_index": 0, "set_index": 1, "title": "Back squat", "status": "done",
    "mode": "reps", "load_unit": "kg", "load_semantics": "external", "side": "bilateral",
    "actual_reps": 8, "actual_load": 60.0,
}
STRENGTH = {"sport": "strength", "title": "Gym", "date": "2026-10-13", "duration_minutes": 45}


def test_strength_sets_are_a_typed_array_of_objects():
    """#4. The schema says what a set is: an object of the set model's fields, each typed, its
    required ones required, closed. A JSON string is no longer the shape, and neither is a set
    written as a string, one missing its status or one with a field of its own. A set's closed
    vocabularies are listed with exactly the model's words (D315), so a caller need not guess them."""
    prop = _spec("log_activity").json_schema["properties"]["strength_sets"]
    check = Draft202012Validator(prop)
    # A top-level null is published as the omitted argument (WORKLOG D203); the model still takes one.
    assert check.is_valid([SET]) and not check.is_valid(None)
    without_status = {k: v for k, v in SET.items() if k != "status"}
    for bad in (json.dumps([SET]), [json.dumps(SET)], SET, [[SET]], [without_status], [{**SET, "reps": 8}],
                [{**SET, "actual_reps": "eight"}], [{**SET, "status": "completed"}]):
        assert not check.is_valid(bad), bad
    fields = StrengthSetActual.model_fields
    for name in ("mode", "load_unit", "load_semantics", "side", "status"):
        for word in get_args(fields[name].annotation):
            assert check.is_valid([{**SET, name: word}]), (name, word)


def test_strength_sets_are_stored_and_refused_as_before(athlete):
    """Behaviour is the set model's, as it was: a set is stored as ``StrengthSetActual``, a bad
    one names its field, duplicate coordinates and another sport are refused, nothing written."""
    for bad, said in (
        ([{**SET, "mode": "sideways"}], "mode"),
        ([{**SET, "status": "completed"}], "status"),
        ([{k: v for k, v in SET.items() if k != "status"}], "status"),
        ([SET, SET], "coordinates must be unique"),
        (json.dumps([SET]), "strength_sets"),  # JSON inside a string is not the shape any more
    ):
        with pytest.raises(ToolError, match=said):
            _mcp("log_activity", **STRENGTH, strength_sets=bad)
    with pytest.raises(ToolError, match="only valid when sport='strength'"):
        _mcp("log_activity", **{**STRENGTH, "sport": "run"}, strength_sets=[SET])
    with use_athlete(athlete), open_session() as s:
        assert s.query(RawActivity).count() == 0

    logged = _mcp("log_activity", **STRENGTH, strength_sets=[SET])
    assert logged["strength_sets_count"] == 1
    with use_athlete(athlete), open_session() as s:
        (stored,) = s.execute(select(ActivityResult.strength_sets)).scalar_one()
    assert StrengthSetActual.model_validate(stored) == StrengthSetActual.model_validate(SET)


# ── #10: sync_status ────────────────────────────────────────────────────────


_TEMPO_WEEK = """\
iso_week: "2026-W42"
sessions:
  - id: s_tkb0000042
    day: mon
    sport: run
    title: "Tempo Run"
    purpose: steady aerobic
    prescription:
      description: steady
      general_info:
        title: "Tempo Run"
        purpose: steady aerobic
        workout_type: tempo
        estimated_duration_minutes: 50.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Main
          intent: work
          activity: run
          prescription:
            mode: time
            time_minutes: 50.0
"""


def _codes(findings: list[dict] | None) -> set[str]:
    return {f["code"] for f in findings or []}


def _device(athlete_id, key: str, started_local: dt.datetime, *, sport: SportType, title: str, minutes: int = 45,
            ingested: dt.datetime | None = None, processed: bool = True, session_rpe: int | None = None) -> None:
    """A synced activity as the sync stores one: the raw listing row and its result, and the
    athlete's post-session record when ``session_rpe`` is given."""
    started = started_local.astimezone(dt.UTC)
    with use_athlete(athlete_id), open_session() as s:
        activity = add_activity(
            s, started.replace(tzinfo=None), sport=sport, minutes=minutes, key=key, processed=processed,
            raw_data={"activityId": int(key), "activityName": title,
                      "startTimeGMT": started.strftime("%Y-%m-%d %H:%M:%S")},
            raw_fields={"ingested_at": (ingested or started_local + dt.timedelta(hours=2)).astimezone(dt.UTC)},
            title=title, load_score=40.0,
        )
        if session_rpe is not None:
            s.add(SessionReport(raw_activity_id=activity.raw_activity_id, source="mcp", session_rpe=session_rpe))


def test_a_skipped_session_is_adherence_and_leaves_ok_true(athlete):
    """#10. Monday's tempo run has no activity two days on: skipped or never uploaded, which is
    for the athlete to say. The mirror is complete, so ``ok`` is true; the session is listed
    under ``adherence``, never among the sync findings."""
    with use_subject(SUBJECT):
        seed_week(_TEMPO_WEEK, base_revision="new", reason="the week under review")

    status = _mcp("sync_status")

    assert status["ok"] is True
    assert "PLANNED_NOT_RECORDED" not in _codes(status.get("findings"))
    (skipped,) = [f for f in status["adherence"] if f["code"] == "PLANNED_NOT_RECORDED"]
    assert skipped["dates"] == ["2026-10-12"] and "Tempo Run" in skipped["detail"]


def test_a_kept_overlap_is_reported_with_adherence(athlete):
    """A self-report kept beside a watch recording of its sport (MANUAL_OVERLAP_KEPT) is a
    question about pairing, not about the sync: it sits beside the skipped sessions."""
    _mcp("log_activity", sport="bike", title="Trainer intervals", date="2026-10-13", duration_minutes=90, rpe=7)
    _device(athlete, "21900000701", dt.datetime(2026, 10, 13, 17, 0, tzinfo=CPH), sport=SportType.BIKE,
            title="Copenhagen Cycling", minutes=20)

    status = _mcp("sync_status")

    assert status["ok"] is True
    assert "MANUAL_OVERLAP_KEPT" not in _codes(status.get("findings"))
    assert "MANUAL_OVERLAP_KEPT" in _codes(status["adherence"])


def test_sync_health_still_answers_ok_and_the_information_codes_stay_with_it(athlete):
    """``ok`` still answers whether the mirror is complete. A raw that never became a result
    (TRANSFORM_BACKLOG) turns it false beside a skipped session, which still sits apart. The
    re-score queue (RESCORE_QUEUED) and an upload days late (LATE_ARRIVAL) are about the sync
    pipeline: information in ``findings``, never adherence."""
    with use_subject(SUBJECT):
        seed_week(_TEMPO_WEEK, base_revision="new", reason="the week under review")
    # Rescued by the listing lookback: done on the 9th, uploaded on the 13th.
    _device(athlete, "21900000801", dt.datetime(2026, 10, 9, 7, 0, tzinfo=CPH), sport=SportType.RUN,
            title="Copenhagen Running", ingested=dt.datetime(2026, 10, 13, 9, 0, tzinfo=CPH))
    # Queued for re-scoring by a declaration: unprocessed, its result still served.
    _device(athlete, "21900000802", dt.datetime(2026, 10, 7, 7, 0, tzinfo=CPH), sport=SportType.RUN,
            title="Copenhagen Running", processed=False)

    status = _mcp("sync_status")
    assert status["ok"] is True
    assert {"RESCORE_QUEUED", "LATE_ARRIVAL"} <= _codes(status["findings"])
    assert _codes(status["adherence"]) == {"PLANNED_NOT_RECORDED"}

    with use_athlete(athlete), open_session() as s:
        s.add(RawActivity(provider="garmin", provider_activity_id="21900000803", raw_data={}, generated_by="sync",
                          processed=False, ingested_at=CLOCK.astimezone(dt.UTC) - dt.timedelta(days=3)))
    status = _mcp("sync_status")
    assert status["ok"] is False
    assert "TRANSFORM_BACKLOG" in _codes(status["findings"])
    assert _codes(status["adherence"]) == {"PLANNED_NOT_RECORDED"}


def test_doctor_fails_on_sync_health_only_and_prints_adherence_apart(monkeypatch):
    """``traen doctor`` is the sync slot's alert: a skipped session is no outage, and under
    ``--strict`` (warnings fail too) it did fail. It prints adherence apart and never fails on it."""
    from typer.testing import CliRunner

    from traen.analytics import sync_health
    from traen.cli import app

    health = sync_health.SyncHealth(checked_on=CLOCK.date(), findings=[
        sync_health.SyncFinding(code="PLANNED_NOT_RECORDED", severity="warn", detail="1 planned session(s)",
                                dates=[dt.date(2026, 10, 12)]),
    ])
    monkeypatch.setattr(sync_health, "check_sync_health", lambda session: health)
    runner = CliRunner()
    assert runner.invoke(app, ["users", "add", SUBJECT, "--json"]).exit_code == 0

    strict = runner.invoke(app, ["doctor", "--athlete", SUBJECT, "--strict", "--json"])
    assert strict.exit_code == 0, strict.output
    (report,) = json.loads(strict.stdout)
    assert report["ok"] is True and "findings" not in report
    assert _codes(report["adherence"]) == {"PLANNED_NOT_RECORDED"}

    text = runner.invoke(app, ["doctor", "--athlete", SUBJECT])
    assert text.exit_code == 0 and "adherence" in text.output and "PLANNED_NOT_RECORDED" in text.output


def test_the_overviews_coverage_names_each_finding_by_its_kind(athlete):
    """The overview's coverage section (and so the handoffs built on it) labels each finding as
    sync_status lists it: a kept self-report beside a recording is an adherence finding, an upload
    days late a sync one; a planned session nothing was recorded for stays out (plan compliance
    is not the overview's to say)."""
    with use_subject(SUBJECT):
        seed_week(_TEMPO_WEEK, base_revision="new", reason="the week under review")
    _mcp("log_activity", sport="bike", title="Trainer intervals", date="2026-10-13", duration_minutes=90, rpe=7)
    _device(athlete, "21900000701", dt.datetime(2026, 10, 13, 17, 0, tzinfo=CPH), sport=SportType.BIKE,
            title="Copenhagen Cycling", minutes=20)
    _device(athlete, "21900000801", dt.datetime(2026, 10, 9, 7, 0, tzinfo=CPH), sport=SportType.RUN,
            title="Copenhagen Running", ingested=dt.datetime(2026, 10, 13, 9, 0, tzinfo=CPH))

    text = _mcp("athlete_overview", sections=["coverage"])["text"]

    assert "adherence finding [info] MANUAL_OVERLAP_KEPT: " in text
    assert "sync finding [info] LATE_ARRIVAL: " in text
    assert "PLANNED_NOT_RECORDED" not in text


#: Every finding code and its kind: the two about the athlete's sessions, and the sync's.
KINDS = {
    "SYNC_FAILING": "sync", "MIRROR_STALE": "sync", "SILENT_SYNC": "sync", "TRANSFORM_BACKLOG": "sync",
    "RESCORE_QUEUED": "sync", "LATE_ARRIVAL": "sync",
    "PLANNED_NOT_RECORDED": "adherence", "MANUAL_OVERLAP_KEPT": "adherence",
}


@pytest.mark.parametrize("code", sorted(KINDS))
@pytest.mark.parametrize("severity", ["info", "warn", "critical"])
def test_every_finding_has_one_kind_and_only_a_sync_warning_turns_ok_false(code, severity):
    """#10, both polarities, for every code at every severity: a sync finding above information
    turns ``ok`` false and is listed under ``findings``; an adherence finding, at whatever
    severity, leaves ``ok`` true and is listed under ``adherence``; information leaves it true."""
    from typing import get_args

    from traen.analytics import sync_health

    assert set(KINDS) == set(get_args(sync_health.FindingCode))
    assert sync_health.ADHERENCE_CODES == {code for code, kind in KINDS.items() if kind == "adherence"}
    finding = sync_health.SyncFinding(code=code, severity=severity, detail="d", dates=[CLOCK.date()])
    health = sync_health.SyncHealth(checked_on=CLOCK.date(), findings=[finding])

    assert finding.kind == KINDS[code]
    assert health.ok is (KINDS[code] == "adherence" or severity == "info")
    listed = {"sync": "findings", "adherence": "adherence"}[KINDS[code]]
    view = health.agent_view()
    assert view[listed] == [{"code": code, "severity": severity, "detail": "d", "dates": [CLOCK.date().isoformat()]}]
    (other,) = {"findings", "adherence"} - {listed}
    assert other not in view and view["ok"] is health.ok


# ── the gap: recent_activities' filters ─────────────────────────────────────


def _season(athlete_id) -> dict[str, str]:
    """A season's worth of named sessions, newest first in the list: today's commute ride, a
    run, a swim, then the FTP test of 19 August among older rides."""
    seeded = {
        "commute": ("21900000901", dt.datetime(2026, 10, 14, 7, 30, tzinfo=CPH), SportType.BIKE, "Copenhagen Cycling"),
        "run": ("21900000902", dt.datetime(2026, 10, 12, 18, 0, tzinfo=CPH), SportType.RUN, "Copenhagen Running"),
        "swim": ("21900000903", dt.datetime(2026, 10, 10, 7, 0, tzinfo=CPH), SportType.SWIM, "Pool Swim"),
        "ftp": ("21900000904", dt.datetime(2026, 8, 19, 17, 0, tzinfo=CPH), SportType.BIKE, "FTP Test 20min"),
        "tempo": ("21900000905", dt.datetime(2026, 8, 18, 17, 0, tzinfo=CPH), SportType.BIKE, "Tempo 50% FTP_x"),
        "old": ("21900000906", dt.datetime(2026, 8, 1, 9, 0, tzinfo=CPH), SportType.RUN, "Long Run"),
    }
    for key, started, sport, title in seeded.values():
        _device(athlete_id, key, started, sport=sport, title=title)
    return {name: key for name, (key, *_rest) in seeded.items()}


def test_the_list_filters_by_day_sport_and_title_before_the_limit(athlete):
    """The evaluation's search, in one call: the 19 August FTP test by date, by sport and by
    title words in any case. The filters run in the query, before ``limit``: the newest bike
    session among older rows is found with ``limit=1``."""
    keys = _season(athlete)

    assert _keys(_mcp("recent_activities", since="2026-08-19", until="2026-08-19")) == [keys["ftp"]]
    assert _keys(_mcp("recent_activities", sport="bike")) == [keys["commute"], keys["ftp"], keys["tempo"]]
    assert _keys(_mcp("recent_activities", title="ftp")) == [keys["ftp"], keys["tempo"]]
    assert _keys(_mcp("recent_activities", sport="run", limit=1)) == [keys["run"]]
    assert _keys(_mcp("recent_activities", sport="bike", until="2026-10-01", limit=1)) == [keys["ftp"]]
    assert _keys(_mcp("recent_activities", since="2026-08-15", until="2026-09-30", title="FTP", sport="bike")) == [
        keys["ftp"], keys["tempo"]]
    # A title's text is matched as written: % and _ are characters, never wildcards.
    assert _keys(_mcp("recent_activities", title="50% ftp_x")) == [keys["tempo"]]
    assert _keys(_mcp("recent_activities", title="%")) == [keys["tempo"]]
    assert _keys(_mcp("recent_activities", title="50_")) == []
    assert _keys(_mcp("recent_activities", sport="strength")) == []


def test_the_filters_are_in_the_published_schema_and_checked():
    schema = _spec("recent_activities").json_schema["properties"]
    assert {"limit", "since", "until", "sport", "title"} == set(schema)
    since = Draft202012Validator(schema["since"])
    # A filter is published as its plain type (WORKLOG D203): omitting it is how to leave it off,
    # and the call still takes an explicit null.
    assert since.is_valid("2026-08-19") and not since.is_valid(None)
    assert validated_arguments(reads.recent_activities, {"since": None}) == {"since": None}
    sport = Draft202012Validator(schema["sport"])
    assert all(sport.is_valid(word) for word in ("run", "bike", "swim", "strength", "other"))
    assert not sport.is_valid("ride")
    for name in ("since", "until", "sport", "title"):
        assert schema[name].get("description"), name


def test_since_after_until_is_refused(athlete):
    with pytest.raises(ToolError, match="since 2026-10-14 is after until 2026-10-01"):
        _mcp("recent_activities", since="2026-10-14", until="2026-10-01")
    with pytest.raises(ToolError, match="invalid arguments for recent_activities"):
        _mcp("recent_activities", since="19 August")


@pytest.mark.parametrize(("zone", "day", "starts"), [
    # Copenhagen, UTC+2: 23:30 local on the 11th, 00:30 local on the 12th (22:30 UTC on the
    # 11th), 00:15 local on the 13th (22:15 UTC on the 12th).
    ("Europe/Copenhagen", dt.date(2026, 10, 12),
     ((2026, 10, 11, 23, 30), (2026, 10, 12, 0, 30), (2026, 10, 13, 0, 15))),
    # New York, UTC-4: 23:30 local on the 11th (03:30 UTC on the 12th), 21:00 local on the 12th
    # (01:00 UTC on the 13th), 00:15 local on the 13th.
    ("America/New_York", dt.date(2026, 10, 12),
     ((2026, 10, 11, 23, 30), (2026, 10, 12, 21, 0), (2026, 10, 13, 0, 15))),
])
def test_since_and_until_are_the_athletes_local_days(zone, day, starts):
    """``since`` and ``until`` are days on the athlete's calendar, inclusive, the days
    ``recent_activities`` prints: a session after local midnight is on the next day, and west of
    UTC an evening session is on the day it was done, whatever its UTC date."""
    subject = f"tk-b-{zone.rsplit('/', 1)[1].lower()}@example.invalid"
    athlete_id = provision_user(subject)
    with use_athlete(athlete_id), open_session() as s:
        set_athlete_timezone(s, zone)
    before, on, after = "21900001001", "21900001002", "21900001003"
    for key, start in zip((before, on, after), starts, strict=True):
        _device(athlete_id, key, dt.datetime(*start, tzinfo=ZoneInfo(zone)), sport=SportType.RUN, title="Run")
    clock = dt.datetime(2026, 10, 14, 12, 0, tzinfo=ZoneInfo(zone))

    def listed(**filters) -> list[tuple[str, str]]:
        payload = _mcp("recent_activities", subject=subject, clock=clock, **filters)
        return [(row["activity_key"], row["date"]) for row in _rows(payload)]

    iso = day.isoformat()
    assert listed(since=iso, until=iso) == [(on, iso)]
    assert [key for key, _ in listed(since=iso)] == [after, on]
    assert [key for key, _ in listed(until=iso)] == [on, before]


def test_the_filtered_list_reads_its_records_in_one_query_whatever_the_page_size(athlete):
    """WP3's bound, with the filters on: the page's post-session records come in one read, so the
    statement count does not grow with the page, and the filters add none: they narrow the one
    query the list already made."""
    for i in range(6):
        _device(athlete, f"2190000110{i}", dt.datetime(2026, 10, 2 + i, 7, 0, tzinfo=CPH), sport=SportType.RUN,
                title="Morning Run", session_rpe=4)
    filters = {"sport": "run", "title": "morning", "since": "2026-10-01", "until": "2026-10-14"}

    def statements(limit: int, **chosen) -> int:
        seen: list[str] = []

        def record(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
            seen.append(statement)

        event.listen(Engine, "before_cursor_execute", record)
        try:
            rows = _rows(_mcp("recent_activities", limit=limit, **chosen))
        finally:
            event.remove(Engine, "before_cursor_execute", record)
        assert len(rows) == limit and all(row["rpe_source"] == "athlete" for row in rows)
        return len(seen)

    assert statements(2, **filters) == statements(6, **filters) == statements(6)
