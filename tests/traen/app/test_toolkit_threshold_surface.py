"""The threshold surface after the toolkit evaluation (2026-10-17; TK-A of
``b5ff3d60:wiki/overall-project/toolkit-eval-2026-10/plan.md``).

- **#1.** ``test_review`` and ``declare_threshold`` take the activity by its durable
  ``activity_key`` (``activity_keys`` for a battery), the name every other activity tool uses.
- **#2.** One anchor vocabulary at the tool boundary: the plan's (``lthr_bike``, ``lthr_run``,
  ``hr_max_bike``, ``hr_max_run``; sports ``bike``, ``run``, ``swim``) in every input and output,
  through ``threshold_state.vocabulary``. The database enum and stored rows keep theirs.
- **#3.** ``declare_threshold``'s ``anchor`` and ``protocol`` are enums, and every parameter is
  described; the pairing is still checked at runtime with the valid choices named.
- **#7.** ``thresholds``' use-case recommendations read the anchor list's own usability flag: a
  usable LTHR is recommended for HR zones when no upper-boundary power or pace anchor is usable.
- **#9.** One status per anchor (``threshold_state.status``), stated the same way by
  ``thresholds``, ``athlete_overview``, ``training_load``, ``plan_audit`` and
  ``training_forecast``, each saying what it did with the anchor.
- **The gap.** ``athlete_overview``'s test table carries each test's ``activity_key``.

Every published shape is read through the handler ``/mcp`` runs (``build_specs(subject,
caller="mcp")``), on a Copenhagen-zoned clock (``tests/traen/threshold_fixtures.py``).
"""

from __future__ import annotations

import datetime as dt
import json
import re
import typing

import pytest

from tests.traen import threshold_fixtures as fx
from traen.app import tools
from traen.app.mcp.toolspec import description_for, schema_for

SUBJECT = "tk-a-surface@example.invalid"

#: The pipeline's own words, which no published output may carry: the anchor names with a sport
#: in them (a protocol id such as ``hr_max_cycling_ramp`` is the plan's and does not match), the
#: resolver's field names an anchor is keyed by inside the pipeline's profile (``threshold_speed``,
#: ``max_hr_run``, ``lt1_speed`` …: ``vocabulary.FIELD_ANCHORS``) and the three sport words.
OLD_ANCHORS = re.compile(
    r"\b(lthr_cycling|lthr_running|hr_max_cycling|hr_max_running"
    r"|threshold_speed|max_hr_bike|max_hr_run|lt1_speed|lt1_swim_speed)\b"
)
OLD_SPORTS = re.compile(r"\b(cycling|running|swimming)\b")
#: A run three days before the clock: its comparables (the runs before it, the run test among
#: them) were scored on days the threshold pace and the run's HR max were in force.
LATE_RUN_KEY = "22000000003"


@pytest.fixture
def athlete():
    return fx.seed(SUBJECT)


def _call(name: str, **args) -> dict:
    return fx.mcp(SUBJECT, name, **args)


def _refusal(name: str, **args) -> str:
    out = fx.mcp_raw(SUBJECT, name, **args)
    assert out.startswith("ERROR"), out[:300]
    return out


def _sport_values(payload, path: str = "") -> list[tuple[str, str]]:
    """Every value under a key named ``sport`` anywhere in ``payload``."""
    found: list[tuple[str, str]] = []
    if isinstance(payload, dict):
        for key, value in payload.items():
            here = f"{path}.{key}" if path else key
            if key == "sport" and isinstance(value, str):
                found.append((here, value))
            found += _sport_values(value, here)
    elif isinstance(payload, list):
        for i, value in enumerate(payload):
            found += _sport_values(value, f"{path}[{i}]")
    return found


def _overview_section(text: str, number: int | str) -> str:
    """The overview's section headed ``## <number>.``, up to the next heading."""
    start = text.index(f"## {number}.")
    end = text.find("\n## ", start)
    return text[start:] if end < 0 else text[start:end + 1]


