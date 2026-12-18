"""Seed a plan the way a fixture should: through the core write the tools use, not a tool.

A tool call names its calling surface — the athlete's own Claude on /mcp (``mcp``) — and is
held to the rule that a past or done session is closed to every writer; a write that records
its author refuses a call with no surface. So a fixture that only needs a plan ON RECORD
writes it here, stamped ``SEED_AUTHOR``. A test whose subject is the tool call itself runs it
under the surface it is about.

**Sessions** go through ``traen.coach.write.put_sessions``, the function the ``put_sessions``
tool calls. A seed writes the record, so it writes past the past/done guard
(``traen.coach.past_guard``) unless the test passes ``allow_past_or_done=False`` — which a
test of the guard itself does. That override is the one seam ``traen/`` keeps for the tests:
no command or tool passes it (the harness's ``past-done-override``). The helpers keep the
shapes the fixtures were written in: a whole week (``seed_week``: its sessions in order, and a
stored session it leaves out is removed), one session (``seed_session``; ``week`` names a new
one's week), and a removal (``seed_delete_session``). A ``day`` may be a weekday code or an ISO
date; ``put_sessions`` takes the date, and stores a new session's day as a weekday code
(``traen.plan.dates.storage_pair``), as every session the tools write is stored.

**What ``put_sessions`` does not write** — the season plan row (``plan_macro``), a week's
``notes``, ``structure`` and ``readiness_rules``, and a session's link to a block's key session —
is still read by the product (the Profile page, the commitments a dated exception closes, the
Week page's note, the week drift, the whole-plan checks inside ``plan_revert``), and no product
code writes it any more. These helpers store those rows directly, with the revision row each
write cut, as the retired ``set_macro`` and ``put_week`` stored them (the week drift reads the
week's; nothing reads the macro's). What that takes — the rule list's stored form, the week
token, ids for a season plan's entities — is in ``tests/traen/plan_rows.py``.

Each helper runs inside the current scope: the subject a test entered with ``use_subject``
(resolved like a tool resolves it), or else the athlete of an enclosing ``use_athlete``.

The second half writes as a calling surface does (``write_week``, ``write_session``,
``remove_session``): the same writes, authored by the surface in scope (``write_author``) and
held to the past/done guard.
"""

from __future__ import annotations

import copy
import datetime as dt
from collections.abc import Iterator
from contextlib import contextmanager

import yaml
from sqlalchemy import select

from traen.analytics.executed_sessions import executed_session_ids_in
from traen.db.scoped import get_plan_session
from traen.db.session import get_engine
from traen.db.tenancy import NoSubjectError, athlete_context, current_subject

#: The author a seeded revision carries: a fixture, not an agent.
SEED_AUTHOR = "test"


@contextmanager
def _scope() -> Iterator[None]:
    try:
        current_subject()
    except NoSubjectError:  # inside a use_athlete scope already
        yield
        return
    with athlete_context():
        yield


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


# ── the rows put_sessions does not write ─────────────────────────────────────


def _key_link(raw_session: dict) -> str | None:
    """The key-session link a session's raw YAML carries, as written."""
    prescription = raw_session.get("prescription")
    info = prescription.get("general_info") if isinstance(prescription, dict) else None
    link = info.get("key_session") if isinstance(info, dict) else None
    return link if isinstance(link, str) and link.strip() else None


def _without_key_link(raw_session: dict) -> dict:
    out = copy.deepcopy(raw_session)
    out["prescription"]["general_info"].pop("key_session", None)
    return out


def _store_key_links(s, links: dict[str, str]) -> None:
    """Store each session's key-session link where ``put_week`` stored it: in the row's
    prescription and in the session's newest revision, as authored."""
    from traen.db.coach_models import PlanRevision

    for session_id, link in links.items():
        row = get_plan_session(s, session_id)
        prescription = copy.deepcopy(row.prescription)
        prescription["general_info"]["key_session"] = link
        row.prescription = prescription
        rev = s.execute(
            select(PlanRevision)
            .where(PlanRevision.entity_kind == "session", PlanRevision.entity_id == session_id)
            .order_by(PlanRevision.revision.desc())
        ).scalars().first()
        content = copy.deepcopy(rev.content)
        content["prescription"]["general_info"]["key_session"] = link
        rev.content = content


