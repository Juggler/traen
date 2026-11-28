"""The running-shoe rules (WP45, D108; WP46 PR 1): the order of shoe types per kind of run, the tie and the warning.

Pure functions: no database row is read. Each rule is stated once, in ``traen.shoes.rules``'s docstring; these
tests hold the code to the reviewer's rows as written. The orders below are written out literally, never read
from the module, so the no-holes proof is not the module checking itself.
"""

from __future__ import annotations

import itertools
import re
import uuid

import pytest

from traen.enums import ShoeType
from traen.plan.schema import PlannedSession
from traen.schemas.plan_vocabulary import WORKOUT_TYPE_TABLE
from traen.shoes.rules import (
    RULE_LINES,
    WORKOUT_TYPE_ROWS,
    RuleRow,
    ShoeCandidate,
    pick_shoe,
    plain_rule_row,
    rule_line,
    warning_sentence,
)

_T = ShoeType

#: The approved table (WP46 proposal; science pre-review 1, every row approved as convention): kind of run →
#: the shoe types tried, in order. ``test`` has no order; track spikes appear on the track row only; ``other``
#: on none.
ORDERS: dict[RuleRow, tuple[ShoeType, ...]] = {
    RuleRow.RACE: (_T.RACE, _T.TEMPO, _T.DAILY, _T.MAX_CUSHION, _T.TRAIL),
    RuleRow.TRACK_INTERVALS: (_T.TRACK_SPIKES, _T.RACE, _T.TEMPO, _T.DAILY, _T.MAX_CUSHION, _T.TRAIL),
    RuleRow.FAST_INTERVALS: (_T.TEMPO, _T.RACE, _T.DAILY, _T.MAX_CUSHION, _T.TRAIL),
    RuleRow.TEMPO: (_T.TEMPO, _T.DAILY, _T.RACE, _T.MAX_CUSHION, _T.TRAIL),
    RuleRow.LONG_QUALITY: (_T.TEMPO, _T.DAILY, _T.RACE, _T.MAX_CUSHION, _T.TRAIL),
    RuleRow.LONG: (_T.DAILY, _T.MAX_CUSHION, _T.TEMPO, _T.RACE, _T.TRAIL),
    RuleRow.EASY: (_T.MAX_CUSHION, _T.DAILY, _T.TEMPO, _T.RACE, _T.TRAIL),
    RuleRow.HILLS_MIXED: (_T.DAILY, _T.TEMPO, _T.MAX_CUSHION, _T.RACE, _T.TRAIL),
    # WP46 PR 3: a run that fits no other kind, ranked as hills or mixed (science pre-review 2).
    RuleRow.GENERAL: (_T.DAILY, _T.TEMPO, _T.MAX_CUSHION, _T.RACE, _T.TRAIL),
    RuleRow.TRAIL: (_T.TRAIL, _T.DAILY, _T.MAX_CUSHION, _T.TEMPO, _T.RACE),
}
#: The six types a pick may name (``other`` never is, but for a test's continuity).
PICKABLE = (_T.RACE, _T.TRACK_SPIKES, _T.TEMPO, _T.DAILY, _T.MAX_CUSHION, _T.TRAIL)


def _shoe(shoe_type: ShoeType, *, km: float = 0.0, first: bool = False, n: int = 1) -> ShoeCandidate:
    return ShoeCandidate(id=uuid.UUID(int=n), shoe_type=shoe_type, first_choice=first, km=km)


# ── the order per kind of run (WP46) ─────────────────────────────────────────


@pytest.mark.parametrize("row", list(ORDERS), ids=lambda row: row.value)
def test_the_table_is_pinned_row_by_row(row):
    from traen.shoes.rules import SHOE_ORDER

    assert SHOE_ORDER[row] == ORDERS[row]


def test_the_table_has_a_row_for_every_kind_but_test():
    """``test`` keeps its own rule; ``only_shoe`` is a stored marker, never a kind (no longer written)."""
    from traen.shoes.rules import SHOE_ORDER

    assert set(SHOE_ORDER) == set(RuleRow) - {RuleRow.TEST, RuleRow.ONLY_SHOE}
    assert all(_T.OTHER not in order for order in SHOE_ORDER.values())
    assert [row for row, order in SHOE_ORDER.items() if _T.TRACK_SPIKES in order] == [RuleRow.TRACK_INTERVALS]


