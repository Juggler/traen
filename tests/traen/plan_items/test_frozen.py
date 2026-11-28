"""The frozen-past guard for items (``traen.coach.items.frozen.refusal``), as a pure function: per kind,
what is frozen and from when, and what may still change. Made-up content only."""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.plan_items.examples import MINIMAL
from traen.coach.items.frozen import refusal
from traen.schemas.plan_items import canonical, parse_item

TODAY = dt.date(2026, 11, 25)  # a Wednesday, 2026-W48


def _c(kind: str, **fields) -> dict:
    return canonical(parse_item({**MINIMAL[kind], **fields}))


@pytest.mark.parametrize("kind, fields, frozen", [
    ("week", {"week": "2026-W47"}, True),  # its Sunday, 11-22, is before today
    ("week", {"week": "2026-W48"}, False),
    ("phase", {"starts_on": "2026-10-26", "ends_on": "2026-11-22"}, True),
    ("phase", {"starts_on": "2026-10-26", "ends_on": "2026-11-29"}, False),
    ("goal", {"on": "2026-01-01"}, False),  # a past goal is no frozen kind
])
def test_a_create_of_the_past_needs_after_the_fact(kind, fields, frozen):
    after = _c(kind, **fields)
    assert (refusal(None, after, kind=kind, today=TODAY) is not None) is frozen
    assert refusal(None, _c(kind, **fields, after_the_fact=True), kind=kind, today=TODAY) is None


def test_an_unchanged_content_is_never_refused():
    week = _c("week", week="2026-W40")
    assert refusal(week, dict(week), kind="week", today=TODAY) is None


def test_a_week_is_judged_before_and_after():
    current, past = _c("week"), _c("week", week="2026-W47")
    assert refusal(past, {**past, "intent": "x"}, kind="week", today=TODAY)
    assert refusal(current, {**current, "intent": "x"}, kind="week", today=TODAY) is None
    assert refusal(current, past, kind="week", today=TODAY)  # moved into the past


@pytest.mark.parametrize("change, allowed", [
    ({"status": "superseded", "superseded_by": "i_bbbbbbbbbbb2"}, True),
    ({"status": "withdrawn"}, True),
    ({"context": "said at the clinic"}, True),
    ({"window": {"starts_on": "2026-11-20", "ends_on": None, "sports_closed": ["run"]}}, False),
    ({"quote": "other words"}, False),
])
def test_a_fact_changes_only_status_successor_and_context(change, allowed):
    before = _c("fact")
    assert (refusal(before, {**before, **change}, kind="fact", today=TODAY) is None) is allowed


def test_a_fact_never_returns_to_standing():
    superseded = _c("fact", status="superseded", superseded_by="i_bbbbbbbbbbb2")
    assert refusal(superseded, {**superseded, "status": "standing"}, kind="fact", today=TODAY)


def test_a_hypothesis_claim_is_sealed_and_a_closed_one_changes_in_nothing():
    open_ = _c("hypothesis")
    assert refusal(open_, {**open_, "claim": "x"}, kind="hypothesis", today=TODAY)
    assert refusal(open_, {**open_, "evidence": "more", "would_change": "y"}, kind="hypothesis", today=TODAY) is None
    closed = _c("hypothesis", status="refuted", outcome="made-up")
    assert refusal(closed, {**closed, "evidence": "more"}, kind="hypothesis", today=TODAY)


def test_a_closed_gate_changes_in_nothing():
    open_ = _c("gate")
    assert refusal(open_, {**open_, "title": "x"}, kind="gate", today=TODAY) is None
    passed = _c("gate", status="passed", evidence="made-up")
    assert refusal(passed, {**passed, "title": "x"}, kind="gate", today=TODAY)


def test_a_review_may_only_be_withdrawn():
    review = _c("review")
    assert refusal(review, {**review, "status": "withdrawn"}, kind="review", today=TODAY) is None
    assert refusal(review, {**review, "what_happened": "x"}, kind="review", today=TODAY)
    assert refusal(review, {**review, "status": "withdrawn", "on": "2026-11-24"}, kind="review", today=TODAY)
