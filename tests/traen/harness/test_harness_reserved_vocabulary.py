"""The ``reserved-vocabulary`` guard: a package that describes names no state it does not observe.

Each listed file of each row is an entry point of its own (gap 5's finding: a guard stays green for
the wrong reason until an offender fires it from every file it claims to read), so each one gets a
plant and a near-miss. The check takes ``root``, so plants go into a scratch tree under ``tmp_path``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness.domain_rules import RESERVED_VOCABULARIES, Reserved, check_reserved_vocabulary

ENTRIES = [(row, entry) for row in RESERVED_VOCABULARIES for entry in row.files]


def _write(path: Path, source: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")


def _tree(root: Path, row: Reserved) -> None:
    """Every file the row lists, harmless; a folder gets one module."""
    for entry in row.files:
        _write(root / (f"{entry}base.py" if entry.endswith("/") else entry), "VALUE = 1\n")


def _target(entry: str) -> str:
    return f"{entry}planted.py" if entry.endswith("/") else entry


@pytest.mark.parametrize(("row", "entry"), ENTRIES, ids=[entry for _, entry in ENTRIES])
def test_a_reserved_word_in_a_listed_file_fails_and_prose_there_passes(tmp_path, row, entry):
    _tree(tmp_path, row)
    word = row.words[0]
    _write(tmp_path / _target(entry), f'"""Nothing here is a {word} index: this package cannot observe one."""\n')
    assert check_reserved_vocabulary(tmp_path, (row,)).ok
    _write(tmp_path / _target(entry), f"def heat_{word}_index():\n    return None\n")
    result = check_reserved_vocabulary(tmp_path, (row,))
    assert not result.ok and f"{_target(entry)}: `heat_{word}_index` contains reserved `{word}`" in result.detail


def test_a_short_label_is_a_name_and_a_short_docstring_is_prose(tmp_path):
    """A `Literal` value or an enum member is a name: `fatigue_signal` reaching a reader through a finding
    kind is the claim the toolkit refuses. A docstring is exempt by node identity, however short (gap 18:
    a comparison with the cleaned `ast.get_docstring` exempted none whose raw text differed)."""
    row = Reserved("a toolkit", ("traen/kit/",), ("fatigue",))
    _write(tmp_path / "traen/kit/doc.py", '"""Fatigue.\n"""\n')
    assert check_reserved_vocabulary(tmp_path, (row,)).ok
    _write(tmp_path / "traen/kit/kind.py", 'KIND = "fatigue_signal"\n')
    result = check_reserved_vocabulary(tmp_path, (row,))
    assert not result.ok and "`fatigue_signal` contains reserved `fatigue`" in result.detail


def test_a_listed_file_that_is_missing_fails(tmp_path):
    result = check_reserved_vocabulary(tmp_path, (Reserved("a package", ("traen/gone.py",), ("x",)),))
    assert not result.ok and "traen/gone.py is missing" in result.detail
