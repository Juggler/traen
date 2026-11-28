"""The model-job queues' shared stop (``traen.job_queue.interrupt``): through the cancel scope when
the work has one, else the task itself, and never a task that is already done.

The claim, hand-back and orphan reads are held by each queue's own tests
(``tests/traen/app/test_swim_parse_jobs.py``, ``tests/traen/test_shoe_pick_job.py``).
"""

from __future__ import annotations

from traen.job_queue import interrupt


class _Cancellable:
    def __init__(self, *, done: bool = False) -> None:
        self.cancelled = False
        self._done = done

    def cancel(self) -> None:
        self.cancelled = True

    def done(self) -> bool:
        return self._done


def test_a_scope_is_cancelled_and_its_task_left_to_return():
    task, scope = _Cancellable(), _Cancellable()
    interrupt(task, scope)
    assert scope.cancelled and not task.cancelled


def test_a_task_with_no_scope_yet_is_cancelled_outright():
    task = _Cancellable()
    interrupt(task, None)
    assert task.cancelled


def test_a_finished_task_or_none_is_left_alone():
    done = _Cancellable(done=True)
    interrupt(done, None)
    interrupt(None, None)
    assert not done.cancelled
