"""What a fixture needs to put plan rows on record that no product code writes any more.

Since the ``traen plan`` group left (WP29 step 6c) no product code writes the season plan
(``plan_macro``), a week's ``notes``, ``structure`` and ``readiness_rules``, or a session's
key-session link: the tools write sessions alone (``put_sessions``). The rows are still
read — the Week page's note, the week drift — so the fixtures store them directly, and this
module carries what that takes: the YAML parse into the week's model, the stored form of a
rule list and the week token a seed checks. The season row (``plan_macro``) is read by
nothing since plan-store package 5 (its one-shot carry-over, D166, ran and left); a fixture stores it as raw
JSON (:data:`MACRO_COLUMNS`, :func:`parse_macro_text`, :func:`macro_row`), with ids for its
entities minted where the fixture's YAML has none.

Nothing here is product: the season plan's own id reconciler went with its one writer.
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Iterable

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.coach_models import PlanMacro, PlanSession
from traen.db.scoped import get_week
from traen.plan.file_io import PlanLoadError, pydantic_error_message, yaml_load_text
from traen.plan.schema import ReadinessRule, RuleOutcome, WeekFile

#: The season row's content columns, in their revision's order (the old ``MACRO_FIELDS``).
MACRO_COLUMNS = ("athlete_profile", "goal_races", "blocks", "weekly_availability", "availability_windows", "notes")


def parse_macro_text(text: str, *, source: str = "plan.yaml") -> dict:
    """A season row's YAML as the raw mapping a fixture stores: its keys must be columns of the row
    (:data:`MACRO_COLUMNS`); nothing else is checked, since no product code parses the row."""
    raw = yaml_load_text(text, source=source) or {}
    unknown = sorted(set(raw) - set(MACRO_COLUMNS))
    if unknown:
        raise PlanLoadError(f"{source}: {', '.join(unknown)} is no column of the season row")
    return raw


def macro_row(s: Session) -> PlanMacro | None:
    """The athlete's season row, or None."""
    return s.execute(select(PlanMacro)).scalar_one_or_none()


def parse_week_text(text: str, *, source: str = "week.yaml") -> WeekFile:
    """A week's YAML as the model, with the load error a plan file gives."""
    raw = yaml_load_text(text, source=source)
    try:
        return WeekFile.model_validate(raw or {})
    except ValidationError as exc:
        raise PlanLoadError(pydantic_error_message(source, exc)) from exc


def rules_json(rules: list[ReadinessRule]) -> list[dict] | None:
    """A rule list's stored form — ``None`` for none, as the row has always held it."""
    return [r.model_dump(mode="json", exclude_none=True) for r in rules] or None


def outcomes_json(outcomes: list[RuleOutcome]) -> list[dict] | None:
    return [o.model_dump(mode="json") for o in outcomes] or None


def resolve_positions(week: WeekFile) -> WeekFile:
    """Every position reference on a rule → the id of the session at that position: 1-based, and held
    to this document's sessions by the schema (``traen.plan.schema._session_ref_ok`` and the week's own
    check), so a parsed week names no position 0 and none past its last session."""
    ids = [s.id for s in week.sessions]

    def _id(ref: str | int, *, rule_id: str, label: str) -> str:
        if not isinstance(ref, int):
            return ref
        resolved = ids[ref - 1]
        if not resolved:
            raise ValueError(f"rule {rule_id!r}: {label} names session position {ref}, which has no id")
        return resolved

    rules = [
        rule.model_copy(update={
            "target": _id(rule.target, rule_id=rule.id, label="target"),
            "condition": rule.condition.model_copy(
                update={"of": _id(rule.condition.of, rule_id=rule.id, label="condition.of")}
            ),
        })
        for rule in week.readiness_rules
    ]
    return week.model_copy(update={"readiness_rules": rules})


def week_token(iso_week: str, revision: int, members: Iterable[tuple[str, int]]) -> str:
    """The week row's revision plus the (id, revision) set of its sessions."""
    pairs = sorted(members)
    body = "\n".join(f"{session_id}@{revision}" for session_id, revision in pairs)
    return f"w:{iso_week}@{revision}/{len(pairs)}/{hashlib.sha256(body.encode('utf-8')).hexdigest()[:12]}"


def week_token_for(s: Session, iso_week: str) -> str:
    week = get_week(s, iso_week)
    if week is None:
        return "new"
    members = s.execute(select(PlanSession.id, PlanSession.revision).where(PlanSession.iso_week == iso_week)).all()
    return week_token(iso_week, week.revision, [(row[0], row[1]) for row in members])


def _mint(prefix: str) -> str:
    return f"{prefix}{secrets.token_hex(5)}"


def mint_macro_ids(raw: dict, *, declared_at: str) -> None:
    """Give each season-plan entity the YAML left without an id one, in place: races
    (``r_``), their targets (``t_``) and demand legs (``l_``), injuries (``i_``) and availability
    windows (``a_``, with ``declared_at``). An id the YAML carries is kept."""

    def give(entity: dict, prefix: str) -> None:
        if isinstance(entity, dict) and not entity.get("id"):
            entity["id"] = _mint(prefix)

    for race in raw.get("goal_races") or []:
        if not isinstance(race, dict):
            continue
        give(race, "r_")
        for target in race.get("targets") or []:
            give(target, "t_")
        for leg in (race.get("demands") or {}).get("legs") or []:
            give(leg, "l_")
    for injury in ((raw.get("athlete_profile") or {}).get("injuries")) or []:
        give(injury, "i_")
    for window in raw.get("availability_windows") or []:
        give(window, "a_")
        if isinstance(window, dict) and not window.get("declared_at"):
            window["declared_at"] = declared_at
