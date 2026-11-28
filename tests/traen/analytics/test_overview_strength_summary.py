"""The logged strength sets as the overview and the handoff print them."""

from __future__ import annotations

from traen.analytics.overview.sections_recent import strength_summary


def _set(title: str, status: str, **fields) -> dict:
    return {"title": title, "status": status, "side": "each_side", **fields}


def test_a_set_confirmed_as_prescribed_is_performed_not_skipped():
    """The 2026-10-10 review: three 'as prescribed' sets read '0 sets (3 skipped)'."""
    sets = [_set("Tibialis-anterior raise", "as_prescribed") for _ in range(3)]
    assert strength_summary(sets) == "Tibialis-anterior raise 3 sets as prescribed"


def test_entered_confirmed_and_skipped_sets_each_say_what_they_are():
    sets = [
        _set("Heel raise", "done", actual_reps=8, actual_load=28.0, load_unit="kg"),
        _set("Heel raise", "done", actual_reps=8, actual_load=28.0, load_unit="kg"),
        _set("Heel raise", "as_prescribed"),
        _set("Heel raise", "skipped"),
        _set("Step-down", "skipped"),
    ]
    assert strength_summary(sets) == (
        "Heel raise 2x8/side@28kg + 1 set as prescribed (1 skipped); Step-down 0 sets (1 skipped)"
    )
