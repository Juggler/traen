"""The four toolkit tools on the MCP surface (epic #318, #320).

Reads with honest annotations — three published (`session_context`,
`session_structure`, `session_stats`), `session_series` optional — each serving
exactly what its read returns and no citation (the MCP pivot took the blocks off
every tool). The tool docstrings carry the semantics; nothing here restates them, it checks the surface:
the statistics arrive as text and are validated into their spec before the tool
runs, `session_stats` publishes the grammar of its segments and statistics as
patterns (the toolkit evaluation's item 5), and each definition fits the pivot's
budget.
"""

from __future__ import annotations

import re
import time

import anyio
import pytest
import time_machine
from pydantic import ValidationError

from tests.traen import session_analysis_fixtures as fx
from traen.analytics.session_analysis import toolkit_reads
from traen.app import tools
from traen.app.mcp.toolspec import build_specs, schema_for, spec_for, validated_arguments
from traen.app.surface import use_tool_caller
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import use_subject
from traen.schemas.segment_id import SEGMENT_ID_PATTERN
from traen.schemas.session_analysis import SessionContext, SessionSeries, SessionStats, SessionStructure
from traen.schemas.stat_vocabulary import MAX_STAT_TEXT_CHARS, STAT_NAMES, STAT_TEXT_PATTERN, StatSpec

TOOLKIT = ("session_context", "session_structure", "session_series", "session_stats")


@pytest.fixture(autouse=True)
def _names_its_surface():
    """A tool call names its calling surface: the athlete's own Claude on /mcp."""
    with use_tool_caller("mcp"):
        yield


@pytest.fixture
def ride():
    with time_machine.travel(fx.CLOCK, tick=False):
        return fx.seed_five_by_five()


def _call(name: str, **kwargs) -> dict:
    with time_machine.travel(fx.CLOCK, tick=False), use_subject(fx.SUBJECT):
        return getattr(tools, name)(**kwargs)


#: The three published; ``session_series`` is optional (the MCP pivot's runbook, §3).
PUBLISHED = ("session_context", "session_structure", "session_stats")


def test_three_tools_are_published_reads_and_the_series_an_optional_one():
    names = {name for name, _ in tools.iter_tools()}
    assert set(PUBLISHED) <= names and "session_series" not in names
    assert "session_series" in {name for name, _ in tools.iter_optional_tools()}
    for name in TOOLKIT:
        assert getattr(tools, name) in tools._READ_ONLY, name
        assert tools.tool_annotations(getattr(tools, name))["readOnlyHint"] is True, name
    # The published three are built with the schema their signatures declare.
    specs = {s.name: s for s in build_specs("toolkit@example.invalid", caller="mcp", allow=set(TOOLKIT))}
    assert set(specs) == set(PUBLISHED)


#: Each statistic as the published schema takes it, and the spec it must become.
STATS_AS_TEXT = {
    "value_at(120)": StatSpec(stat="value_at", t_s=120),
    "mean": StatSpec(stat="mean"),
    "time_above(250)": StatSpec(stat="time_above", x=250.0),
    "time_in_band": StatSpec(stat="time_in_band"),
    "time_in_band(240..260)": StatSpec(stat="time_in_band", low=240.0, high=260.0),
    "time_in_band(±10%)": StatSpec(stat="time_in_band", tolerance_pct=10.0),
}
#: Text that is not a statistic, or not one the vocabulary closes on: refused before the tool runs.
STATS_REFUSED = ("kurtosis", "mean(5)", "value_at", "value_at(1.5)", "time_above(x)", "time_in_band(260..240)",
                 "time_in_band(±60%)", "")


@pytest.mark.parametrize("tool,rest,items", [
    ("session_stats", {"activity_key": fx.KEY, "segments": ["rep:1"], "channels": ["power"]},
     {"type": "string", "pattern": STAT_TEXT_PATTERN}),
    # Optional, and 52 characters under its cap: the pattern would cost it some 440 more, so it
    # publishes the bare string until it is published itself (the parser holds it either way).
    ("session_compare", {"activity_key": fx.KEY, "a": "rep:1", "b": "rep:5", "channels": ["power"]},
     {"type": "string"}),
])
def test_a_statistic_is_published_as_text_and_validated_into_its_spec_before_the_tool_runs(tool, rest, items):
    """The MCP pivot's schema slimming (runbook §2): the stat spec's object schema cost
    each tool that takes one some 1,400 characters; the text form is a string on every
    binder — on session_stats with the text's grammar as its pattern — and the same closed
    vocabulary still holds: an invented member, a misplaced or missing parameter is
    refused by validation, before any stream is read."""
    fn = getattr(tools, tool)
    schema = schema_for(fn)
    assert schema["properties"]["stats"]["items"] == items
    assert schema["properties"]["stats"]["minItems"] == 1
    published = spec_for(tool, fn, "toolkit@example.invalid", caller="mcp").json_schema
    assert published["properties"]["stats"]["items"] == items
    args = validated_arguments(fn, {**rest, "stats": list(STATS_AS_TEXT)})
    assert args["stats"] == list(STATS_AS_TEXT.values())
    assert all(type(spec) is StatSpec for spec in args["stats"])
    for bad in STATS_REFUSED:
        with pytest.raises(ValidationError):
            validated_arguments(fn, {**rest, "stats": [bad]})
    # The object form is not the published contract.
    with pytest.raises(ValidationError, match="a statistic is text"):
        validated_arguments(fn, {**rest, "stats": [{"stat": "mean"}]})


