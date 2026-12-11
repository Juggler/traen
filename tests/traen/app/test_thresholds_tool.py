"""The threshold tools as the MCP pivot left them (WP4).

`thresholds` serves the zones a session target names — the served zone system
`TARGET_ZONE_UNKNOWN` validates against, with absolute bounds where an anchor is
usable — and the pipeline's action flags, which it always computed and used to
drop. The definitions of the four tools stay inside the per-tool description cap.
"""

from __future__ import annotations

import datetime as dt
import json
import typing

import pytest

from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.tenancy import provision_user, use_subject

SUBJECT = "github|thresholds-read"


@pytest.fixture(autouse=True)
def _names_its_surface():
    """A write names its calling surface: the athlete's own Claude, on /mcp."""
    with use_tool_caller("mcp"):
        yield


def _days_ago(days: int) -> str:
    return (dt.datetime.now(dt.UTC) - dt.timedelta(days=days)).date().isoformat()


def _zone_names(bands: str) -> list[str]:
    return [line.split("\t")[0] for line in bands.splitlines()[1:]]


def test_the_read_serves_the_zones_a_session_target_names():
    from traen.intensity_domains import DOMAIN_TABLE
    from traen.intensity_resolver import anchor_zone_key

    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        tools.declare_threshold("bike", "ftp", 250, protocol="ftp_20min")
        view = tools.thresholds_state("bike")

    # Only the served zones a target may name; no second zone schema (WP36 removed the last).
    assert "zone_sets" not in view
    zones = {row["of"]: row for row in view["zones"]}
    assert set(zones) == {"ftp", "lthr_bike"}
    for of, row in zones.items():
        # Exactly the names plan validation accepts for this `of` (TARGET_ZONE_UNKNOWN).
        assert _zone_names(row["bands"]) == list(DOMAIN_TABLE[anchor_zone_key(of)]), of
    ftp = zones["ftp"]
    assert (ftp["sport"], ftp["metric"], ftp["anchor"]) == ("bike", "power", "250 W")
    assert "Z2\t55-75%\t138-188 W" in ftp["bands"].splitlines()
    assert "Z6\t>=120%\t>=300 W" in ftp["bands"].splitlines()
    # No usable LTHR: the names a target may still use, and no number behind them.
    assert zones["lthr_bike"]["anchor"] is None
    assert zones["lthr_bike"]["bands"].splitlines()[0] == "zone\tpct"
    # ...and says why, in the anchor's one status (M1).
    assert zones["lthr_bike"]["no_bounds"] == "no lthr_bike on record"
    assert "no_bounds" not in ftp


def test_every_sport_is_served_when_none_is_named():
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        tools.declare_threshold("swim", "css", "1:35/100m", protocol="css_400_200")
        view = tools.thresholds_state()

    zones = {row["of"]: row for row in view["zones"]}
    assert list(zones) == ["ftp", "lthr_bike", "threshold_pace", "lthr_run", "css"]
    css = zones["css"]
    assert css["anchor"] == "1:35/100m"
    # A pace zone's fractions are of SPEED: the lower bound is the slower pace.
    assert "Endurance\t85-90%\t1:52-1:46/100m" in css["bands"].splitlines()  # 0.85-0.90 since D256
    assert "Recovery\t<85%\tslower than 1:52/100m" in css["bands"].splitlines()


