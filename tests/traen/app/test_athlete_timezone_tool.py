"""`set_athlete_timezone` — the one athlete-owned write for the calendar zone."""

from __future__ import annotations

import pytest

import traen.timezone as tz
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.context import use_athlete
from traen.db.identity import Athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject


@pytest.fixture(autouse=True)
def _names_its_surface():
    """A tool call names its calling surface. The athlete states where they live (the label is the deleted chat's)."""
    with use_tool_caller("chat"):
        yield


def test_the_tool_writes_the_validated_zone_and_the_scope_reads_it_at_once(monkeypatch):
    monkeypatch.setattr(tz, "local_zone", lambda: tz.zone_from_name("UTC"))
    alice = provision_user("github|alice")
    with use_subject("github|alice"):
        out = tools.set_athlete_timezone("Pacific/Honolulu")
    assert out["timezone"] == "Pacific/Honolulu"
    assert out["source"] == "athlete"
    assert out["effective_zone"] == "Pacific/Honolulu"
    with open_session() as s:
        assert s.get(Athlete, alice).timezone == "Pacific/Honolulu"
    with use_athlete(alice):
        assert tz.athlete_zone().key == "Pacific/Honolulu"


def test_an_invalid_name_writes_nothing():
    alice = provision_user("github|alice")
    with use_subject("github|alice"), pytest.raises(ValueError, match="not an IANA timezone name"):
        tools.set_athlete_timezone("Copenhagen")
    with open_session() as s:
        assert s.get(Athlete, alice).timezone is None


def test_the_tool_is_an_optional_write():
    # Optional since the MCP pivot: implemented and valid, never published.
    assert "set_athlete_timezone" in {name for name, _ in tools.iter_optional_tools()}
    assert "set_athlete_timezone" not in {name for name, _ in tools.iter_tools()}
    hints = tools.tool_annotations(tools.set_athlete_timezone)
    assert hints["readOnlyHint"] is False and hints["idempotentHint"] is True
