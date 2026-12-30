"""The ``job-claim-writes`` guard must catch what it claims (WORKLOG D267).

Green on a scratch ``traen/`` tree whose queues write a job row only in the
allowed functions; red on a scratch write of a job's ownership anywhere else (an ``update`` of the job
model, an attribute assignment, alone or in a tuple, SQL in a string), on an allowance that names no
write, and on a queue module that is gone. The check takes ``root`` so the served package is never edited
by a test.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.harness import architecture

SWIM = '''
def cancel_active(s, job):
    """A docstring that says UPDATE swim_parse_jobs is prose."""
    s.execute(update(SwimParseJob).where(SwimParseJob.id == job.id).values(status="cancelled"))


def settle_drafts(s):
    s.execute(update(SwimParseJob).values(status="written"))


def beat(s, job_id, attempt):
    return job_queue.hold(s, SwimParseJob, job_id, attempt)
'''

SHOE = '''
def enqueue(db, job):
    db.execute(update(ShoePickJob).values(status="queued", attempts=0))
    job.status, job.attempts = "queued", 0
    job.finished_at = None


def set_session_kind(db):
    db.execute(update(ShoePickJob).values(status="queued"))


def finish(db, job_id, attempt):
    return job_queue.settle(db, ShoePickJob, job_id, attempt, status="done")
'''

OPINION = '''
def _settle(db, opinion_id, token):
    return job_queue.settle(db, SecondOpinion, opinion_id, token, status="done")
'''


def _scratch(tmp_path: Path, *, swim: str = SWIM, shoe: str = SHOE) -> Path:
    root = tmp_path / "traen"
    (root / "interactions").mkdir(parents=True)
    (root / "interactions" / "swim_jobs.py").write_text(swim, encoding="utf-8")
    (root / "shoes").mkdir()
    (root / "shoes" / "pick_job.py").write_text(shoe, encoding="utf-8")
    (root / "opinion").mkdir()
    (root / "opinion" / "runner.py").write_text(OPINION, encoding="utf-8")
    return root


def test_the_allowed_writes_and_the_queues_helpers_pass(tmp_path):
    result = architecture.check_job_claim_writes(root=_scratch(tmp_path))
    assert result.ok, result.detail


@pytest.mark.parametrize(("source", "what"), [
    ("class Registry:\n    def _work(self, s):\n        s.execute(sa.update(ShoePickJob).values(status='done'))\n",
     "traen/shoes/pick_job.py:Registry._work writes update(ShoePickJob)"),
    ("def _land(job):\n    job.status = 'done'\n", "traen/shoes/pick_job.py:_land writes .status ="),
    ("def _land(job):\n    job.outcome, job.heartbeat_at = 'picked', None\n",
     "traen/shoes/pick_job.py:_land writes .heartbeat_at ="),
    ("def _land(job):\n    job.attempts += 1\n", "traen/shoes/pick_job.py:_land writes .attempts ="),
    ("def _land(s):\n    s.execute(text('UPDATE shoe_pick_jobs SET status = :s'))\n",
     "traen/shoes/pick_job.py:_land writes SQL updating shoe_pick_jobs"),
])
def test_a_write_of_a_jobs_ownership_outside_the_queue_fails_the_build(tmp_path, source, what):
    result = architecture.check_job_claim_writes(root=_scratch(tmp_path, shoe=SHOE + "\n\n" + source))
    assert not result.ok
    assert what in result.detail


def test_an_allowance_that_names_no_write_fails_the_build(tmp_path):
    swim = SWIM.replace('s.execute(update(SwimParseJob).values(status="written"))', "return 0")
    result = architecture.check_job_claim_writes(root=_scratch(tmp_path, swim=swim))
    assert not result.ok
    assert "names traen/interactions/swim_jobs.py:settle_drafts, which writes no job row" in result.detail


def test_a_queue_module_that_is_gone_fails_the_build(tmp_path):
    root = _scratch(tmp_path)
    (root / "shoes" / "pick_job.py").unlink()
    result = architecture.check_job_claim_writes(root=root)
    assert not result.ok
    assert "traen/shoes/pick_job.py is gone" in result.detail
