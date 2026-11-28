"""Plan files -> the plan store: the importer the test suite seeds through.

It was the Phase-1 backfill and the pre-cutover re-import; the `coach import`
command went with the athlete wiki (2026-10-29), so only the test seeds
(``seed_coach_db`` and the golden corpus) call it, and it lives here among them.

Reads the plan YAML through the existing loader (validation stays fail-loud
with `PlanLoadError` field paths) — no second parser. Storage is fidelity-first:

- session ids are preserved byte-for-byte; `ordinal` is file order;
- `prescription` is the RAW parsed YAML subtree (so a later
  ``model_validate`` over stored rows is exactly the file parse).

The importer is a content-hash reconciler: unchanged entities are untouched
(a re-run on unchanged files is a full no-op — no new revisions), changed
entities update with a new `*_revisions` row, and entities missing from the
files are tombstoned (revision row holding the last state) then deleted. Everything validates BEFORE the single write
transaction, so an invalid file leaves the DB byte-identical.

Because the reconcile deletes what the tree lacks, the root is guarded
(post-cutover the default root no longer exists on disk, so a casual run
would otherwise wipe the working store and exit 0): a missing root directory
is ALWAYS fatal, and a root holding no importable files (no `plan.yaml` /
`weeks/<ISO>.yaml`) is fatal without ``allow_empty``. An intentional wipe
therefore takes two deliberate acts — create the empty directory AND pass the
flag.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy import Engine, select

from tests.traen.plan_rows import (
    MACRO_COLUMNS,
    macro_row,
    mint_macro_ids,
    outcomes_json,
    parse_macro_text,
    parse_week_text,
    resolve_positions,
    rules_json,
)
from traen.coach.write import WEEK_FIELDS, week_content
from traen.coach.write.validate import _jsonable
from traen.db.coach import next_plan_revision
from traen.db.coach_models import PlanMacro, PlanRevision, PlanSession, PlanWeek
from traen.db.scoped import get_week
from traen.db.session import session_scope
from traen.plan.file_io import yaml_load_text
from traen.plan.schema import WeekFile
from traen.plan.session_row import CONTENT_FIELDS

_ISO_WEEK_RE = re.compile(r"^\d{4}-W\d{2}$")


class CoachImportError(RuntimeError):
    pass


class ImportCounts(BaseModel):
    inserted: int = 0
    updated: int = 0
    deleted: int = 0
    unchanged: int = 0


class ImportResult(BaseModel):
    macro: ImportCounts
    weeks: ImportCounts
    sessions: ImportCounts
    changed: bool


def load_plan_yaml(plan_root: Path) -> dict | None:
    """plan.yaml under ``plan_root`` → the season row's raw mapping; None when the file is absent."""
    path = plan_root / "plan.yaml"
    if not path.exists():
        return None
    return parse_macro_text(path.read_text(encoding="utf-8"), source=str(path))


def load_week_yamls(plan_root: Path) -> list[WeekFile]:
    """Every weeks/YYYY-Www.yaml under ``plan_root``, sorted; fail-fast on a bad file."""
    weeks_dir = plan_root / "weeks"
    if not weeks_dir.exists():
        return []
    results: list[WeekFile] = []
    for yaml_path in sorted(weeks_dir.glob("*.yaml")):
        if not _ISO_WEEK_RE.match(yaml_path.stem):
            continue
        results.append(parse_week_text(yaml_path.read_text(encoding="utf-8"), source=str(yaml_path)))
    return results


def _load_raw_yaml(path: Path) -> dict:
    """The same text the models were built from, as raw dicts.

    Through ``yaml_load_text`` rather than a bare ``safe_load``: a second reader of
    the same file must not hold a laxer rule than the first, or the pair can
    disagree about what the file said. The strict parse above already refuses a
    duplicate key here — this keeps that true if the order ever changes.
    """
    raw = yaml_load_text(path.read_text(encoding="utf-8"), source=str(path)) or {}
    return _jsonable(raw)


def _has_plan_files(plan_root: Path) -> bool:
    if (plan_root / "plan.yaml").is_file():
        return True
    weeks_dir = plan_root / "weeks"
    return weeks_dir.is_dir() and any(_ISO_WEEK_RE.match(path.stem) for path in weeks_dir.glob("*.yaml"))


