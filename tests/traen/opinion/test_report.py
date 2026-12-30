"""What code holds of a second opinion's points (``traen.opinion.report``): a point is material only where what it rests
on can be seen, at most one other way to coach is kept, and a point is withdrawn only for something new the reader
names. Invented points only."""

from __future__ import annotations

import pytest

from traen.opinion.report import MAX_CHARS, MAX_POINTS, SCHEMA, Answer, Point, Withdrawal, sift, withdraw

EMPTY = {"view": {"stands": "", "aim": "", "load": "", "key_sessions": "", "unknown": []}, "points": [],
         "withdrawn": [], "checked": [], "not_verified": []}


def point(**over) -> Point:
    base = {"weight": "material", "test": "limit", "about": "Two hard runs in week 2", "read": "rule i_made0up",
            "stake": "The rule is there for the calf.", "smallest_change": "Move one to the bike.",
            "watch": "Morning stiffness", "watch_by": "2027-01-20", "sport": "", "completed": "", "drafted": "",
            "direction": "", "theme": "", "grade": ""}
    return Point.model_validate({**base, **over})


DOSE = {"test": "dose", "sport": "run", "completed": "31 km a week over 6 weeks", "drafted": "52 km in week 1",
        "direction": "too_much"}
EVIDENCE = {"test": "evidence", "theme": "taper", "grade": "Moderate"}


@pytest.mark.parametrize(("over", "decision", "weight"), [
    ({}, "block", "material"),
    ({"watch": ""}, "block", "choice"),  # nothing would show who was right
    ({"test": "none"}, "block", "choice"),
    (DOSE, "block", "material"),
    ({**DOSE, "completed": ""}, "block", "choice"),  # a dose needs both figures
    ({**DOSE, "sport": ""}, "block", "choice"),
    ({**DOSE, "direction": "too_little"}, "block", "material"),
    ({**DOSE, "direction": "too_little"}, "return", "choice"),  # going easier than it could is a way to coach
    ({**DOSE, "direction": "too_little"}, "taper", "choice"),
    (EVIDENCE, "taper", "material"),
    ({**EVIDENCE, "grade": "Weak"}, "taper", "choice"),
    ({**EVIDENCE, "grade": "Disputed"}, "taper", "choice"),
    ({**EVIDENCE, "theme": "strength"}, "taper", "choice"),  # a theme it never opened
    ({"weight": "choice"}, "block", "choice"),
])
def test_a_point_is_material_only_where_its_ground_can_be_seen(over, decision, weight):
    (kept,) = sift([point(**over)], decision=decision, opened={"taper"})
    assert kept.weight == weight and (kept.test is not None) == (weight == "material")


def test_one_choice_at_most_and_the_readers_own_before_a_point_that_missed_its_test():
    kept = sift([point(watch="", about="missed"), point(weight="choice", test="none", about="own"),
                 point(weight="choice", test="none", about="second"), point(about="real")],
                decision="block", opened=set())
    assert [(p.n, p.weight, p.about) for p in kept] == [(1, "material", "real"), (2, "choice", "own")]


def test_a_point_that_names_nothing_is_left_out_and_long_ones_are_cut():
    kept = sift([point(about=""), point(read=""), *[point(read="word " * 400) for _ in range(MAX_POINTS + 2)]],
                decision="block", opened=set())
    assert len(kept) == MAX_POINTS and all(len(p.read) <= MAX_CHARS + 1 and p.read.endswith("…") for p in kept)


def test_a_day_that_does_not_read_is_no_day():
    (kept,) = sift([point(watch_by="in two weeks")], decision="block", opened=set())
    assert kept.watch_by is None and kept.weight == "material"


@pytest.mark.parametrize(("entry", "gone"), [
    ({"point": 1, "gives": "fact", "what": "The athlete said the calf rule ended"}, True),
    ({"point": 1, "gives": "", "what": "The coach argues well"}, False),
    ({"point": 1, "gives": "record", "what": ""}, False),
    ({"point": 7, "gives": "fact", "what": "Something else"}, False),
])
def test_a_point_is_withdrawn_only_for_something_new_that_is_named(entry, gone):
    (kept,) = withdraw(sift([point()], decision="block", opened=set()), [Withdrawal.model_validate(entry)])
    assert kept.stands is not gone and kept.weight == "material"


def test_the_schema_the_request_states_is_the_model_that_reads_the_answer():
    """Every object closed and every field required, as the API's structured output asks, and the names the same."""
    def held(stated: dict, read: dict, defs: dict) -> None:
        if "$ref" in read:
            read = defs[read["$ref"].rsplit("/", 1)[-1]]
        if stated["type"] == "object":
            assert stated["additionalProperties"] is False and stated["required"] == list(stated["properties"])
            assert list(stated["properties"]) == list(read["properties"])
            for name, inner in stated["properties"].items():
                held(inner, read["properties"][name], defs)
        elif stated["type"] == "array":
            held(stated["items"], read["items"], defs)
        elif "enum" in stated:
            assert stated["enum"] == read["enum"]

    full = Answer.model_json_schema()
    held(SCHEMA, full, full["$defs"])
    assert Answer.model_validate(EMPTY).points == []
