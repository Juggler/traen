"""Which shoe for which run, and the athlete's pins (WP46 PR 2).

A pin is the athlete's statement "this shoe for every run of that kind": it wins over traen's order while its
shoe is active, ``test`` cannot be pinned, an ``other`` shoe can. Retiring a shoe ends its pins for good. The
table the card shows and the pick the sweep makes come from one function (``rules.shoe_for_kind``), and a pin
change re-makes only the unconfirmed job picks of runs not yet done, with no model call. The kind the model read
stays on a planned run when the athlete confirms or changes its shoe. Against the real database, on the clock of
``tests/traen/test_shoe_pick_job.py``.
"""

from __future__ import annotations

import uuid

import anyio
import pytest
import time_machine
from sqlalchemy import select

from tests.traen.shoe_fixtures import (
    NOW,
    SUBJECT,
    W42,
    W42_FOUR,
    _Client,
    _jobs,
    _never,
    _picks,
    _run_today,
    _seed,
    _session_pick,
    _shoe,
    _sweep,
)
from traen.coach.athlete import set_athlete_timezone
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.shoe_models import ShoePin
from traen.db.tenancy import provision_user
from traen.enums import ShoeType
from traen.shoes import rules
from traen.shoes.pick_job import ShoePickRegistry
from traen.shoes.rules import RuleRow, ShoeCandidate, shoe_for_kind
from traen.shoes.store import (
    ShoeChanges,
    ShoeRefusal,
    ShoeSource,
    list_shoes,
    run_shoes,
    set_pin,
    set_session_shoe,
    shoe_totals,
    shoes_fingerprint,
    shoes_fingerprint_of,
    update_shoe,
)

pytestmark = pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)


@pytest.fixture(autouse=True)
def _midday():
    with time_machine.travel(NOW, tick=False):
        yield


@pytest.fixture
def athlete():
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
    return athlete_id


# ── the pure rule ───────────────────────────────────────────────────────────


def _candidate(shoe_type: ShoeType, n: int) -> ShoeCandidate:
    return ShoeCandidate(id=uuid.UUID(int=n), shoe_type=shoe_type, first_choice=False, km=0.0)


DAILY, CUSHION, RACE, OTHER = (_candidate(ShoeType.DAILY, 1), _candidate(ShoeType.MAX_CUSHION, 2),
                               _candidate(ShoeType.RACE, 3), _candidate(ShoeType.OTHER, 4))
SHOES = [DAILY, CUSHION, RACE, OTHER]


def test_a_pin_wins_over_the_order():
    assert shoe_for_kind(RuleRow.EASY, SHOES, {}) == CUSHION
    assert shoe_for_kind(RuleRow.EASY, SHOES, {RuleRow.EASY: RACE.id}) == RACE
    # Only its own kind: the long run keeps the order.
    assert shoe_for_kind(RuleRow.LONG, SHOES, {RuleRow.EASY: RACE.id}) == DAILY


def test_an_other_shoe_can_be_pinned():
    assert shoe_for_kind(RuleRow.TEMPO, SHOES, {RuleRow.TEMPO: OTHER.id}) == OTHER


def test_a_pin_whose_shoe_is_not_active_falls_back_to_the_order():
    assert shoe_for_kind(RuleRow.EASY, [DAILY], {RuleRow.EASY: CUSHION.id}) == DAILY


def test_a_pin_never_changes_the_order_itself():
    before = dict(rules.SHOE_ORDER)
    shoe_for_kind(RuleRow.EASY, SHOES, {RuleRow.EASY: RACE.id})
    assert dict(rules.SHOE_ORDER) == before and rules.RULES_VERSION == 3


def test_the_test_row_ignores_pins_and_keeps_the_last_tests_shoe():
    assert shoe_for_kind(RuleRow.TEST, SHOES, {RuleRow.TEST: RACE.id}, last_test_shoe_id=DAILY.id) == DAILY
    assert shoe_for_kind(RuleRow.TEST, SHOES, {RuleRow.TEST: RACE.id}) is None


# ── the store: setting, replacing, removing, retiring ──────────────────────


def _pins(athlete_id) -> list[tuple]:
    with use_athlete(athlete_id), open_session() as s:
        return [(p.rule_row, p.shoe_id, p.ended_at is not None, p.end_reason)
                for p in s.execute(select(ShoePin).order_by(ShoePin.set_at, ShoePin.id)).scalars()]