def _tsv_after(text: str, header_start: str) -> list[dict[str, str]]:
    """The TSV table in ``text`` whose header line starts with ``header_start``, as dicts."""
    lines = text.splitlines()
    i = next(i for i, line in enumerate(lines) if line.startswith(header_start))
    header = lines[i].split("\t")
    rows = []
    for line in lines[i + 1:]:
        cells = line.split("\t")
        if len(cells) != len(header):
            break
        rows.append(dict(zip(header, cells, strict=True)))
    return rows


# ── #1: the activity is named by its activity_key ────────────────────────────


def test_the_two_threshold_tools_take_the_activity_by_its_activity_key():
    review = schema_for(tools.test_review)["properties"]
    declare = schema_for(tools.declare_threshold)["properties"]
    assert {"activity_key", "activity_keys"} <= set(review) and {"activity_key", "activity_keys"} <= set(declare)
    assert not {"activity_id", "activity_ids"} & (set(review) | set(declare))
    assert "activity_id" not in description_for(tools.declare_threshold)


def test_a_test_is_reviewed_and_declared_by_its_activity_key(athlete):
    review = _call("test_review", activity_key=fx.RUN_TEST_KEY, protocol="threshold_pace_30min")
    assert review["activity_key"] == fx.RUN_TEST_KEY
    assert set(review["usable_anchors"]) == {"threshold_pace", "lthr_run"}
    declared = _call(
        "declare_threshold", sport="run", anchor="threshold_pace", value="4:10/km",
        protocol="threshold_pace_30min", activity_key=fx.RUN_TEST_KEY, declared_date=fx.RUN_TEST_DAY.isoformat(),
    )
    assert (declared["protocol_quality"], declared["reviewed_from_activity"]) == ("high", fx.RUN_TEST_KEY)
    # The old parameter names are no part of the contract: refused before the tool runs.
    for name, args in (
        ("test_review", {"activity_id": fx.RUN_TEST_KEY, "protocol": "threshold_pace_30min"}),
        ("declare_threshold", {"sport": "run", "anchor": "threshold_pace", "value": "4:10/km",
                               "protocol": "threshold_pace_30min", "activity_id": fx.RUN_TEST_KEY}),
    ):
        assert "invalid arguments" in _refusal(name, **args)


def test_a_battery_is_reviewed_by_its_activity_keys_and_a_single_test_is_not(athlete):
    refused = _refusal("test_review", activity_key=None, protocol="cp_multi_trial")
    assert "pass activity_keys" in refused and "activity_id" not in refused
    single = _refusal("test_review", activity_key=None, protocol="ftp_20min")
    assert "activity_key" in single and "activity_id" not in single


# ── #2: one vocabulary, the plan's ───────────────────────────────────────────


def test_the_boundary_names_are_the_plans_and_map_one_to_one():
    from traen.analytics.threshold_state.view import TARGET_ANCHORS
    from traen.analytics.threshold_state.vocabulary import (
        ANCHOR_NAMES,
        AnchorName,
        anchor_for,
        anchor_name,
        sport_for,
        sport_word,
    )
    from traen.db.models import AnchorId, AnchorSport
    from traen.intensity_resolver import anchor_zone_key

    assert set(ANCHOR_NAMES) == set(AnchorId)
    assert sorted(ANCHOR_NAMES.values()) == sorted(typing.get_args(AnchorName))
    for anchor_id, name in ANCHOR_NAMES.items():
        expected = anchor_id.value.replace("_cycling", "_bike").replace("_running", "_run")
        assert name == expected and anchor_for(name) is anchor_id, anchor_id
    # The five a session target names are exactly the contract's `of:`, and each resolves to the
    # zone set of its own sport.
    assert set(TARGET_ANCHORS) <= set(ANCHOR_NAMES.values())
    assert {anchor_name(anchor_for(of)) for of in TARGET_ANCHORS} == set(TARGET_ANCHORS)
    owner = {"ftp": AnchorSport.CYCLING, "lthr_bike": AnchorSport.CYCLING, "threshold_pace": AnchorSport.RUNNING,
             "lthr_run": AnchorSport.RUNNING, "css": AnchorSport.SWIMMING}
    for of in TARGET_ANCHORS:
        assert anchor_zone_key(of)[0] == sport_word(owner[of]), of
    assert [sport_word(s) for s in AnchorSport] == ["bike", "run", "swim"]
    assert sport_for("bike") is AnchorSport.CYCLING
    # No old name is read back: the repo keeps no backward compatibility.
    for old in ("lthr_cycling", "lthr_running", "hr_max_cycling", "hr_max_running"):
        with pytest.raises(ValueError, match="valid: ftp"):
            anchor_for(old)
    with pytest.raises(ValueError, match="bike, run, or swim"):
        sport_for("cycling")


