"""The transitive architectural guards must actually catch what they claim.

A guard nobody tests is a guard that silently stops guarding. Two ways to walk
past a closure check have already been found in this repo — a re-export (gap 2's
review, and gap 1's capability-ledger guard, which was direct-import only; it left
with the ledger in WP30), and a **relative import**, which names nothing a blacklist
matches. Both are
regression-tested here by dropping an offending module into the package, running
the check, and removing it — in the `scratch_tree` fixture's private copy of the
repository, never in the real tree (tests/traen/tree_copy.py says why).
"""

from __future__ import annotations

import inspect
import sys
import textwrap
from pathlib import Path

import pytest

from scripts.harness import architecture, ci_infra, common, data_kept, domain_rules, served_text, suite_checks
from scripts.harness import paths as _paths
from traen.analytics.threshold_state.config import STALENESS_BANDS
from traen.analytics.threshold_state.models import AnchorId

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def offender(scratch_tree):
    """Write a module into the scratch tree; the fixture puts the tree back after the test."""

    def _write(relative: str, source: str) -> None:
        (scratch_tree / relative).write_text(source, encoding="utf-8")

    return _write


def _planting_root() -> Path:
    """Where a plant goes: the tree the guards read, which must be the scratch copy.

    Only the `scratch_tree` fixture points the harness away from the real tree, so a
    test that plants without it stops here instead of writing into files the other
    xdist workers, and the processes they start, are reading.
    """
    assert _paths.ROOT != ROOT, "a test that plants code must use the `scratch_tree` fixture"
    return _paths.ROOT


def test_guards_are_green_on_the_real_tree():
    for check in (
        domain_rules.check_test_protocol_registry,
        domain_rules.check_session_assessment_vocabulary,
        domain_rules.check_life_stage_boundary,
        suite_checks.check_dated_fixture_clocks,
        domain_rules.check_past_done_override,
        domain_rules.check_plan_link_week_lock,
        domain_rules.check_authored_rpe_reading,
        domain_rules.check_audit_exposure_scope,
        suite_checks.check_test_discovery,
        architecture.check_schemas_at_the_bottom,
    ):
        result = check()
        assert result.ok, f"{result.name}: {result.detail}"


# ── schemas at the bottom (issue #386) ───────────────────────────────────────
#
# architecture.md puts `schemas` at the bottom of the dependency direction, and by
# #386 two schemas had already imported upward with nothing to stop them. Both
# polarities, and both of the spellings a direct-import blacklist misses.

_SCHEMA_PROBE = "traen/schemas/_probe_direction.py"


def test_the_schemas_guard_fires_on_an_upward_import(offender):
    offender(_SCHEMA_PROBE, "from traen.analytics.validity import grade_context\n")
    result = architecture.check_schemas_at_the_bottom()
    assert not result.ok
    assert f"{_SCHEMA_PROBE} imports `traen.analytics.validity`" in result.detail


def test_the_schemas_guard_reads_deferred_and_relative_imports(offender):
    """A function-local import is still a dependency, and `from ..plan import schema`
    names nothing a blacklist of dotted paths would match until it is resolved."""
    offender(_SCHEMA_PROBE, textwrap.dedent("""\
        def later():
            from ..plan import schema
            return schema
    """))
    result = architecture.check_schemas_at_the_bottom()
    assert not result.ok
    assert f"{_SCHEMA_PROBE} imports `traen.plan.schema`" in result.detail


def test_the_schemas_guard_allows_the_bottom_of_the_stack(offender):
    offender(_SCHEMA_PROBE, textwrap.dedent("""\
        from traen.db.models import AnchorSport
        from traen.enums import HrSource
        from traen.timezone import athlete_zone
        from . import validity
        from .plan_vocabulary import BlockFocus
    """))
    result = architecture.check_schemas_at_the_bottom()
    assert result.ok, result.detail


def test_the_schemas_guard_holds_an_admitted_leaf_to_its_imports(offender, monkeypatch):
    """Phase 2 review, P2-07: `traen.intensity_domains` and `traen.zone_defaults` are admitted
    because they are leaves. A leaf that starts importing upward takes `schemas` with it, and
    the direct-import rule alone would not see it."""
    probe = "traen/_probe_leaf.py"
    offender(probe, "from traen.zone_defaults import get_defaults\nimport traen.analytics.load\n")
    monkeypatch.setitem(architecture.SCHEMA_LEAVES, probe, ("traen.zone_defaults",))
    result = architecture.check_schemas_at_the_bottom()
    assert not result.ok
    assert f"{probe} imports `traen.analytics.load`, but schemas may import it only as a leaf" in result.detail
    assert "traen.zone_defaults`" not in result.detail


# ── the past/done override (WP29 step 6c) ────────────────────────────────────
#
# The guard on a past or done session has one way past it, and only the test suite's
# seeds take it. Both polarities: a new caller passing the keyword, and a new function
# taking it, each fire; the real tree is green above.


def test_the_override_guard_fires_on_a_caller_that_passes_it(offender):
    offender("traen/coach/_offender_override_call.py", textwrap.dedent('''
        """A rogue command that corrects the record past the guard."""
        from traen.coach.write import put_sessions


        def correct(engine, items, readers):
            return put_sessions(engine, items, [], author="cli", reason="fix", allow_past_or_done=True, **readers)
    '''))
    result = domain_rules.check_past_done_override()
    assert not result.ok
    assert "_offender_override_call.py:7 passes allow_past_or_done=" in result.detail


def test_the_override_guard_fires_on_a_second_function_that_takes_it(offender):
    offender("traen/coach/_offender_override_param.py", textwrap.dedent('''
        """A second writer with its own way past the guard."""


        def revert_anything(engine, session_id, *, allow_past_or_done: bool = False):
            return session_id
    '''))
    result = domain_rules.check_past_done_override()
    assert not result.ok
    assert "revert_anything() takes allow_past_or_done" in result.detail
    assert "only put_sessions in traen/coach/write/put.py may" in result.detail


@pytest.mark.parametrize("source", [
    """
    from traen.coach.write.txn import guard_past_or_done


    def correct(touches, read_executed):
        return guard_past_or_done(touches, verb="fix", read_executed=read_executed, allow=True)
    """,
    """
    from traen.coach.write import txn


    def correct(touches, read_executed, *, allow):
        return txn.guard_past_or_done(touches, verb="fix", read_executed=read_executed, allow=allow)
    """,
    """
    from .write.txn import guard_past_or_done as guard


    def correct(touches, read_executed):
        return guard(touches, verb="fix", read_executed=read_executed, allow=True)
    """,
], ids=["allow-true", "forwarded", "aliased"])
def test_the_override_guard_fires_on_a_caller_that_lifts_the_guard_itself(offender, source):
    """The guard's own ``allow``: a new call passing True, or a function forwarding its own flag, is a
    way past it the ``allow_past_or_done`` keyword alone never names."""
    offender("traen/coach/_offender_guard_allow.py", textwrap.dedent(source))
    result = domain_rules.check_past_done_override()
    assert not result.ok
    assert "_offender_guard_allow.py:6 calls guard_past_or_done() with allow= other than False" in result.detail
    assert "only put_sessions forwards the seeds' allow_past_or_done" in result.detail


@pytest.mark.parametrize("body, said", [
    ('put_sessions(engine, items, **{"allow_past_or_done": True})', "holds the string 'allow_past_or_done'"),
    ("put_sessions(engine, items, **readers)", "calls put_sessions with ** keywords"),
], ids=["unpacked-dict", "unpacked-kwargs"])
def test_the_override_guard_fires_on_an_unpacked_keyword(offender, body, said):
    """A `**{...}` has no keyword name, so the guard that read only `keyword.arg` passed it (round 2's
    survey, K-11); a relative import of the write is a call of it too."""
    offender("traen/coach/_offender_override_unpacked.py", textwrap.dedent(f'''
        from .write import put_sessions


        def correct(engine, items, readers):
            return {body}
    '''))
    result = domain_rules.check_past_done_override()
    assert not result.ok
    assert f"_offender_override_unpacked.py:6 {said}" in result.detail, result.detail


# ── the plan link under its week lock ────────────────────────────────────────
#
# A link committed between a plan write's past/done guard and its commit let the write change a done
# session (`sync/plan_match.py::lock_plan_week`). A new writer of the link, a new caller of a step that
# writes it, or a match that reads the plan before its lock each fire; the real tree is green above.


@pytest.mark.parametrize("source, said", [
    ("def relink(activity, sid):\n    activity.planned_session_id = sid\n",
     "_offender_link.py:2 writes an activity's planned_session_id outside"),
    ("from sqlalchemy import update\nfrom traen.db.models import ActivityResult\n\n\n"
     "def relink(db, sid):\n    db.execute(update(ActivityResult).values(planned_session_id=sid))\n",
     "_offender_link.py:6 writes an activity's planned_session_id outside"),
    ("from traen.sync.strength_capture import apply_strength_capture\n\n\n"
     "def carry(activity, payload):\n    apply_strength_capture(activity, payload)\n",
     "_offender_link.py:5 carry() calls apply_strength_capture(), which decides an activity's plan link"),
], ids=["assigned", "updated", "new-caller"])
def test_the_plan_link_guard_fires_on_a_writer_outside_the_lock(offender, source, said):
    offender("traen/sync/_offender_link.py", source)
    result = domain_rules.check_plan_link_week_lock()
    assert not result.ok
    assert said in result.detail, result.detail


_MATCH_LOCK = "    if not lock_plan_week(db, activity_date):\n        return\n"
_MATCH_TRY = "    try:\n        with db.begin_nested():\n"
_LOCK_IN_TRY = (
    "    try:\n        if not lock_plan_week(db, activity_date):\n            return\n"
    "        with db.begin_nested():\n"
)


@pytest.mark.parametrize("old, new, said", [
    (_MATCH_LOCK, "", "match_and_score_adherence() calls prescribed_sessions_in() before it takes lock_plan_week()"),
    (_MATCH_LOCK + _MATCH_TRY, _LOCK_IN_TRY, "match_and_score_adherence() takes lock_plan_week() inside a try"),
], ids=["no-lock", "lock-in-try"])
def test_the_plan_link_guard_fires_on_a_match_that_reads_the_plan_unlocked(scratch_tree, old, new, said):
    path = _planting_root() / "traen/sync/plan_match.py"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    result = domain_rules.check_plan_link_week_lock()
    assert not result.ok
    assert said in result.detail, result.detail


def test_the_authored_rpe_guard_fires_on_a_fifth_copy(offender):
    offender("traen/analytics/_offender_rpe_pick.py", textwrap.dedent('''
        """A reader that picks the top of an authored range again."""


        def rating(bout):
            return bout.rpe_max if bout.rpe_max is not None else bout.rpe_min


        def other(rpe_min, rpe_max):
            return rpe_max or rpe_min
    '''))
    result = domain_rules.check_authored_rpe_reading()
    assert not result.ok
    assert "_offender_rpe_pick.py:6 picks one RPE bound" in result.detail
    assert "_offender_rpe_pick.py:10 picks one RPE bound" in result.detail


# ── the audit-exposure-scope guard (issue #268) ──────────────────────────────
#
# What it protects is that a number says which exposures it counted. Both
# polarities are driven by pointing the guard's own constants at something that
# does not satisfy it, rather than by writing an offending module: the property
# is about models this repo already has, and a scratch file would not be one.


def test_the_scope_guard_fires_on_a_section_that_declares_no_scope(monkeypatch):
    """A section added later without an `exposure_scope` is a total whose basis
    is invisible again — `SportRamp` is a real model in that file and correctly
    has none, so it stands in for the section nobody labelled."""
    monkeypatch.setattr(
        domain_rules, "AUDIT_SECTION_MODELS", (*domain_rules.AUDIT_SECTION_MODELS, "SportRamp"),
    )
    result = domain_rules.check_audit_exposure_scope()
    assert not result.ok
    assert "SportRamp declares no exposure_scope" in result.detail


def test_the_scope_guard_fires_when_the_description_stops_pointing_at_the_scope(monkeypatch):
    """Rule 3 since the MCP pivot (WP3b): the one-paragraph description points the reader
    at the payload's own label, which is the only place the scopes are stated."""
    from traen.app import tools

    assert domain_rules.check_audit_exposure_scope().ok
    monkeypatch.setattr(tools.plan_audit, "__doc__", "Audits the planned weeks against history.")
    result = domain_rules.check_audit_exposure_scope()
    assert not result.ok
    assert "no longer points at exposure_scope" in result.detail