def _pin(athlete_id, kind: str, shoe_id) -> None:
    with use_athlete(athlete_id), open_session() as s:
        set_pin(s, kind, shoe_id)


def _table(athlete_id) -> dict[str, dict]:
    with use_athlete(athlete_id), open_session() as s:
        return {row.kind: row.model_dump(mode="json") for row in list_shoes(s).table}


def test_test_cannot_be_pinned(athlete):
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    for kind in ("test", "only_shoe"):
        with pytest.raises(ShoeRefusal) as refused, use_athlete(athlete), open_session() as s:
            set_pin(s, kind, daily)
        assert refused.value.code == "TEST_NOT_PINNED" and str(refused.value)
    with pytest.raises(ShoeRefusal) as unknown, use_athlete(athlete), open_session() as s:
        set_pin(s, "sprint", daily)
    assert unknown.value.code == "NO_SUCH_KIND"
    assert _pins(athlete) == []


def test_a_retired_or_unknown_shoe_cannot_be_pinned(athlete):
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    with use_athlete(athlete), open_session() as s:
        update_shoe(s, daily, ShoeChanges(retired=True))
    with pytest.raises(ShoeRefusal) as retired, use_athlete(athlete), open_session() as s:
        set_pin(s, "easy", daily)
    assert retired.value.code == "SHOE_RETIRED"
    with pytest.raises(ShoeRefusal) as unknown, use_athlete(athlete), open_session() as s:
        set_pin(s, "easy", uuid.UUID(int=0xBAD))
    assert unknown.value.code == "NO_SUCH_SHOE"


def test_replacing_and_removing_a_pin_end_it_and_never_delete_it(athlete):
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    race = _shoe(athlete, "Fast pair", ShoeType.RACE)
    _pin(athlete, "easy", race)
    _pin(athlete, "easy", race)  # the same pin again changes nothing
    _pin(athlete, "easy", daily)
    _pin(athlete, "easy", None)
    _pin(athlete, "easy", None)  # nothing open: nothing to end
    assert _pins(athlete) == [("easy", race, True, "replaced"), ("easy", daily, True, "removed")]


def test_the_table_has_every_kind_and_a_pin_marks_its_row(athlete):
    _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    race = _shoe(athlete, "Fast pair", ShoeType.RACE)
    _pin(athlete, "easy", race)
    table = _table(athlete)
    assert list(table) == ["race", "track_intervals", "fast_intervals", "tempo", "long_quality", "long", "easy",
                           "hills_mixed", "general", "trail", "test"]
    assert table["easy"] == {"kind": "easy", "label": "Easy run", "shoe": table["easy"]["shoe"], "set_by_you": True,
                             "stand_in": None, "retired_note": None, "sentence": None}
    assert table["easy"]["shoe"]["id"] == str(race)
    assert (table["long"]["shoe"]["name"], table["long"]["set_by_you"], table["long"]["stand_in"]) == (
        "Grey pair", False, None)
    assert table["tempo"]["stand_in"] == "Stand-in: you have no active tempo shoe"
    assert table["trail"]["stand_in"] == "Stand-in: you have no active trail shoe (a road shoe)"
    assert (table["test"]["shoe"], table["test"]["sentence"]) == (
        None, "The shoe of your last test of the same kind, if you chose or confirmed it; else you pick.")
    assert [table[k]["label"] for k in table] == [rules.RULE_LINES[RuleRow(k)].split(" → ")[0] for k in table]
    assert cushion  # owned, so not a stand-in where it is first: the easy row is pinned instead


def test_a_row_with_no_shoe_that_can_stand_in_is_empty(athlete):
    _shoe(athlete, "Spike pair", ShoeType.TRACK_SPIKES)
    table = _table(athlete)
    assert table["track_intervals"]["shoe"]["name"] == "Spike pair"
    assert (table["easy"]["shoe"], table["easy"]["stand_in"], table["easy"]["set_by_you"]) == (None, None, False)