def _store_week_fields(s, iso_week: str, fields: dict, *, author: str, reason: str) -> bool:
    """A week's row as ``put_week`` stored it: created with its first revision, or updated
    with a new one when a field changed. Returns whether it wrote."""
    from traen.coach.write import WEEK_FIELDS, week_content
    from traen.db.coach import next_plan_revision
    from traen.db.coach_models import PlanRevision, PlanWeek
    from traen.db.scoped import get_week

    row = get_week(s, iso_week)
    content = week_content(iso_week, fields)
    if row is None:
        revision = next_plan_revision(s, "week", iso_week)
        s.add(PlanWeek(iso_week=iso_week, revision=revision, updated_at=_now(), **fields))
    elif any(getattr(row, field) != fields[field] for field in WEEK_FIELDS):
        for field in WEEK_FIELDS:
            setattr(row, field, fields[field])
        row.revision += 1
        row.updated_at = _now()
        revision = row.revision
    else:
        return False
    s.add(PlanRevision(entity_kind="week", entity_id=iso_week, revision=revision, content=content,
                       author=author, reason=reason, ts=_now()))
    return True


def store_legacy_day(session_id: str) -> None:
    """Store a seeded session's ``day`` as an ISO date inside its week, the form older writers
    kept (24 of production's 310 planned sessions in November 2026): the row and its newest
    revision, as those writers stored both. ``put_sessions`` writes a weekday code for a new
    session and keeps a stored form verbatim, so a test of that keeping needs this row."""
    from traen.db.coach_models import PlanRevision
    from traen.db.session import session_scope
    from traen.plan.dates import session_date

    with _scope(), session_scope(get_engine()) as s:
        row = get_plan_session(s, session_id)
        day = session_date(row.iso_week, str(row.day)).isoformat()
        row.day = day
        rev = s.execute(
            select(PlanRevision)
            .where(PlanRevision.entity_kind == "session", PlanRevision.entity_id == session_id)
            .order_by(PlanRevision.revision.desc())
        ).scalars().first()
        rev.content = {**rev.content, "day": day}


# ── the session writes ───────────────────────────────────────────────────────


def _dated(raw_session: dict, iso_week: str) -> dict:
    """The session's raw YAML with ``day`` its ISO date, as ``put_sessions`` takes it."""
    from traen.plan.dates import session_date

    out = copy.deepcopy(raw_session)
    out["day"] = session_date(iso_week, str(raw_session["day"])).isoformat()
    return out


def _put(engine, items, removals, *, author: str, reason: str, allow_past_or_done: bool, surface: bool,
         read_anchors=None):
    """``put_sessions``, with the readers built at call time as every write adapter builds them (so a
    test that replaces ``zones_view.anchor_reader`` replaces this one too). A surface's write
    names this build in its prediction record, as the tool does; a seed's does not."""
    from traen.analytics import zones_view
    from traen.build_info import build_commit
    from traen.coach.write import put_sessions

    if read_anchors is None:
        read_anchors = (zones_view.anchor_reader(engine, build=build_commit()) if surface
                        else zones_view.anchor_reader(engine))
    return put_sessions(engine, items, removals, author=author, reason=reason, read_anchors=read_anchors,
                        read_executed=executed_session_ids_in, allow_past_or_done=allow_past_or_done)


