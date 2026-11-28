"""``traen plan carry-over``: the old season row into the plan store, once (plan-store package 5, D166).

The command is run as the operator would run it (Typer, ``TRAEN_SUBJECT``), against a season row
``seed_macro`` stores with dated revisions, on the default tenant the suite seeds (``cli_subject``
maps the command's subject onto it). Made-up values only.
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import func, select
from typer.testing import CliRunner

from tests.traen.plan_seed import seed_macro
from traen.cli import app
from traen.coach.items.carry_over import CARRIED_CONTEXT, CARRY_REASON
from traen.db.coach_models import PlanMacro
from traen.db.models import ThresholdAnchorCandidate
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.session import get_engine, session_scope

runner = CliRunner()

#: The first revision, 2026-03-01: the profile as first written.
FIRST = (
    "athlete_profile:\n"
    "  name: Test Athlete\n"
    "  descriptor: Made-up triathlete\n"
    "  sex: Female\n"
    "  dob: 1990-05-20\n"
    "  height_cm: 170\n"
    "  weight_kg: 64\n"
    "  resting_hr: 52\n"
    "  max_hr_run: 189\n"
    "  max_hr_bike: 181\n"
    "  hrv_ms: 61\n"
    "  sports: [run, bike]\n"
    "  injuries:\n"
    "    - {location: Left calf, status: monitoring, onset: Sep 2023}\n"
    "    - {location: Right hip, status: resolved}\n"
    "availability_windows:\n"
    "  - {start_date: 2026-08-12, end_date: 2026-08-13, unavailable_sports: [bike], reason: made-up}\n"
    "notes: made-up notes\n"
)
#: The second revision, 2026-05-10: only the weight changed.
SECOND = FIRST.replace("weight_kg: 64", "weight_kg: 62")
FIRST_TS, SECOND_TS = "2026-03-01T10:00:00+00:00", "2026-05-10T10:00:00+00:00"


@pytest.fixture
def season_row(cli_subject):
    seed_macro(FIRST, reason="first", ts=FIRST_TS)
    seed_macro(SECOND, reason="weight", ts=SECOND_TS)
    return cli_subject


def _carry(*args: str) -> dict:
    result = runner.invoke(app, ["plan", "carry-over", *args])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout.strip().splitlines()[-1])


def _items() -> list[dict]:
    with session_scope(get_engine()) as s:
        return [dict(row.content, id=row.id, kind=row.kind, status=row.status)
                for row in s.execute(select(PlanItem).order_by(PlanItem.id)).scalars()]


def _facts() -> dict[str, dict]:
    return {item["quote"]: item for item in _items() if item["kind"] == "fact"}


def test_the_dry_run_counts_and_writes_nothing(season_row):
    out = _carry("--dry-run")
    assert out["dry_run"] is True and out["old_row"] is True and out["write_ids"] == []
    assert {k: out[k] for k in ("facts", "declared", "max_hr", "windows", "injuries", "skipped")} == {
        "facts": 11, "declared": 6, "max_hr": 2, "windows": 1, "injuries": 2, "skipped": 0,
    }
    assert _items() == []


def test_a_run_writes_one_fact_per_field_and_a_fact_and_episode_per_injury(season_row):
    out = _carry()
    assert len(out["write_ids"]) == 2 and out["facts"] == 11
    facts = _facts()
    assert set(facts) == {
        "Descriptor: Made-up triathlete", "Born on: 1990-05-20", "Height: 170 cm", "Weight: 62 kg",
        "Resting HR: 52 bpm", "HRV: 61 ms", "Max HR running: 189 bpm", "Max HR cycling: 181 bpm",
        "Unavailable for bike from 2026-08-12 to 2026-08-13",
        "Injury, Left calf: monitoring", "Injury, Right hip: resolved",
    }
    # Sex and name are the athlete's own records, never carried; nor sports, notes, or the window's reason.
    assert not any(word in quote for quote in facts for word in ("Female", "Test Athlete", "made-up"))
    for fact in facts.values():
        assert (fact["said_by"], fact["relayed"], fact["status"], fact["context"]) == (
            "athlete", True, "standing", CARRIED_CONTEXT)
    assert facts["Weight: 62 kg"]["declares"] == {"name": "weight_kg", "value": 62.0}
    assert facts["Born on: 1990-05-20"]["declares"] == {"name": "born_on", "value": "1990-05-20"}
    assert facts["Max HR running: 189 bpm"]["declares"] is None  # a max HR is a threshold, not a declared value
    assert facts["Unavailable for bike from 2026-08-12 to 2026-08-13"]["window"] == {
        "starts_on": "2026-08-12", "ends_on": "2026-08-13", "sports_closed": ["bike"]}
    episodes = {item["site"]: item for item in _items() if item["kind"] == "episode"}
    assert set(episodes) == {"Left calf", "Right hip"}
    assert episodes["Left calf"]["rests_on"] == facts["Injury, Left calf: monitoring"]["id"]
    assert (episodes["Right hip"]["status"], episodes["Right hip"]["closed_on"]) == ("resolved", "not stated")
    with session_scope(get_engine()) as s:
        authors = set(s.execute(select(PlanItemRevision.author, PlanItemRevision.reason)).all())
    assert authors == {("operator", CARRY_REASON)}


def test_said_on_is_the_first_revision_that_holds_the_value(season_row):
    """E-S127: the day the value was first on record, never the row's last write."""
    _carry()
    facts = _facts()
    assert facts["Weight: 62 kg"]["said_on"] == "2026-05-10"  # changed in the second revision
    assert facts["Height: 170 cm"]["said_on"] == "2026-03-01"  # held since the first
    assert facts["Injury, Left calf: monitoring"]["said_on"] == "2026-03-01"


