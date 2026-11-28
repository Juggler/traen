"""The ``unordered-positional-reads`` guard must catch what it claims (#390).

Since the per-test reset became ``DELETE FROM athletes``, heap order is not
insertion order, and a test that reads an unordered select by position passes or
fails by luck. Each shape is planted as a synthetic test module in ``tmp_path`` —
the check takes ``tests_dir`` for exactly this, so the served suite is never edited
by a test — and each exemption is shown to stay quiet: a guard that fired on a
provably single-row read would be switched off, not obeyed.

The timestamp arm (2026-09-25) is the same luck one step later: an ORDER BY that
ends on a timestamp leaves the rows tied on it in scan order. It reads ``traen/``
too, so its cases are also planted as package modules (``source_dir``).
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from scripts.harness import suite_checks

ROOT = Path(__file__).resolve().parents[3]

#: What a synthetic module imports, unless its case is about the import itself.
_IMPORTS = """\
from sqlalchemy import select

from traen.db.coach_models import PlanRevision, PlanWeek
from traen.db.models import PeakEffort
"""


def _module(tmp_path: Path, body: str, *, imports: str = _IMPORTS) -> list[str]:
    """Write a synthetic test module and hand back its lines, so a test asserting on
    a REPORTED LINE derives it from the source instead of counting by eye."""
    source = imports + "\n\n" + textwrap.dedent(body).lstrip("\n")
    (tmp_path / "test_offender.py").write_text(source, encoding="utf-8")
    return source.splitlines()


def _line_of(lines: list[str], needle: str) -> int:
    return next(i for i, line in enumerate(lines, start=1) if needle in line)


def _check(tmp_path: Path):
    return suite_checks.check_unordered_positional_reads(tests_dir=tmp_path)


def _assert_flags(tmp_path: Path, lines: list[str], needle: str, shape: str) -> None:
    result = _check(tmp_path)
    assert not result.ok
    assert f"test_offender.py:{_line_of(lines, needle)}: {shape} (select at line " in result.detail, result.detail


def test_the_served_tree_reads_no_row_by_position_that_the_scan_orders():
    result = suite_checks.check_unordered_positional_reads()
    assert result.ok, result.detail


# ── #390's five, before and after ────────────────────────────────────────────
#
# The reads #390 fixed by hand, as `main` carried them. `<ORDER>` is where the fix
# put its `.order_by`: each must fail the check without it and pass with it.

_FIXED_BY_390 = {
    "coach_write_put_week": (
        _IMPORTS,
        """
        def test_put_week_replaces_upserts_and_mints_ids(s):
            tomb = s.execute(
                select(PlanRevision).where(PlanRevision.entity_id == "s_bbbbbbbbbb")<ORDER>
            ).scalars().all()
            assert "removed" in tomb[-1].reason
        """,
        ".order_by(PlanRevision.id)",
        "tomb[-1]",
        "[-1]",
    ),
    "coach_write_delete_session": (
        _IMPORTS,
        """
        def test_delete_session_tombstones(s):
            revs = s.execute(
                select(PlanRevision).where(PlanRevision.entity_id == "s_bbbbbbbbbb")<ORDER>
            ).scalars().all()
            assert revs[-1].content["title"] == "Run B"
        """,
        ".order_by(PlanRevision.id)",
        "revs[-1]",
        "[-1]",
    ),
    "coach_import_reimport": (
        _IMPORTS,
        """
        def test_reimport_after_edit_updates_only_the_changed_entities(s):
            session_revs = s.execute(
                select(PlanRevision).where(PlanRevision.entity_id == "s_aaaaaaaaaa")<ORDER>
            ).scalars().all()
            assert [r.revision for r in session_revs] == [1, 2]
        """,
        ".order_by(PlanRevision.id)",
        "== [1, 2]",
        "== against a list",
    ),
    # `len(revs) == 2` is no single-row assertion: the read after it still takes
    # one of two rows by position.
    "coach_import_tombstone": (
        _IMPORTS,
        """
        def test_reimport_removed_session_is_tombstoned_then_deleted(s):
            revs = s.execute(
                select(PlanRevision).where(PlanRevision.entity_id == "s_bbbbbbbbbb")<ORDER>
            ).scalars().all()
            assert len(revs) == 2  # backfill + tombstone
            tombstone = revs[-1]
        """,
        ".order_by(PlanRevision.id)",
        "revs[-1]",
        "[-1]",
    ),
    # Spelled without importing anything from sqlalchemy, and filtered through a
    # list comprehension, which keeps the scan's order.
    "coach_wiki_edit_commit": (
        "from traen.db.coach_models import WikiRevision\n",
        """
        def test_commit_writes_changed_pages_and_clears_workdir(s):
            revs = [r for r in s.execute(
                __import__("sqlalchemy").select(WikiRevision)<ORDER>
            ).scalars().all() if r.slug == "alpha"]
            assert revs[-1].reason == "edit alpha"
        """,
        ".order_by(WikiRevision.revision)",
        "revs[-1]",
        "[-1]",
    ),
}


@pytest.mark.parametrize("case", sorted(_FIXED_BY_390))
def test_the_five_reads_390_fixed_by_hand_fail_before_the_fix_and_pass_after(tmp_path, case):
    imports, body, order_by, needle, shape = _FIXED_BY_390[case]
    lines = _module(tmp_path, body.replace("<ORDER>", ""), imports=imports)
    _assert_flags(tmp_path, lines, needle, shape)
    _module(tmp_path, body.replace("<ORDER>", order_by), imports=imports)
    assert _check(tmp_path).ok


# ── every shape the check claims ─────────────────────────────────────────────


@pytest.mark.parametrize("method", ["first", "fetchone"])
def test_the_first_row_of_an_unordered_select_is_flagged_where_it_is_taken(tmp_path, method):
    """Reported on the line that takes the row, not the line the chain starts on."""
    lines = _module(tmp_path, f"""
        def test_reads(s):
            obs = s.execute(
                select(PeakEffort)
            ).{method}()
    """)
    _assert_flags(tmp_path, lines, f".{method}()", f".{method}()")


@pytest.mark.parametrize("index", ["[0]", "[-1]", "[1:]", "[::-1]"])
def test_a_constant_position_on_the_rows_is_flagged(tmp_path, index):
    lines = _module(tmp_path, f"""
        def test_reads(s):
            picked = s.execute(select(PlanRevision)).scalars().all(){index}
    """)
    _assert_flags(tmp_path, lines, index, index)


def test_positions_are_followed_through_list_and_a_generator(tmp_path):
    lines = _module(tmp_path, """
        def test_reads(s):
            titles = list(r.title for r in s.scalars(select(PlanRevision)))
            assert titles[1] == "second"
    """)
    _assert_flags(tmp_path, lines, "titles[1]", "[1]")


def test_a_whole_list_copy_keeps_the_scan_order(tmp_path):
    """`rows[:]` is not a position, but it is the same rows in the same order."""
    lines = _module(tmp_path, """
        def test_reads(s):
            snapshot = s.execute(select(PlanRevision)).scalars().all()[:]
            assert snapshot[0].revision == 1
    """)
    _assert_flags(tmp_path, lines, "snapshot[0]", "[0]")


def test_a_statement_kept_in_a_variable_is_followed_to_its_rows(tmp_path):
    """Rebinding it (`stmt = stmt.where(…)`) keeps it the same unordered statement."""
    lines = _module(tmp_path, """
        def test_reads(s):
            stmt = select(PlanRevision)
            stmt = stmt.where(PlanRevision.entity_kind == "week")
            revs = s.scalars(stmt).all()
            assert revs[0].revision == 1
    """)
    _assert_flags(tmp_path, lines, "revs[0]", "[0]")


def test_unpacking_several_rows_is_a_positional_read(tmp_path):
    """`a, b = rows` is `rows[0], rows[1]`."""
    lines = _module(tmp_path, """
        def test_reads(s):
            first, second = s.execute(select(PlanRevision)).scalars().all()
    """)
    _assert_flags(tmp_path, lines, "first, second", "unpacked into 2 names")


@pytest.mark.parametrize("operator", ["==", "!="])
def test_a_list_compared_with_one_of_unknown_length_is_flagged(tmp_path, operator):
    lines = _module(tmp_path, f"""
        def test_reads(s, expected_ids):
            rows = s.execute(select(PlanRevision)).scalars().all()
            assert [r.id for r in rows] {operator} expected_ids
    """)
    _assert_flags(tmp_path, lines, f"{operator} expected_ids", f"{operator} against a list")


@pytest.mark.parametrize(
    ("imports", "spelling"),
    [
        ("from sqlalchemy import select as _select\n", "_select"),  # routine/test_runner.py's spelling
        ("import sqlalchemy as sa\n", "sa.select"),
        ("import sqlalchemy.orm\n", "sqlalchemy.select"),
    ],
    ids=["imported-as-an-alias", "package-alias", "dotted-package-import"],
)
def test_every_spelling_of_sqlalchemys_select_is_a_statement(tmp_path, imports, spelling):
    lines = _module(tmp_path, f"""
        def test_reads(s):
            row = s.execute({spelling}(PlanRevision)).first()
    """, imports=imports)
    _assert_flags(tmp_path, lines, ".first()", ".first()")


def test_a_function_local_import_counts(tmp_path):
    """The shape `test_protocol_reviews.py`'s PlanWeek lookup had before this guard."""
    lines = _module(tmp_path, """
        def _plan_week(session):
            from sqlalchemy import select

            return session.execute(select(PlanWeek)).scalars().first()
    """, imports="from traen.db.coach_models import PlanWeek\n")
    _assert_flags(tmp_path, lines, ".first()", ".first()")