def _check_root(plan_root: Path, *, allow_empty: bool) -> None:
    """The wipe guard — see module docstring. Missing beats empty: a missing
    directory refuses even with allow_empty, so an intentional wipe requires
    deliberately creating the empty directory first."""
    if not plan_root.is_dir():
        raise CoachImportError(
            f"plan root {plan_root} does not exist — REFUSING to import: reconciling against a "
            "missing root would tombstone-delete every stored plan entity. Point the import at "
            "the plan tree; for an intentional wipe, create the empty directory and pass "
            "allow_empty."
        )
    if not allow_empty and not _has_plan_files(plan_root):
        raise CoachImportError(
            f"plan root {plan_root} holds no importable files — REFUSING to import: reconciling "
            "against an empty tree would tombstone-delete every stored plan entity. Pass "
            "allow_empty only if this wipe is intentional."
        )


def import_files(
    engine: Engine,
    plan_root: Path,
    *,
    author: str = "human",
    reason: str = "file import",
    allow_empty: bool = False,
) -> ImportResult:
    """Reconcile the plan store against the plan files. See module docstring."""
    _check_root(plan_root, allow_empty=allow_empty)
    now = datetime.now(timezone.utc).isoformat()

    # ── Parse + validate EVERYTHING before any write (fail-loud) ────────────
    plan_model = load_plan_yaml(plan_root)  # None when plan.yaml absent
    week_models = load_week_yamls(plan_root)  # PlanLoadError on any bad file
    macro_raw = _load_raw_yaml(plan_root / "plan.yaml") if (plan_root / "plan.yaml").exists() else None

    weeks_raw: dict[str, dict] = {}
    weeks_dir = plan_root / "weeks"
    if weeks_dir.exists():
        for path in sorted(weeks_dir.glob("*.yaml")):
            if _ISO_WEEK_RE.match(path.stem):
                weeks_raw[path.stem] = _load_raw_yaml(path)

    # Desired session contents, ids sanity-checked against the raw file.
    desired_sessions: dict[str, dict] = {}
    for model in week_models:
        raw_sessions = weeks_raw.get(model.iso_week, {}).get("sessions") or []
        for ordinal, (m_sess, r_sess) in enumerate(zip(model.sessions, raw_sessions, strict=True)):
            if not m_sess.id or m_sess.id != r_sess.get("id"):
                raise CoachImportError(
                    f"{model.iso_week} session #{ordinal}: id mismatch between model ({m_sess.id!r}) "
                    f"and file ({r_sess.get('id')!r}) — the files disagree"
                )
            if m_sess.id in desired_sessions:
                raise CoachImportError(f"duplicate session id across weeks: {m_sess.id}")
            desired_sessions[m_sess.id] = {
                "iso_week": model.iso_week,
                "ordinal": ordinal,
                "day": m_sess.day,
                "sport": m_sess.sport,
                "title": m_sess.title,
                "purpose": m_sess.purpose,
                "export_to_garmin": m_sess.export_to_garmin,
                "export_zwo": m_sess.export_zwo,
                "prescription": r_sess.get("prescription"),
            }

    macro_counts = ImportCounts()
    week_counts = ImportCounts()
    session_counts = ImportCounts()

    # ── Single write transaction ─────────────────────────────────────────────
    with session_scope(engine) as s:

        def plan_rev(kind: str, entity_id: str, revision: int, content: dict, rev_reason: str) -> None:
            s.add(
                PlanRevision(
                    entity_kind=kind,
                    entity_id=entity_id,
                    revision=revision,
                    content=content,
                    author=author,
                    reason=rev_reason,
                    ts=now,
                )
            )

        # macro (singleton)
        if macro_raw is not None and plan_model is not None:
            stored_macro = macro_row(s)
            # Plan files carry no ids: an entity without one gets one minted here. Nothing
            # reconciles them against the stored row — no product code writes the season
            # plan since WP29 step 6c, and a fixture imports its plan once.
            mint_macro_ids(macro_raw, declared_at=now[:10])
            content = {field: macro_raw.get(field) for field in MACRO_COLUMNS}
            if stored_macro is None:
                revision = next_plan_revision(s, "macro", "singleton")
                s.add(PlanMacro(revision=revision, updated_at=now, **content))
                plan_rev("macro", "singleton", revision, content, reason)
                macro_counts.inserted += 1
            else:
                current = {field: getattr(stored_macro, field) for field in MACRO_COLUMNS}
                if current == content:
                    macro_counts.unchanged += 1
                else:
                    for field, value in content.items():
                        setattr(stored_macro, field, value)
                    stored_macro.revision += 1
                    stored_macro.updated_at = now
                    plan_rev("macro", "singleton", stored_macro.revision, content, reason)
                    macro_counts.updated += 1

        # weeks (upsert before sessions — FK)
        model_weeks = {model.iso_week: model for model in week_models}
        for iso_week, model in model_weeks.items():
            week_row = get_week(s, iso_week)
            # A file's rules address sessions by id (the importer requires ids)
            # or by position; either way they are stored as ids.
            try:
                model = resolve_positions(model)
            except ValueError as exc:
                raise CoachImportError(f"{iso_week}: {exc}") from exc
            fields = {
                "notes": model.notes, "structure": model.structure,
                "readiness_rules": rules_json(model.readiness_rules),
                "rule_outcomes": outcomes_json(model.rule_outcomes),
            }
            content = week_content(iso_week, fields)
            if week_row is None:
                # A previously removed entity coming back in the files must
                # CONTINUE its revision history, not restart at 1.
                revision = next_plan_revision(s, "week", iso_week)
                s.add(PlanWeek(iso_week=iso_week, revision=revision, updated_at=now, **fields))
                plan_rev("week", iso_week, revision, content, reason)
                week_counts.inserted += 1
            elif any(getattr(week_row, field) != fields[field] for field in WEEK_FIELDS):
                for field in WEEK_FIELDS:
                    setattr(week_row, field, fields[field])
                week_row.revision += 1
                week_row.updated_at = now
                plan_rev("week", iso_week, week_row.revision, content, reason)
                week_counts.updated += 1
            else:
                week_counts.unchanged += 1

        # sessions
        existing_sessions = {row.id: row for row in s.execute(select(PlanSession)).scalars()}
        for session_id, content in desired_sessions.items():
            row = existing_sessions.get(session_id)
            rev_content = {"id": session_id, **content}
            if row is None:
                revision = next_plan_revision(s, "session", session_id)
                s.add(PlanSession(id=session_id, revision=revision, updated_at=now, **content))
                plan_rev("session", session_id, revision, rev_content, reason)
                session_counts.inserted += 1
            else:
                current = {field: getattr(row, field) for field in CONTENT_FIELDS}
                if current == content:
                    session_counts.unchanged += 1
                else:
                    for field, value in content.items():
                        setattr(row, field, value)
                    row.revision += 1
                    row.updated_at = now
                    plan_rev("session", session_id, row.revision, rev_content, reason)
                    session_counts.updated += 1
        for session_id, row in existing_sessions.items():
            if session_id not in desired_sessions:
                last = {"id": session_id, **{field: getattr(row, field) for field in CONTENT_FIELDS}}
                plan_rev("session", session_id, row.revision + 1, last, f"{reason} (removed from files)")
                s.delete(row)
                session_counts.deleted += 1
        s.flush()  # session deletions before week deletions (FK)

        # week deletions (only after their sessions are gone)
        for week_row in list(s.execute(select(PlanWeek)).scalars()):
            if week_row.iso_week not in model_weeks:
                last = week_content(
                    week_row.iso_week, {field: getattr(week_row, field) for field in WEEK_FIELDS}
                )
                plan_rev("week", week_row.iso_week, week_row.revision + 1, last, f"{reason} (removed from files)")
                s.delete(week_row)
                week_counts.deleted += 1

        changed = any(
            counts.inserted or counts.updated or counts.deleted
            for counts in (macro_counts, week_counts, session_counts)
        )

    return ImportResult(
        macro=macro_counts,
        weeks=week_counts,
        sessions=session_counts,
        changed=changed,
    )
