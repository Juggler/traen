"""``_run`` must report a command it cannot launch, not raise out of the gate.

The harness shells out to four external tools (ruff, pytest, npm, and whatever a
future check adds). On 2026-09-02 the full gate aborted on Windows with a bare
traceback and printed NO results: ``check_web_tests`` called
``subprocess.run(["npm", ...])``, npm on Windows is ``npm.CMD`` which
``subprocess`` will not launch by bare name, and the resulting
``FileNotFoundError`` propagated out of ``run_checks``. Every check that had
already passed — including a pytest run that had just spent 26 minutes going
green — was discarded unseen.

Three separable properties are pinned here, because fixing only the first would
leave the gate just as fragile for the next tool:

- the executable is RESOLVED (``shutil.which``), so a Windows ``.cmd`` shim runs;
- a launch failure is CONTAINED, so one missing tool costs one failed check
  rather than the whole report;
- the pipe's ENCODING is pinned, so a byte the locale codec cannot map costs a
  mojibake character rather than the report.

The last two are the load-bearing ones. They are also the reason this file
exists at all rather than a comment: the defects were invisible for as long as
they were because ``--fast`` skips ``web-tests`` and CI runs on Linux under a
UTF-8 locale, so no path anyone routinely ran could see them.
"""

from __future__ import annotations

import io
import shutil
import sys
import threading
import time
from pathlib import Path

import pytest

from scripts.harness import common, gate

ROOT = Path(__file__).resolve().parents[3]


def test_missing_binary_is_a_failed_check_not_an_exception():
    """The whole gate must survive one absent tool.

    This is the regression for the 2026-09-02 abort. Before the fix the call
    below raised ``FileNotFoundError``; ``run_checks`` did not catch it then, so
    the harness died before printing anything (a check that raises is a failed
    check since 2026-11, ``gate._run_one``, but a launch failure stays ``_run``'s
    to report, with the command it could not start).
    """
    result = gate._run("probe", ["traen-no-such-binary-exists", "--version"])

    assert result.ok is False
    assert result.name == "probe"
    # The detail has to name the command, or a red gate says nothing actionable.
    assert "traen-no-such-binary-exists" in result.detail


def test_a_real_command_still_runs_and_reports_its_exit_code():
    """The containment must not swallow ordinary success/failure.

    ``sys.executable`` rather than a bare name on purpose: this assertion is
    about exit-code plumbing, not about resolution, and the harness itself uses
    ``sys.executable`` for exactly the reason the next test covers.
    """
    ok = gate._run("probe", [sys.executable, "-c", "raise SystemExit(0)"])
    assert ok.ok is True

    bad = gate._run("probe", [sys.executable, "-c", "raise SystemExit(3)"])
    assert bad.ok is False


def test_output_is_captured_from_both_streams():
    """A failing check is only useful if it carries the tool's own message."""
    result = gate._run(
        "probe",
        [sys.executable, "-c", "import sys; print('on-stdout'); print('on-stderr', file=sys.stderr)"],
    )
    assert "on-stdout" in result.detail
    assert "on-stderr" in result.detail


def test_undecodable_output_is_reported_not_raised():
    """A byte the pipe's codec cannot map must cost one character, not the gate.

    ``text=True`` with no ``encoding=`` decodes with the locale codec — cp1252 on
    a Danish Windows box, where 0x90 is simply undefined. The tools the harness
    shells out to emit UTF-8 regardless, so one arrow, one box-drawing glyph or
    one accented filename was enough: the read fails, and the gate dies without
    naming the check or the tool (``UnicodeDecodeError`` straight out of the call
    where the decode happens inline, ``AttributeError`` on the ``None`` stdout
    the dead reader thread leaves behind where it does not).

    0x90 is deliberate — it is undecodable under BOTH cp1252 and the UTF-8 locale
    CI runs with, so this regression is observable on the machine that could not
    see the other two.
    """
    result = gate._run(
        "probe",
        [
            sys.executable,
            "-c",
            "import sys; sys.stdout.buffer.write(b'before\\x90after'); sys.stdout.flush()",
        ],
    )

    assert isinstance(result, common.CheckResult)
    assert result.ok is True, f"the child exited 0: {result.detail}"
    # The undecodable byte must not take the surrounding diagnostic with it.
    assert "before" in result.detail
    assert "after" in result.detail


