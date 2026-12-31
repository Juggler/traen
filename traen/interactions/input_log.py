"""The athlete's input in the app, as the brief and its token count it (review item 2).

**What counts.** Input the athlete makes in the app, and only that: a check-in answer, a session
comment, a session report, an activity ticked done, logged (a swim report) or taken back (an un-tick).
Input the athlete's own Claude records through a tool (``answer_check_in``, ``record_session_report``,
``log_activity``, ``delete_logged_activity``) does not count: that conversation already holds it.

**The markers.** Each writer is told who writes, and the one value only the app passes is
:data:`APP` (``dashboard``): the dashboard's own routes pass it themselves, and a tool passes the
calling surface (``traen.app.surface.write_channel``, ``mcp``), never a word of its own, which
``write-authors`` holds every tool module to. So:

- an answer counts when its ``source`` is :data:`APP` (``store.record_check_in_answer``), and only
  when it changed what was stored;
- a comment always counts: the dashboard's route is the one writer (``store.add_comment``; its rows'
  ``source`` is ``athlete``);
- a session report counts when its writer (``updated_by``, else ``source``) is :data:`APP` and the
  write changed a value or created the record (``session_report_write.put_session_report``);
  ``source`` alone would not do, since it names who entered the record and never changes;
- an activity counts when the manual log's ``source`` (``RawActivity.generated_by``) is :data:`APP`
  (``traen.sync.manual.log_manual_activity``, which the tick and the swim report pass through), and
  when the un-tick removes one (``traen.sync.manual.remove_completion``, whose one caller is the
  dashboard's route), and when a capture (a strength form, a swim report) sent on a session already
  ticked changes its log (``traen.sync.manual._existing_completion``, reached only through
  ``materialize_completion``, whose callers are the dashboard's completion route and its swim-report
  job).

A goal the athlete adds or changes on their Profile is not counted here: it is a revision of a plan item
(``traen.coach.items.goal_edit``), so the brief token's item count moves with it, and the brief's changes name it.

**Why the mark only grows.** :func:`note_input` appends one ``athlete_inputs`` row in the
transaction that stores the input, as that writer's last write (the ``athlete-input-noted`` check
holds each writer to calling it), so the two land or fail together, and :func:`input_mark` counts
the athlete's rows. Nothing updates or deletes one: the app role may only insert and read the table
(``traen.db.readonly_grants.APPEND_ONLY_TABLES``), so an edit, a delete or a supersession of the input
itself leaves the count as it was, and two inputs committing in either order each add one. A count,
not the latest instant: a transaction stamped earlier that commits later would leave a maximum
where it was. The brief's count by kind (:func:`inputs_since`) does read instants, so a row's ``at``
is its insert's moment, as late in its transaction as the writer can put it, and the brief opens its
window before the previous brief began (``traen.coach.items.brief``).

**What a refusal says** when the mark moved (:data:`ATHLETE_WROTE`), once, for both plan writes,
and what it carries: the input itself (:func:`input_news`, as many of the latest inputs as the mark
moved by, one line each, read here from each input's own table by its ``ref``), raised as
:class:`InputMoved` with the marks read under the athlete's item lock, from which the gate signs a
fresh token (``traen.app.tools.plan_gate``). That text goes only to the athlete's own Claude, in the
refusal; nothing logs it.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.db.interactions_models import Answer, AthleteInput, SessionComment
from traen.db.models import ActivityResult, RawActivity
from traen.db.session_report_models import SessionReport
from traen.refusal import Refused
from traen.timezone import athlete_local

#: The ``source`` (or a report's ``updated_by``) the dashboard's own routes pass, and no tool can.
APP = "dashboard"
#: ``STALE_BRIEF``'s words when the input mark moved, before the repair: what changed, and the two
#: tools that read it (an answer or a comment in ``list_interactions``, a tick, a swim log or an
#: un-tick in ``recent_activities``). Said here once, for the session write's gate and the item write.
ATHLETE_WROTE = ("the athlete added input in the app since the brief was built "
                 "(list_interactions and recent_activities read it)")
#: How much earlier than the moment the previous brief began the next brief's count of new input
#: by kind starts (part 1; ``traen.coach.items.brief``). A row's ``at`` is its insert's, and its
#: transaction commits a moment later, so an input written just before that brief read the mark and
#: committed after it is counted. Input from those seconds may be counted twice; over-counting is
#: the side to be on.
INPUT_SLACK = dt.timedelta(seconds=5)
#: The most inputs a refusal's news lists, oldest first, and the length of each line.
NEWS_SHOWN = 10
NEWS_LINE_MAX = 160


def note_input(s: Session, kind: str, ref: object) -> None:
    """One input the athlete made in the app, in the caller's transaction (the module docstring).
    ``kind`` is one of ``ATHLETE_INPUT_KINDS``; ``ref`` names what it was about by an id, never text."""
    s.add(AthleteInput(kind=kind, ref=str(ref), at=func.clock_timestamp()))
    s.flush()


def input_mark(s: Session) -> int:
    """The athlete's input mark: how many inputs they have made in the app. It only grows."""
    return s.execute(select(func.count()).select_from(AthleteInput)).scalar_one()