def test_no_published_output_speaks_the_pipelines_vocabulary(athlete):
    """Every published read on a populated athlete, the threshold writes' results and their
    refusals: no anchor named the pipeline's way, and every `sport` a plan sport."""
    outputs = {
        "thresholds": fx.mcp_raw(SUBJECT, "thresholds"),
        **{f"thresholds_{s}": fx.mcp_raw(SUBJECT, "thresholds", sport=s) for s in ("bike", "run", "swim")},
        "athlete_overview": fx.mcp_raw(SUBJECT, "athlete_overview", sections=["all"]),
        "training_load": fx.mcp_raw(SUBJECT, "training_load", sports=["bike", "run", "swim"]),
        "plan_audit": fx.mcp_raw(SUBJECT, "plan_audit", start=fx.NEXT_MONDAY.isoformat()),
        "training_forecast": fx.mcp_raw(SUBJECT, "training_forecast"),
        "test_review_run": fx.mcp_raw(SUBJECT, "test_review", activity_key=fx.RUN_TEST_KEY,
                                      protocol="threshold_pace_30min"),
        "test_review_bike": fx.mcp_raw(SUBJECT, "test_review", activity_key=fx.FTP_TEST_KEY, protocol="ftp_20min"),
        "test_review_mismatch": fx.mcp_raw(SUBJECT, "test_review", activity_key=fx.FTP_TEST_KEY,
                                           protocol="threshold_pace_30min"),
        "declare_pairing": fx.mcp_raw(SUBJECT, "declare_threshold", sport="bike", anchor="critical_power",
                                      value=250, protocol="ftp_20min"),
        "declare_sport": fx.mcp_raw(SUBJECT, "declare_threshold", sport="bike", anchor="ftp", value=250,
                                    protocol="css_400_200"),
        "declare_typed_lthr": fx.mcp_raw(SUBJECT, "declare_threshold", sport="bike", anchor="lthr_bike", value=165,
                                         protocol="ftp_20min"),
        "declare_wrong_sport": fx.mcp_raw(SUBJECT, "declare_threshold", sport="run", anchor="lthr_bike", value=165),
        "declare_pace_unit": fx.mcp_raw(SUBJECT, "declare_threshold", sport="bike", anchor="lthr_bike",
                                        value="4:10/km"),
        "declare_bare": fx.mcp_raw(SUBJECT, "declare_threshold", sport="run", anchor="lthr_run", value=171),
        "sync_status": fx.mcp_raw(SUBJECT, "sync_status"),
        "recent_activities": fx.mcp_raw(SUBJECT, "recent_activities", limit=50),
        "activity_detail": fx.mcp_raw(SUBJECT, "activity_detail", activity_key=fx.RUN_TEST_KEY),
        "week_review": fx.mcp_raw(SUBJECT, "week_review", iso_week="last", detail=True),
        "wellness": fx.mcp_raw(SUBJECT, "wellness"),
        "zone_distribution": fx.mcp_raw(SUBJECT, "zone_distribution"),
        "session_context": fx.mcp_raw(SUBJECT, "session_context", activity_key=fx.RUN_TEST_KEY),
        "session_context_late": fx.mcp_raw(SUBJECT, "session_context", activity_key=LATE_RUN_KEY),
        "session_structure": fx.mcp_raw(SUBJECT, "session_structure", activity_key=fx.RUN_TEST_KEY),
        "plan_week": fx.mcp_raw(SUBJECT, "plan_week", start=fx.NEXT_MONDAY.isoformat(), full=True),
        "plan_session": fx.mcp_raw(SUBJECT, "plan_session", session_id="s_tkaplan003"),
        "plan_history": fx.mcp_raw(SUBJECT, "plan_history", session_id="s_tkaplan003"),
        "list_interactions": fx.mcp_raw(SUBJECT, "list_interactions"),
        "read_authoring_contract": fx.mcp_raw(SUBJECT, "read_authoring_contract"),
    }
    # The populated fixture reached every branch that names anchors: the stale anchor's row,
    # a provisional one, the unsupported list, a reviewed LTHR, the stale-target flag.
    assert "lthr_bike" in outputs["thresholds"] and "hr_max_bike" in outputs["thresholds"]
    assert "STALE_ANCHOR_TARGETS" in outputs["plan_audit"]
    assert "lthr_run" in outputs["test_review_run"] and "lthr_bike" in outputs["declare_pairing"]
    # A session's comparables carry the anchors in force on each one's day, keyed the same way.
    comparables = json.loads(outputs["session_context_late"])["comparables"]["sessions"]
    keys = {key for match in comparables for key in match["anchors"]["values"]}
    assert {"threshold_pace", "hr_max_run", "lthr_bike"} <= keys, keys
    for name, text in outputs.items():
        assert not OLD_ANCHORS.search(text), (name, OLD_ANCHORS.search(text).group(0))
        payload = json.loads(text) if not text.startswith("ERROR") else None
        if payload is not None:
            bad = [(path, v) for path, v in _sport_values(payload) if v not in ("bike", "run", "swim", "strength",
                                                                                 "other")]
            assert not bad, (name, bad)
        else:
            assert not OLD_SPORTS.search(text), (name, text)
    # The overview is prose and tables: its sport columns and its sport-qualified lists too.
    overview = json.loads(outputs["athlete_overview"])["text"]
    for number in (2, "2b"):
        section = _overview_section(overview, number)
        assert not OLD_SPORTS.search(section), OLD_SPORTS.search(section).group(0)


