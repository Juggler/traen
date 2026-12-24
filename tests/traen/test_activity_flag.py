"""The athlete's flag keeps a glitched recording out of the records and the evidence (WP11, WORKLOG D31).

The owner's case, with every key, date and number invented: a run recorded without GPS whose wrist-estimated
speed set the all-time 1 km record. Its max speed is under the curve's 10 m/s cap, so the plausibility
filter let it through. Every test runs the real transform over a real Postgres (the FIT parse is
the only stub): the flag reaches the row through ``SyncService._transform_raw`` on every path, and the readers
that honour ``BLOCKING_ANOMALIES`` leave its efforts out, while its time, distance and load stay.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import re
import uuid
import zipfile
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, func, select
from typer.testing import CliRunner

from tests.traen.engines import create_db_engine
from tests.traen.transformers.fit_factory import make_run_fit_data
from traen.analytics.duration_curve import get_duration_curve
from traen.analytics.flagged_recording import flagged_count_sentence, flagged_refusal
from traen.analytics.overview import prepare
from traen.analytics.threshold_state.candidates import BLOCKING_ANOMALIES
from traen.cli import app
from traen.commands.db import mark_unprocessed
from traen.db.models import (
    ATHLETE_FLAGGED,
    ActivityFlag,
    ActivityResult,
    ActivitySplit,
    ActivityStream,
    PeakEffort,
    RawActivity,
)
from traen.db.session import get_engine, session_scope
from traen.pages.dashboard.bests import build_bests
from traen.schemas.manual_activity import ManualActivityLog
from traen.sync.activity_flags import (
    FlagError,
    FlagRequest,
    UnflagRequest,
    flag_activity,
    list_flags,
    unflag_activity,
)
from traen.sync.manual import log_manual_activity, mirror_report_into_manual_raw
from traen.sync.service import SyncService
from traen.timezone import athlete_today

GLITCH = "9100000001"  # recorded without GPS: the wrist's speed holds every run record
HONEST = "9100000002"  # a real run, slower
REASON = "no GPS: the speed is the wrist's estimate"
OLD_DAYS = {GLITCH: dt.date(2019, 8, 21), HONEST: dt.date(2021, 4, 7)}

runner = CliRunner()
#: Typer draws its own usage errors in colour wherever it believes it has a terminal, and it believes so on
#: GitHub Actions (`typer.rich_utils.FORCE_TERMINAL`), where the codes split "--reason" apart.
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _listing(key: str, day: dt.date, *, name: str = "Morning Run") -> dict:
    """A Garmin listing row as the sync stores it. The glitch's max speed is under the curve's cap."""
    glitch = key == GLITCH
    return {
        "activityId": int(key),
        "activityName": name,
        "startTimeGMT": f"{day.isoformat()} 06:30:00",
        "activityType": {"typeKey": "running"},
        "duration": 1500.0 if glitch else 1800.0,
        "distance": 6900.0 if glitch else 6840.0,
        "averageHR": 150.0,
        "maxHR": 172.0,
        "maxSpeed": 6.2 if glitch else 4.4,
    }


def _blob(key: str) -> bytes:
    return f"fit-{key}".encode()


class _Garmin:
    """The client surface a sync touches, listing the runs it is given."""

    def __init__(self, listings: list[dict]):
        self._listings = listings

    def get_activities_by_date(self, startdate, enddate=None, activitytype=None, sortorder=None):
        return self._listings

    def download_activity(self, activity_id):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(f"{activity_id}.fit", _blob(str(activity_id)))
        return buf.getvalue()

    def get_user_summary(self, date_str):
        return None

    def get_sleep_data(self, date_str):
        return None

    def get_hrv_data(self, date_str):
        return None

    def get_body_composition(self, start_str, end_str):
        return None

    def get_endurance_score(self, date_str):
        return None


@pytest.fixture
def mirror(monkeypatch):
    """Store two runs and transform them as a sync does; returns a function that does it for given days.

    The FIT bytes are stand-ins: the parse is stubbed to a steady run at the speed each recording read
    (4.6 m/s for the glitch, 3.8 for the honest run), so the transform derives real peaks from them.
    """
    fits = {
        _blob(GLITCH): make_run_fit_data(duration_s=1500, distance_m=6900.0, speeds=[4.6]),
        _blob(HONEST): make_run_fit_data(duration_s=1800, distance_m=6840.0, speeds=[3.8]),
    }
    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda blob: fits[blob])
    engine = create_db_engine()

    def build(days: dict[str, dt.date] = OLD_DAYS):
        with session_scope(engine) as s:
            s.add_all([
                RawActivity(
                    provider="garmin", provider_activity_id=key, raw_data=_listing(key, day),
                    fit_data=_blob(key), generated_by="sync",
                )
                for key, day in days.items()
            ])
        with session_scope(engine) as s:
            stats = SyncService(s, match_plan=True).retransform()
        assert stats == {"transformed": len(days), "transform_failed": 0}
        return engine

    yield build
    engine.dispose()


def _row(engine, key: str) -> ActivityResult:
    with session_scope(engine) as s:
        return s.execute(
            select(ActivityResult)
            .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(RawActivity.provider_activity_id == key)
        ).scalar_one()


def _key_of(s, result_id: str) -> str:
    return s.execute(
        select(RawActivity.provider_activity_id)
        .join(ActivityResult, ActivityResult.raw_activity_id == RawActivity.id)
        .where(ActivityResult.id == uuid.UUID(result_id))
    ).scalar_one()


def _curve(engine):
    """The all-time run curve: which activity holds each anchor, and what it says it left out."""
    with session_scope(engine) as s:
        curve = get_duration_curve(s, sport="run", lookback_weeks=None)
        holders = {row["anchor"]: _key_of(s, row["source_activity_id"]) for row in curve.rows}
    return holders, curve.sanity_messages


def _one_km_record(engine):
    """Stats' Personal bests, run chip: the 1 km row."""
    with session_scope(engine) as s:
        acts = list(s.execute(select(ActivityResult).order_by(ActivityResult.started_at, ActivityResult.id)).scalars())
        view = build_bests(s, acts, as_of=athlete_today())
    (run,) = [option for option in view.options if option.key == "run"]
    return next(row for row in run.plot.rows if row.metric == "1 km")


