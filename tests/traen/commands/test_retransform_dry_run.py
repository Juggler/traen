"""The retransform dry run (session stimulus W3b's census tool): `traen db retransform
--dry-run` transforms in memory, on a read-only connection, and writes nothing.

The fixture is a run stored the way production stores runs before W3b: scored on HR.
Re-derived under D3 it scores on pace, so the report shows the run load, the HR-based
load, CTL and the `plan_compare` run delta moving, while the stored rows stay as they
were.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from collections import Counter

import pytest
from sqlalchemy import func, select, text, update
from typer.testing import CliRunner

from tests.traen.activity_fixtures import add_activity, add_raw
from tests.traen.analytics.execution_week import PLAN_WEEK_YAML, link_for, write_plan_week
from tests.traen.prediction_fixtures import issue_predictions
from traen.cli import app
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import create_read_only_engine, get_engine, open_session, session_scope
from traen.enums import HrLoadModel, LoadBasis, SportType
from traen.sync.service import SyncService
from traen.timezone import athlete_today

METRICS = {"lthr_run": 170, "resting_hr": 50, "threshold_speed": 3.5}
STORED_HR_LOAD = 40.0
PACE_LOAD = round(3300 / 3600 * ((10000 / 3300) / 3.5) ** 2 * 100, 1)  # 55:00 for 10 km off 3.5 m/s


@pytest.fixture
def anchors(monkeypatch):
    """The transform's anchors, fixed: the dry run's mechanics are under test here, not
    the threshold pipeline (which the retransform already reads through)."""
    monkeypatch.setattr(SyncService, "_get_athlete_metrics", lambda self, *, as_of: dict(METRICS))


def _monday() -> dt.date:
    today = athlete_today()
    return today - dt.timedelta(days=today.weekday())


def _raw_payload(day: dt.date, type_key: str = "running") -> dict:
    return {
        "activityId": 1,
        "activityType": {"typeKey": type_key},
        "startTimeGMT": f"{day.isoformat()} 07:00:00",
        "duration": 3300.0,
        "distance": 10000.0,
        "averageHR": 165.0,
    }


def _seed_hr_scored_run(
    session, day: dt.date, *, planned_session_id: str | None = None, intent: dict | None = None
) -> uuid.UUID:
    return add_activity(
        session, dt.datetime.combine(day, dt.time(7), tzinfo=dt.UTC), minutes=55, raw_data=_raw_payload(day),
        distance_km=10.0, load_score=STORED_HR_LOAD, load_basis=LoadBasis.HR, data_tier="partial",
        planned_session_id=planned_session_id, session_intent=intent,
    ).raw_activity_id


def _stored(session) -> list[tuple]:
    rows = session.execute(
        select(ActivityResult.raw_activity_id, ActivityResult.load_score, ActivityResult.load_basis)
    ).all()
    processed = session.execute(select(RawActivity.processed)).scalars().all()
    return sorted(rows) + [tuple(processed)]


def test_the_read_only_engine_refuses_a_write():
    with use_athlete(DEFAULT_ATHLETE_ID):  # a direct call: the command enters each athlete's scope
        ro = create_read_only_engine()
        try:
            with pytest.raises(Exception, match="read-only"), ro.begin() as conn:
                conn.execute(text("UPDATE raw_activities SET processed = false"))
        finally:
            ro.dispose()


def test_dry_run_reports_the_reload_diff_and_writes_nothing(tmp_path, monkeypatch, anchors):
    from traen.sync.retransform_dry_run import PLAN_COMPARE_WEEKS, retransform_dry_run

    with use_athlete(DEFAULT_ATHLETE_ID):  # a direct call: the command enters each athlete's scope
        monday = _monday()
        iso = monday.isocalendar()
        iso_week = f"{iso.year}-W{iso.week:02d}"
        week_yaml = PLAN_WEEK_YAML.replace('"2026-W24"', f'"{iso_week}"')
        monkeypatch.chdir(tmp_path)
        data_root = tmp_path / "athlete"
        write_plan_week(data_root, iso_week, week_yaml)
        # Written the day before (session stimulus W2c: the planned side is the record in force).
        issue_predictions(iso_week, {"threshold_speed": 3.5, "lthr_run": 170.0},
                          at=dt.datetime.combine(monday - dt.timedelta(days=1), dt.time(12), tzinfo=dt.timezone.utc))
        run_id = link_for(iso_week, week_yaml, sport="run")

        with open_session() as s:
            raw_id = _seed_hr_scored_run(s, monday, planned_session_id=run_id)
            _seed_hr_scored_run(s, monday - dt.timedelta(days=30))
            before = _stored(s)

        ro = create_read_only_engine()
        try:
            with session_scope(ro) as s:
                report = retransform_dry_run(s, detail=True)
        finally:
            ro.dispose()

        assert PLAN_COMPARE_WEEKS == 8
        assert report.raws_in_scope == 2 and report.derived == 2 and report.failed == 0
        assert report.changed_activities == 2
        (run,) = [p for p in report.per_sport if p.sport == "run"]
        assert run.load_before == 2 * STORED_HR_LOAD
        assert run.load_after == pytest.approx(2 * PACE_LOAD, abs=0.2)
        assert run.basis_before == {"hr": 2 * STORED_HR_LOAD}
        assert set(run.basis_after) == {"pace"}
        assert report.hr_basis_load_before == 2 * STORED_HR_LOAD
        assert report.hr_basis_load_after == 0.0
        assert report.run_hr_load_after > 0  # the internal load kept beside the pace load
        assert report.run_ctl_before is not None and report.run_ctl_after is not None
        assert report.run_ctl_after > report.run_ctl_before  # pace scores these runs higher
        assert report.ctl_after == report.run_ctl_after  # runs are the only sport here
        assert sum(report.run_load_gap_readings.values()) == 2

        (delta,) = report.plan_compare_run_deltas
        assert delta.iso_week == iso_week and delta.session_id == "s_cmp0000001"
        assert delta.actual_before == STORED_HR_LOAD and delta.basis_before == "hr"
        assert delta.actual_after == pytest.approx(PACE_LOAD, abs=0.1) and delta.basis_after == "pace"
        assert delta.delta_after == pytest.approx(delta.actual_after - delta.planned, abs=0.1)
        assert report.plan_compare_skipped == {}  # the seven weeks without a plan read as empty, not skipped

        changed = {c.raw_activity_id: c for c in report.changes}
        assert changed[str(raw_id)].basis_before == "hr" and changed[str(raw_id)].basis_after == "pace"

        with open_session() as s:
            assert _stored(s) == before  # nothing written: loads, bases and the queue flags


def test_a_week_plan_compare_cannot_read_is_named_not_dropped(monkeypatch, anchors):
    """Phase 2 review, P2-08: a database error inside plan_compare aborts the transaction, so
    every later week fails too and the session's commit says nothing. The report names each
    skipped week with the exception's class, and the rest of the census stands."""
    import traen.analytics.session_analysis.builtin_reads as reads
    from traen.sync.retransform_dry_run import PLAN_COMPARE_WEEKS, retransform_dry_run

    with use_athlete(DEFAULT_ATHLETE_ID):  # a direct call: the command enters each athlete's scope
        def failing_read(session, *, iso_week: str, as_of: str) -> dict:
            session.execute(text("SELECT census_probe_missing FROM raw_activities"))
            return {}

        monkeypatch.setattr(reads, "plan_compare", failing_read)
        with open_session() as s:
            _seed_hr_scored_run(s, _monday())
        ro = create_read_only_engine()
        try:
            with session_scope(ro) as s:
                report = retransform_dry_run(s)
        finally:
            ro.dispose()
        assert len(report.plan_compare_skipped) == PLAN_COMPARE_WEEKS
        assert "ProgrammingError" in report.plan_compare_skipped.values()  # the first week's own error
        assert report.plan_compare_run_deltas == []
        assert report.derived == 1 and [c.sport for c in report.label_changes] == ["run"]


