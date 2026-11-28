"""Apply then undo lands exactly where it began, also when a provisional LTHR rests on the recording (WP47).

The flag's fixture (``tests/traen/test_activity_flag_rescore.py``, every key and number invented): four
strap-less steady runs set the provisional LTHR, the hardest of them on the glitch's day. A correction, unlike a
flag, changes the stored stream (its heart rate then carries measured seconds only), so the pool's 20-minute
windows read from that stream move with it. Withholding most of the hardest run takes its window out of the
pool; the undo must score the run against the LTHR it was scored with before, not against the stream with the
hole that the row still holds while the undo resolves its thresholds.
"""

from __future__ import annotations

from sqlalchemy import select

from tests.traen.test_activity_flag_rescore import GLITCH_RUN, _runs, _scored, engine  # noqa: F401
from traen.db.models import ActivityResult, ActivitySplit, ActivityStream, RawActivity
from traen.db.session import session_scope

_VOLATILE = {"id", "created_at", "updated_at", "activity_result_id", "raw_activity_id"}


def _everything(engine_, key: str) -> tuple:
    with session_scope(engine_) as s:
        row = s.execute(
            select(ActivityResult).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(RawActivity.provider_activity_id == key)
        ).scalar_one()
        columns = {c.key: getattr(row, c.key) for c in ActivityResult.__table__.columns if c.key not in _VOLATILE}
        splits = [
            {c.key: getattr(sp, c.key) for c in ActivitySplit.__table__.columns if c.key not in _VOLATILE}
            for sp in s.execute(select(ActivitySplit).where(ActivitySplit.activity_result_id == row.id)
                                .order_by(ActivitySplit.split_order)).scalars()
        ]
        stream = s.execute(
            select(ActivityStream.payload).where(ActivityStream.activity_result_id == row.id)
        ).scalar_one()
    return columns, splits, bytes(stream)


def test_apply_then_undo_is_exact_when_the_provisional_lthr_rests_on_the_recording(engine):  # noqa: F811
    from traen.hr_quality.layer import CorrectionMethod
    from traen.hr_quality.service import CorrectionRequest, WithdrawRequest, apply_correction, withdraw_correction

    _runs(engine)
    start, before = _scored(engine, GLITCH_RUN), _everything(engine, GLITCH_RUN)
    with session_scope(engine) as s:
        outcome = apply_correction(s, CorrectionRequest(
            activity=GLITCH_RUN, start_s=0, end_s=2700, method=CorrectionMethod.NO_READING, made_by="operator",
        ))
    assert _scored(engine, GLITCH_RUN) != start  # scored without the window it set
    with session_scope(engine) as s:
        withdraw_correction(s, WithdrawRequest(correction_id=outcome.correction.id, reason="made-up"))
    assert _scored(engine, GLITCH_RUN) == start
    assert _everything(engine, GLITCH_RUN) == before
