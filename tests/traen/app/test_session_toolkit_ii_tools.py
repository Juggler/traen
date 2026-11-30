"""The three toolkit II tools (epic #318, #321).

Optional reads with honest annotations — implemented and valid, unpublished
(the MCP pivot's runbook, §3) — each serving exactly what its read
returns and no citation, clock-free for their arguments (the signature form of
session_history reads on the athlete's today), and the same call twice serving
the same result. ``session_recovery`` was the fourth until the pivot folded it
into ``session_kinetics``: a rest's ``hr`` carries the recovery block there. The
tool docstrings carry the semantics; nothing here restates them, it checks the
surface.
"""

from __future__ import annotations

import pytest
import time_machine
from pydantic import ValidationError

from tests.traen import session_analysis_fixtures as fx
from traen.analytics.session_analysis import toolkit_reads
from traen.app import tools
from traen.app.mcp.toolspec import build_specs, schema_for, validated_arguments
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import use_subject
from traen.schemas.session_analysis import (
    SessionCompare,
    SessionContext,
    SessionHistory,
    SessionKinetics,
)

TOOLKIT_II = ("session_kinetics", "session_compare", "session_history")
SIGNATURE = "bike|plan:threshold|intervals|5x|work=270-390s|rest=210-300s|target=percent:ftp"


@pytest.fixture
def two_rides():
    with time_machine.travel(fx.CLOCK, tick=False):
        aid = fx.seed_five_by_five()
        fx.seed_comparable_ride()
    return aid


def _call(name: str, **kwargs) -> dict:
    with time_machine.travel(fx.CLOCK, tick=False), use_subject(fx.SUBJECT):
        return getattr(tools, name)(**kwargs)


def test_the_three_tools_are_optional_reads_mcp_is_not_built_with():
    names = {name for name, _ in tools.iter_tools()}
    optional = {name for name, _ in tools.iter_optional_tools()}
    assert set(TOOLKIT_II) <= optional and not set(TOOLKIT_II) & names
    # Merged away: the recovery read is neither published, optional nor a read of its own.
    assert "session_recovery" not in names | optional
    assert not hasattr(toolkit_reads, "session_recovery")
    for name in TOOLKIT_II:
        assert tools.tool_annotations(getattr(tools, name))["readOnlyHint"] is True, name
    # Unpublished: /mcp is not built with one.
    assert build_specs("toolkit@example.invalid", caller="mcp", allow=set(TOOLKIT_II)) == []
    # The compare's statistics are the same text session_stats takes, validated into the same spec.
    compare_schema = schema_for(tools.session_compare)
    assert compare_schema["properties"]["stats"]["items"] == {"type": "string"}
    args = validated_arguments(tools.session_compare, {
        "activity_key": fx.KEY, "a": "rep:1", "b": "rep:5", "channels": ["power"], "stats": ["value_at(10)"],
    })
    assert args["stats"][0].t_s == 10
    with pytest.raises(ValidationError, match="unknown statistic 'vibes'"):
        validated_arguments(tools.session_compare, {
            "activity_key": fx.KEY, "a": "rep:1", "b": "rep:5", "channels": ["power"], "stats": ["vibes"],
        })
    # months is bounded on the surface, fit defaults off, and the history selectors are both optional.
    history_schema = schema_for(tools.session_history)
    months = history_schema["properties"]["months"]
    assert {k: months[k] for k in ("type", "minimum", "maximum")} == {"type": "integer", "minimum": 1, "maximum": 24}
    assert "anyOf" not in months and "default" not in months
    assert history_schema.get("required", []) == []
    assert schema_for(tools.session_kinetics)["properties"]["fit"]["default"] is False


