"""Where the closed word list places an exercise (``traen.analytics.strength_catalogue``). Common gym names only."""

from __future__ import annotations

import pytest

from traen.analytics.strength_catalogue import kind_of


@pytest.mark.parametrize(("title", "movement", "body_part"), [
    ("Back squat", "squat", "lower"),
    ("Leg press", "squat", "lower"),
    ("Goblet squat", "squat", "lower"),
    ("Split squat, kettlebell at the chest", "single_leg", "lower"),
    ("Single-leg step-down (15 cm)", "single_leg", "lower"),
    ("Walking lunge", "single_leg", "lower"),
    ("Deadlift", "hinge", "lower"),
    ("Single-leg Romanian deadlift", "hinge", "lower"),
    ("Barbell hip thrust", "hinge", "lower"),
    ("Lying leg curl", "knee", "lower"),
    ("Bent-knee heel raise", "calf", "lower"),
    ("Tibialis-anterior raise", "ankle_foot", "lower"),
    ("Banded plantarflexion and inversion", "ankle_foot", "lower"),
    ("Clamshell, band above the knees", "hip", "lower"),
    ("Bench press", "push", "upper"),
    ("Overhead press", "push", "upper"),
    ("Push-up", "push", "upper"),
    ("Pull-up", "pull", "upper"),
    ("Bent-over row", "pull", "upper"),
    ("Biceps curl", "pull", "upper"),
    ("Side plank", "core", "core"),
    ("Dead bug", "core", "core"),
    ("Farmer's walk", "core", "core"),
    ("Calf massage", "mobility", "other"),
    ("Hip-flexor opener", "mobility", "other"),
    ("Something nobody named yet", "other", "other"),
])
def test_an_exercise_is_placed_by_its_name(title, movement, body_part):
    kind = kind_of(None, title)
    assert (kind.movement, kind.body_part, kind.warm_up) == (movement, body_part, False)


def test_the_id_places_an_exercise_its_name_does_not():
    assert kind_of("lb-back-squat", "Main lift A").movement == "squat"


def test_a_warm_up_is_known_by_its_id_or_its_name():
    assert kind_of("lb-back-squat-warmup", "Back squat").warm_up
    assert kind_of(None, "Bench press, warm-up sets").warm_up


@pytest.mark.parametrize(("title", "testable"), [
    ("Back squat", True), ("Deadlift", True), ("Bench press", True), ("Leg press", True), ("Bent-over row", True),
    ("Romanian deadlift", False), ("Split squat", False), ("Goblet squat", False), ("Dumbbell bench press", False),
    ("Single-leg press", False), ("Heel raise", False), ("Back squat, warm-up", False), ("Biceps curl", False),
])
def test_a_max_test_fits_the_large_lifts_done_on_both_sides(title, testable):
    assert kind_of(None, title).testable is testable