def test_dry_run_since_scopes_the_raws_it_re_derives(anchors):
    from traen.sync.retransform_dry_run import retransform_dry_run

    with use_athlete(DEFAULT_ATHLETE_ID):  # a direct call: the command enters each athlete's scope
        monday = _monday()
        with open_session() as s:
            _seed_hr_scored_run(s, monday)
            _seed_hr_scored_run(s, monday - dt.timedelta(days=30))
        ro = create_read_only_engine()
        try:
            with session_scope(ro) as s:
                report = retransform_dry_run(s, since=monday - dt.timedelta(days=7))
        finally:
            ro.dispose()
        assert report.raws_in_scope == 1 and report.derived == 1
        (run,) = report.per_sport
        # The older run keeps its stored HR load; only the newer one moves.
        assert run.basis_after == {"hr": STORED_HR_LOAD, "pace": pytest.approx(PACE_LOAD, abs=0.2)}
        assert report.changes is None  # detail only on request


def test_a_database_error_in_one_raws_transform_is_counted_failed_and_the_census_goes_on(monkeypatch, anchors):
    """Each raw is derived in a savepoint of its own (H-1): a database error in one raw's transform
    aborts only that savepoint, so it is counted ``failed`` like any other failure, and the next
    raw's read does not find the transaction aborted (it crashed the whole census before)."""
    from traen.sync.retransform_dry_run import retransform_dry_run

    derive = SyncService.derive
    calls: list[int] = []

    def first_fails_in_the_database(self, raw, metrics, zone_sets):
        calls.append(1)
        if len(calls) == 1:
            self._db.execute(text("SELECT 1/0"))
        return derive(self, raw, metrics, zone_sets)

    monkeypatch.setattr(SyncService, "derive", first_fails_in_the_database)
    with use_athlete(DEFAULT_ATHLETE_ID):  # a direct call: the command enters each athlete's scope
        monday = _monday()
        with open_session() as s:
            _seed_hr_scored_run(s, monday)
            _seed_hr_scored_run(s, monday - dt.timedelta(days=30))
        ro = create_read_only_engine()
        try:
            with session_scope(ro) as s:
                report = retransform_dry_run(s)
        finally:
            ro.dispose()
        assert report.raws_in_scope == 2 and report.failed == 1 and report.derived == 1