def test_each_tool_serves_exactly_its_read_and_no_citation(two_rides):
    kinetics = _call("session_kinetics", activity_key=fx.KEY, segment="rep:5", channel="hr", fit=True)
    rest = _call("session_kinetics", activity_key=fx.KEY, segment="rest:1", channel="hr")
    compare = _call("session_compare", activity_key=fx.KEY, a="rep:1", b="rep:1", channels=["power", "hr"],
                    stats=["mean"], b_activity_key=fx.COMPARABLE_KEY)
    same = _call("session_compare", activity_key=fx.KEY, a="rep:1", b="rep:5", channels=["power"],
                 stats=["mean"])
    history = _call("session_history", activity_key=fx.KEY)
    by_signature = _call("session_history", signature=SIGNATURE, months=2)
    SessionKinetics.model_validate(kinetics)
    SessionKinetics.model_validate(rest)
    SessionCompare.model_validate(compare)
    SessionHistory.model_validate(history)
    SessionHistory.model_validate(by_signature)
    assert "recovery" not in kinetics and rest["recovery"]["preceding_rep"] == "rep:1"
    assert rest["plateau_reached"] == "not_applicable"
    assert [m["activity_key"] for m in by_signature["matches"]] == [fx.KEY, fx.COMPARABLE_KEY]
    stats = [{"stat": "mean"}]  # the spec's object form; both forms read alike
    served = [
        ("session_kinetics", kinetics, {"activity_key": fx.KEY, "segment": "rep:5", "channel": "hr", "fit": True}),
        ("session_kinetics", rest, {"activity_key": fx.KEY, "segment": "rest:1", "channel": "hr"}),
        ("session_compare", compare, {"activity_key": fx.KEY, "a": "rep:1", "b": "rep:1",
                                      "channels": ["power", "hr"], "stats": stats,
                                      "b_activity_key": fx.COMPARABLE_KEY}),
        ("session_compare", same, {"activity_key": fx.KEY, "a": "rep:1", "b": "rep:5", "channels": ["power"],
                                   "stats": stats}),
        # The activity_key form needs no day; the signature form reads on the athlete's today.
        ("session_history", history, {"activity_key": fx.KEY, "months": 6}),
        ("session_history", by_signature, {"signature": SIGNATURE, "months": 2, "as_of": fx.AS_OF}),
    ]
    with use_athlete(two_rides), open_session() as s:
        for tool, payload, args in served:
            assert "citation" not in payload, tool
            assert getattr(toolkit_reads, tool)(s, **args) == payload, tool
    for side in ("a", "b"):
        assert "citation" not in compare[side]


def test_the_same_kinetics_call_twice_is_the_same_result(two_rides):
    """The reproducibility half of the measurable claim, on the served surface."""
    once = _call("session_kinetics", activity_key=fx.KEY, segment="rep:3", channel="hr")
    twice = _call("session_kinetics", activity_key=fx.KEY, segment="rep:3", channel="hr")
    assert once == twice and once["plateau_reached"] == "false"
    settled = _call("session_kinetics", activity_key=fx.COMPARABLE_KEY, segment="rep:3", channel="hr")
    assert settled["plateau_reached"] == "true" and settled != once
    assert "PLATEAU_SLOPE_BOUND_PCT_PER_MIN" in settled["decided_by"]


def test_the_context_comparables_are_filled_on_the_served_surface(two_rides):
    context = _call("session_context", activity_key=fx.KEY)
    SessionContext.model_validate(context)
    comparables = context["comparables"]
    assert comparables["status"] == "carried" and comparables["signature"] == SIGNATURE
    assert [m["activity_key"] for m in comparables["sessions"]] == [fx.COMPARABLE_KEY]
    assert comparables["sessions"][0]["anchors"]["values"] == {"ftp": fx.COMPARABLE_FTP}
    assert "assessments" not in comparables["sessions"][0]
    with use_athlete(two_rides), open_session() as s:
        assert toolkit_reads.session_context(s, activity_key=fx.KEY, as_of=fx.AS_OF) == context


def test_the_context_names_its_activity_by_the_durable_key_only(two_rides):
    # The analytics row id is minted again by every transform; the key is the durable name (WP42, F53).
    activity = _call("session_context", activity_key=fx.KEY)["activity"]
    assert activity["activity_key"] == fx.KEY and "id" not in activity