def test_every_published_zone_name_passes_session_validation():
    """The behavioural proof (WP4 review, F5): a session targeting each zone `thresholds`
    publishes, with that system's `of`, clears the submission gates — TARGET_ZONE_UNKNOWN
    above all — and a name the system does not publish is still refused."""
    from tests.traen.audit_yaml import endurance_session, week_yaml
    from tests.traen.plan_rows import parse_week_text
    from traen.analytics.threshold_state.view import TARGET_ANCHORS
    from traen.plan.validation import require_intensity_targets_valid, submission_blockers

    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        view = tools.thresholds_state()  # no anchor on file: every system still publishes its names

    def week_targeting(row: dict, zone: str):
        structure = (
            "        - type: segment\n"
            "          intent: work\n"
            "          name: main\n"
            "          prescription: {mode: time, time_minutes: 20}\n"
            f"          targets: {{intensity: {{zone: '{zone}', of: {row['of']}}}}}\n"
        )
        workout_type = {"run": "easy", "bike": "endurance", "swim": "aerobic_endurance"}[row["sport"]]
        return parse_week_text(week_yaml("2026-W28", [endurance_session(
            sport=row["sport"], day="mon", minutes=20, workout_type=workout_type, sid="s_zonetest01",
            structure_yaml=structure,
        )]))

    assert {row["of"] for row in view["zones"]} == set(TARGET_ANCHORS)
    for row in view["zones"]:
        names = _zone_names(row["bands"])
        assert names, row["of"]
        for zone in names:
            week = week_targeting(row, zone)
            target_codes = [b.code for b in submission_blockers(week.sessions, where="week:2026-W28")
                            if b.code.startswith("TARGET_")]
            assert target_codes == [], (row["of"], zone, target_codes)
            require_intensity_targets_valid(week.sessions, scope="week:2026-W28")

    # The control: a real zone name, but another system's, is refused for this `of`.
    ftp = next(row for row in view["zones"] if row["of"] == "ftp")
    with pytest.raises(ValueError, match="TARGET_ZONE_UNKNOWN"):
        require_intensity_targets_valid(week_targeting(ftp, "Threshold").sessions, scope="week:2026-W28")


def test_the_target_anchors_are_the_prescriptions_own_vocabulary():
    from traen.analytics.threshold_state.view import TARGET_ANCHORS
    from traen.plan.prescriptions.bike import BikeIntensityTarget
    from traen.plan.prescriptions.run import RunIntensityTarget
    from traen.plan.prescriptions.swim import SwimIntensityTarget

    for model in (BikeIntensityTarget, RunIntensityTarget, SwimIntensityTarget):
        assert set(typing.get_args(model.model_fields["of"].annotation)) == set(TARGET_ANCHORS), model


@pytest.mark.parametrize(("days", "priority"), [(130, "medium"), (200, "high")])
def test_a_test_that_aged_out_of_the_read_is_a_retest_naming_what_is_on_file(days, priority):
    """A stale candidate leaves the targeting read, so nothing prescribes from it: the anchor
    reads `stale` (its one status since the toolkit evaluation's item 9), with the stale
    evidence on its row, and the retest its staleness calls for is published beside it, with
    the result it would replace."""
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        tools.declare_threshold("bike", "ftp", 250, protocol="ftp_20min", declared_date=_days_ago(days))
        view = tools.thresholds_state("bike")

    [ftp] = [anchor for anchor in view["anchors"] if anchor["anchor_id"] == "ftp"]
    assert (ftp["status"], ftp["value"], ftp["usable_zones"]) == ("stale", 250.0, "false")
    assert ftp["staleness"] == ("stale" if days == 130 else "very_stale")
    assert "ftp" not in view.get("unsupported", {}).get("bike", [])
    [retest] = [action for action in view["actions"] if action["anchor"] == "ftp"]
    assert (retest["type"], retest["priority"], retest["sport"]) == ("retest_recommended", priority, "bike")
    assert retest["on_file"].startswith("250 W (protocol_test, ")


def test_a_bare_number_does_not_hide_the_retest_of_the_test_it_cannot_replace():
    """WP4 review, F4: the test aged out and the athlete then said a number. The bare number
    sets no zones and does not displace the test: the anchor's status is the test's, stale
    (the toolkit evaluation's item 9), the bare number is named beside it, and the stale
    test's retest is published."""
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        tools.declare_threshold("bike", "ftp", 250, protocol="ftp_20min", declared_date=_days_ago(200))
        tools.declare_threshold("bike", "ftp", 262)
        view = tools.thresholds_state("bike")

    [ftp] = [anchor for anchor in view["anchors"] if anchor["anchor_id"] == "ftp"]
    assert (ftp["status"], ftp["source_type"], ftp["usable_zones"]) == ("stale", "protocol_test", "false")
    assert any(note.startswith("manual_entry 262 W") for note in ftp["newer_candidates"])
    [retest] = [action for action in view["actions"] if action["anchor"] == "ftp"]
    assert (retest["type"], retest["priority"]) == ("retest_recommended", "high")
    assert retest["on_file"].startswith("250 W (protocol_test, ")