def test_declare_threshold_takes_the_plans_names_and_refuses_the_pipelines(athlete):
    import time_machine

    from traen.analytics.threshold_state.status import anchor_statuses
    from traen.analytics.zones_view import normalise_as_of
    from traen.db.context import use_athlete
    from traen.db.models import AnchorId
    from traen.db.session import open_session

    out = _call("declare_threshold", sport="run", anchor="lthr_run", value=171)
    assert (out["sport"], out["anchor_id"], out["source_type"]) == ("run", "lthr_run", "manual_entry")
    assert (out["selection"]["sport"], out["selection"]["anchor_id"]) == ("run", "lthr_run")
    # The row it wrote is the pipeline's LTHR_RUNNING: the run LTHR selects the number just said.
    with time_machine.travel(fx.CLOCK, tick=False), use_athlete(athlete), open_session() as s:
        standing = anchor_statuses(s, as_of=normalise_as_of(None))[AnchorId.LTHR_RUNNING]
    assert (standing.anchor.value, standing.anchor.source_date) == (171.0, fx.TODAY)
    refused = _refusal("declare_threshold", sport="run", anchor="lthr_running", value=171)
    assert "invalid arguments" in refused and "lthr_run" in refused


def test_a_declaration_that_lands_stale_is_not_selected(athlete):
    """A backdated test past its staleness band is the anchor's stale evidence: the read-back
    names it, with its status, and `selected` is false — it sets nothing."""
    out = _call("declare_threshold", sport="bike", anchor="ftp", value=255, protocol="ftp_20min",
                declared_date=(fx.TODAY - dt.timedelta(days=130)).isoformat())
    selection = out["selection"]
    assert (selection["status"], selection["value"], selection["source_type"]) == ("stale", 255.0, "protocol_test")
    assert out["selected"] is False


