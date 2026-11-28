"""The old season row's carry-over into the plan store (plan-store package 5, WORKLOG D166).

One athlete's ``plan_macro`` row, read once, becomes items the item write
(``traen.coach.items.write.put_items``) lands like any other: what the Profile showed from it
(``athlete_profile``), its availability windows' sport closures and its injury records. This module
builds the items and reads nothing else; ``traen plan carry-over`` writes them. It and the command
leave in a later PR, once production is read back; the row stays, dormant (``season-row-dormant``
names this module as its one reader outside the models, register_models and the migrations).

What is carried, each fact said by the athlete, ``relayed`` (the words are traen's fixed rendering,
not the athlete's), with the context :data:`CARRIED_CONTEXT`:

- **A declared value** per name of ``DECLARED_NAMES`` the profile holds (``dob`` is ``born_on``): a
  fact with ``declares``. A whole number stored as a float (``52.0``) is carried as the integer a
  whole-bpm field takes; a value still outside the format's bounds is not carried, and the counts
  name its field (``skipped_fields``), never its value.
- **A maximum heart rate** (``max_hr_run``, ``max_hr_bike``): a plain fact, no ``declares`` (a maximum
  HR is a threshold anchor, declared through the pipeline; science pre-review, Must 2). It creates no
  threshold candidate.
- **A window** that closes a sport: a fact with that ``window``; its hours are not carried (no reader
  reads them), nor its reason (the athlete's text, which the fact's quote would restate).
- **An injury**, only where the athlete has no episode at all: a fact naming its location and status,
  and an episode resting on it (site, onset as stored or "not stated", status kept; the next check
  and the current state "not stated"; ``loaded_by``, the return stage and the rest are not carried:
  the design's call 4).

Not carried: ``sex`` and ``name`` (``athletes.sex``, ``athletes.name`` are the records), ``sports`` (no
screen reads it), the goals, blocks, weekly hours and notes.

**The day.** A carried fact's ``said_on`` is the athlete's day of the first ``macro`` revision in
``plan_revisions`` whose content holds the value as it now stands, else "not stated"; never the row's
``updated_at``, which is the last write's day, not the value's (E-S127, E-S106, E-S115).

**Idempotent.** A fact whose quote a stored fact with :data:`CARRIED_CONTEXT` already says is not
built again, whatever that fact's status; an injury fact is the exception, matched to the stored one
by the write's own repeated-create rule, so a run whose episode write failed lands the episodes the
next time.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from traen.db.coach_models import PlanMacro, PlanRevision
from traen.db.plan_item_models import PlanItem
from traen.enums import SportName
from traen.schemas.plan_items import (
    DECLARED_NAMES,
    NOT_STATED,
    ItemPut,
    canonical,
    parse_item,
)
from traen.timezone import athlete_day_of_stamp

#: The reason every carried revision states.
CARRY_REASON = "Carried over from the old season profile (plan-store package 5)."
#: The context every carried fact states, and how a later run knows it.
CARRIED_CONTEXT = "Carried over from the old season profile."
#: The profile's field for each declared name, where it differs.
_PROFILE_FIELD = {"born_on": "dob"}
#: How each value reads in a carried fact's quote.
_QUOTE_LABEL = {
    "descriptor": "Descriptor", "born_on": "Born on", "height_cm": "Height", "weight_kg": "Weight",
    "resting_hr": "Resting HR", "hrv_ms": "HRV",
}
_QUOTE_UNIT = {"height_cm": " cm", "weight_kg": " kg", "resting_hr": " bpm", "hrv_ms": " ms"}
_MAX_HR = (("max_hr_run", "Max HR running"), ("max_hr_bike", "Max HR cycling"))
_SPORTS = frozenset(SportName.__args__)
#: An episode's site and onset as text are capped (a title, 120 characters).
_TEXT_MAX = 120


class CarryPlan(BaseModel):
    """What one athlete's carry-over writes: the facts (first write) and, per injury, its fact's index
    in ``facts`` and the episode's content without ``rests_on`` (second write, once the facts have
    ids). Counts only leave this module through :meth:`counts`."""

    model_config = ConfigDict(frozen=True)

    has_row: bool
    facts: list[dict]
    #: Per carried injury: the index of its fact in ``facts`` and the episode's content.
    episodes: list[tuple[int, dict]]
    declared: int = 0
    max_hr: int = 0
    windows: int = 0
    already: int = 0
    #: The field of each value not carried because the format refuses it (``resting_hr``, ``window``,
    #: ``injury``, …), never the value: what the dry run shows the operator before the run.
    skipped_fields: list[str] = []

    def counts(self) -> dict[str, int | list[str]]:
        return {
            "facts": len(self.facts), "declared": self.declared, "max_hr": self.max_hr, "windows": self.windows,
            "injuries": len(self.episodes), "already_carried": self.already, "skipped": len(self.skipped_fields),
            "skipped_fields": sorted(self.skipped_fields),
        }


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def _clip(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _TEXT_MAX else text[:_TEXT_MAX - 1] + "…"


def _holds(holds, content: dict) -> bool:
    try:
        return bool(holds(content))
    except (AttributeError, KeyError, TypeError):
        return False


def _first_day(revisions: list[tuple[dict, str]], holds) -> dt.date | str:
    """The athlete's day of the first revision of the final unbroken run of revisions that ``holds``
    the value as it now stands (walked newest first): a value changed and changed back dates from the
    change back, not its first appearance (E-S127). "not stated" when the newest revision does not
    hold it (the row moved without one) or there is none."""
    first: str | None = None
    for content, ts in reversed(revisions):
        if not _holds(holds, content):
            break
        first = ts
    return (athlete_day_of_stamp(first) or NOT_STATED) if first is not None else NOT_STATED


def _profile(content: Any) -> dict:
    profile = content.get("athlete_profile") if isinstance(content, dict) else None
    return profile if isinstance(profile, dict) else {}


def _fact(quote: str, said_on: dt.date | str, **extra: Any) -> dict:
    return {"kind": "fact", "status": "standing", "said_on": said_on, "said_by": "athlete", "relayed": True,
            "quote": quote, "context": CARRIED_CONTEXT, **extra}


def _valid(content: dict) -> bool:
    try:
        parse_item(content)
    except ValidationError:
        return False
    return True


def build(session: Session) -> CarryPlan:
    """The carry-over of the athlete in scope (row-level security): nothing when there is no row."""
    row = session.execute(select(PlanMacro)).scalar_one_or_none()
    if row is None:
        return CarryPlan(has_row=False, facts=[], episodes=[])
    revisions = [
        (content, ts) for content, ts in session.execute(
            select(PlanRevision.content, PlanRevision.ts)
            .where(PlanRevision.entity_kind == "macro").order_by(PlanRevision.revision, PlanRevision.id)
        ).all()
    ]
    carried = {
        quote for (quote,) in session.execute(
            select(PlanItem.content["quote"].astext)
            .where(PlanItem.kind == "fact", PlanItem.content["context"].astext == CARRIED_CONTEXT)
        ).all()
    }
    profile = row.athlete_profile if isinstance(row.athlete_profile, dict) else {}
    facts: list[dict] = []
    counts = {"declared": 0, "max_hr": 0, "windows": 0, "already": 0}
    skipped: list[str] = []

    def add(content: dict, counter: str, field: str) -> None:
        if content["quote"] in carried:
            counts["already"] += 1
        elif not _valid(content):
            skipped.append(field)
        else:
            facts.append(content)
            counts[counter] += 1

    for name in DECLARED_NAMES:
        field = _PROFILE_FIELD.get(name, name)
        value = profile.get(field)
        if value is None or value == "":
            continue
        shown = _number(value) if isinstance(value, int | float) else str(value)
        said_on = _first_day(revisions, lambda c, f=field, v=value: _profile(c).get(f) == v)
        # A whole number stored as a float is the integer a whole-bpm field takes (strict on int).
        carried_value = int(value) if isinstance(value, float) and value.is_integer() else value
        add(_fact(f"{_QUOTE_LABEL[name]}: {shown}{_QUOTE_UNIT.get(name, '')}", said_on,
                  declares={"name": name, "value": carried_value}), "declared", name)
    for field, label in _MAX_HR:
        value = profile.get(field)
        if isinstance(value, int | float) and not isinstance(value, bool):
            said_on = _first_day(revisions, lambda c, f=field, v=value: _profile(c).get(f) == v)
            add(_fact(f"{label}: {_number(value)} bpm", said_on), "max_hr", field)

    for window in row.availability_windows or []:
        if not isinstance(window, dict):
            continue
        sports = [s for s in window.get("unavailable_sports") or [] if s in _SPORTS]
        start, end = window.get("start_date"), window.get("end_date")
        if not sports or not start:
            if window.get("unavailable_sports"):
                skipped.append("window")
            continue
        key = (start, end, sorted(sports))

        def holds(c, key=key) -> bool:
            return any(isinstance(w, dict) and (w.get("start_date"), w.get("end_date"),
                                                sorted(w.get("unavailable_sports") or [])) == key
                       for w in (c.get("availability_windows") or []))

        add(_fact(f"Unavailable for {', '.join(sports)} from {start} to {end or 'further notice'}",
                  _first_day(revisions, holds),
                  window={"starts_on": start, "ends_on": end, "sports_closed": sports}), "windows", "window")

    episodes: list[tuple[int, dict]] = []
    has_episode = session.execute(select(exists().where(PlanItem.kind == "episode"))).scalar()
    if not has_episode:
        for injury in profile.get("injuries") or []:
            if not isinstance(injury, dict) or not injury.get("location") or injury.get("status") not in (
                    "active", "monitoring", "resolved"):
                skipped.append("injury")
                continue
            location, status = _clip(str(injury["location"])), injury["status"]
            onset = injury.get("onset")
            key = (injury.get("location"), status, onset)

            def holds(c, key=key) -> bool:
                return any(isinstance(i, dict) and (i.get("location"), i.get("status"), i.get("onset")) == key
                           for i in (_profile(c).get("injuries") or []))

            fact = _fact(f"Injury, {location}: {status}", _first_day(revisions, holds))
            episode = {
                "kind": "episode", "status": status, "episode_type": "injury", "site": location,
                "onset": _clip(str(onset)) if onset not in (None, "") else NOT_STATED,
                "next_check_on": NOT_STATED, "current_state": NOT_STATED,
                "closed_on": NOT_STATED if status == "resolved" else None,
                "rests_on": "i_000000000000",
            }
            if not _valid(fact) or not _valid(episode):
                skipped.append("injury")
                continue
            episodes.append((len(facts), {k: v for k, v in episode.items() if k != "rests_on"}))
            facts.append(fact)
    return CarryPlan(has_row=True, facts=facts, episodes=episodes, skipped_fields=skipped, **counts)


def item_put(content: dict) -> ItemPut:
    """One carried item as the write takes it: its canonical content as YAML (JSON is YAML), new."""
    item = parse_item(content)
    body = {k: v for k, v in canonical(item).items() if v is not None}
    return ItemPut(item_yaml=json.dumps(body, ensure_ascii=False), base_revision="new")


