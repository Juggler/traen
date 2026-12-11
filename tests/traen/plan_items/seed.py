"""Test seeds for the plan store: items and their revisions inserted directly, and a digest of both tables.

The one route to a state the write refuses to make (a week already past, a phase already ended, a
closed verdict) other than moving the clock: the write itself has no override (P2-FORMATS-SPEC §4.3).
Made-up content only.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.coach.items.write import envelope_for
from traen.db.coach_models import new_write_id
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.schemas.plan_items import canonical, parse_item

SEED_AUTHOR = "test_seed"


def seed_item(session: Session, item_id: str, content: dict, *, revision: int = 1,
              write_id: str | None = None, reason: str = "seed") -> str:
    """One item at ``revision``, with that one revision row (no earlier ones), inserted as the write
    would store it: its envelope derived, its content canonical, no stamp. Returns the write id."""
    item = parse_item({**content, "id": item_id})
    envelope = envelope_for(item)
    stored = canonical(item)
    now = dt.datetime.now(dt.UTC)
    write_id = write_id or new_write_id()
    session.add(PlanItem(id=item_id, kind=envelope.kind, status=envelope.status, is_open=envelope.is_open,
                         due_on=envelope.due_on, week_key=envelope.week_key, revision=revision, content=stored,
                         created_at=now, updated_at=now))
    session.flush()
    session.add(PlanItemRevision(item_id=item_id, revision=revision, content=stored, author=SEED_AUTHOR,
                                 reason=reason, write_id=write_id, ts=now))
    session.flush()
    return write_id


def seed_stored(session: Session, item_id: str, content: dict, *, is_open: bool,
                due_on: dt.date | None = None) -> str:
    """An item as it was stored before its format changed (a retired kind, a value since dropped), with
    its one revision: raw, since no format parses it now. Returns the write id."""
    now = dt.datetime.now(dt.UTC)
    write_id = new_write_id()
    session.add(PlanItem(id=item_id, kind=content["kind"], status=content["status"], is_open=is_open,
                         due_on=due_on, revision=1, content=content, created_at=now, updated_at=now))
    session.flush()
    session.add(PlanItemRevision(item_id=item_id, revision=1, content=content, author=SEED_AUTHOR,
                                 reason="seed", write_id=write_id, ts=now))
    session.flush()
    return write_id


def seed_gate(session: Session, item_id: str, content: dict, *, due_on: dt.date | None = None) -> str:
    """A gate as one was stored before the kind was retired (WORKLOG D260): open while its status is."""
    is_open = content["status"] == "open"
    return seed_stored(session, item_id, content, is_open=is_open, due_on=due_on if is_open else None)


def digest(session: Session) -> tuple[int, int, str]:
    """The athlete's item count, revision count, and a SHA-256 over every row of both tables: what a
    refused write must leave alone."""
    items = session.execute(select(PlanItem).order_by(PlanItem.id)).scalars().all()
    revisions = session.execute(
        select(PlanItemRevision).order_by(PlanItemRevision.item_id, PlanItemRevision.revision)).scalars().all()
    rows = [[row.id, row.kind, row.status, row.is_open, str(row.due_on), row.week_key, row.revision, row.content,
             str(row.updated_at)] for row in items]
    rows += [[rev.item_id, rev.revision, rev.content, rev.author, rev.reason, rev.write_id, rev.reverts_write_id,
              rev.reason_links, rev.measures] for rev in revisions]
    text = json.dumps(rows, sort_keys=True, default=str)
    return len(items), len(revisions), hashlib.sha256(text.encode()).hexdigest()
