"""The ``research-lab`` guard: green on the real tree; red on a scratch copy that plants a data file in research/
or edits a frozen preregistration, each failure naming the file."""

from __future__ import annotations

import json

import pytest

from research.lab import notebook
from scripts.harness import data_kept, gate

pytestmark = pytest.mark.xdist_group("source-tree")  # the real tree, or the worker's scratch copy


def test_the_guard_is_registered_and_green():
    assert gate.CHECKS["research-lab"].run is data_kept.check_research_lab
    result = data_kept.check_research_lab()
    assert result.ok, result.detail


def test_a_data_file_in_research_fails(scratch_tree):
    (scratch_tree / "research").mkdir(exist_ok=True)
    (scratch_tree / "research" / "export.csv").write_text("day,hr\n", encoding="utf-8")
    result = data_kept.check_research_lab()
    assert not result.ok and "research/export.csv" in result.detail, result.detail


def test_an_edited_frozen_prereg_fails(scratch_tree):
    folder = scratch_tree / "research" / "investigations" / "2026-01-01-planted"
    folder.mkdir(parents=True)
    (folder / "README.md").write_text(
        "---\nid: 2026-01-01-planted\nquestion: q\nlens: anomaly\ntopic: t\nstatus: open\ndata: synthetic\n"
        "started: 2026-01-01\n---\n", encoding="utf-8")
    prereg = folder / "prereg.md"
    prereg.write_text("# Preregistration\nA beats B.\n", encoding="utf-8")
    ledger = scratch_tree / "research" / "ledger.jsonl"
    line = {"event": "prereg", "investigation": folder.name, "file": "prereg.md",
            "sha256": notebook.text_sha256(prereg)}
    with ledger.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line) + "\n")
    assert data_kept.check_research_lab().ok
    prereg.write_text("# Preregistration\nB beats A, as it turned out.\n", encoding="utf-8")
    result = data_kept.check_research_lab()
    assert not result.ok and "2026-01-01-planted/prereg.md changed after it was frozen" in result.detail, result.detail