def test_test_review_names_its_anchors_and_sport_the_plans_way(athlete):
    review = _call("test_review", activity_key=fx.RUN_TEST_KEY, protocol="threshold_pace_30min")
    assert set(review["anchors"]) == {"threshold_pace", "lthr_run"}
    for name, entry in review["anchors"].items():
        assert (entry["anchor_id"], entry["sport"]) == (name, "run")
    mismatch = _call("test_review", activity_key=fx.FTP_TEST_KEY, protocol="threshold_pace_30min")
    refusals = [r for entry in mismatch["anchors"].values() for r in entry["refusals"]]
    assert any("a run protocol but this activity is bike" in r for r in refusals), refusals


# ── #3: declare_threshold's schema checks what it can ───────────────────────


def test_declare_thresholds_schema_enumerates_anchor_and_protocol_and_describes_every_parameter():
    from traen.analytics.threshold_state.config import DECLARABLE_TEST_PROTOCOLS
    from traen.analytics.threshold_state.vocabulary import ANCHOR_NAMES
    from traen.app.mcp.budget import PARAMETER_CAP_CHARS, tool_cap

    schema = schema_for(tools.declare_threshold)
    props = schema["properties"]
    assert set(props["anchor"]["enum"]) == set(ANCHOR_NAMES.values())
    assert set(props["protocol"]["enum"]) == set(DECLARABLE_TEST_PROTOCOLS)
    assert set(props["sport"]["enum"]) == {"bike", "run", "swim"}
    for name, prop in props.items():
        assert prop.get("description"), name
        assert len(prop["description"]) <= PARAMETER_CAP_CHARS, name
    size = len(description_for(tools.declare_threshold)) + len(json.dumps(schema, ensure_ascii=False))
    assert size <= tool_cap("declare_threshold"), size


def test_the_pairing_is_checked_at_runtime_and_names_the_valid_choices(athlete):
    wrong_sport = _refusal("declare_threshold", sport="run", anchor="lthr_bike", value=165)
    assert "lthr_bike" in wrong_sport and "valid for run" in wrong_sport and "lthr_run" in wrong_sport
    not_measured = _refusal("declare_threshold", sport="bike", anchor="critical_power", value=250,
                            protocol="ftp_20min")
    assert "'ftp_20min' does not measure critical_power (it measures: ftp, lthr_bike)" in not_measured
    other_sport = _refusal("declare_threshold", sport="bike", anchor="ftp", value=250, protocol="css_400_200")
    assert "'css_400_200' is a swim protocol, not bike" in other_sport and "ftp_20min" in other_sport
    typed_lthr = _refusal("declare_threshold", sport="bike", anchor="lthr_bike", value=165, protocol="ftp_20min")
    assert "lthr_bike can only be declared from a reviewed activity" in typed_lthr
    assert "activity_key" in typed_lthr and "activity_id" not in typed_lthr
    unknown_protocol = _refusal("declare_threshold", sport="swim", anchor="css", value=95, protocol="css_test")
    assert "invalid arguments" in unknown_protocol and "css_400_200" in unknown_protocol


# ── #7: the recommendation reads the anchor list's flag ─────────────────────


