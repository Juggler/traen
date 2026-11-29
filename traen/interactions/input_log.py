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
  dashboard's route).

**Why the mark only grows.** :func:`note_input` appends one ``athlete_inputs`` row in the
transaction that stores the input, so the two land or fail together, and :func:`input_mark` counts
the athlete's rows. Nothing updates or deletes one: the app role may only insert and read the table
(``traen.db.readonly_grants.APPEND_ONLY_TABLES``), so an edit, a delete or a supersession of the input
itself leaves the count as it was, and two inputs committing in either order each add one. A count,
not the latest instant: a transaction stamped earlier that commits later would leave a maximum
where it was.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.db.interactions_models import AthleteInput

#: The ``source`` (or a report's ``updated_by``) the dashboard's own routes pass, and no tool can.
APP = "dashboard"


def note_input(s: Session, kind: str, ref: object) -> None:
    """One input the athlete made in the app, in the caller's transaction (the module docstring).
    ``kind`` is one of ``ATHLETE_INPUT_KINDS``; ``ref`` names what it was about by an id, never text."""
    s.add(AthleteInput(kind=kind, ref=str(ref)))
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
