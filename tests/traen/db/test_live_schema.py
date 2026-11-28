"""The census tools read at the live schema (session stimulus: the census tools against
production's schema, a phase-1 census defect fixed in phase 2).

The design session runs every census on production, read-only, with the branch's code,
before the merge, so production sits at ``main``'s Alembic head without the program's
migrations. These tests put the test database there — downgraded to the ``down_revision``
of the program's first migration, never a hardcoded id, so a restack that re-points that
migration moves the test with it — and run each census tool as the design session runs it:
it runs, writes nothing and reports. The mechanism itself (``traen.db.live_schema``) is
tested on probe models: a mapped column the live table lacks reads as None and is never
selected, a mapped table the database lacks reads as empty, and nothing stays installed
after the context. At the branch's head there is no gap, and nothing is installed.
"""

from __future__ import annotations

import json
import uuid
from contextlib import contextmanager

import pytest
import sqlalchemy as sa
from alembic.script import ScriptDirectory
from sqlalchemy import ForeignKey, select
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship
from typer.testing import CliRunner

from alembic import command
from scripts.harness import ci_infra
from tests.traen.analytics.execution_week import PLAN_WEEK_YAML, link_for, write_plan_week
from tests.traen.commands.test_retransform_dry_run import METRICS, _monday, _seed_hr_scored_run
from tests.traen.engines import create_db_engine
from traen.cli import app
from traen.db.context import use_athlete
from traen.db.live_schema import at_live_schema, live_schema_gap
from traen.db.migrate import alembic_config
from traen.db.models import (
    ActivityResult,
)
from traen.db.session import create_read_only_engine, dispose_engines, get_engine, open_session, session_scope
from traen.sync.service import SyncService

#: The session-stimulus program's first migration (W3b's ``hr_load_score``). Its
#: ``down_revision`` is main's head — production's schema until the program merges.
PROGRAM_FIRST_REVISION = "b7d3f9a2c4e6"

#: What the program's migrations add so far, and what the tools must read as None.
PROGRAM_COLUMNS = {"hr_load_score", "hr_load_model"}


def mains_head() -> str:
    script = ScriptDirectory.from_config(alembic_config())
    down = script.get_revision(PROGRAM_FIRST_REVISION).down_revision
    assert isinstance(down, str), "the program's first migration revises exactly one revision"
    return down


def _activity_columns(engine) -> set[str]:  # noqa: ANN001
    with engine.connect() as conn:
        rows = conn.execute(
            sa.text("SELECT column_name FROM information_schema.columns WHERE table_name = 'activity_results'")
        )
        return {row[0] for row in rows}


def _snapshot(engine) -> list[tuple]:  # noqa: ANN001
    """Every stored figure a census could write, read with plain SQL (no ORM mapping)."""
    with engine.connect() as conn:
        results = conn.execute(
            sa.text("SELECT id, load_score, load_basis, session_intent::text FROM activity_results ORDER BY id")
        ).all()
        raws = conn.execute(sa.text("SELECT id, processed FROM raw_activities ORDER BY id")).all()
        plans = conn.execute(sa.text("SELECT count(*) FROM plan_revisions")).all()
    return [*results, *raws, *plans]


@contextmanager
def _at_mains_head():
    """The test database at main's head for the block; back at the branch's head after."""
    config = alembic_config()
    engine = create_db_engine()
    try:
        dispose_engines()
        command.downgrade(config, mains_head())
        # Pooled connections hold plans prepared against the dropped enum type.
        dispose_engines()
        yield engine
    finally:
        command.upgrade(config, "head")
        engine.dispose()
        dispose_engines()


# ── the mechanism, on probe models ──────────────────────────────────────────


class _Probe(DeclarativeBase):
    pass


class _ProbeActivity(_Probe):
    """A model on the real ``activity_results`` table, with one column it lacks."""

    __tablename__ = "activity_results"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    load_score: Mapped[float | None]
    census_probe_ghost: Mapped[float | None]
    absents: Mapped[list[_ProbeAbsent]] = relationship(back_populates="activity")


class _ProbeAbsent(_Probe):
    """A model on a table no database has."""

    __tablename__ = "census_probe_absent"
    id: Mapped[int] = mapped_column(primary_key=True)
    activity_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("activity_results.id"))
    activity: Mapped[_ProbeActivity] = relationship(back_populates="absents")


def _one_stored_run() -> uuid.UUID:
    with open_session() as s:
        _seed_hr_scored_run(s, _monday())
        return s.execute(select(ActivityResult.id)).scalar_one()