def test_the_cli_prints_the_diff_per_subject_and_writes_nothing(anchors):
    from traen.db.context import use_athlete
    from traen.db.session import open_session
    from traen.db.tenancy import provision_user

    athlete = provision_user("dry-run@example.com")
    with use_athlete(athlete), open_session() as s:
        _seed_hr_scored_run(s, _monday())

    result = CliRunner().invoke(
        app, ["db", "retransform", "--all-history", "--athlete", "dry-run@example.com", "--dry-run"]
    )
    assert result.exit_code == 0, result.output
    out = json.loads(result.stdout)
    # Keyed by athlete id, never the login: the census answer is recorded in the repo, and
    # a subject is an email in production (phase 1 review P1-11).
    assert "dry-run@example.com" not in result.output
    report = out[str(athlete)]
    assert report["derived"] == 1 and report["changed_activities"] == 1
    assert report["per_sport"][0]["basis_after"].keys() == {"pace"}

    with use_athlete(athlete), open_session() as s:
        assert s.execute(select(ActivityResult.load_basis)).scalar_one() == LoadBasis.HR
        assert s.execute(select(func.count(RawActivity.id)).where(RawActivity.processed == False)).scalar_one() == 0  # noqa: E712


@pytest.mark.parametrize("flag", ["--detail", "--reverse"])
def test_a_dry_run_flag_without_dry_run_is_refused(flag):
    result = CliRunner().invoke(app, ["db", "retransform", "--all-history", "--athlete", "x", flag])
    assert result.exit_code == 2 and f"{flag} belongs to --dry-run" in result.stderr


def test_dry_run_reports_the_hr_models_effect_before_the_retransform(monkeypatch):
    """W3f (D6): with an observed HRmax, the re-derived HR load is Banister's TRIMP on
    that HRmax. The report names the model mix, and shows the published model's HR load
    and CTL beside what today's variant would give for the same rows, so the owner sees
    W3f's own share of the move before the retransform."""
    from traen.sync.retransform_dry_run import retransform_dry_run
    from traen.transformers.garmin import summary_hr_load_score

    with use_athlete(DEFAULT_ATHLETE_ID):  # a direct call: the command enters each athlete's scope
        hr_only = {"lthr_run": 170, "resting_hr": 50, "max_hr_run": 190}
        monkeypatch.setattr(SyncService, "_get_athlete_metrics", lambda self, *, as_of: dict(hr_only))
        with open_session() as s:
            _seed_hr_scored_run(s, _monday())
            _seed_hr_scored_run(s, _monday() - dt.timedelta(days=30))  # CTL needs a history
            before = _stored(s)

        ro = create_read_only_engine()
        try:
            with session_scope(ro) as s:
                report = retransform_dry_run(s, detail=True)
        finally:
            ro.dispose()

        published = summary_hr_load_score(165.0, 170, 50, 3300.0, model=HrLoadModel.TRIMP_HRMAX_MEN, hr_max=190)
        variant = summary_hr_load_score(165.0, 170, 50, 3300.0)
        assert published != variant
        assert report.hr_load_models_after == {"trimp_hrmax_men": 2}
        assert report.hr_basis_load_after == round(2 * published, 1)
        # Only runs on the hr basis here, so the hr-basis CTL is the whole CTL on each side.
        assert report.hr_basis_ctl_before == report.ctl_before is not None
        assert report.hr_basis_ctl_after == report.ctl_after is not None
        effect = report.hr_model_effect
        assert effect.activities == 2
        assert effect.hr_load_published == round(2 * published, 1)
        assert effect.hr_load_variant == round(2 * variant, 1)
        assert effect.ctl_published == report.ctl_after
        # CTL is linear in load and these two runs are all of it, so the variant's CTL is the
        # published one scaled by the variant's share (the report rounds both to 0.1).
        assert effect.ctl_variant == pytest.approx(effect.ctl_published * variant / published, abs=0.1)
        assert {c.hr_load_model_after for c in report.changes} == {"trimp_hrmax_men"}

        with open_session() as s:
            assert _stored(s) == before


