"""The plan-items write as its tests call it: ``put`` runs ``put_items`` on the made-up clock (``CLOCK``,
``TODAY``) as the ``mcp`` author, ``refused`` asserts a refusal that moved nothing, and ``item_row`` /
``revisions`` / ``state`` read what was stored. Made-up content only; a row the write refuses to make is
seeded directly (``seed.py``)."""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
import yaml
from sqlalchemy import select

from tests.traen.plan_items.seed import digest
from traen.analytics import plan_measures as pm
from traen.coach.items.write import PlanItemsRefused, put_items
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.session import session_scope
from traen.schemas.plan_items import ItemPut

#: Wednesday 2026-11-25 (2026-W48), midday UTC.
CLOCK = dt.datetime(2026, 11, 25, 12, 0, tzinfo=dt.UTC)
TODAY = dt.date(2026, 11, 25)


def yaml_text(content: dict) -> str:
    return yaml.safe_dump(content, sort_keys=False, allow_unicode=True)


def put(engine, *items, reason: str = "made-up reason", confirm=(), expected_stamp=None, clock=CLOCK):
    puts = [ItemPut(item_yaml=content if isinstance(content, str) else yaml_text(content), base_revision=base)
            for content, base in items]
    with time_machine.travel(clock, tick=False):
        return put_items(engine, puts, reason=reason, author="mcp", stamp_measures=pm.stamp,
                         print_measure=pm.print_measure, confirm=confirm, expected_stamp=expected_stamp)


def new(content: dict) -> tuple[dict, str]:
    return content, "new"


def state(engine):
    with session_scope(engine) as s:
        return digest(s)


def refused(engine, *items, code: str, tool: str | None = None, **kwargs) -> str:
    """The call is refused with ``code``, the repair names ``tool``, and nothing moved."""
    before = state(engine)
    with pytest.raises(PlanItemsRefused) as caught:
        put(engine, *items, **kwargs)
    assert caught.value.code == code, caught.value.message
    assert caught.value.message.endswith("Nothing was written."), caught.value.message
    if tool is not None:
        assert f"{tool}(" in caught.value.message, caught.value.message
    assert state(engine) == before
    return caught.value.message


def create(engine, content: dict) -> tuple[str, str]:
    """Create one item; its id and token."""
    outcome = put(engine, new(content)).items[0]
    assert outcome.status == "created", outcome
    return outcome.id, outcome.base_revision


def item_row(engine, item_id: str) -> PlanItem:
    with session_scope(engine) as s:
        return s.execute(select(PlanItem).where(PlanItem.id == item_id)).scalar_one()


def revisions(engine, item_id: str) -> list[PlanItemRevision]:
    with session_scope(engine) as s:
        return s.execute(select(PlanItemRevision).where(PlanItemRevision.item_id == item_id)
                         .order_by(PlanItemRevision.revision)).scalars().all()