def test_a_missing_column_reads_as_none_and_a_missing_table_as_empty():
    result_id = _one_stored_run()
    ro = create_read_only_engine()
    try:
        gap = live_schema_gap(ro, _Probe)
        assert gap.missing_columns == {"activity_results": frozenset({"census_probe_ghost"})}
        assert gap.missing_tables == {"census_probe_absent"}
        assert "activity_results.census_probe_ghost" in gap.describe()

        # The defect: without the context, the ORM selects what the table lacks.
        with Session(ro) as s, pytest.raises(ProgrammingError, match="census_probe_ghost"):
            s.execute(select(_ProbeActivity)).scalars().all()

        with at_live_schema(ro, _Probe), Session(ro) as s:
            (row,) = s.execute(select(_ProbeActivity)).scalars().all()
            assert row.id == result_id and row.load_score is not None
            assert row.census_probe_ghost is None  # "not derived yet"
            assert s.get(_ProbeActivity, result_id) is row
            assert row.absents == []  # a relationship into the missing table loads nothing
            assert s.execute(select(_ProbeAbsent)).scalars().all() == []
            assert s.get(_ProbeAbsent, 1) is None
            joined = select(_ProbeActivity).join(_ProbeAbsent)
            assert s.execute(joined).scalars().all() == []
            # An aliased entity is left out the same way.
            alias = sa.orm.aliased(_ProbeActivity)
            assert s.execute(select(alias)).scalars().one().census_probe_ghost is None

        # Nothing stays installed after the context.
        with Session(ro) as s, pytest.raises(ProgrammingError, match="census_probe_ghost"):
            s.execute(select(_ProbeActivity)).scalars().all()
    finally:
        ro.dispose()


def test_at_the_branchs_head_there_is_no_gap_and_nothing_changes():
    """At the branch's head the models and the database agree: the tools behave as before."""
    ro = create_read_only_engine()
    try:
        gap = live_schema_gap(ro)
        assert gap.empty, gap.describe()
        with at_live_schema(ro) as held:
            assert held.empty
    finally:
        ro.dispose()


def test_mains_head_is_read_from_the_program_s_first_migration():
    config = alembic_config()
    script = ScriptDirectory.from_config(config)
    head = mains_head()
    assert head != PROGRAM_FIRST_REVISION
    # The program's revisions are the ones between main's head and the branch's head.
    program = {r.revision for r in script.iterate_revisions("heads", head)}
    assert PROGRAM_FIRST_REVISION in program and head not in program


# ── the census tools, at main's head ────────────────────────────────────────


def test_the_retransform_dry_run_runs_at_mains_head_and_writes_nothing(monkeypatch):
    from traen.db.tenancy import provision_user

    athlete = provision_user("census-live-schema@example.com")
    with use_athlete(athlete), open_session() as s:
        raw_id = _seed_hr_scored_run(s, _monday())
        # A value the branch's column holds; at main's head it does not exist.
        s.execute(sa.update(ActivityResult).values(hr_load_score=12.0))

    with _at_mains_head() as engine:
        assert not (_activity_columns(engine) & PROGRAM_COLUMNS)
        with use_athlete(athlete):
            before = _snapshot(engine)
        # The defect this fixes: an ORM select of the branch's model fails at main's head.
        with use_athlete(athlete), session_scope(engine) as s, pytest.raises(ProgrammingError, match="hr_load"):
            s.execute(select(ActivityResult)).scalars().all()

        def dry_run() -> tuple[dict, str]:
            result = CliRunner().invoke(
                app,
                ["db", "retransform", "--all-history", "--athlete", "census-live-schema@example.com",
                 "--dry-run", "--detail"],
            )
            assert result.exit_code == 0, result.output
            return json.loads(result.stdout)[str(athlete)], result.stderr

        # As the design session runs it: the anchors come through the threshold pipeline,
        # whose own ActivityResult select is the read that failed in phase 1's census.
        report, stderr = dry_run()
        assert "activity_results.hr_load_score" in stderr and "activity_results.hr_load_model" in stderr
        assert report["raws_in_scope"] == 1 and report["derived"] == 1 and report["failed"] == 0
        (run,) = report["per_sport"]
        assert run["sport"] == "run" and run["basis_before"] == {"hr": 40.0}
        assert [c["sport"] for c in report["label_changes"]] == ["run"]

        # With a threshold pace and an LTHR in force, the in-memory "after" side carries
        # what the branch computes, the columns main lacks included.
        monkeypatch.setattr(SyncService, "_get_athlete_metrics", lambda self, *, as_of: dict(METRICS))
        report, _ = dry_run()
        (run,) = report["per_sport"]
        assert run["basis_before"] == {"hr": 40.0} and set(run["basis_after"]) == {"pace"}
        assert report["run_hr_load_after"] > 0
        (change,) = report["changes"]
        assert change["raw_activity_id"] == str(raw_id)
        assert change["hr_load_after"] > 0 and change["hr_load_model_after"] is not None
        with use_athlete(athlete):
            assert _snapshot(engine) == before  # nothing written

        # The read-only connection still refuses a write, context or not.
        ro = create_read_only_engine()
        try:
            refused = pytest.raises(Exception, match="read-only")
            with use_athlete(athlete), at_live_schema(ro), refused, ro.begin() as conn:
                conn.execute(sa.text("UPDATE raw_activities SET processed = false"))
        finally:
            ro.dispose()
    assert PROGRAM_COLUMNS <= _activity_columns(get_engine())


