"""Plan files -> the plan store (``tests.traen.plan_import``), the test suite's seed path.

Fidelity: ids byte-preserved, ordinal = file order, raw parsed subtrees stored
verbatim. Idempotent: a re-run on unchanged files is a full no-op (no new
revisions). Changed entities upsert with a new revision row;
removed entities tombstone-then-delete.

The reconcile deletes entities absent from the files, so the wipe guard is
part of the contract: a missing root directory is always fatal, and a root
holding no importable files is fatal without ``allow_empty``.
"""

from pathlib import Path

import pytest
from sqlalchemy import select

from tests.traen.plan_import import CoachImportError, import_files
from tests.traen.plan_rows import macro_row
from traen.db.coach import seed_athlete
from traen.db.coach_models import PlanMacro, PlanRevision, PlanSession, PlanWeek
from traen.db.scoped import get_plan_session, get_week
from traen.db.session import get_engine, session_scope
from traen.plan.loader import PlanLoadError

PLAN_YAML = """\
# header comment — must not affect import
athlete_profile:
  name: "Test Athlete"
  sports: ["run"]
  injuries:
    - id: i_0000000a01
      location: "Left calf"
      status: "monitoring"
goal_races:
  - id: r_0000000a01
    name: "Test Half"
    date: "2026-09-19"
    priority: B
    sport: run
blocks:
  - name: "Base"
    start_date: 2026-06-29
    end_date: 2026-07-12
    focus: aerobic_base
    notes: base block
    exit_criteria:
      - description: "CTL at least 40 entering the build"
        verify: load
weekly_availability:
  mon: 1.5
availability_windows:
  - id: a_0000000a01
    declared_at: "2026-06-20"
    start_date: 2026-07-01
    end_date: 2026-07-14
    hours: {mon: 4.0}
    reason: Training camp
notes: season notes v1
"""


def _session_yaml(session_id: str, day: str, title: str) -> str:
    return f"""\
  - id: {session_id}
    day: {day}
    sport: run
    title: "{title}"
    purpose: easy aerobic run
    export_to_garmin: true
    export_zwo: false
    prescription:
      description: easy run, quiet feet
      general_info:
        title: "Easy Run"
        purpose: easy aerobic run
        workout_type: easy
        estimated_duration_minutes: 40.0
        difficulty: 3
      session_structure:
        - type: segment
          name: Easy run
          intent: work
          activity: run
          description: relaxed
          prescription:
            mode: time
            time_minutes: 32.0
          targets:
            rpe:
              min: 2
              max: 3
"""


def _week_yaml(iso_week: str = "2026-W28", title_a: str = "Run A", second: bool = True) -> str:
    text = f'iso_week: "{iso_week}"\nnotes: week notes\nsessions:\n'
    text += _session_yaml("s_aaaaaaaaaa", "tue", title_a)
    if second:
        text += _session_yaml("s_bbbbbbbbbb", "wed", "Run B")
    return text


def _write_root(tmp_path: Path, *, week_yaml: str | None = None) -> Path:
    plan_root = tmp_path / "plan"
    (plan_root / "weeks").mkdir(parents=True, exist_ok=True)
    (plan_root / "plan.yaml").write_text(PLAN_YAML, encoding="utf-8")
    (plan_root / "weeks" / "2026-W28.yaml").write_text(week_yaml or _week_yaml(), encoding="utf-8")
    return plan_root


def _engine(tmp_path: Path):
    engine = get_engine()
    seed_athlete(engine)  # the default athlete + its coach_meta; the schema is at head
    return engine


def test_first_import_populates_the_plan_faithfully(tmp_path):
    plan_root = _write_root(tmp_path)
    engine = _engine(tmp_path)

    result = import_files(engine, plan_root, reason="backfill")

    assert result.changed is True
    assert result.macro.inserted == 1
    assert result.weeks.inserted == 1
    assert result.sessions.inserted == 2

    with session_scope(engine) as s:
        # ids byte-preserved, ordinal = file order
        rows = s.execute(select(PlanSession).order_by(PlanSession.ordinal)).scalars().all()
        assert [r.id for r in rows] == ["s_aaaaaaaaaa", "s_bbbbbbbbbb"]
        assert [r.ordinal for r in rows] == [0, 1]
        assert rows[0].title == "Run A"
        # prescription stored as the raw parsed subtree
        assert rows[0].prescription["general_info"]["workout_type"] == "easy"
        assert rows[0].prescription["session_structure"][0]["targets"]["rpe"] == {"min": 2, "max": 3}

        macro = s.execute(select(PlanMacro)).scalar_one()
        assert macro.notes == "season notes v1"
        assert macro.athlete_profile["name"] == "Test Athlete"
        assert macro.goal_races[0]["date"] == "2026-09-19"
        # unquoted YAML dates are normalised to ISO strings for JSON storage
        assert macro.blocks[0]["start_date"] == "2026-06-29"

        # revision rows: macro + week + 2 sessions
        revs = s.execute(select(PlanRevision)).scalars().all()
        assert len(revs) == 4
        assert {r.author for r in revs} == {"human"}
        assert {r.reason for r in revs} == {"backfill"}