#: The forms each refusal names, as the athlete's Claude reads them back.
SEGMENT_FORMS = "expected warmup | cooldown | steady | rep:N | rest:N | work:N | recovery:N | unmatched:N | t:START-END"


def test_session_stats_publishes_its_two_grammars_and_refuses_a_typo_before_the_read(ride, monkeypatch):
    """The toolkit evaluation's item 5: a segment id and a statistic are mini-syntaxes, and
    until their grammars were in the schema a typo failed only once the read ran. Both are
    now patterns on the published items, and a malformed value fails argument validation,
    naming the forms it takes — through the handler ``/mcp`` runs, before any read."""
    import traen.analytics.session_analysis.toolkit_reads as reads

    (spec,) = build_specs(fx.SUBJECT, caller="mcp", allow={"session_stats"})
    properties = spec.json_schema["properties"]
    assert properties["segments"]["items"] == {"type": "string", "pattern": SEGMENT_ID_PATTERN}
    assert properties["stats"]["items"] == {"type": "string", "pattern": STAT_TEXT_PATTERN}
    real, reads_run = reads.session_stats, []

    def counted(*args, **kwargs):
        reads_run.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(reads, "session_stats", counted)
    base = {"activity_key": fx.KEY, "segments": ["rep:3"], "channels": ["power"], "stats": ["mean"]}
    for field, typo, forms in (
        ("segments", ["lap:3"], SEGMENT_FORMS),
        ("segments", ["rep:0"], SEGMENT_FORMS),
        ("segments", ["t:0-60s"], SEGMENT_FORMS),
        ("stats", ["time_in_band(240-260)"], "time_in_band takes nothing (the prescribed target), LO..HI or ±P%"),
        ("stats", ["valueat(120)"], "the vocabulary is mean, median, min, max"),
    ):
        refused = anyio.run(spec.handler, {**base, field: typo})
        assert refused.is_error and "invalid arguments for session_stats" in refused.output, (typo, refused.output)
        assert forms in refused.output, (typo, refused.output)
    assert reads_run == []
    served = anyio.run(spec.handler, {**base, "segments": ["rep:3", "t:0-60"]})
    assert not served.is_error, served.output
    assert len(reads_run) == 1


def test_a_refused_statistic_reaches_the_caller_as_an_argument_error_and_no_read_runs(ride):
    """Through the handler a model calls: the refusal names what the vocabulary takes."""
    handler = spec_for("session_stats", tools.session_stats, fx.SUBJECT, caller="chat").handler
    out = anyio.run(handler, {"activity_key": fx.KEY, "segments": ["rep:1"], "channels": ["power"],
                              "stats": ["kurtosis"]})
    assert out.is_error and "invalid arguments for session_stats" in out.output
    assert "unknown statistic 'kurtosis'" in out.output and "time_in_band" in out.output
    served = anyio.run(handler, {"activity_key": fx.KEY, "segments": ["rep:3"], "channels": ["power"],
                                 "stats": ["time_in_band", "value_at(290)"]})
    assert not served.is_error, served.output
    assert '"time_in_band(target)"' in served.output and '"value_at(290)"' in served.output
    # The handler validates on the server's event loop: a megabyte of statistic is refused
    # by its length at once, and not echoed back.
    started = time.perf_counter()
    huge = anyio.run(handler, {"activity_key": fx.KEY, "segments": ["rep:1"], "channels": ["power"],
                               "stats": ["time_in_band(target" + " " * 1_000_000 + "x%)"]})
    assert time.perf_counter() - started < 1.0
    assert huge.is_error and f"at most {MAX_STAT_TEXT_CHARS} characters" in huge.output
    assert len(huge.output) < 2_000, len(huge.output)