def test_a_value_changed_and_changed_back_dates_from_the_change_back(cli_subject):
    """A to B to A: the carried A dates from its last unbroken run, not its first appearance (E-S127)."""
    seed_macro(FIRST, reason="first", ts=FIRST_TS)
    seed_macro(SECOND, reason="weight", ts=SECOND_TS)
    seed_macro(FIRST, reason="weight back", ts="2026-08-20T10:00:00+00:00")
    _carry()
    facts = _facts()
    assert facts["Weight: 64 kg"]["said_on"] == "2026-08-20"
    assert facts["Height: 170 cm"]["said_on"] == "2026-03-01"  # held throughout


def test_a_whole_float_is_carried_and_a_refused_value_is_named_never_shown(cli_subject):
    """A resting HR stored as 52.0 is the whole bpm 52; a descriptor past 80 characters is refused by
    the format, and the dry run names its field, never its value."""
    long_descriptor = "Made-up " + "x" * 90
    seed_macro(FIRST.replace("resting_hr: 52", "resting_hr: 52.0")
               .replace("descriptor: Made-up triathlete", f"descriptor: {long_descriptor}"),
               reason="first", ts=FIRST_TS)
    dry = runner.invoke(app, ["plan", "carry-over", "--dry-run"])
    out = json.loads(dry.stdout.strip().splitlines()[-1])
    assert out["skipped"] == 1 and out["skipped_fields"] == ["descriptor"]
    assert long_descriptor not in dry.stdout
    _carry()
    assert _facts()["Resting HR: 52 bpm"]["declares"] == {"name": "resting_hr", "value": 52}


