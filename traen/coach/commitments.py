"""The standing-commitment store — the ONLY module that writes one (gap 22).

THE GUARANTEE THIS MODULE EXISTS TO GIVE, stated at the strength it actually has
rather than one notch above:

> No write may originate from a coaching decision. A commitment is operator
> configuration (the MCP pivot's D1), and no published tool writes one.

`traen commitments` is the writer. `traen/coach/write/` (the plan write pipeline)
may not reach this module — `check_commitment_authorship`, transitively.

ENDED, NEVER DELETED. There is no delete function here and a test asserts the
absence. `end_commitment` sets `active_to`; the row survives, because it is the
record of what was standing when, and gap 3's dose module reading a window from
March needs last spring's commute to still exist.

THE READS LIVE IN `traen/plan/commitment_read.py`, not here. Every reader in the system needs
the commitments — the forecast, the audit, the week view, the dose — and putting
them in this module would mean allow-listing all of them, which would make the
allow-list mean nothing. The interesting property is about who may WRITE.

Tenancy is implicit — RLS scopes every statement from `app.athlete_id`. No query
here carries a `WHERE athlete_id`.
"""

from __future__ import annotations

import datetime as _dt
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.commitment_models import StandingCommitmentRow
from traen.plan.commitment_read import to_model as _to_model
from traen.plan.commitments import CommitmentSkip, StandingCommitment
from traen.timezone import athlete_today

_ID_PREFIX = "c_"


class CommitmentError(RuntimeError):
    """A refused commitment write — surfaces to the caller as a tool/CLI error."""


def new_commitment_id() -> str:
    """A fresh `c_` + 10 hex id.

    Minted once at creation and NEVER recovered from a natural key. Gap 20 keys
    an `AvailabilityWindow` on `(span, casefolded reason)` and warns in the same
    breath: "do not copy this key to an entity that is cited". A commitment id is
    cited by the activity override, and nothing here arrives as an id-less
    whole-document resubmission, so the pressure that forced gap 20's key never
    arises.
    """
    return f"{_ID_PREFIX}{secrets.token_hex(5)}"


def _row_for(session: Session, commitment_id: str) -> StandingCommitmentRow:
    row = session.execute(
        select(StandingCommitmentRow).where(StandingCommitmentRow.id == commitment_id)
    ).scalar_one_or_none()
    if row is None:
        raise CommitmentError(f"no standing commitment {commitment_id!r}")
    return row


def put_commitment(
    session: Session,
    commitment: StandingCommitment,
    *,
    today: _dt.date | None = None,
) -> StandingCommitment:
    """Create or replace one commitment. The athlete's own declaration.

    `declared_at` IS STAMPED ONCE AND NEVER REFRESHED. Gap 20 found that writing
    it only when blank let a brand-new declaration carrying an authored
    `declared_at: 2000-01-01` keep it, forging the one field that marks a
    retrofitted declaration; and refreshing it on every edit erases the same
    thing from the other side. So: an existing row's stamp is preserved verbatim
    and a new row is stamped with today, whatever the submission said.

    `today` is a parameter rather than a wall-clock call so a test can pin it.
    Unset, it is the day on the ATHLETE'S calendar: the athlete declared this, so
    the date it is stamped with is theirs, not the server's (#282).
    """
    stamp = (today or athlete_today()).isoformat()
    cid = commitment.id or new_commitment_id()

    existing = session.execute(
        select(StandingCommitmentRow).where(StandingCommitmentRow.id == cid)
    ).scalar_one_or_none()

    payload = commitment.model_dump(mode="json", exclude={"id", "declared_at"})
    # A skip carries its own stamp, on the same never-refreshed rule: adding one
    # today must not present last month's skips as declared today.
    recurrence = _stamp_new_skips(
        payload["recurrence"],
        previous=(existing.recurrence if existing is not None else None),
        stamp=stamp,
    )

    if existing is None:
        row = StandingCommitmentRow(
            id=cid,
            label=payload["label"],
            sport=payload["sport"],
            active_from=commitment.active_from,
            active_to=commitment.active_to,
            recurrence=recurrence,
            expected=payload["expected"],
            match_rule=payload["match_rule"],
            load_basis=payload["load_basis"],
            consumes_availability=payload["consumes_availability"],
            note=payload["note"],
            declared_at=stamp,
            revision=1,
        )
        session.add(row)
    else:
        existing.label = payload["label"]
        existing.sport = payload["sport"]
        existing.active_from = commitment.active_from
        existing.active_to = commitment.active_to
        existing.recurrence = recurrence
        existing.expected = payload["expected"]
        existing.match_rule = payload["match_rule"]
        existing.load_basis = payload["load_basis"]
        existing.consumes_availability = payload["consumes_availability"]
        existing.note = payload["note"]
        # declared_at deliberately untouched.
        existing.revision = (existing.revision or 1) + 1
        existing.updated_at = _dt.datetime.now(_dt.timezone.utc)
        row = existing

    session.flush()
    return _to_model(row)