def test_the_scope_guard_fires_when_the_vocabulary_moves_without_it(monkeypatch):
    """A fourth kind of exposure has to be taught to the check before it can be
    published, or the contract and the guard drift silently apart."""
    monkeypatch.setattr(
        domain_rules, "AUDIT_EXPOSURE_SCOPES", (*domain_rules.AUDIT_EXPOSURE_SCOPES, "authored_and_dreams"),
    )
    result = domain_rules.check_audit_exposure_scope()
    assert not result.ok
    assert "ExposureScope declares" in result.detail


# ── the fixture-clock guard: a hardcoded threshold declaration date ───────────
#
# Its own rot is invisible: the tests it protects stay GREEN while their meaning
# drifts, so nothing but this file says the guard still fires. Both polarities are
# asserted — a guard that never fires and a guard that always fires are equally
# useless, and this repo has shipped the first kind before. (Its goal-race arm went
# with the week audit in the 2026-10 cleanup.)
#
# `thresholds` counts every candidate's age from TODAY, and `declared_date` is where
# that age starts: 29 days in, an output anchor falls from HIGH confidence to
# MODERATE; 57 days in, it leaves the read. `test_battery_review_tool.py` declared
# 2026-09-07 and read the state back on the real clock — found by the time-travel
# canary, twelve days before it would have turned `main` red on 2026-10-06.


def _module(tmp_path, name: str, body: str) -> list[str]:
    """Write a synthetic test module and hand back its lines, so a test asserting
    on a REPORTED LINE derives it from the source instead of counting by eye."""
    source = textwrap.dedent(body)
    (tmp_path / name).write_text(source, encoding="utf-8")
    return source.splitlines()


def _line_of(lines: list[str], needle: str) -> int:
    return next(i for i, line in enumerate(lines, start=1) if needle in line)


def test_declared_date_guard_catches_a_hardcoded_date_read_back_on_the_wall_clock(tmp_path):
    """The real defect, as `main` carried it until this commit."""
    lines = _module(tmp_path, "test_offender.py", """
        from traen.app import tools

        def test_declares():
            tools.declare_threshold("bike", "critical_power", 280, declared_date="2026-09-07")
            view = tools.thresholds_state("bike")
    """)
    result = suite_checks.check_dated_fixture_clocks(tests_dir=tmp_path)
    assert not result.ok
    assert f"test_offender.py:{_line_of(lines, 'thresholds_state(')}" in result.detail, result.detail
    # The advice is the bands' own edges, which said 29 and 57 days after they moved (K-13).
    fresh, aging, _ = STALENESS_BANDS[AnchorId.FTP]
    assert f"{fresh + 1} days old" in result.detail and f"again at {aging + 1}" in result.detail


def test_declared_date_guard_resolves_a_module_constant(tmp_path):
    """A date named once at module level and declared from it is the same bomb."""
    _module(tmp_path, "test_offender.py", """
        from traen.app import tools

        BATTERY_DAY = "2026-09-07"

        def test_declares():
            tools.declare_threshold("bike", "critical_power", 280, declared_date=BATTERY_DAY)
            tools.thresholds_state("bike")
    """)
    assert not suite_checks.check_dated_fixture_clocks(tests_dir=tmp_path).ok


def test_declared_date_guard_reaches_a_fixture_the_test_receives(tmp_path):
    """The declaration can arrive through a `@pytest.fixture`, so the date and
    the read that trips over it sit in different scopes."""
    _module(tmp_path, "test_offender.py", """
        import pytest

        from traen.app import tools

        @pytest.fixture
        def declared():
            tools.declare_threshold("bike", "critical_power", 280, declared_date="2026-09-07")

        def test_reads(declared):
            assert tools.thresholds_state("bike")["anchors"]
    """)
    assert not suite_checks.check_dated_fixture_clocks(tests_dir=tmp_path).ok


def test_declared_date_guard_is_silent_on_a_computed_date(tmp_path):
    """The remedy the message names — so it has to actually satisfy the guard."""
    _module(tmp_path, "test_computed.py", """
        import datetime as dt

        from traen.app import tools

        def test_declares():
            day = (dt.datetime.now(dt.UTC) - dt.timedelta(days=4)).date().isoformat()
            tools.declare_threshold("bike", "critical_power", 280, declared_date=day)
            tools.thresholds_state("bike")
    """)
    assert suite_checks.check_dated_fixture_clocks(tests_dir=tmp_path).ok


def test_declared_date_guard_is_silent_on_a_pinned_read(tmp_path):
    """Pinning the clock around the read is the other remedy the message names."""
    _module(tmp_path, "test_pinned.py", """
        import datetime as dt

        import time_machine
        from traen.app import tools

        def test_declares():
            tools.declare_threshold("bike", "critical_power", 280, declared_date="2026-09-07")
            with time_machine.travel(dt.datetime(2026, 9, 10, 12, tzinfo=dt.UTC), tick=False):
                tools.thresholds_state("bike")
    """)
    assert suite_checks.check_dated_fixture_clocks(tests_dir=tmp_path).ok


def test_declared_date_guard_leaves_a_RESPONSE_ONLY_declaration_alone(tmp_path):
    """Scope: a hardcoded date whose staleness nothing reads cannot rot. The FTP
    round trip in `test_declare_threshold_tool.py` is exactly this shape, and
    demanding a computed date of it would be churn."""
    _module(tmp_path, "test_response.py", """
        from traen.app import tools

        def test_declares():
            r = tools.declare_threshold("bike", "ftp", 272, declared_date="2026-07-05")
            assert r["display"] == "272 W"
    """)
    assert suite_checks.check_dated_fixture_clocks(tests_dir=tmp_path).ok


@pytest.mark.parametrize(
    ("constant", "moved"),
    [
        ("THRESHOLD_CLOCK_READ", "no longer binds"),
        ("THRESHOLD_DECLARE_CALL", "no longer defines"),
        ("THRESHOLD_DATE_KEYWORD", "no longer takes"),
    ],
)
def test_declared_date_guard_fails_when_a_name_it_matches_moves(monkeypatch, constant, moved):
    """The arm matches NAMES: after a rename the tests would follow the new one and
    a trusting guard would match nothing, silently. It checks them on `traen/`."""
    monkeypatch.setattr(suite_checks, constant, "renamed_elsewhere")
    result = suite_checks.check_dated_fixture_clocks()
    assert not result.ok
    assert f"{moved} renamed_elsewhere" in result.detail, result.detail


def test_protocol_registry_guard_catches_an_unauthorable_id(monkeypatch):
    """Gap 6's guard, exercised against the failure it was written for: a per-trial id a
    table can read and plan validation would reject. The table it happened in,
    `PROTOCOL_ANCHOR`, left with the capability ledger (WP30); the extraction rules are
    the reviewing table it is planted in now.
    """
    from traen.analytics.threshold_state import config as ts_config

    monkeypatch.setitem(
        ts_config.PROTOCOL_EXTRACTION_RULES, "cp_multi_trial_7min", ts_config.PROTOCOL_EXTRACTION_RULES["ftp_20min"]
    )
    result = domain_rules.check_test_protocol_registry()
    assert not result.ok
    assert "cp_multi_trial_7min" in result.detail
    assert "rejected by plan validation" in result.detail


def test_protocol_registry_guard_covers_every_table_it_claims(monkeypatch):
    """A guard listing its tables must actually fail on each of them.

    Gap 9's lesson: a rule stated in a docstring can be violated in the lookup
    table three lines below it.
    """
    from traen.analytics.threshold_state import config as ts_config
    from traen.analytics.threshold_state import measurement
    from traen.db.models import AnchorId, AnchorSport
    from traen.plan import test_protocols

    # PROTOCOL_TYPICAL_ERROR is keyed by (protocol, anchor) since the 2026-08-02
    # review, so its orphan key is a tuple; the others stay bare strings.
    cases = [
        (
            ts_config.DECLARABLE_TEST_PROTOCOLS,
            "not_an_authorable_protocol",
            (AnchorSport.CYCLING, frozenset({AnchorId.FTP})),
        ),
        (
            measurement.PROTOCOL_TYPICAL_ERROR,
            ("not_an_authorable_protocol", AnchorId.FTP),
            measurement.ProtocolError(0.05, "engineering_placeholder", None, "x"),
        ),
        # BATTERY_TRIALS: a battery id, and a trial id inside a real battery.
        (test_protocols.BATTERY_TRIALS, "not_an_authorable_protocol", ("cp_multi_trial_3min",)),
        (
            test_protocols.BATTERY_TRIALS,
            "cp_multi_trial",
            (*test_protocols.BATTERY_TRIALS["cp_multi_trial"], "not_an_authorable_protocol"),
        ),
    ]
    for table, key, value in cases:
        with monkeypatch.context() as mp:
            mp.setitem(table, key, value)
            result = domain_rules.check_test_protocol_registry()
            assert not result.ok, f"guard missed an orphan in {table}"
            assert "not_an_authorable_protocol" in result.detail


# ---------------------------------------------------------------------------
# The two guards gap 3 flagged as unaudited, gap 4 repeated, and gap 9 fixed.
#
# They are NOT the same problem, and the tests say so: the LLM chokepoint had
# evasion holes (it already scanned the whole tree, so it never had the one-file
# hole the capability-ledger guard had, gone with it in WP30), while the threshold guard had a
# same-file miss and a laundering hole.
# ---------------------------------------------------------------------------


def test_the_audited_guards_are_green_on_the_real_tree():
    for check in (architecture.check_threshold_pipeline, architecture.check_llm_accounting_chokepoint):
        result = check()
        assert result.ok, f"{result.name}: {result.detail}"


def test_llm_guard_catches_an_ALIASED_agent_sdk_query(offender):
    """The hole: neither the ImportFrom scan nor the substring test saw this.

    `from claude_agent_sdk import query` was caught by AST and the literal
    `claude_agent_sdk.query(...)` by a substring test — but binding the module to
    another name walked past both.
    """
    offender(
        "traen/app/_offender_alias.py",
        "import claude_agent_sdk as sdk\n\n\ndef go():\n    return sdk.query(prompt='x')\n",
    )
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    assert "_offender_alias.py imports `claude_agent_sdk` directly" in result.detail


def test_llm_guard_still_catches_the_UNALIASED_query_call(offender):
    """What the deleted substring test caught, now caught by AST instead.

    Replacing a check must not lose what it covered: `import claude_agent_sdk`
    followed by `claude_agent_sdk.query(...)` was the one form the old
    `"claude_agent_sdk.query" in text` test did catch.
    """
    offender(
        "traen/app/_offender_plain.py",
        "import claude_agent_sdk\n\n\ndef go():\n    return claude_agent_sdk.query(prompt='x')\n",
    )
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    assert "_offender_plain.py imports `claude_agent_sdk` directly" in result.detail


def test_llm_guard_catches_an_ALIAS_OF_AN_ALIAS(offender):
    """Review finding: attribute-checking `.query` cannot survive assignment.

    `import claude_agent_sdk as sdk; alias = sdk; alias.query(...)` names nothing
    an attribute check can follow, and chasing assignment propagation through an
    AST has no bottom. The rule is therefore a whitelist on the IMPORT — you
    cannot alias what you cannot import.
    """
    offender(
        "traen/app/_offender_alias2.py",
        "import claude_agent_sdk as sdk\n\nalias = sdk\n\n\ndef go():\n    return alias.query(prompt='x')\n",
    )
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    assert "_offender_alias2.py" in result.detail


def test_llm_guard_fails_ANY_sdk_import_outside_its_driver(offender):
    """Even with no `.query` anywhere: importing it is the offence.

    This used to be true of `anthropic` only — `claude_agent_sdk` could not be
    blanket-guarded while the chat engine, the routine runner and the tool adapter
    imported its TYPES. The port removed that premise, so every vendor root now gets
    the same rule and the check is the port's own completion test.
    """
    offender("traen/app/_offender_import_only.py", "import claude_agent_sdk\n")
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    assert "_offender_import_only.py imports `claude_agent_sdk` directly" in result.detail


def test_llm_guard_catches_a_TYPE_import_from_the_agent_sdk(offender):
    """The exact form that was legal before the port, and must not be again.

    `from claude_agent_sdk.types import ResultMessage` spends nothing by itself — which
    is why it was permitted — but permitting it is what forced the whole inspect-one-
    symbol, whitelist-the-module-object machinery that turned out to be escapable.
    """
    offender(
        "traen/app/_offender_types.py",
        "from claude_agent_sdk.types import ResultMessage  # noqa: F401\n",
    )
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    assert "_offender_types.py imports `ResultMessage` from `claude_agent_sdk.types`" in result.detail


