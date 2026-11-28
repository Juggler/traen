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

import pytest
from sqlalchemy import func, select, text
from typer.testing import CliRunner

from tests.traen.activity_fixtures import add_activity
from tests.traen.analytics.execution_week import PLAN_WEEK_YAML, link_for, write_plan_week
from tests.traen.prediction_fixtures import issue_predictions
from traen.cli import app
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import create_read_only_engine, open_session, session_scope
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
    out = json.loads(result.output)
    # Keyed by athlete id, never the login: the census answer is recorded in the repo, and
    # a subject is an email in production (phase 1 review P1-11).
    assert "dry-run@example.com" not in result.output
    report = out[str(athlete)]
    assert report["derived"] == 1 and report["changed_activities"] == 1
    assert report["per_sport"][0]["basis_after"].keys() == {"pace"}

    with use_athlete(athlete), open_session() as s:
        assert s.execute(select(ActivityResult.load_basis)).scalar_one() == LoadBasis.HR
        assert s.execute(select(func.count(RawActivity.id)).where(RawActivity.processed == False)).scalar_one() == 0  # noqa: E712


def test_detail_without_dry_run_is_refused():
    result = CliRunner().invoke(app, ["db", "retransform", "--all-history", "--athlete", "x", "--detail"])
    assert result.exit_code == 2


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