@pytest.mark.parametrize("row", list(ORDERS), ids=lambda row: row.value)
def test_each_step_of_each_order_is_taken_when_every_type_before_it_is_missing(row):
    order = ORDERS[row]
    for step in range(len(order)):
        owned = [_shoe(t, n=i + 1) for i, t in enumerate(reversed(order[step:]))]
        assert pick_shoe(row, owned).shoe_type == order[step], (row, step)


_SUBSETS = [frozenset(c) for k in range(len(PICKABLE) + 1) for c in itertools.combinations(PICKABLE, k)]


@pytest.mark.parametrize("with_other", [False, True], ids=["road-types", "with-an-other-shoe"])
@pytest.mark.parametrize("row", list(ORDERS), ids=lambda row: row.value)
def test_no_holes_every_set_of_shoes_gets_a_pick_exactly_when_the_kind_can_use_one(row, with_other):
    """The no-holes proof: every subset of the six pickable types (64), with and without an ``other`` shoe,
    picks for every kind but ``test`` exactly when the subset holds a type of that kind's order, and then the
    first such type."""
    for subset in _SUBSETS:
        shoes = [_shoe(t, n=i + 1) for i, t in enumerate(sorted(subset))]
        if with_other:
            shoes.append(_shoe(_T.OTHER, n=99, first=True))
        got = pick_shoe(row, shoes)
        expected = next((t for t in ORDERS[row] if t in subset), None)
        assert (got.shoe_type if got else None) == expected, (row, sorted(subset))


def test_with_only_track_spikes_only_the_track_row_picks():
    shoes = [_shoe(_T.TRACK_SPIKES, n=1), _shoe(_T.OTHER, n=2)]
    picked = {row for row in ORDERS if pick_shoe(row, shoes) is not None}
    assert picked == {RuleRow.TRACK_INTERVALS}


@pytest.mark.parametrize(("row", "picked"), [
    (RuleRow.EASY, _T.MAX_CUSHION),
    (RuleRow.LONG, _T.DAILY),
    (RuleRow.HILLS_MIXED, _T.DAILY),
    (RuleRow.GENERAL, _T.DAILY),
    (RuleRow.TEMPO, _T.DAILY),
    (RuleRow.LONG_QUALITY, _T.DAILY),
    (RuleRow.FAST_INTERVALS, _T.RACE),
    (RuleRow.TRACK_INTERVALS, _T.RACE),
    (RuleRow.RACE, _T.RACE),
    (RuleRow.TRAIL, _T.DAILY),
], ids=lambda value: getattr(value, "value", value))
def test_the_owners_set_daily_max_cushion_and_race(row, picked):
    shoes = [_shoe(_T.DAILY, n=1), _shoe(_T.MAX_CUSHION, n=2), _shoe(_T.RACE, n=3)]
    assert pick_shoe(row, shoes).shoe_type == picked


def test_the_owners_set_lines_mark_the_stand_ins():
    assert rule_line(RuleRow.EASY, _T.MAX_CUSHION) == "Easy run → max-cushion shoe"
    assert rule_line(RuleRow.TEMPO, _T.DAILY) == (
        "Tempo, threshold or fartlek → tempo shoe; you have none, so: daily shoe (stand-in)")
    assert rule_line(RuleRow.LONG_QUALITY, _T.DAILY) == (
        "Long run with quality → tempo shoe; you have none, so: daily shoe (stand-in)")
    assert rule_line(RuleRow.TRACK_INTERVALS, _T.RACE) == (
        "Track session → track spikes; you have none, so: race shoe (stand-in)")
    assert rule_line(RuleRow.TRAIL, _T.DAILY) == (
        "Trail run → trail shoe; you have none, so: daily shoe (a road shoe, stand-in)")