def test_the_dry_runs_plan_compare_reads_at_mains_head(tmp_path, monkeypatch):
    """Phase 2 review, P2-08: the reload diff's plan_compare deltas at production's schema.
    plan_compare reads the matched run through the entity and the week through its own
    engine; at main's head both read, the delta is reported, and no week is skipped. (A
    failure there would name its week in plan_compare_skipped, never read as no plan.)"""
    from tests.traen.commands.test_retransform_dry_run import STORED_HR_LOAD
    from traen.sync.retransform_dry_run import retransform_dry_run

    monday = _monday()
    iso = monday.isocalendar()
    iso_week = f"{iso.year}-W{iso.week:02d}"
    week_yaml = PLAN_WEEK_YAML.replace('"2026-W24"', f'"{iso_week}"')
    monkeypatch.chdir(tmp_path)
    data_root = tmp_path / "athlete"
    write_plan_week(data_root, iso_week, week_yaml)
    with open_session() as s:
        _seed_hr_scored_run(s, monday, planned_session_id=link_for(iso_week, week_yaml, sport="run"))

    with _at_mains_head() as engine:
        assert not (_activity_columns(engine) & PROGRAM_COLUMNS)
        before = _snapshot(engine)
        ro = create_read_only_engine()
        try:
            with at_live_schema(ro) as gap, session_scope(ro) as s:
                assert not gap.empty
                report = retransform_dry_run(s)
        finally:
            ro.dispose()
        assert _snapshot(engine) == before  # nothing written
    assert report.plan_compare_skipped == {}
    (delta,) = report.plan_compare_run_deltas
    assert delta.iso_week == iso_week and delta.session_id == "s_cmp0000001"
    assert delta.actual_before == STORED_HR_LOAD and delta.basis_before == "hr"


# ── the guard: only the census entry points read at the live schema ─────────


def test_the_harness_confines_the_live_schema_to_the_census_entry_points(tmp_path):
    assert ci_infra.check_census_live_schema_confined().ok  # the real tree
    for rel in ("traen/commands/db.py", "traen/app/planted.py", "scripts/planted.py", "traen/db/planted.py"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
    entry = "from traen.db.live_schema import at_live_schema\n"
    dry_run = "def _dry_run():\n    from traen.db.live_schema import at_live_schema\n"
    (tmp_path / "traen/commands/db.py").write_text(dry_run, encoding="utf-8")
    assert ci_infra.check_census_live_schema_confined(tmp_path).ok
    (tmp_path / "traen/app/planted.py").write_text("from traen.db import live_schema\n", encoding="utf-8")
    (tmp_path / "scripts/planted.py").write_text("import traen.db.live_schema\n", encoding="utf-8")
    result = ci_infra.check_census_live_schema_confined(tmp_path)
    assert not result.ok
    assert "traen/app/planted.py" in result.detail and "scripts/planted.py" in result.detail

    # Phase 2 review, P2-09: a sibling's relative import, and the census entry file's writer.
    for rel in ("traen/app/planted.py", "scripts/planted.py"):
        (tmp_path / rel).unlink()
    (tmp_path / "traen/db/planted.py").write_text("from .live_schema import at_live_schema\n", encoding="utf-8")
    result = ci_infra.check_census_live_schema_confined(tmp_path)
    assert not result.ok and "traen/db/planted.py:1 imports traen.db.live_schema" in result.detail
    (tmp_path / "traen/db/planted.py").unlink()
    writer = dry_run + "def db_retransform():\n    from traen.db import live_schema\n"
    (tmp_path / "traen/commands/db.py").write_text(writer, encoding="utf-8")
    result = ci_infra.check_census_live_schema_confined(tmp_path)
    assert not result.ok
    assert "traen/commands/db.py:4 imports traen.db.live_schema outside _dry_run()" in result.detail
    (tmp_path / "traen/commands/db.py").write_text(entry, encoding="utf-8")  # at module level
    assert not ci_infra.check_census_live_schema_confined(tmp_path).ok
