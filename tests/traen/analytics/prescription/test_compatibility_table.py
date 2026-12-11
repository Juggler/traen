"""The compatibility table: every workout type of every sport is listed, checkable or not
(session stimulus W1a)."""

from __future__ import annotations

from typing import get_args

import pytest

from traen.plan.prescriptions.bike import BikeGeneralInfo
from traen.plan.prescriptions.run import RunGeneralInfo
from traen.plan.prescriptions.swim import SwimGeneralInfo
from traen.schemas.plan_vocabulary import WORKOUT_TYPE_TABLE, workout_type_intent

_MODELS = {"run": RunGeneralInfo, "bike": BikeGeneralInfo, "swim": SwimGeneralInfo}


@pytest.mark.parametrize("sport", sorted(_MODELS))
def test_every_workout_type_of_every_sport_is_in_the_table(sport):
    declared = set(get_args(_MODELS[sport].model_fields["workout_type"].annotation))
    assert set(WORKOUT_TYPE_TABLE[sport]) == declared


def test_a_row_is_checkable_or_says_why_not():
    for sport, rows in WORKOUT_TYPE_TABLE.items():
        for workout_type, row in rows.items():
            assert (row.compatible is None) == (row.not_checkable is not None), (sport, workout_type)
            if row.compatible is not None:
                assert row.compatible, (sport, workout_type)


def test_the_doc_s_rows():
    """The alignment doc's W1 item 2 table, verbatim, but swim ``aerobic_endurance``, which also accepts the Tempo
    zone since WORKLOG D256 (E-S249)."""
    expected = {
        "run": {
            "recovery": {"recovery", "endurance"},
            "easy": {"recovery", "endurance"},
            "long": {"endurance", "mixed"},
            "tempo": {"tempo"},
            "threshold": {"threshold"},
            "vo2max": {"vo2max"},
            "speed": {"vo2max", "sprint"},
            "hills": None,
            "fartlek": None,
            "race_prep": None,
            "test": None,
            "mixed": None,
        },
        "bike": {
            "recovery": {"recovery", "endurance"},
            "endurance": {"recovery", "endurance"},
            "tempo": {"tempo"},
            "sweet_spot": {"tempo", "threshold"},
            "threshold": {"threshold"},
            "vo2max": {"vo2max"},
            "anaerobic": {"vo2max", "sprint"},
            "sprint": {"sprint", "vo2max"},
            "over_under": {"threshold", "vo2max", "mixed"},
            "skills": None,
            "race_prep": None,
            "test": None,
            "mixed": None,
        },
        "swim": {
            "recovery": {"recovery", "endurance"},
            "aerobic_endurance": {"endurance", "tempo"},
            "threshold_css": {"threshold"},
            "vo2_aerobic_power": {"vo2max"},
            "sprint_speed": {"sprint", "vo2max"},
            "race_pace": None,
            "drill": None,
            "open_water": None,
            "test": None,
            "mixed": None,
        },
    }
    got = {
        sport: {wt: (set(row.compatible) if row.compatible is not None else None) for wt, row in rows.items()}
        for sport, rows in WORKOUT_TYPE_TABLE.items()
    }
    assert got == expected


def test_a_type_the_table_lacks_has_no_row():
    assert workout_type_intent("run", "unknown_thing") is None
    assert workout_type_intent("strength", "lower") is None
    assert workout_type_intent("run", None) is None
    assert workout_type_intent("run", "") is None


def test_easy_intent_types():
    """The easy-intent types per sport (D245), pinned: ``_EASY_BESIDE`` admits a mixed or tempo
    reading for every sport, so a new row that accepts tempo must show up here, not silently join
    the easy population (D256 admits it for the swim's aerobic set alone, read as quality)."""
    from traen.schemas.plan_vocabulary import EASY_INTENT_TYPES

    assert {sport: set(types) for sport, types in EASY_INTENT_TYPES.items()} == {
        "run": {"easy", "long", "recovery"},
        "bike": {"endurance", "recovery"},
        "swim": {"aerobic_endurance", "recovery"},
    }
