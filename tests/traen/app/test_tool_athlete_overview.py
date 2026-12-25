"""``athlete_overview`` — the measured brief as the athlete's own Claude reads it (the MCP
pivot).

What it must do: open on a default set of sections held to 16 000 characters, render any
named sections (or all of them) in the brief's order, say what it left out, stay
measured-only, read in a read-only transaction, and publish its section keys and a
definition inside the pivot's per-tool cap. Its thresholds section names the zones a
session target is served in, with their bounds; the evidence and the tests behind the anchors
are section 2b, ``tests``, outside the default set (WORKLOG D203).

The section names are the overview package's own (the toolkit evaluation's item 11): the
key each section's heading is rendered under, registered once in ``build.SECTIONS``, the
same at every depth the budget sets, and the enum the tool publishes is read off them.
"""

from __future__ import annotations

import datetime as dt
import json
import typing
import uuid

import pytest
import time_machine

from tests.traen.analytics.overview.test_overview_brief import FORBIDDEN, SUBJECT, _seed
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.overview.build import SECTION_NAMES
from traen.app import tools
from traen.app.mcp.toolspec import build_specs, description_for, schema_for
from traen.app.tools import overview as overview_tool
from traen.db.context import use_athlete
from traen.db.models import (
    AnchorId,
    AnchorSport,
)
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.timezone import athlete_today


@pytest.fixture
def athlete() -> uuid.UUID:
    athlete_id = provision_user(SUBJECT)
    _seed(athlete_id)
    return athlete_id


def _call(**kwargs) -> dict:
    with use_subject(SUBJECT):
        return tools.athlete_overview(**kwargs)


def _headings(text: str) -> list[str]:
    return [line.split(".", 1)[0][3:] for line in text.splitlines() if line.startswith("## ")]


# ── the default set, any named set, all of it ───────────────────────────────


def test_the_default_read_is_the_opening_set_within_16000_characters(athlete):
    result = _call()
    assert result["sections"] == ["coverage", "thresholds", "yearly", "weekly", "daily"]
    assert overview_tool.DEFAULT_SET_MAX_CHARS == 16_000 and overview_tool.NAMED_MAX_CHARS == 50_000
    assert result["chars"] == len(result["text"]) <= 16_000
    assert result["text"].startswith(f"# ATHLETE OVERVIEW — {SUBJECT}")
    # The sections keep their numbers in the brief, so a reader sees what was left out.
    assert _headings(result["text"]) == ["1", "2", "3", "6", "11"]
    assert result["other_sections"] == [
        "tests", "scoring", "monthly", "intensity", "performance", "wellness", "key_sessions", "activities",
    ]
    assert "note" not in result


#: What section 2b, ``tests``, holds: each of its three history parts' opening words. This
#: athlete has no session titled as a test; test_toolkit_threshold_surface reads that table in 2b.
_EVIDENCE_TABLE = "all threshold evidence on record"
_TEST_SESSIONS = "sessions titled as tests"
_HR_MAXIMA = "session max HR per year"


def test_the_threshold_history_is_one_call_from_the_default_set(athlete):
    """Section 2 keeps each anchor's status today, the load model's anchors, the staleness bands,
    the zones and resting HR; its history (every piece of evidence on record, the test sessions,
    the HR maxima) is section 2b, ``tests``, named or in ``all`` (WORKLOG D203)."""
    default = _call()["text"]
    assert not {part for part in (_EVIDENCE_TABLE, _TEST_SESSIONS, _HR_MAXIMA) if part in default}
    assert "## 2b." not in default
    assert "each anchor's one status today" in default and "staleness bands" in default
    assert "zone sets a planned session's targets are served in" in default

    tests = _call(sections=["tests"])
    assert tests["sections"] == ["tests"] and _headings(tests["text"]) == ["2b"]
    assert "## 2b. Threshold evidence and tests" in tests["text"]
    assert _EVIDENCE_TABLE in tests["text"] and _HR_MAXIMA in tests["text"]
    assert "each anchor's one status today" not in tests["text"]

    whole = _call(sections=["all"])["text"]
    two, two_b, three = (whole.index(f"## {n}.") for n in ("2", "2b", "3"))
    assert two < whole.index("each anchor's one status today") < two_b < whole.index(_EVIDENCE_TABLE) < three