def test_a_lone_trail_shoe_gets_a_road_run_as_a_stand_in():
    lone = [_shoe(_T.TRAIL, n=1)]
    for row in ORDERS:
        assert pick_shoe(row, lone).shoe_type == _T.TRAIL, row
    assert rule_line(RuleRow.LONG, _T.TRAIL) == "Long run → daily shoe; you have none, so: trail shoe (stand-in)"


def test_a_lone_race_shoe_gets_an_easy_run_as_a_stand_in():
    assert pick_shoe(RuleRow.EASY, [_shoe(_T.RACE, n=1)]).shoe_type == _T.RACE
    assert rule_line(RuleRow.EASY, _T.RACE) == "Easy run → max-cushion shoe; you have none, so: race shoe (stand-in)"


def test_the_only_shoe_marker_picks_nothing_and_keeps_its_line():
    """``only_shoe`` is no longer written (WP46): a stored one is still read and its line still shown, but no
    pick is made from it (the sweep asks the model instead)."""
    for shoes in ([_shoe(_T.DAILY, n=1)], [_shoe(_T.DAILY, n=1), _shoe(_T.TEMPO, n=2)], []):
        assert pick_shoe(RuleRow.ONLY_SHOE, shoes) is None
    assert rule_line(RuleRow.ONLY_SHOE, _T.DAILY) == "Your only active shoe"


def test_the_rules_have_a_version():
    from traen.shoes.rules import RULES_VERSION

    assert isinstance(RULES_VERSION, int) and RULES_VERSION >= 2  # 1 was WP45's fallback chains


#: The pin: the rules' version and a digest of everything it stands for. A pick's outcome is decided by the
#: order table alone (rows in their order, each row's types in theirs); the tie rule's inputs are the shoes'
#: own fields, code and not data, and the lines decide no pick.
PINNED_RULES_VERSION = 3  # 2 was PR 1's table; 3 adds `general` (WP46 PR 3)
PINNED_TABLE_DIGEST = "bf4a83ac70e0710d5505d290158ce218c8cd1a913e3907679cf4fafe07344fdb"


def test_general_is_ordered_as_hills_or_mixed_and_has_its_line():
    from traen.shoes.rules import SHOE_ORDER, kind_label

    assert SHOE_ORDER[RuleRow.GENERAL] == SHOE_ORDER[RuleRow.HILLS_MIXED]
    assert RULE_LINES[RuleRow.GENERAL] == "General run → daily shoe"
    assert kind_label(RuleRow.GENERAL) == "General run"
    assert RuleRow.GENERAL.value == "general"


def test_the_rules_version_rises_with_the_table():
    import hashlib
    import json

    from traen.shoes.rules import RULES_VERSION, SHOE_ORDER

    table = [[row.value, [t.value for t in order]] for row, order in SHOE_ORDER.items()]
    digest = hashlib.sha256(json.dumps(table).encode("utf-8")).hexdigest()
    assert (RULES_VERSION, digest) == (PINNED_RULES_VERSION, PINNED_TABLE_DIGEST), (
        "The shoe table changed: raise RULES_VERSION in traen/shoes/rules.py and update this pin "
        f"(version {RULES_VERSION}, digest {digest}), because unconfirmed job picks are only re-made when the "
        "version changes.")


# ── the line beside a pick: every line it can produce (WP46, science pre-review 3 and 6) ──

#: Words no line beside a pick may hold (the reviewer's lists, pre-review 3 and 6).
LINE_BANNED = ("grip", "unsuitable", "protect", "risk", "wear", "faster", "better", "best", "right",
               "recommended", "suits", "lasts")
_EVERY_LINE = sorted({rule_line(row, picked) for row in RuleRow for picked in [*ShoeType, None]})


def test_the_line_scan_covers_every_kind_and_every_type():
    assert len(_EVERY_LINE) > len(RuleRow)


@pytest.mark.parametrize("line", _EVERY_LINE)
def test_no_line_holds_a_banned_word(line):
    words = set(re.findall(r"[a-z]+", line.lower()))
    assert not [w for w in LINE_BANNED if w in words or w in line.lower()]