def _flag(engine, key: str = GLITCH, reason: str = REASON):
    with session_scope(engine) as s:
        return flag_activity(s, FlagRequest(activity=key, reason=reason))


def _unflag(engine, key: str = GLITCH):
    with session_scope(engine) as s:
        return unflag_activity(s, UnflagRequest(activity=key))


def _peaks(engine, result_id: uuid.UUID) -> int:
    with session_scope(engine) as s:
        return s.execute(
            select(func.count()).select_from(PeakEffort).where(PeakEffort.activity_result_id == result_id)
        ).scalar_one()


def _training(row: ActivityResult) -> tuple:
    """What still counts of a flagged activity: when, how long, how far, how hard."""
    return (row.started_at, row.duration_minutes, row.distance_km, row.load_score, row.load_basis, row.hr_load_score)


def test_the_code_is_one_of_the_blocking_anomalies():
    """The one mechanism: every reader that refuses a suspect file reads this set."""
    assert ATHLETE_FLAGGED in BLOCKING_ANOMALIES


def test_a_flag_takes_the_glitch_out_of_the_records_and_keeps_its_training(mirror):
    engine = mirror()
    holders, said = _curve(engine)
    assert holders["1km"] == GLITCH and said == []
    assert (_one_km_record(engine).activity_key, _one_km_record(engine).date) == (GLITCH, OLD_DAYS[GLITCH])
    glitch, honest = _row(engine, GLITCH), _row(engine, HONEST)
    assert ATHLETE_FLAGGED not in (glitch.anomalies or [])
    peak_count = _peaks(engine, glitch.id)
    assert peak_count > 0

    outcome = _flag(engine)

    assert ATHLETE_FLAGGED in outcome.anomalies
    view = outcome.flag
    assert (view.activity_key, view.provider, view.reason) == (GLITCH, "garmin", REASON)
    assert (view.activity_day, view.sport, view.unflagged_at) == (OLD_DAYS[GLITCH], "run", None)
    flagged = _row(engine, GLITCH)
    assert ATHLETE_FLAGGED in flagged.anomalies
    assert _training(flagged) == _training(glitch)  # its time, distance and load still count
    assert _peaks(engine, flagged.id) == peak_count  # stored as derived; the readers leave them out
    # The records fall back to the next best: every anchor is the honest run's now.
    holders, said = _curve(engine)
    assert set(holders.values()) == {HONEST} and holders["1km"] == HONEST
    assert said == [flagged_count_sentence(1, "left out of the run curve")]
    record = _one_km_record(engine)
    assert (record.activity_key, record.date) == (HONEST, OLD_DAYS[HONEST])
    # No other activity was touched: the honest run's row is the same row, not a retransformed one.
    after = _row(engine, HONEST)
    assert (after.id, after.anomalies, _training(after)) == (honest.id, honest.anomalies, _training(honest))