def test_a_single_row_assertion_must_come_before_the_read(tmp_path):
    """A later assert is not reached on every path: this test takes a row by
    position and may leave before `len(rows) == 1` is ever looked at."""
    lines = _module(tmp_path, """
        def test_reads(s):
            rows = s.execute(select(PlanRevision)).scalars().all()
            if rows[0].entity_kind == "macro":
                return
            assert len(rows) == 1
    """)
    _assert_flags(tmp_path, lines, "rows[0]", "[0]")


def test_the_failure_names_the_cause_and_both_remedies(tmp_path):
    _module(tmp_path, """
        def test_reads(s):
            assert s.execute(select(PlanRevision)).scalars().all()[-1].revision == 2
    """)
    detail = _check(tmp_path).detail
    assert "a DELETE, not a TRUNCATE, since #390" in detail
    assert ".order_by(" in detail
    assert ".scalar_one()" in detail and "assert len(rows) == 1 before rows[0]" in detail


# ── what it leaves alone ─────────────────────────────────────────────────────
#
# Every one of these is order-independent, and every one has a counterpart in the
# served suite: firing on any of them is the false positive that gets a guard
# switched off.

_QUIET = {
    "ordered": """
        def test_reads(s):
            revs = s.execute(select(PlanRevision).order_by(PlanRevision.id)).scalars().all()
            assert revs[-1].reason == "edit"
    """,
    "ordered_after_being_kept_in_a_variable": """
        def test_reads(s):
            stmt = select(PlanRevision)
            stmt = stmt.order_by(PlanRevision.id)
            assert s.scalars(stmt).all()[-1].reason == "edit"
    """,
    "single_row_reads": """
        def test_reads(s):
            week = s.execute(select(PlanWeek).where(PlanWeek.iso_week == "2026-W36")).scalar_one_or_none()
            revision = s.execute(select(PlanRevision.id, PlanRevision.revision)).one()[1]
            obs = s.execute(select(PeakEffort)).scalar_one()
            maybe = s.execute(select(PlanRevision)).one_or_none()
    """,
    "asserted_single_row": """
        def test_reads(s):
            rows = s.execute(select(PlanRevision)).scalars().all()
            assert len(rows) == 1
            assert rows[0].revision == 1
    """,
    "unpacked_single_row": """
        def test_reads(s):
            (row,) = s.execute(select(PlanRevision)).scalars().all()
    """,
    "order_free_consumers": """
        def test_reads(s):
            rows = s.execute(select(PlanRevision)).scalars().all()
            assert len(rows) == 2
            assert {r.revision for r in rows} == {1, 2}
            assert sorted(r.revision for r in rows) == [1, 2]
            assert sorted(rows, key=lambda r: r.id)[-1].revision == 2
            assert max(rows, key=lambda r: r.id).revision == 2
    """,
    "compared_with_at_most_one_item": """
        def test_reads(s):
            assert s.execute(select(PlanRevision)).scalars().all() == []
            assert [] == s.execute(select(PlanWeek)).scalars().all()
            assert [r.revision for r in s.scalars(select(PlanRevision))] == [1]
    """,
    "asked_only_whether_a_row_exists": """
        def test_reads(s):
            assert s.execute(select(PlanWeek)).scalars().first() is None
            assert not s.execute(select(PlanWeek)).first()
            assert bool(s.execute(select(PlanRevision)).fetchone())
            if s.execute(select(PeakEffort)).first():
                observed = True
    """,
    "rebound_to_a_sorted_list": """
        def test_reads(s):
            rows = s.execute(select(PlanRevision)).scalars().all()
            rows = sorted(rows, key=lambda r: r.id)
            assert rows[-1].revision == 2
    """,
    "sorted_in_place": """
        def test_reads(s):
            rows = s.execute(select(PlanRevision)).scalars().all()
            rows.sort(key=lambda r: r.id)
            assert rows[-1].revision == 2
    """,
}