def inputs_since(s: Session, since: dt.datetime) -> dict[str, int]:
    """Per kind, how many things the athlete gave input on in the app after ``since``: distinct refs,
    so a report saved three times counts once."""
    rows = s.execute(
        select(AthleteInput.kind, func.count(AthleteInput.ref.distinct()))
        .where(AthleteInput.at > since).group_by(AthleteInput.kind)
    ).all()
    return {kind: count for kind, count in rows}


class InputMoved(Refused):
    """A plan write's compare found the item stamp as the token signed it and the input mark moved.

    ``stamp`` and ``inputs`` are the marks as read in that write's transaction, under the athlete's
    item lock; ``news`` is :func:`input_news` of as many inputs as the mark moved by, read there too. The gate turns
    it into the ``STALE_BRIEF`` refusal with a fresh token (``traen.app.tools.plan_gate.input_moved``).
    Its own text is the code alone, never the news, so a log of the exception carries no athlete text."""

    code = "STALE_BRIEF"

    def __init__(self, stamp: int, inputs: int, news: list[str]) -> None:
        super().__init__(self.code)
        self.stamp, self.inputs, self.news = stamp, inputs, news


def input_news(s: Session, count: int) -> list[str]:
    """The athlete's ``count`` latest inputs in the app, oldest first: at most :data:`NEWS_SHOWN`
    lines, then one counting the rest. ``count`` is how far the mark moved past a token's, so the
    news is picked by the count, never by an instant: an input the token's mark missed is listed
    however long its brief took to build after reading the mark, and one it counted is not (an
    input whose transaction committed after a later-stamped one may stand in for it). A line is its
    kind, the id it is about and the athlete's day and time, then for an answer its date and value
    and for a comment its text, cut to :data:`NEWS_LINE_MAX` (``_news_line``). Each is read from its
    own table by its ``ref``, in the caller's transaction and athlete scope; one whose row is gone
    (an un-ticked activity) says its id."""
    rows = s.execute(
        select(AthleteInput.kind, AthleteInput.ref, AthleteInput.at)
        .order_by(AthleteInput.at.desc(), AthleteInput.id.desc()).limit(max(count, 0))
    ).all()[::-1]
    lines = [_cut(_news_line(s, kind, ref, at)) for kind, ref, at in rows[:NEWS_SHOWN]]
    if len(rows) > NEWS_SHOWN:
        lines.append(f"+{len(rows) - NEWS_SHOWN} more")
    return lines


def _flat(text: object) -> str:
    return " ".join(str(text).split())


def _cut(line: str) -> str:
    return line if len(line) <= NEWS_LINE_MAX else line[: NEWS_LINE_MAX - 1] + "…"


def _news_line(s: Session, kind: str, ref: str, at: dt.datetime) -> str:
    when = f"{athlete_local(at):%Y-%m-%d %H:%M}"
    if kind == "answer":
        question_id, _, day = ref.rpartition(":")
        value = s.execute(
            select(Answer.value).where(Answer.question_id == question_id, Answer.answer_date == day)
        ).scalar_one_or_none()
        return f"answer {question_id} at {when}, for {day}: " + (_flat(value) if value is not None else "not stored")
    if kind == "comment":
        row = s.execute(select(SessionComment.session_id, SessionComment.body)
                        .where(SessionComment.id == int(ref))).first() if ref.isdigit() else None
        if row is None:
            return f"comment {ref} at {when}"
        return f"comment on {row.session_id} at {when}: {_flat(row.body)}"
    if kind == "report":
        # Through its activity, so a report detached by an un-tick says its id alone.
        report_id = _uuid(ref)
        raw = s.execute(
            select(RawActivity.id, RawActivity.provider_activity_id).select_from(SessionReport)
            .join(RawActivity, RawActivity.id == SessionReport.raw_activity_id)
            .where(SessionReport.id == report_id)
        ).first() if report_id is not None else None
        if raw is None:
            return f"report {ref} at {when}"
        session_id = s.execute(  # one result per raw (uq_activity_result_raw_activity)
            select(ActivityResult.planned_session_id).where(ActivityResult.raw_activity_id == raw.id)
        ).scalar_one_or_none()
        return f"report on {session_id or 'activity ' + raw.provider_activity_id} at {when}"
    return f"activity {ref} at {when}"


def _uuid(ref: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(ref)
    except ValueError:
        return None