def test_the_hr_models_effect_reflects_a_female_athletes_weighting(monkeypatch):
    """W3f with gap 14's scope amendment (2026-10-02): the dry run reads the transform's
    real inputs (``_get_athlete_metrics``, here with its anchors fixed), so a female
    athlete with an observed HRmax shows the women's model, and ``hr_model_effect``
    shows its HR load beside today's variant for the same rows."""
    import traen.sync.service as service_module
    from traen.db.context import current_athlete_id
    from traen.db.identity import Athlete
    from traen.sync.retransform_dry_run import retransform_dry_run
    from traen.transformers.garmin import summary_hr_load_score

    with use_athlete(DEFAULT_ATHLETE_ID):  # a direct call: the command enters each athlete's scope
        anchors_only = {"lthr_run": 170, "max_hr_run": 190}
        monkeypatch.setattr(service_module, "build_threshold_dict", lambda db, **kw: dict(anchors_only))
        monkeypatch.setattr(service_module, "observed_resting_hr", lambda db, as_of: type("R", (), {"value": 50})())
        with open_session() as s:
            # The athlete's own record (`athletes.sex`, the MCP pivot's D2).
            s.get(Athlete, current_athlete_id()).sex = "Female"
            _seed_hr_scored_run(s, _monday())

        ro = create_read_only_engine()
        try:
            with session_scope(ro) as s:
                report = retransform_dry_run(s)
        finally:
            ro.dispose()

        women = summary_hr_load_score(165.0, 170, 50, 3300.0, model=HrLoadModel.TRIMP_HRMAX_WOMEN, hr_max=190)
        men = summary_hr_load_score(165.0, 170, 50, 3300.0, model=HrLoadModel.TRIMP_HRMAX_MEN, hr_max=190)
        variant = summary_hr_load_score(165.0, 170, 50, 3300.0)
        assert len({women, men, variant}) == 3
        assert report.hr_load_models_after == {"trimp_hrmax_women": 1}
        assert report.hr_model_effect.activities == 1
        assert report.hr_model_effect.hr_load_published == women
        assert report.hr_model_effect.hr_load_variant == variant


def test_without_an_observed_hrmax_the_report_names_the_variant_and_no_effect(anchors):
    from traen.sync.retransform_dry_run import retransform_dry_run

    with use_athlete(DEFAULT_ATHLETE_ID):  # a direct call: the command enters each athlete's scope
        with open_session() as s:
            _seed_hr_scored_run(s, _monday())
        ro = create_read_only_engine()
        try:
            with session_scope(ro) as s:
                report = retransform_dry_run(s)
        finally:
            ro.dispose()
        assert report.hr_load_models_after == {"trimp_lthr": 1}
        assert report.hr_model_effect.activities == 0
        assert report.hr_model_effect.ctl_variant == report.hr_model_effect.ctl_published == report.ctl_after


def test_dry_run_counts_the_executed_labels_that_change_per_sport_and_pair(anchors):
    """W4a's census (D4 switches the executed band reader): per sport, how many re-derived
    activities change their executed label, per before->after pair; a label that stays is
    not counted, and the detail names each change. Nothing is written."""
    from traen.sync.retransform_dry_run import retransform_dry_run

    with use_athlete(DEFAULT_ATHLETE_ID):  # a direct call: the command enters each athlete's scope
        monday = _monday()
        with open_session() as s:
            changed_id = _seed_hr_scored_run(s, monday, intent={"primary": "tempo", "label_source": "bands"})
            _seed_hr_scored_run(s, monday - dt.timedelta(days=3))  # stored before any label existed
            before = _stored(s)
        ro = create_read_only_engine()
        try:
            with session_scope(ro) as s:
                first = retransform_dry_run(s, detail=True)
            # The same rows, re-derived again, carry the label the retransform would store.
            after_label = next(c.label_after for c in first.label_change_detail)
        finally:
            ro.dispose()

        assert after_label not in ("tempo", "none")
        (run,) = first.label_changes
        assert run.sport == "run" and run.derived == 2 and run.changed == 2
        assert run.pairs == {f"none->{after_label}": 1, f"tempo->{after_label}": 1}
        detail = {c.raw_activity_id: c for c in first.label_change_detail}
        assert detail[str(changed_id)].label_before == "tempo"
        assert detail[str(changed_id)].label_source_after is not None

        with open_session() as s:
            assert _stored(s) == before
            # Store the re-derived label on one row: it no longer counts as a change.
            row = s.execute(select(ActivityResult).where(ActivityResult.raw_activity_id == changed_id)).scalar_one()
            row.session_intent = {"primary": after_label}
        ro = create_read_only_engine()
        try:
            with session_scope(ro) as s:
                second = retransform_dry_run(s)
        finally:
            ro.dispose()
        (run,) = second.label_changes
        assert run.changed == 1 and run.pairs == {f"none->{after_label}": 1}
        assert second.label_change_detail is None  # detail only on request


def test_the_label_census_covers_activities_with_no_anchor(monkeypatch):
    """In production neither athlete has a usable run anchor, so a run re-derived with no
    anchor at all is the main path, not an edge: it still gets a label (the volume gate's,
    from duration and load) and the census counts it."""
    from traen.sync.retransform_dry_run import retransform_dry_run

    with use_athlete(DEFAULT_ATHLETE_ID):  # a direct call: the command enters each athlete's scope
        monkeypatch.setattr(SyncService, "_get_athlete_metrics", lambda self, *, as_of: {"resting_hr": 50})
        with open_session() as s:
            _seed_hr_scored_run(s, _monday(), intent={"primary": "tempo"})
        ro = create_read_only_engine()
        try:
            with session_scope(ro) as s:
                report = retransform_dry_run(s, detail=True)
        finally:
            ro.dispose()
        assert report.failed == 0 and report.derived == 1
        (run,) = report.label_changes
        assert run.derived == 1
        (change,) = report.label_change_detail
        assert change.label_before == "tempo" and change.label_after in ("recovery", "endurance", "unclassified")