@pytest.mark.parametrize("case", sorted(_QUIET))
def test_an_order_independent_read_is_left_alone(tmp_path, case):
    _module(tmp_path, _QUIET[case])
    result = _check(tmp_path)
    assert result.ok, result.detail


def test_a_select_that_is_not_sqlalchemys_is_not_a_statement(tmp_path):
    _module(tmp_path, """
        def test_menu():
            assert select(["swim", "bike"])[0] == "swim"
    """, imports="from traen.cli.prompts import select\n")
    assert _check(tmp_path).ok


# ── an ORDER BY that ends on a timestamp (2026-09-25) ────────────────────────
#
# Rows that tie on every ORDER BY key come back in scan order, and a timestamp
# ties: a clock tick (Windows' ~15.6 ms, a frozen test clock) or one transaction's
# server-side now(). `list_logs` and `list_runs` read that way on `main`, and their
# tests failed on Windows. The arm reads `traen/` as well as the suite, so its cases
# are planted as PACKAGE modules (`source_dir`), where the unordered arms above do
# not read.

_SOURCE_IMPORTS = """\
import sqlalchemy as sa
from sqlalchemy import desc, func, select

from traen.db.interactions_models import CoachLog
from traen.db.routine_models import RoutineRun
"""


def _source(tmp_path: Path, body: str) -> list[str]:
    """Write a synthetic package module — not a test file — and hand back its lines."""
    source = _SOURCE_IMPORTS + "\n\n" + textwrap.dedent(body).lstrip("\n")
    (tmp_path / "store.py").write_text(source, encoding="utf-8")
    return source.splitlines()