def test_named_sections_render_in_the_briefs_order_and_all_is_the_whole_brief(athlete):
    named = _call(sections=["activities", "intensity", "coverage"])
    assert named["sections"] == ["coverage", "intensity", "activities"]
    assert _headings(named["text"]) == ["1", "7", "12"]

    whole = _call(sections=["all"])
    assert whole["sections"] == list(SECTION_NAMES)
    assert _headings(whole["text"]) == ["1", "2", "2b", *(str(n) for n in range(3, 13))]
    assert "other_sections" not in whole
    assert whole["chars"] <= 50_000


def test_a_tight_budget_shrinks_the_windows_then_cuts_and_says_so(athlete):
    roomy = _call(sections=["daily"])
    tight = _call(sections=["daily"], max_chars=1_500)
    assert tight["chars"] <= 1_500 < roomy["chars"]
    assert tight["note"].startswith("cut at the character budget")


def test_only_the_performance_section_reads_the_duration_curves(athlete, monkeypatch):
    """Two curve reads a calendar year, and only ``performance`` prints them (the speed piece,
    WORKLOG D179): a set without it reads none and says what it said with them read. The clock
    stands still: the two builds compare text that prints the minute it was generated, and a run
    across a minute's turn read 00:52 in one and 00:53 in the other (CI, 2026-12-16)."""
    from traen.analytics.overview import collect as collect_module
    from traen.analytics.overview.build import fit, select
    from traen.analytics.overview.prepare import prepare
    from traen.memo import analytics_memo

    windows: list[tuple[str, dt.date]] = []
    real_curve = collect_module.get_duration_curve

    def get_duration_curve(session, *, sport, start, **kwargs):  # noqa: ANN001, ANN003
        windows.append((sport, start))
        return real_curve(session, sport=sport, start=start, **kwargs)

    monkeypatch.setattr(collect_module, "get_duration_curve", get_duration_curve)
    with time_machine.travel(dt.datetime.now(dt.UTC), tick=False):
        opening = _call()
        assert windows == []
        with use_athlete(athlete), analytics_memo(), open_session() as s:
            data = collect_module.collect(s, subject=SUBJECT)
            _, read_with_curves = fit(data, prepare(data), overview_tool.DEFAULT_SET_MAX_CHARS,
                                      composers=select(overview_tool.DEFAULT_SECTIONS))
    assert windows and read_with_curves == opening["text"]

    windows.clear()
    _call(sections=["performance"])
    assert {sport for sport, _ in windows} == {"bike", "run"}


def test_the_section_names_are_the_briefs_own_and_stable_at_every_depth(athlete):
    """One registry, in the overview package: each name is the key its composer renders
    the section's heading under, in the brief's order, at every rung of the depth ladder —
    a heading's window changes with the budget ("Last 42 days" to "Last 10 days"), its name
    does not. The brief's own composer list is the registry's."""
    from traen.analytics.overview.build import COMPOSERS, SECTIONS, compose
    from traen.analytics.overview.collect import collect
    from traen.analytics.overview.models import DEPTH_LADDER
    from traen.analytics.overview.prepare import prepare

    assert tuple(SECTIONS) == SECTION_NAMES and tuple(SECTIONS.values()) == COMPOSERS
    with use_athlete(athlete), open_session() as s:
        data = collect(s)
        prep = prepare(data)
        rungs = [compose(data, prep, depth) for depth in (DEPTH_LADDER[0], DEPTH_LADDER[-1])]
    for rendered in rungs:
        assert [section.key for section in rendered.sections] == list(SECTION_NAMES)
        assert [section.title.split(".", 1)[0] for section in rendered.sections] == [
            "1", "2", "2b", *(str(n) for n in range(3, 13))
        ]
    assert [s.title for s in rungs[0].sections] != [s.title for s in rungs[1].sections]
    assert set(overview_tool.DEFAULT_SECTIONS) <= set(SECTION_NAMES)


