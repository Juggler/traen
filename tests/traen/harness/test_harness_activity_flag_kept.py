"""The ``activity-flag-kept`` guard must catch what it claims (WP11, WORKLOG D31).

Green on the served tree, red on a planted offender in a scratch ``traen/`` tree: the check takes ``root``
for exactly this, so the served package is never edited by a test.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import data_kept, gate

ROOT = Path(__file__).resolve().parents[3]


def test_the_served_tree_passes():
    result = data_kept.check_activity_flag_kept()
    assert result.ok, result.detail


def test_the_guard_is_in_the_harness():
    """A check nothing runs guards nothing."""
    assert gate.CHECKS["activity-flag-kept"].run is data_kept.check_activity_flag_kept


def _scratch(tmp_path: Path) -> Path:
    """The legitimate shapes, each in the place the served tree holds it."""
    root = tmp_path / "traen"
    (root / "db").mkdir(parents=True)
    (root / "sync").mkdir()
    (root / "commands").mkdir()
    (root / "analytics").mkdir()
    files = {
        "db/models.py": (
            "class ActivityFlag(Base):\n"
            "    __tablename__ = 'activity_flags'\n"
        ),
        # the one module that reads and writes the table: a flag is added, read, and stamped, never deleted
        "sync/activity_flags.py": (
            "from traen.db.models import ActivityFlag, RawActivity\n"
            "def flagged(db, raw):\n"
            "    return db.execute(select(ActivityFlag.id).where(ActivityFlag.provider == raw.provider)).first()\n"
            "def flag(db, raw, reason):\n"
            "    db.add(ActivityFlag(provider=raw.provider, provider_activity_id=raw.key, reason=reason))\n"
            "def _standing(db, key):\n"
            "    live = select(ActivityFlag).where(ActivityFlag.provider_activity_id == key)\n"
            "    rows = list(db.execute(live).scalars())\n"
            "    return rows[0]\n"
            "def unflag(db, key):\n"
            "    standing = _standing(db, key)\n"
            "    raw = db.execute(select(RawActivity)).scalar_one_or_none()\n"
            "    standing.unflagged_at = func.now()\n"
            "    db.delete(raw)\n"  # a row of another model, deleted beside a flag: not the guard's
        ),
        # the reads' one read of a live flag's reason, beside the words it is said in
        "analytics/flagged_recording.py": (
            "from traen.db.models import ActivityFlag\n"
            "def flag_reason(db, activity):\n"
            "    return db.execute(select(ActivityFlag.reason).limit(1)).scalar_one_or_none()\n"
        ),
        # the transform and the commands reach it through its functions only
        "sync/service.py": (
            "from traen.sync.activity_flags import flagged\n"
            "def transform(self, raw):\n"
            "    self._db.execute(delete(ActivityResult).where(ActivityResult.raw_activity_id == raw.id))\n"
            "    return flagged(self._db, raw)\n"
        ),
        "commands/flag.py": (
            "from traen.sync.activity_flags import flag, unflag\n"
            "def run(db, raw):\n"
            "    return flag(db, raw, 'a glitch')\n"
        ),
    }
    for rel, text in files.items():
        (root / rel).write_text(text, encoding="utf-8")
    return root


def test_the_legitimate_shapes_pass(tmp_path):
    result = data_kept.check_activity_flag_kept(root=_scratch(tmp_path))
    assert result.ok, result.detail


@pytest.mark.parametrize("rel, text, says", [
    # named outside the module that owns it: in an import, as a name, off a module, the table by name
    ("commands/flag.py", "from traen.db.models import ActivityFlag\n", "names ActivityFlag outside its module"),
    ("sync/service.py", "from traen.db import models\ndef r(s):\n    return s.get(models.ActivityFlag, 1)\n",
     "names ActivityFlag outside its module"),
    ("commands/flag.py", "def r(metadata):\n    return metadata.tables['activity_flags']\n",
     "names the table outside its module"),
    # SQL, anywhere, whichever way it is spelled
    ("sync/service.py", "def r(s):\n    s.execute(text('DELETE FROM activity_flags'))\n",
     "erases activity_flags in SQL"),
    ("sync/activity_flags.py", "def r(s):\n    s.execute(text('delete\\n from activity_flags where true'))\n",
     "erases activity_flags in SQL"),
    ("sync/activity_flags.py", "def r(s):\n    s.execute(text('truncate table activity_flags'))\n",
     "erases activity_flags in SQL"),
    ("db/models.py", "def r(s):\n    s.execute(text('TRUNCATE activity_flags CASCADE'))\n",
     "erases activity_flags in SQL"),
    # Core's delete and the ORM's bulk delete
    ("sync/activity_flags.py", "def erase(db):\n    db.execute(delete(ActivityFlag))\n", "deletes from ActivityFlag"),
    ("analytics/flagged_recording.py", "def erase(db):\n    db.execute(delete(ActivityFlag))\n",
     "deletes from ActivityFlag"),
    ("sync/activity_flags.py",
     "def erase(db, key):\n    db.execute(delete(ActivityFlag).where(ActivityFlag.provider_activity_id == key))\n",
     "deletes from ActivityFlag"),
    ("sync/activity_flags.py", "def erase(db):\n    db.execute(sa.delete(ActivityFlag.__table__))\n",
     "deletes from ActivityFlag"),
    ("sync/activity_flags.py", "def erase(db):\n    db.query(ActivityFlag).filter(True).delete()\n",
     "deletes from ActivityFlag"),
    # a row read, then deleted: by assignment, through a name, in a loop, through a helper's answer
    ("sync/activity_flags.py",
     "def erase(db, key):\n    flag = db.execute(select(ActivityFlag)).scalar_one()\n    db.delete(flag)\n",
     "deletes a flag row it read"),
    ("sync/activity_flags.py", "def erase(db, id):\n    db.delete(db.get(ActivityFlag, id))\n",
     "deletes from ActivityFlag"),
    ("sync/activity_flags.py",
     "def erase(db):\n    rows = db.execute(select(ActivityFlag)).scalars().all()\n    first = rows[0]\n"
     "    db.delete(first)\n",
     "deletes a flag row it read"),
    ("sync/activity_flags.py",
     "def erase(db):\n    for flag in db.execute(select(ActivityFlag)).scalars():\n        db.delete(flag)\n",
     "deletes a flag row it read"),
    ("sync/activity_flags.py",
     "def _standing(db, key):\n    return db.execute(select(ActivityFlag)).scalar_one()\n"
     "def unflag(db, key):\n    standing = _standing(db, key)\n    db.delete(standing)\n",
     "deletes a flag row it read"),
    ("sync/activity_flags.py",
     "def flag(db, raw):\n    made = ActivityFlag(provider=raw.provider)\n    db.add(made)\n    db.delete(made)\n",
     "deletes a flag row it read"),
])
def test_a_planted_offender_fails_the_build(tmp_path, rel, text, says):
    root = _scratch(tmp_path)
    (root / rel).write_text(text, encoding="utf-8")
    result = data_kept.check_activity_flag_kept(root=root)
    assert not result.ok
    assert f"traen/{rel}:" in result.detail and says in result.detail, result.detail


@pytest.mark.parametrize("text, says", [
    # a row made, inserted or updated in Core, updated in bulk off a query, or in SQL
    ("def flag(db, raw):\n    db.add(ActivityFlag(provider=raw.provider))\n", "writes ActivityFlag"),
    ("def flag(db):\n    db.execute(insert(ActivityFlag).values(reason='x'))\n", "writes ActivityFlag"),
    ("def stamp(db):\n    db.execute(sa.update(ActivityFlag).values(unflagged_at=None))\n", "writes ActivityFlag"),
    ("def stamp(db):\n    db.query(ActivityFlag).filter(True).update({'reason': 'x'})\n", "writes ActivityFlag"),
    ("def stamp(db):\n    db.execute(text('UPDATE activity_flags SET unflagged_at = now()'))\n",
     "writes activity_flags in SQL"),
    ("def flag(db):\n    db.execute(text('insert into activity_flags (reason) values (1)'))\n",
     "writes activity_flags in SQL"),
    # a row read, then changed
    ("def stamp(db):\n    flag = db.execute(select(ActivityFlag)).scalar_one()\n    flag.unflagged_at = None\n",
     "writes a flag row it read"),
    ("def stamp(db):\n    for flag in db.execute(select(ActivityFlag)).scalars():\n        flag.reason += 'x'\n",
     "writes a flag row it read"),
])
def test_the_reads_module_may_only_read_a_flag(tmp_path, text, says):
    """The flagged recording's wording names the model to read a live flag's reason; a write there
    would be a second writer the one store (``sync/activity_flags.py``) cannot see."""
    root = _scratch(tmp_path)
    (root / "analytics/flagged_recording.py").write_text(
        "from traen.db.models import ActivityFlag\n" + text, encoding="utf-8"
    )
    result = data_kept.check_activity_flag_kept(root=root)
    assert not result.ok
    assert "traen/analytics/flagged_recording.py:" in result.detail and says in result.detail, result.detail
