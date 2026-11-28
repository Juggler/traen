"""Reading standing commitments (gap 22) — separated from the writer on purpose.

`traen/coach/commitments.py` holds the WRITES, and `check_commitment_authorship`
allows only the CLI command (`traen/commands/commitments.py`) to import it. Every
reader in the system needs the commitments, and putting the reads in the writer's
module would mean allow-listing all of them, which would make the allow-list
meaningless.

So the split is the same one `plan/session_read.py` and `coach/write/` already make,
for the same reason: the interesting property is about who may WRITE.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.db.commitment_models import StandingCommitmentRow
from traen.plan.commitments import StandingCommitment


def to_model(row: StandingCommitmentRow) -> StandingCommitment:
    """One stored row as its Pydantic model."""
    return StandingCommitment.model_validate(
        {
            "id": row.id,
            "label": row.label,
            "sport": row.sport,
            "active_from": row.active_from,
            "active_to": row.active_to,
            "recurrence": row.recurrence,
            "expected": row.expected,
            "match_rule": row.match_rule,
            "load_basis": row.load_basis,
            "consumes_availability": row.consumes_availability,
            "note": row.note,
            "declared_at": row.declared_at,
        }
    )


def list_commitments(
    session: Session, *, include_ended: bool = True
) -> list[StandingCommitment]:
    """Every declared commitment, oldest first.

    `include_ended` defaults to TRUE, and that is the useful default rather than
    an oversight: a reader asking about a past window needs the commitment that
    was standing THEN. Callers wanting only what stands today filter by date,
    which `expand_occurrences` does for them anyway through `stands_on`.

    Memoized per request (the week summaries ask once per week); the
    `include_ended` filter is applied after the cache, so both shapes share
    the one read.
    """
    from traen.memo import memoized, tenant_key

    def _load_all() -> list[StandingCommitment]:
        rows = (
            session.execute(
                select(StandingCommitmentRow).order_by(
                    StandingCommitmentRow.active_from, StandingCommitmentRow.id
                )
            )
            .scalars()
            .all()
        )
        return [to_model(r) for r in rows]

    out = memoized(("standing_commitments", tenant_key()), _load_all)
    if not include_ended:
        out = [c for c in out if c.active_to is None]
    return out