def test_label_changes_count_only_moves_and_skip_superseded_rows():
    from traen.sync.retransform_dry_run import _label_changes

    def row(sport: SportType, intent: dict | None) -> ActivityResult:
        return ActivityResult(
            raw_activity_id=uuid.uuid4(), sport_type=sport, started_at=dt.datetime(2026, 9, 1, tzinfo=dt.UTC),
            duration_minutes=50, data_tier="full", generated_by="sync", session_intent=intent,
        )

    a, b, c, d = (uuid.uuid4() for _ in range(4))
    stored = {
        a: row(SportType.SWIM, {"primary": "tempo"}),
        b: row(SportType.SWIM, {"primary": "endurance"}),
        c: row(SportType.BIKE, {"primary": "endurance"}),
        d: row(SportType.RUN, {"primary": "recovery"}),
    }
    after = {a: stored[a], b: stored[b], c: stored[c], d: None}
    intents = {a: {"primary": "endurance"}, b: {"primary": "endurance"}, c: {"primary": "tempo"}}
    summary, detail = _label_changes(stored, after, intents)
    assert [(s.sport, s.derived, s.changed, s.pairs) for s in summary] == [
        ("bike", 1, 1, {"endurance->tempo": 1}),
        ("swim", 2, 1, {"tempo->endurance": 1}),
    ]
    assert len(detail) == 2


# ── before the full-history retransform: one order, every field, the anchors, the connection ─────

#: Four days of history; from the third on, a new FTP and threshold pace are in force.
HISTORY_DAYS = [dt.date(2026, 10, 5), dt.date(2026, 10, 6), dt.date(2026, 10, 7), dt.date(2026, 10, 8)]
ANCHORS_STORED = {
    "ftp": 250.0, "lthr_run": 170.0, "lthr_bike": 160.0, "threshold_speed": 3.6, "max_hr_run": 190.0, "resting_hr": 50,
}
ANCHORS_NEW = {**ANCHORS_STORED, "ftp": 262.0, "threshold_speed": 3.75}
#: Text the athlete's own title could carry: never in the report.
TITLE_MARKER = "ATHLETE-WORDS-7f3a"


def _anchors_on(monkeypatch, *, new_from: dt.date | None) -> None:
    """The transform's anchors per day: the stored set, or from ``new_from`` on the new one."""
    def metrics(self, *, as_of):
        return dict(ANCHORS_NEW if new_from is not None and as_of >= new_from else ANCHORS_STORED)

    monkeypatch.setattr(SyncService, "_get_athlete_metrics", metrics)


def _seed_history(session) -> dict[str, uuid.UUID]:
    """Six raws over four days, queued: a track session, a ride and an easy run with strides done on
    the watch's interval feature, and a Zwift ride, each with real FIT bytes; a summary-only run at
    the strides run's very start (a tie, which only the raw id orders); and a logged swim."""
    from tests.traen.transformers import fit_factory as ff
    from traen.schemas.manual_activity import ManualActivityLog

    track, ride = ff.track_session_with_standing_rests(), ff.ride_with_watch_steps()
    strides, zwift = ff.run_with_watch_steps(), ff.zwift_ride_without_hr_strap()
    garmin = {
        "track": (track.fit_bytes, track.listing, "2026-10-05 07:00:00"),
        "ride": (ride.fit_bytes, ride.listing, "2026-10-06 06:00:00"),
        "strides": (strides.fit_bytes, strides.listing, "2026-10-07 07:00:00"),
        "summary-run": (None, _raw_payload(HISTORY_DAYS[2]), "2026-10-07 07:00:00"),
        "zwift": (zwift.fit_bytes, zwift.listing, "2026-10-08 17:00:00"),
    }
    ids = {
        key: add_raw(session, key=key, raw_data={**listing, "activityId": key, "startTimeGMT": start},
                     fit_data=fit, processed=False).id
        for key, (fit, listing, start) in garmin.items()
    }
    log = ManualActivityLog(sport="swim", title="Pool", date=HISTORY_DAYS[1], duration_minutes=40, source="mcp")
    ids["pool"] = add_raw(session, key="pool", provider="manual", raw_data=log.model_dump(mode="json"),
                          generated_by="mcp", processed=False).id
    return ids


def _recording(monkeypatch, name: str) -> list[uuid.UUID]:
    """The raw ids ``SyncService.<name>`` is called with, in call order."""
    seen: list[uuid.UUID] = []
    real = getattr(SyncService, name)

    def wrapper(self, raw, *args, **kwargs):
        seen.append(raw.id)
        return real(self, raw, *args, **kwargs)

    monkeypatch.setattr(SyncService, name, wrapper)
    return seen


