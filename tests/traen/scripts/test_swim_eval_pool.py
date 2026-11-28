"""The live swim eval fills each parse with the planned pool its case names (issue 829).

It used to call ``fill_report`` with no planned pool, so every case was filled at the 25 m
default whatever its session's pool; and an unknown value would read as no pool at all.
No model is called here.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "eval" / "swim_parse.py"


def _module():
    spec = importlib.util.spec_from_file_location("swim_parse_eval", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_case_gets_its_own_planned_pool():
    ev = _module()
    assert ev.case_planned_pool_m({"planned_pool_length": "50m"}) == 50
    assert ev.case_planned_pool_m({"planned_pool_length": "25m"}) == 25
    assert ev.case_planned_pool_m({"planned_pool_length": "25y"}) is None
    assert ev.case_planned_pool_m({}) is None


def test_an_unknown_pool_fails_loading_the_corpus(tmp_path):
    ev = _module()
    (tmp_path / "bad.json").write_text(
        json.dumps({"text": "x", "expected": {}, "planned_pool_length": "50 m"}), encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        ev.load_cases(None, tmp_path)


def test_the_committed_corpus_loads():
    ev = _module()
    assert ev.load_cases(None)
