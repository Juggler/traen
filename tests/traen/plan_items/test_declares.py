"""A fact's ``declares`` (plan-store package 5, WORKLOG D167): a profile value the athlete declared,
typed and bounded by name, read by the Profile (``traen.plan.items_read.declared_values``).

The bounds are the science pre-review's: resting HR whole bpm above 30 and below 120, weight 25-250
kg, height 100-250 cm, HRV 1-300 ms, a day of birth after 1900 and before today. A maximum heart rate
is no declared name: it is a threshold anchor (``declare_threshold``). Made-up values only.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
import yaml
from pydantic import ValidationError

from tests.traen.plan_items.examples import MINIMAL
from tests.traen.plan_items.seed import digest, seed_item
from traen.analytics import plan_measures as pm
from traen.coach.items.write import PlanItemsRefused, put_items
from traen.db.session import session_scope
from traen.plan.items_read import declared_values
from traen.schemas.plan_items import DECLARED_NAMES, ItemPut, parse_item

CLOCK = dt.datetime(2026, 11, 25, 12, 0, tzinfo=dt.UTC)


def _fact(**declares) -> dict:
    return {**MINIMAL["fact"], "id": "i_declares0001", "declares": declares}


def test_the_declared_names():
    assert DECLARED_NAMES == ("descriptor", "born_on", "height_cm", "weight_kg", "resting_hr", "hrv_ms")


@pytest.mark.parametrize(("name", "value", "stored"), [
    ("descriptor", "  Made-up triathlete ", "Made-up triathlete"),
    ("born_on", "1990-05-20", dt.date(1990, 5, 20)),
    ("height_cm", 172.5, 172.5),
    ("weight_kg", 68, 68.0),
    ("resting_hr", 48, 48),
    ("hrv_ms", 61.5, 61.5),
])
def test_each_name_takes_its_type(name, value, stored):
    item = parse_item(_fact(name=name, value=value))
    assert (item.declares.name, item.declares.value) == (name, stored)


@pytest.mark.parametrize(("name", "value"), [
    ("descriptor", ""), ("descriptor", "x" * 81),
    ("born_on", "1900-01-01"), ("born_on", "not a day"),
    ("height_cm", 99.9), ("height_cm", 250.1),
    ("weight_kg", 24.9), ("weight_kg", 250.1), ("weight_kg", float("nan")),
    ("resting_hr", 30), ("resting_hr", 120), ("resting_hr", 48.5), ("resting_hr", "48"),
    ("hrv_ms", 0.5), ("hrv_ms", 300.1),
    ("max_hr_run", 189), ("max_hr_bike", 181), ("sex", "Female"),
])
def test_a_value_out_of_its_type_or_bounds_is_refused(name, value):
    with pytest.raises(ValidationError):
        parse_item(_fact(name=name, value=value))


def test_a_fact_without_declares_is_unchanged():
    item = parse_item({**MINIMAL["fact"], "id": "i_declares0002"})
    assert item.declares is None
    assert item.quote == MINIMAL["fact"]["quote"]


def _put(engine, content: dict):
    put = ItemPut(item_yaml=yaml.safe_dump(content, sort_keys=False), base_revision="new")
    with time_machine.travel(CLOCK, tick=False):
        return put_items(engine, [put], reason="made-up reason", author="mcp", stamp_measures=pm.stamp,
                         print_measure=pm.print_measure)


@pytest.mark.parametrize("declares", [
    {"name": "max_hr_run", "value": 189},
    {"name": "born_on", "value": "2026-11-25"},  # today, in the athlete's day
    {"name": "born_on", "value": "2027-01-01"},
], ids=["max-hr", "born-today", "born-tomorrow-and-after"])
def test_the_write_refuses_a_max_hr_and_a_birth_not_in_the_past(engine, declares):
    with session_scope(engine) as s:
        before = digest(s)
    with pytest.raises(PlanItemsRefused) as caught:
        _put(engine, {**MINIMAL["fact"], "declares": declares})
    assert caught.value.code == "FORMAT", caught.value.message
    with session_scope(engine) as s:
        assert digest(s) == before


def test_the_write_lands_a_declared_weight(engine):
    out = _put(engine, {**MINIMAL["fact"], "declares": {"name": "weight_kg", "value": 68}})
    assert out.items[0].status == "created"
    with session_scope(engine) as s:
        assert declared_values(s)["weight_kg"].value == 68.0


def test_the_profile_reads_the_latest_said_on_per_name_undated_last(engine):
    def said(said_on: str, name: str, value: float, **extra) -> dict:
        return {**MINIMAL["fact"], "said_on": said_on, "declares": {"name": name, "value": value}, **extra}

    with session_scope(engine) as s:
        seed_item(s, "i_weight000001", said("2026-03-01", "weight_kg", 70))
        seed_item(s, "i_weight000002", said("2026-06-01", "weight_kg", 68))
        seed_item(s, "i_weight000003", said("not stated", "weight_kg", 90))
        seed_item(s, "i_weight000004", said("2026-09-01", "weight_kg", 99, status="withdrawn"))
        seed_item(s, "i_height000001", said("not stated", "height_cm", 172))
    with session_scope(engine) as s:
        declared = declared_values(s)
    assert (declared["weight_kg"].value, declared["weight_kg"].said_on) == (68.0, dt.date(2026, 6, 1))
    assert (declared["height_cm"].value, declared["height_cm"].said_on) == (172.0, None)


def test_a_same_day_correction_wins_by_the_later_fact_not_the_id(engine):
    """Two standing facts said the same day: the one created later is the value (ids are random)."""
    def said(kg: float) -> dict:
        return {**MINIMAL["fact"], "said_on": "2026-06-01", "declares": {"name": "weight_kg", "value": kg}}

    with session_scope(engine) as s:
        seed_item(s, "i_zzzzzzzzzzzz", said(70))
    with session_scope(engine) as s:
        seed_item(s, "i_aaaaaaaaaaaa", said(68))  # the correction, created later, with the smaller id
    with session_scope(engine) as s:
        assert declared_values(s)["weight_kg"].value == 68.0