def test_retiring_a_shoe_ends_its_pins_and_bringing_it_back_revives_nothing(athlete):
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    race = _shoe(athlete, "Fast pair", ShoeType.RACE)
    _pin(athlete, "easy", race)
    _pin(athlete, "long", race)
    with use_athlete(athlete), open_session() as s:
        update_shoe(s, race, ShoeChanges(retired=True))
    assert _pins(athlete) == [("easy", race, True, "retired"), ("long", race, True, "retired")]
    table = _table(athlete)
    assert (table["easy"]["shoe"]["name"], table["easy"]["set_by_you"]) == ("Soft pair", False)
    assert table["easy"]["retired_note"] == table["long"]["retired_note"] == "Changed: Fast pair retired"
    assert table["long"]["shoe"]["id"] == str(daily)
    # A new pin on the row clears the note: its last pin is no longer the retired one.
    _pin(athlete, "long", daily)
    assert _table(athlete)["long"]["retired_note"] is None

    with use_athlete(athlete), open_session() as s:
        update_shoe(s, race, ShoeChanges(retired=False))
    assert [p[2] for p in _pins(athlete)] == [True, True, False]  # not revived
    table = _table(athlete)
    assert (table["easy"]["shoe"]["name"], table["easy"]["set_by_you"]) == ("Soft pair", False)
    # I-5: the shoe is back, so the row no longer says it was retired.
    assert table["easy"]["retired_note"] is None


def test_the_fingerprint_with_no_pin_is_pr1s_and_an_open_pin_moves_it(athlete):
    """With no pin the fingerprint is byte-identical to PR 1's, so a deploy hides no pick; an open pin moves it,
    an ended one does not."""
    import hashlib
    import json

    from traen.db.shoe_models import Shoe

    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    with use_athlete(athlete), open_session() as s:
        shoes = list(s.execute(select(Shoe)).scalars())
        pr1 = hashlib.sha256(json.dumps({"rules": rules.RULES_VERSION, "shoes": [
            (str(daily), "daily", False)]}).encode("utf-8")).hexdigest()
        assert shoes_fingerprint_of(shoes) == pr1 == shoes_fingerprint(s)
    _pin(athlete, "easy", daily)
    with use_athlete(athlete), open_session() as s:
        pinned = shoes_fingerprint(s)
    assert pinned != pr1
    _pin(athlete, "easy", None)
    with use_athlete(athlete), open_session() as s:
        assert shoes_fingerprint(s) == pr1


# ── the sweep picks through the same function ───────────────────────────────


def test_a_pin_changes_both_the_table_and_the_sweeps_pick(athlete):
    _seed(athlete, W42)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    race = _shoe(athlete, "Fast pair", ShoeType.RACE)
    _pin(athlete, "easy", race)
    _sweep(_Client(lambda request: "easy"))
    assert _picks(athlete)["s_today00042"][:3] == (race, "job", "easy")
    assert _table(athlete)["easy"]["shoe"]["id"] == str(race)


def test_setting_replacing_and_removing_a_pin_remakes_only_unconfirmed_job_picks(athlete):
    _seed(athlete, W42_FOUR)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    race = _shoe(athlete, "Fast pair", ShoeType.RACE)
    _sweep(_Client(lambda request: "easy"))
    assert {p[:3] for p in _picks(athlete).values()} == {(cushion, "job", "easy")}
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_thu0000042", cushion)  # confirmed
        set_session_shoe(s, "s_fri0000042", None)  # the athlete's "none"
        set_session_shoe(s, "s_sat0000042", daily)  # the athlete's own pick
    athletes_own = {k: v for k, v in _picks(athlete).items() if k != "s_today00042"}

    for pinned, expected in ((race, race), (daily, daily), (None, cushion)):
        _pin(athlete, "easy", pinned)
        client = _Client(_never)
        _sweep(client)
        assert client.calls == []
        assert _picks(athlete)["s_today00042"][:3] == (expected, "job", "easy")
        assert _session_pick(athlete, "s_today00042") == (expected, "job", "easy")  # shown, made under the pin
        assert {k: v for k, v in _picks(athlete).items() if k != "s_today00042"} == athletes_own