def _skip_key(skip: dict) -> tuple:
    """A skip's identity WITHIN one commitment: the span plus its casefolded reason.

    Gap 20's natural key, and it is sound HERE for the reason it was sound there:
    nothing persists a citation to a skip. The reason is part of the key rather
    than the span alone precisely because overlaps are legal — "holiday" and
    "bike in the shop" may cover the same fortnight, and a span-only key would
    collapse them into one, which is the bug gap 20's review found (a valid macro
    became uneditable after its first write).
    """
    return (skip.get("start_date"), skip.get("end_date"), (skip.get("reason") or "").casefold())


def _stamp_new_skips(recurrence: dict, *, previous: dict | None, stamp: str) -> dict:
    """Carry each existing skip's `declared_at` forward; stamp only genuinely new ones."""
    prior = {
        _skip_key(s): s.get("declared_at")
        for s in ((previous or {}).get("skips") or [])
    }
    out = dict(recurrence)
    out["skips"] = [
        {**s, "declared_at": prior.get(_skip_key(s)) or stamp}
        for s in (recurrence.get("skips") or [])
    ]
    return out


def end_commitment(
    session: Session, commitment_id: str, *, on: _dt.date
) -> StandingCommitment:
    """Retire a commitment as of `on` (inclusive). THE ONLY WAY ONE GOES AWAY.

    There is no delete path in this module and a test asserts its absence:
    `feedback_never_delete_athlete_data` governs, and beyond that a deleted
    commitment silently rewrites what every past window looks like.
    """
    row = _row_for(session, commitment_id)
    if on < row.active_from:
        raise CommitmentError(
            f"cannot end {commitment_id} on {on} — it starts {row.active_from}. "
            "A commitment that never stood is a correction, not an ending."
        )
    row.active_to = on
    row.revision = (row.revision or 1) + 1
    row.updated_at = _dt.datetime.now(_dt.timezone.utc)
    session.flush()
    return _to_model(row)


def add_skip(
    session: Session,
    commitment_id: str,
    *,
    start_date: _dt.date,
    end_date: _dt.date,
    reason: str,
    today: _dt.date | None = None,
) -> StandingCommitment:
    """Declare a dated span where the commitment does not happen.

    This is also where a coaching RECOMMENDATION lands, and only ever by the
    athlete's hand: their Claude may say "taking the train Tue/Thu removes
    12 km of running", the athlete decides — but the calendar only moves when
    this is called. The coach's
    recommendation reaches the commitment through the athlete, never around them.
    """
    row = _row_for(session, commitment_id)
    skip = CommitmentSkip(
        start_date=start_date,
        end_date=end_date,
        reason=reason,
        declared_at=(today or athlete_today()).isoformat(),
    )
    recurrence = dict(row.recurrence)
    skips = list(recurrence.get("skips") or [])
    new = skip.model_dump(mode="json")
    if any(_skip_key(s) == _skip_key(new) for s in skips):
        raise CommitmentError(
            f"{commitment_id} already has a skip for {start_date}..{end_date} "
            f"reading {reason!r}"
        )
    skips.append(new)
    recurrence["skips"] = skips
    row.recurrence = recurrence
    row.revision = (row.revision or 1) + 1
    row.updated_at = _dt.datetime.now(_dt.timezone.utc)
    session.flush()
    return _to_model(row)


def clear_skip(
    session: Session,
    commitment_id: str,
    *,
    start_date: _dt.date,
    end_date: _dt.date,
    reason: str,
) -> StandingCommitment:
    """Remove one skip span. The clear half of set-then-clear.

    Gap 9 lost explicit nulls on three separate paths, each with a passing
    set-only test. A skip that can be added and not removed is the same defect in
    a different shape: the athlete's holiday gets cancelled and the commitment
    stays suppressed with nothing to un-suppress it.
    """
    row = _row_for(session, commitment_id)
    target = _skip_key(
        {"start_date": start_date.isoformat(), "end_date": end_date.isoformat(), "reason": reason}
    )
    recurrence = dict(row.recurrence)
    before = list(recurrence.get("skips") or [])
    after = [s for s in before if _skip_key(s) != target]
    if len(after) == len(before):
        raise CommitmentError(
            f"{commitment_id} has no skip for {start_date}..{end_date} reading {reason!r}"
        )
    recurrence["skips"] = after
    row.recurrence = recurrence
    row.revision = (row.revision or 1) + 1
    row.updated_at = _dt.datetime.now(_dt.timezone.utc)
    session.flush()
    return _to_model(row)