def test_there_is_no_per_file_exception_machinery_left():
    """An attribute-scoped exception looked safe and was not.

    Inside an exempted file, `alias = claude_agent_sdk; alias.query(...)` left an
    attribute-scoped check clean, because it could only follow the import-bound name —
    so the exception was escapable from within. It existed because `claude_agent_sdk`
    could not be blanket-guarded while three modules legitimately imported its TYPES.

    The port removed that premise: nothing outside `traen/llm/drivers/` imports any
    vendor SDK, so there is one rule and no exceptions to escape.
    """
    assert not hasattr(architecture, "LLM_SDK_IMPORT_EXCEPTIONS")
    assert not hasattr(architecture, "LLM_QUERY_ALLOWLIST")
    assert architecture.check_llm_accounting_chokepoint().ok


def test_the_preflight_binds_no_vendor_sdk():
    """The boot preflight reads the swim parse's refs and the environment; it must not
    drift back to importing a vendor SDK (its Agent SDK bundle check went with the
    agents, 2026-10-29)."""
    src = (ROOT / "traen/app/server.py").read_text(encoding="utf-8")
    for root in architecture.VENDOR_SDK_ALLOWLISTS:
        assert f"import {root}" not in src
    assert "claude_agent_sdk" not in src


def test_llm_guard_catches_an_alias_even_where_an_exception_would_have_been(offender):
    """The escape the removed exception permitted, asserted as caught now."""
    offender(
        "traen/app/_offender_exempt_alias.py",
        "import claude_agent_sdk\n\nalias = claude_agent_sdk\n\n\n"
        "def go():\n    return alias.query(prompt='x')\n",
    )
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    assert "_offender_exempt_alias.py imports `claude_agent_sdk` directly" in result.detail


def test_threshold_exception_is_keyed_on_the_DEFINITION_not_the_name(offender):
    """Review finding: a bare-name exemption is inherited by any same-named
    helper anywhere under the prefix, and two such definitions collapse into one
    set member. The exemption names a definition."""
    offender(
        "traen/analytics/threshold_state/_offender_same_name.py",
        "from traen.db.models import ThresholdAnchorCandidate\n\n\n"
        "def record_declared_candidate() -> list[ThresholdAnchorCandidate]:\n    return []\n",
    )
    offender(
        "traen/coach/_offender_same_name_caller.py",
        "from traen.analytics.threshold_state._offender_same_name import "
        "record_declared_candidate  # noqa: F401\n",
    )
    result = architecture.check_threshold_pipeline()
    assert not result.ok
    assert "candidate-returning record_declared_candidate" in result.detail
    assert architecture.THRESHOLD_CANDIDATE_RETURN_EXCEPTIONS == {
        ("traen/analytics/threshold_state/declare.py", "record_declared_candidate")
    }


def test_llm_guard_catches_an_anthropic_SUBMODULE_import(offender):
    """`node.module == "anthropic"` missed every `from anthropic.<sub> import ...`."""
    offender(
        "traen/app/_offender_submodule.py",
        "from anthropic.resources import Messages  # noqa: F401\n",
    )
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    assert "anthropic.resources" in result.detail


def test_every_vendor_sdk_root_is_guarded(offender):
    """Adding a provider means adding a ROOT, not just widening an allowlist.

    The failure this pins is the quiet one: move the allowlist to a new driver file,
    forget to add the new vendor's package to ``VENDOR_SDK_ALLOWLISTS``, and the guard
    goes green while that SDK is reachable from anywhere in the tree — spending real
    money outside the ledger, which is the entire thing the check exists to stop. So
    the roots are asserted by name, and each is proven to actually catch an import.
    """
    assert set(architecture.VENDOR_SDK_ALLOWLISTS) == {
        "anthropic", "claude_agent_sdk", "openai", "agents"
    }

    for i, root in enumerate(architecture.VENDOR_SDK_ALLOWLISTS):
        offender(f"traen/app/_offender_vendor_{i}.py", f"import {root}  # noqa: F401\n")
        result = architecture.check_llm_accounting_chokepoint()
        assert not result.ok, f"{root} import went unnoticed"
        assert f"_offender_vendor_{i}.py imports `{root}` directly" in result.detail


def test_vendor_sdk_allowlists_name_only_driver_files():
    """The allowlists are the port's boundary: only driver files may bind a vendor.

    The two agent SDKs (`claude_agent_sdk`, `agents`) left with the in-app agents
    (2026-10-29); their roots stay with an EMPTY allowlist, so an import of either is an
    offence anywhere — and neither is a dependency any more.
    """
    retired = {"claude_agent_sdk", "agents"}
    for root, allowlist in architecture.VENDOR_SDK_ALLOWLISTS.items():
        if root in retired:
            assert allowlist == set(), f"{root} is retired, yet {allowlist} may import it"
            continue
        assert allowlist, f"{root} has an empty allowlist — nothing could drive it"
        for path in allowlist:
            assert path.startswith("traen/llm/drivers/"), f"{root} allows {path}"
            assert (ROOT / path).exists(), f"{root} allows a file that does not exist: {path}"
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "claude-agent-sdk" not in pyproject and "openai-agents" not in pyproject
    assert architecture.check_llm_accounting_chokepoint().ok


def test_llm_guard_now_scans_scripts(offender):
    """A runbook spending real tokens outside the ledger is what this prevents,
    and `scripts/` was not scanned at all."""
    offender(
        "scripts/_offender_runbook.py",
        "from anthropic import Anthropic  # noqa: F401\n",
    )
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    assert "scripts/_offender_runbook.py" in result.detail


# ---------------------------------------------------------------------------
# The re-export audit (2026-08-22). Gaps 3 and 4 recorded the chokepoint as
# "direct-import and unaudited"; the port made the vendor rule blanket, and the
# hole that survived it was the RE-EXPORT: the driver legitimately binds vendor
# names at module level, and `from traen.llm.drivers.anthropic import X` names
# no vendor root. Every fixture below first PROVES its offender reaches the real
# vendor object in a fresh interpreter — the recorded trap is concluding a guard
# missed something that was never reachable — and only then asserts the catch.
# ---------------------------------------------------------------------------


def _reaches(probe: str) -> str:
    """Run `probe` in a fresh interpreter from the root the guards read; return its stdout.

    Fresh, because the test process has long since imported the drivers and a
    reachability claim made inside it would be true for the wrong reason. From the
    guards' root, because that is where the plant is: the `scratch_tree` copy, whose
    `traen` the interpreter imports since `-c` puts the working directory first on
    `sys.path`.
    """
    import os
    import subprocess

    completed = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=_paths.ROOT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout.strip()


def test_llm_guard_catches_a_REEXPORT_of_a_vendor_symbol_from_the_driver(offender):
    """The hole itself, in the by-name form, reachable and then caught.

    `AsyncAnthropic` is bound at module level in the driver for its own use. A second
    module importing it from the driver holds the real vendor object and names no vendor
    root — the blanket rule was green on exactly this file before the port-boundary
    rule existed.
    """
    offender(
        "traen/app/_offender_reexport.py",
        "from traen.llm.drivers.anthropic import AsyncAnthropic  # noqa: F401\n",
    )
    assert _reaches(
        "import anthropic\n"
        "from traen.app import _offender_reexport as o\n"
        "print(o.AsyncAnthropic is anthropic.AsyncAnthropic)"
    ) == "True"
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    assert "_offender_reexport.py re-exports the vendor symbol `AsyncAnthropic`" in result.detail


def test_llm_guard_catches_the_driver_MODULE_OBJECT_route(offender):
    """The same hole in the form the vendor rule already refuses for vendor roots:
    bind the module, walk its attributes. Whitelisted-not-inspected, because
    `alias = drv; alias.AsyncAnthropic` cannot be followed — so binding a driver
    module object anywhere but the driver itself is the offence."""
    offender(
        "traen/app/_offender_modobj.py",
        "import traen.llm.drivers.anthropic as drv\n\nclient_cls = drv.AsyncAnthropic\n",
    )
    assert _reaches(
        "import anthropic\nfrom traen.app import _offender_modobj as o\n"
        "print(o.client_cls is anthropic.AsyncAnthropic)"
    ) == "True"
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    assert "_offender_modobj.py binds the port module `traen.llm.drivers.anthropic`" in result.detail

    for i, form in enumerate((
        "from traen.llm.drivers import anthropic  # noqa: F401\n",
        "from traen.llm import drivers  # noqa: F401\n",
        "import traen.llm.drivers  # noqa: F401\n",
        "from traen.llm.drivers.openai import *  # noqa: F403\n",
    )):
        offender(f"traen/app/_offender_modobj_{i}.py", form)
    result = architecture.check_llm_accounting_chokepoint()
    assert "_offender_modobj_0.py binds the driver module `traen.llm.drivers.anthropic`" in result.detail
    assert "_offender_modobj_1.py binds the port package `traen.llm.drivers`" in result.detail
    assert "_offender_modobj_2.py binds the port module `traen.llm.drivers`" in result.detail
    assert "_offender_modobj_3.py star-imports the driver `traen.llm.drivers.openai`" in result.detail


@pytest.mark.usefixtures("scratch_tree")
def test_llm_guard_catches_a_reexport_through_the_package_INIT():
    """The package-`__init__` route: one line in `traen/llm/drivers/__init__.py`
    republishes a vendor symbol as `from traen.llm.drivers import AsyncAnthropic`,
    which no consumer-side scan of vendor roots or driver modules would see. The
    guard catches it at the `__init__` hop — the hop itself is the offence, which
    is why this check needs no import closure to be complete."""
    init_py = _planting_root() / "traen/llm/drivers/__init__.py"
    original = init_py.read_text(encoding="utf-8")
    try:
        init_py.write_text(
            original + "\nfrom traen.llm.drivers.anthropic import AsyncAnthropic  # noqa: E402,F401\n",
            encoding="utf-8",
        )
        assert _reaches(
            "import anthropic\nfrom traen.llm.drivers import AsyncAnthropic\n"
            "print(AsyncAnthropic is anthropic.AsyncAnthropic)"
        ) == "True"
        result = architecture.check_llm_accounting_chokepoint()
    finally:
        init_py.write_text(original, encoding="utf-8")
    assert not result.ok
    assert "traen/llm/drivers/__init__.py re-exports the vendor symbol `AsyncAnthropic`" in result.detail
    assert architecture.check_llm_accounting_chokepoint().ok  # restored


def test_llm_guard_catches_a_SIBLING_module_in_the_port_reexporting_by_RELATIVE_import(offender):
    """Inside the package the blanket vendor rule never applies to a driver's
    names, and a relative `from .anthropic import ...` names nothing absolute.
    Both halves must hold: the port rule fires with the re-export as its reason,
    and the vendor rule — which used to read the unresolved `.anthropic` as the
    vendor root `anthropic` by pure name collision — no longer misreports it."""
    offender(
        "traen/llm/drivers/_offender_sibling.py",
        "from .anthropic import AsyncAnthropic  # noqa: F401\n",
    )
    assert _reaches(
        "import anthropic\n"
        "from traen.llm.drivers import _offender_sibling as o\n"
        "print(o.AsyncAnthropic is anthropic.AsyncAnthropic)"
    ) == "True"
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    assert "_offender_sibling.py re-exports the vendor symbol `AsyncAnthropic`" in result.detail
    assert "_offender_sibling.py imports `AsyncAnthropic` from `anthropic`" not in result.detail


def test_llm_guard_keeps_the_driver_factories_inside_the_ledger(offender):
    """`get_structured_driver(p).parse(spec)` is a server-side model call that never
    touches `tracked_message`. The factories are derived from the port module's own
    `-> Protocol` annotations and importable only by traen/llm/accounting.py."""
    offender(
        "traen/app/_offender_structured_factory.py",
        "from traen.llm.drivers import get_structured_driver\n\n\n"
        "def spend(spec):\n    return get_structured_driver(spec.model.provider).parse(spec)\n",
    )
    assert _reaches(
        "from traen.llm.models import Provider\n"
        "from traen.app._offender_structured_factory import get_structured_driver\n"
        "print(callable(get_structured_driver(Provider.META).parse))"
    ) == "True"
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    assert "_offender_structured_factory.py imports the driver factory `get_structured_driver`" in result.detail


def test_llm_guard_keeps_the_turn_factory_inside_the_ledger(offender):
    """The port's second verb is held like the first: `get_turn_driver(p).turn(spec)` from a script
    spends outside `tracked_turn`, so importing it anywhere but traen/llm/accounting.py fails."""
    offender(
        "scripts/_offender_turn_factory.py",
        "from traen.llm.drivers import get_turn_driver\n\n\n"
        "def spend(spec):\n    return get_turn_driver(spec.model.provider).turn(spec)\n",
    )
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    assert "_offender_turn_factory.py imports the driver factory `get_turn_driver`" in result.detail


