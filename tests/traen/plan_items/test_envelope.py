"""What the item write derives for the columns (P2-FORMATS-SPEC §2.2): ``kind``, ``status``,
``is_open``, ``due_on`` and ``week_key``, for every kind and every status, both sides of each
conditional (open or closed; a date, "not stated" or "standing")."""

from __future__ import annotations

from datetime import date

import pytest

from tests.traen.plan_items.examples import MINIMAL
from traen.coach.items.write import Envelope, envelope_for
from traen.schemas import plan_items as pi

DAY = date(2026, 12, 1)

#: Per kind: the field that sets ``due_on`` (None: the kind is never due) and a value that is a date.
DUE_SOURCE: dict[str, str | None] = {
    "week": None, "goal": "on", "schedule": None, "profile": None, "phase": None, "rule": "review_on", "fact": None,
    "hypothesis": "check_on", "episode": "next_check_on", "review": None, "assessment": None, "note": None,
    "ask": "due_on",
}

#: What a closed status needs beside itself to parse.
CLOSING: dict[tuple[str, str], dict] = {
    ("goal", "done"): {},
    ("fact", "superseded"): {"superseded_by": "i_ccccccccccc3"},
    ("episode", "resolved"): {"closed_on": "2026-11-30"},
    ("ask", "answered"): {"answer": "better"},
}

CASES = [(kind, status) for kind, statuses in pi.STATUSES.items() for status in statuses]


def _item(kind: str, status: str, **changes):
    due = DUE_SOURCE[kind]
    content = {**MINIMAL[kind], "status": status, **CLOSING.get((kind, status), {})}
    if due is not None:
        content[due] = DAY.isoformat()
    return pi.parse_item({**content, **changes})


@pytest.mark.parametrize(("kind", "status"), CASES)
def test_every_kind_and_status(kind, status):
    envelope = envelope_for(_item(kind, status))
    is_open = status in pi.OPEN_STATUSES[kind]
    assert envelope == Envelope(
        kind=kind,
        status=status,
        is_open=is_open,
        due_on=DAY if is_open and DUE_SOURCE[kind] is not None else None,
        week_key="2026-W48" if kind == "week" else None,
    )


def test_the_open_statuses_named_in_the_specification():
    open_by_kind = {kind: {s for s in statuses if envelope_for(_item(kind, s)).is_open}
                    for kind, statuses in pi.STATUSES.items()}
    assert open_by_kind == {
        "week": {"set"}, "goal": {"planned"}, "schedule": {"standing"}, "profile": {"standing"}, "phase": {"set"},
        "rule": {"in_force"},
        "fact": {"standing"}, "hypothesis": {"open"}, "episode": {"active", "monitoring"}, "review": set(),
        "assessment": set(), "note": {"open"}, "ask": {"open"},
    }


@pytest.mark.parametrize(("kind", "field", "word"), [
    ("rule", "review_on", "not stated"),
    ("rule", "review_on", "standing"),
    ("hypothesis", "check_on", "not stated"),
    ("episode", "next_check_on", "not stated"),
])
def test_an_open_item_whose_due_field_is_a_word_is_never_due(kind, field, word):
    open_status = sorted(pi.OPEN_STATUSES[kind])[0]
    envelope = envelope_for(_item(kind, open_status, **{field: word}))
    assert envelope.is_open and envelope.due_on is None


def test_an_ask_with_no_due_day_is_open_and_never_due():
    content = {**MINIMAL["ask"]}
    envelope = envelope_for(pi.parse_item(content))
    assert envelope.is_open and envelope.due_on is None


def test_both_open_episode_statuses_are_due():
    for status in ("active", "monitoring"):
        assert envelope_for(_item("episode", status)).due_on == DAY


def test_a_week_keeps_its_key_when_withdrawn():
    # One week item per ISO week (uq_plan_item_week): withdrawing it does not free the week.
    assert envelope_for(_item("week", "withdrawn")).week_key == "2026-W48"


def test_a_past_week_stays_open():
    assert envelope_for(_item("week", "set", week="2020-W01")).is_open