def test_reimport_unchanged_is_a_full_noop(tmp_path):
    plan_root = _write_root(tmp_path)
    engine = _engine(tmp_path)
    import_files(engine, plan_root)

    result = import_files(engine, plan_root)

    assert result.changed is False
    assert result.sessions.unchanged == 2
    assert result.sessions.inserted == result.sessions.updated == result.sessions.deleted == 0
    with session_scope(engine) as s:
        assert len(s.execute(select(PlanRevision)).scalars().all()) == 4  # no new revisions


def test_reimport_resurrected_entities_continue_revision_numbering(tmp_path):
    """Entities removed from the files then re-added must CONTINUE their
    revision history on re-import — not restart at 1 and collide with the
    tombstone rows already in *_revisions."""
    w29 = 'iso_week: "2026-W29"\nnotes: week notes\nsessions:\n' + _session_yaml("s_cccccccccc", "thu", "Run C")
    plan_root = _write_root(tmp_path)
    (plan_root / "weeks" / "2026-W29.yaml").write_text(w29, encoding="utf-8")
    engine = _engine(tmp_path)
    import_files(engine, plan_root)  # everything at r1

    # v2: session B and week 2026-W29 (with session C) removed -> r2 tombstones
    (plan_root / "weeks" / "2026-W28.yaml").write_text(_week_yaml(second=False), encoding="utf-8")
    (plan_root / "weeks" / "2026-W29.yaml").unlink()
    import_files(engine, plan_root)

    # v3: all of them come back -> must be r3, not a duplicate r1
    (plan_root / "weeks" / "2026-W28.yaml").write_text(_week_yaml(), encoding="utf-8")
    (plan_root / "weeks" / "2026-W29.yaml").write_text(w29, encoding="utf-8")
    result = import_files(engine, plan_root)

    assert result.sessions.inserted == 2  # B + C
    assert result.weeks.inserted == 1
    with session_scope(engine) as s:
        assert get_plan_session(s, "s_bbbbbbbbbb").revision == 3
        assert get_week(s, "2026-W29").revision == 3
        session_revs = s.execute(
            select(PlanRevision)
            .where(PlanRevision.entity_kind == "session", PlanRevision.entity_id == "s_bbbbbbbbbb")
            .order_by(PlanRevision.id)
        ).scalars().all()
        assert [r.revision for r in session_revs] == [1, 2, 3]
        week_revs = s.execute(
            select(PlanRevision)
            .where(PlanRevision.entity_kind == "week", PlanRevision.entity_id == "2026-W29")
            .order_by(PlanRevision.id)
        ).scalars().all()
        assert [r.revision for r in week_revs] == [1, 2, 3]


def test_reimport_after_edit_updates_only_the_changed_entities(tmp_path):
    plan_root = _write_root(tmp_path)
    engine = _engine(tmp_path)
    import_files(engine, plan_root)

    (plan_root / "weeks" / "2026-W28.yaml").write_text(_week_yaml(title_a="Run A v2"), encoding="utf-8")
    result = import_files(engine, plan_root)

    assert result.changed is True
    assert result.sessions.updated == 1
    assert result.sessions.unchanged == 1
    with session_scope(engine) as s:
        row = get_plan_session(s, "s_aaaaaaaaaa")
        assert row.title == "Run A v2"
        assert row.revision == 2
        session_revs = s.execute(
            select(PlanRevision).where(PlanRevision.entity_id == "s_aaaaaaaaaa").order_by(PlanRevision.id)
        ).scalars().all()
        assert [r.revision for r in session_revs] == [1, 2]
        assert get_plan_session(s, "s_bbbbbbbbbb").revision == 1