@pytest.mark.skipif(shutil.which("npm") is None, reason="npm is not installed on this machine")
def test_npm_is_launched_through_a_resolved_path():
    """npm specifically, because it is the tool that broke and the only one the
    harness invokes by bare name.

    On Windows ``shutil.which`` returns ``...\\npm.CMD``; on Linux an ordinary
    executable. Either way ``_run`` must be able to launch it — a bare
    ``["npm", ...]`` handed to ``subprocess`` raises on Windows.
    """
    result = gate._run("probe", ["npm", "--version"])
    assert result.ok is True, f"npm resolves on PATH but _run could not launch it: {result.detail}"
    assert result.detail.strip(), "npm --version produced no output"


# ── _run_streamed: the same three contracts, plus live output and pytest's summary ──
#
# pytest is the one command long enough for `_run`'s capture-then-print to hurt: a
# 30-minute suite left the CI log empty until it finished, so a hung test and a slow
# runner looked the same. `_run_streamed` passes each line through as it arrives,
# then reads pytest's banners back so a failed check prints the short summary rather
# than the whole log a second time.

#: What `pytest -q --durations=3` prints for one failure, in the order pytest prints
#: it: failures, the durations section, the short summary, then the bare tally.
PYTEST_LIKE_OUTPUT = """\
.....F..                                                                 [100%]
=================================== FAILURES ===================================
____________________________________ test_b ____________________________________

    def test_b():
>       assert 1 == 2
E       assert 1 == 2

tests/traen/test_a.py:5: AssertionError
============================= slowest 3 durations ==============================
1.50s call     tests/traen/test_a.py::test_slow
0.20s setup    tests/traen/test_a.py::test_b
0.01s teardown tests/traen/test_a.py::test_b
=========================== short test summary info ============================
FAILED tests/traen/test_a.py::test_b - assert 1 == 2
1 failed, 7 passed in 1.71s
"""


def _printing(tmp_path: Path, output: str, exit_code: int) -> list[str]:
    """A command that prints `output` verbatim and exits with `exit_code`."""
    script = tmp_path / "fake_tool.py"
    script.write_text(f"import sys\nsys.stdout.write({output!r})\nsys.exit({exit_code})\n", encoding="utf-8")
    return [sys.executable, str(script)]


def test_streamed_missing_binary_is_a_failed_check_not_an_exception():
    result = gate._run_streamed("probe", ["traen-no-such-binary-exists", "--version"])

    assert result.ok is False
    assert result.name == "probe"
    assert "traen-no-such-binary-exists" in result.detail


def test_streamed_output_reaches_the_console_while_the_command_still_runs(tmp_path, capsys):
    """The point of the function: a line is on the console BEFORE the child exits.

    The child prints one line and then blocks until the test releases it, which
    the test does only after seeing that line on the console. Buffered until
    exit (a missing PYTHONUNBUFFERED is enough), the line never shows while the
    child waits, the release never comes early, and the first assertion fails.
    """
    release = tmp_path / "release"
    child = (
        "import pathlib, time\n"
        "print('first line, printed before the wait')\n"
        f"release = pathlib.Path({str(release)!r})\n"
        "deadline = time.monotonic() + 20\n"
        "while not release.exists() and time.monotonic() < deadline:\n"
        "    time.sleep(0.02)\n"
        "print('released' if release.exists() else 'timed out waiting')\n"
    )
    box: dict[str, object] = {}
    worker = threading.Thread(
        target=lambda: box.update(result=gate._run_streamed("probe", [sys.executable, "-c", child]))
    )
    worker.start()
    seen = ""
    deadline = time.monotonic() + 20
    while "first line" not in seen and time.monotonic() < deadline:
        seen += capsys.readouterr().out
        time.sleep(0.02)
    seen_while_blocked = seen
    release.touch()
    worker.join(30)
    seen += capsys.readouterr().out

    assert "first line, printed before the wait" in seen_while_blocked
    assert "released" in seen and "timed out" not in seen
    assert box["result"].ok is True