def test_a_run_done_before_a_pin_keeps_its_job_picked_shoe_and_its_kilometres(athlete):
    _seed(athlete, W42)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    race = _shoe(athlete, "Fast pair", ShoeType.RACE)
    _sweep(_Client(lambda request: "easy"))
    key = _run_today(athlete)  # done in the job-picked max-cushion shoe
    before = _picks(athlete)["s_today00042"]
    assert before[:3] == (cushion, "job", "easy")

    _pin(athlete, "easy", race)
    client = _Client(_never)
    _sweep(client)
    assert client.calls == [] and _picks(athlete)["s_today00042"] == before
    with use_athlete(athlete), open_session() as s:
        run = next(r for r in run_shoes(s) if r.activity_key == key)
        totals = shoe_totals(s)
    assert (run.shoe_id, run.source) == (cushion, ShoeSource.SESSION_JOB)
    assert totals.shoes[cushion].runs == 1 and totals.shoes[cushion].km == pytest.approx(run.distance_km)
    assert totals.shoes[race].runs == 0


def test_a_pin_on_an_other_shoe_is_picked_when_it_is_the_only_shoe(athlete):
    _seed(athlete, W42)
    garden = _shoe(athlete, "Garden pair", ShoeType.OTHER)
    _sweep(_Client(_never))  # only an `other` shoe and no pin: nothing happens
    assert _picks(athlete) == {} and _jobs(athlete) == []
    _pin(athlete, "easy", garden)
    _sweep(_Client(lambda request: "easy"))
    assert _picks(athlete)["s_today00042"][:3] == (garden, "job", "easy")


def test_a_no_shoe_run_is_picked_with_no_call_when_a_pin_gives_its_kind_a_shoe(athlete):
    """A lone pair of spikes leaves an easy run ``no_shoe``; pinning the spikes on the easy row picks it, with
    no call, and not only at a process start."""
    registry = ShoePickRegistry(client=_Client(lambda request: "easy"))
    _seed(athlete, W42)
    spikes = _shoe(athlete, "Spike pair", ShoeType.TRACK_SPIKES)
    anyio.run(registry.sweep_once)
    assert _picks(athlete) == {}
    assert [(j.outcome, j.rule_row) for j in _jobs(athlete)] == [("no_shoe", "easy")]

    _pin(athlete, "easy", spikes)
    registry._client = _Client(_never)
    anyio.run(registry.sweep_once)
    assert _picks(athlete)["s_today00042"][:3] == (spikes, "job", "easy")


def test_a_pick_from_a_pin_has_the_set_by_you_line_and_never_you_have_none(athlete, monkeypatch):
    from fastapi.testclient import TestClient

    from traen.app.server import build_app

    _seed(athlete, W42)
    _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    race = _shoe(athlete, "Fast pair", ShoeType.RACE)
    _pin(athlete, "easy", race)
    _sweep(_Client(lambda request: "easy"))
    monkeypatch.setenv("DEV_SUBJECT", SUBJECT)
    with TestClient(build_app()) as web:
        shown = web.get("/api/plan/sessions/s_today00042").json()["shoe"]
    assert (shown["shoe"]["name"], shown["chosen_by"]) == ("Fast pair", "job")
    assert shown["rule_line"] == "Easy run: set by you"
    assert (shown["kind"], shown["kind_label"]) == ("easy", "Easy run")


# ── the kind stays on a pick ────────────────────────────────────────────────


def test_the_kind_survives_a_confirm_and_a_change(athlete):
    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    cushion = _shoe(athlete, "Soft pair", ShoeType.MAX_CUSHION)
    _sweep(_Client(lambda request: "easy"))
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_today00042", cushion)  # confirm
    assert _picks(athlete)["s_today00042"][:3] == (cushion, "athlete", "easy")
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_today00042", daily)  # change
    assert _picks(athlete)["s_today00042"][:3] == (daily, "athlete", "easy")
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_today00042", None)  # "none"
    assert _picks(athlete)["s_today00042"][:3] == (None, "athlete", "easy")


def test_a_run_whose_kind_was_never_read_has_none(athlete):
    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_today00042", daily)  # before any job pick
    assert _picks(athlete)["s_today00042"][:3] == (daily, "athlete", None)


def test_a_kind_read_for_other_content_is_not_kept(athlete):
    from tests.traen.shoe_fixtures import _repurpose

    _seed(athlete, W42)
    daily = _shoe(athlete, "Grey pair", ShoeType.DAILY)
    _sweep(_Client(lambda request: "easy"))
    _repurpose(athlete, "s_today00042", "something else entirely")
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, "s_today00042", daily)
    assert _picks(athlete)["s_today00042"][:3] == (daily, "athlete", None)