def test_a_dry_run_in_reverse_order_gives_the_same_figures_and_runs_the_real_passs_order(monkeypatch):
    """History must recalculate the same way every time (the owner's go for the full-history
    retransform, 2026-11-29). The dry run runs its raws in the real pass's order
    (``sync.service.in_start_order``), and ``--reverse`` runs the same raws backwards; the report
    is built in one order whichever ran, so the two agree byte for byte apart from ``order``. The
    tie at one start is the regression: the detail lists were sorted by start alone, so two
    activities sharing a start were listed in whichever order they had run.

    The same history also shows what else the report now compares: an FTP and a threshold pace
    raised from the third day move ``intensity_ratio`` there and only there, a stored title that
    differs is counted and named but never printed, and the anchors' change points are listed."""
    from traen.sync.retransform_dry_run import COMPARED_FIELDS, _interval_counts, retransform_dry_run

    with use_athlete(DEFAULT_ATHLETE_ID):  # a direct call: the command enters each athlete's scope
        _anchors_on(monkeypatch, new_from=None)
        real_order = _recording(monkeypatch, "_transform_raw")
        with open_session() as s:
            ids = _seed_history(s)
        with open_session() as s:
            assert SyncService(s).retransform() == {"transformed": 6, "transform_failed": 0}
            stored_title = s.execute(
                select(ActivityResult.title).where(ActivityResult.raw_activity_id == ids["ride"])
            ).scalar_one()
            s.execute(update(ActivityResult).where(ActivityResult.raw_activity_id == ids["ride"])
                      .values(title=f"{TITLE_MARKER} hills"))
            analyses = dict(s.execute(select(ActivityResult.raw_activity_id, ActivityResult.interval_analysis)).all())
        # The reps and sets compared are real ones: the track's ten 400s, the strides run's four.
        assert _interval_counts(analyses[ids["track"]])[0] == 10
        assert _interval_counts(analyses[ids["strides"]])[0] == 4
        names = {raw_id: key for key, raw_id in ids.items()}
        tie = sorted(["strides", "summary-run"], key=lambda k: ids[k])
        assert [names[i] for i in real_order] == ["track", "ride", "pool", *tie, "zwift"]  # a log without a time: noon

        _anchors_on(monkeypatch, new_from=HISTORY_DAYS[2])
        dry_order = _recording(monkeypatch, "derive")
        reports = {}
        ro = create_read_only_engine()
        try:
            for reverse in (False, True):
                dry_order.clear()
                with session_scope(ro) as s:
                    reports[reverse] = retransform_dry_run(s, detail=True, reverse=reverse)
                ran = list(dict.fromkeys(dry_order))  # a row the published HR model scores is derived twice
                assert ran == (real_order[::-1] if reverse else real_order)
        finally:
            ro.dispose()

        forward, backward = reports[False], reports[True]
        assert (forward.order, backward.order) == ("start", "reverse")
        assert forward.model_dump_json(exclude={"order"}) == backward.model_dump_json(exclude={"order"})

        assert (forward.raws_in_scope, forward.derived, forward.failed, forward.connection_retries) == (6, 6, 0, 0)
        by_sport = {c.sport: c for c in forward.field_changes}
        assert {sport: c.derived for sport, c in by_sport.items()} == {"bike": 2, "run": 3, "swim": 1}
        assert all(list(c.fields) == list(COMPARED_FIELDS) for c in by_sport.values())
        # Recalculated on the anchors it was stored with, nothing else moves: not the duration, not a rep.
        for field in ("duration_minutes", "reps", "sets", "structure", "zone_distribution", "peak_power_20min"):
            assert all(c.fields[field] == 0 for c in by_sport.values()), field
        assert by_sport["bike"].fields["title"] == 1 and by_sport["swim"].changed == 0

        detail = {names[uuid.UUID(c.raw_activity_id)]: c for c in forward.field_change_detail}
        ratio_moved = {key for key, c in detail.items() if "intensity_ratio" in c.fields}
        assert "zwift" in ratio_moved and "strides" in ratio_moved
        assert not ratio_moved & {"track", "ride", "pool"}  # before the new anchors: as stored
        zwift = detail["zwift"].numbers["intensity_ratio"]
        assert zwift[1] == pytest.approx(zwift[0] * 250 / 262, abs=0.001)  # the ratio is kept to 3 places
        assert detail["ride"].fields == ["title"] and detail["ride"].numbers == {}
        dumped = forward.model_dump_json()
        assert TITLE_MARKER not in dumped and (not stored_title or stored_title not in dumped)

        assert forward.anchors["ftp"] == [(HISTORY_DAYS[0], 250.0), (HISTORY_DAYS[2], 262.0)]
        assert forward.anchors["threshold_speed"] == [(HISTORY_DAYS[0], 3.6), (HISTORY_DAYS[2], 3.75)]
        assert forward.anchors["lthr_run"] == [(HISTORY_DAYS[0], 170.0)]
        assert forward.anchors["resting_hr"] == [(HISTORY_DAYS[0], 50.0)]
        assert forward.anchors["css"] == [] and "sex" not in forward.anchors


