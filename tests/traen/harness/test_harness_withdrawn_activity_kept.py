"""The ``withdrawn-activity-kept`` guard must catch what it claims (WP9, WORKLOG D23).

Green on the served tree, red on a planted offender in a scratch ``traen/`` tree: the check takes
``root`` for exactly this, so the served package is never edited by a test.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import data_kept, gate

ROOT = Path(__file__).resolve().parents[3]


def test_the_served_tree_passes():
    result = data_kept.check_withdrawn_activity_kept()
    assert result.ok, result.detail


def test_the_guard_is_in_the_harness():
    """A check nothing runs guards nothing."""
    assert gate.CHECKS["withdrawn-activity-kept"].run is data_kept.check_withdrawn_activity_kept


def _scratch(tmp_path: Path) -> Path:
    """The legitimate shapes, each in the place the served tree holds it."""
    root = tmp_path / "traen"
    (root / "db").mkdir(parents=True)
    (root / "sync").mkdir()
    (root / "analytics").mkdir()
    files = {
        "db/models.py": (
            "class WithdrawnActivity(Base):\n"
            "    __tablename__ = 'withdrawn_activities'\n"
        ),
        # the finders
        "db/scoped.py": (
            "def newest_withdrawn_log(s, session_id):\n"
            "    from traen.db.models import WithdrawnActivity\n"
            "    return s.execute(select(WithdrawnActivity).where(\n"
            "        WithdrawnActivity.session_id == session_id)).first()\n"
            "def withdrawn_log_sessions(s):\n"
            "    from traen.db.models import WithdrawnActivity\n"
            "    return set(s.execute(select(WithdrawnActivity.session_id)).scalars())\n"
            "def withdrawn_log_restored_to(s, key):\n"
            "    from traen.db.models import WithdrawnActivity\n"
            "    return s.execute(select(WithdrawnActivity).where(WithdrawnActivity.restored_to == key)).first()\n"
        ),
        # the delete path: the row goes in beside the raw that goes out; a kept row is taken back
        "sync/manual.py": (
            "from traen.db.models import RawActivity, WithdrawnActivity\n"
            "from traen.db.scoped import newest_withdrawn_log\n"
            "def delete_rows(db, raw):\n"
            "    db.add(WithdrawnActivity(activity_key=raw.key, set_count=0, raw_data=raw.raw_data))\n"
            "    db.execute(delete(ActivityResult).where(ActivityResult.raw_activity_id == raw.id))\n"
            "    db.delete(raw)\n"
            "def tick(db, session_id):\n"
            "    kept = newest_withdrawn_log(db, session_id)\n"
            "    kept.restored_at = func.now()\n"
        ),
        "sync/session_reports.py": (
            "def take(self, session_id, key):\n"
            "    from traen.db.scoped import newest_withdrawn_log\n"
            "    kept = newest_withdrawn_log(self._db, session_id)\n"
            "    kept.restored_to = key\n"
        ),
        # another table's words, which are no business of the guard's
        "analytics/recent.py": (
            "def recent(db):\n"
            "    return db.execute(text('SELECT id FROM raw_activities'))\n"
        ),
    }
    for rel, text in files.items():
        (root / rel).write_text(text, encoding="utf-8")
    return root


def test_the_legitimate_shapes_pass(tmp_path):
    result = data_kept.check_withdrawn_activity_kept(root=_scratch(tmp_path))
    assert result.ok, result.detail


@pytest.mark.parametrize("rel, text, says", [
    # named outside the modules that own it: in an import, as a name, off a module
    ("analytics/recent.py", "from traen.db.models import WithdrawnActivity\n", "names WithdrawnActivity"),
    ("analytics/recent.py", "from traen.db import models\ndef r(s):\n    return s.get(models.WithdrawnActivity, 1)\n",
     "names WithdrawnActivity"),
    ("analytics/recent.py", "def r(s, WithdrawnActivity):\n    return select(WithdrawnActivity)\n",
     "names WithdrawnActivity"),
    # the table by its name, past the model
    ("analytics/recent.py", "def r(metadata):\n    return metadata.tables['withdrawn_activities']\n",
     "names the table"),
    # a Python read outside the finders, in a module that may name the model
    ("sync/session_reports.py",
     "def waiting(s):\n    from traen.db.models import WithdrawnActivity\n"
     "    return s.execute(select(WithdrawnActivity))\n",
     "reads WithdrawnActivity outside the finders"),
    ("sync/manual.py",
     "def words(s):\n    return s.execute(select(WithdrawnActivity.raw_data)).all()\n",
     "reads WithdrawnActivity outside the finders"),
    ("sync/manual.py", "def one(s, id):\n    return s.get(WithdrawnActivity, id)\n",
     "reads WithdrawnActivity outside the finders"),
    ("sync/manual.py", "def count(s):\n    return s.execute(select(func.count()).select_from(WithdrawnActivity))\n",
     "reads WithdrawnActivity outside the finders"),
    ("sync/manual.py", "def old_style(s):\n    return s.query(WithdrawnActivity).all()\n",
     "reads WithdrawnActivity outside the finders"),
    # the name of a finder elsewhere is not a finder
    ("sync/manual.py",
     "def newest_withdrawn_log(s):\n    return s.execute(select(WithdrawnActivity))\n",
     "reads WithdrawnActivity outside the finders"),
    # SQL, anywhere, whichever way it is spelled
    ("analytics/recent.py", "def r(s):\n    return s.execute(text('SELECT raw_data FROM withdrawn_activities'))\n",
     "reads withdrawn_activities in SQL"),
    ("sync/manual.py", "def r(s):\n    return s.execute(text('select count(*)\\n from withdrawn_activities'))\n",
     "reads withdrawn_activities in SQL"),
    ("analytics/recent.py",
     "def r(s):\n    return s.execute(text('SELECT 1 FROM raw_activities JOIN withdrawn_activities ON true'))\n",
     "reads withdrawn_activities in SQL"),
    ("db/scoped.py", "def r(s):\n    return s.execute(text('DELETE FROM withdrawn_activities'))\n",
     "erases withdrawn_activities"),
    ("sync/manual.py", "def r(s):\n    return s.execute(text('truncate table withdrawn_activities'))\n",
     "erases withdrawn_activities"),
    ("sync/manual.py", "def r(s):\n    return s.execute(text('TRUNCATE withdrawn_activities'))\n",
     "erases withdrawn_activities"),
    # the two ways to delete in Python
    ("sync/manual.py", "def erase(db):\n    db.execute(delete(WithdrawnActivity))\n", "deletes from WithdrawnActivity"),
    ("sync/manual.py",
     "def erase(db, key):\n    db.execute(delete(WithdrawnActivity).where(WithdrawnActivity.restored_to == key))\n",
     "deletes from WithdrawnActivity"),
    ("sync/manual.py",
     "def erase(db, sid):\n    kept = newest_withdrawn_log(db, sid)\n    db.delete(kept)\n",
     "deletes a kept row it read"),
    ("sync/service.py",
     "def erase(self, key):\n    from traen.db.scoped import withdrawn_log_restored_to\n"
     "    row = withdrawn_log_restored_to(self._db, key)\n    self._db.delete(row)\n",
     "deletes a kept row it read"),
])
def test_a_planted_offender_fails_the_build(tmp_path, rel, text, says):
    root = _scratch(tmp_path)
    (root / rel).write_text(text, encoding="utf-8")
    result = data_kept.check_withdrawn_activity_kept(root=root)
    assert not result.ok
    assert f"traen/{rel}:" in result.detail and says in result.detail