def test_the_flag_survives_a_retransform_and_a_resync(mirror):
    engine = mirror()
    _flag(engine)

    # `traen db retransform --all-history`: every raw marked and transformed again.
    with session_scope(engine) as s:
        assert mark_unprocessed(s, None) == 2
        assert SyncService(s, match_plan=True).retransform() == {"transformed": 2, "transform_failed": 0}
    assert ATHLETE_FLAGGED in _row(engine, GLITCH).anomalies
    assert _curve(engine)[0]["1km"] == HONEST

    # A sync that lists it again, changed: the raw is re-transformed in place.
    renamed = _listing(GLITCH, OLD_DAYS[GLITCH], name="Renamed Run")
    with session_scope(engine) as s:
        stats = SyncService(s, match_plan=True).sync(_Garmin([renamed]), days=2)
    assert stats["transformed"] == 1
    row = _row(engine, GLITCH)
    assert row.title == "Renamed Run" and ATHLETE_FLAGGED in row.anomalies

    # The mirror is a cache: a raw dropped and synced back is a new row under the same Garmin key.
    with session_scope(engine) as s:
        raw_id = s.execute(select(RawActivity.id).where(RawActivity.provider_activity_id == GLITCH)).scalar_one()
        result_ids = select(ActivityResult.id).where(ActivityResult.raw_activity_id == raw_id)
        for child in (ActivitySplit, PeakEffort, ActivityStream):
            s.execute(delete(child).where(child.activity_result_id.in_(result_ids)))
        s.execute(delete(ActivityResult).where(ActivityResult.raw_activity_id == raw_id))
        s.execute(delete(RawActivity).where(RawActivity.id == raw_id))
    with session_scope(engine) as s:
        stats = SyncService(s, match_plan=True).sync(_Garmin([_listing(GLITCH, OLD_DAYS[GLITCH])]), days=2)
    assert (stats["new_activities"], stats["transformed"]) == (1, 1)
    assert _row(engine, GLITCH).raw_activity_id != raw_id
    assert ATHLETE_FLAGGED in _row(engine, GLITCH).anomalies
    assert _curve(engine)[0]["1km"] == HONEST


def test_unflagging_brings_the_efforts_back_and_keeps_the_flag_as_history(mirror):
    engine = mirror()
    _flag(engine)

    outcome = _unflag(engine)

    assert ATHLETE_FLAGGED not in outcome.anomalies
    assert outcome.flag.unflagged_at is not None and outcome.flag.reason == REASON
    assert not (_row(engine, GLITCH).anomalies or [])
    assert _curve(engine) == ({anchor: GLITCH for anchor in _curve(engine)[0]}, [])
    assert _one_km_record(engine).activity_key == GLITCH
    with session_scope(engine) as s:
        assert list_flags(s) == []
        (history,) = list_flags(s, include_unflagged=True)
        assert (history.activity_key, history.reason) == (GLITCH, REASON) and history.unflagged_at is not None

    # Flagged again: a new row beside the one taken back.
    _flag(engine, reason="said again")
    with session_scope(engine) as s:
        rows = s.execute(select(ActivityFlag.reason, ActivityFlag.unflagged_at.is_(None))).all()
        assert sorted(rows) == [(REASON, False), ("said again", True)]
    assert ATHLETE_FLAGGED in _row(engine, GLITCH).anomalies


