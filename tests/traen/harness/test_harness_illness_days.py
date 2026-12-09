"""The ``illness-days`` guard must catch what it claims (WORKLOG D221).

Green on the served tree and on a scratch ``traen/`` tree whose allowed modules read an episode's
dates; red on a scratch module that reads ``onset`` or ``closed_on`` as an attribute, a subscript key
or a ``get`` key. The check takes ``root`` so the served package is never edited by a test.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import architecture


def test_the_served_tree_reads_an_episodes_dates_only_through_the_one_reader():
    result = architecture.check_illness_days()
    assert result.ok, result.detail


def _scratch(tmp_path: Path) -> Path:
    root = tmp_path / "traen"
    (root / "plan").mkdir(parents=True)
    (root / "plan" / "items_read.py").write_text(
        "def spans(fmt):\n    return fmt.onset, fmt.closed_on\n", encoding="utf-8")
    (root / "schemas").mkdir()
    (root / "schemas" / "plan_items.py").write_text(
        "def check(self):\n    return self.closed_on < self.onset\n", encoding="utf-8")
    (root / "analytics").mkdir()
    (root / "analytics" / "load.py").write_text("def days(span):\n    return span.first_day\n", encoding="utf-8")
    return root


def test_the_allowed_modules_and_the_readers_output_pass(tmp_path):
    assert architecture.check_illness_days(root=_scratch(tmp_path)).ok


@pytest.mark.parametrize(("source", "field"), [
    ("def ill(fmt):\n    return fmt.onset\n", "onset"),
    ("def last(content):\n    return content['closed_on']\n", "closed_on"),
    ("def last(content):\n    return content.get('closed_on')\n", "closed_on"),
])
def test_a_second_copy_of_the_counting_rule_fails_the_build(tmp_path, source, field):
    root = _scratch(tmp_path)
    (root / "analytics" / "ill.py").write_text(source, encoding="utf-8")
    result = architecture.check_illness_days(root=root)
    assert not result.ok
    assert f"traen/analytics/ill.py reads an episode's {field}" in result.detail
