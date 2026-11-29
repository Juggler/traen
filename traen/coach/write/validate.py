"""What a session write parses and refuses fail-closed before its transaction (the path's rules:
``traen.coach.write``).

One session's YAML dated by its ISO date, a number that is not finite (a derived total included),
an authored effective intensity, and ``STRUCTURE_IN_PROSE`` over the sessions a write lands.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Iterable
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, ValidationError

from traen.coach.derived import WriteAnchors, derive_duration_into
from traen.coach.write.txn import PlanWriteError
from traen.plan.dates import parse_iso_date
from traen.plan.file_io import pydantic_error_message, yaml_load_text
from traen.plan.schema import PlannedSession, WeekFile
from traen.plan.validation import Violation, authored_intensity_message, check_structure_in_prose
from traen.schemas.plan_vocabulary import EFFECTIVE_INTENSITY_FIELD


def _jsonable(value):
    """YAML scalars -> JSON-storable: unquoted YAML dates become ISO strings."""
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def refuse_authored_intensity(raws: Iterable[dict], *, verb: str) -> None:
    """Refuse a submitted session that carries ``general_info.effective_intensity``: it is
    derived at every write from the structure, never authored (session stimulus W1b)."""
    for raw in raws:
        prescription = raw.get("prescription") if isinstance(raw, dict) else None
        general = prescription.get("general_info") if isinstance(prescription, dict) else None
        if isinstance(general, dict) and EFFECTIVE_INTENSITY_FIELD in general:
            raise PlanWriteError(
                f"{verb} refused: {authored_intensity_message(raw.get('id'), raw.get('title'))} "
                "Nothing was written."
            )


def _violation_line(violation: Violation) -> str:
    return f"[{violation.code}] {violation.location}: {violation.message}"


def refuse_structure_in_prose(by_week: dict[str, list[PlannedSession]]) -> None:
    """``STRUCTURE_IN_PROSE`` over the sessions a write lands, by ISO week: an error refuses the
    write, nothing written. What ``put_sessions`` runs on its items and a restore on what it
    restores; no other session, and no season row, is read."""
    blocking = [
        v for v in check_structure_in_prose(
            [WeekFile(iso_week=week, sessions=models) for week, models in sorted(by_week.items())]
        ) if v.severity == "error"
    ]
    if blocking:
        lines = "\n".join(f"  {_violation_line(v)}" for v in blocking)
        raise PlanWriteError(f"validation blocked the write (fail-closed):\n{lines}", code=blocking[0].code)


class DatedSession(BaseModel):
    """One session as submitted with its ISO date, parsed: the model, the raw mapping it
    was parsed from (what is stored), and the date. ``model.day`` and ``raw["day"]`` hold
    the ISO date until a write places the session in storage
    (``traen.plan.dates.storage_pair``)."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    model: PlannedSession
    raw: dict
    date: dt.date


def _is_finite(value: object) -> bool:
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(_is_finite(item) for item in value.values())
    return not isinstance(value, list | tuple) or all(_is_finite(item) for item in value)


def _not_finite(where: str) -> PlanWriteError:
    return PlanWriteError(
        f"{where}: every number, and every total derived from them, must be finite (no nan, no infinity). "
        "Nothing was written."
    )


def refuse_not_finite(model: PlannedSession, *, where: str) -> None:
    """A session holding a number that is not finite is refused once it is validated: the schema
    reads ``nan``, ``inf`` and ``1e400`` from a text, past what the YAML loader can see. Jsonb has
    none, and its failed insert quotes the session's text into the database's log."""
    if not _is_finite(model.model_dump()):
        raise _not_finite(where)


def derive_duration_checked(
    model: PlannedSession, raw_prescription: dict | None, anchors: WriteAnchors | None, *, where: str
) -> None:
    """:func:`derive_duration_into`, refused when the total is not finite: finite parts can sum past
    what a float holds, which the ladder either returns as infinity or fails to round."""
    try:
        derive_duration_into(model, raw_prescription, anchors)
    except OverflowError:
        raise _not_finite(where) from None
    refuse_not_finite(model, where=where)


def dated_session(text: str, *, where: str) -> DatedSession:
    """Parse ONE session's YAML whose ``day`` is its ISO date — a ``put_sessions`` item
    (and the draft format the audit and the forecast overlay). Fail-closed with
    :class:`PlanWriteError` naming ``where``: not one mapping, a ``day`` that is not an
    ISO date (a weekday names no day without a week), or a session the schema refuses."""
    from traen.plan.file_io import PlanLoadError

    try:
        raw = yaml_load_text(text, source=where)
    except PlanLoadError as exc:  # the caller's YAML: its refusal, word for word
        raise PlanWriteError(str(exc)) from exc
    if isinstance(raw, list):  # a copied `- id: ...` list item is fine
        if len(raw) != 1:
            raise PlanWriteError(f"{where}: one session per item")
        raw = raw[0]
    if not isinstance(raw, dict):
        raise PlanWriteError(f"{where}: must be a YAML mapping (one session)")
    raw = _jsonable(raw)
    try:
        day = parse_iso_date(raw.get("day"), what=f"{where}: day")
    except ValueError as exc:
        raise PlanWriteError(str(exc)) from exc
    raw["day"] = day.isoformat()
    try:
        model = PlannedSession.model_validate(raw)
    except ValidationError as exc:
        raise PlanWriteError(pydantic_error_message(where, exc)) from exc
    refuse_not_finite(model, where=where)
    return DatedSession(model=model, raw=raw, date=day)
