"""The ``athlete-input-noted`` guard (review item 2, WORKLOG D200): every writer of the athlete's input
in the app notes it for the brief token's input mark, and nothing else does."""

from __future__ import annotations

import pytest

from scripts.harness import domain_rules

STORE = "traen/interactions/store.py"
MANUAL = "traen/sync/manual.py"


def test_the_real_tree_notes_every_writer():
    result = domain_rules.check_athlete_input_noted()
    assert result.ok, result.detail


@pytest.mark.parametrize("rel, note, writer", [
    (STORE, '    if changed and source == APP:\n        note_input(s, "answer", f"{question_id}:{answer_date}")\n',
     "record_check_in_answer"),
    (STORE, '    s.flush()\n    note_input(s, "comment", row.id)\n', "add_comment"),
    ("traen/interactions/session_report_write.py",
     '    if changed and report.updated_by == APP:\n        note_input(db, "report", report.id)\n',
     "put_session_report"),
    (MANUAL, '    if log.source == APP:\n        note_input(db, "activity", key)\n', "log_manual_activity"),
    (MANUAL, '        if summary["deleted"]:\n            note_input(db, "activity", summary["activity_key"])\n',
     "remove_completion"),
    (MANUAL, '        if after != before:\n            note_input(db, "activity", key)\n', "_existing_completion"),
], ids=["answer", "comment", "report", "log", "untick", "upgrade"])
def test_a_writer_that_stops_noting_fails(scratch_tree, rel, note, writer):
    path = scratch_tree / rel
    source = path.read_text(encoding="utf-8")
    assert source.count(note) == 1, note
    head, line = note.rstrip("\n").rsplit("\n", 1)
    indent = line[: len(line) - len(line.lstrip())]
    path.write_text(source.replace(note, f"{head}\n{indent}pass\n"), encoding="utf-8")
    result = domain_rules.check_athlete_input_noted()
    assert not result.ok and f"{writer} does not call note_input" in result.detail, result.detail


def test_a_writer_renamed_away_fails(scratch_tree):
    path = scratch_tree / STORE
    path.write_text(path.read_text(encoding="utf-8").replace("def add_comment(", "def add_a_comment("),
                    encoding="utf-8")
    result = domain_rules.check_athlete_input_noted()
    assert not result.ok and "no longer defines add_comment: teach this check" in result.detail, result.detail


@pytest.mark.parametrize("planted", [
    "from traen.interactions.input_log import note_input\n\n\ndef go(s):\n    note_input(s, 'answer', 'q:d')\n",
    "from traen.interactions import input_log\n\n\ndef go(s):\n    input_log.note_input(s, 'answer', 'q:d')\n",
    "from traen.interactions.input_log import note_input as noted\n",
], ids=["tool-call", "attribute", "import"])
def test_a_note_outside_the_writers_fails(scratch_tree, planted):
    """A tool noting what the athlete's Claude recorded would stale its own brief."""
    (scratch_tree / "traen/app/tools/item2_planted.py").write_text(planted, encoding="utf-8")
    result = domain_rules.check_athlete_input_noted()
    assert not result.ok and "item2_planted.py" in result.detail and "outside the writers" in result.detail, (
        result.detail)


def test_a_note_in_another_function_of_a_writers_module_fails(scratch_tree):
    path = scratch_tree / MANUAL
    path.write_text(path.read_text(encoding="utf-8") + "\n\ndef planted(db):\n    note_input(db, 'activity', 'k')\n",
                    encoding="utf-8")
    result = domain_rules.check_athlete_input_noted()
    assert not result.ok and "outside the writers" in result.detail, result.detail
