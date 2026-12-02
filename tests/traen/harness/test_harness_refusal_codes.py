"""The ``refusal-codes`` harness check: every refusal code traen raises is a literal that fits the call
record's pattern, a caught refusal's ``.code``, or one of the reads the check lists.

Each case plants a tree under ``tmp_path``: the pattern's module, the listed reads and the forwarder as
the shipped tree has them (:data:`SHIPPED`), and one module of raises.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from scripts.harness import architecture

#: The pattern's module and every listed read and forwarder, in the shapes the shipped tree has them.
SHIPPED = {
    "traen/db/tool_call_models.py": 'REFUSAL_CODE_PATTERN = "^[A-Z][A-Z0-9_]{0,39}$"\n',
    "traen/coach/items/write.py": 'def refuse(fault):\n    return PlanItemsRefused(fault.code, "text")\n',
    "traen/coach/write/validate.py": (
        'def gate(blocking):\n    raise PlanWriteError("validation blocked", code=blocking[0].code)\n'
    ),
    "traen/app/tools/plan_gate.py": "def refused(tool, code, message):\n    return CodedRefused(code, message)\n",
    "traen/analytics/training_query/sqlite_run.py": (
        'def answered(answer):\n    code = answer["code"]\n    raise QueryFailure(code, answer["detail"])\n'
    ),
}


def _check(tmp_path: Path, source: str | None = None, rel: str = "traen/planted.py", *,
           replaced: dict[str, str | None] | None = None):
    """The check over :data:`SHIPPED` with ``replaced`` (a path's new text, or None to leave it out)
    and ``source`` planted at ``rel``."""
    files = {**SHIPPED, **(replaced or {})}
    if source is not None:
        files[rel] = textwrap.dedent(source).lstrip()
    for path, text in files.items():
        if text is None:
            continue
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return architecture.check_refusal_codes(tmp_path)


def test_the_shipped_tree_passes():
    result = architecture.check_refusal_codes()
    assert result.ok, result.detail


def test_the_shipped_shapes_pass(tmp_path):
    result = _check(tmp_path)
    assert result.ok, result.detail
    assert result.detail.startswith("4 coded refusals")


def test_literal_codes_and_a_caught_refusals_code_pass(tmp_path):
    result = _check(tmp_path, '''
        def gate(exc):
            raise CodedRefused("STALE_BRIEF", f"stale: {exc}")
            raise PlanWriteConflict("moved", code="STALE_BASE_REVISION")
            raise PlanWriteError("no code at all")
            try:
                write()
            except PlanItemsRefused as exc:
                raise refused("put_plan_items", exc.code, exc.message) from None
            except (KeyError, items.BriefTokenRefused) as caught:
                raise refused("put_sessions", caught.code, caught.message) from None
    ''')
    assert result.ok, result.detail
    assert result.detail.startswith("8 coded refusals")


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
    ('raise CodedRefused(sent.code, "x")', "neither a literal"),  # a parameter's .code, not a caught refusal's
    ('raise PlanWriteError("x", code=fault.code)', "neither a literal"),  # a listed read, in another file
])
def test_a_code_that_is_not_traens_own_fails(tmp_path, raise_line, said):
    result = _check(tmp_path, f'''
        def tool(sent):
            {raise_line}
    ''')
    assert not result.ok
    assert "traen/planted.py:2" in result.detail and said in result.detail


def test_only_a_coded_refusals_handler_binds_a_code(tmp_path):
    result = _check(tmp_path, '''
        def tool(sent):
            try:
                write(sent)
            except ValueError as exc:
                raise CodedRefused(exc.code, "x") from None
    ''')
    assert not result.ok and "traen/planted.py:5" in result.detail


def test_only_the_gates_own_forwarder_may_pass_its_code_parameter_on(tmp_path):
    forwarder = SHIPPED["traen/app/tools/plan_gate.py"]
    elsewhere = _check(tmp_path, forwarder, rel="traen/app/tools/plan_store.py")
    assert not elsewhere.ok and "traen/app/tools/plan_store.py:2" in elsewhere.detail


def test_a_listed_read_or_forwarder_no_longer_found_fails(tmp_path):
    result = _check(tmp_path, replaced={"traen/coach/write/validate.py": "x = 1\n",
                                        "traen/app/tools/plan_gate.py": None})
    assert not result.ok
    assert "traen/coach/write/validate.py: blocking[0].code is listed" in result.detail
    assert "traen/app/tools/plan_gate.py: refused is listed" in result.detail


def test_a_pattern_that_is_not_a_literal_fails(tmp_path):
    result = _check(tmp_path, replaced={"traen/db/tool_call_models.py": 'REFUSAL_CODE_PATTERN = "^" + "[A-Z]+$"\n'})
    assert not result.ok and "REFUSAL_CODE_PATTERN is not a literal string" in result.detail