def test_a_rerun_after_a_half_finished_carry_over_lands_the_episodes(season_row, monkeypatch):
    """The episode write refused, then a rerun: the injury facts are found on record, the episodes
    land, and the output holds no empty write id and says what was new."""
    from traen.coach.items import write as item_write

    real = item_write.put_items
    calls = {"n": 0}

    def refuse_second(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise item_write.PlanItemsRefused("BUSY", "made-up")
        return real(*args, **kwargs)

    monkeypatch.setattr(item_write, "put_items", refuse_second)
    half = runner.invoke(app, ["plan", "carry-over"])
    assert half.exit_code == 1 and json.loads(half.stdout.strip().splitlines()[-1])["refused"] == "BUSY"
    monkeypatch.setattr(item_write, "put_items", real)
    again = _carry()
    assert None not in again["write_ids"] and len(again["write_ids"]) == 1
    assert (again["written"], again["on_record"]) == (2, 2)  # two episodes new, two injury facts found
    assert {item["site"] for item in _items() if item["kind"] == "episode"} == {"Left calf", "Right hip"}


def test_a_database_error_prints_its_type_and_sqlstate_only(season_row, monkeypatch):
    from sqlalchemy.exc import OperationalError

    from traen.coach.items import carry_over as carry

    class Denied(Exception):
        sqlstate = "42501"

    def denied(_session):
        raise OperationalError("SELECT made-up secret text", {}, Denied("permission denied: made-up secret"))

    monkeypatch.setattr(carry, "build", denied)
    result = runner.invoke(app, ["plan", "carry-over", "--dry-run"])
    assert result.exit_code == 1
    assert "42501" in result.stdout and "secret" not in result.stdout


def test_a_value_no_revision_holds_is_not_stated(cli_subject):
    seed_macro(FIRST, reason="first", ts=FIRST_TS)
    with session_scope(get_engine()) as s:  # changed on the row, no revision says so
        row = s.execute(select(PlanMacro)).scalar_one()
        row.athlete_profile = {**row.athlete_profile, "weight_kg": 66}
    _carry()
    facts = _facts()
    assert facts["Weight: 66 kg"]["said_on"] == "not stated"
    assert facts["Height: 170 cm"]["said_on"] == "2026-03-01"


def test_an_onset_is_kept_as_written_and_a_missing_one_is_not_stated(season_row):
    _carry()
    episodes = {item["site"]: item for item in _items() if item["kind"] == "episode"}
    assert episodes["Left calf"]["onset"] == "Sep 2023"
    assert episodes["Right hip"]["onset"] == "not stated"
    assert {e["next_check_on"] for e in episodes.values()} == {"not stated"}
    assert {e["current_state"] for e in episodes.values()} == {"not stated"}


def test_a_second_run_writes_nothing(season_row):
    _carry()
    before = _items()
    again = _carry()
    assert again["write_ids"] == [] and again["facts"] == 0 and again["injuries"] == 0
    assert again["already_carried"] == 9  # the injuries are skipped by the episodes now on record
    assert _items() == before


def test_an_athlete_with_an_episode_gets_no_injury_carried(season_row):
    from tests.traen.plan_items.seed import seed_item

    with session_scope(get_engine()) as s:
        seed_item(s, "i_ownfact00001", {"kind": "fact", "status": "standing", "said_on": "2026-06-01",
                                         "said_by": "athlete", "quote": "made-up"})
        seed_item(s, "i_ownepis00001", {"kind": "episode", "status": "active", "episode_type": "injury",
                                         "site": "made-up", "onset": "2026-06-01", "next_check_on": "2026-07-01",
                                         "rests_on": "i_ownfact00001", "current_state": "made-up"})
    out = _carry()
    assert out["injuries"] == 0 and len(out["write_ids"]) == 1
    assert not any(q.startswith("Injury,") for q in _facts())


def test_the_carry_over_undoes_whole(season_row):
    from traen.analytics.plan_measures import stamp
    from traen.coach.items.undo import undo_item_write

    facts_write, episodes_write = _carry()["write_ids"]
    for write_id in (episodes_write, facts_write):
        undone = undo_item_write(get_engine(), write_id, author="operator", reason="undo the carry-over",
                                 stamp_measures=stamp)
        assert undone.changed
    assert {item["status"] for item in _items()} == {"withdrawn"}


def test_a_carried_max_hr_creates_no_threshold_candidate(season_row):
    """Science pre-review, Must 2: a maximum HR enters only through the threshold pipeline."""
    _carry()
    with session_scope(get_engine()) as s:
        assert s.execute(select(func.count()).select_from(ThresholdAnchorCandidate)).scalar() == 0


def test_without_a_season_row_it_writes_nothing(cli_subject):
    out = _carry()
    assert out["old_row"] is False and out["facts"] == 0 and out["write_ids"] == []


def test_it_refuses_without_a_subject(monkeypatch):
    from traen.db.context import SUBJECT_ENV

    monkeypatch.delenv(SUBJECT_ENV, raising=False)
    result = runner.invoke(app, ["plan", "carry-over", "--dry-run"])
    assert result.exit_code != 0


def test_the_output_is_counts_and_ids_never_a_value(season_row):
    raw = runner.invoke(app, ["plan", "carry-over"]).stdout
    for value in ("Made-up", "Left calf", "1990-05-20", "Weight", "bpm"):
        assert value not in raw