def test_a_selection_is_its_sections_in_the_briefs_order_and_an_unknown_name_is_refused():
    from traen.analytics.overview.build import SECTIONS, select

    assert select(["activities", "coverage", "activities"]) == (SECTIONS["coverage"], SECTIONS["activities"])
    with pytest.raises(ValueError, match="unknown overview section 'profile'; the sections are coverage, thresholds"):
        select(["coverage", "profile"])


def test_the_published_enum_is_the_section_names_through_the_mcp_handler(athlete):
    """The enum ``/mcp`` publishes is read off the package's names, plus ``all``; a named
    section renders exactly the heading registered under its name."""
    import anyio

    (spec,) = build_specs(SUBJECT, caller="mcp", allow={"athlete_overview"})
    listed = spec.json_schema["properties"]["sections"]
    assert listed["type"] == "array" and listed["items"]["enum"] == ["all", *SECTION_NAMES]
    out = json.loads(anyio.run(spec.handler, {"sections": ["key_sessions", "yearly"]}).output)
    assert out["sections"] == ["yearly", "key_sessions"] and _headings(out["text"]) == ["3", "10"]


# ── measured only, read only ────────────────────────────────────────────────


def test_nothing_declared_planned_or_said_reaches_the_tool(athlete):
    text = _call(sections=["all"])["text"]
    leaked = {source: marker for source, marker in FORBIDDEN.items() if marker in text}
    assert leaked == {}