def test_llm_guard_admits_only_the_lazy_factories_to_a_drivers_own_names(offender):
    """A driver class reaches three places and only one is legal: the lazy import
    inside a factory of the port module. At module level in the port it becomes a
    module attribute; in any other file it is a second, unguarded factory."""
    offender(
        "traen/app/_offender_driver_class.py",
        "from traen.llm.drivers.anthropic import AnthropicStructuredDriver  # noqa: F401\n",
    )
    offender(
        "traen/llm/drivers/_offender_rogue_factory.py",
        "def build():\n    from traen.llm.drivers.anthropic import AnthropicStructuredDriver\n"
        "    return AnthropicStructuredDriver()\n",
    )
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    assert (
        "_offender_driver_class.py imports `AnthropicStructuredDriver` from the driver "
        "`traen.llm.drivers.anthropic` at module level" in result.detail
    )
    assert (
        "_offender_rogue_factory.py imports `AnthropicStructuredDriver` from the driver "
        "`traen.llm.drivers.anthropic` inside `build`" in result.detail
    )

    port_py = _planting_root() / "traen/llm/drivers/__init__.py"
    port_py.write_text(
        port_py.read_text(encoding="utf-8")
        + "\n\ndef rogue():\n    from traen.llm.drivers.anthropic import AnthropicStructuredDriver\n"
        "    return AnthropicStructuredDriver()\n",
        encoding="utf-8",
    )
    result = architecture.check_llm_accounting_chokepoint()
    assert "traen/llm/drivers/__init__.py imports `AnthropicStructuredDriver`" in result.detail
    assert "inside `rogue`" in result.detail


def test_llm_guard_port_rules_are_derived_from_definitions_not_hand_lists():
    """The vendor-bound names come from the driver's AST and the factories from
    `__init__`'s Protocol-returning functions; neither is a word list that could
    lag the code. A driver's OWN class is not vendor-bound, or the lazy factories
    could never import it."""
    anthropic_bound = architecture._vendor_bound_names(ROOT / "traen/llm/drivers/anthropic.py")
    assert "AsyncAnthropic" in anthropic_bound
    assert "AnthropicStructuredDriver" not in anthropic_bound
    assert {"AsyncOpenAI", "DefaultAsyncHttpxClient"} <= architecture._vendor_bound_names(
        ROOT / "traen/llm/drivers/openai.py"
    )
    assert architecture._driver_factories(ROOT / "traen/llm/drivers/__init__.py") == {
        "get_structured_driver", "get_turn_driver",
    }
    assert set(architecture.PORT_MODULES.values()) == {"traen/llm/drivers/__init__.py"}


def test_the_structured_drivers_may_not_bind_an_agent_sdk(offender):
    """The agent SDK roots allow no file since the agents went (2026-10-29), so the
    bounded call the swim parse makes cannot bind one again."""
    assert architecture.VENDOR_SDK_ALLOWLISTS["claude_agent_sdk"] == set()
    assert architecture.VENDOR_SDK_ALLOWLISTS["agents"] == set()
    root = _planting_root()
    for rel, line in (
        ("traen/llm/drivers/anthropic.py", "import claude_agent_sdk"),
        ("traen/llm/drivers/openai.py", "from agents import Runner"),
    ):
        path = root / rel
        path.write_text(path.read_text(encoding="utf-8") + f"\n{line}  # noqa\n", encoding="utf-8")
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    assert "traen/llm/drivers/anthropic.py imports `claude_agent_sdk` directly" in result.detail
    assert "traen/llm/drivers/openai.py imports `Runner` from `agents`" in result.detail


def test_a_driver_may_not_import_another_drivers_names(offender):
    """The one edge the agent split admitted between drivers (`openai_agent.py` taking the
    Responses transport from `openai.py`) went with the agent driver. Without it, a
    driver importing another driver's names — its own, its vendor-bound ones, its
    module object or a star — is refused like any other file."""
    assert not hasattr(architecture, "DRIVER_TRANSPORT_EDGES")
    root = _planting_root()
    for rel, line in (
        ("traen/llm/drivers/anthropic.py", "from traen.llm.drivers.openai import prompt_cache_key"),
        ("traen/llm/drivers/anthropic.py", "from traen.llm.drivers.openai import AsyncOpenAI"),
        ("traen/llm/drivers/anthropic.py", "from traen.llm.drivers import openai as transport"),
        ("traen/llm/drivers/openai.py", "from traen.llm.drivers.anthropic import *"),
    ):
        path = root / rel
        path.write_text(path.read_text(encoding="utf-8") + f"\n{line}  # noqa\n", encoding="utf-8")
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    for needle in (
        "traen/llm/drivers/anthropic.py imports `prompt_cache_key` from the driver "
        "`traen.llm.drivers.openai` at module level",
        "traen/llm/drivers/anthropic.py re-exports the vendor symbol `AsyncOpenAI`",
        "traen/llm/drivers/anthropic.py binds the driver module `traen.llm.drivers.openai`",
        "traen/llm/drivers/openai.py star-imports the driver `traen.llm.drivers.anthropic`",
    ):
        assert needle in result.detail, needle


def test_llm_guard_refuses_a_factory_laundered_through_another_module_of_the_package(offender):
    """Review finding on the split (2026-10-29): a module inside the package may import a
    factory, so a helper beside the port could hand it out — `get_structured_driver`
    imported from the helper by any file, `.parse()` spending outside `tracked_message`.
    The outside hop is the offence whichever module of the package it names: a factory
    name, a star import or the module object."""
    offender(
        "traen/llm/drivers/_offender_helper.py",
        "from traen.llm.drivers import get_structured_driver  # noqa: F401\n",
    )
    offender(
        "traen/app/_offender_launder_helper.py",
        "from traen.llm.drivers._offender_helper import get_structured_driver  # noqa: F401\n",
    )
    offender("traen/app/_offender_launder_modobj.py", "from traen.llm.drivers import _offender_helper  # noqa: F401\n")
    offender("traen/app/_offender_launder_star.py", "from traen.llm.drivers._offender_helper import *  # noqa: F403\n")
    assert _reaches(
        "from traen.llm.models import Provider\n"
        "from traen.app._offender_launder_helper import get_structured_driver\n"
        "print(callable(get_structured_driver(Provider.META).parse))"
    ) == "True"
    result = architecture.check_llm_accounting_chokepoint()
    assert not result.ok
    for needle in (
        "_offender_launder_helper.py imports the driver factory `get_structured_driver`",
        "_offender_launder_modobj.py binds the port module `traen.llm.drivers._offender_helper`",
        "_offender_launder_star.py star-imports `traen.llm.drivers._offender_helper`",
    ):
        assert needle in result.detail, needle
    # The hop inside the package is not the offence; the hop out of it is.
    assert "_offender_helper.py imports the driver factory" not in result.detail


def test_llm_guard_still_admits_the_port_surface_consumers_use(offender):
    """The rule must not over-fire on the legitimate surface: the spec and result
    types defined in the port module, imported by name."""
    offender(
        "traen/app/_offender_legit.py",
        "from traen.llm.drivers import StructuredResult, StructuredSpec  # noqa: F401\n",
    )
    result = architecture.check_llm_accounting_chokepoint()
    assert result.ok, result.detail


def test_threshold_guard_catches_ATTRIBUTE_access_on_the_module(offender):
    """A SAME-FILE miss, not a transitivity hole: an import scan reads
    `from x import Symbol` only, so `m.ThresholdAnchorCandidate` was invisible in
    the very file being inspected."""
    offender(
        "traen/coach/_offender_attr.py",
        "import traen.db.models as m\n\n\ndef best():\n    return m.ThresholdAnchorCandidate\n",
    )
    result = architecture.check_threshold_pipeline()
    assert not result.ok
    assert "_offender_attr.py names ThresholdAnchorCandidate" in result.detail


def test_threshold_guard_catches_a_LAUNDERING_helper(offender):
    """Gap 2's finding in this guard's terms: the caller names nothing forbidden.

    A pipeline helper that RETURNS candidates hands them over without the caller
    ever mentioning the type, which is precisely how a value-selection bypass
    would be written.
    """
    offender(
        "traen/analytics/threshold_state/_offender_helper.py",
        "from traen.db.models import ThresholdAnchorCandidate\n\n\n"
        "def fetch_candidates() -> list[ThresholdAnchorCandidate]:\n    return []\n",
    )
    offender(
        "traen/coach/_offender_launder.py",
        "from traen.analytics.threshold_state._offender_helper import fetch_candidates  # noqa: F401\n",
    )
    result = architecture.check_threshold_pipeline()
    assert not result.ok
    assert "candidate-returning fetch_candidates" in result.detail


def test_threshold_guard_catches_the_symbol_under_an_ALIAS(offender):
    """`from traen.db.models import ThresholdAnchorCandidate as Cand` leaves only `Cand` in the
    code, so a guard reading names and attributes alone passed it (round 2's survey, K-1)."""
    offender(
        "traen/pages/_offender_alias.py",
        "from traen.db.models import ThresholdAnchorCandidate as Cand\n\n\n"
        "def latest(session):\n    return session.query(Cand).all()\n",
    )
    result = architecture.check_threshold_pipeline()
    assert not result.ok
    assert "_offender_alias.py names ThresholdAnchorCandidate" in result.detail


@pytest.mark.parametrize("source", [
    # read off its module: no `from ... import` names it
    "from traen.analytics.threshold_state import _offender_helper\n\n\n"
    "def latest(session):\n    return _offender_helper.fetch_candidates()\n",
    # imported under another name
    "from traen.analytics.threshold_state._offender_helper import fetch_candidates as rows\n\n\n"
    "def latest(session):\n    return rows()\n",
])
def test_threshold_guard_catches_a_laundering_helper_however_it_is_reached(offender, source):
    """The laundering half compared only `from`-imported names, so a call through the module
    attribute, or under an alias, handed the rows over unseen (K-1)."""
    offender(
        "traen/analytics/threshold_state/_offender_helper.py",
        "from traen.db.models import ThresholdAnchorCandidate\n\n\n"
        "def fetch_candidates() -> list[ThresholdAnchorCandidate]:\n    return []\n",
    )
    offender("traen/pages/_offender_launder.py", source)
    result = architecture.check_threshold_pipeline()
    assert not result.ok
    assert "_offender_launder.py names candidate-returning fetch_candidates" in result.detail


def test_threshold_guard_exempts_the_declare_write_echo():
    """The one enumerated exception, keyed on its DEFINITION.

    `record_declared_candidate` returns the row it just inserted so the caller
    can echo the stored value back. Receiving the row you wrote is not selecting
    among candidates. A blanket exemption would defeat the check, so this asserts
    the exception set stays small, explicit, and path-qualified.
    """
    assert architecture.THRESHOLD_CANDIDATE_RETURN_EXCEPTIONS == {
        ("traen/analytics/threshold_state/declare.py", "record_declared_candidate")
    }


def test_threshold_guard_states_the_limit_it_cannot_establish():
    """The guard must not claim module-level unreachability, because it cannot.

    The symbol lives in `traen/db/models.py`, which nearly everything imports for
    unrelated reasons. Gap 3 and gap 4 both recorded this guard as unfixed;
    writing "now transitive" over it would be the same overclaim in a third form,
    so the ceiling is in the docstring AND in the passing message.
    """
    # getdoc: Python 3.13 strips a docstring's indentation when it compiles, 3.12 keeps it.
    doc = inspect.getdoc(architecture.check_threshold_pipeline) or ""
    assert "does **not** establish\nmodule-level unreachability" in doc
    assert "NOT module-reachability" in architecture.check_threshold_pipeline().detail


# ── the walk itself ─────────────────────────────────────────────────────────
#
# Gap 4's review found a guard that did not guard: `from traen.db import session`
# named `traen.db`, so a guard banning `traen.db.session` did not fire on a direct
# import OF it. Kept when gap 4's fit and its own purity guard left (WP30): every
# closure guard here rests on `_imported_modules`.


def test_a_package_from_import_is_resolved_to_the_submodule(scratch_tree):
    probe = scratch_tree / "traen/analytics/capability/_review_probe.py"
    probe.write_text(
        "from . import evidence_key\n"
        "from traen.analytics import load\n"
        "from traen.db import session\n"
        "from traen.db.models import ActivityResult\n",
        encoding="utf-8",
    )
    seen = set(common._imported_modules(probe))

    assert "traen.analytics.capability.evidence_key" in seen  # bare relative package-from
    assert "traen.analytics.load" in seen                # absolute package-from
    assert "traen.db.session" in seen                    # the forbidden root itself
    # A CLASS name is not a module and must not become an edge.
    assert "traen.db.models.ActivityResult" not in seen


