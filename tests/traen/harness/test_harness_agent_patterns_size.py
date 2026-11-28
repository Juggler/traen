"""The ``agent-patterns-size`` guard: `wiki/agent-patterns.md` stays under its cap.

Green on the real tree, with the headroom the cap was set for; red on a scratch copy grown past the cap
by one character, and on one with the page gone, each failure naming the page.
"""

from __future__ import annotations

from scripts.harness import gate, product_map

PAGE = "wiki/agent-patterns.md"


def test_the_guard_is_registered_and_green_with_headroom():
    assert gate.CHECKS["agent-patterns-size"].run is product_map.check_agent_patterns_size
    result = product_map.check_agent_patterns_size()
    assert result.ok, result.detail


def test_a_page_one_character_over_the_cap_fails(scratch_tree):
    page = scratch_tree / PAGE
    text = page.read_text(encoding="utf-8")
    assert len(text) < product_map.AGENT_PATTERNS_CAP_CHARS
    page.write_text(text + "x" * (product_map.AGENT_PATTERNS_CAP_CHARS - len(text)), encoding="utf-8")
    assert product_map.check_agent_patterns_size().ok  # at the cap is within it
    page.write_text(page.read_text(encoding="utf-8") + "x", encoding="utf-8")
    result = product_map.check_agent_patterns_size()
    assert not result.ok and PAGE in result.detail and "over its cap" in result.detail, result.detail


def test_a_missing_page_fails(scratch_tree):
    (scratch_tree / PAGE).unlink()
    result = product_map.check_agent_patterns_size()
    assert not result.ok and PAGE in result.detail and "missing" in result.detail, result.detail