def _seed_three_runs() -> list[uuid.UUID]:
    monday = _monday()
    with open_session() as s:
        return [_seed_hr_scored_run(s, monday - dt.timedelta(days=d)) for d in (30, 3, 0)]


def _dropping_on(monkeypatch, raw_id: uuid.UUID, drop: str, *, times: int) -> tuple[Counter, list[int]]:
    """``SyncService.derive`` losing its connection on ``raw_id``'s first ``times`` calls: the
    connection invalidated, as SQLAlchemy does on a disconnect, or its backend terminated, a real
    drop (the driver's ``OperationalError``). Counts the calls per raw and keeps each lost backend."""
    derive = SyncService.derive
    calls: Counter = Counter()
    lost: list[int] = []

    def dropping(self, raw, metrics, zone_sets):
        calls[raw.id] += 1
        if raw.id == raw_id and calls[raw.id] <= times:
            lost.append(self._db.execute(text("SELECT pg_backend_pid()")).scalar_one())
            if drop == "invalidate":
                self._db.connection().invalidate()
            else:
                with get_engine().connect() as admin:
                    assert admin.execute(text("SELECT pg_terminate_backend(:pid, 5000)"), {"pid": lost[-1]}).scalar()
        return derive(self, raw, metrics, zone_sets)

    monkeypatch.setattr(SyncService, "derive", dropping)
    return calls, lost


@pytest.mark.parametrize("drop", ["invalidate", "terminate"])
def test_a_raw_whose_connection_drops_runs_once_more_on_a_fresh_read_only_connection(monkeypatch, anchors, drop):
    """A production dry run from the owner's PC hung on one activity and died with
    PendingRollbackError, and the whole report was lost: the connection dropped inside that raw's
    savepoint, and the next raw's read found the session unusable. Now the raw is rolled back and
    run once more on a fresh connection, counted once, and the report is the one an unbroken run
    gives (the stored rows were read before the drop and stay valid). The new connection is read
    only and stamped with the athlete, as the first was."""
    from traen.sync.retransform_dry_run import retransform_dry_run

    with use_athlete(DEFAULT_ATHLETE_ID):  # a direct call: the command enters each athlete's scope
        ids = _seed_three_runs()
        ro = create_read_only_engine()
        try:
            with session_scope(ro) as s:
                unbroken = retransform_dry_run(s, detail=True)
            calls, lost = _dropping_on(monkeypatch, ids[1], drop, times=1)
            with session_scope(ro) as s:
                report = retransform_dry_run(s, detail=True)
                assert s.execute(text("SELECT pg_backend_pid()")).scalar_one() not in lost
                stamp = s.execute(text("SELECT current_setting('app.athlete_id', true)")).scalar_one()
                assert stamp == str(DEFAULT_ATHLETE_ID)
                with pytest.raises(Exception, match="read-only"):
                    s.execute(text("UPDATE raw_activities SET processed = false"))
                s.rollback()
        finally:
            ro.dispose()

        assert len(lost) == 1 and calls == {ids[0]: 1, ids[1]: 2, ids[2]: 1}
        assert (report.raws_in_scope, report.derived, report.failed, report.connection_retries) == (3, 3, 0, 1)
        assert unbroken.connection_retries == 0
        assert report.model_dump(exclude={"connection_retries"}) == unbroken.model_dump(exclude={"connection_retries"})


def test_a_rollback_that_meets_the_dead_link_too_gives_way_to_a_fresh_connection(monkeypatch, anchors):
    """The rollback after a lost connection can fail on the same dead link; the session's connection
    is then dropped outright, and the raw still runs once more on a fresh one."""
    from sqlalchemy.exc import OperationalError
    from sqlalchemy.orm import Session

    from traen.sync.retransform_dry_run import retransform_dry_run

    with use_athlete(DEFAULT_ATHLETE_ID):  # a direct call: the command enters each athlete's scope
        ids = _seed_three_runs()
        calls, lost = _dropping_on(monkeypatch, ids[1], "terminate", times=1)
        rollback, refused = Session.rollback, []

        def rollback_on_a_dead_link(self):
            if lost and not refused:
                refused.append(1)
                raise OperationalError("ROLLBACK", {}, Exception("the link is gone"))
            return rollback(self)

        monkeypatch.setattr(Session, "rollback", rollback_on_a_dead_link)
        ro = create_read_only_engine()
        try:
            with session_scope(ro) as s:
                report = retransform_dry_run(s)
        finally:
            ro.dispose()
        assert refused == [1] and calls[ids[1]] == 2
        assert (report.derived, report.failed, report.connection_retries) == (3, 0, 1)


