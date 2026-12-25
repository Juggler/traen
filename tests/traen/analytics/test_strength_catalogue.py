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
    ("Rack pull", "hinge", "lower"),
    ("Cable pull-through", "hinge", "lower"),
    ("Sled pull", "squat", "lower"),
    ("Seated soleus press", "calf", "lower"),
    ("Eccentric heel drop", "calf", "lower"),
    ("Slider hamstring curl", "knee", "lower"),
    ("Straight-leg raise", "hip", "lower"),
    ("Hanging leg raise", "core", "core"),
    ("Monster walk", "hip", "lower"),
    ("Towel curls", "ankle_foot", "lower"),
    ("Leg swings", "mobility", "other"),
    ("Reverse fly", "pull", "upper"),
    ("Hip-supported row", "pull", "upper"),
    ("Tricep pushdown", "push", "upper"),
    ("Copenhagen plank", "hip", "lower"),
    ("Toes to bar", "core", "core"),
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


def test_a_name_that_only_mentions_the_warm_up_is_the_main_work():
    assert not kind_of(None, "Bench press (after warm-up)").warm_up


@pytest.mark.parametrize("title", [
    "Back squat", "Front squat", "Smith machine squat", "Leg press", "Deadlift", "Trap-bar deadlift",
    "Barbell hip thrust", "Bench press", "Incline bench press", "Machine chest press", "Overhead press",
    "Lat pulldown", "Seated cable row",
])
def test_a_max_test_fits_a_two_sided_lift_on_a_bar_or_a_machine(title):
    kind = kind_of(None, title)
    assert kind.testable and kind.estimated


@pytest.mark.parametrize("title", [
    "Romanian deadlift", "Stiff-leg deadlift", "Suitcase deadlift", "Dumbbell bench press", "Bent-over row",
    "Biceps curl", "Leg extension", "Lying leg curl", "Straight-arm pulldown", "Arnold press", "Something new press",
])
def test_a_lift_can_have_an_estimate_and_no_test(title):
    """A name nobody thought of is refused a test, whatever word is in it."""
    kind = kind_of(None, title)
    assert kind.estimated and not kind.testable


@pytest.mark.parametrize("title", [
    "Split squat", "Single-leg press", "1-arm row", "Single-leg Romanian deadlift", "Goblet squat",
    "Kettlebell swing", "Jump squat", "Banded squat", "Squat hold", "Push-up", "Weighted pull-up", "Dip",
    "Inverted row", "Renegade row", "Band row", "Lateral raise", "Reverse fly", "Face pull", "Back extension",
    "Glute bridge", "Nordic curl", "Push press", "Power clean", "Sled push", "Heel raise", "Seated soleus press",
    "Back squat, warm-up", "Pallof press",
])
def test_the_curve_says_nothing_of_one_leg_the_body_or_a_light_implement(title):
    """E-S304: such a lift keeps its history and its best set, with no rep max and no test."""
    kind = kind_of(None, title)
    assert not kind.estimated and not kind.testable
