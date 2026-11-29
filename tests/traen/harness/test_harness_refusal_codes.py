"""The ``refusal-codes`` harness check: every refusal code traen raises is a literal that fits the call
record's pattern, or another refusal's ``.code``.

Each case plants a tree under ``tmp_path``: the pattern's module as the shipped one states it, and one
module of raises.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from scripts.harness import architecture

PATTERN = 'REFUSAL_CODE_PATTERN = "^[A-Z][A-Z0-9_]{0,39}$"\n'


def _check(tmp_path: Path, source: str, rel: str = "traen/planted.py", *, pattern: str = PATTERN):
    for path, text in (("traen/db/tool_call_models.py", pattern), (rel, textwrap.dedent(source).lstrip())):
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return architecture.check_refusal_codes(tmp_path)


def test_the_shipped_tree_passes():
    result = architecture.check_refusal_codes()
    assert result.ok, result.detail


def test_literal_codes_and_another_refusals_code_pass(tmp_path):
    result = _check(tmp_path, '''
        def gate(exc, blocking):
            raise CodedRefused("STALE_BRIEF", f"stale: {exc}")
            raise refused("put_sessions", exc.code, exc.message)
            raise PlanItemsRefused(fault.code, "text")
            raise PlanWriteError("blocked", code=blocking[0].code)
            raise PlanWriteConflict("moved", code="STALE_BASE_REVISION")
            raise PlanWriteError("no code at all")
    ''')
    assert result.ok, result.detail
    assert result.detail.startswith("5 coded refusals")


@pytest.mark.parametrize("raise_line, said", [
    ('raise CodedRefused("stale brief", "x")', "does not fit"),
    ('raise BriefTokenRefused("NO-BRIEF", "x")', "does not fit"),
    ('raise refused("plan_items", "busy", "x")', "does not fit"),
    ('raise PlanWriteError("x", code="Stale")', "does not fit"),
    ('raise CodedRefused(sent.upper(), "x")', "neither a literal"),
    ('raise CodedRefused(f"{sent}", "x")', "neither a literal"),
    ('raise refused("plan_items", sent, "x")', "neither a literal"),
    ('raise PastOrDoneRefused("x", code=sent)', "neither a literal"),
    ('raise CodedRefused(*sent)', "neither a literal"),
])
def test_a_code_that_is_not_traens_own_fails(tmp_path, raise_line, said):
    result = _check(tmp_path, f'''
        def tool(sent):
            {raise_line}
    ''')
    assert not result.ok
    assert "traen/planted.py:2" in result.detail and said in result.detail


def test_only_the_gates_own_forwarder_may_pass_its_code_parameter_on(tmp_path):
    forwarder = '''
        def refused(tool, code, message):
            return CodedRefused(code, message)
    '''
    assert _check(tmp_path, forwarder, rel="traen/app/tools/plan_gate.py").ok
    elsewhere = _check(tmp_path / "other", forwarder, rel="traen/app/tools/plan_store.py")
    assert not elsewhere.ok and "traen/app/tools/plan_store.py:2" in elsewhere.detail


def test_a_pattern_that_is_not_a_literal_fails(tmp_path):
    result = _check(tmp_path, "x = 1\n", pattern='REFUSAL_CODE_PATTERN = "^" + "[A-Z]+$"\n')
    assert not result.ok and "REFUSAL_CODE_PATTERN is not a literal string" in result.detail