@pytest.mark.parametrize("row", list(ORDERS), ids=lambda row: row.value)
def test_a_stand_in_says_so_and_the_first_type_does_not(row):
    head, *rest = ORDERS[row]
    assert rule_line(row, head) == RULE_LINES[row]
    for picked in rest:
        line = rule_line(row, picked)
        assert line.startswith(f"{RULE_LINES[row]}; you have none, so: ")
        assert line.endswith("(a road shoe, stand-in)" if row is RuleRow.TRAIL else "(stand-in)")


# ── the table ────────────────────────────────────────────────────────────────


def test_every_run_workout_type_maps_to_exactly_one_row():
    """A new run workout type without a row fails here (the reviewer's table test)."""
    assert set(WORKOUT_TYPE_ROWS) == set(WORKOUT_TYPE_TABLE["run"])
    assert all(isinstance(row, RuleRow) for row in WORKOUT_TYPE_ROWS.values())


@pytest.mark.parametrize(("workout_type", "row"), [
    ("race_prep", RuleRow.RACE),
    ("vo2max", RuleRow.FAST_INTERVALS),
    ("speed", RuleRow.FAST_INTERVALS),
    ("threshold", RuleRow.TEMPO),
    ("tempo", RuleRow.TEMPO),
    ("fartlek", RuleRow.TEMPO),
    ("long", RuleRow.LONG),
    ("easy", RuleRow.EASY),
    ("recovery", RuleRow.EASY),
    ("hills", RuleRow.HILLS_MIXED),
    ("mixed", RuleRow.HILLS_MIXED),
    ("test", RuleRow.TEST),
])
def test_each_workout_type_reads_the_reviewers_row(workout_type, row):
    assert WORKOUT_TYPE_ROWS[workout_type] is row


def test_every_row_has_one_line():
    assert set(RULE_LINES) == set(RuleRow)
    assert RULE_LINES[RuleRow.EASY] == "Easy run → max-cushion shoe"
    assert all(line and "\n" not in line for line in RULE_LINES.values())


def test_the_first_type_wins_over_its_stand_ins():
    shoes = [_shoe(ShoeType.TEMPO, n=1), _shoe(ShoeType.RACE, n=2)]
    assert pick_shoe(RuleRow.RACE, shoes).id == uuid.UUID(int=2)


def test_a_race_prep_session_with_no_race_shoe_gets_the_tempo_shoe():
    """The reviewer's example, end to end through the plain rule."""
    shoes = [_shoe(ShoeType.DAILY, n=1), _shoe(ShoeType.TEMPO, n=2)]
    assert pick_shoe(WORKOUT_TYPE_ROWS["race_prep"], shoes).shoe_type == ShoeType.TEMPO


@pytest.mark.parametrize("row", list(RuleRow))
def test_other_is_never_picked(row):
    shoes = [_shoe(ShoeType.OTHER, n=1, first=True)]
    assert pick_shoe(row, shoes, last_test_shoe_id=None) is None


def test_no_shoes_picks_nothing():
    assert pick_shoe(RuleRow.EASY, []) is None


# ── the tie ──────────────────────────────────────────────────────────────────


def test_the_first_choice_mark_decides_a_tie_whatever_the_distance():
    shoes = [_shoe(ShoeType.DAILY, km=10.0, n=1), _shoe(ShoeType.DAILY, km=900.0, first=True, n=2)]
    assert pick_shoe(RuleRow.LONG, shoes).id == uuid.UUID(int=2)


def test_without_a_mark_the_fewest_kilometres_decide():
    shoes = [_shoe(ShoeType.DAILY, km=300.0, n=1), _shoe(ShoeType.DAILY, km=120.5, n=2),
             _shoe(ShoeType.DAILY, km=480.0, n=3)]
    assert pick_shoe(RuleRow.LONG, shoes).id == uuid.UUID(int=2)


def test_an_exact_tie_is_decided_the_same_way_every_time():
    a, b = _shoe(ShoeType.DAILY, km=50.0, n=7), _shoe(ShoeType.DAILY, km=50.0, n=3)
    assert pick_shoe(RuleRow.LONG, [a, b]).id == pick_shoe(RuleRow.LONG, [b, a]).id == uuid.UUID(int=3)