def test_a_raw_that_loses_its_connection_twice_is_counted_failed_and_the_census_goes_on(monkeypatch, anchors):
    from traen.sync.retransform_dry_run import retransform_dry_run

    with use_athlete(DEFAULT_ATHLETE_ID):  # a direct call: the command enters each athlete's scope
        ids = _seed_three_runs()
        calls, _ = _dropping_on(monkeypatch, ids[1], "invalidate", times=2)
        ro = create_read_only_engine()
        try:
            with session_scope(ro) as s:
                report = retransform_dry_run(s, detail=True)
        finally:
            ro.dispose()
        assert calls[ids[1]] == 2 and calls[ids[2]] == 1  # the raw after it reads on a fresh connection
        assert (report.derived, report.failed, report.connection_retries) == (2, 1, 1)
        assert {c.raw_activity_id for c in report.changes} == {str(ids[0]), str(ids[2])}


def test_progress_and_a_slow_raw_go_to_stderr_and_stdout_stays_the_json(monkeypatch, anchors):
    """A dry run over five years of history runs for a while: every ``PROGRESS_EVERY`` raws it says
    how far it is, and a raw past ``SLOW_RAW_S`` is named (here every raw is), on stderr, so stdout
    stays the one JSON object."""
    import traen.sync.retransform_dry_run as dry
    from traen.db.tenancy import provision_user

    monkeypatch.setattr(dry, "PROGRESS_EVERY", 1)
    monkeypatch.setattr(dry, "SLOW_RAW_S", 0.0)
    athlete = provision_user("dry-run-progress@example.com")
    with use_athlete(athlete), open_session() as s:
        raw_ids = [_seed_hr_scored_run(s, _monday() - dt.timedelta(days=d)) for d in (0, 1)]

    args = ["db", "retransform", "--all-history", "--athlete", "dry-run-progress@example.com", "--dry-run", "--reverse"]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)[str(athlete)]
    assert report["order"] == "reverse" and report["derived"] == 2
    assert "retransform dry run: 1/2 raws, " in result.stderr and "retransform dry run: 2/2 raws, " in result.stderr
    for raw_id in raw_ids:
        assert f"retransform dry run: raw {raw_id} took " in result.stderr


def test_the_read_only_engine_keeps_its_link_alive_and_replaces_a_connection_that_died_idle():
    from traen.db.session import READ_ONLY_KEEPALIVES

    with use_athlete(DEFAULT_ATHLETE_ID):  # every transaction stamps the tenant
        ro = create_read_only_engine()
        try:
            with ro.connect() as conn:
                dsn = conn.connection.dbapi_connection.info.dsn
                pid = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
            assert all(f"{key}={value}" in dsn for key, value in READ_ONLY_KEEPALIVES.items())
            with get_engine().connect() as admin:
                assert admin.execute(text("SELECT pg_terminate_backend(:pid, 5000)"), {"pid": pid}).scalar()
            # The pooled connection died while it sat idle: the pre-ping replaces it at checkout.
            with ro.connect() as conn:
                assert conn.execute(text("SELECT pg_backend_pid()")).scalar_one() != pid
                assert conn.execute(text("SHOW transaction_read_only")).scalar_one() == "on"
        finally:
            ro.dispose()


def test_field_changes_name_the_structure_pair():
    """WORKLOG D239's read-back: a structure change is counted per ``before->after`` pair and the
    detail gives both sides (the detector's vocabulary), beside the drift figure's numbers."""
    from types import SimpleNamespace

    from traen.sync.retransform_dry_run import COMPARED_FIELDS, _Compared, _field_changes

    blank = dict.fromkeys(COMPARED_FIELDS)
    raw_run, raw_ride = uuid.uuid4(), uuid.uuid4()
    started = dt.datetime(2026, 11, 22, 9, 0)
    before = {
        raw_run: _Compared(**{**blank, "structure": "stochastic", "hr_pace_decoupling": None}),
        raw_ride: _Compared(**{**blank, "structure": "continuous", "hr_pace_decoupling": 7.74}),
    }
    after_rows = {
        raw_run: SimpleNamespace(sport_type=SportType.RUN, started_at=started),
        raw_ride: SimpleNamespace(sport_type=SportType.BIKE, started_at=started),
    }
    after = {
        raw_run: _Compared(**{**blank, "structure": "continuous", "hr_pace_decoupling": 1.2}),
        raw_ride: _Compared(**{**blank, "structure": "continuous", "hr_pace_decoupling": 2.1}),
    }
    summary, detail = _field_changes(before, after_rows, after)
    by_sport = {c.sport: c for c in summary}
    assert by_sport["run"].structure_pairs == {"stochastic->continuous": 1}
    assert by_sport["bike"].structure_pairs == {}
    by_raw = {uuid.UUID(c.raw_activity_id): c for c in detail}
    assert by_raw[raw_run].structure == ("stochastic", "continuous")
    assert by_raw[raw_run].numbers["hr_pace_decoupling"] == (None, 1.2)
    assert by_raw[raw_ride].structure is None and by_raw[raw_ride].numbers["hr_pace_decoupling"] == (7.74, 2.1)
