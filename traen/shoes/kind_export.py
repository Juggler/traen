"""The athlete's kind corrections as test data for the shoe-pick eval (WP46 PR 3, part 2).

A correction is a planned run whose kind the athlete set (``SessionShoe.kind_source`` ``athlete``) for the
session's present content: only a correction still standing is exported, since a changed session is read again
and its correction no longer holds (``traen.shoes.pick_job.set_session_kind``). Each becomes one case in the
form the eval reads real sessions in (``scripts/eval/shoe_pick.py``, ``EvalCase`` and ``--corpus``): the session
as the job validated it before sending it to the model (``pick_job.planned_session``), the athlete's kind as the
expected kind, and the model's kind from the job row for that content as the tag ``model_kind:<kind>``
(``model_kind:none`` where the model named none: a test, or a run it never read). ``slice`` is ``correction``;
``name`` is an opaque digest of the session and its content, so no athlete text is in it. The language is not
known, so it is the eval's default.

**Read-only.** It reads :data:`TABLES_READ` only, none of them a secret table, so it runs on the read-only role
(``scripts/prod/traen_prod.py`` without ``--write``), and it writes nothing to the database. The file is written
by the command (``traen shoes kind-corrections``) to a path OUTSIDE the repository, which it refuses otherwise:
the cases are athlete text, which never enters git. **The file is never copied into the repository's corpus**
(``tests/traen/shoe_pick/corpus/`` is made-up cases only): the eval reads it from outside, through
``--corpus``. **A case carries the planned session and the two kinds, nothing more**: no shoe name or id, no
distance, nothing of the athlete's identity, and no note, comment or report beyond the planned session itself
(``tests/traen/test_shoe_kind_export.py`` pins it).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.coach_models import PlanSession
from traen.db.shoe_models import SessionShoe, ShoePickJob
from traen.shoes.pick_job import FROM_ATHLETE, planned_session
from traen.shoes.rules import RuleRow
from traen.shoes.store import session_content_hash

#: The tables the export reads: the picks, the job rows and the planned sessions.
TABLES_READ = ("session_shoes", "shoe_pick_jobs", "plan_sessions")

#: What the command answers a path inside the repository with.
INSIDE_REPO = "error: write the corrections outside the repository: they hold athlete text"

#: The repository the package sits in.
REPO = Path(__file__).resolve().parents[2]

_KINDS = frozenset(row.value for row in RuleRow if row is not RuleRow.ONLY_SHOE)


class KindCorrectionCase(BaseModel):
    """One corrected run, in the fields of the eval's ``EvalCase``, so the eval reads the file as it is."""

    model_config = ConfigDict(extra="forbid")

    name: str
    #: The athlete's kind.
    expected: str
    #: ``correction`` and ``model_kind:<kind>`` (``model_kind:none`` where the model named none).
    tags: list[str]
    #: The session as the job validated it before sending it to the model (``PlannedSession``).
    session: dict
    slice: str = "correction"


def kind_corrections(db: Session) -> list[KindCorrectionCase]:
    """Every standing correction of the athlete's, oldest first (the module docstring). Reads only."""
    rows = db.execute(
        select(SessionShoe, PlanSession).join(PlanSession, PlanSession.id == SessionShoe.session_id)
        .where(SessionShoe.kind_source == FROM_ATHLETE).order_by(SessionShoe.chosen_at, SessionShoe.session_id)
    ).all()
    cases: list[KindCorrectionCase] = []
    for pick, session in rows:
        content_hash = session_content_hash(session)
        if pick.content_hash != content_hash or pick.rule_row not in _KINDS:
            continue  # the session changed since: read again, no longer a correction
        planned = planned_session(session)
        if planned is None:
            continue
        model = db.execute(select(ShoePickJob.rule_row).where(
            ShoePickJob.session_id == session.id, ShoePickJob.content_hash == content_hash)).scalar_one_or_none()
        digest = hashlib.sha256(f"{session.id}:{content_hash}".encode()).hexdigest()[:12]
        cases.append(KindCorrectionCase(
            name=f"correction-{digest}", expected=pick.rule_row,
            tags=["correction", f"model_kind:{model if model in _KINDS else 'none'}"],
            session=planned.model_dump(mode="json"),
        ))
    return cases


def inside_repository(path: Path) -> bool:
    """Whether ``path``, resolved, lies in the repository."""
    return path.resolve().is_relative_to(REPO)


def render(cases: list[KindCorrectionCase]) -> str:
    """The file: a JSON list with one case per line."""
    if not cases:
        return "[]\n"
    return "[\n" + ",\n".join(case.model_dump_json() for case in cases) + "\n]\n"


def counts(cases: list[KindCorrectionCase]) -> list[str]:
    """What the command prints: counts only, never a session, a title, a kind or the path."""
    with_model = sum(1 for case in cases if case.tags[1] != "model_kind:none")
    return [f"corrections: {len(cases)}", f"with the model's kind: {with_model}",
            f"without the model's kind: {len(cases) - with_model}"]