def _week_write(week_yaml: str, *, author: str, reason: str, allow_past_or_done: bool,
                base_revision: str | None, surface: bool = False, read_anchors=None) -> dict:
    """A whole week, as ``put_week`` wrote it: its fields, its sessions in the order given, a
    stored session it leaves out removed, a session without an id given one."""
    from tests.traen.plan_rows import outcomes_json, resolve_positions, rules_json, week_token_for
    from traen.coach.write import WEEK_FIELDS, PlanWriteError
    from traen.coach.write.txn import raise_if_stale
    from traen.coach.write.validate import _jsonable
    from traen.db.coach_models import PlanSession
    from traen.db.scoped import get_week
    from traen.db.session import session_scope
    from traen.plan.file_io import yaml_load_text
    from traen.plan.ids import new_session_id
    from traen.plan.revision import NEW, session_token
    from traen.plan.schema import WeekFile
    from traen.schemas.plan_sessions import SessionPut, SessionRemoval

    raw = _jsonable(yaml_load_text(week_yaml, source="seed_week input") or {})
    model = WeekFile.model_validate(raw)
    iso_week = model.iso_week
    raw_sessions = [dict(r) for r in raw.get("sessions") or []]
    engine = get_engine()
    with session_scope(engine) as s:
        raise_if_stale(base_revision, week_token_for(s, iso_week), what=f"week {iso_week}",
                        reread=f"read_week('{iso_week}')")
        stored = {row.id: row for row in s.execute(select(PlanSession)).scalars()}
        week_row = get_week(s, iso_week)
        stored_rules = week_row.readiness_rules if week_row is not None else None
        stored_outcomes = week_row.rule_outcomes if week_row is not None else None
    used = set(stored) | {r["id"] for r in raw_sessions if r.get("id")}
    sessions = list(model.sessions)
    for i, r in enumerate(raw_sessions):
        if not r.get("id"):
            sid = new_session_id()
            while sid in used:
                sid = new_session_id()
            used.add(sid)
            r["id"] = sid
            sessions[i] = sessions[i].model_copy(update={"id": sid})
    model = model.model_copy(update={"sessions": sessions})
    if "readiness_rules" in raw:
        try:
            rules = rules_json(resolve_positions(model).readiness_rules)
        except ValueError as exc:
            raise PlanWriteError(f"seed_week refused: {exc}") from exc
    else:
        rules = stored_rules
    fields = {"notes": model.notes, "structure": model.structure,
              "readiness_rules": rules, "rule_outcomes": stored_outcomes}
    if "rule_outcomes" in raw and outcomes_json(model.rule_outcomes) != stored_outcomes:
        raise PlanWriteError(f"seed_week refused: rule_outcomes differ from what week {iso_week} holds")
    fields = {field: fields[field] for field in WEEK_FIELDS}

    links: dict[str, str] = {}
    items = []
    for r in raw_sessions:
        sid = r["id"]
        link = _key_link(r)
        if link is not None:
            links[sid] = link
            r = _without_key_link(r)
        row = stored.get(sid)
        items.append(SessionPut(
            session_yaml=yaml.safe_dump(_dated(r, iso_week), sort_keys=False),
            base_revision=session_token(sid, row.revision) if row is not None else NEW,
        ))
    submitted = {r["id"] for r in raw_sessions}
    removals = [
        SessionRemoval(session_id=sid, base_revision=session_token(sid, row.revision))
        for sid, row in stored.items() if row.iso_week == iso_week and sid not in submitted
    ]

    # The week row first, as put_week wrote it, so the session write finds its container.
    with session_scope(engine) as s:
        week_changed = _store_week_fields(s, iso_week, fields, author=author, reason=reason)
    result = None
    if items or removals:
        result = _put(engine, items, removals, author=author, reason=reason,
                      allow_past_or_done=allow_past_or_done, surface=surface, read_anchors=read_anchors)
    if links:
        with session_scope(engine) as s:
            _store_key_links(s, links)
    with session_scope(engine) as s:
        token = week_token_for(s, iso_week)
    return {
        "entity_ids": [iso_week], "iso_week": iso_week, "base_revision": token,
        "changed": week_changed or bool(result is not None and result.changed) or bool(links),
        "anchor_read_failed": None if result is None else result.anchor_read_failed,
        "sessions": [] if result is None else [o.model_dump(mode="json") for o in result.sessions],
    }