def test_a_flag_is_refused_twice_and_an_unflag_needs_a_live_flag(mirror):
    engine = mirror()
    _flag(engine)
    with pytest.raises(FlagError, match="already flagged"):
        _flag(engine, reason="twice")
    with pytest.raises(FlagError, match="not found"):
        _flag(engine, key="9100000099")
    with pytest.raises(FlagError, match="has no live flag"):
        _unflag(engine, key=HONEST)
    _unflag(engine)
    with pytest.raises(FlagError, match="has no live flag"):
        _unflag(engine)
    with session_scope(engine) as s:
        assert s.execute(select(func.count()).select_from(ActivityFlag)).scalar_one() == 1


def test_a_flag_and_an_unflag_take_an_id_prefix_as_the_activity_reads_do(mirror):
    """An analytics row id's first 8 characters (``resolve_activity``'s second form): both commands resolve it."""
    engine = mirror()
    prefix = str(_row(engine, GLITCH).id)[:8]
    assert _flag(engine, key=prefix).flag.activity_key == GLITCH
    assert _unflag(engine, key=str(_row(engine, GLITCH).id)[:8]).flag.activity_key == GLITCH


def test_a_flag_takes_the_glitch_out_of_the_threshold_evidence_and_an_unflag_brings_it_back(mirror):
    """The threshold evidence reads the efforts on request: ``test_review``'s steady-trial review refuses the
    flagged recording as soon as the flag is applied, and stops refusing it once the flag is taken back."""
    from traen.analytics.threshold_state.output_review import review_output

    engine = mirror()

    def blocking() -> list[str]:
        with session_scope(engine) as s:
            row = s.get(ActivityResult, _row(engine, GLITCH).id)
            refusals = review_output(s, row, "threshold_pace_30min").refusals
        return [r for r in refusals if "glitch" in r or ATHLETE_FLAGGED in r]

    assert blocking() == []
    _flag(engine)
    # In the flag's words, with its reason (WP34): never the bare code, never "the transform flagged".
    assert blocking() == [flagged_refusal(REASON)]
    _unflag(engine)
    assert blocking() == []


def test_the_overview_reads_a_flagged_run_as_no_credible_run():
    data = SimpleNamespace(source_types={"raw-1": "running"})
    clean = SimpleNamespace(raw_activity_id="raw-1", max_speed_ms=6.2, anomalies=None)
    flagged = SimpleNamespace(raw_activity_id="raw-1", max_speed_ms=6.2, anomalies=[ATHLETE_FLAGGED])
    assert prepare.credible_run(data, clean) and not prepare.credible_run(data, flagged)


def test_a_self_report_keeps_its_flag_through_the_manual_write_path():
    """A hand-logged run is flagged like a recording, and a later write to it (the post-session record's RPE
    mirrored into its payload) transforms it through the same line."""
    engine = get_engine()
    log = ManualActivityLog(
        sport="run", title="Logged run", date=dt.date(2018, 5, 14), duration_minutes=40, distance_km=9.0, source="mcp",
    )
    with session_scope(engine) as s:
        key = log_manual_activity(s, log).activity_key
    _flag(engine, key=key, reason="typed the wrong distance")
    with session_scope(engine) as s:
        raw = s.execute(select(RawActivity).where(RawActivity.provider_activity_id == key)).scalar_one()
        assert mirror_report_into_manual_raw(s, raw, session_rpe=6, fields=frozenset({"session_rpe"}))
    row = _row(engine, key)
    assert row.rpe == 6 and ATHLETE_FLAGGED in row.anomalies


# ── the commands ─────────────────────────────────────────────────────────────


