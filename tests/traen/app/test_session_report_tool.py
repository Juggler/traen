"""``record_session_report(activity_key, report)`` — one typed object (the toolkit evaluation's #4).

Its ten fields were ten nullable parameters plus a ``clear`` list: some 1 100 characters
of schema before a word of description, over the tool's whole 1 000-character budget. The
MCP pivot (WP1) made the report one JSON string, which no schema could check; it is now an
object parameter of ``SessionReportPatch``, the model the dashboard writes through,
published compactly (each field's type and null, the ratings' scales). Its behaviour is the
patch's: a field left out is untouched, a value is written, an explicit ``null`` clears
(what ``clear`` did), an empty object writes nothing.
"""

from __future__ import annotations

import datetime as dt

import pytest
from pydantic import ValidationError

from tests.traen.activity_fixtures import add_activity
from traen.app import tools
from traen.app.mcp.toolspec import schema_for
from traen.app.surface import use_tool_caller
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.interactions.session_report import ReportContradicts, SessionReportError

SUBJECT = "session-report-tool@example.invalid"
KEY = "7712340001"


@pytest.fixture(autouse=True)
def _names_its_surface():
    with use_tool_caller("mcp"):
        yield


@pytest.fixture
def athlete():
    athlete_id = provision_user(SUBJECT)
    with use_athlete(athlete_id), open_session() as s:
        add_activity(s, dt.datetime(2026, 10, 12, 8, 0, tzinfo=dt.UTC), sport=SportType.BIKE, minutes=180, key=KEY)
    return athlete_id


def _report(report) -> dict:
    with use_subject(SUBJECT):
        return tools.record_session_report(KEY, report)


def test_the_schema_is_the_key_and_one_object_of_the_patchs_fields():
    from traen.schemas.session_report import SessionReportPatch

    schema = schema_for(tools.record_session_report)
    assert set(schema["properties"]) == {"activity_key", "report"}
    report = schema["properties"]["report"]
    assert report["type"] == "object" and set(report["properties"]) == set(SessionReportPatch.model_fields)
    assert set(schema["required"]) == {"activity_key", "report"}


def test_the_description_says_fuelling_values_are_session_totals():
    """BH-51: the patch model's "Total ... DURING the session" field texts stopped being
    published when `report` became one JSON string, and the authoring contract Claude reads
    plans fuelling per hour; "60 g/h on a 3 h ride" was then stored as a 60 g total. The
    unit is said in the one text `/mcp` serves."""
    from traen.app.mcp.toolspec import description_for

    text = description_for(tools.record_session_report)
    assert "Fuelling: session totals, not per hour" in " ".join(text.split())


def test_the_description_says_what_a_reported_rpe_outranks():
    """F36a: the definition said this tool was "the only way" an RPE reached a synced activity, which the
    dashboard's own form disproved. It now says what the athlete's RPE outranks (the order of authority,
    ``sync/manual.py::mirror_report_into_manual_raw``), which a swim is outside (E-S107)."""
    from traen.app.mcp.toolspec import description_for

    text = description_for(tools.record_session_report)
    assert " ".join(text.split()) == (
        "Record only what the athlete said of an activity. Their RPE outranks the watch's and the plan's "
        "estimate, but a swim's load ignores RPE. Scales: session_rpe 1 (very easy) to 10 (maximal), feel 1 (poor) "
        "to 5 (excellent), gi_severity 0 (none) to 10. effort_label, fresh (rested when it began) and "
        "minutes_in_reserve (how much longer they could have held it) are about the hardest part; all_out: "
        "nothing was left, in a race too. Fuelling: session totals, not per hour."
    )


def test_fields_set_stay_and_clear_as_the_patch_says(athlete):
    first = _report({"session_rpe": 7, "feel": 4, "notes": "windy", "carbs_g": 90, "fluid_ml": 1500,
                     "gi_severity": 0})
    assert first["recorded"] is True and first["activity_key"] == KEY
    assert (first["session_rpe"], first["feel"], first["notes"]) == (7, 4, "windy")
    assert first["fuelling"]["carbs_g"] == 90 and first["fuelling"]["gi_severity"] == 0

    # A field left out is untouched; a value replaces; an explicit null clears.
    second = _report({"notes": "windy, legs heavy late", "feel": None})
    assert (second["session_rpe"], second["notes"]) == (7, "windy, legs heavy late")
    assert second.get("feel") is None
    assert second["fuelling"]["carbs_g"] == 90


def test_the_hardest_part_is_told_and_read_back(athlete):
    """D308: a no and a zero are answers, so both come back; the query tool reads the same three."""
    said = {"effort_label": "hard", "fresh": False, "minutes_in_reserve": 0}
    assert _report(said).items() >= said.items()
    with use_subject(SUBJECT):
        rows = tools.query_training_data(
            f"SELECT effort_label, fresh, reserve_min FROM activities WHERE activity_key = '{KEY}'"
        )
    assert rows["rows"] == [["hard", 0, 0]]


def test_an_all_out_part_leaves_no_minutes(athlete):
    """D308: "all out" after "ten more minutes" clears the ten; both at once is refused, nothing written."""
    _report({"effort_label": "hard", "minutes_in_reserve": 10})
    assert _report({"effort_label": "all_out"}).get("minutes_in_reserve") is None
    with pytest.raises(ReportContradicts, match="nothing was left"):
        _report({"minutes_in_reserve": 5})
    assert _report({"effort_label": "race", "minutes_in_reserve": 5}).items() >= {
        "effort_label": "race", "minutes_in_reserve": 5}.items()


def test_an_empty_object_writes_nothing(athlete):
    assert _report({}) == {"recorded": False, "note": "nothing was supplied, so nothing was written"}


def test_an_empty_object_on_a_recorded_session_says_it_wrote_nothing(athlete):
    """`recorded` answers whether THIS call wrote. The store hands an existing record's view
    back for an empty patch, which read as a write (the review's F3)."""
    from traen.db.session_report_models import SessionReport

    _report({"session_rpe": 6, "notes": "steady"})
    with use_athlete(athlete), open_session() as s:
        stamped = s.query(SessionReport).one().updated_at
    assert _report({}) == {"recorded": False, "note": "nothing was supplied, so nothing was written"}
    with use_athlete(athlete), open_session() as s:
        record = s.query(SessionReport).one()
        assert (record.session_rpe, record.notes, record.updated_at) == (6, "steady", stamped)
    # The key is still resolved first: an unknown activity is refused, not waved through.
    with use_subject(SUBJECT), pytest.raises(SessionReportError):
        tools.record_session_report("no-such-activity", {})


@pytest.mark.parametrize("bad, said", [
    ({"rpe": 6}, "rpe"),                     # not a report field: refused, never ignored
    ({"session_rpe": 11}, "session_rpe"),    # the bounds are the database's
    ({"gi_severity": -1}, "gi_severity"),
    ([{"session_rpe": 6}], "valid dictionary"),   # an array is not a report
    ("6", "valid dictionary"),
    ('{"session_rpe": 6}', "valid dictionary"),  # JSON inside a string is not a report any more
])
def test_a_report_the_patch_refuses_writes_nothing(athlete, bad, said):
    with pytest.raises((ValidationError, ValueError), match=said):
        _report(bad)
    with use_athlete(athlete), open_session() as s:
        from traen.db.session_report_models import SessionReport

        assert s.query(SessionReport).count() == 0


def test_an_unknown_key_is_refused(athlete):
    with use_subject(SUBJECT), pytest.raises(SessionReportError):
        tools.record_session_report("no-such-activity", {"session_rpe": 6})
