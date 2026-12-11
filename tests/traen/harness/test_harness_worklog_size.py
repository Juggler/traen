"""The ``worklog-size`` guard: `WORKLOG.md` stays under its cap, the one its header states.

Green on the real tree; red on a scratch copy grown past the cap by one byte, and on one with the file
gone, each failure naming the file.
"""

from __future__ import annotations

import pytest

from scripts.harness import gate, worklog

pytestmark = pytest.mark.xdist_group("source-tree")  # the real tree, or the worker's scratch copy

PAGE = "WORKLOG.md"


def test_the_guard_is_registered_and_green():
    assert gate.CHECKS["worklog-size"].run is worklog.check_worklog_size
    result = worklog.check_worklog_size()
    assert result.ok, result.detail


def test_the_header_states_the_cap_the_guard_holds():
    head = (worklog._paths.ROOT / PAGE).read_text(encoding="utf-8").split("\n## ", 1)[0]
    assert f"{worklog.WORKLOG_CAP_BYTES:,} bytes" in head and "`worklog-size`" in head, head


def test_a_file_one_byte_over_the_cap_fails(scratch_tree):
    page = scratch_tree / PAGE
    data = page.read_bytes()
    assert len(data) < worklog.WORKLOG_CAP_BYTES
    page.write_bytes(data + b"x" * (worklog.WORKLOG_CAP_BYTES - len(data)))
    assert worklog.check_worklog_size().ok  # at the cap is within it
    page.write_bytes(page.read_bytes() + b"x")
    result = worklog.check_worklog_size()
    assert not result.ok and PAGE in result.detail and "over its cap" in result.detail, result.detail


def test_a_multibyte_character_counts_as_its_bytes(scratch_tree):
    page = scratch_tree / PAGE
    data = page.read_bytes()
    filler = worklog.WORKLOG_CAP_BYTES - len(data) - 1
    page.write_bytes(data + b"x" * filler + "—".encode())  # three bytes, one character
    result = worklog.check_worklog_size()
    assert not result.ok and "over its cap" in result.detail, result.detail


def test_a_missing_file_fails(scratch_tree):
    (scratch_tree / PAGE).unlink()
    result = worklog.check_worklog_size()
    assert not result.ok and PAGE in result.detail and "missing" in result.detail, result.detail