def test_each_tool_serves_exactly_its_read_and_no_citation(ride):
    structure = _call("session_structure", activity_key=fx.KEY)
    # The published text form; the read below takes the object form, and both read alike.
    stats = _call("session_stats", activity_key=fx.KEY, segments=["rep:3"], channels=["power"],
                  stats=["time_in_band", "mean"])
    series = _call("session_series", activity_key=fx.KEY, channels=["power"], window=["rep:1"], step_s=10)
    context = _call("session_context", activity_key=fx.KEY)
    SessionStructure.model_validate(structure)
    SessionStats.model_validate(stats)
    SessionSeries.model_validate(series)
    SessionContext.model_validate(context)
    assert context["as_of"] == fx.AS_OF
    served = {
        "session_structure": (structure, {"activity_key": fx.KEY}),
        "session_stats": (stats, {"activity_key": fx.KEY, "segments": ["rep:3"], "channels": ["power"],
                                  "stats": [{"stat": "time_in_band"}, {"stat": "mean"}]}),
        "session_series": (series, {"activity_key": fx.KEY, "channels": ["power"], "window": ["rep:1"],
                                    "step_s": 10, "smooth_s": None}),
        "session_context": (context, {"activity_key": fx.KEY, "as_of": fx.AS_OF}),
    }
    with use_athlete(ride), open_session() as s:
        for tool, (payload, args) in served.items():
            assert "citation" not in payload, tool
            assert getattr(toolkit_reads, tool)(s, **args) == payload, tool


def test_a_result_id_prefix_resolves_to_the_durable_key(ride):
    full = _call("session_structure", activity_key=fx.KEY)
    assert "id" not in full  # the transient row id is not served; the durable key is
    by_prefix = _call("session_structure", activity_key=fx.result_id(ride)[:8])
    assert by_prefix == full
    assert by_prefix["activity_key"] == fx.KEY


def test_the_series_docstring_names_the_bound_the_code_enforces():
    from traen.analytics.session_analysis.series import MAX_POINTS

    assert f"Over {MAX_POINTS:,} values (points × channels) is refused" in " ".join(
        tools.session_series.__doc__.split()
    )


#: The whole toolkit, published and optional.
ALL_SEVEN = ("session_context", "session_structure", "session_stats", "session_series", "session_kinetics",
             "session_compare", "session_history")


def test_every_toolkit_definition_fits_the_budget_and_names_only_published_tools():
    """The MCP pivot's description budget (runbook §2), held for every toolkit tool —
    the optional ones too, so publishing one costs no rework: a description of at most
    400 characters, each parameter's at most 100, the whole definition (description +
    schema, as /mcp publishes them) within its cap. And a description that names a tool
    names one the registry publishes: the athlete's Claude cannot call any other."""
    import json

    from tests.traen.app.tool_sets import DROPPED_TOOLS, MERGED_AWAY
    from traen.app.mcp.budget import tool_cap
    from traen.app.mcp.toolspec import description_for

    published = {name for name, _ in tools.iter_tools()}
    registered = published | {name for name, _ in tools.iter_optional_tools()}
    assert set(ALL_SEVEN) <= registered and "session_recovery" not in registered
    assert not hasattr(tools, "session_recovery")  # merged away: the adapter is gone, not only unregistered
    # Every tool name the registry has ever held, published or not.
    tool_names = registered | DROPPED_TOOLS | MERGED_AWAY
    for name in ALL_SEVEN:
        fn = getattr(tools, name)
        description, schema = description_for(fn), schema_for(fn)
        assert len(description) <= 400, (name, len(description))
        for param, body in schema["properties"].items():
            assert len(body.get("description", "")) <= 100, (name, param)
        size = len(description) + len(json.dumps(schema, ensure_ascii=False))
        assert size <= tool_cap(name), (name, size)
        text = " ".join([description, *(b.get("description", "") for b in schema["properties"].values())])
        named = {word for word in re.findall(r"\b[a-z]+_[a-z_]+\b", text) if word in tool_names}
        assert named <= published, (name, sorted(named - published))


def test_the_stats_description_teaches_only_text_the_parser_takes():
    """The statistics are text, and the description is what a model writes them from:
    every member is named, every ``name(…)`` form it shows parses once its placeholder is
    filled (it once taught ``value_at(T s)``, which the parser refuses) and is text the
    published pattern admits, and the default band is the comparator's tolerance. The
    parameter itself carries the grammar as its pattern, so it needs no example."""
    from traen.analytics.adherence import TARGET_TOLERANCE_PCT
    from traen.app.mcp.toolspec import description_for

    said = " ".join(description_for(tools.session_stats).split())
    assert all(name in said for name in STAT_NAMES)
    filled = {"T": "120", "X": "250", "LO..HI": "240..260", "±P%": "±10%"}
    forms = re.findall(r"\b([a-z_]+)\(([^()]*)\)", said)
    assert {name for name, _ in forms} == {"value_at", "time_above", "time_below", "time_in_band"}
    for name, placeholder in forms:
        assert placeholder in filled, f"{name}({placeholder}) is not a form the grammar has"
        StatSpec.parse(f"{name}({filled[placeholder]})")
        assert re.fullmatch(STAT_TEXT_PATTERN, f"{name}({filled[placeholder]})")
    assert f"±{TARGET_TOLERANCE_PCT * 100:g} %" in said
    assert "description" not in schema_for(tools.session_stats)["properties"]["stats"]


def test_the_series_bound_reaches_the_caller_as_a_refusal(ride):
    with pytest.raises(ValueError, match="MAX_POINTS"):
        _call("session_series", activity_key=fx.KEY, channels=["power", "hr", "speed", "cadence"], window=["t:0-3660"])


