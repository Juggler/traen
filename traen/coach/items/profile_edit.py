"""The athlete's own write of what they say of themselves, from their Profile (``traen.app.profile_api``).

A limit, a preference or equipment is an entry that is theirs whole (:data:`PROFILE`), written as ``entry_edit`` writes
one. Their day of birth, their height and a weight of today are values they state (:func:`state_values`): each is
stored as their own dated words, a ``fact`` that ``declares`` it, as a coach stores one they said, so the newest counts
wherever it was said (``traen.plan.items_read.declared_values``).
"""

from __future__ import annotations

from typing import Final

from sqlalchemy import Engine, select

from traen.coach.items.checks import born_before_today
from traen.coach.items.entry_edit import OwnKind
from traen.coach.items.own_edit import OwnEditRefused, land_own
from traen.coach.items.write import Landing, lock_items, new_item_id, stored_content
from traen.db.plan_item_models import PlanItem
from traen.db.session import session_scope
from traen.plan import profile_own
from traen.plan.items_read import declared_values
from traen.schemas.plan_items import PROFILE_OWN_FIELDS, parse_item
from traen.schemas.profile_edits import StatedValues
from traen.timezone import athlete_today

PROFILE: Final = OwnKind(
    kind="profile", fields=PROFILE_OWN_FIELDS, changed_fields=profile_own.changed_fields,
    before_change=lambda versions, today: profile_own.before_change(versions),
    reason=profile_own.reason, gone="This is no longer on your profile.")

#: What the change of each value the athlete states here is called.
_STATED: Final = {"born_on": "day of birth", "height_cm": "height", "weight_kg": "weight"}


def state_values(engine: Engine, values: StatedValues, *, author: str) -> None:
    """Record each value as what the athlete says of themselves today. One that already counts is not said again; a
    weight is a reading of its day, so the same weight on a later day is. A fact that states the value and nothing else
    is superseded by the new one; one that says more stays as it was said, and the newest of them counts."""
    with session_scope(engine) as session:
        lock_items(session)
        today = athlete_today()
        counts = declared_values(session)
        landings: list[Landing] = []
        stated: list[str] = []
        for name, value in values.model_dump(exclude_none=True).items():
            held = counts.get(name)
            if held is not None and held.value == value and (name != "weight_kg" or held.said_on == today):
                continue
            new_id = new_item_id()
            # Relayed: the value is the athlete's own, the sentence around it the app's.
            fact = parse_item({"kind": "fact", "status": "standing", "said_on": today.isoformat(), "said_by": "athlete",
                               "relayed": True, "quote": profile_own.value_said(name, value),
                               "declares": {"name": name, "value": value}, "context": "Entered on the Profile."})
            if born_before_today(fact, today=today) is not None:
                raise OwnEditRefused("VALUE_INVALID", "That day is still to come. Choose the day you were born.")
            landings.append(Landing(item_id=new_id, item=fact, exists=False))
            stated.append(_STATED[name])
            for row in session.scalars(select(PlanItem).where(
                    PlanItem.kind == "fact", PlanItem.status == "standing",
                    PlanItem.content["declares"]["name"].astext == name).order_by(PlanItem.id)):
                before = stored_content(row)
                if profile_own.says_only_a_value(before):
                    after = parse_item({**before, "id": row.id, "status": "superseded", "superseded_by": new_id})
                    landings.append(Landing(item_id=row.id, item=after, exists=True))
        if landings:
            land_own(session, *landings, why=f"Stated on the Profile: {', '.join(stated)}.", author=author, today=today)
