"""The ``checkin-schedule`` guard must catch what it claims (issue 4 of the read-tool survey).

Green on the served tree, red on a scratch ``traen/`` tree holding a module that reads a check-in's
``on_sport`` or ``on_workout_type``, or the ``cadence`` of a ``Question`` it imports; a FIT record's
step cadence in a module that does not import ``Question`` passes. The check takes ``root`` so the
served package is never edited by a test.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import architecture


def test_the_served_tree_reads_a_check_ins_days_only_through_the_schedule():
    result = architecture.check_checkin_schedule()
    assert result.ok, result.detail


def _scratch(tmp_path: Path) -> Path:
    root = tmp_path / "traen"
    (root / "interactions").mkdir(parents=True)
    (root / "interactions" / "schedule.py").write_text(
        "from traen.db.interactions_models import Question\n"
        "def asked(q: Question):\n    return q.cadence == 'daily' or q.on_sport\n", encoding="utf-8")
    (root / "transformers").mkdir()
    (root / "transformers" / "fit.py").write_text("def spm(rec):\n    return rec.cadence * 2\n", encoding="utf-8")
    return root


def test_the_rule_and_a_step_cadence_are_allowed(tmp_path):
    assert architecture.check_checkin_schedule(root=_scratch(tmp_path)).ok


@pytest.mark.parametrize(("source", "field"), [
    ("from traen.db.interactions_models import Question\ndef daily(q: Question):\n    return q.cadence\n", "cadence"),
    ("def long_run(q):\n    return q.on_workout_type == 'long'\n", "on_workout_type"),
])
def test_a_second_copy_of_the_rule_fails_the_build(tmp_path, source, field):
    root = _scratch(tmp_path)
    (root / "app").mkdir()
    (root / "app" / "today.py").write_text(source, encoding="utf-8")
    result = architecture.check_checkin_schedule(root=root)
    assert not result.ok
    assert f"traen/app/today.py reads a check-in's {field}" in result.detail