def test_the_tie_rule_applies_inside_a_fallback_type():
    shoes = [_shoe(ShoeType.TEMPO, km=200.0, n=1), _shoe(ShoeType.TEMPO, km=20.0, n=2)]
    assert pick_shoe(RuleRow.RACE, shoes).id == uuid.UUID(int=2)


# ── the test row ─────────────────────────────────────────────────────────────


def test_a_test_takes_the_shoe_of_the_last_test():
    shoes = [_shoe(ShoeType.RACE, n=1), _shoe(ShoeType.DAILY, n=2, first=True)]
    assert pick_shoe(RuleRow.TEST, shoes, last_test_shoe_id=uuid.UUID(int=1)).id == uuid.UUID(int=1)


def test_a_test_with_no_earlier_test_picks_nothing():
    shoes = [_shoe(t, n=i + 1, first=True) for i, t in enumerate(ShoeType)]
    assert pick_shoe(RuleRow.TEST, shoes, last_test_shoe_id=None) is None


def test_a_test_whose_last_shoe_is_no_longer_active_picks_nothing():
    shoes = [_shoe(ShoeType.RACE, n=1)]
    assert pick_shoe(RuleRow.TEST, shoes, last_test_shoe_id=uuid.UUID(int=9)) is None


def test_the_last_test_shoe_is_read_by_the_test_row_only():
    shoes = [_shoe(ShoeType.RACE, n=1), _shoe(ShoeType.MAX_CUSHION, n=2)]
    assert pick_shoe(RuleRow.EASY, shoes, last_test_shoe_id=uuid.UUID(int=1)).id == uuid.UUID(int=2)


# ── the plain rule over a planned session ───────────────────────────────────


def _run(workout_type: str, *, effective: str | None = None, sport: str = "run") -> PlannedSession:
    general = {"title": "Run", "purpose": "a run", "workout_type": workout_type, "difficulty": 4}
    if effective is not None:
        general["effective_intensity"] = effective
    return PlannedSession.model_validate({
        "id": "s_0123abcd45", "day": "tue", "sport": sport, "title": "Run", "purpose": "a run",
        "prescription": {
            "description": "a run",
            "general_info": general,
            "session_structure": [{
                "type": "segment", "name": "Run", "intent": "work", "activity": "run",
                "prescription": {"mode": "time", "time_minutes": 40.0},
            }],
        },
    })


@pytest.mark.parametrize("workout_type", sorted(WORKOUT_TYPE_TABLE["run"]))
def test_the_plain_rule_reads_the_workout_type(workout_type):
    expected = WORKOUT_TYPE_ROWS[workout_type]
    assert plain_rule_row(_run(workout_type, effective="easy")) is expected


@pytest.mark.parametrize(("effective", "row"), [
    ("hard", RuleRow.LONG_QUALITY), ("quality", RuleRow.LONG_QUALITY), ("easy", RuleRow.LONG),
])
def test_a_long_run_with_quality_or_hard_effective_intensity_is_the_tempo_row(effective, row):
    assert plain_rule_row(_run("long", effective=effective)) is row


def test_the_plain_rule_never_names_track_or_trail():
    """No planned-session field states a track or a trail, so only the model (PR 3) can name those rows."""
    rows = {plain_rule_row(_run(t, effective=e))
            for t in WORKOUT_TYPE_TABLE["run"] for e in ("easy", "quality", "hard")}
    assert RuleRow.TRACK_INTERVALS not in rows and RuleRow.TRAIL not in rows


def test_a_run_with_no_run_workout_type_reads_general():
    """WP46 PR 3: where the plain rule read nothing for a run, it reads ``general``. A stored run whose
    ``general_info`` carries no workout type (the schema requires one today) is built unvalidated."""
    from types import SimpleNamespace

    bare = PlannedSession.model_construct(sport="run", prescription=SimpleNamespace(general_info=None))
    assert plain_rule_row(bare) is RuleRow.GENERAL
    unknown = PlannedSession.model_construct(
        sport="run", prescription=SimpleNamespace(general_info=SimpleNamespace(workout_type="jogging")))
    assert plain_rule_row(unknown) is RuleRow.GENERAL
    # The fixed rule on the plan's workout type is otherwise unchanged: no type reads `general`.
    assert RuleRow.GENERAL not in set(WORKOUT_TYPE_ROWS.values())