def _session_write(session_yaml: str, *, week: str | None, author: str, reason: str,
                   allow_past_or_done: bool, base_revision: str | None, surface: bool = False,
                   read_anchors=None) -> dict:
    """One session, as ``put_session`` wrote it: replaced in its week, or added at the end of
    ``week`` (a new one), given an id when it has none."""
    from traen.coach.write import PlanWriteError
    from traen.coach.write.validate import _jsonable
    from traen.db.coach_models import PlanSession
    from traen.db.session import session_scope
    from traen.plan.file_io import yaml_load_text
    from traen.plan.ids import new_session_id
    from traen.plan.revision import NEW, session_token, session_token_for
    from traen.schemas.plan_sessions import SessionPut

    raw = _jsonable(yaml_load_text(session_yaml, source="seed_session input"))
    if isinstance(raw, list):
        if len(raw) != 1:
            raise PlanWriteError("seed_session input must contain exactly one session")
        raw = raw[0]
    raw = dict(raw)
    engine = get_engine()
    with session_scope(engine) as s:
        row = get_plan_session(s, raw["id"]) if raw.get("id") else None
        if row is not None:
            target_week, token = row.iso_week, session_token(row.id, row.revision)
        else:
            if week is None:
                raise PlanWriteError("new session: week is required (which week does it belong to?)")
            target_week, token = week, NEW
            if not raw.get("id"):
                used = set(s.execute(select(PlanSession.id)).scalars())
                sid = new_session_id()
                while sid in used:
                    sid = new_session_id()
                raw["id"] = sid
    link = _key_link(raw)
    submit = _without_key_link(raw) if link is not None else raw
    result = _put(engine, [SessionPut(session_yaml=yaml.safe_dump(_dated(submit, target_week), sort_keys=False),
                                      base_revision=base_revision if base_revision is not None else token)],
                  [], author=author, reason=reason, allow_past_or_done=allow_past_or_done, surface=surface,
                  read_anchors=read_anchors)
    if link is not None:
        with session_scope(engine) as s:
            _store_key_links(s, {raw["id"]: link})
    with session_scope(engine) as s:
        token = session_token_for(s, raw["id"])
        iso_week = get_plan_session(s, raw["id"]).iso_week
    return {"entity_ids": [raw["id"]], "iso_week": iso_week, "base_revision": token,
            "changed": result.changed or link is not None,
            "anchor_read_failed": result.anchor_read_failed,
            "sessions": [o.model_dump(mode="json") for o in result.sessions]}


def _removal(session_id: str, *, author: str, reason: str, allow_past_or_done: bool,
             base_revision: str | None, surface: bool = False, read_anchors=None) -> dict:
    from traen.coach.write import PlanWriteError
    from traen.db.session import session_scope
    from traen.plan.revision import NEW, session_token
    from traen.schemas.plan_sessions import SessionRemoval

    engine = get_engine()
    with session_scope(engine) as s:
        row = get_plan_session(s, session_id)
        if row is None:
            raise PlanWriteError(f"session {session_id} does not exist")
        iso_week, token = row.iso_week, session_token(row.id, row.revision)
    result = _put(engine, [], [SessionRemoval(session_id=session_id,
                                              base_revision=base_revision if base_revision is not None else token)],
                  author=author, reason=reason, allow_past_or_done=allow_past_or_done, surface=surface,
                  read_anchors=read_anchors)
    return {"entity_ids": [session_id], "iso_week": iso_week, "base_revision": NEW,
            "changed": result.changed,
            "sessions": [o.model_dump(mode="json") for o in result.sessions]}


def seed_week(week_yaml: str, *, reason: str = "seed", author: str = SEED_AUTHOR, allow_past_or_done: bool = True,
              base_revision: str | None = None, read_anchors=None) -> dict:
    """Write a whole week as a fixture: its fields and its sessions in order, a stored session
    it leaves out removed (``put_sessions``, and the week row directly)."""
    with _scope():
        return _week_write(week_yaml, author=author, reason=reason, allow_past_or_done=allow_past_or_done,
                           base_revision=base_revision, read_anchors=read_anchors)


def seed_session(session_yaml: str, *, reason: str = "seed", author: str = SEED_AUTHOR, week: str | None = None,
                 allow_past_or_done: bool = True, base_revision: str | None = None,
                 read_anchors=None) -> dict:
    """Write one session as a fixture (``put_sessions``; ``week`` names a new one's week)."""
    with _scope():
        return _session_write(session_yaml, week=week, author=author, reason=reason,
                              allow_past_or_done=allow_past_or_done, base_revision=base_revision,
                              read_anchors=read_anchors)


def seed_delete_session(session_id: str, *, reason: str = "seed", author: str = SEED_AUTHOR,
                        allow_past_or_done: bool = True, base_revision: str | None = None) -> dict:
    """Remove one session as a fixture (``put_sessions`` with ``remove``)."""
    with _scope():
        return _removal(session_id, author=author, reason=reason, allow_past_or_done=allow_past_or_done,
                        base_revision=base_revision)