def test_the_commands_flag_list_and_unflag(mirror, cli_subject):
    """What the operator types and reads. Stdout alone is the answer; the logs go to stderr."""
    mirror()
    assert runner.invoke(app, ["flags"]).stdout.strip() == "no flagged recordings"

    flagged = runner.invoke(app, ["flag", GLITCH, "--reason", REASON])
    assert flagged.exit_code == 0, flagged.output
    lines = flagged.stdout.splitlines()
    assert lines[0] == f"flagged {GLITCH} (run, {OLD_DAYS[GLITCH].isoformat()}): {REASON}"
    # No threshold rests on these two runs (no HR window, no test), so none moves; the command that would
    # re-score the sessions after it is named all the same (WP34, owner choice 1), from the day after the
    # recording, the first day scored on thresholds that can rest on it (E-S185).
    after = (OLD_DAYS[GLITCH] + dt.timedelta(days=1)).isoformat()
    assert lines[1:] == [
        "  no threshold the load model scores with moved on the day after the recording or today; days in "
        f"between may still have moved: `traen db retransform --since {after} --dry-run` shows them",
        "  this recording was re-scored; other sessions keep the load they were scored with until "
        f"`traen db retransform --since {after}` re-scores them (add --dry-run first to "
        "see what moves); after an all-out ride, the next sync re-scores the rides around it",
    ]

    again = runner.invoke(app, ["flag", GLITCH, "--reason", "twice"])
    assert again.exit_code == 1 and "already flagged" in again.stderr

    listed = json.loads(runner.invoke(app, ["flags", "--json"]).stdout)
    assert [(f["activity_key"], f["reason"], f["unflagged_at"]) for f in listed] == [(GLITCH, REASON, None)]
    assert listed[0]["activity_day"] == OLD_DAYS[GLITCH].isoformat() and listed[0]["sport"] == "run"

    unflagged = runner.invoke(app, ["unflag", GLITCH, "--json"])
    assert unflagged.exit_code == 0, unflagged.output
    outcome = json.loads(unflagged.stdout)
    assert outcome["anomalies"] == [] and outcome["flag"]["unflagged_at"] is not None
    assert outcome["retransformed"] is True and set(outcome) == {
        "flag", "anomalies", "retransformed", "thresholds_changed", "retransform_command", "declared_from_recording",
    }
    assert outcome["thresholds_changed"] == [] and outcome["declared_from_recording"] == []
    assert outcome["retransform_command"] == f"traen db retransform --since {after}"

    assert runner.invoke(app, ["unflag", GLITCH]).exit_code == 1
    assert runner.invoke(app, ["flags"]).stdout.strip() == "no flagged recordings"
    (history,) = runner.invoke(app, ["flags", "--all"]).stdout.splitlines()
    assert history.startswith(f"{GLITCH}  (run, {OLD_DAYS[GLITCH].isoformat()})  flagged ")
    assert ", unflagged " in history and history.endswith(f": {REASON}")


def test_an_unflag_of_an_activity_the_mirror_dropped_only_stamps_the_flag(mirror, cli_subject):
    """The mirror is a cache: a flag outlives its raw. Unflagging it then retransforms nothing, and says so."""
    engine = mirror()
    _flag(engine)
    with session_scope(engine) as s:
        raw_id = s.execute(select(RawActivity.id).where(RawActivity.provider_activity_id == GLITCH)).scalar_one()
        result_ids = select(ActivityResult.id).where(ActivityResult.raw_activity_id == raw_id)
        for child in (ActivitySplit, PeakEffort, ActivityStream):
            s.execute(delete(child).where(child.activity_result_id.in_(result_ids)))
        s.execute(delete(ActivityResult).where(ActivityResult.raw_activity_id == raw_id))
        s.execute(delete(RawActivity).where(RawActivity.id == raw_id))

    unflagged = runner.invoke(app, ["unflag", GLITCH])

    assert unflagged.exit_code == 0, unflagged.output
    assert unflagged.stdout.splitlines() == [
        f"unflagged {GLITCH} (not in the mirror): {REASON}",
        "  the mirror does not hold this activity, so nothing was retransformed",
    ]
    with session_scope(engine) as s:
        assert list_flags(s) == []


@pytest.mark.parametrize("args, code, says", [
    (["flag", "9100000099", "--reason", "nothing there"], 1, "not found"),
    (["flag", GLITCH, "--reason", "   "], 2, "reason"),
    (["flag", GLITCH], 2, "--reason"),
    (["unflag", HONEST], 1, "has no live flag"),
])
def test_the_commands_refuse_and_write_nothing(mirror, cli_subject, args, code, says):
    mirror()
    result = runner.invoke(app, args)
    assert result.exit_code == code and says in _ANSI.sub("", result.stderr), result.output
    engine = get_engine()
    with session_scope(engine) as s:
        assert s.execute(select(func.count()).select_from(ActivityFlag)).scalar_one() == 0
    assert not (_row(engine, GLITCH).anomalies or [])