def test_the_tool_reads_in_a_read_only_transaction_and_writes_nothing(athlete, monkeypatch):
    from sqlalchemy import event, text
    from sqlalchemy.engine import Engine

    import traen.analytics.overview.collect as collect_module
    from traen.memo import memo_active

    verbs: list[str] = []
    modes: list[tuple[str, bool]] = []

    def record(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        verbs.append(statement.lstrip().split(None, 1)[0].upper())

    real_collect = collect_module.collect

    def collect(session, **kwargs):  # noqa: ANN001, ANN003
        modes.append((session.execute(text("SHOW transaction_read_only")).scalar(), memo_active()))
        return real_collect(session, **kwargs)

    monkeypatch.setattr(collect_module, "collect", collect)
    event.listen(Engine, "before_cursor_execute", record)
    try:
        _call()
    finally:
        event.remove(Engine, "before_cursor_execute", record)
    # Read-only, and inside one request memo (its five pipeline passes share their reads).
    assert modes == [("on", True)]
    writes = {"INSERT", "UPDATE", "DELETE", "MERGE", "CREATE", "DROP", "ALTER", "TRUNCATE", "COPY"}
    assert set(verbs) & writes == set(), sorted(set(verbs))


# ── the zone names a session target is served in ───────────────────────────


def test_the_thresholds_section_names_the_served_zones_with_their_bounds(athlete):
    text = _call(sections=["thresholds"])["text"]
    # FTP 287 W from a protocol test: Coggan's six zones on it, the names validation accepts.
    assert (
        "bike power, of: ftp (W; FTP 287 W, current): "
        "Z1 …-158 | Z2 158-215 | Z3 215-258 | Z4 258-301 | Z5 301-344 | Z6 344-…"
    ) in text
    # No CSS on record: the names a swim target may use, and no bounds.
    assert (
        "swim pace, of: css: Recovery | Endurance | Tempo | Threshold | VO2max | Sprint "
        "(unsupported — no anchor on record" in text
    )
    # No other zone schema's names reach the brief (WP36 removed the last one).
    for schema in ("cycling_ftp7", "running_lthr5", "swimming_css_bands", "three_band_operational"):
        assert schema not in text


def test_the_zones_are_the_ones_thresholds_publishes_from_one_read(athlete, monkeypatch):
    """The WP6 review's R2: the overview and `thresholds` once built the served zones on
    two code paths. Both now read `threshold_state.view.served_zone_systems`: the same
    systems in the same order, the same zone names, and the anchor that sets them."""
    from traen.analytics.overview import collect
    from traen.analytics.threshold_state import view

    with use_subject(SUBJECT):
        published = tools.thresholds_state()["zones"]
    lines = [line for line in _call(sections=["thresholds"])["text"].splitlines() if ", of: " in line]
    assert [line.split(", of: ")[1].split(" ")[0].rstrip(":") for line in lines] == [z["of"] for z in published]
    for line, zone in zip(lines, published, strict=True):
        names = [row.split("\t")[0] for row in zone["bands"].splitlines()[1:]]
        rest = line.split(f", of: {zone['of']}", 1)[1]
        # "(unit; anchor, status): bands" where an anchor is on record, else ": names (unsupported …)".
        shown = rest.split("): ", 1)[1] if rest.startswith(" (") else rest[2:].split(" (unsupported")[0]
        assert [band.split(" ")[0] for band in shown.split(" | ")] == names, zone["of"]
    # And the overview's section is a rendering of that read, nothing computed beside it.
    calls = []
    original = view.served_zone_systems

    def spy(*args, **kwargs):
        calls.append(args[1])
        return original(*args, **kwargs)

    monkeypatch.setattr(collect, "served_zone_systems", spy)
    _call(sections=["thresholds"])
    assert calls == [("bike", "run", "swim")]


def test_a_stale_anchor_gives_reference_bounds_labelled_as_stale(athlete):
    """A CSS last tested 120 days ago (past its 84-day band; the pipeline reads a year)
    sets no zones today; its bounds are still worth reading, and say what they are. Pace
    bounds read fastest first."""
    with use_athlete(athlete), open_session() as s:
        add_candidate(s, AnchorSport.SWIMMING, AnchorId.CSS, 100 / 90.0, "m/s",
                      athlete_today() - dt.timedelta(days=120), derivation_method="test fixture",
                      evidence_ref={"recorded_via": "test"})
    text = _call(sections=["thresholds"])["text"]
    line = next(line for line in text.splitlines() if line.startswith("swim pace, of: css"))
    assert "CSS 1:30 /100 m, stale — reference only, not a current anchor" in line
    # 90 s/100 m: Tempo is 90-95 % of CSS speed and Threshold 95-102 % (D256), fastest first.
    assert "Tempo 1:35-1:40 | Threshold 1:28-1:35" in line and line.endswith("Sprint …-1:23")


# ── the published definition ────────────────────────────────────────────────


def test_the_description_lists_every_section_key():
    fn = tools.athlete_overview
    description = description_for(fn)
    for key in SECTION_NAMES:
        assert key in description, key
    # Only power and pace load is re-scored on today's anchors (`overview/fixed_load.py`); the rest
    # keeps its stored load, so the description claims no single fixed scale (WP42, F36b).
    flat = " ".join(description.split())
    assert "power and pace load worked out again on today's anchors" in flat and "one fixed scale" not in flat
    # The schema's vocabulary is the section names plus `all`, so no section is unreachable.
    assert typing.get_args(overview_tool.SectionChoice) == ("all", *SECTION_NAMES)
    schema = schema_for(fn)
    assert set(schema["properties"]) == {"sections", "max_chars"} and "required" not in schema


def test_the_mcp_handler_validates_its_arguments_and_returns_the_brief(athlete):
    import anyio

    (spec,) = build_specs(SUBJECT, caller="mcp", allow={"athlete_overview"})
    out = anyio.run(spec.handler, {"sections": ["coverage"], "max_chars": 5_000})
    assert not out.is_error, out.output
    payload = json.loads(out.output)
    assert payload["sections"] == ["coverage"] and payload["chars"] <= 5_000
    refused = anyio.run(spec.handler, {"sections": ["profile"]})
    assert refused.is_error and "invalid arguments" in refused.output
