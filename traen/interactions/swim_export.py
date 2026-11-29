"""The athlete's recorded swim reports as test data for the swim-parse eval.

A recorded report is the athlete's words and the parse they accepted: the report a self-report
holds (``ManualActivityLog.swim_report`` on a ``RawActivity(provider="manual")``), after any
answers they gave a draft. Each becomes one case in the form the eval reads (``scripts/eval/
swim_parse.py``, ``--corpus <dir>``, one ``.json`` file per case): the words, the CSS the report
froze, the planned session's pool, and labels taken from the recorded report, so a candidate
model is scored against what the athlete accepted:

- ``agreement``: the parse's agreement form (``swim_report_gate.to_agreement_form`` of the report
  unfilled, ``swim_fill.unfill_report``): the structure and the numbers the athlete stated. A
  candidate that reads the words otherwise, and does not ask, is a silent error.
- ``total_distance_m``: the metres the recorded parse comes to once the fill of this tree
  completes it, on the planned pool.
- ``swum_seconds_range``: that fill's swum time, within ``SWUM_TOLERANCE``: an inferred pace
  far from the recorded one moves it.

Read on the fill of this tree, not the stored one, so a fill that changed since the report was
written does not count against the candidate. ``name`` is an opaque digest of the raw row, so no
athlete text is in a file name; one case per distinct text and CSS.

**Read-only.** It reads :data:`TABLES_READ` only, none of them a secret or fenced table, so it
runs on the read-only role (``scripts/prod/traen_prod.py`` without ``--write``). The command
(``traen swim recorded-cases``) writes the cases to a directory OUTSIDE the repository and
refuses one inside: they are athlete text, which never enters git. They are never copied into
``tests/traen/swim_parse/corpus/`` (made-up cases only); the eval reads them from outside.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.swim_fill import fill_report, planned_pool_m, unfill_report
from traen.analytics.swim_report_gate import run_gate, to_agreement_form
from traen.db.coach_models import PlanSession
from traen.db.models import RawActivity
from traen.schemas.manual_activity import ManualActivityLog

#: The tables the export reads: the self-reports and their planned sessions.
TABLES_READ = ("raw_activities", "plan_sessions")

#: What the command answers a directory inside the repository with.
INSIDE_REPO = "error: write the cases outside the repository: they hold athlete text"

#: The repository the package sits in.
REPO = Path(__file__).resolve().parents[2]

#: How far a candidate's swum time may sit from the recorded parse's, either way.
SWUM_TOLERANCE = 0.10

#: The pool values the eval reads (``planned_pool_length``), as the plan schema has them.
_POOLS = frozenset({"25m", "50m", "25y", "open_water"})


class RecordedCase(BaseModel):
    """One recorded report, in the fields the eval's case files carry."""

    model_config = ConfigDict(extra="forbid")

    name: str
    note: str
    text: str
    css_seconds_per_100m: float | None
    planned_pool_length: str | None
    expected: dict


class RecordedCases(BaseModel):
    """The cases, and the rows read that gave none."""

    cases: list[RecordedCase]
    unreadable: int = 0
    repeated: int = 0


def _pool_length(db: Session, session_id: str | None) -> str | None:
    if session_id is None:
        return None
    prescription = db.execute(select(PlanSession.prescription).where(PlanSession.id == session_id)).scalar()
    general = (prescription or {}).get("general_info") if isinstance(prescription, dict) else None
    value = general.get("pool_length") if isinstance(general, dict) else None
    return value if value in _POOLS else None


def recorded_cases(db: Session) -> RecordedCases:
    """Every distinct recorded report of the athlete's, oldest first (the module docstring). Reads only."""
    rows = db.execute(
        select(RawActivity).where(RawActivity.provider == "manual").order_by(RawActivity.ingested_at, RawActivity.id)
    ).scalars()
    cases: list[RecordedCase] = []
    seen: set[tuple[str, float | None]] = set()
    unreadable = repeated = 0
    for raw in rows:
        if not isinstance(raw.raw_data, dict) or not raw.raw_data.get("swim_report"):
            continue
        try:
            log = ManualActivityLog.model_validate(raw.raw_data)
        except ValidationError:
            unreadable += 1
            continue
        report = log.swim_report
        key = (report.text.strip(), report.css_seconds_per_100m)
        if key in seen:
            repeated += 1
            continue
        seen.add(key)
        pool = _pool_length(db, log.planned_session_id)
        filled = fill_report(report, planned_pool_m=planned_pool_m(pool))
        swum = run_gate(filled).swum_seconds
        expected: dict = {
            "agreement": to_agreement_form(unfill_report(report)),
            "total_distance_m": sum(s.rounds * s.reps * (s.rep_distance_m or 0.0) for s in filled.sets),
        }
        if swum:
            expected["swum_seconds_range"] = [round(swum * (1 - SWUM_TOLERANCE)), round(swum * (1 + SWUM_TOLERANCE))]
        digest = hashlib.sha256(str(raw.id).encode()).hexdigest()[:12]
        cases.append(RecordedCase(
            name=f"recorded-{digest}", note="a recorded report: the labels are the parse the athlete accepted",
            text=report.text, css_seconds_per_100m=report.css_seconds_per_100m, planned_pool_length=pool,
            expected=expected,
        ))
    return RecordedCases(cases=cases, unreadable=unreadable, repeated=repeated)


def inside_repository(path: Path) -> bool:
    """Whether ``path``, resolved, lies in the repository."""
    return path.resolve().is_relative_to(REPO)


def write(cases: RecordedCases, out: Path) -> None:
    """One ``<name>.json`` per case in ``out``, made if missing."""
    out.mkdir(parents=True, exist_ok=True)
    for case in cases.cases:
        body = case.model_dump(exclude={"name"}, exclude_none=True)
        (out / f"{case.name}.json").write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def counts(cases: RecordedCases) -> list[str]:
    """What the command prints: counts only, never a text, a set or the path."""
    pooled = sum(1 for case in cases.cases if case.planned_pool_length is not None)
    with_css = sum(1 for case in cases.cases if case.css_seconds_per_100m is not None)
    return [
        f"recorded reports: {len(cases.cases)}",
        f"with a CSS: {with_css}",
        f"with a planned pool: {pooled}",
        f"repeated texts skipped: {cases.repeated}",
        f"unreadable rows skipped: {cases.unreadable}",
    ]