def _check_source(tmp_path: Path):
    return suite_checks.check_unordered_positional_reads(source_dir=tmp_path)


def _assert_tied(result, lines: list[str], needle: str, shape: str, column: str, file: str = "store.py") -> None:
    assert not result.ok
    reported = f"{file}:{_line_of(lines, needle)}: {shape} after an ORDER BY that ends on {column} (select at line "
    assert reported in result.detail, result.detail


# The reads on `main` the arm was built for, as they were (<BEFORE>) and are (<AFTER>).
_TIED_ON_MAIN = {
    "list_logs": (
        """
        def list_logs(s, limit=50, *, routine=None):
            q = select(CoachLog)
            if routine is not None:
                q = q.where(CoachLog.routine == routine)
            rows = s.execute(q.order_by(<ORDER>).limit(limit)).scalars().all()
            return rows
        """,
        "CoachLog.created_at.desc()",
        "CoachLog.log_date.desc(), CoachLog.created_at.desc(), CoachLog.id.desc()",
        ".limit(limit)", ".limit()", "created_at",
    ),
    "add_log_supersede_lookup": (
        """
        def add_log(s, *, log_date, routine):
            return s.execute(
                select(CoachLog).where(CoachLog.log_date == log_date, CoachLog.routine == routine)
                .order_by(<ORDER>)
            ).scalars().first()
        """,
        "CoachLog.created_at.desc()",
        "CoachLog.created_at.desc(), CoachLog.id.desc()",
        ".first()", ".first()", "created_at",
    ),
    "list_runs": (
        """
        def list_runs(s, limit=50):
            return s.execute(select(RoutineRun).order_by(<ORDER>).limit(limit)).scalars().all()
        """,
        "RoutineRun.ran_at.desc()",
        "RoutineRun.ran_at.desc(), RoutineRun.seq.desc()",
        ".limit(limit)", ".limit()", "ran_at",
    ),
}


