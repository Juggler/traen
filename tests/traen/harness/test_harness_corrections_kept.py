"""The ``corrections-kept`` guard must catch what it claims (WP47 PR 1).

A correction is withdrawn, never deleted: green on the served tree, red on a planted offender in a scratch
``traen/`` tree (the check takes ``root`` for exactly this, so the served package is never edited by a test).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import data_kept, gate


def test_the_served_tree_passes():
    result = data_kept.check_corrections_kept()
    assert result.ok, result.detail


def test_the_guard_is_in_the_harness():
    assert gate.CHECKS["corrections-kept"].run is data_kept.check_corrections_kept


def _scratch(tmp_path: Path) -> Path:
    root = tmp_path / "traen"
    (root / "db").mkdir(parents=True)
    (root / "hr_quality").mkdir()
    (root / "db" / "hr_quality_models.py").write_text(
        "class Correction(Base):\n    __tablename__ = 'corrections'\n", encoding="utf-8"
    )
    (root / "hr_quality" / "service.py").write_text(
        "from traen.db.hr_quality_models import Correction\n"
        "def withdraw(db, id, reason):\n"
        "    row = db.get(Correction, id)\n"
        "    row.withdrawn_at = func.now()\n"
        "    row.withdraw_reason = reason\n",
        encoding="utf-8",
    )
    return root


def test_the_legitimate_shapes_pass(tmp_path):
    result = data_kept.check_corrections_kept(root=_scratch(tmp_path))
    assert result.ok, result.detail


@pytest.mark.parametrize("rel, text, says", [
    ("hr_quality/service.py", "def erase(db):\n    db.execute(delete(Correction))\n", "deletes from Correction"),
    ("hr_quality/service.py", "def erase(db, id):\n    row = db.get(Correction, id)\n    db.delete(row)\n",
     "deletes a correction row it read"),
    ("hr_quality/service.py", "def erase(s):\n    s.execute(text('DELETE FROM corrections'))\n",
     "erases corrections in SQL"),
    ("commands/x.py", "from traen.db.hr_quality_models import Correction\n", "names Correction outside its module"),
])
def test_a_planted_offender_fails_the_build(tmp_path, rel, text, says):
    root = _scratch(tmp_path)
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text, encoding="utf-8")
    result = data_kept.check_corrections_kept(root=root)
    assert not result.ok
    assert f"traen/{rel}:" in result.detail and says in result.detail, result.detail
