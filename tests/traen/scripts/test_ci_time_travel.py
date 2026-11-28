"""time-travel.yml runs one probe per schedule, and each probe keeps an issue of its own.

The canary is two probes (testing.md, "The time-travel canary"): every day, 7 days
ahead, so each calendar day is probed once a week before it arrives; and every Monday,
45 days ahead. Which probe a run is comes from the schedule that fired it, in the
"Pick the future moment" step, and so does the label of the issue the run keeps. Two
ways that mapping can break with nothing going red:

- a cron edited in ``on.schedule`` but not in the step's ``case``. The step refuses a
  schedule it does not name, so every scheduled run would fail at that step, and its
  issue step gives no verdict. This test runs the step for every schedule the workflow
  declares;
- two probes on one label. scripts/ci/track_issue.sh keeps one open issue per label,
  so a green run of one probe would close the issue the other had opened.

The step runs here the way GitHub runs it: its own ``run:`` text under ``bash -e``,
with the two values its ``env:`` maps in (the test checks they are those two). Dates
come from ``date`` in a child process, never from this process's clock: the canary
moves this process's clock.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "time-travel.yml"

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux") or shutil.which("bash") is None,
    reason="the step is bash and GNU date, as on CI's Linux runner",
)


def _served() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _schedules(doc: dict) -> list[str]:
    triggers = doc.get(True) or doc.get("on")  # PyYAML reads the bare key `on` as True
    return [entry["cron"] for entry in triggers["schedule"]]


def _the_schedule(doc: dict, *, days_of_week: str) -> str:
    """The one cron that fires on ``days_of_week``, every week of every month."""
    matching = [cron for cron in _schedules(doc) if cron.split()[2:] == ["*", "*", days_of_week]]
    assert len(matching) == 1, f"expected one schedule firing on days of week {days_of_week!r}: {matching}"
    return matching[0]


def _steps(doc: dict) -> list[dict]:
    return doc["jobs"]["canary"]["steps"]


def _pick_step(doc: dict) -> dict:
    return next(step for step in _steps(doc) if step.get("id") == "when")


def _issue_step(doc: dict) -> dict:
    return next(step for step in _steps(doc) if "track_issue.sh" in str(step.get("run") or ""))


def _real_now() -> int:
    return int(subprocess.run(["date", "-u", "+%s"], capture_output=True, text=True, check=True).stdout)


def _pick(tmp_path: Path, *, schedule: str = "", days_input: str = ""):
    """Run "Pick the future moment" as a run fired by ``schedule`` (empty: a dispatch).

    Returns the process, the step's outputs and the real-clock bounds of the run.
    """
    output = tmp_path / "github_output"
    output.write_text("", encoding="utf-8")
    env = {**os.environ, "SCHEDULE": schedule, "DAYS_INPUT": days_input, "GITHUB_OUTPUT": str(output)}
    before = _real_now()
    done = subprocess.run(
        ["bash", "-e", "-c", _pick_step(_served())["run"]], env=env, capture_output=True, text=True, check=False
    )
    after = _real_now()
    outputs = dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())
    return done, outputs, (before, after)


def _assert_probes(outputs: dict[str, str], bounds: tuple[int, int], *, days: int) -> None:
    """Both clocks land at 23:15 UTC, ``days`` after the day the step ran."""
    day, clock, zone = outputs["fake"].split(" ")
    assert (clock, zone) == ("23:15", "UTC")
    target = datetime.fromisoformat(f"{day}T23:15:00+00:00")
    ran_at = int(target.timestamp()) - int(outputs["offset"])
    assert bounds[0] <= ran_at <= bounds[1], "the offset does not lead from now to the target"
    assert target.date() == datetime.fromtimestamp(ran_at, UTC).date() + timedelta(days=days)


def test_every_schedule_runs_a_probe_under_a_label_of_its_own(tmp_path):
    labels = {}
    for schedule in _schedules(_served()):
        done, outputs, _ = _pick(tmp_path, schedule=schedule)
        assert done.returncode == 0, f"{schedule!r} picks no probe: {done.stdout}{done.stderr}"
        assert outputs["label"] and outputs["title"], f"{schedule!r} keeps no issue"
        labels[schedule] = outputs["label"]

    assert len(set(labels.values())) == len(labels), f"two probes would share one issue: {labels}"


def test_the_daily_schedule_probes_each_day_a_week_before_it_arrives(tmp_path):
    done, outputs, bounds = _pick(tmp_path, schedule=_the_schedule(_served(), days_of_week="*"))

    assert done.returncode == 0, done.stderr
    _assert_probes(outputs, bounds, days=7)
    assert outputs["label"] == "time-bomb-7d"
    assert outputs["title"] == "Tests that will fail on main within a week"


def test_the_monday_schedule_probes_45_days_ahead_under_the_time_bomb_label(tmp_path):
    done, outputs, bounds = _pick(tmp_path, schedule=_the_schedule(_served(), days_of_week="1"))

    assert done.returncode == 0, done.stderr
    _assert_probes(outputs, bounds, days=45)
    assert outputs["label"] == "time-bomb"
    assert outputs["title"] == "Tests that will fail on main by themselves"


def test_a_dispatch_looks_as_far_ahead_as_asked_and_keeps_no_issue(tmp_path):
    done, outputs, bounds = _pick(tmp_path, days_input="365")

    assert done.returncode == 0, done.stderr
    _assert_probes(outputs, bounds, days=365)
    assert outputs["label"] == outputs["title"] == ""
    assert "github.event_name == 'schedule'" in _issue_step(_served())["if"]


def test_a_dispatch_without_days_looks_45_days_ahead(tmp_path):
    done, outputs, bounds = _pick(tmp_path)

    assert done.returncode == 0, done.stderr
    _assert_probes(outputs, bounds, days=45)


def test_a_schedule_the_step_does_not_name_stops_the_run(tmp_path):
    done, outputs, _ = _pick(tmp_path, schedule="0 4 * * *")

    assert done.returncode != 0
    assert "::error::No probe for the schedule '0 4 * * *'" in done.stdout
    assert outputs == {}


def test_the_step_reads_the_schedule_and_the_input_github_hands_it():
    """The runs above set exactly these two; a step reading anything else is not the one they test."""
    assert _pick_step(_served())["env"] == {
        "SCHEDULE": "${{ github.event.schedule }}",
        "DAYS_INPUT": "${{ inputs.days }}",
    }


def test_the_issue_step_files_under_the_label_and_title_the_probe_picked():
    step = _issue_step(_served())

    assert step["env"]["LABEL"] == "${{ steps.when.outputs.label }}"
    assert step["env"]["TITLE"] == "${{ steps.when.outputs.title }}"
    assert 'scripts/ci/track_issue.sh "$LABEL" "$TITLE" "$state"' in step["run"]


def test_the_canary_runs_on_the_image_that_ships_its_postgres():
    """The start step runs the image's own PostgreSQL 16; ubuntu-latest (26.04 from November
    2026) has none, and the canary died before its suite every run until this was pinned."""
    job = _served()["jobs"]["canary"]
    start = next(step for step in _steps(_served()) if "pg_ctl" in str(step.get("run") or ""))

    assert "/usr/lib/postgresql/16/bin/pg_ctl" in start["run"]
    assert job["runs-on"] == "ubuntu-24.04"


def _issue(tmp_path: Path, *, outcome: str, job_status: str, label: str = "time-bomb-7d"):
    """Run the issue step with track_issue.sh stubbed to record its arguments and body."""
    stub = tmp_path / "scripts" / "ci" / "track_issue.sh"
    stub.parent.mkdir(parents=True)
    calls = tmp_path / "calls"
    stub.write_text(f'printf "%s|%s|%s\\n" "$1" "$2" "$3" >> {calls}\ncat "$4" >> {calls}\n', encoding="utf-8")
    env = {
        **os.environ,
        "OUTCOME": outcome,
        "JOB_STATUS": job_status,
        "FAKE": "2026-11-30 23:15 UTC",
        "LABEL": label,
        "TITLE": "Tests that will fail on main within a week",
        "RUN_URL": "https://example.invalid/run",
        "RUNNER_TEMP": str(tmp_path),
    }
    done = subprocess.run(
        ["bash", "-e", "-c", _issue_step(_served())["run"]],
        env=env, cwd=tmp_path, capture_output=True, text=True, check=False,
    )
    return done, calls.read_text(encoding="utf-8") if calls.exists() else ""


def test_the_issue_step_reads_the_job_status():
    assert _issue_step(_served())["env"]["JOB_STATUS"] == "${{ job.status }}"


def test_a_suite_that_never_ran_after_a_failed_step_files_the_probe_red(tmp_path):
    done, calls = _issue(tmp_path, outcome="skipped", job_status="failure")

    assert done.returncode == 0, done.stderr
    assert calls.startswith("time-bomb-7d|Tests that will fail on main within a week|red\n")
    assert "could not run the suite" in calls
    assert "2026-11-30 23:15 UTC" in calls


def test_a_cancelled_run_gives_no_verdict(tmp_path):
    done, calls = _issue(tmp_path, outcome="cancelled", job_status="cancelled")

    assert done.returncode == 0, done.stderr
    assert calls == ""
    assert "no verdict" in done.stdout


def test_a_failure_before_the_probe_was_picked_files_nothing(tmp_path):
    done, calls = _issue(tmp_path, outcome="skipped", job_status="failure", label="")

    assert done.returncode == 0, done.stderr
    assert calls == ""


def test_a_red_suite_still_files_red_and_a_green_one_green(tmp_path):
    (tmp_path / "pytest.log").write_text("FAILED tests/traen/x.py::test_y - boom\n", encoding="utf-8")
    done, calls = _issue(tmp_path, outcome="failure", job_status="failure")

    assert done.returncode == 0, done.stderr
    assert calls.splitlines()[0].endswith("|red")
    assert "FAILED tests/traen/x.py::test_y" in calls