@pytest.mark.parametrize("case", sorted(_TIED_ON_MAIN))
def test_the_reads_that_tied_on_windows_fail_before_the_fix_and_pass_after(tmp_path, case):
    body, before, after, needle, shape, column = _TIED_ON_MAIN[case]
    lines = _source(tmp_path, body.replace("<ORDER>", before))
    _assert_tied(_check_source(tmp_path), lines, needle, shape, column)
    _source(tmp_path, body.replace("<ORDER>", after))
    result = _check_source(tmp_path)
    assert result.ok, result.detail


@pytest.mark.parametrize(
    "key",
    [
        "CoachLog.created_at",
        "CoachLog.created_at.desc()",
        "desc(CoachLog.created_at)",
        "sa.desc(CoachLog.created_at)",
        "CoachLog.created_at.desc().nulls_last()",
        "'created_at'",
        "CoachLog.log_date.desc(), CoachLog.created_at.desc()",
    ],
    ids=["bare", "desc-method", "desc-function", "package-desc", "nulls-last", "by-name", "last-of-two-keys"],
)
def test_an_order_that_ends_on_a_timestamp_is_no_order_for_a_cut(tmp_path, key):
    lines = _source(tmp_path, f"""
        def latest(s):
            return s.execute(select(CoachLog).order_by({key}).limit(1)).scalar_one_or_none()
    """)
    _assert_tied(_check_source(tmp_path), lines, ".limit(1)", ".limit()", "created_at")


@pytest.mark.parametrize("column", ["ran_at", "ts", "start_ts"])
def test_every_column_named_for_a_point_in_time_is_a_timestamp(tmp_path, column):
    lines = _source(tmp_path, f"""
        def latest(s):
            return s.execute(select(RoutineRun).order_by(RoutineRun.{column}.desc()).limit(1)).scalar_one_or_none()
    """)
    _assert_tied(_check_source(tmp_path), lines, ".limit(1)", ".limit()", column)


def test_an_offset_is_a_cut_and_so_is_a_limit_written_before_the_order(tmp_path):
    lines = _source(tmp_path, """
        def page(s):
            return s.execute(select(CoachLog).order_by(CoachLog.created_at).offset(20)).scalars().all()

        def latest(s):
            return s.execute(select(CoachLog).limit(1).order_by(CoachLog.created_at.desc())).scalar_one()
    """)
    result = _check_source(tmp_path)
    _assert_tied(result, lines, ".offset(20)", ".offset()", "created_at")
    _assert_tied(result, lines, ".limit(1)", ".limit()", "created_at")


def test_a_first_row_is_flagged_through_a_statement_kept_in_a_variable(tmp_path):
    """The shape the pipeline weekly's `todays_review_run` had (#309, rejected on #310):
    the order is added to a statement already built."""
    lines = _source(tmp_path, """
        def todays_weekly(s):
            stmt = select(RoutineRun).where(RoutineRun.routine == "weekly")
            stmt = stmt.order_by(RoutineRun.ran_at.desc())
            return s.execute(stmt).scalars().first()
    """)
    _assert_tied(_check_source(tmp_path), lines, ".first()", ".first()", "ran_at")


