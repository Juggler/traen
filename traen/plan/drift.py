"""A week's DRIFT since it was first written — read off ``plan_revisions``.

Issue #358. Every tactical revision is on record and every one of them passed
its gates, yet no read showed a week's distance from the week as it was planned:
three small cuts on three mornings compound into a week-level change that no
single edit looked like. This computes that distance from the revision trail —
no new storage — and ``plan_week`` serves it as each week's ``since_authored``
(:class:`DriftSummary`); the CLI's week table prints it as a short trailer.

**The moment the week was written** is its first write: the last row of the
leading run of revisions, in write order, that share the first row's author and
reason. (It used to be the weekly routine's last write of the week, found by the
run's wall clock; the routines are gone, and that read went with them.)
**The baseline** is each session's
latest revision at that moment, minus the ones whose latest revision then was a
removal (:func:`is_removal`: the ``(removed)`` suffix on its reason, and the
session's last state as its content). **Now** is the live rows.

Per session that survives on both sides, the NET delta between the two — the
minutes, the step on the easy / quality / hard ladder (``session_intensity``,
the plan validator's own classifier, never a second one), the date — plus the
sessions removed since and the ones added. Each changed session carries its latest
revision's reason: the one record of WHY it changed, which is what a conversation
picking up the plan needs most. The live side's derived values are read from the
session's latest revision (:func:`with_revision_derived`): a derived-value-only
refresh cuts no revision, so it is not drift.

Two readers: ``traen.plan.session_read`` (``plan_week``'s weeks and the CLI's week table) and
the stored-row claim ``session-not-oscillating``, which reuses ``content_minutes`` and
``content_intensity`` so a revision's minutes and rung mean one thing in both.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from itertools import takewhile

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.coach_models import PlanRevision, PlanSession
from traen.plan.dates import session_date
from traen.plan.schema import PlannedSession
from traen.plan.session_change import change_kind
from traen.plan.session_row import revision_content, session_of
from traen.plan.validation import SessionIntensity, session_intensity
from traen.schemas.plan_vocabulary import DERIVED_SESSION_FIELDS

#: The ladder's rungs, so a step has a sign: easy -> hard is +2, hard -> easy is -2.
INTENSITY_RANK: dict[str, int] = {"easy": 0, "quality": 1, "hard": 2}

#: How a removal is marked on the trail — the write path stamps it (`tombstone_session`)
#: and the prediction scorer reads it; the only marker a tombstone carries.
TOMBSTONE_SUFFIX = "(removed)"

#: One put cuts several revision rows microseconds apart — the week row, then
#: each session — so "the week's first revision" means the last row of its first
#: WRITE: the rows sharing the earliest row's author and reason inside this span.
ONE_WRITE_SPAN = dt.timedelta(minutes=1)


def content_minutes(content: dict | None) -> float | None:
    """A revision's planned minutes: ``general_info.estimated_duration_minutes``,
    or the flat ``duration_minutes`` an ``other`` prescription carries."""
    prescription = (content or {}).get("prescription") or {}
    general = prescription.get("general_info") or {}
    value = general.get("estimated_duration_minutes", prescription.get("duration_minutes"))
    return float(value) if isinstance(value, (int, float)) else None


def content_intensity(content: dict | None) -> SessionIntensity | None:
    """A revision's rung on the easy / quality / hard ladder — the validator's own
    classification over the revision's content, or ``None`` when the content no
    longer validates against today's schema (an old revision is history, not a
    reason to fail a read)."""
    if not content:
        return None
    try:
        model = PlannedSession.model_validate(
            {k: v for k, v in revision_content(content).items() if k not in ("iso_week", "ordinal")})
    except ValidationError:
        return None
    return session_intensity(model)


def with_revision_derived(prescription: dict | None, revision: dict | None) -> dict | None:
    """A live row's prescription with its DERIVED values (``DERIVED_SESSION_FIELDS``) as
    its latest revision holds them.

    A write whose only difference from the stored row is a derived value stores the
    refreshed value quietly and cuts no revision (``traen.coach.derived``; the owner's
    ruling of 2026-10-02), so a row can carry derived values its revisions do not. A read
    that compares the row with its trail must ignore that difference, or a new anchor
    reads as a cut nobody authored. ``revision`` is that revision's content (``None``:
    the row as it is)."""
    if not isinstance(prescription, dict) or not isinstance(revision, dict):
        return prescription
    live = prescription.get("general_info")
    then = ((revision.get("prescription") or {}).get("general_info")) if isinstance(revision, dict) else None
    if not isinstance(live, dict):
        return prescription
    general = dict(live)
    for field in DERIVED_SESSION_FIELDS:
        if isinstance(then, dict) and field in then:
            general[field] = then[field]
        else:
            general.pop(field, None)
    return {**prescription, "general_info": general}


def marked_removed(revision: PlanRevision) -> bool:
    """Whether a revision's reason carries the tombstone suffix: the cheap first half of
    :func:`is_removal`, never the answer on its own (a caller's reason may end in it)."""
    return (revision.reason or "").endswith(TOMBSTONE_SUFFIX)


def same_session(a: dict | None, b: dict | None) -> bool:
    """Whether two revision-shaped contents are the same session as the write path judges it: equal,
    or different in derived values alone (``session_change.change_kind`` is not ``authored``; the
    owner's ruling of 2026-10-02 that a derived-only difference is no change, so the write path cuts
    no revision for it). ``a`` with ``b``'s derived values stands in for the re-derived baseline
    (:func:`with_revision_derived`), so the answer does not depend on today's anchors. The id and
    the ordinal (a place, not authored) are left aside; the week and the day are compared."""
    if a is None or b is None:
        return a is b
    a, b = ({k: v for k, v in c.items() if k not in ("id", "ordinal")} for c in (a, b))
    rederived = {**a, "prescription": with_revision_derived(a.get("prescription"), b)}
    return change_kind(a, b, rederived) != "authored"


def is_removal(revision: PlanRevision, before: PlanRevision | None) -> bool:
    """Whether a session revision is a removal, given the session's revision just before it
    (``None``: it has none). A removal's reason ends in the tombstone suffix AND its content is
    the session's last state, the same session as ``before`` (:func:`same_session`); the suffix
    alone is not enough, since a caller's own reason may end in it. The one rule every reader of
    a removal uses: the undo, ``plan_history``'s ``removed``, the session screen and drift."""
    return marked_removed(revision) and before is not None and same_session(
        revision_content(before.content), revision_content(revision.content))


def _aware(ts: str) -> dt.datetime:
    when = dt.datetime.fromisoformat(ts)
    return when if when.tzinfo else when.replace(tzinfo=dt.timezone.utc)


class SessionDrift(BaseModel):
    """One session's net change between the week's first write and now."""

    session_id: str
    title: str
    minutes_then: float | None = None
    minutes_now: float | None = None
    intensity_then: SessionIntensity | None = None
    intensity_now: SessionIntensity | None = None
    #: Where it was planned then, and where it is now.
    date_then: dt.date | None = None
    date_now: dt.date | None = None
    #: This session's revisions since the week was first written.
    revisions: int = 0
    #: Its latest revision's reason: why it is as it is now.
    reason: str | None = None

    @property
    def intensity_step(self) -> int | None:
        if self.intensity_then is None or self.intensity_now is None:
            return None
        return INTENSITY_RANK[self.intensity_now] - INTENSITY_RANK[self.intensity_then]


class SinceAuthored(BaseModel):
    """The week's drift since its first write — the trailer under a week table."""

    authored_at: str
    #: Revision rows (sessions and the week row) landed since the week was first written.
    revisions_since: int = 0
    changed: list[SessionDrift] = []
    #: "s_… (title, 60 min)" per session live at the first write and gone now.
    removed: list[str] = []
    added: list[str] = []


def _label(session_id: str, title: str | None, minutes: float | None) -> str:
    duration = f", {minutes:g} min" if minutes is not None else ""
    return f"{session_id} ({title or '?'}{duration})"


def _date_of(iso_week: str | None, day: str | None) -> dt.date | None:
    try:
        return session_date(str(iso_week), str(day))
    except (TypeError, ValueError):
        return None


def since_authored(s: Session, iso_week: str, live: list[PlanSession]) -> SinceAuthored | None:
    """The drift read for one week; ``None`` when the week has no revision trail."""
    revisions = s.execute(
        select(PlanRevision).where(
            ((PlanRevision.entity_kind == "week") & (PlanRevision.entity_id == iso_week))
            | ((PlanRevision.entity_kind == "session")
               & (PlanRevision.content["iso_week"].as_string() == iso_week))
        ).order_by(PlanRevision.id)
    ).scalars().all()
    if not revisions:
        return None

    # The moment the week was written: the last row of its first write. The rows are in
    # write order (their ids), which is what separates the first write from the next even
    # when two land in the same instant; the first write is the LEADING run of rows sharing
    # the first row's author and reason inside the span, so a later write with the same
    # reason never pulls an edit that landed in between into the baseline.
    first = revisions[0]
    first_write = list(takewhile(
        lambda r: r.author == first.author and r.reason == first.reason
        and _aware(r.ts) - _aware(first.ts) <= ONE_WRITE_SPAN,
        revisions,
    ))
    boundary = first_write[-1]
    moment = _aware(boundary.ts)

    baseline: dict[str, PlanRevision] = {}
    since: list[PlanRevision] = []
    latest: dict[str, PlanRevision] = {}  # each session's newest revision: its derived values
    #: Each session revision's one before it. A removal's content is the session's last state, so
    #: its week, so the revision it repeats is in this week's trail too.
    before: dict[int, PlanRevision | None] = {}
    for revision in revisions:
        if revision.entity_kind == "session":
            before[revision.id] = latest.get(revision.entity_id)
            latest[revision.entity_id] = revision
        if revision.id <= boundary.id:
            if revision.entity_kind == "session":
                baseline[revision.entity_id] = revision  # ordered, so the last one at the boundary wins
        else:
            since.append(revision)
    then = {sid: rev for sid, rev in baseline.items() if not is_removal(rev, before[rev.id])}
    now = {row.id: row for row in live}
    per_session = Counter(rev.entity_id for rev in since if rev.entity_kind == "session")

    def prescription_now(row: PlanSession) -> dict | None:
        last = latest.get(row.id)
        return with_revision_derived(row.prescription, last.content if last is not None else None)

    # A session gone from this week may be live in another: a move, not a removal.
    gone = [sid for sid in then if sid not in now]
    moved_to = {
        row.id: _date_of(row.iso_week, row.day)
        for row in s.execute(select(PlanSession).where(PlanSession.id.in_(gone))).scalars()
    } if gone else {}
    changed: list[SessionDrift] = []
    removed: list[str] = []
    for sid, rev in then.items():
        content = rev.content or {}
        if sid not in now:
            label = _label(sid, content.get("title"), content_minutes(content))
            if sid in moved_to:
                label += f" → moved to {_fmt_date(moved_to[sid])}"
            removed.append(label)
            continue
        row = now[sid]
        drift = SessionDrift(
            session_id=sid, title=row.title or content.get("title") or "?",
            minutes_then=content_minutes(content),
            minutes_now=content_minutes({"prescription": prescription_now(row)}),
            intensity_then=content_intensity(content),
            intensity_now=content_intensity({**session_of(row), "prescription": prescription_now(row)}),
            date_then=_date_of(content.get("iso_week"), content.get("day")), date_now=_date_of(row.iso_week, row.day),
            revisions=per_session.get(sid, 0),
            reason=latest[sid].reason if sid in latest else None,
        )
        if (drift.minutes_then, drift.intensity_then, drift.date_then) != (
            drift.minutes_now, drift.intensity_now, drift.date_now
        ):
            changed.append(drift)
    added = [
        _label(row.id, row.title, content_minutes({"prescription": prescription_now(row)}))
        for row in live if row.id not in then
    ]
    return SinceAuthored(
        authored_at=moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%MZ"),
        revisions_since=len(since), changed=changed, removed=removed, added=added,
    )


def _fmt_minutes(value: float | None) -> str:
    return "?" if value is None else f"{value:g}"


def _fmt_date(value: dt.date | None) -> str:
    return "?" if value is None else value.isoformat()


#: How much of a revision's reason the trailer quotes.
REASON_CHARS = 120


def changed_line(d: SessionDrift) -> str:
    """One changed session in one line — its net minutes, rung and date, how many revisions,
    and why: the line the CLI's week table prints and ``plan_week`` serves."""
    minutes = f"{_fmt_minutes(d.minutes_then)}→{_fmt_minutes(d.minutes_now)} min"
    if d.minutes_then is not None and d.minutes_now is not None:
        minutes += f" ({d.minutes_now - d.minutes_then:+g})"
    rung = f"{d.intensity_then or '?'}→{d.intensity_now or '?'}"
    if d.intensity_step:
        rung += f" ({d.intensity_step:+d})"
    moved = f"{_fmt_date(d.date_then)}→{_fmt_date(d.date_now)}"
    why = ""
    if d.reason:
        text = " ".join(d.reason.split())
        why = f"; why: {text[:REASON_CHARS]}{'…' if len(text) > REASON_CHARS else ''}"
    return f"{d.session_id}  {d.title[:32]}: {minutes}; {rung}; {moved}; {d.revisions} revision(s){why}"


class DriftSummary(BaseModel):
    """A week's drift as ``plan_week`` serves it (its ``since_authored``): when the week was
    first written, how many revisions landed since, one line per changed session
    (:func:`changed_line`) and the sessions removed and added since. An empty list is left
    out of the dump (``exclude_defaults``): nothing changed is said by its absence."""

    authored_at: str
    revisions_since: int
    changed: list[str] = []
    removed: list[str] = []
    added: list[str] = []


def summarize(drift: SinceAuthored) -> DriftSummary:
    return DriftSummary(
        authored_at=drift.authored_at, revisions_since=drift.revisions_since,
        changed=[changed_line(d) for d in drift.changed], removed=drift.removed, added=drift.added,
    )