def test_reimport_removed_session_is_tombstoned_then_deleted(tmp_path):
    plan_root = _write_root(tmp_path)
    engine = _engine(tmp_path)
    import_files(engine, plan_root)

    (plan_root / "weeks" / "2026-W28.yaml").write_text(_week_yaml(second=False), encoding="utf-8")
    result = import_files(engine, plan_root)

    assert result.sessions.deleted == 1
    with session_scope(engine) as s:
        assert get_plan_session(s, "s_bbbbbbbbbb") is None
        # Ordered by id, i.e. by write: an unordered scan returns heap order, which a
        # DELETE-based reset no longer keeps equal to insertion order.
        revs = s.execute(
            select(PlanRevision).where(PlanRevision.entity_id == "s_bbbbbbbbbb").order_by(PlanRevision.id)
        ).scalars().all()
        assert len(revs) == 2  # backfill + tombstone
        tombstone = revs[-1]
        assert tombstone.content["title"] == "Run B"  # last state preserved
        assert "removed" in tombstone.reason


def test_reimport_removed_week_deletes_week_and_sessions(tmp_path):
    plan_root = _write_root(tmp_path)
    engine = _engine(tmp_path)
    import_files(engine, plan_root)

    (plan_root / "weeks" / "2026-W28.yaml").unlink()
    result = import_files(engine, plan_root)

    assert result.weeks.deleted == 1
    assert result.sessions.deleted == 2
    with session_scope(engine) as s:
        assert s.execute(select(PlanWeek)).scalars().all() == []
        assert s.execute(select(PlanSession)).scalars().all() == []


def test_invalid_plan_fails_loud_and_writes_nothing(tmp_path):
    plan_root = _write_root(tmp_path, week_yaml='iso_week: "2026-W28"\nbogus_key: true\n')
    engine = _engine(tmp_path)

    with pytest.raises(PlanLoadError):
        import_files(engine, plan_root)

    with session_scope(engine) as s:
        assert s.execute(select(PlanWeek)).scalars().all() == []


def _assert_store_intact(engine) -> None:
    """The populated fixture store: 2 sessions, 4 revisions."""
    with session_scope(engine) as s:
        assert len(s.execute(select(PlanSession)).scalars().all()) == 2
        assert len(s.execute(select(PlanRevision)).scalars().all()) == 4


def test_missing_root_is_always_fatal_and_db_untouched(tmp_path):
    """A run against a missing root must refuse — even with allow_empty (an
    intentional wipe requires deliberately creating the empty directory)."""
    plan_root = _write_root(tmp_path)
    engine = _engine(tmp_path)
    import_files(engine, plan_root)

    for kwargs in ({}, {"allow_empty": True}):
        with pytest.raises(CoachImportError, match="plan root .* does not exist"):
            import_files(engine, tmp_path / "no-plan", **kwargs)

    _assert_store_intact(engine)


def test_empty_root_without_allow_empty_refused_and_db_untouched(tmp_path):
    """A root that exists but holds no importable files (also: a wrong-but-
    existing directory) would wipe every stored plan entity."""
    plan_root = _write_root(tmp_path)
    engine = _engine(tmp_path)
    import_files(engine, plan_root)

    empty_plan = tmp_path / "empty-plan"
    empty_plan.mkdir()
    (empty_plan / "notes.txt").write_text("not a plan file\n", encoding="utf-8")

    with pytest.raises(CoachImportError, match="plan root .* holds no importable files"):
        import_files(engine, empty_plan)

    _assert_store_intact(engine)


def test_an_empty_root_with_allow_empty_wipes_deliberately_with_tombstones(tmp_path):
    plan_root = _write_root(tmp_path)
    engine = _engine(tmp_path)
    import_files(engine, plan_root)

    empty_plan = tmp_path / "empty-plan"
    empty_plan.mkdir()

    result = import_files(engine, empty_plan, allow_empty=True)

    assert result.changed is True
    assert result.weeks.deleted == 1
    assert result.sessions.deleted == 2
    with session_scope(engine) as s:
        assert s.execute(select(PlanWeek)).scalars().all() == []
        assert s.execute(select(PlanSession)).scalars().all() == []
        tombstones = [r for r in s.execute(select(PlanRevision)).scalars() if "removed" in r.reason]
        assert len(tombstones) == 3  # 1 week + 2 sessions
        # macro deletion is not wired: the stale macro survives an empty-tree import
        assert macro_row(s) is not None