def test_in_the_suite_every_positional_shape_after_a_timestamp_order_is_flagged(tmp_path):
    lines = _module(tmp_path, """
        def test_reads(s):
            revs = s.execute(select(PlanRevision).order_by(PlanRevision.ts)).scalars().all()
            assert revs[-1].reason == "edit"
            first, second = s.execute(select(PlanRevision).order_by(PlanRevision.ts.desc())).scalars().all()
            assert [r.revision for r in s.scalars(select(PlanRevision).order_by(PlanRevision.ts))] == [1, 2]
    """)
    result = _check(tmp_path)
    _assert_tied(result, lines, "revs[-1]", "[-1]", "ts", file="test_offender.py")
    _assert_tied(result, lines, "first, second", "unpacked into 2 names", "ts", file="test_offender.py")
    _assert_tied(result, lines, "== [1, 2]", "== against a list", "ts", file="test_offender.py")


def test_outside_the_suite_only_the_timestamp_arm_reads(tmp_path):
    """In a package module an unordered `.first()` is usually a key lookup; the
    unordered arms stay with the suite, where #390 found its five. The module
    orders another read, so it is walked rather than skipped unread."""
    _source(tmp_path, """
        def lookup(s, run_id):
            return s.execute(select(RoutineRun).where(RoutineRun.id == run_id)).scalars().first()

        def newest(s):
            stmt = select(RoutineRun).order_by(RoutineRun.ran_at.desc(), RoutineRun.seq.desc())
            return s.execute(stmt).scalars().all()
    """)
    result = _check_source(tmp_path)
    assert result.ok, result.detail


def test_the_timestamp_failure_names_the_tie_and_the_remedy(tmp_path):
    _source(tmp_path, """
        def latest(s):
            return s.execute(select(CoachLog).order_by(CoachLog.created_at.desc()).limit(1)).scalar_one_or_none()
    """)
    detail = _check_source(tmp_path).detail
    assert "ENDS on a timestamp" in detail and "one clock tick" in detail and "now()" in detail
    assert "primary key" in detail and "an integer id" in detail
    assert "no ORDER BY" not in detail  # the unordered arms' paragraph is theirs alone


_QUIET_TIMESTAMP = {
    "ends_on_the_primary_key": """
        def latest(s):
            return s.execute(
                select(CoachLog).order_by(CoachLog.created_at.desc(), CoachLog.id.desc()).limit(1)
            ).scalar_one_or_none()
    """,
    "a_later_order_by_ends_on_the_id": """
        def latest(s):
            return s.execute(
                select(CoachLog).order_by(CoachLog.created_at.desc()).order_by(CoachLog.id.desc()).limit(1)
            ).scalar_one_or_none()
    """,
    # A date ties too, but is not what this arm claims: see the docstring.
    "ends_on_a_key_that_is_not_a_timestamp": """
        def latest(s):
            logs = s.execute(select(CoachLog).order_by(CoachLog.log_date.desc()).limit(3)).scalars().all()
            first = s.execute(select(RoutineRun).order_by(RoutineRun.seq)).scalars().first()
    """,
    "a_name_that_only_ends_in_those_letters": """
        def latest(s):
            fmt = s.execute(select(CoachLog).order_by(CoachLog.format).limit(1)).scalar_one_or_none()
            stat = s.execute(select(CoachLog).order_by(CoachLog.stats.desc())).scalars().first()
    """,
    "the_whole_ordered_list": """
        def every_log(s):
            return s.execute(select(CoachLog).order_by(CoachLog.created_at)).scalars().all()
    """,
    "a_single_row_read": """
        def only(s):
            return s.execute(select(CoachLog).order_by(CoachLog.created_at)).scalar_one()
    """,
    "asked_only_whether_a_row_exists": """
        def any_log(s):
            return s.execute(select(CoachLog).order_by(CoachLog.created_at)).scalars().first() is not None
    """,
    "an_aggregate": """
        def last_at(s):
            return s.execute(select(func.max(CoachLog.created_at))).scalar_one()
    """,
}


@pytest.mark.parametrize("case", sorted(_QUIET_TIMESTAMP))
def test_a_read_no_timestamp_tie_can_change_is_left_alone(tmp_path, case):
    _source(tmp_path, _QUIET_TIMESTAMP[case])
    result = _check_source(tmp_path)
    assert result.ok, result.detail