def test_streamed_pytest_failure_reports_the_short_summary_and_the_slowest_tests(tmp_path):
    result = gate._run_streamed("pytest", _printing(tmp_path, PYTEST_LIKE_OUTPUT, 1))

    assert result.ok is False
    # The FAILED line and the tally, and nothing from the traceback above them.
    assert result.detail == "FAILED tests/traen/test_a.py::test_b - assert 1 == 2\n1 failed, 7 passed in 1.71s"
    assert result.report.startswith("**pytest**: 1 failed, 7 passed in 1.71s")
    assert "<details><summary>slowest 3 durations</summary>" in result.report
    assert "1.50s call     tests/traen/test_a.py::test_slow" in result.report


def test_streamed_green_pytest_keeps_the_tally_out_of_the_durations_table(tmp_path):
    """Under -q with nothing failed there is no short summary, and the bare tally
    line lands straight after the durations section — it belongs in the headline."""
    green = (
        "........                                                                 [100%]\n"
        "============================= slowest 3 durations ==============================\n"
        "1.50s call     tests/traen/test_a.py::test_slow\n"
        "8 passed, 1 deselected in 1.71s\n"
    )
    result = gate._run_streamed("pytest", _printing(tmp_path, green, 0))

    assert result.ok is True
    assert result.report.startswith("**pytest**: 8 passed, 1 deselected in 1.71s")
    table = result.report.split("<details>", 1)[1]
    assert "1.50s call" in table
    assert "8 passed" not in table


def test_streamed_without_a_summary_falls_back_to_the_last_lines(tmp_path):
    """A run that dies before pytest's summary (a crash, a killed collection)
    still hands the failed check the end of its output, which is where the cause is."""
    output = "".join(f"line {n}\n" for n in range(1, 101))
    result = gate._run_streamed("probe", _printing(tmp_path, output, 3), tail=10)

    assert result.ok is False
    assert result.detail.splitlines() == [f"line {n}" for n in range(91, 101)]
    assert result.report == "**probe**: no tally line; exited 3"


def test_streamed_undecodable_output_is_reported_not_raised():
    """0x90 is undecodable under both cp1252 and UTF-8 — see the `_run` twin above."""
    result = gate._run_streamed(
        "probe",
        [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'before\\x90after\\n'); sys.stdout.flush()"],
    )

    assert result.ok is True, f"the child exited 0: {result.detail}"
    assert "before" in result.detail
    assert "after" in result.detail


def test_streamed_line_a_console_cannot_encode_is_echoed_as_ascii(monkeypatch):
    """A cp1252 console meeting an arrow must lose the arrow, not the run."""
    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict", write_through=True)
    monkeypatch.setattr(sys, "stdout", console)
    # UTF-8 bytes written directly, as the tools do — the child's own locale is not under test.
    child = "import sys; sys.stdout.buffer.write('arrow \\u2192 here\\n'.encode('utf-8'))"

    result = gate._run_streamed("probe", [sys.executable, "-c", child])

    monkeypatch.undo()
    assert result.ok is True
    assert b"arrow ? here" in console.buffer.getvalue()
    assert "arrow → here" in result.detail  # the check's own record keeps the real text


def test_streamed_reads_a_real_pytest_run(tmp_path):
    """The banners and tally above are copied from pytest; this pins them to pytest
    itself, so a format change upstream fails here instead of blanking the summary."""
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "test_inner_probe.py").write_text(
        "import time\n\n"
        "def test_slow():\n    time.sleep(0.05)\n\n"
        "def test_passes():\n    pass\n\n"
        "def test_fails():\n    assert 1 == 2\n",
        encoding="utf-8",
    )
    command = [sys.executable, "-m", "pytest", str(tmp_path / "test_inner_probe.py"), "-q"]
    command += ["--durations=5", "-p", "no:cacheprovider", "-c", str(tmp_path / "pytest.ini")]

    result = gate._run_streamed("pytest", command)

    assert result.ok is False
    detail = result.detail.splitlines()
    # pytest prints the path relative to the working directory and trims the line
    # to the terminal width, so only the node id's tail is stable.
    assert detail[0].startswith("FAILED ") and "test_inner_probe.py::test_fails" in detail[0]
    assert detail[-1].startswith("1 failed, 2 passed in ")
    assert result.report.startswith("**pytest**: 1 failed, 2 passed in ")
    assert "<details><summary>slowest 5 durations</summary>" in result.report
    assert "test_inner_probe.py::test_slow" in result.report