def test_a_result_id_prefix_resolves_to_the_durable_key(two_rides):
    full = _call("session_kinetics", activity_key=fx.KEY, segment="rest:2", channel="hr")
    by_prefix = _call("session_kinetics", activity_key=fx.result_id(two_rides)[:8], segment="rest:2", channel="hr")
    assert by_prefix == full
    assert by_prefix["activity_key"] == fx.KEY
    cross = _call("session_compare", activity_key=fx.KEY, a="rep:1", b="rep:1", channels=["power"],
                  stats=["mean"], b_activity_key=fx.result_id(two_rides, fx.COMPARABLE_KEY)[:8])
    assert cross["b"]["activity_key"] == fx.COMPARABLE_KEY


def test_the_docstrings_name_the_constants_the_code_enforces():
    """A description states a bound in words; the number it states is the code's."""
    from traen.analytics.session_analysis.compare import MATCHED_POWER_TOLERANCE_PCT
    from traen.analytics.session_analysis.history import HISTORY_MONTHS, MAX_HISTORY, MAX_HISTORY_MONTHS
    from traen.analytics.session_analysis.kinetics import PLATEAU_SLOPE_BOUND_PCT_PER_MIN, TIME_TO_PCTS
    from traen.analytics.session_analysis.recovery import HRR_AFTER_S

    def said(fn) -> str:
        return " ".join(fn.__doc__.split())

    kinetics = said(tools.session_kinetics)
    assert f"within {PLATEAU_SLOPE_BOUND_PCT_PER_MIN:g} % of its mean per minute" in kinetics
    assert "/".join(str(p) for p in TIME_TO_PCTS) + " %" in kinetics
    assert "drop at " + "/".join(str(s) for s in HRR_AFTER_S) + " s" in kinetics
    assert f"±{MATCHED_POWER_TOLERANCE_PCT:g} % of side a's mean power" in said(tools.session_compare)
    history = said(tools.session_history)
    assert f"at most {MAX_HISTORY}" in history and f"the {HISTORY_MONTHS} months before" in history
    # The surface's bound on months IS the read's bound (the annotation is a literal).
    months = schema_for(tools.session_history)["properties"]["months"]
    assert months["maximum"] == MAX_HISTORY_MONTHS
    assert f"Default {HISTORY_MONTHS}." in schema_for(tools.session_history)["properties"]["months"]["description"]


def test_the_comments_name_the_constants_the_code_enforces():
    """The bounds that left the descriptions for the comments above each tool (the pivot's
    budget) are still stated as ``NAME = value``; each value stated is the code's, so a
    comment cannot drift from the constant it explains."""
    import inspect
    import re
    from fractions import Fraction

    from traen.analytics.session_analysis import compare, history, kinetics, series
    from traen.app.tools import session_analysis as adapters

    lines = inspect.getsource(adapters).splitlines()
    comments = " ".join(line.strip().removeprefix("#").strip() for line in lines if line.strip().startswith("#"))
    stated = dict(re.findall(r"\b([A-Z][A-Z0-9_]*[A-Z0-9]) = ([0-9]+(?:[./][0-9]+)?)", comments))
    assert {"MIN_KINETICS_SAMPLES", "MIN_TAIL_SAMPLES", "MIN_MATCHED_BINS", "PLATEAU_TAIL_FRACTION",
            "MATCHED_POWER_TOLERANCE_PCT", "MAX_HISTORY", "HISTORY_MONTHS"} <= set(stated), sorted(stated)
    for name, value in stated.items():
        module = next(m for m in (kinetics, compare, history, series) if hasattr(m, name))
        assert Fraction(value) == Fraction(getattr(module, name)).limit_denominator(1000), (name, value)


def test_refusals_reach_the_caller_by_name(two_rides):
    with pytest.raises(ValueError, match="rep:9.*is not in this session's structure"):
        _call("session_kinetics", activity_key=fx.KEY, segment="rep:9", channel="hr")
    with pytest.raises(ValueError, match="exactly one of"):
        _call("session_history")
    with pytest.raises(ValueError, match="not a structure signature"):
        _call("session_history", signature="threshold 5x5")