def test_a_usable_lthr_is_recommended_for_hr_zones_when_no_power_anchor_is(athlete):
    """The evaluation's case: the bike's FTP is stale, its LTHR usable. The list said
    `usable_zones: true` for the LTHR while the recommendation said "no usable anchor"."""
    view = _call("thresholds", sport="bike")
    usable = {row["anchor_id"] for row in view["anchors"] if row["usable_zones"] == "true"}
    assert usable == {"lthr_bike"}
    recs = {rec["use_case"]: rec for rec in view["use_case_recommendations"]}
    assert recs["set_zones"]["recommended_anchor"] == "lthr_bike"
    assert recs["session_targeting"]["recommended_anchor"] == "lthr_bike"
    assert "lthr_bike" in recs["set_zones"]["rationale"]
    assert view["overall_confidence"] == ["bike: high"]
    # Every recommendation, in every sport, names an anchor the list itself calls usable.
    everything = _call("thresholds")
    usable_everywhere = {row["anchor_id"] for row in everything["anchors"] if row["usable_zones"] == "true"}
    for rec in everything["use_case_recommendations"]:
        if rec["use_case"] in ("set_zones", "session_targeting") and rec["recommended_anchor"] is not None:
            assert rec["recommended_anchor"] in usable_everywhere, rec


def test_a_usable_power_anchor_still_comes_before_the_lthr(athlete):
    _call("declare_threshold", sport="bike", anchor="ftp", value=262, protocol="ftp_20min",
          declared_date=fx.TODAY.isoformat())
    recs = {rec["use_case"]: rec for rec in _call("thresholds", sport="bike")["use_case_recommendations"]}
    assert recs["set_zones"]["recommended_anchor"] == "ftp"
    assert recs["session_targeting"]["recommended_anchor"] == "ftp"


def test_the_recommendation_rule_is_named_once():
    from traen.analytics.threshold_state.service import ZONE_ANCHOR_PRIORITY
    from traen.db.models import AnchorId, AnchorSport

    assert ZONE_ANCHOR_PRIORITY[AnchorSport.CYCLING][-1] is AnchorId.LTHR_CYCLING
    assert ZONE_ANCHOR_PRIORITY[AnchorSport.RUNNING][-1] is AnchorId.LTHR_RUNNING
    assert ZONE_ANCHOR_PRIORITY[AnchorSport.SWIMMING] == (AnchorId.CSS,)


# ── #9: one status per anchor, stated the same way ──────────────────────────

#: The fixture's anchors and the one status each must read everywhere.
EXPECTED_STATUS = {
    "ftp": "stale", "lthr_bike": "current", "threshold_pace": "current", "lthr_run": "provisional",
    "hr_max_run": "current", "css": "current", "critical_power": "unsupported", "w_prime": "unsupported",
    "hr_max_bike": "unsupported", "lt1_power": "unsupported", "critical_speed": "unsupported",
    "d_prime": "unsupported", "lt1_pace": "unsupported", "lt1_pace_swim": "unsupported",
}


def test_the_pipeline_gives_each_anchor_one_status(athlete):
    import time_machine

    from traen.analytics.threshold_state.status import anchor_statuses
    from traen.analytics.zones_view import normalise_as_of
    from traen.db.context import use_athlete
    from traen.db.session import open_session

    with time_machine.travel(fx.CLOCK, tick=False), use_athlete(athlete), open_session() as s:
        statuses = anchor_statuses(s, as_of=normalise_as_of(None))
    assert {standing.name: standing.status.value for standing in statuses.values()} == EXPECTED_STATUS
    ftp = next(standing for standing in statuses.values() if standing.name == "ftp")
    assert ftp.use("load uses it as a fallback").model_dump(mode="json") == {
        "anchor": "ftp", "sport": "bike", "status": "stale", "display": "250 W", "source": "protocol_test",
        "date": fx.FTP_TEST_DAY.isoformat(), "use": "load uses it as a fallback",
    }