# ── _publish_summary: the verdict on the CI run page, and nowhere else ──


def _results() -> list:
    pytest_detail = "FAILED tests/x.py::test_y\n1 failed, 9 passed in 2.00s"
    return [
        common.CheckResult("ruff", True, "All checks passed!"),
        common.CheckResult("pytest", False, pytest_detail, report="**pytest**: 1 failed"),
        common.CheckResult("gate-filter-polarity", False, "\n".join(f"problem {n}" for n in range(250))),
    ]


def test_summary_is_appended_to_the_step_summary_and_written_to_the_report(monkeypatch, tmp_path):
    step_summary = tmp_path / "step_summary.md"
    step_summary.write_text("an earlier step's summary\n", encoding="utf-8")
    report = tmp_path / "harness-report.md"
    report.write_text("a stale report from a previous run\n", encoding="utf-8")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(step_summary))
    monkeypatch.setenv("HARNESS_REPORT", str(report))

    gate._publish_summary(_results(), " — fast")

    written = report.read_text(encoding="utf-8")
    assert step_summary.read_text(encoding="utf-8") == "an earlier step's summary\n" + written
    assert "stale" not in written
    assert written.startswith("## traen repo harness — fast")
    assert "**FAIL** — 2 of 3 check(s) failed: `pytest`, `gate-filter-polarity`" in written
    assert "FAILED tests/x.py::test_y" in written
    assert "**pytest**: 1 failed" in written
    # A failed check's detail is capped, and says what it dropped.
    assert "problem 199" in written and "problem 200" not in written
    assert "50 more line(s) in the job log" in written
    assert "All checks passed!" not in written  # a green check's detail is not the verdict


def test_summary_lists_every_checks_seconds_slowest_first(monkeypatch, tmp_path):
    report = tmp_path / "harness-report.md"
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setenv("HARNESS_REPORT", str(report))
    results = [
        common.CheckResult("ruff", True, "", seconds=0.2),
        common.CheckResult("pytest", False, "1 failed", seconds=1250.04),
        common.CheckResult("product-map", True, "", seconds=0.7),
    ]

    gate._publish_summary(results, "")

    written = report.read_text(encoding="utf-8")
    assert "<summary>seconds per check, slowest first (1250.9s in all)</summary>" in written
    rows = [line for line in written.splitlines() if line.startswith("| `")]
    assert rows == ["| `pytest` | 1250.0 | FAIL |", "| `product-map` | 0.7 | pass |", "| `ruff` | 0.2 | pass |"]


def test_summary_of_a_green_run_says_so(monkeypatch, tmp_path):
    report = tmp_path / "harness-report.md"
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setenv("HARNESS_REPORT", str(report))

    gate._publish_summary([common.CheckResult("ruff", True, "")], "")

    assert "**OK** — all 1 checks passed." in report.read_text(encoding="utf-8")


def test_summary_writes_nothing_outside_ci(monkeypatch, tmp_path):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("HARNESS_REPORT", raising=False)
    monkeypatch.chdir(tmp_path)

    gate._publish_summary(_results(), "")

    assert list(tmp_path.iterdir()) == []


def test_summary_that_cannot_be_written_is_reported_not_raised(monkeypatch, tmp_path, capsys):
    """The exit code is the verdict; an unwritable summary must not change it."""
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setenv("HARNESS_REPORT", str(tmp_path))  # a directory: open() raises OSError

    gate._publish_summary(_results(), "")

    assert "could not write the summary" in capsys.readouterr().out