def test_a_session_that_is_not_a_run_has_no_row():
    ride = PlannedSession.model_validate({
        "id": "s_0123abcd46", "day": "tue", "sport": "bike", "title": "Ride", "purpose": "a ride",
        "prescription": {
            "description": "a ride",
            "general_info": {"title": "Ride", "purpose": "a ride", "workout_type": "endurance", "difficulty": 3},
            "session_structure": [{
                "type": "segment", "name": "Ride", "intent": "work", "activity": "ride",
                "prescription": {"mode": "time", "time_minutes": 60.0},
            }],
        },
    })
    assert plain_rule_row(ride) is None


# ── the warning ──────────────────────────────────────────────────────────────

#: A neutral name, so the banned-word scan reads the template and not the shoe's name.
NAME = "Blue pair"
BANNED = ("injur", "risk", "worn", "unsafe", "replace", "cushion")


def test_the_warning_is_exactly_the_template():
    assert warning_sentence(NAME, warn_at_km=600, km=612.4) == "Blue pair has reached 600 km, the limit you set."


def test_the_warning_holds_no_injury_or_wear_word():
    sentence = warning_sentence(NAME, warn_at_km=500, km=500.0).lower()
    assert not [word for word in BANNED if word in sentence]


@pytest.mark.parametrize(("warn_at", "km"), [(None, 5000.0), (600, 599.9), (600, 0.0)])
def test_no_warning_below_the_limit_or_without_one(warn_at, km):
    assert warning_sentence(NAME, warn_at_km=warn_at, km=km) is None


def test_the_limit_is_printed_as_entered():
    """The limit is a whole number of km as the athlete entered it: nothing rounds it (post-review Must 3)."""
    assert warning_sentence(NAME, warn_at_km=499, km=499.7) == "Blue pair has reached 499 km, the limit you set."


# ── the line names the shoe actually picked (post-review Must 4) ─────────────

@pytest.mark.parametrize(("row", "picked", "words"), [
    (row, picked, words)
    for row in ORDERS
    for picked, words in zip(ORDERS[row][1:], [
        {_T.RACE: "race shoe", _T.TEMPO: "tempo shoe", _T.DAILY: "daily shoe", _T.MAX_CUSHION: "max-cushion shoe",
         _T.TRAIL: "trail shoe"}[t] for t in ORDERS[row][1:]], strict=True)
])
def test_the_line_names_the_stand_in_type_picked(row, picked, words):
    suffix = " (a road shoe, stand-in)" if row is RuleRow.TRAIL else " (stand-in)"
    assert rule_line(row, picked) == f"{RULE_LINES[row]}; you have none, so: {words}{suffix}"
    assert pick_shoe(row, [_shoe(picked, n=1)]).shoe_type == picked  # the pick the line describes


def test_the_reviewers_example():
    assert rule_line(RuleRow.EASY, ShoeType.DAILY) == (
        "Easy run → max-cushion shoe; you have none, so: daily shoe (stand-in)")


@pytest.mark.parametrize("row", list(ORDERS))
def test_the_line_is_the_rows_own_when_the_first_type_is_picked(row):
    assert rule_line(row, ORDERS[row][0]) == RULE_LINES[row]


def test_a_tests_line_is_its_own_whatever_shoe_it_keeps():
    assert rule_line(RuleRow.TEST, ShoeType.OTHER) == RULE_LINES[RuleRow.TEST]


# ── the test row keeps an `other` shoe (post-review Should 2) ────────────────


def test_a_test_keeps_an_other_type_shoe_the_athlete_tested_in():
    shoes = [_shoe(ShoeType.OTHER, n=1), _shoe(ShoeType.DAILY, n=2, first=True)]
    assert pick_shoe(RuleRow.TEST, shoes, last_test_shoe_id=uuid.UUID(int=1)).id == uuid.UUID(int=1)