def test_the_stale_ftp_is_stated_the_same_way_by_every_tool(athlete):
    stale_on = fx.FTP_TEST_DAY.isoformat()

    # thresholds: the anchor has its row, with the evidence the status names; nothing prescribes from it.
    view = _call("thresholds")
    rows = {row["anchor_id"]: row for row in view["anchors"]}
    assert {name: row["status"] for name, row in rows.items()} == {
        name: status for name, status in EXPECTED_STATUS.items() if status != "unsupported"
    }
    ftp = rows["ftp"]
    assert (ftp["value"], ftp["source_date"], ftp["staleness"], ftp["usable_zones"]) == (250.0, stale_on, "stale",
                                                                                         "false")
    assert sorted(n for names in view["unsupported"].values() for n in names) == sorted(
        name for name, status in EXPECTED_STATUS.items() if status == "unsupported"
    )

    # athlete_overview: the same status in its anchors table, and the same "unsupported".
    section = _overview_section(_call("athlete_overview", sections=["thresholds"])["text"], 2)
    table = {row["anchor"]: row for row in _tsv_after(section, "sport\tanchor\tstatus")}
    assert {name: row["status"] for name, row in table.items()} == {
        name: status for name, status in EXPECTED_STATUS.items() if status != "unsupported"
    }
    assert (table["ftp"]["sport"], table["ftp"]["value"], table["ftp"]["date"]) == ("bike", "250 W", stale_on)

    # training_load: the load anchors of the window's sports, and what the load did with each.
    load = {row["anchor"]: row for row in _call("training_load")["anchors"]}
    assert set(load) == {"ftp", "lthr_bike", "threshold_pace", "lthr_run", "css"}
    assert (load["ftp"]["status"], load["ftp"]["display"], load["ftp"]["date"]) == ("stale", "250 W", stale_on)
    assert load["ftp"]["use"] == "load uses it as a fallback"
    assert load["lthr_bike"]["use"] == "load uses it" and load["lthr_run"]["use"] == "load does not use it"

    # plan_audit: the anchors the plan targets, and the stale one's flag names its status.
    audit = _call("plan_audit", start=fx.NEXT_MONDAY.isoformat())
    audited = {row["anchor"]: row for row in audit["anchors"]}
    assert set(audited) == {"ftp", "lthr_bike", "threshold_pace", "lthr_run", "css"}
    assert (audited["ftp"]["status"], audited["ftp"]["date"]) == ("stale", stale_on)
    (flag,) = [f for week in audit["weeks"] for f in week.get("flags", []) if f["code"] == "STALE_ANCHOR_TARGETS"]
    assert "ftp is stale" in flag["message"] and flag["session_ids"] == ["s_tkaplan001"]
    assert not any(note.startswith("thresholds used") for note in audit["notes"])

    # training_forecast: the same five, and what the estimates did with each.
    forecast = _call("training_forecast")
    assert "thresholds_used" not in forecast
    projected = {row["anchor"]: row for row in forecast["anchors"]}
    assert (projected["ftp"]["status"], projected["ftp"]["date"]) == ("stale", stale_on)
    assert projected["ftp"]["use"].startswith("not used")
    assert projected["css"]["use"].startswith("used")

    # One status per anchor across all five.
    for surface in (load, audited, projected):
        for name, row in surface.items():
            assert row["status"] == EXPECTED_STATUS[name], (name, row)