def _with_prepended_import(relative: str, line: str, check):
    """Prepend an import to a module of the scratch tree, run the check, restore. Always."""
    path = _planting_root() / relative
    original = path.read_text(encoding="utf-8")
    try:
        path.write_text(line + original, encoding="utf-8")
        return check()
    finally:
        path.write_text(original, encoding="utf-8")


# ── gap 13: the environment guards ──────────────────────────────────────────
#
# Two new checks, and the same rule that caught gap 5: a guard is green for the
# wrong reason until an offender fires it FROM the entry point it claims to
# walk. So both `resolve.py` and `models.py` get their own offender, rather than
# one test that would pass if either had been left out of the module tuple.


def test_environment_guards_are_green_on_the_real_tree():
    for check in (
        domain_rules.check_environment_purity,
        domain_rules.check_environment_vocabulary,
    ):
        result = check()
        assert result.ok, f"{result.name}: {result.detail}"


def test_environment_purity_catches_RESOLVE_reaching_a_session(offender):
    offender(
        "traen/analytics/environment/_offender_session.py",
        "from traen.db.session import session_scope  # noqa: F401\n",
    )
    result = _with_prepended_import(
        "traen/analytics/environment/resolve.py",
        "from traen.analytics.environment._offender_session import session_scope  # noqa: F401\n",
        domain_rules.check_environment_purity,
    )
    assert not result.ok
    assert "traen.db.session" in result.detail


def test_environment_purity_catches_MODELS_reaching_a_session(offender):
    """The second entry point, tested separately for gap 5's reason.

    `ENVIRONMENT_PURE_MODULES` is a tuple, and a test that only offends through
    `resolve.py` would pass just as well had `models.py` never been added to it.
    """
    offender(
        "traen/analytics/environment/_offender_models.py",
        "from traen.db.coach import migrate_to_head  # noqa: F401\n",
    )
    result = _with_prepended_import(
        "traen/analytics/environment/models.py",
        "from traen.analytics.environment._offender_models import migrate_to_head  # noqa: F401\n",
        domain_rules.check_environment_purity,
    )
    assert not result.ok
    assert "traen.db.coach" in result.detail


def test_environment_purity_catches_a_RELATIVE_reach_two_hops_down(offender):
    """`from .x import ...` names nothing a blacklist matches — gap 3's finding."""
    offender(
        "traen/analytics/environment/_offender_rel.py",
        "from ..load import metrics  # noqa: F401\n",
    )
    result = _with_prepended_import(
        "traen/analytics/environment/resolve.py",
        "from traen.analytics.environment._offender_rel import metrics  # noqa: F401\n",
        domain_rules.check_environment_purity,
    )
    assert not result.ok
    assert "traen.analytics.load" in result.detail


def test_environment_purity_catches_a_reach_to_the_PLAN_WRITE(offender):
    """A temperature must never be one line from mutating a plan: "you are a coach, not a
    clinician" is a prompt rule everywhere else and structural here."""
    offender(
        "traen/analytics/environment/_offender_write.py",
        "from traen.coach.write import put_week  # noqa: F401\n",
    )
    result = _with_prepended_import(
        "traen/analytics/environment/resolve.py",
        "from traen.analytics.environment._offender_write import put_week  # noqa: F401\n",
        domain_rules.check_environment_purity,
    )
    assert not result.ok
    assert "traen.coach" in result.detail


@pytest.mark.usefixtures("scratch_tree")
def test_environment_purity_catches_its_PACKAGE_INIT_reaching_a_session():
    """Importing `traen.analytics.environment.models` runs the package's `__init__.py`; the walk left
    the package inits out (round 2's survey, K-12)."""
    result = _with_prepended_import(
        "traen/analytics/environment/__init__.py",
        "from traen.db.session import session_scope  # noqa: F401\n",
        domain_rules.check_environment_purity,
    )
    assert not result.ok
    assert "traen.db.session" in result.detail


@pytest.mark.usefixtures("scratch_tree")
@pytest.mark.parametrize("line", [
    "CONDITIONS_SPAN_NOTE_C = 10\n",
    # arithmetic, a tuple and a call carry a number too (round 2's survey, K-19)
    "CONDITIONS_SPAN_NOTE_C = 4 / 5\n",
    "CONDITIONS_SPAN_NOTE_C: tuple[int, int] = (3, 5)\n",
    "CONDITIONS_SPAN_NOTE_C = round(0.8)\n",
], ids=["bare", "arithmetic", "tuple", "call"])
def test_environment_purity_catches_a_MODULE_LEVEL_CONSTANT(line):
    """The constant this gap cut, trying to come back.

    A `CONDITIONS_SPAN_NOTE_C = 10` was specified, defended as empirically
    separating in this population, and cut at review: a threshold that decides
    only whether a sentence prints still decides, on no established effect size
    and with no reference to travel with it. The guard is what makes that
    decision durable rather than a comment.
    """
    result = _with_prepended_import(
        "traen/analytics/environment/resolve.py", line, domain_rules.check_environment_purity,
    )
    assert not result.ok
    assert "CONDITIONS_SPAN_NOTE_C" in result.detail
    assert "still decides" in result.detail


@pytest.mark.usefixtures("scratch_tree")
def test_environment_purity_does_NOT_flag_an_ordinary_string_or_bool():
    """The constant check must not fire on every module-level assignment."""
    result = _with_prepended_import(
        "traen/analytics/environment/resolve.py",
        '_UNITS = "celsius"\n_DEBUG = False\n',
        domain_rules.check_environment_purity,
    )
    assert result.ok, result.detail


@pytest.mark.usefixtures("scratch_tree")
def test_environment_vocabulary_catches_a_RESERVED_symbol():
    """gap 2 reserved `strain` in `EnvironmentDemand`'s own docstring: a
    physiological response is not identifiable from dry-bulb and humidity."""
    result = _with_prepended_import(
        "traen/analytics/environment/resolve.py",
        "def heat_strain_index():\n    return None\n\n",
        domain_rules.check_environment_vocabulary,
    )
    assert not result.ok
    assert "strain" in result.detail


@pytest.mark.usefixtures("scratch_tree")
def test_environment_vocabulary_catches_the_word_this_gap_EXISTS_to_prevent():
    """`adjusted_pace` is the whole gap's failure in one identifier."""
    result = _with_prepended_import(
        "traen/analytics/environment/resolve.py",
        "def adjusted_pace_for_temperature():\n    return None\n\n",
        domain_rules.check_environment_vocabulary,
    )
    assert not result.ok
    assert "adjusted" in result.detail


@pytest.mark.usefixtures("scratch_tree")
def test_environment_vocabulary_allows_a_DOCSTRING_explaining_the_reservation():
    """The rule must be statable where it is canonical.

    A text scan that flagged prose would make the module unable to say why the
    word is reserved — which is where every other gap put its reasoning.
    """
    result = _with_prepended_import(
        "traen/analytics/environment/resolve.py",
        '"""strain is reserved by gap 2 and acclimation is not modelled here."""\n',
        domain_rules.check_environment_vocabulary,
    )
    assert result.ok, result.detail


def test_environment_purity_catches_the_SCHEMAS_model_reaching_a_session(offender):
    """The third entry point, added when the boundary models moved down a layer.

    `ENVIRONMENT_PURE_MODULES` gained `traen/schemas/conditions.py` so that
    satisfying the analytics->schemas dependency rule did not move the models
    out of the guard protecting them. A test that only offends through
    `resolve.py` would pass just as well had the new entry never been added —
    gap 5's finding, third time.
    """
    offender(
        "traen/schemas/_offender_conditions.py",
        "from traen.db.session import session_scope  # noqa: F401\n",
    )
    result = _with_prepended_import(
        "traen/schemas/conditions.py",
        "from traen.schemas._offender_conditions import session_scope  # noqa: F401\n",
        domain_rules.check_environment_purity,
    )
    assert not result.ok
    assert "traen.db.session" in result.detail


@pytest.mark.usefixtures("scratch_tree")
def test_environment_vocabulary_covers_the_SCHEMAS_model_too():
    """The reserved words follow the models, not the directory they sit in."""
    result = _with_prepended_import(
        "traen/schemas/conditions.py",
        "def thermal_strain_index():\n    return None\n\n",
        domain_rules.check_environment_vocabulary,
    )
    assert not result.ok
    assert "strain" in result.detail


# ── #322 — the session toolkit's vocabulary ─────────────────────────────────
# An observation names what the numbers did. The guard scans the result shapes,
# the tool and the whole session_analysis package.

def test_session_assessment_vocabulary_catches_a_reserved_word_in_an_IDENTIFIER(offender):
    offender(
        "traen/analytics/session_analysis/_offender_name.py",
        "def session_readiness_score() -> float:\n    return 0.0\n",
    )
    result = domain_rules.check_session_assessment_vocabulary()
    assert not result.ok
    assert "readiness" in result.detail


def test_session_assessment_vocabulary_catches_a_reserved_word_in_a_NAME_LIKE_STRING(offender):
    """A `Literal` value or an enum member is a name; `fatigue_signal` reaching a
    reader through a finding kind is exactly the claim the record exists to refuse."""
    offender(
        "traen/analytics/session_analysis/_offender_value.py",
        'KIND = "fatigue_signal"\n',
    )
    result = domain_rules.check_session_assessment_vocabulary()
    assert not result.ok
    assert "fatigue" in result.detail


def test_session_assessment_vocabulary_catches_a_reserved_list(offender):
    """A tuple that spells the words inherits no exemption, whatever its name."""
    offender(
        "traen/analytics/session_analysis/_offender_copy.py",
        'MY_WORDS = (r"\\bfatigued?\\b", r"\\bbecause\\b")\n',
    )
    result = domain_rules.check_session_assessment_vocabulary()
    assert not result.ok
    assert "fatigue" in result.detail and "cause" in result.detail


def test_session_assessment_vocabulary_ALLOWS_the_prose(offender):
    """The mirror, and it is load-bearing: the module has to be able to say why."""
    offender(
        "traen/analytics/session_analysis/_offender_allowed.py",
        'NOTE = (\n'
        '    "Nothing here computes a readiness or a diagnosis, because every finding is an "\n'
        '    "observation and the explanation is a hypothesis with a rival."\n'
        ')\n',
    )
    result = domain_rules.check_session_assessment_vocabulary()
    assert result.ok, result.detail


# ── gap 14 — the life-stage boundary ────────────────────────────────────────
# The refusal this gap ships is structural rather than textual: a reproductive
# health domain is recorded when the athlete volunteers it and is never inferred
# from the stored demographic. `AthleteProfile.sex` is the one route the schema
# actually offers, so the guard is what makes "display-only" a guarantee.


def test_life_stage_guard_catches_a_BRANCH_on_the_stored_sex(offender):
    """The failure in the shape it would really arrive in.

    Gap 14's own text warns against reading these domains "through a generic
    male-derived training model". Branching on the stored sex does not fix that
    — it inverts it, and asks an intimate question because a column said so.
    """
    offender(
        "traen/analytics/_offender_sex_branch.py",
        "def should_ask(profile) -> bool:\n"
        "    if profile.sex == 'female':\n"
        "        return True\n"
        "    return False\n",
    )
    result = domain_rules.check_life_stage_boundary()
    assert not result.ok
    assert "_offender_sex_branch.py" in result.detail
    assert "touches `.sex`" in result.detail


def test_life_stage_guard_catches_a_DICT_read_of_sex(offender):
    """An attribute blacklist that misses `profile["sex"]` is gap 2's re-export
    finding in a new place: the same read, spelled so nothing matches."""
    offender(
        "traen/analytics/_offender_sex_key.py",
        "def read(profile: dict):\n    return profile['sex']\n",
    )
    result = domain_rules.check_life_stage_boundary()
    assert not result.ok
    assert "_offender_sex_key.py" in result.detail


def test_life_stage_guard_ALLOWS_a_docstring_explaining_the_refusal(offender):
    """The mirror, and it is load-bearing (gap 5's rule).

    A module must stay able to say WHY the field is untouchable. A guard that
    only ever fires proves nothing about what it permits, and one that flagged
    its own rationale would delete the part a later reader needs most.

    Prose passes with no exemption machinery: comments never reach the AST, and
    a docstring is ONE string constant that is never equal to ``"sex"``. The
    first cut carried a docstring-exemption block, which is dead here because the
    match is exact equality on one word — this test passed identically with it
    deleted. If the matcher is ever widened to substrings, that exemption has to
    come back AND this test has to be rewritten to prove it fires.
    """
    offender(
        "traen/analytics/_offender_sex_prose.py",
        '"""Nothing here reads the stored sex field.\n\n'
        'A reproductive-health domain is recorded when the athlete volunteers it,\n'
        'never inferred from a demographic — see check_life_stage_boundary.\n'
        '"""\n',
    )
    result = domain_rules.check_life_stage_boundary()
    assert result.ok, result.detail


