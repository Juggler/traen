"""The ``session-report-detached`` guard must catch what it claims (OD-8, WORKLOG D19).

Green on the served tree, red on a planted offender in a scratch ``traen/`` tree: the check takes
``root`` for exactly this, so the served package is never edited by a test.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import data_kept, gate

ROOT = Path(__file__).resolve().parents[3]


def test_the_served_tree_passes():
    result = data_kept.check_session_report_detached()
    assert result.ok, result.detail


def test_the_guard_is_in_the_harness():
    """A check nothing runs guards nothing."""
    assert gate.CHECKS["session-report-detached"].run is data_kept.check_session_report_detached


def _scratch(tmp_path: Path) -> Path:
    """The legitimate shapes, each in the place the served tree holds it."""
    root = tmp_path / "traen"
    (root / "db").mkdir(parents=True)
    (root / "sync").mkdir()
    (root / "interactions").mkdir()
    files = {
        # the two finders
        "db/scoped.py": (
            "def detached_sessions(s):\n"
            "    return s.execute(select(SessionReport.detached_from_session).where(\n"
            "        SessionReport.raw_activity_id.is_(None))).scalars()\n"
            "def newest_detached_report(s, session_id):\n"
            "    return s.execute(select(SessionReport).where(SessionReport.raw_activity_id.is_(None),\n"
            "        SessionReport.detached_from_session == session_id).order_by(SessionReport.id).limit(1)).first()\n"
            "def by_raw(s, ids):\n"
            "    return s.execute(select(SessionReport).where(SessionReport.raw_activity_id.in_(ids))).scalars()\n"
        ),
        # the delete path: a raw deleted beside a report it read, the whole-table load, the join
        "sync/manual.py": (
            "def delete_rows(db, raw):\n"
            "    report = db.execute(select(SessionReport).where(SessionReport.raw_activity_id == raw.id)).first()\n"
            "    report.detach(activity_key=raw.key, session_id=None)\n"
            "    db.execute(delete(ActivityResult).where(ActivityResult.raw_activity_id == raw.id))\n"
            "    db.delete(raw)\n"
        ),
        "interactions/session_report.py": (
            "def load_all(db):\n"
            "    return db.execute(select(SessionReport).where(SessionReport.raw_activity_id.is_not(None))).scalars()\n"
            "def listed(s):\n"
            "    return select(SessionReport, ActivityResult.started_at).join(\n"
            "        ActivityResult, ActivityResult.raw_activity_id == SessionReport.raw_activity_id)\n"
            "def other_tables(s):\n"
            "    return s.get(RawActivity, 1), select(RawActivity).where(RawActivity.id == 1)\n"
            # the ORM's keyword filter keys on the activity too
            "def by_raw_keyword(s, raw):\n"
            "    return s.query(SessionReport).filter_by(raw_activity_id=raw.id).first()\n"
        ),
    }
    for rel, text in files.items():
        (root / rel).write_text(text, encoding="utf-8")
    return root


def test_the_legitimate_shapes_pass(tmp_path):
    result = data_kept.check_session_report_detached(root=_scratch(tmp_path))
    assert result.ok, result.detail


@pytest.mark.parametrize("rel, text, says", [
    # the code OD-8 removed
    ("sync/manual.py",
     "def delete_rows(db, raw):\n"
     "    report = db.execute(select(SessionReport).where(SessionReport.raw_activity_id == raw.id)).first()\n"
     "    db.delete(report)\n",
     "deletes a post-session record it read"),
    # the whole-table load, as it stood
    ("interactions/session_report.py", "def load_all(db):\n    return db.execute(select(SessionReport)).scalars()\n",
     "without keying on its raw_activity_id"),
    # a column of the table, and a filter on another column
    ("interactions/words.py", "def words(s):\n    return s.execute(select(SessionReport.notes)).scalars()\n",
     "without keying on its raw_activity_id"),
    ("interactions/words.py",
     "def words(s):\n    return s.execute(select(SessionReport).where(SessionReport.notes != None)).scalars()\n",
     "without keying on its raw_activity_id"),
    # the key among the columns narrows nothing, and a count or a maximum reads every row too
    ("interactions/words.py",
     "def words(s):\n    return s.execute(select(SessionReport.raw_activity_id, SessionReport.notes)).all()\n",
     "without keying on its raw_activity_id"),
    ("interactions/words.py",
     "def words(s):\n    return s.execute(select(SessionReport).order_by(SessionReport.raw_activity_id)).all()\n",
     "without keying on its raw_activity_id"),
    ("interactions/words.py", "def count(s):\n    return s.execute(select(func.count()).select_from(SessionReport))\n",
     "without keying on its raw_activity_id"),
    ("interactions/words.py", "def top(s):\n    return s.execute(select(func.max(SessionReport.session_rpe)))\n",
     "without keying on its raw_activity_id"),
    ("interactions/words.py", "def words(s):\n    return s.execute(text('SELECT notes FROM session_reports'))\n",
     "reads session_reports in SQL"),
    # asking for the detached rows anywhere else, however it is spelled, and with the finders'
    # name in another module
    ("sync/service.py",
     "def waiting(s):\n    return s.execute(select(SessionReport).where(SessionReport.raw_activity_id == None))\n",
     "selects the detached rows"),
    ("sync/service.py",
     "def waiting(s):\n    return s.execute(select(SessionReport).where(SessionReport.raw_activity_id.is_(None)))\n",
     "selects the detached rows"),
    ("sync/service.py",
     "def detached_sessions(s):\n"
     "    return s.execute(select(SessionReport).where(SessionReport.raw_activity_id.is_(None)))\n",
     "selects the detached rows"),
    # an outer join keeps the rows the key would have dropped
    ("interactions/words.py",
     "def words(s):\n    return select(SessionReport).outerjoin(\n"
     "        RawActivity, RawActivity.id == SessionReport.raw_activity_id)\n",
     "an outer join"),
    ("interactions/words.py",
     "def words(s):\n    return select(SessionReport).join(\n"
     "        RawActivity, RawActivity.id == SessionReport.raw_activity_id, isouter=True)\n",
     "an outer join"),
    # by its id, past the key
    ("interactions/words.py", "def words(s, id):\n    return s.get(SessionReport, id)\n", "by its id"),
    # the three ways to erase
    ("sync/manual.py", "def erase(db):\n    db.execute(delete(SessionReport))\n", "deletes from SessionReport"),
    ("sync/manual.py",
     "def erase(db, raw):\n    db.execute(delete(SessionReport).where(SessionReport.raw_activity_id == raw.id))\n",
     "deletes from SessionReport"),
    ("sync/manual.py", "def erase(db):\n    db.execute(text('DELETE FROM session_reports'))\n",
     "erases session_reports"),
    ("sync/manual.py", "def erase(db):\n    db.execute(text('truncate table session_reports'))\n",
     "erases session_reports"),
    # the ORM's Query API, the model off its module, and the bulk delete (round 2's survey, K-2)
    ("sync/manual.py",
     "def erase(s):\n    row = s.query(SessionReport).filter(SessionReport.raw_activity_id == 1).first()\n"
     "    s.delete(row)\n",
     "deletes a post-session record it read"),
    ("interactions/words.py", "def words(s):\n    return s.query(SessionReport).all()\n",
     "without keying on its raw_activity_id"),
    ("interactions/words.py",
     "import traen.db.models as reports\n\n\ndef words(s):\n    return s.execute(select(reports.SessionReport))\n",
     "without keying on its raw_activity_id"),
    ("sync/manual.py", "def erase(db, raw):\n    db.execute(delete(models.SessionReport))\n",
     "deletes from SessionReport"),
    ("sync/manual.py",
     "def erase(s, raw):\n    s.query(SessionReport).filter(SessionReport.raw_activity_id == raw.id).delete()\n",
     "deletes from SessionReport"),
    ("sync/service.py", "def waiting(s):\n    return s.query(SessionReport).filter_by(raw_activity_id=None).all()\n",
     "selects the detached rows"),
    # an erase whose SQL spells the table in pieces is still read: the file says delete or truncate
    ("sync/manual.py", "def erase(db):\n    db.execute(text('DELETE FROM session_' 'reports WHERE true'))\n",
     "erases session_reports"),
    ("sync/manual.py", "def erase(db):\n    db.execute(text('TRUNCATE session\\x5freports'))\n",
     "erases session_reports"),
])
def test_a_planted_offender_fails_the_build(tmp_path, rel, text, says):
    root = _scratch(tmp_path)
    (root / rel).write_text(text, encoding="utf-8")
    result = data_kept.check_session_report_detached(root=root)
    assert not result.ok
    assert f"traen/{rel}:" in result.detail and says in result.detail
