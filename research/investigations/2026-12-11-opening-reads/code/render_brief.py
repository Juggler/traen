"""Render traen's brief from its own test fixtures (synthetic, made-up text) and write each text to the
private folder, with each part's size and position. traen's test conftest takes only items under tests/traen, so
it runs from a detached worktree (never merged):

  git worktree add --detach /tmp/ocr-render HEAD
  mkdir -p /tmp/ocr-render/tests/traen/zz_lab && touch /tmp/ocr-render/tests/traen/zz_lab/__init__.py
  cp research/investigations/2026-12-11-opening-reads/code/render_brief.py \
     /tmp/ocr-render/tests/traen/zz_lab/test_render_brief.py
  cd /tmp/ocr-render && TRAEN_TEST_DATABASE_URL=postgresql+psycopg://traen:traen@localhost:5432/traen_test_lab_cc \
     <repo>/.venv/bin/python -m pytest -q -s -p no:randomly tests/traen/zz_lab/test_render_brief.py

Writes <private>/briefs/<case>.txt and <private>/briefs/<case>.json. Generated text, never committed.
"""
from __future__ import annotations

import json
import os
import pathlib
import re

import pytest

from tests.traen.plan_items import test_brief as tb
from traen.db.session import session_scope

OUT = pathlib.Path(os.environ.get("TRAEN_RESEARCH_PRIVATE", str(pathlib.Path.home() / "traen-research-private"))) \
    / "2026-12-11-opening-reads" / "briefs"


def _parts(text: str) -> list[dict]:
    heads = [(m.start(), m.group(1)) for m in re.finditer(r"^== (.+?) ==$", text, flags=re.M)]
    out = [{"part": "head", "at": 0, "chars": heads[0][0] if heads else len(text)}]
    for i, (at, name) in enumerate(heads):
        end = heads[i + 1][0] if i + 1 < len(heads) else len(text)
        out.append({"part": name, "at": at, "chars": end - at})
    return out


def _dump(name: str, brief) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.txt").write_text(brief.text)
    meta = {"chars": brief.chars, "fixed_chars": brief.fixed_chars, "over_budget": brief.over_budget,
            "cut": brief.cut, "parts": _parts(brief.text)}
    (OUT / f"{name}.json").write_text(json.dumps(meta, indent=1))
    print(name, json.dumps(meta))


@pytest.mark.parametrize("case", ["plain", "largest", "largest_checkins", "labelled_largest", "quiet"])
def test_render(engine, case):
    with session_scope(engine) as s:
        if case in ("plain", "quiet"):
            tb.seed_peak_fixture(s)
        else:
            tb.seed_peak_fixture(s, labelled=case.startswith("labelled"), phase_ends=tb.MAX_PHASE_ENDS,
                                 phase_title=tb._text(120), illness_onset="2026-11-26")
    if case in ("plain", "quiet"):
        tb._plan_both_weeks(engine)
    else:
        tb._plan_at_its_largest(engine)
    if case == "largest_checkins":
        tb._check_ins_at_their_largest(engine)
    brief = tb._brief(engine, tb.QUIET if case == "quiet" else tb.PEAK)
    _dump(case, brief)