# --------------------------------------------------------------------------
# The phrase guard must survive a re-wrap (gap 16, 2026-08-16)
# --------------------------------------------------------------------------


def test_phrase_matching_is_whitespace_insensitive():
    """A guarded phrase split across two lines has not been lost.

    MUST_SURVIVE_PHRASES protects prose in hard-wrapped markdown. Re-flowing a
    paragraph — which an editor does without touching a word — used to break the
    guard and fail the build for a phrase that is plainly on the page. This
    caught two of gap 16's five new phrases on their first run.
    """
    collapse = served_text._flat
    wrapped = (
        "ground contact and vertical oscillation describe how the athlete moved. "
        "They do\nnot identify a fault, nothing here computes one"
    )
    assert "They do not identify a fault" not in wrapped          # the old behaviour
    assert collapse("They do not identify a fault") in collapse(wrapped)


def test_phrase_matching_is_not_tolerant_of_CONTENT():
    """Collapsing whitespace may forgive layout and must never forgive wording."""
    collapse = served_text._flat
    text = "They do not identify a technical fault"
    assert collapse("They do not identify a fault") not in collapse(text)


def test_every_guarded_phrase_is_present_right_now():
    """The live guard, run against the live files — not a fixture."""
    result = served_text.check_prompt_phrases()
    assert result.ok, result.detail


# --- #115 review: the file-level exemption defeated the guarantee ------------
# The first cut skipped allowlisted modules before parsing them, so the two
# files that already hold the value were the two places a fork could be added
# unchecked. These are ordinary evolving modules, not immutable one-line
# adapters. Both directions are pinned: a fork inside an allowed module fails,
# and the presence-check-plus-render that both real display sites actually use
# still passes.


#: The dashboard Profile's presence check on the recorded sex (``athletes.sex`` since the MCP
#: pivot's D2): the line the display tests below plant their forks beside.
_PROFILE_PRESENCE_CHECK = "    if athlete is not None and athlete.sex:\n"


def _patch_allowed_module(relative: str, old: str, new: str):
    """Rewrite a line in the scratch tree's copy of an allowlisted module; the caller restores it."""
    path = _planting_root() / relative
    original = path.read_text(encoding="utf-8")
    assert old in original, f"fixture stale: {old!r} not in {relative}"
    path.write_text(original.replace(old, new, 1), encoding="utf-8")
    return path, original


@pytest.mark.usefixtures("scratch_tree")
def test_life_stage_guard_catches_a_VALUE_FORK_inside_an_ALLOWED_module():
    """The reviewer's mirror: an allowlisted file is not an unchecked file.

    `if p.sex == "female"` in the dashboard renderer is the failure this gap
    refuses, added in the one place the old guard could not see.
    """
    path, original = _patch_allowed_module(
        "traen/pages/dashboard/profile.py",
        _PROFILE_PRESENCE_CHECK,
        "    if athlete is not None and athlete.sex == 'female':\n",
    )
    try:
        result = domain_rules.check_life_stage_boundary()
    finally:
        path.write_text(original, encoding="utf-8")
    assert not result.ok
    assert "profile.py" in result.detail
    assert "DECIDING position" in result.detail


@pytest.mark.usefixtures("scratch_tree")
def test_life_stage_guard_catches_a_LOOKUP_KEY_fork_inside_an_ALLOWED_module():
    """A dict keyed on the value is a fork that no comparison appears in.

    Banning only `==` would leave `ADVICE[p.sex]` legal, which is the same
    decision spelled so nothing matches — gap 2's re-export finding again.
    """
    path, original = _patch_allowed_module(
        "traen/pages/dashboard/profile.py",
        _PROFILE_PRESENCE_CHECK,
        "    _ = {'female': 1, 'male': 2}[athlete.sex]\n" + _PROFILE_PRESENCE_CHECK,
    )
    try:
        result = domain_rules.check_life_stage_boundary()
    finally:
        path.write_text(original, encoding="utf-8")
    assert not result.ok
    assert "DECIDING position" in result.detail


@pytest.mark.usefixtures("scratch_tree")
def test_life_stage_guard_ALLOWS_the_presence_check_both_display_sites_use():
    """The mirror, and it is what stops the fix from banning what it permits.

    `if p.sex:` decides whether to RENDER a row, not what to coach. A guard
    that failed it would fail the real tree, so this asserts the shape
    explicitly rather than relying on the tree happening to stay green.
    """
    path, original = _patch_allowed_module(
        "traen/pages/dashboard/profile.py",
        _PROFILE_PRESENCE_CHECK,
        _PROFILE_PRESENCE_CHECK + "        pass\n" + _PROFILE_PRESENCE_CHECK,
    )
    try:
        result = domain_rules.check_life_stage_boundary()
    finally:
        path.write_text(original, encoding="utf-8")
    assert result.ok, result.detail


# ── the MCP pivot's D2: the one writer of `athletes.sex` ────────────────────
# The value moved onto the athlete; the operator's CLI is its one writer. A new writer is a
# scope decision, so the declared set is pinned, and a writer module is held to the display
# modules' rule: it stores and prints the value and never decides on it.


def test_the_one_writer_is_the_operators_cli():
    assert domain_rules.SEX_FIELD_WRITERS == ("traen/coach/athlete.py", "traen/commands/athlete.py")


@pytest.mark.usefixtures("scratch_tree")
def test_life_stage_guard_catches_a_FORK_inside_the_WRITER():
    path, original = _patch_allowed_module(
        "traen/coach/athlete.py",
        "    athlete.sex = recorded.value\n",
        "    athlete.sex = recorded.value\n    if athlete.sex == 'Female':\n        pass\n",
    )
    try:
        result = domain_rules.check_life_stage_boundary()
    finally:
        path.write_text(original, encoding="utf-8")
    assert not result.ok
    assert "traen/coach/athlete.py" in result.detail and "DECIDING position" in result.detail


def test_a_writer_anywhere_else_fails(offender):
    """A second writer — a tool, a sync importing a profile — is an offence wherever it is
    planted: the writer modules are declared, not inferred."""
    offender(
        "traen/app/tools/_offender_sex_writer.py",
        "def set_sex(athlete, value):\n    athlete.sex = value\n",
    )
    result = domain_rules.check_life_stage_boundary()
    assert not result.ok
    assert "_offender_sex_writer.py" in result.detail


# ── gap 14's scope amendment (2026-10-02): the HR load's weighting ──────────
# The owner's ruling on session stimulus W3f (option 1; D6): the stored sex is one
# input of one load formula — read once in `_get_athlete_metrics`, handed on once to
# `hr_load_model`, compared once there. These tests work on parsed sources (no file in
# the tree is written): the real modules, with one of them replaced by a planted copy.

_SERVICE = "traen/sync/service.py"
_GARMIN = "traen/transformers/garmin.py"


def _real_trees(**replace: str) -> dict:
    """The real `traen/` trees, from the harness's own parse cache (each parse once per process, not
    once per test: N-7), with each of ``replace`` parsed in its file's place."""
    import ast

    trees = {common._rel(p): common.parsed(p) for p in common._iter_py(ROOT / "traen")}
    for rel, source in replace.items():
        trees[rel] = ast.parse(source)
    return trees


