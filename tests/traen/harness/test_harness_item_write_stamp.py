"""The ``item-write-stamp`` guard (package 4, A.7): nothing in the product writes plan items past
the brief's marks. Every caller of ``put_items`` passes ``expected_stamp`` and ``expected_inputs``;
the guard follows an alias and a module attribute, and reads a reference that is no call as a way
round it."""

from __future__ import annotations

import pytest

from scripts.harness import domain_rules

TOOL = "traen/app/tools/plan_store.py"
NO_STAMP, MAYBE_NONE, NO_CALL = "without expected_stamp", "expected_stamp that can be None", "without calling it"


def test_the_real_tree_passes_the_stamp():
    result = domain_rules.check_item_write_stamp()
    assert result.ok, result.detail


@pytest.mark.parametrize("planted, said", [
    ("from traen.coach.items.write import put_items\n\n\ndef go(e, p):\n    return put_items(e, p)\n", NO_STAMP),
    ("from traen.coach.items.write import put_items as store\n\n\ndef go(e, p):\n    return store(e, p)\n", NO_STAMP),
    ("from traen.coach.items import write\n\n\ndef go(e, p):\n    return write.put_items(e, p)\n", NO_STAMP),
    ("from traen.coach.items.write import put_items\n\n\ndef go(e, p, kw):\n    return put_items(e, p, **kw)\n",
     NO_STAMP),
    ("import traen.coach.items.write as w\n\n\ndef go(e, p):\n    return w.put_items(e, p, expected_stamp=None)\n",
     MAYBE_NONE),
    ("from traen.coach.items.write import put_items\n\n\ndef go(e, p, n):\n"
     "    return put_items(e, p, expected_stamp=n if n else None)\n", MAYBE_NONE),
    ("from functools import partial\n\nfrom traen.coach.items.write import put_items\n\nGO = partial(put_items)\n",
     NO_CALL),
    ("from traen.coach.items import write\n\nGO = write.put_items\n", NO_CALL),
    ("from traen.coach.items import write\n\nGO = getattr(write, 'put_items')\n", NO_CALL),
], ids=["plain", "alias", "module", "kwargs", "none", "maybe-none", "partial", "attribute", "getattr"])
def test_a_planted_caller_fails(scratch_tree, planted, said):
    (scratch_tree / "traen/app/wp4_planted.py").write_text(planted, encoding="utf-8")
    result = domain_rules.check_item_write_stamp()
    assert not result.ok and "wp4_planted.py" in result.detail and said in result.detail, result.detail


@pytest.mark.parametrize("passed, said", [
    ("expected_stamp=expected.stamp,", NO_STAMP), ("expected_inputs=expected.inputs, ", "without expected_inputs"),
])
def test_the_published_tool_dropping_a_mark_fails(scratch_tree, passed, said):
    path = scratch_tree / TOOL
    source = path.read_text(encoding="utf-8")
    assert passed in source
    path.write_text(source.replace(passed, ""), encoding="utf-8")
    result = domain_rules.check_item_write_stamp()
    assert not result.ok and TOOL in result.detail and said in result.detail, result.detail


def test_a_tree_with_no_caller_fails(scratch_tree):
    """A renamed seam must not pass by finding nothing (the tool, its one caller, renamed)."""
    path = scratch_tree / TOOL
    path.write_text(path.read_text(encoding="utf-8").replace("put_items", "write_the_items"), encoding="utf-8")
    result = domain_rules.check_item_write_stamp()
    assert not result.ok and "teach this check" in result.detail, result.detail


@pytest.mark.parametrize("planted", [
    "from traen.coach.write import put_sessions\n\n\ndef go(e, p):\n    return put_sessions(e, p)\n",
    "from traen.coach.write import put_sessions as store\n\n\ndef go(e, p):\n    return store(e, p)\n",
    "from traen.coach import write\n\n\ndef go(e, p):\n    return write.put_sessions(e, p)\n",
    "from traen.coach.write import put_sessions\n\n\ndef go(e, p):\n"
    "    return put_sessions(e, p, check_brief=None)\n",
    # A relative import is the module too (round 2's survey, K-11), and so is a module of the package.
    "from ..coach.write import put_sessions\n\n\ndef go(e, p):\n    return put_sessions(e, p)\n",
    "from traen.coach.write.put import put_sessions\n\n\ndef go(e, p):\n    return put_sessions(e, p)\n",
    "from ..coach.write.put import put_sessions\n\n\ndef go(e, p):\n    return put_sessions(e, p)\n",
], ids=["plain", "alias", "module", "none", "relative", "submodule", "relative-submodule"])
def test_a_session_write_past_the_stamp_fails(scratch_tree, planted):
    (scratch_tree / "traen/app/wp4_planted.py").write_text(planted, encoding="utf-8")
    result = domain_rules.check_item_write_stamp()
    assert not result.ok and "wp4_planted.py" in result.detail and "check_brief" in result.detail, result.detail
