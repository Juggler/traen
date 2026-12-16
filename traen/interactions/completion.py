"""The dashboard's completion tick: the manual activity, and the strength form's words in the record.

``PUT /api/sessions/{session_id}/completion`` parses the request, calls :func:`complete_session`
(or ``remove_completion`` for an un-tick) inside the athlete's scope and shapes the answer; a
``ManualLogError`` is its 409, or its 404 when it is a ``NoPlanSession`` and its 503 when it is a
``SessionMoved``. Tenancy is implicit: call inside ``use_athlete``.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from traen.interactions.input_log import APP
from traen.interactions.session_report_write import put_session_report
from traen.schemas.session_report import SessionReportPatch
from traen.schemas.strength import StrengthCompletionLog
from traen.sync.manual import ManualLogResult, materialize_completion


def complete_session(s: Session, session_id: str, *, strength: StrengthCompletionLog | None) -> ManualLogResult:
    """Mark a plan session done: a real manual activity row shaped like the planned session
    (``materialize_completion``, which raises ``ManualLogError`` for a session it cannot take).

    A strength capture's rpe, feel and notes land in the post-session record too: every word the
    form sent, its nulls included (a null clears), except on the save that brought a detached
    report back (``report_reattached``), where only a value wins."""
    result = materialize_completion(
        s,
        session_id,
        strength=strength,
    )
    # The strength tail collects the SAME three subjective fields as
    # the post-session record, so they must land in the record too —
    # otherwise an athlete fills every visible field on a strength
    # session and the record holds none of them, which is exactly
    # the "one durable record" claim failing quietly.
    if strength is not None:
        # Every key the form sent, its nulls included: a field the athlete
        # cleared arrives as an explicit null. Dropping the nulls made
        # `materialize_completion` clear the manual activity while the
        # record kept the old value, and dose and execution went on
        # using data the UI showed as cleared. Except on the save that
        # brought a report back, where only a value wins: its null is
        # most likely a blank from a form that never showed the report
        # (a tab from before the form left blanks out). Should it be a
        # field emptied on a form kept open across the un-tick, the word
        # stays until cleared again, the side of that choice to be on.
        sent = strength.model_fields_set
        put_session_report(
            s, result.activity_key,
            SessionReportPatch(**{
                field: value
                for field, word, value in (
                    ("session_rpe", "rpe", strength.rpe),
                    ("feel", "feel", strength.feel),
                    ("notes", "notes", strength.notes),
                )
                if word in sent and (value is not None or not result.report_reattached)
            }),
            source=APP,
        )
    return result