def _source(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _planted(rel: str, old: str, new: str) -> dict:
    source = _source(rel)
    assert old in source, f"fixture stale: {old!r} not in {rel}"
    return _real_trees(**{rel: source.replace(old, new, 1)})


_COMPARISON = '        women = str(sex or "").strip().lower() in _WOMEN_PROFILE_VALUES\n'
_HAND_OFF = 'sex=athlete_metrics.get("sex"))'
#: The read is of the athlete's own record, ``athletes.sex`` (the MCP pivot's D2).
_READ = '            "sex": athlete.sex if athlete is not None else None,\n'
#: The season plan's read it replaced, which no longer sanctions anything.
_SEASON_PLAN_READ = '            "sex": profile.get("sex"),\n'


def test_the_load_weighting_chain_is_the_one_sanctioned_touch():
    """The allowed chain passes: one read, one hand-off, one comparison."""
    assert domain_rules._life_stage_offences(_real_trees()) == []


def test_a_second_comparison_in_hr_load_model_fails():
    offences = domain_rules._life_stage_offences(
        _planted(_GARMIN, _COMPARISON, _COMPARISON + '        if sex == "male":\n            pass\n')
    )
    assert any(o.startswith(f"{_GARMIN}:") for o in offences)
    assert any("does not hold exactly once" in o for o in offences)


def test_a_second_read_in_get_athlete_metrics_fails():
    offences = domain_rules._life_stage_offences(
        _planted(_SERVICE, _READ, _READ + '            "sex_again": athlete.sex,\n')
    )
    assert any(o.startswith(f"{_SERVICE}:") for o in offences)


def test_the_season_plans_profile_is_no_longer_a_read_of_the_chain():
    """D2 moved the value onto the athlete. Reading it from the season plan's profile
    again, in place of the column, breaks the transform's chain: the read and the
    hand-off and the comparison all fail."""
    offences = domain_rules._life_stage_offences(_planted(_SERVICE, _READ, _SEASON_PLAN_READ))
    assert any(o.startswith(f"{_SERVICE}:") for o in offences)
    assert any("transform:" in o and "_get_athlete_metrics" in o for o in offences)


def test_a_read_that_touches_the_field_twice_is_not_the_column_read():
    """The read link is ONE attribute read of the column: a value that also names the
    field another way (a fork inside the read) is no link."""
    offences = domain_rules._life_stage_offences(
        _planted(_SERVICE, _READ, '            "sex": athlete.sex if athlete.sex == "Female" else None,\n')
    )
    assert any(o.startswith(f"{_SERVICE}:") for o in offences)


@pytest.mark.parametrize(
    "value",
    [
        'athlete.sex == "Female"',  # a fork, carried under the key
        '"Female" if athlete.sex in ("f", "w") else None',  # a fork on the value
        "str(athlete.sex).lower()",  # the value rewritten before the one comparison
        "classify(athlete.sex)",  # a second consumer, hidden in the read
        "athlete.sex.lower() if athlete is not None else None",  # a call behind the guard
        "athlete.sex if athlete.name else None",  # gated on something else
        "athlete.sex if other is not None else None",  # guarded on another name
    ],
)
def test_a_read_link_carries_the_stored_value_itself_and_nothing_computed_from_it(value):
    """The read link is exactly ``<athlete>.sex`` or its None guard, as the season plan's
    ``.get("sex")`` was exactly a get: an expression that merely contains one read of the
    column would sanction a fork or a hand-off at the read site (the WP6 review's R1)."""
    offences = domain_rules._life_stage_offences(_planted(_SERVICE, _READ, f'            "sex": {value},\n'))
    assert any(o.startswith(f"{_SERVICE}:") for o in offences), value
    assert any("transform:" in o and "_get_athlete_metrics" in o for o in offences), value


def test_the_bare_column_read_is_a_read_link_too():
    offences = domain_rules._life_stage_offences(_planted(_SERVICE, _READ, '            "sex": athlete.sex,\n'))
    assert offences == []


def test_a_second_hand_off_in_the_transform_fails():
    offences = domain_rules._life_stage_offences(
        _planted(_GARMIN, "        sport_type = normalized[\"activity_type\"]\n",
                 "        sport_type = normalized[\"activity_type\"]\n"
                 "        hr_load_model(lthr=1, resting_hr=0, hr_max=2, sex=athlete_metrics.get(\"sex\"))\n")
    )
    assert any(o.startswith(f"{_GARMIN}:") for o in offences)


def test_a_read_of_the_carried_key_anywhere_else_fails(offender):
    """The key the chain carries is no new door: reading it from the transform's inputs
    in any other module fails exactly as a read of the profile does."""
    offender(
        "traen/analytics/_offender_sex_input.py",
        "def weighting(athlete_metrics: dict) -> bool:\n"
        "    return athlete_metrics.get('sex') == 'Female'\n",
    )
    result = domain_rules.check_life_stage_boundary()
    assert not result.ok
    assert "_offender_sex_input.py" in result.detail


def test_a_sex_parameter_compared_anywhere_else_fails(offender):
    """A second comparison spelled through a parameter, which the literal and attribute
    matchers alone would not see."""
    offender(
        "traen/analytics/_offender_sex_param.py",
        "def ask(sex: str | None) -> bool:\n    return sex == 'female'\n",
    )
    result = domain_rules.check_life_stage_boundary()
    assert not result.ok
    assert "_offender_sex_param.py" in result.detail


def test_a_broken_chain_sanctions_nothing():
    """The chain is sanctioned whole or not at all: without its comparison, the read and
    the hand-off fail too."""
    offences = domain_rules._life_stage_offences(
        _planted(_GARMIN, _COMPARISON, "        women = False\n")
    )
    assert any(o.startswith(f"{_SERVICE}:") for o in offences)
    assert any(o.startswith(f"{_GARMIN}:") for o in offences)


# ── the amendment extended to the forecast (2026-10-02, "ok to the woman part") ──
# The second chain: read once in `zones_view.anchor_snapshot`, handed on once in
# `estimator._hr_anchored_tss`, compared in the same one comparison in `hr_load_model`.

_ZONES_VIEW = "traen/analytics/zones_view.py"
_ESTIMATOR = "traen/analytics/forecast/estimator.py"
_FORECAST_READ = '{"sex": athlete.sex if athlete is not None else None}'
_FORECAST_HAND_OFF = 'sex=weighting.get("sex"))'


def test_both_chains_are_present_and_the_real_tree_passes():
    assert set(domain_rules.LOAD_WEIGHTING_SEX_CHAINS) == {"transform", "forecast"}
    assert _FORECAST_READ in _source(_ZONES_VIEW)
    assert _FORECAST_HAND_OFF in _source(_ESTIMATOR)
    assert domain_rules._life_stage_offences(_real_trees()) == []


def test_a_second_read_in_the_anchor_snapshot_fails():
    offences = domain_rules._life_stage_offences(
        _planted(_ZONES_VIEW, _FORECAST_READ, _FORECAST_READ + ' | {"again": athlete.sex}')
    )
    assert any(o.startswith(f"{_ZONES_VIEW}:") for o in offences)
    assert any("forecast:" in o for o in offences)


def test_a_fork_dressed_as_the_anchor_snapshots_read_fails():
    offences = domain_rules._life_stage_offences(
        _planted(_ZONES_VIEW, _FORECAST_READ, '{"sex": "Female" if athlete.sex == "f" else None}')
    )
    assert any(o.startswith(f"{_ZONES_VIEW}:") for o in offences)
    assert any("forecast:" in o for o in offences)


def test_a_second_hand_off_in_the_forecast_fails():
    offences = domain_rules._life_stage_offences(
        _planted(_ESTIMATOR, _FORECAST_HAND_OFF,
                 _FORECAST_HAND_OFF + '\n    hr_load_model(lthr=1, resting_hr=0, hr_max=2, sex=weighting.get("sex"))')
    )
    assert any(o.startswith(f"{_ESTIMATOR}:") for o in offences)


def test_a_comparison_in_the_forecast_fails():
    """The forecast hands the value on; it never compares it itself."""
    offences = domain_rules._life_stage_offences(
        _planted(_ESTIMATOR, "    reasons = [reason] if reason else []\n",
                 "    reasons = [reason] if reason else []\n"
                 "    if weighting.get('sex') == 'Female':\n        pass\n")
    )
    assert any(o.startswith(f"{_ESTIMATOR}:") for o in offences)


def test_a_third_read_elsewhere_fails(offender):
    """The chain's own read shape, planted in a third place, is not a third chain."""
    offender(
        "traen/analytics/_offender_sex_third_read.py",
        "def inputs(profile: dict) -> dict:\n    return {'sex': profile.get('sex')}\n",
    )
    result = domain_rules.check_life_stage_boundary()
    assert not result.ok
    assert "_offender_sex_third_read.py" in result.detail


def test_a_broken_forecast_chain_sanctions_none_of_it_and_leaves_the_transforms():
    """Each chain is whole or nothing on its own: without the forecast's read, its
    hand-off fails, and the transform's chain still holds."""
    offences = domain_rules._life_stage_offences(
        _planted(_ZONES_VIEW, _FORECAST_READ, "{}")
    )
    assert any(o.startswith(f"{_ESTIMATOR}:") for o in offences)
    assert not any(o.startswith(f"{_SERVICE}:") for o in offences)
    assert not any(o.startswith(f"{_GARMIN}:") for o in offences)
    assert any("forecast:" in o and "anchor_snapshot" in o for o in offences)


def test_a_vocabulary_scan_exempts_a_short_docstring_by_identity(offender):
    """Gap 18's recorded weakness, closed: a cleaned-value comparison exempted
    no docstring whose raw text differs from `ast.get_docstring`'s. Pinned on
    the session toolkit's scan, a reader of the shared `_docstring_nodes`, since
    the weight-bearing scan it was first pinned on left in WP30."""
    offender(
        "traen/analytics/session_analysis/_offender_doc.py",
        '"""Fatigue.\n"""\n',
    )
    result = domain_rules.check_session_assessment_vocabulary()
    assert result.ok, result.detail


def test_migration_import_guard_catches_a_module_level_app_import(tmp_path):
    """#130's shape: a data migration importing a Pydantic planner at module level is
    green in CI and refused by the auto-merge gate, whose environment holds only
    alembic + sqlalchemy. The same import inside upgrade() is fine — the gate never
    runs the body."""
    ok_source = textwrap.dedent(
        """
        from __future__ import annotations
        import json
        import sqlalchemy as sa
        from alembic import op
        import traen.db.base

        def upgrade():
            from traen.analytics.capability.evidence_key import plan_peak_key_rewrite
        """
    )
    (tmp_path / "0001_ok.py").write_text(ok_source, encoding="utf-8")
    assert ci_infra.check_migration_module_imports(tmp_path).ok
    bad_source = textwrap.dedent(
        """
        from traen.analytics.capability.evidence_key import plan_peak_key_rewrite
        from pydantic import BaseModel
        """
    )
    (tmp_path / "0002_bad.py").write_text(bad_source, encoding="utf-8")
    result = ci_infra.check_migration_module_imports(tmp_path)
    assert not result.ok
    assert "0002_bad.py:2  traen.analytics.capability.evidence_key" in result.detail
    assert "0002_bad.py:3  pydantic" in result.detail
    assert "0001_ok.py" not in result.detail


def test_migration_import_guard_is_green_on_the_real_tree():
    result = ci_infra.check_migration_module_imports()
    assert result.ok, result.detail


# ---------------------------------------------------------------------------
# #145 — one result per raw: the raw row lock and the unique constraint.
#
# Each half regresses in a diff that reads like a tidy-up, so each is proved to
# fail on its own against a scratch copy of the real file with only that half
# removed; the real tree must be green.
# ---------------------------------------------------------------------------


def test_one_result_per_raw_guard_is_green_on_the_real_tree():
    result = data_kept.check_one_result_per_raw()
    assert result.ok, result.detail


def test_one_result_per_raw_guard_names_each_half_that_is_missing(tmp_path):
    models = (ROOT / "traen" / "db" / "models.py").read_text(encoding="utf-8")
    service = (ROOT / "traen" / "sync" / "service.py").read_text(encoding="utf-8")

    unconstrained = tmp_path / "models_unconstrained.py"
    unconstrained.write_text(
        models.replace('UniqueConstraint("raw_activity_id", name="uq_activity_result_raw_activity"),', ""),
        encoding="utf-8",
    )
    result = data_kept.check_one_result_per_raw(models_path=unconstrained)
    assert not result.ok
    assert "uq_activity_result_raw_activity" in result.detail

    unlocked = tmp_path / "service_unlocked.py"
    assert service.count("        self._lock_raw(raw)\n") == 1
    unlocked.write_text(service.replace("        self._lock_raw(raw)\n", ""), encoding="utf-8")
    result = data_kept.check_one_result_per_raw(service_path=unlocked)
    assert not result.ok
    assert "_transform_raw does not take _lock_raw as its first statement" in result.detail

    # Only `_lock_raw`'s re-read: other reads in the module take `populate_existing` for their own reasons.
    stale = tmp_path / "service_stale.py"
    lock_at = service.index("    def _lock_raw(")
    option_at = service.index("populate_existing=True", lock_at)
    assert option_at < service.index("\n    def ", lock_at + 1)
    stale.write_text(
        service[:option_at] + "populate_existing=False" + service[option_at + len("populate_existing=True") :],
        encoding="utf-8",
    )
    result = data_kept.check_one_result_per_raw(service_path=stale)
    assert not result.ok
    assert "populate_existing" in result.detail


# ---------------------------------------------------------------------------
# #225 — the served authoring contract must not drift from the schema.
#
# `read_authoring_contract` hands docs/mcp/authoring-contract.md verbatim to every
# surface that writes plans, and the always-inlined doctrine tells every agent to
# read it "before your first put".
# Its strength example omitted the required `StrengthBlockItem.priority`
# for as long as the field has existed: the documented starting point was a write
# the gates refuse. Nothing caught it because markdown cannot import Python.
#
# Every test below reads the REAL served document. A hand-written fixture beside it
# would have stayed green through the whole defect — which is the point.
# ---------------------------------------------------------------------------

CONTRACT_PATH = ROOT / "docs" / "mcp" / "authoring-contract.md"


def _served_contract() -> str:
    return CONTRACT_PATH.read_text(encoding="utf-8")


def test_the_served_strength_example_validates_against_the_real_model():
    """#225's own reproduction, on the served document rather than a copy of it.

    Before the fix this raised exactly one error,
    `(('blocks', 0, 'items', 0, 'priority'), 'missing')`.
    """
    import re

    from traen.plan.file_io import yaml_load_text
    from traen.plan.prescriptions.strength import StrengthSession

    section = _served_contract().split("## Strength — a different shape", 1)[1]
    example = re.search(r"```yaml\n(.*?)```", section, re.S).group(1)
    payload = yaml_load_text(example, source="contract example")["prescription"]

    session = StrengthSession.model_validate(payload)
    assert session.blocks[0].items[0].priority == "must_do"


def test_the_contract_states_the_priority_vocabulary_it_now_uses():
    """A required field an example uses and the prose never explains is half-served:
    the agent can copy the example but cannot author a second item from it."""
    text = _served_contract()
    assert "must_do | nice_to_have" in text
    assert "`must_do` or `nice_to_have`" in text
    assert "`type: note`" in text  # priority is required on a note item too


def test_the_served_authoring_examples_are_writable_on_the_real_tree():
    result = served_text.check_authoring_contract_examples()
    assert result.ok, result.detail


def test_the_example_guard_catches_a_DROPPED_required_field():
    """The exact #225 regression, replayed against the guard: delete the one line
    the fix added and the build must go red naming the field and its path."""
    served = _served_contract()
    without_priority = served.replace(
        "          priority: must_do       # must_do | nice_to_have — required on EVERY item\n",
        "",
    )
    assert without_priority != served, "the served strength example no longer carries `priority`"

    problems = served_text.authoring_contract_example_problems(without_priority)
    assert problems, "the guard passed a contract whose strength example cannot validate"
    assert any("blocks.0.items.0.priority" in p for p in problems), problems
    assert any("Strength" in p for p in problems), problems


def test_the_example_guard_catches_an_example_the_PUT_GATE_would_refuse():
    """Validating is not the whole bar. An example that parses but trips a
    fail-closed gate is the same broken starting point one step later — here the
    strength duration band, whose numbers the contract itself teaches."""
    served = _served_contract()
    absurd = served.replace("    estimated_duration_minutes: 40.0", "    estimated_duration_minutes: 400.0")
    assert absurd != served

    problems = served_text.authoring_contract_example_problems(absurd)
    assert any("STRENGTH_DURATION_OVERESTIMATED" in p for p in problems), problems


def test_a_contract_example_with_reps_in_a_work_description_fails():
    """The rule the contract exists to teach: a rep scheme in a work segment's prose is a
    write the prose gate refuses, so a served example carrying one must fail the build too."""
    served = _served_contract()
    assert served_text.authoring_contract_example_problems(served) == []
    smuggled = served.replace(
        "          name: Threshold rep\n          intent: work\n",
        "          name: Threshold rep\n          intent: work\n          description: 6x800m @ 3:20/km\n",
    )
    assert smuggled != served, "the served run example no longer has its `Threshold rep` work segment"

    problems = served_text.authoring_contract_example_problems(smuggled)
    assert len(problems) == 1 and "STRUCTURE_IN_PROSE" in problems[0], problems
    assert "Run / bike / swim prescriptions" in problems[0], problems


def test_the_example_guard_catches_an_UNREGISTERED_complete_example():
    """The class, not the instance: a third complete prescription example added to
    the contract must fail the build until it is registered for validation, rather
    than being served unchecked."""
    added = _served_contract() + (
        "\n## Swim — an example nobody registered\n"
        "\n```yaml\n"
        "prescription:\n"
        "  description: nothing validates this\n"
        "```\n"
    )
    problems = served_text.authoring_contract_example_problems(added)
    assert any("no guard validates" in p for p in problems), problems
    assert any("Swim — an example nobody registered" in p for p in problems), problems


def test_the_example_guard_catches_a_RENAMED_section():
    """A rename must re-declare coverage, not silently drop out of it."""
    renamed = _served_contract().replace(
        "## Strength — a different shape", "## Strength sessions"
    )
    problems = served_text.authoring_contract_example_problems(renamed)
    assert any("expected exactly 1" in p and "Strength — a different shape" in p for p in problems), problems
    assert any("no guard validates" in p for p in problems), problems


def test_the_example_guard_notices_a_LOST_envelope():
    """Every example is validated by pasting it into the served envelope, so an
    envelope the guard cannot find would quietly stop exercising the dispatch."""
    problems = served_text.authoring_contract_example_problems(
        _served_contract().replace("## Session envelope (every sport)", "## The session envelope")
    )
    assert any("Session envelope" in p and "expected exactly 1" in p for p in problems), problems


# ---------------------------------------------------------------------------
# The floor under all of the above: EVERY served yaml fence must PARSE.
#
# The guard's first version reached only the two COMPLETE prescriptions, and two
# other served fences were not YAML at all — found incidentally during #230 and
# #231, and each one a syntax error rather than a plan for any agent that pasted
# it. Both are replayed below. The targets one against the real served document;
# the macro and wiki sections that held the other two shapes left the contract with
# the MCP pivot (WP3b), so those shapes are planted into a copy of it.
# ---------------------------------------------------------------------------

# The `goal_races` item as it was served: a FLOW mapping continued with BLOCK keys.
_FLOW_THEN_BLOCK_RACE = (
    'goal_races:\n  - {name: "...", date: 2026-08-30, priority: A, sport: triathlon}'
    "   # A | B | C\n"
)
# The `targets` example as it was served: three modes shown as three `intensity`
# keys in ONE mapping — a duplicate key the plan boundary refuses since #224/#230.
_ONE_MODE_TARGETS = "targets:\n  intensity: {zone: Z2, of: ftp}\n"
_THREE_MODES_IN_ONE_MAPPING = (
    "targets:\n"
    "  intensity: {zone: Z2, of: ftp}            # zone mode\n"
    "  intensity: {percent: 106.0, of: ftp}      # percent mode\n"
    '  intensity: {offset: "+5s/100m", of: css}  # offset mode\n'
)
#: A frontmatter example, as the wiki pages' section served one: markdown behind YAML
#: frontmatter, a document STREAM by YAML's own rules.
_FRONTMATTER_HEADING = "## A page with frontmatter"
_FRONTMATTER_SECTION = (
    f"\n{_FRONTMATTER_HEADING}\n\n```yaml\n---\n"
    "type: synthesis\n"
    "revision: 2                # integer; bump on every content change\n"
    "---\n\n# page body markdown\n```\n"
)


def _with(section: str) -> str:
    """The real served contract with ``section`` appended."""
    return _served_contract() + section


def test_the_example_guard_catches_a_FENCE_THAT_IS_NOT_YAML():
    """The macro defect: a list item opened as a flow mapping and continued with
    block keys. YAML cannot do that, so the parser raises before any schema is
    reached — plain `safe_load` would have caught this one too; nothing was
    parsing the fence at all."""
    continued = _FLOW_THEN_BLOCK_RACE + "    result:\n      status: finished\n"  # ...and its block keys
    problems = served_text.authoring_contract_example_problems(
        _with(f"\n## Races, as once served\n\n```yaml\n{continued}```\n")
    )
    assert any("Races, as once served" in p and "not parseable YAML" in p for p in problems), problems
    assert any("expected <block end>" in p for p in problems), problems


def test_the_example_guard_catches_a_DUPLICATE_MAPPING_KEY_fence():
    """The targets defect. Three alternative modes written as three `intensity`
    keys is one mapping repeating a key — refused at the plan YAML boundary since
    #224, so the fence must be parsed by `PlanYamlLoader` and not `safe_load`,
    which would silently keep the last mode."""
    served = _served_contract()
    reverted = served.replace(_ONE_MODE_TARGETS, _THREE_MODES_IN_ONE_MAPPING)
    assert reverted != served, "the served targets example no longer shows one mode per fence"

    problems = served_text.authoring_contract_example_problems(reverted)
    assert any("Intensity targets" in p and "duplicate key 'intensity'" in p for p in problems), problems


def test_no_served_section_is_a_frontmatter_example_since_the_wiki_left_the_contract():
    assert served_text.CONTRACT_FRONTMATTER_SECTIONS == frozenset()
    assert served_text.check_authoring_contract_examples().ok


def test_the_frontmatter_exception_is_NARROW_not_a_blanket_swallow():
    """A registered frontmatter fence is exempt from the document COUNT only: parsed as a
    stream by the same strict loader, so a duplicate key inside it still fails the build."""
    broken = _with(_FRONTMATTER_SECTION.replace(
        "revision: 2                # integer; bump on every content change\n",
        "revision: 2                # integer; bump on every content change\nrevision: 3\n",
    ))
    problems = served_text.authoring_contract_example_problems(
        broken, frontmatter_sections=frozenset({_FRONTMATTER_HEADING})
    )
    assert any("A page with frontmatter" in p and "duplicate key 'revision'" in p for p in problems), problems
    # Registered and well-formed, it passes.
    assert not served_text.authoring_contract_example_problems(
        _with(_FRONTMATTER_SECTION), frontmatter_sections=frozenset({_FRONTMATTER_HEADING})
    )


def test_the_frontmatter_exception_is_drawn_by_REGISTRATION():
    """Not by a leading `---`, and not by catching the error: an unregistered section's
    fence fails single-document parsing like any other."""
    problems = served_text.authoring_contract_example_problems(_with(_FRONTMATTER_SECTION))
    assert any("A page with frontmatter" in p and "another document" in p for p in problems), problems


def test_a_RENAMED_frontmatter_section_drops_out_of_its_registration():
    """A rename must re-declare the exemption rather than inherit it — and the
    renamed section is meanwhile parsed as an ordinary single document."""
    renamed = _with(_FRONTMATTER_SECTION.replace(_FRONTMATTER_HEADING, "## A page"))
    problems = served_text.authoring_contract_example_problems(
        renamed, frontmatter_sections=frozenset({_FRONTMATTER_HEADING})
    )
    assert any("serves no yaml example" in p for p in problems), problems
    assert any("A page" in p and "not parseable YAML" in p for p in problems), problems


def test_the_frontmatter_registration_cannot_SILENCE_an_ordinary_fence():
    """Registering a section that is not frontmatter would exempt it from the
    single-document rule, so the registration is checked in both directions."""
    problems = served_text.authoring_contract_example_problems(
        _served_contract(),
        frontmatter_sections=frozenset({"## Session envelope (every sport)"}),
    )
    assert any("Session envelope" in p and "is not a frontmatter example" in p for p in problems), problems


# ── the test-discovery guard (issue #284) ────────────────────────────────────
#
# The class it protects is silent by construction: a stranded test does not fail,
# it does not print, and the only evidence it exists is that somebody wrote it.
# So both polarities are pinned here, and every offence is driven through a
# SCRATCH tree plus a synthetic file listing — never the real index, which the
# check is separately asserted to be green over.


def _discovery_tree(tmp_path, files: dict[str, str]) -> Path:
    """A miniature repo: the two config files the check reads, plus `files`."""
    (tmp_path / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\ntestpaths = ["tests/traen"]\n', encoding="utf-8"
    )
    (tmp_path / "web").mkdir(exist_ok=True)
    (tmp_path / "web" / "vitest.config.js").write_text(
        'export default defineConfig({ test: { include: ["src/**/*.test.js"] } });\n', encoding="utf-8"
    )
    for rel, source in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(source), encoding="utf-8")
    return tmp_path


