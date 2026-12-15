"""The Scaleway Job guard must catch what it claims (m002, TEST-002).

``job-schedule-lockstep`` holds infra/scaleway/jobs.tf's slot table to cron/run.sh — a case
for every Job's slot, a timeout above that slot's whole worst case and under the platform's
maximum, the slot inside its cron cadence — to no retries, and to the jobs watch's graces
(scripts/ci/jobs_watch.py);
``terraform-valid`` refuses to pass by not running in CI. Green on the shipped tree, red on
each planted drift; the check takes file parameters for exactly this — a test never edits a
shipped file.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from scripts.harness import ci_infra

ROOT = Path(__file__).resolve().parents[3]

JOBS_TF = ROOT / "infra" / "scaleway" / "jobs.tf"
RUN_SH = ROOT / "cron" / "run.sh"
JOBS_WATCH = ROOT / "scripts" / "ci" / "jobs_watch.py"

SYNC_ROW = (
    '"mirror-sync"  = { slot = "sync", schedule = "20 * * * *", timezone = "UTC", timeout = "7h30m", retries = 0 }'
)
DOCTOR = "timeout -k 30 300 traen doctor --all"


def _planted(tmp_path: Path, source: Path, old: str, new: str) -> Path:
    text = source.read_text(encoding="utf-8")
    assert old in text, f"fixture drifted: {old!r} not in {source.name}"
    planted = tmp_path / source.name
    planted.write_text(text.replace(old, new, 1), encoding="utf-8")
    return planted


def _code(run_sh: Path) -> str:
    lines = run_sh.read_text(encoding="utf-8").splitlines()
    return "\n".join(line for line in lines if not line.lstrip().startswith("#"))


# ── the slot table ───────────────────────────────────────────────────────────


def test_the_shipped_slot_table_holds():
    result = ci_infra.check_job_schedule_lockstep()
    assert result.ok, result.detail
    assert "2 Scaleway Job(s)" in result.detail


def test_the_slot_table_reads_every_row():
    """Since 2026-10-28 the routine Jobs are gone: the mirror sync, hourly since 12-15 (D286), and since
    12-05 the evening push (D216)."""
    rows, problems = ci_infra._scaleway_jobs(JOBS_TF)
    assert rows == [{
        "name": "mirror-sync", "slot": "sync", "schedule": "20 * * * *", "timezone": "UTC",
        "timeout": "7h30m", "retries": "0",
    }, {
        "name": "evening-push", "slot": "evening", "schedule": "0 20 * * *", "timezone": "Europe/Copenhagen",
        "timeout": "10m", "retries": "0",
    }]
    assert problems == []


def test_a_row_in_another_key_order_or_layout_is_read_and_held(tmp_path):
    """A row in any order Terraform allows, or over several lines, was skipped without a word, so
    its 30 h timeout and its retries passed (round 2's survey, K-4)."""
    second = (
        '\n    "mirror-sync-2" = {\n      slot     = "sync"\n      schedule = "0 * * * *"\n'
        '      timezone = "UTC"\n      retries  = 3\n      timeout  = "30h"\n    }'
    )
    planted = _planted(tmp_path, JOBS_TF, SYNC_ROW, SYNC_ROW + second)
    rows, problems = ci_infra._scaleway_jobs(planted)
    assert [row["name"] for row in rows] == ["mirror-sync", "mirror-sync-2", "evening-push"] and problems == []
    result = ci_infra.check_job_schedule_lockstep(jobs_tf=planted)
    assert not result.ok
    assert "mirror-sync-2 retries 3 time(s)" in result.detail
    assert "gives mirror-sync-2 30h" in result.detail and "maximum" in result.detail


def test_a_row_the_check_cannot_read_fails(tmp_path):
    planted = _planted(tmp_path, JOBS_TF, 'timeout = "7h30m"', "timeout = local.sync_timeout")
    result = ci_infra.check_job_schedule_lockstep(jobs_tf=planted)
    assert not result.ok
    assert "the row mirror-sync sets timeout to `local.sync_timeout`, not a literal" in result.detail


def test_a_slot_table_the_check_cannot_read_fails_rather_than_passing_empty(tmp_path):
    planted = _planted(tmp_path, JOBS_TF, "scheduled_jobs = {", "jobs = {")
    result = ci_infra.check_job_schedule_lockstep(jobs_tf=planted)
    assert not result.ok
    assert "no `scheduled_jobs` slot table" in result.detail


def test_a_slot_run_sh_does_not_know_fails(tmp_path):
    # The daily's slot, which run.sh no longer has.
    planted = _planted(tmp_path, JOBS_TF, SYNC_ROW, SYNC_ROW.replace('slot = "sync"', 'slot = "daily"'))
    result = ci_infra.check_job_schedule_lockstep(jobs_tf=planted)
    assert not result.ok
    assert "slot 'daily', which cron/run.sh has no case for" in result.detail


def test_a_retry_on_the_sync_slot_fails(tmp_path):
    """A retry repeats a doctor CRITICAL — a fresh Garmin pull — in full."""
    planted = _planted(tmp_path, JOBS_TF, SYNC_ROW, SYNC_ROW.replace("retries = 0", "retries = 1"))
    result = ci_infra.check_job_schedule_lockstep(jobs_tf=planted)
    assert not result.ok
    assert "mirror-sync retries 1 time(s)" in result.detail


# ── the jobs watch ───────────────────────────────────────────────────────────

GRACES = (
    'GRACES = {\n    "mirror-sync": dt.timedelta(hours=1, minutes=45),\n    "evening-push": dt.timedelta(hours=3),\n}'
)
SYNC_GRACE = "hours=1, minutes=45"


def test_the_watch_names_every_job_of_the_slot_table():
    assert GRACES in JOBS_WATCH.read_text(encoding="utf-8"), "fixture drifted: the GRACES table moved"
    assert ci_infra._jobs_watch_problems(ci_infra._scaleway_jobs(JOBS_TF)[0], JOBS_WATCH) == []


def test_a_job_the_watch_does_not_name_fails(tmp_path):
    """Added to jobs.tf alone, a Job would stop starting and nothing outside Scaleway would say so."""
    planted = _planted(tmp_path, JOBS_WATCH, GRACES, GRACES.replace('    "evening-push": dt.timedelta(hours=3),\n', ""))
    result = ci_infra.check_job_schedule_lockstep(watch=planted)
    assert not result.ok
    assert "evening-push is not in jobs_watch.py's GRACES" in result.detail


def test_a_job_the_watch_names_that_jobs_tf_does_not_hold_fails(tmp_path):
    """Removed from jobs.tf alone, the watch would open its issue on every run."""
    extra = '\n    "routine-daily": dt.timedelta(hours=3),\n}'
    planted = _planted(tmp_path, JOBS_WATCH, GRACES, GRACES.replace("\n}", extra))
    result = ci_infra.check_job_schedule_lockstep(watch=planted)
    assert not result.ok
    assert "jobs_watch.py's GRACES watches routine-daily, which jobs.tf's slot table does not hold" in result.detail


def test_a_grace_at_its_limit_fails(tmp_path):
    """2 h of grace on the hourly sync: past the fire Scaleway's 1.5 h lateness can hide, the next one
    would go missing unseen too (D286)."""
    planted = _planted(tmp_path, JOBS_WATCH, GRACES, GRACES.replace(SYNC_GRACE, "hours=2"))
    result = ci_infra.check_job_schedule_lockstep(watch=planted)
    assert not result.ok
    assert ("gives mirror-sync a grace of 2:00:00, not under its 2:00:00 limit (1:00:00 cadence, past its "
            "1:30:00 floor)") in result.detail


def test_a_grace_as_long_as_a_daily_cadence_fails(tmp_path):
    """A Job that fires less often than a run can start late has its cadence for a limit: 24 h of grace
    on the daily push would let a whole missed evening pass unseen."""
    planted = _planted(tmp_path, JOBS_WATCH, GRACES, GRACES.replace("hours=3", "hours=24"))
    result = ci_infra.check_job_schedule_lockstep(watch=planted)
    assert not result.ok
    assert "gives evening-push a grace of 1 day, 0:00:00, not under its 1 day, 0:00:00 limit" in result.detail


def test_a_grace_under_the_start_lag_and_daylight_saving_fails(tmp_path):
    """2 h for the Copenhagen-clock push: its 25 h autumn gap and a 1.5 h late start would alarm."""
    planted = _planted(tmp_path, JOBS_WATCH, GRACES, GRACES.replace("hours=3", "hours=2"))
    result = ci_infra.check_job_schedule_lockstep(watch=planted)
    assert not result.ok
    assert ("gives evening-push a grace of 2:00:00, under its 2:30:00 floor (START_LAG, plus 1:00:00 of "
            "daylight saving in Europe/Copenhagen)") in result.detail
    assert "mirror-sync a grace" not in result.detail


def test_a_job_moved_onto_a_daylight_saving_clock_needs_the_larger_grace(tmp_path):
    """The UTC sync's 1 h 45 m is enough on UTC, not on a clock that shifts by an hour."""
    planted = _planted(tmp_path, JOBS_TF, SYNC_ROW, SYNC_ROW.replace('"UTC"', '"Europe/Copenhagen"'))
    result = ci_infra.check_job_schedule_lockstep(jobs_tf=planted)
    assert "gives mirror-sync a grace of 1:45:00, under its 2:30:00 floor" in result.detail


def test_a_grace_under_the_start_lag_fails_on_utc_too(tmp_path):
    planted = _planted(tmp_path, JOBS_WATCH, GRACES, GRACES.replace(SYNC_GRACE, "hours=1"))
    result = ci_infra.check_job_schedule_lockstep(watch=planted)
    assert not result.ok
    assert "gives mirror-sync a grace of 1:00:00, under its 1:30:00 floor (START_LAG, plus 0:00:00" in result.detail


def test_a_cron_the_watch_cannot_read_fails(tmp_path):
    """A weekday-only sync: the watch reads only daily lines, and would turn red on every run."""
    planted = _planted(tmp_path, JOBS_TF, SYNC_ROW, SYNC_ROW.replace('"20 * * * *"', '"20 * * * 1-5"'))
    result = ci_infra.check_job_schedule_lockstep(jobs_tf=planted)
    assert not result.ok
    assert "cannot judge mirror-sync: cannot read the cadence of the cron '20 * * * 1-5'" in result.detail


def test_a_missing_watch_fails(tmp_path):
    result = ci_infra.check_job_schedule_lockstep(watch=tmp_path / "jobs_watch.py")
    assert not result.ok
    assert "jobs_watch.py is missing: nothing outside Scaleway sees a Job that stops starting" in result.detail


# ── the Job timeout and the cadence ──────────────────────────────────────────


def test_the_sync_slot_worst_case_counts_every_timeout_and_its_grace():
    code = _code(RUN_SH)
    # the pull 900 + 60, the doctor 300 + 30
    assert ci_infra._run_sh_slot_worst_case_s(code, "sync") == 1_290
    assert ci_infra._run_sh_slot_worst_case_s(code, "nonesuch") is None


def test_go_durations_parse():
    assert ci_infra._go_duration_s("11h30m") == 41_400
    assert ci_infra._go_duration_s("7h30m") == 27_000
    assert ci_infra._go_duration_s("90s") == 90


def test_a_job_that_cannot_hold_its_whole_slot_fails(tmp_path):
    # 20 minutes hold the pull alone (960 s) but not the doctor after it (1,290 s).
    planted = _planted(tmp_path, JOBS_TF, SYNC_ROW, SYNC_ROW.replace('"7h30m"', '"20m"'))
    result = ci_infra.check_job_schedule_lockstep(jobs_tf=planted)
    assert not result.ok
    assert "gives mirror-sync 20m (1200 s), not above its cron/run.sh slot's worst case (1290 s" in result.detail


def test_a_job_over_the_platform_ceiling_fails(tmp_path):
    planted = _planted(tmp_path, JOBS_TF, SYNC_ROW, SYNC_ROW.replace('"7h30m"', '"25h"'))
    result = ci_infra.check_job_schedule_lockstep(jobs_tf=planted)
    assert not result.ok
    assert "over the Job platform's 86400 s maximum" in result.detail


def test_a_slot_that_can_outrun_its_cadence_fails(tmp_path):
    """A slot still running at its next fire meets that fire — and a skipped fire is a
    skipped Garmin sync."""
    planted = _planted(tmp_path, RUN_SH, DOCTOR, "timeout -k 30 3000 traen doctor --all")
    result = ci_infra.check_job_schedule_lockstep(run_sh=planted)
    assert not result.ok
    assert "sync slot can run 3990 s" in result.detail  # 960 + 3030
    assert "not inside mirror-sync's 3600 s cadence" in result.detail

    # ...and the same slot fired more often than it can run is refused too.
    planted = _planted(tmp_path, JOBS_TF, SYNC_ROW, SYNC_ROW.replace('"20 * * * *"', '"20,40 * * * *"'))
    result = ci_infra.check_job_schedule_lockstep(jobs_tf=planted)
    assert not result.ok
    assert "not inside mirror-sync's 1200 s cadence" in result.detail


def test_a_slot_that_loops_fails_rather_than_being_undercounted(tmp_path):
    """A loop's timeouts fire once per item: the sum cannot bound them, so it refuses."""
    planted = _planted(tmp_path, RUN_SH, DOCTOR, f"for subject in $due; do\n      {DOCTOR}\n    done")
    result = ci_infra.check_job_schedule_lockstep(run_sh=planted)
    assert not result.ok
    assert "mirror-sync: cron/run.sh's `sync` case loops" in result.detail


# ── terraform-valid ──────────────────────────────────────────────────────────


def test_terraform_valid_skips_locally_without_terraform(monkeypatch):
    monkeypatch.setattr(ci_infra.shutil, "which", lambda name: None)
    monkeypatch.delenv("CI", raising=False)
    result = ci_infra.check_terraform_valid()
    assert result.ok
    assert "skipped locally" in result.detail


def test_terraform_valid_fails_in_ci_without_terraform(monkeypatch):
    monkeypatch.setattr(ci_infra.shutil, "which", lambda name: None)
    monkeypatch.setenv("CI", "true")
    result = ci_infra.check_terraform_valid()
    assert not result.ok
    assert "passes by not running" in result.detail


@pytest.mark.skipif(os.name == "nt", reason="the stand-in terraform is a shell script")
def test_terraform_output_the_codec_cannot_read_is_reported_not_raised(tmp_path, monkeypatch):
    """The check decoded terraform's output with the locale's codec, strictly, so one byte it could
    not map raised out of the check (round 2's survey, K-20)."""
    terraform = tmp_path / "terraform"
    terraform.write_text("#!/bin/sh\nprintf 'bad \\377 byte\\n' >&2\nexit 1\n", encoding="utf-8")
    terraform.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    result = ci_infra.check_terraform_valid()
    assert not result.ok
    assert "`terraform fmt -check -recursive -no-color` failed" in result.detail and "bad \ufffd byte" in result.detail


def test_the_evening_push_fires_at_8_pm_in_copenhagen_in_winter_and_summer():
    """D216: the row is on Copenhagen's wall clock, so the fire moves in UTC with daylight saving."""
    import datetime as dt

    [row] = [row for row in ci_infra._scaleway_jobs(JOBS_TF)[0] if row["name"] == "evening-push"]
    winter = ci_infra._cron_utc_minutes(row["schedule"], row["timezone"], dt.date(2027, 1, 15))
    summer = ci_infra._cron_utc_minutes(row["schedule"], row["timezone"], dt.date(2027, 7, 15))
    assert (winter, summer) == ({19 * 60}, {18 * 60})