def test_the_status_and_what_the_sync_scores_with_rest_on_one_predicate(athlete):
    """`current` is exactly what the targeting read admits (`status.stands_behind`, which
    `zones_view` reads too): every current anchor the sync scores with is its `fresh` pick,
    and no other status ever is — a stale one is at most a fallback, a provisional one at most
    the pipeline's own estimate."""
    import time_machine

    from traen.analytics.threshold_state.status import AnchorStatus, anchor_statuses
    from traen.analytics.zones_view import RESOLVER_TO_ANCHOR, normalise_as_of, transform_anchors
    from traen.db.context import use_athlete
    from traen.db.session import open_session

    with time_machine.travel(fx.CLOCK, tick=False), use_athlete(athlete), open_session() as s:
        as_of = normalise_as_of(None)
        statuses = anchor_statuses(s, as_of=as_of)
        scored = transform_anchors(s, as_of=as_of)
    allowed = {
        AnchorStatus.CURRENT: {"fresh"},
        AnchorStatus.STALE: {"stale_admitted", "provisional_estimate", None},
        AnchorStatus.PROVISIONAL: {"provisional_estimate", None},
        AnchorStatus.UNSUPPORTED: {None},
    }
    seen = set()
    for field, (_, anchor_id, _) in RESOLVER_TO_ANCHOR.items():
        status = statuses[anchor_id].status
        use = scored[field].status if field in scored else None
        assert use in allowed[status], (field, status, use)
        seen.add((status, use))
    # The fixture reaches the three cases that matter: current, a stale fallback, a provisional
    # number nothing scores with.
    assert {(AnchorStatus.CURRENT, "fresh"), (AnchorStatus.STALE, "stale_admitted"),
            (AnchorStatus.PROVISIONAL, None)} <= seen


def test_a_stale_test_beside_a_newer_bare_number_is_stale_and_names_the_number(athlete):
    """A number the athlete said since does not displace the aged-out test, and nothing it says
    is hidden: the status is the test's, and the number is named beside it."""
    _call("declare_threshold", sport="bike", anchor="ftp", value=262)
    ftp = next(row for row in _call("thresholds", sport="bike")["anchors"] if row["anchor_id"] == "ftp")
    assert (ftp["status"], ftp["source_type"], ftp["value"]) == ("stale", "protocol_test", 250.0)
    assert any("manual_entry 262 W" in note and "not selected" in note for note in ftp["newer_candidates"])
    load = {row["anchor"]: row for row in _call("training_load")["anchors"]}
    assert (load["ftp"]["status"], load["ftp"]["use"]) == ("stale", "load uses it as a fallback")
    # And the other three say the same of it: the test's status, the test's evidence.
    section = _overview_section(_call("athlete_overview", sections=["thresholds"])["text"], 2)
    table = {row["anchor"]: row for row in _tsv_after(section, "sport\tanchor\tstatus")}
    assert (table["ftp"]["status"], table["ftp"]["value"]) == ("stale", "250 W")
    audit = _call("plan_audit", start=fx.NEXT_MONDAY.isoformat())
    assert {(r["anchor"], r["status"], r["display"]) for r in audit["anchors"] if r["anchor"] == "ftp"} == {
        ("ftp", "stale", "250 W")
    }
    assert any(f["code"] == "STALE_ANCHOR_TARGETS" for week in audit["weeks"] for f in week.get("flags", []))
    forecast = {row["anchor"]: row for row in _call("training_forecast")["anchors"]}
    assert (forecast["ftp"]["status"], forecast["ftp"]["display"]) == ("stale", "250 W")


# ── the gap: the overview's tests carry their activity_key ──────────────────


def test_the_overviews_test_table_carries_each_tests_activity_key(athlete):
    """The test sessions are in section 2b, ``tests``, one call from the default set (WORKLOG D203)."""
    section = _overview_section(_call("athlete_overview", sections=["tests"])["text"], "2b")
    tests = _tsv_after(section, "date\tsport\ttitle")
    assert {row["title"]: row["activity_key"] for row in tests} == {
        "FTP test 20 min": fx.FTP_TEST_KEY, "Threshold run test": fx.RUN_TEST_KEY,
    }
    # The key is the handle test_review takes: the path from a test to its review.
    key = next(row["activity_key"] for row in tests if row["title"] == "Threshold run test")
    assert _call("test_review", activity_key=key, protocol="threshold_pace_30min")["usable_anchors"]