def _discovery(tmp_path, files: dict[str, str]):
    root = _discovery_tree(tmp_path, files)
    tracked = ["pyproject.toml", "web/vitest.config.js", *files]
    return suite_checks.check_test_discovery(root=root, tracked=tracked)


def test_discovery_guard_is_green_on_a_correctly_placed_suite(tmp_path):
    """The baseline the offences below are measured against — and the shape of
    the real tree: tests under the target, helpers beside them, web tests under
    `web/src` as `*.test.js`."""
    result = _discovery(tmp_path, {
        "tests/traen/test_thing.py": "def test_thing():\n    assert True\n",
        "tests/traen/helper.py": "CONSTANT = 1\n",
        "tests/traen/conftest.py": "import pytest\n",
        "web/src/lib/format.test.js": "// vitest\n",
    })
    assert result.ok, result.detail
    assert "1 tracked test module" in result.detail and "1 under web/src/" in result.detail


def test_discovery_guard_catches_a_python_test_outside_the_pytest_target(tmp_path):
    """The straightforward stranding: a real test module one directory outside
    the root the gate points pytest at. It passes ruff, it reads like a test, and
    it runs nowhere."""
    result = _discovery(tmp_path, {"tests/e2e/test_smoke.py": "def test_smoke():\n    assert True\n"})
    assert not result.ok
    assert "tests/e2e/test_smoke.py" in result.detail
    assert "pytest never collects it" in result.detail


def test_discovery_guard_catches_tests_hidden_in_an_uncollected_module(tmp_path):
    """The same defect from the other side: the module is inside the target but
    named so pytest walks past it. The suite carries four legitimate helper
    modules there, which is exactly why this is easy to do by accident."""
    result = _discovery(tmp_path, {"tests/traen/audit_helpers.py": "def test_hidden():\n    assert True\n"})
    assert not result.ok
    assert "tests/traen/audit_helpers.py defines test_hidden" in result.detail


def test_discovery_guard_allows_a_domain_name_that_only_LOOKS_like_a_test(tmp_path, monkeypatch):
    """`traen/plan/test_protocols.py` is the registry of physiological test
    protocols — domain vocabulary, no tests. The exemption is what keeps this
    check from being ceremony."""
    monkeypatch.setattr(suite_checks, "NON_TEST_TEST_NAMES", {"traen/plan/test_protocols.py": "the registry"})
    result = _discovery(tmp_path, {"traen/plan/test_protocols.py": 'FTP = "ftp_20min"\n'})
    assert result.ok, result.detail


def test_discovery_guard_refuses_an_exemption_that_started_hiding_tests(tmp_path, monkeypatch):
    """The exemption is re-verified by AST, never trusted: the day that file
    grows a `test_*` function, the allowlist would be laundering a stranded test
    and the check says so instead."""
    monkeypatch.setattr(suite_checks, "NON_TEST_TEST_NAMES", {"traen/plan/test_protocols.py": "the registry"})
    result = _discovery(tmp_path, {
        "traen/plan/test_protocols.py": 'FTP = "ftp_20min"\n\ndef test_registry_is_sorted():\n    assert True\n',
    })
    assert not result.ok
    assert "is hiding real tests" in result.detail


def test_discovery_guard_catches_a_web_test_the_include_cannot_reach(tmp_path):
    """The two shapes a check written against today's file listing would miss: a
    TypeScript spec, and one placed outside `web/src`. Neither matches vitest's
    `src/**/*.test.js`, so `npm --prefix web run test` never sees either."""
    result = _discovery(tmp_path, {
        "web/src/lib/api.test.ts": "// typescript\n",
        "web/e2e/login.spec.js": "// playwright-shaped\n",
    })
    assert not result.ok
    assert "web/src/lib/api.test.ts" in result.detail and "web/e2e/login.spec.js" in result.detail


def test_discovery_guard_fires_when_testpaths_and_the_gate_disagree(tmp_path):
    """`run_checks` passes PYTEST_TARGETS explicitly, so a narrowed `testpaths`
    would not change CI — it would only mean a developer's bare `pytest` ran a
    different suite from the one the gate is green over."""
    root = _discovery_tree(tmp_path, {})
    (root / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\ntestpaths = ["tests/traen/analytics"]\n', encoding="utf-8"
    )
    result = suite_checks.check_test_discovery(root=root, tracked=["pyproject.toml", "web/vitest.config.js"])
    assert not result.ok
    assert "testpaths" in result.detail and "different suite" in result.detail


def test_discovery_guard_fires_when_vitest_narrows_its_include(tmp_path):
    """Narrowing the config is how the web suite would shrink silently. The
    mirrored constant is re-read from the config here so that cannot happen
    without failing the build first."""
    root = _discovery_tree(tmp_path, {})
    (root / "web" / "vitest.config.js").write_text(
        'export default defineConfig({ test: { include: ["src/lib/*.test.js"] } });\n', encoding="utf-8"
    )
    result = suite_checks.check_test_discovery(root=root, tracked=["pyproject.toml", "web/vitest.config.js"])
    assert not result.ok
    assert "include=['src/lib/*.test.js']" in result.detail