def seed_macro(macro_yaml: str, *, reason: str = "seed", author: str = SEED_AUTHOR, ts: str | None = None) -> dict:
    """Write the old season row as a fixture: the ``plan_macro`` row and its revision, as the
    YAML states it (raw: no product code parses the row since plan-store package 5; its keys
    must be the row's columns). An entity the YAML leaves without an id gets one minted
    (``plan_rows.mint_macro_ids``). ``ts`` stamps the revision (default now), so a test can
    date the revision that first held a value."""
    from tests.traen.plan_rows import MACRO_COLUMNS, macro_row, mint_macro_ids, parse_macro_text
    from traen.coach.write.validate import _jsonable
    from traen.db.coach import next_plan_revision
    from traen.db.coach_models import PlanMacro, PlanRevision
    from traen.db.session import session_scope
    from traen.timezone import athlete_today

    raw = _jsonable(parse_macro_text(macro_yaml, source="seed_macro input"))
    stamp = ts or _now()
    with _scope(), session_scope(get_engine()) as s:
        mint_macro_ids(raw, declared_at=athlete_today().isoformat())
        content = {field: raw.get(field) for field in MACRO_COLUMNS}
        row = macro_row(s)
        changed = True
        if row is None:
            revision = next_plan_revision(s, "macro", "singleton")
            row = PlanMacro(revision=revision, updated_at=stamp, **content)
            s.add(row)
        elif {field: getattr(row, field) for field in MACRO_COLUMNS} == content:
            changed = False
        else:
            for field, value in content.items():
                setattr(row, field, value)
            row.revision += 1
            row.updated_at = stamp
        if changed:
            s.add(PlanRevision(entity_kind="macro", entity_id="singleton", revision=row.revision, content=content,
                               author=author, reason=reason, ts=stamp))
        s.flush()
        return {"entity_ids": ["singleton"], "changed": changed}


# ── the same writes, as a calling surface makes them ──────────────────────────
#
# The author is the calling surface in scope (``write_author``, so a call with none is
# refused, ``NoSurfaceError``), and the past/done guard holds.


def write_week(week_yaml: str, *, base_revision: str | None, reason: str) -> dict:
    """Replace one week (as ``seed_week``), authored by the surface in scope."""
    from traen.app.surface import write_author

    with _scope():
        return _week_write(week_yaml, author=write_author(), reason=reason, allow_past_or_done=False,
                           base_revision=base_revision, surface=True)


def write_session(session_yaml: str, *, base_revision: str | None, reason: str, week: str | None = None) -> dict:
    """Create or replace one session (as ``seed_session``), authored by the surface in scope."""
    from traen.app.surface import write_author

    with _scope():
        return _session_write(session_yaml, week=week, author=write_author(), reason=reason,
                              allow_past_or_done=False, base_revision=base_revision, surface=True)


def remove_session(session_id: str, *, base_revision: str | None, reason: str) -> dict:
    """Remove one session (as ``seed_delete_session``), authored by the surface in scope."""
    from traen.app.surface import write_author

    with _scope():
        return _removal(session_id, author=write_author(), reason=reason, allow_past_or_done=False,
                        base_revision=base_revision, surface=True)


def stored_week(iso_week: str):
    """The stored week as the plan loader reads it (``loader.load_week_file``), in a short session of its own."""
    from traen.db.session import open_session
    from traen.plan.loader import load_week_file

    with _scope(), open_session() as s:
        return load_week_file(s, iso_week)


def stored_weeks() -> list:
    """Every stored week as the plan loader reads them (``loader.load_all_weeks``), in a short session of its own."""
    from traen.db.session import open_session
    from traen.plan.loader import load_all_weeks

    with _scope(), open_session() as s:
        return load_all_weeks(s)


def validate_stored_plan() -> dict:
    """The session checks over the STORED plan beside what re-writing it would be refused
    for (``traen.plan.validation``: ``run_session_checks`` and ``submission_blockers``):
    {stored_plan_ok, violations, submission_blockers, summary}. ``stored_plan_ok`` is true
    when no violation is error-severity."""
    from traen.plan.validation import run_session_checks, submission_blockers

    with _scope():
        weeks = stored_weeks()
        violations = run_session_checks(weeks)
        blockers = [
            b for week in weeks for b in submission_blockers(week.sessions, where=f"week:{week.iso_week}")
        ]
    errors = sum(1 for v in violations if v.severity == "error")
    return {
        "stored_plan_ok": errors == 0,
        "violations": [
            {"code": v.code, "severity": v.severity, "message": v.message, "location": v.location}
            for v in violations
        ],
        "submission_blockers": [b.model_dump(exclude_none=True) for b in blockers],
        "summary": {
            "errors": errors,
            "warnings": len(violations) - errors,
            "total": len(violations),
            "submission_blockers": len(blockers),
        },
    }