def test_an_execution_overshoot_retest_is_published_and_hold_anchor_never_is(monkeypatch):
    from traen.analytics import execution_flags

    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        tools.declare_threshold("bike", "ftp", 250, protocol="ftp_20min")
        monkeypatch.setattr(execution_flags, "chronic_overshoot_sports", lambda db, as_of: {"bike"})
        view = tools.thresholds_state("bike")

    [overshoot] = [action for action in view["actions"] if "execution_exceeds_zones" in action["rationale"]]
    assert (overshoot["type"], overshoot["anchor"], overshoot["priority"]) == ("retest_recommended", "ftp", "high")
    # The fresh, well-supported FTP computes hold_anchor too; it asks for nothing.
    assert all(action["type"] != "hold_anchor" for action in view["actions"])
    assert "on_file" not in overshoot


@pytest.mark.parametrize("flag_one", [False, True])
def test_a_flagged_overshoot_session_drives_no_execution_retest(flag_one):
    """End to end, unpatched (WP34): three recent rides beating their power targets put an
    ``execution_exceeds_zones`` retest on the FTP; with one of them flagged as a glitch, two are not
    enough and ``thresholds`` asks for nothing on their account."""
    from sqlalchemy import select

    from tests.traen.adherence_fixtures import seed_done_reps
    from traen.db.context import use_athlete
    from traen.db.models import ATHLETE_FLAGGED, ActivityResult
    from traen.db.session import open_session
    from traen.db.tenancy import resolve_athlete_id

    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        tools.declare_threshold("bike", "ftp", 250, protocol="ftp_20min", declared_date=_days_ago(20))
    with use_athlete(resolve_athlete_id(SUBJECT)):
        today = dt.datetime.now(dt.UTC).date()
        seed_done_reps([today - dt.timedelta(days=days) for days in (9, 6, 3)], [0.05] * 4, at=dt.time(6, 0),
                       ftp=None, minutes=60, generated_by="test")
        if flag_one:
            with open_session() as s:
                first = s.execute(
                    select(ActivityResult).order_by(ActivityResult.started_at, ActivityResult.id)
                ).scalars().first()
                first.anomalies = [ATHLETE_FLAGGED]
                s.commit()
    with use_subject(SUBJECT):
        view = tools.thresholds_state("bike")
    reasons = [action["rationale"] for action in view.get("actions", [])]
    assert any("execution_exceeds_zones" in reason for reason in reasons) is not flag_one


def test_a_sport_with_no_evidence_in_120_days_publishes_its_data_gap_first():
    """The data gap is the targeting read's own flag, so its row precedes the stale pass's retest
    of the same priority (the sort keeps the order the flags were raised in)."""
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        tools.declare_threshold("bike", "ftp", 250, protocol="ftp_20min", declared_date=_days_ago(200))
        view = tools.thresholds_state("bike")

    gap, retest = view["actions"]
    assert gap == {
        "sport": "bike", "type": "data_gap", "anchor": None, "priority": "high",
        "rationale": "no candidates in last 120 days for bike",
    }
    assert (retest["type"], retest["anchor"], retest["priority"]) == ("retest_recommended", "ftp", "high")


def test_a_quiet_read_publishes_no_actions():
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        tools.declare_threshold("bike", "ftp", 250, protocol="ftp_20min")
        view = tools.thresholds_state("bike")
    assert "actions" not in view


def test_the_three_definitions_fit_the_per_tool_cap_and_say_what_they_must():
    """MCP pivot §2: each published definition (description + schema) within its cap — 1 000
    characters, 2 000 for declare_threshold since its anchor and protocol became enums (the
    toolkit evaluation's item 3); a description of at most ~400, a parameter description of at
    most 100."""
    from traen.app.mcp.budget import tool_cap
    from traen.app.mcp.toolspec import description_for, schema_for
    from traen.app.tools import reads, thresholds

    for tool, fn in (("thresholds", reads.thresholds), ("test_review", thresholds.test_review),
                     ("declare_threshold", thresholds.declare_threshold)):
        description = description_for(fn)
        schema = schema_for(fn)
        assert len(description) + len(json.dumps(schema, ensure_ascii=False)) <= tool_cap(tool), tool
        assert len(description) <= 400, tool
        for name, prop in schema["properties"].items():
            assert len(prop.get("description", "")) <= 100, (tool, name)
    assert tool_cap("declare_threshold") == 2_000 and tool_cap("thresholds") == 1_000
    declare = " ".join(description_for(thresholds.declare_threshold).split())
    assert "A bare number without a protocol never sets zones or load" in declare
