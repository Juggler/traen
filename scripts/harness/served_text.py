"""Checks on what traen serves the athlete's Claude: the contract's phrases and examples, the tool
names it may cite, write authorship, the surface itself and its budget, the plugin's skill, the
strength and zone doctrine."""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Callable
from pathlib import Path

from scripts.harness import paths as _paths
from scripts.harness.common import CheckResult, _exception_text, _rel, parsed, walked


def _flat(text: str) -> str:
    """Collapse whitespace runs, so a hand-wrapped line break cannot hide a phrase."""
    return re.sub(r"\s+", " ", text)


# ── Served-text integrity ────────────────────────────────────────────────────
# The one document traen serves (`read_authoring_contract`) carries the rules the plan
# writes are held to; a rewrite that drops one fails silently. Each entry: (file, list
# of phrases that must survive verbatim). Keep phrases short enough to survive honest
# rewording of the surrounding text, long enough to be unambiguous.
#
# A phrase is guarded where it is CANONICAL, not everywhere it could appear. The coaching
# procedures, skills and doctrine this guarded until 2026-10-29 left with the in-app
# agents (the final-design cleanup, D3); a tool's own rules travel in its description.
MUST_SURVIVE_PHRASES: dict[str, list[str]] = {
    # Served as a tool (read_authoring_contract) to the athlete's own Claude: the one
    # document `/mcp` serves.
    "docs/mcp/authoring-contract.md": [
        "STRUCTURE_IN_PROSE",
        "structured field",
    ],
}

# The inverse of MUST_SURVIVE_PHRASES: wording that must never re-enter a served
# prompt. Both families read as harmless tightening and both cost quality.
#
# 1. Thinking suppression. How much a model reasons is its own effort setting. A
#    prompt that says "reply directly" or "don't think about this" degrades the turns
#    that need reasoning without reliably shortening the visible answer.
# 2. Self-verification. The gates (the fail-closed puts, plan_audit) are the
#    verification. A generic "double-check your work" instruction compounds with the
#    model's own checking into re-reads that buy nothing.
#
# Scoped to the text we serve as instructions.
BANNED_PROMPT_PHRASES: dict[str, str] = {
    "don't think": "thinking depth is the effort knob's job, not the prompt's",
    "do not think": "thinking depth is the effort knob's job, not the prompt's",
    "without thinking": "thinking depth is the effort knob's job, not the prompt's",
    "reply directly by default": "latency is bought with effort, not by suppressing reasoning",
    "reserve extended thinking": "latency is bought with effort, not by suppressing reasoning",
    "double-check": "the named gates are the verification; extra passes buy nothing",
    # 3. The gap-1 conflation, in the exact words that carry it. Readiness is
    #    ASSESSED from measurement; load is what gets PROJECTED. The phrase welds
    #    the two together, which is how a rising CTL came to answer "on course?".
    #    Deliberately narrow: "projected capability" and "projected load" are fine.
    "projected readiness": "readiness is assessed from measurement, not projected from load",
    "double check": "the named gates are the verification; extra passes buy nothing",
    "verify your work": "the named gates are the verification; extra passes buy nothing",
    "verify your own work": "the named gates are the verification; extra passes buy nothing",
}


def check_prompt_phrases() -> CheckResult:
    """The served text keeps every phrase in `MUST_SURVIVE_PHRASES`.

    Today that is `docs/mcp/authoring-contract.md` (served by `read_authoring_contract`), which must
    contain `STRUCTURE_IN_PROSE` and `structured field`; a listed file that is missing fails too. The
    plugin's skill and Project block carry no pin since plugin 3.0.0: traen ships no safety text
    (the owner's D119 and D120).
    Matching is whitespace-normalised on both sides (`_flat`),
    so a re-wrap passes. Why: the contract carries the rules plan writes are held to, and a rewrite that
    drops one fails silently.
    Fix: restore the phrase; if the rule itself changed, update `MUST_SURVIVE_PHRASES` with it.
    """
    # Whitespace-normalised on both sides: the contract is hand-wrapped prose, so a
    # guarded phrase can straddle a line break, and a re-wrap that changed no meaning
    # must not fail the build (its tempting repair is to weaken the guard). What must
    # survive is the sentence, not its line breaks.
    missing: list[str] = []
    for rel, phrases in MUST_SURVIVE_PHRASES.items():
        path = _paths.ROOT / rel
        if not path.exists():
            missing.append(f"{rel}: FILE MISSING")
            continue
        text = _flat(path.read_text(encoding="utf-8"))
        for phrase in phrases:
            if _flat(phrase) not in text:
                missing.append(f"{rel}: lost required phrase {phrase!r}")
    if missing:
        return CheckResult(
            "prompt-phrases",
            False,
            "Required phrases missing from the served text:\n" + "\n".join(f"  - {m}" for m in missing),
        )
    return CheckResult("prompt-phrases", True, "All required phrases present in the served text.")


def check_banned_prompt_phrases(
    contract: Path | None = None, definitions: list[tuple[str, Callable]] | None = None,
    skills: Path | None = None,
) -> CheckResult:
    """No served text suppresses reasoning or asks for a self-verification pass.

    Reads what traen serves the athlete's Claude, the texts `prompt-tool-refs` reads (`_served_files`:
    the authoring contract and every file of the plugin's skills, the Project block included; and
    `_served_definitions`: each published or optional tool's description and parameter descriptions),
    lower-cased with whitespace runs collapsed (`_flat`, so a phrase wrapped across a line break still
    counts), for any phrase in `BANNED_PROMPT_PHRASES` ("don't think", "double-check", "verify your
    work", "projected readiness", …); a missing contract fails too. The inverse of
    `check_prompt_phrases`. Why: reasoning depth is the model's effort setting, not prose, and the
    write gates are the verification; each entry carries its own reason. Fix: remove the wording.
    `contract`, `definitions` and `skills` are for the check's own test.
    """
    texts: list[tuple[str, str]] = []
    offenders: list[str] = []
    for path, label in _served_files(contract, skills):
        if path.exists():
            texts.append((label, path.read_text(encoding="utf-8")))
        else:
            offenders.append(f"{label}: FILE MISSING")
    texts += [(f"{tool}'s {where}", served) for tool, where, served in _served_definitions(definitions)]
    for label, text in texts:
        lowered = _flat(text).lower()
        offenders += [
            f"{label}: banned prompt phrase {phrase!r} — {why}"
            for phrase, why in BANNED_PROMPT_PHRASES.items() if phrase in lowered
        ]
    if offenders:
        return CheckResult(
            "prompt-antipatterns",
            False,
            "Prompt anti-patterns found:\n" + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult("prompt-antipatterns", True, "No thinking-suppression or self-verification wording.")


def _served_files(contract: Path | None = None, skills: Path | None = None) -> list[tuple[Path, str]]:
    """The files traen serves the athlete's Claude, each with its label: the authoring contract and every
    file of the plugin's skills (`SKILLS_DIR`: each `SKILL.md` and the files beside it)."""
    path = contract if contract is not None else _paths.ROOT / AUTHORING_CONTRACT
    files = [(path, _rel(path) if path.is_relative_to(_paths.ROOT) else path.name)]
    skills_dir = skills if skills is not None else _paths.ROOT / SKILLS_DIR
    files += [
        (file, _rel(file) if file.is_relative_to(_paths.ROOT) else file.relative_to(skills_dir).as_posix())
        for file in sorted(skills_dir.rglob("*")) if file.is_file()
    ]
    return files


def _served_definitions(definitions: list[tuple[str, Callable]] | None = None) -> list[tuple[str, str, str]]:
    """``(tool, where, text)`` for each published or optional tool's description and each parameter's
    description: an optional tool's text is served the day it is published, alone."""
    from traen.app import tools as app_tools
    from traen.app.mcp.budget import parameter_descriptions
    from traen.app.mcp.toolspec import description_for, schema_for

    if definitions is None:
        definitions = [*app_tools.iter_tools(), *app_tools.iter_optional_tools()]
    return [
        (tool, where, served)
        for tool, fn in definitions
        for where, served in [
            ("description", description_for(fn)),
            *((f"parameter {name}", described) for name, described in parameter_descriptions(schema_for(fn))),
        ]
    ]


#: The names of every tool the registry and the agent registry knew that ``/mcp`` does not
#: publish, frozen when the in-app agents were deleted (2026-10-29, read off the registry
#: and ``traen.agents.registry`` at 7add7cbe): the dropped adapters, and the merged-away
#: names only the agent registry still declared (``plan_compare``, ``session_recovery``);
#: since then, each optional tool removed with its code (WP30: ``checkin_load_history``, ``capability_state``).
#: Their code is gone, so they can no longer be read off it — but served text that names
#: one still sends the athlete's Claude to a tool that is not there.
RETIRED_TOOL_NAMES: frozenset[str] = frozenset({
    "add_routine_directive", "ask_athlete", "capability_assessment_history",
    "capability_gap", "capability_profile", "capability_state", "checkin_load_history", "claims_worklist",
    "coach_log",
    "coaching_record", "confirm_claim", "confirm_coaching_belief", "contradict_claim",
    "create_question", "decide_retest", "decline_test_result", "delete_session",
    "dispose_beliefs", "dispose_obligations", "dose_and_change_history", "edit_wiki_page",
    "end_question", "end_standing_commitment", "evidence_plan", "health_screen_history",
    "illness_history", "learning_digest", "list_decisions", "list_questions",
    "list_routine_directives", "load_watch", "mark_decision_applied", "message_history",
    "open_decision", "open_question", "plan_compare", "plan_macro", "plan_validate",
    "plan_week_full", "plan_weeks", "put_session", "put_week", "put_wiki_page",
    "question_register", "race_cycle", "race_debrief", "race_demands", "read_procedure",
    "read_skill", "record_capability_assessment", "record_claim", "record_coaching_belief",
    "record_criterion_reading", "record_health_screen", "record_illness_episode",
    "record_injury", "record_load_watch_verdict", "record_race_debrief", "record_race_plan",
    "record_race_result", "record_race_week_check", "record_rule_outcome",
    "record_session_assessment", "rehab_load_history", "remove_routine_directive",
    "reschedule_question", "resolve_decision", "retire_claim", "retire_coaching_belief",
    "send_athlete_message", "session_assessments", "session_brief", "session_recovery",
    "set_commitment_skip", "set_macro", "set_standing_commitment", "signal_routine",
    "standing_commitments", "update_coverage_queue", "wiki_coverage", "wiki_lint",
    "wiki_list", "wiki_read", "wiki_read_all", "withdraw_decision",
})


def _known_tool_names() -> set[str]:
    """Every tool name traen knows: the published and optional lists, read off the code,
    and the retired names (``RETIRED_TOOL_NAMES``)."""
    from traen.app import tools as app_tools

    names = {name for name, _ in app_tools.iter_tools()} | {name for name, _ in app_tools.iter_optional_tools()}
    return names | RETIRED_TOOL_NAMES


def _named_tools(text: str, known: set[str]) -> set[str]:
    """The known tool names ``text`` names as whole words (``put_week``, not ``put_weeks`` or
    ``tools.put_week``)."""
    return {name for name in known if re.search(rf"(?<![\w.]){re.escape(name)}(?!\w)", text)}


def check_prompt_tool_references(
    contract: Path | None = None, definitions: list[tuple[str, Callable]] | None = None,
    skills: Path | None = None,
) -> CheckResult:
    """Every tool the text traen serves names is one `/mcp` publishes.

    The served text is the authoring contract (`docs/mcp/authoring-contract.md`), every file of the
    plugin's skills (`SKILLS_DIR`: each `SKILL.md` and the files beside it, the Project block
    included; `_served_files`), and each published or optional tool's description and parameter
    descriptions (`_served_definitions`). The
    build fails when the contract or a skill file names a call in backticks (`` `name(` ``) that is
    not a published tool, or when any of these texts names by its bare name (a whole word) a known
    tool `/mcp` does not publish: an optional one, or one in `RETIRED_TOOL_NAMES`. Known names are
    `_known_tool_names`: the published and optional lists, read off the code, plus the retired list.
    An optional tool's text is held to the published set too, so it can be published alone. Why: a
    name that is not published sends the athlete's Claude to a tool that is not there. Fix: name the
    published tool that does the job, or drop the reference. `contract`, `definitions` and `skills`
    are for the check's own test.
    """
    from traen.app import tools as app_tools

    published = {name for name, _ in app_tools.iter_tools()}
    known = _known_tool_names()
    offenders: list[str] = []
    for file, label in _served_files(contract, skills):
        text = file.read_text(encoding="utf-8")
        called = set(re.findall(r"`([a-z_][a-z0-9_]{2,})\(", text)) - published
        offenders += [f"{label} calls {name!r}, which /mcp does not publish" for name in sorted(called)]
        offenders += [
            f"{label} names {name!r}, which /mcp does not publish"
            for name in sorted(_named_tools(text, known) - published - called)
        ]
    for tool, where, served in _served_definitions(definitions):
        offenders += [
            f"{tool}'s {where} names {name!r}, which /mcp does not publish"
            for name in sorted(_named_tools(served, known) - published - {tool})
        ]
    if offenders:
        return CheckResult(
            "prompt-tool-refs",
            False,
            "The text traen serves names a tool /mcp does not publish:\n" + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "prompt-tool-refs", True,
        "Every tool the served contract, the plugin's skill files and the tool definitions name is published.",
    )


def check_strength_duration_doctrine() -> CheckResult:
    """The served strength doctrine must teach the arithmetic the gate actually runs.

    `docs/mcp/authoring-contract.md` tells an authoring agent how a strength session's minutes are costed —
    the default work seconds, the per-set set-up, the default rest, the between-exercise transition, both
    edges of the tolerance band, and all three verdicts (including the one that is a warning rather than a
    refusal, which an agent must know is NOT a reason to cut prescribed work) — and carries a WORKED EXAMPLE
    ("N exercises at M sets with R min rest is **T minutes**").
    It must name the three `STRENGTH_DURATION_*` verdict codes, state each constant from
    `traen/plan/prescriptions/strength.py` and `traen/plan/validation.py` by value, and its worked example
    must recompute exactly through `estimate_strength_duration`. Markdown cannot import Python, so these
    copies drift, and an agent following a stale one authors a session the gate refuses.
    Fix: bring the contract's numbers and worked example to the live constants.
    """
    from traen.plan.prescriptions.strength import (
        STRENGTH_DEFAULT_REST_SECONDS,
        STRENGTH_REP_SET_WORK_SECONDS,
        STRENGTH_SET_SETUP_SECONDS,
        STRENGTH_TRANSITION_SECONDS,
        estimate_strength_duration,
    )
    from traen.plan.validation import (
        STRENGTH_DURATION_OVER_TOLERANCE_MINUTES,
        STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES,
    )

    words = {name: value for value, name in enumerate((
        "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
        "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
        "nineteen", "twenty",
    ))}

    def _count(token: str) -> int | None:
        """A digit string or a spelled-out count to twenty; None for anything else (reported, not raised)."""
        if token.lower() in words:
            return words[token.lower()]
        return int(token) if token.isdigit() else None

    example = re.compile(
        r"(\w+) exercises at (\w+) sets with (\d+) min rest is \*\*(\d+) minutes\*\*"
    )
    # Every value an agent is told to compute with, and where it is canonical.
    required = {
        f"{STRENGTH_REP_SET_WORK_SECONDS:.0f} s": "the default work seconds for an undeclared dose",
        f"{STRENGTH_SET_SETUP_SECONDS:.0f} s": "the per-set set-up allowance",
        f"{STRENGTH_DEFAULT_REST_SECONDS:.0f} s": "the default rest for an undeclared gap",
        f"{STRENGTH_TRANSITION_SECONDS / 60:.0f} min": "the between-exercise transition",
        f"{STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES:.0f} min short": "the under-side tolerance",
        f"{STRENGTH_DURATION_OVER_TOLERANCE_MINUTES:.0f} min over": "the over-side tolerance",
    }
    served = ("docs/mcp/authoring-contract.md",)

    problems: list[str] = []
    for rel in served:
        text = (_paths.ROOT / rel).read_text(encoding="utf-8")
        missing_codes = [
            code
            for code in (
                "STRENGTH_DURATION_UNDERESTIMATED",
                "STRENGTH_DURATION_OPTIMISTIC",
                "STRENGTH_DURATION_OVERESTIMATED",
            )
            if code not in text
        ]
        if missing_codes:
            problems.append(f"{rel}: no longer names {', '.join(missing_codes)}")
            continue
        for literal, why in required.items():
            if literal not in text:
                problems.append(f"{rel}: does not state {literal!r} — {why}")
        found = example.search(text)
        if found is None:
            problems.append(
                f"{rel}: lost its worked example "
                '("N exercises at M sets with R min rest is **T minutes**")'
            )
            continue
        counts = [_count(g) for g in found.groups()]
        if None in counts:
            problems.append(
                f"{rel}: its worked example {found.group(0)!r} holds a count the check cannot read "
                "(write it in digits or as a word up to twenty)"
            )
            continue
        exercises, sets, rest_min, claimed = counts
        actual = estimate_strength_duration({
            "blocks": [{
                "block_type": "main", "title": "Main",
                "format": {"kind": "straight_sets"},
                "items": [{
                    "type": "exercise", "title": f"Lift {i}", "priority": "must_do",
                    "dose": {"mode": "reps", "sets": sets, "side": "bilateral",
                             "rest_after_item_seconds": rest_min * 60},
                } for i in range(exercises)],
            }],
        }).minutes
        if round(actual) != claimed:
            problems.append(
                f"{rel}: its worked example says {exercises} exercises x {sets} sets at "
                f"{rest_min} min rest is {claimed} minutes; the estimator computes "
                f"{actual:.0f}"
            )

    if problems:
        return CheckResult(
            "strength-duration-doctrine",
            False,
            "The served strength-duration doctrine has drifted from the code that "
            "enforces it (an agent following it would author a session the gate "
            "refuses):\n" + "\n".join(f"  - {p}" for p in problems),
        )
    return CheckResult(
        "strength-duration-doctrine",
        True,
        "The served contract teaches the live strength cost model, and its worked examples "
        f"recompute exactly (band: {STRENGTH_DURATION_UNDER_TOLERANCE_MINUTES:.0f} min short "
        f"to {STRENGTH_DURATION_OVER_TOLERANCE_MINUTES:.0f} min over).",
    )


AUTHORING_CONTRACT = "docs/mcp/authoring-contract.md"
# The section whose example is the session ENVELOPE every prescription is wrapped in.
CONTRACT_ENVELOPE_SECTION = "## Session envelope (every sport)"
# Every section of the contract that serves a COMPLETE prescription example, and the
# sport it is authored for. Registered by heading rather than sniffed from the YAML's
# shape, because shape-sniffing is the same guess the guard exists to stop trusting:
# a new example must be declared here (the guard fails until it is), and a renamed
# section must be re-declared rather than silently dropping out of coverage.
CONTRACT_PRESCRIPTION_SECTIONS = {
    "## Run / bike / swim prescriptions": "run",
    "## Strength — a different shape": "strength",
}
# The sections whose yaml fence is deliberately NOT a single YAML document: a
# frontmatter example (markdown behind YAML FRONTMATTER opens with `---` and closes
# the frontmatter with a second `---` before the body — by YAML's own rules a document
# STREAM, which single-document parsing stops at). None is served since the MCP pivot
# took the wiki pages' section out of the contract (WP3b); the registration stays the
# only way one could be.
#
# The exception is drawn by REGISTRATION, never by catching the error: a fence here
# is still parsed under the same strict loader, just as a stream — so a duplicate key
# or a syntax error inside the frontmatter still fails the build — and every OTHER
# fence must be one document. A frontmatter example, or a rename of a registered
# heading, fails until it is declared here rather than being served unchecked.
CONTRACT_FRONTMATTER_SECTIONS: frozenset[str] = frozenset()


#: The contract's part on the plan store, one `### <kind>` heading and one example per kind.
CONTRACT_ITEMS_SECTION = "## Plan items"
#: The day its examples are judged on (an ISO date): they carry fixed dates, and the write's
#: frozen-past guard needs a today that does not move.
CONTRACT_ITEMS_DAY = "2027-03-01"
#: A placeholder id in those examples says its kind: `i_examplephase`, `i_examplefact2`.
_PLACEHOLDER_ID = re.compile(r"i_example([a-z]+?)\d*")


def _markdown_yaml_fences(text: str) -> list[tuple[str, int, str]]:
    """Every ```yaml fence in a markdown document: (owning heading, 1-based first
    body line, body).

    Fence bodies are skipped wholesale rather than scanned, so a YAML comment at
    column 0 (the macro example is full of them) is never mistaken for a heading.
    """
    fences: list[tuple[str, int, str]] = []
    heading = ""
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            info = line[3:].strip()
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            if info == "yaml":
                fences.append((heading, i + 2, "\n".join(lines[i + 1 : j])))
            i = j
        elif line.startswith("#"):
            heading = line.strip()
        i += 1
    return fences


def _contract_fence_parse_problems(
    fences: list[tuple[str, int, str]], frontmatter_sections: frozenset[str]
) -> list[str]:
    """Every served yaml fence must PARSE, under the plan's own strict loader.

    Validating only the fences that happen to be complete prescriptions left the
    rest served unchecked, and two of them were broken: the macro's `goal_races`
    item opened as a FLOW mapping and continued with BLOCK keys (`yaml.safe_load`:
    "expected <block end>"), and the intensity-targets example repeated `intensity`
    three times to show three modes — which #224/#230 now refuses outright at the
    plan YAML boundary. An agent pasting either got a parse error, not a plan.

    `PlanYamlLoader` rather than `yaml.safe_load`, because that is the loader a real
    put runs: a duplicate mapping key is a defect here for the same reason it is a
    refusal there. `frontmatter_sections` names the one section whose fence is a
    document STREAM; it is parsed with the same loader over `load_all`, so the
    exception is to the document COUNT and to nothing else. It is a PARAMETER rather
    than a read of the module constant so a test can exercise the rule that draws the
    exception, not only the document it is drawn on.
    """
    import yaml

    from traen.plan.file_io import PlanLoadError, PlanYamlLoader, yaml_load_text

    problems: list[str] = []
    for heading, line, body in fences:
        where = f"{heading!r} (line {line})"
        if heading in frontmatter_sections:
            try:
                documents = list(yaml.load_all(body, Loader=PlanYamlLoader))
            except yaml.YAMLError as exc:
                problems.append(f"{where}: the frontmatter example does not parse: {exc}")
                continue
            # Registered as frontmatter, so it has to BE frontmatter: a mapping,
            # then the page body behind a second `---`. Otherwise the registration
            # is silencing an ordinary fence.
            if len(documents) < 2 or not isinstance(documents[0], dict):
                problems.append(
                    f"{where}: registered in CONTRACT_FRONTMATTER_SECTIONS but is not a "
                    "frontmatter example (a mapping, then the page body behind a second "
                    "`---`) — un-register it so it is parsed as a single document"
                )
            continue
        try:
            yaml_load_text(body, source=f"{AUTHORING_CONTRACT} line {line}")
        except PlanLoadError as exc:
            problems.append(f"{where}: is not parseable YAML — {exc}")

    served_headings = {heading for heading, _line, _body in fences}
    for heading in sorted(frontmatter_sections - served_headings):
        problems.append(
            f"{heading!r} is registered in CONTRACT_FRONTMATTER_SECTIONS but serves no "
            "yaml example — a renamed section must be re-declared, not silently exempted"
        )
    return problems


def authoring_contract_example_problems(
    text: str, *, frontmatter_sections: frozenset[str] | None = None
) -> list[str]:
    """Everything wrong with the examples in a served authoring contract.

    Split from its check so the guard can be exercised against a mutated copy of
    the real served document — the only way to prove it catches the drift it
    claims to (see tests/traen/harness/test_harness_closure_guards.py). For the same
    reason `frontmatter_sections` overrides `CONTRACT_FRONTMATTER_SECTIONS`: the
    registration IS the frontmatter exception, so a test has to be able to move it.
    """
    import datetime as dt

    from traen.plan.file_io import PlanLoadError, yaml_load_text
    from traen.plan.schema import PlannedSession, WeekFile
    from traen.plan.validation import check_structure_in_prose, submission_blockers

    if frontmatter_sections is None:
        frontmatter_sections = frozenset(CONTRACT_FRONTMATTER_SECTIONS)
    fences = _markdown_yaml_fences(text)
    # The floor under everything below: an example that does not PARSE teaches
    # nothing, whatever it would have validated as. Every fence, not only the
    # complete prescriptions — which is why the two defects this catches survived
    # the first version of the guard.
    problems: list[str] = _contract_fence_parse_problems(fences, frontmatter_sections)

    # A COMPLETE prescription example is a fence whose document root is the
    # `prescription` key; every other fence in the contract is a fragment (a
    # `fuelling` block, a `targets` block) or a different document (the week, the
    # macro, a wiki page) and is not this guard's business.
    def _is_prescription(body: str) -> bool:
        for line in body.splitlines():
            if line.strip():
                return line.rstrip() == "prescription:"
        return False

    envelopes = [f for f in fences if f[0] == CONTRACT_ENVELOPE_SECTION]
    if len(envelopes) != 1:
        problems.append(
            f"{CONTRACT_ENVELOPE_SECTION!r} serves {len(envelopes)} yaml examples, "
            "expected exactly 1 — the session envelope every prescription is written "
            "into. Re-point CONTRACT_ENVELOPE_SECTION at its new heading."
        )
        return problems
    try:
        envelope = yaml_load_text(envelopes[0][2], source=f"{AUTHORING_CONTRACT} envelope")
    except PlanLoadError as exc:
        problems.append(f"the served session envelope is not parseable YAML: {exc}")
        return problems
    if not isinstance(envelope, dict):
        problems.append("the served session envelope is not a YAML mapping")
        return problems

    unclaimed = [
        (heading, line)
        for heading, line, body in fences
        if _is_prescription(body) and heading not in CONTRACT_PRESCRIPTION_SECTIONS
    ]
    for heading, line in unclaimed:
        problems.append(
            f"line {line}: a complete prescription example under {heading!r} that no "
            "guard validates — add the section to CONTRACT_PRESCRIPTION_SECTIONS with "
            "the sport it is authored for"
        )

    for heading, sport in CONTRACT_PRESCRIPTION_SECTIONS.items():
        found = [f for f in fences if f[0] == heading and _is_prescription(f[2])]
        if len(found) != 1:
            problems.append(
                f"{heading!r} serves {len(found)} complete prescription examples, "
                "expected exactly 1 (a renamed section is a section that dropped out "
                "of coverage)"
            )
            continue
        _, line, body = found[0]
        where = f"{heading!r} (line {line})"
        try:
            document = yaml_load_text(body, source=f"{AUTHORING_CONTRACT} {sport} example")
        except PlanLoadError as exc:
            problems.append(f"{where}: is not parseable YAML: {exc}")
            continue
        # The example is authored to be pasted into the served envelope, so that is
        # exactly how it is validated — through the union dispatch a real put uses.
        # `title` is overridden only so the dispatcher's error names the example that
        # failed rather than the envelope's own (run-flavoured) title.
        payload = {
            **envelope,
            "sport": sport,
            "title": f"the served {sport} example",
            "prescription": document["prescription"],
        }
        try:
            session = PlannedSession.model_validate(payload)
        except Exception as exc:  # ValidationError, or the dispatcher's ValueError
            problems.append(f"{where}: does not validate as a {sport} session — {_exception_text(exc)}")
            continue
        # Validating is not enough: an example the fail-closed put gates then REFUSE
        # is the same broken starting point by a later route. `submission_blockers`
        # is the put verbs' OWN enumerator over those guards (#221/#222), so a
        # fourth guard added there is covered here without this list being touched.
        for blocker in submission_blockers([session], where=f"{AUTHORING_CONTRACT} {sport} example"):
            problems.append(f"{where}: the put gates refuse it — {blocker.code}: {blocker.message}")
        # The write then refuses STRUCTURE_IN_PROSE's errors on what it writes
        # (`traen/coach/write/validate.py`): the one rule the contract exists to teach. The check is pure
        # (no database, no clock), so the example runs it as the only session of its own week.
        try:
            year, week_no, _ = dt.date.fromisoformat(str(session.day)).isocalendar()
            week = WeekFile(iso_week=f"{year}-W{week_no:02d}", sessions=[session])
        except Exception as exc:  # the envelope's `day` is not an ISO date, or not a writable week
            problems.append(f"{where}: cannot be placed in a week to run the write's checks — {_exception_text(exc)}")
            continue
        for violation in check_structure_in_prose([week]):
            if violation.severity == "error":
                problems.append(f"{where}: the write refuses it — {violation.code}: {violation.message}")
    return problems + _plan_item_example_problems(text, fences)


def _plan_item_example_problems(text: str, fences: list[tuple[str, int, str]]) -> list[str]:
    """Everything the item write would refuse or warn of in the "Plan items" examples, without a
    database: the write's own checks, in its order (`traen.coach.items.write.put_items`), on
    `CONTRACT_ITEMS_DAY`. An id is a placeholder that says its kind (`_PLACEHOLDER_ID`), which
    stands in for the two checks that read the store (an id names something, an episode a fact)."""
    import datetime as dt
    from typing import get_args

    import yaml
    from pydantic import ValidationError

    from traen.coach.items import checks, frozen
    from traen.schemas.plan_items import GateFormat, ItemKind, canonical, load_item_yaml, parse_item

    if f"\n{CONTRACT_ITEMS_SECTION}\n" not in text:
        return [f"the contract has no {CONTRACT_ITEMS_SECTION!r} part"]
    part = text.split(f"\n{CONTRACT_ITEMS_SECTION}\n", 1)[1]
    problems: list[str] = []
    if _flat(GateFormat.__doc__.split("\n\n")[0]) not in _flat(part):
        problems.append(f"{CONTRACT_ITEMS_SECTION}: lost GateFormat's gate-or-rule sentence")
    today = dt.date.fromisoformat(CONTRACT_ITEMS_DAY)
    kinds = get_args(ItemKind)
    for kind in kinds:
        found = [fence for fence in fences if fence[0] == f"### {kind}"]
        if len(found) != 1:
            problems.append(f"### {kind} serves {len(found)} yaml examples, expected exactly 1 for the kind {kind}")
            continue
        _, line, body = found[0]
        where = f"'### {kind}' (line {line})"
        try:
            raw = load_item_yaml(body)
        except yaml.YAMLError as exc:
            problems.append(f"{where}: FORMAT: not parseable YAML ({type(exc).__name__})")
            continue
        if not isinstance(raw, dict) or raw.get("kind") != kind or "id" in raw:
            problems.append(f"{where}: FORMAT: a create of a {kind}, a mapping with no id, is expected")
            continue
        fault = checks.raw_faults(raw)
        if fault is None:
            try:
                item = parse_item(raw)
            except ValidationError as exc:
                problems.append(f"{where}: FORMAT: {_exception_text(exc)}")
                continue
            fault = checks.required_texts(item) or checks.phase_bounds(item) or checks.closing_order(item)
        if fault is None:
            content = canonical(item)
            refs, _sessions = checks.ref_ids(item, checks.REF_FIELDS)
            named = {ref: match.group(1) if (match := _PLACEHOLDER_ID.fullmatch(ref)) else None for ref in refs}
            unknown = [ref for ref, of in named.items() if of not in kinds]
            if unknown:
                fault = checks.Fault(code="UNKNOWN_ID", message=f"{', '.join(unknown)} says no kind")
            elif kind == "episode" and named.get(item.rests_on) != "fact":
                fault = checks.Fault(code="EPISODE_NO_FACT", message=f"{item.rests_on} is no fact's placeholder")
            elif message := frozen.refusal(None, content, kind=kind, today=today):
                fault = checks.Fault(code="FROZEN_PAST", message=message)
            elif message := frozen.after_the_fact_refusal(content, kind=kind, today=today):
                fault = checks.Fault(code="FORMAT", message=message)
        if fault is not None:
            problems.append(f"{where}: the write refuses it: {fault.code}: {fault.message}")
            continue
        problems += [f"{where}: the write warns: {w.code}: {w.message}" for w in checks.interval_patterns(item)]
    return problems


def check_authoring_contract_examples() -> CheckResult:
    """The examples the authoring contract SERVES must parse, and be writable.

    Reads `docs/mcp/authoring-contract.md` itself. Every `yaml` fence parses through the plan's strict loader
    (a duplicate key fails); a section in `CONTRACT_FRONTMATTER_SECTIONS` (none today) parses as a stream.
    In the part "Plan items" (`CONTRACT_ITEMS_SECTION`) each of the eleven kinds serves exactly one example,
    which runs through the item write's checks (`_plan_item_example_problems`), and GateFormat's gate-or-rule
    sentence stands word for word.
    `CONTRACT_ENVELOPE_SECTION` serves exactly one example, and each `CONTRACT_PRESCRIPTION_SECTIONS` heading
    exactly one complete prescription, which is pasted into the envelope, validated as a `PlannedSession` of
    its sport, run through `submission_blockers` (the put gates) and then, as the only session of its week,
    through `check_structure_in_prose`, failing on every error a write refuses (`STRUCTURE_IN_PROSE`); a
    complete prescription under any other heading fails.
    Why: `read_authoring_contract` hands the document to the athlete's Claude, so a stale example is a
    refused write on the path the system told it to take.
    Fix: correct the example, or register a new or renamed section in those constants.
    Incident: #225 — the strength example lacked `StrengthBlockItem.priority` until a put bounced.
    """
    served = (_paths.ROOT / AUTHORING_CONTRACT).read_text(encoding="utf-8")
    problems = authoring_contract_example_problems(served)
    if problems:
        return CheckResult(
            "authoring-contract-examples",
            False,
            "The served authoring contract teaches examples the write path rejects "
            "(an agent following them authors a put that bounces):\n"
            + "\n".join(f"  - {p}" for p in problems),
        )
    fences = len(_markdown_yaml_fences(served))
    return CheckResult(
        "authoring-contract-examples",
        True,
        f"All {fences} yaml examples in {AUTHORING_CONTRACT} parse through the plan's "
        f"strict loader, and its {len(CONTRACT_PRESCRIPTION_SECTIONS)} complete "
        "prescription examples validate against their real sport models, pass the "
        "fail-closed put gates and meet every error check a write runs; the plan items' "
        "eleven examples pass the item write's checks.",
    )


#: Keyword arguments through which a tool write records who made it.
WRITE_AUTHOR_KEYWORDS = frozenset({
    "author", "origin", "by", "created_by", "assessed_by", "updated_by", "source", "loaded_by",
})


def check_write_authors() -> CheckResult:
    """Every tool write names its real author through `traen.app.surface.write_author()`.

    Scans `traen/app/tools/*.py` and fails on a string literal passed as an authorship keyword
    (`WRITE_AUTHOR_KEYWORDS`: `author`, `by`, `source`, …), a literal fallback inside one
    (`by=caller or "mcp"`, a conditional expression), or `current_tool_caller() or "<literal>"`.
    `write_author()` (and `write_channel()`, the `source` of a record of the athlete's words) returns
    the calling surface, `mcp`, and refuses a call with no surface. The dashboard's REST routes pass
    `source="dashboard"` themselves; they are not tools and are not scanned. Why: a spelled-out
    author stamps a write with a writer that did not make it. Fix: pass `write_author()` or
    `write_channel()`.
    """
    offenders: list[str] = []
    for path in sorted((_paths.ROOT / "traen" / "app" / "tools").glob("*.py")):
        rel = path.relative_to(_paths.ROOT).as_posix()
        tree = parsed(path)
        for node in walked(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if (kw.arg in WRITE_AUTHOR_KEYWORDS and isinstance(kw.value, ast.Constant)
                            and isinstance(kw.value.value, str)):
                        offenders.append(f"{rel}:{kw.value.lineno}: {kw.arg}={kw.value.value!r} — use write_author()")
                    elif (kw.arg in WRITE_AUTHOR_KEYWORDS and isinstance(kw.value, (ast.BoolOp, ast.IfExp))
                          and any(isinstance(n, ast.Constant) and isinstance(n.value, str)
                                  for n in ast.walk(kw.value))):
                        offenders.append(f"{rel}:{kw.value.lineno}: {kw.arg}=… or '<literal>' — use write_author()")
            elif (isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or)
                  and isinstance(node.values[0], ast.Call)
                  and getattr(node.values[0].func, "id", None) == "current_tool_caller"
                  and any(isinstance(v, ast.Constant) for v in node.values[1:])):
                offenders.append(f"{rel}:{node.lineno}: current_tool_caller() or <literal> — use write_author()")
    if offenders:
        return CheckResult(
            "write-authors", False,
            "A tool write must name its real author through traen.app.surface.write_author() / write_channel():\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult("write-authors", True, "every tool write takes its author from the calling surface.")


#: The MCP SDK's server registrations that publish something other than tools. /mcp
#: publishes the tool registry and nothing else (the owner's brief for the plugin,
#: 16 October 2026), so none of these may be registered anywhere in traen.
MCP_NON_TOOL_HANDLERS = frozenset({
    "list_prompts", "get_prompt", "list_resources", "read_resource", "list_resource_templates",
    "subscribe_resource", "unsubscribe_resource", "completion", "set_logging_level",
})
#: Where the MCP SDK's server may be imported: the plugin's server side.
MCP_SERVER_PACKAGE = "traen/app/mcp"
#: Where `/mcp`'s specs are built (`build_specs`), and where a tool write learns its author.
TOOLSPEC_MODULE = "traen/app/mcp/toolspec.py"
AUTHOR_MODULE = "traen/app/surface.py"
#: The plugin: its manifest, its one server, its two skills, and the marketplace that lists it.
PLUGIN_DIR = "plugins/traen"
MARKETPLACE = ".claude-plugin/marketplace.json"
#: Every file the plugin holds, relative to `PLUGIN_DIR`: the manifest, the server, the
#: `athlete-notes` skill with the Project block it hands the athlete (WP35), and the
#: `training-evidence` skill with one file per theme (WORKLOG D238). Nothing else ships; a theme's
#: file joins this list in the PR that adds it.
PLUGIN_FILES = (
    ".claude-plugin/plugin.json",
    ".mcp.json",
    "skills/athlete-notes/SKILL.md",
    "skills/athlete-notes/assets/project-instructions.md",
    "skills/training-evidence/SKILL.md",
    "skills/training-evidence/references/illness.md",
    "skills/training-evidence/references/intensity-zones.md",
    "skills/training-evidence/references/injury-durability.md",
    "skills/training-evidence/references/recovery-readiness.md",
)
#: Where the plugin's skills live: one folder per skill, named as the skill.
SKILLS_DIR = f"{PLUGIN_DIR}/skills"
#: A skill's description sits in every conversation the athlete's Claude holds (E-A12, E-A28).
SKILL_DESCRIPTION_CAP_CHARS = 300
#: A skill's body (after its frontmatter) loads whole whenever the skill matches (E-A26).
SKILL_BODY_CAP_CHARS = 7_500
#: A file beside SKILL.md loads whole when Claude opens it (E-A26): the published bound for a skill's
#: body, about 5,000 tokens (E-A25), holds for each such file too.
SKILL_FILE_CAP_CHARS = 20_000
#: The skill that carries graded evidence (WORKLOG D238): each theme is a file under its `references/`.
EVIDENCE_SKILL = "training-evidence"
#: The grades every evidence finding opens with, bold with a full stop (`**Moderate.**`), as the
#: skill's body defines them.
EVIDENCE_GRADES = ("Strong", "Moderate", "Weak", "Disputed", "Untested")
#: Wording an evidence file never uses (case ignored, whole words): a finding is stated, never
#: prescribed, and traen ships no health-and-safety instruction, red-flag list or referral (WORKLOG
#: D119, D238). Narrow on purpose: "illness requiring medical attention", "a consultation" and
#: "runners who stop training for 14 days" are findings and pass.
EVIDENCE_BANNED_PATTERNS = (
    r"\bconsult(?:s|ing)? (?:a|an|your|with)\b",
    r"\bsee (?:a|your) (?:doctor|physician|gp)\b",
    r"\bseek (?:medical|care|help)\b",
    r"\b(?:you|athletes?|the athlete) (?:should|must)\b",
    r"\b(?:should|must) not train\b",
    r"\bdo(?:n't| not) train\b",
    r"\bstop training (?:if|when|until)\b",
    r"\bred[- ]flags?\b",
)


def _mcp_offenders_in_source(base: Path) -> list[str]:
    """The source half of :func:`check_mcp_surface`: imports, registrations, mounts."""
    offenders: list[str] = []
    for top in ("traen", "scripts", "tests/traen"):
        for path in sorted((base / top).rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            if "mcp" not in text:
                continue
            rel = path.relative_to(base).as_posix()
            in_package = rel.startswith(f"{MCP_SERVER_PACKAGE}/")
            tree = parsed(path, text)
            for node in walked(tree):
                names: list[str] = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    # `from mcp import server` names the server as an imported member.
                    names = [node.module, *(f"{node.module}.{a.name}" for a in node.names)]
                if any(n == "fastmcp" or n.startswith("fastmcp.") for n in names):
                    offenders.append(f"{rel}:{node.lineno} imports fastmcp")
                elif not in_package and any(n == "mcp.server" or n.startswith("mcp.server.") for n in names):
                    offenders.append(f"{rel}:{node.lineno} imports the MCP SDK's server outside {MCP_SERVER_PACKAGE}/")
                if isinstance(node, ast.Attribute) and node.attr in MCP_NON_TOOL_HANDLERS and in_package:
                    offenders.append(f"{rel}:{node.lineno} registers {node.attr} — /mcp publishes tools only")
                if isinstance(node, ast.Call):
                    func = node.func
                    called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
                    if called == "Server" and any(kw.arg == "instructions" for kw in node.keywords):
                        offenders.append(f"{rel}:{node.lineno} gives the MCP server instructions — tools only")
                    if (called == "mount" and node.args and isinstance(node.args[0], ast.Constant)
                            and str(node.args[0].value).startswith("/mcp")):
                        offenders.append(f"{rel}:{node.lineno} mounts an app at {node.args[0].value}")
                    if called == "build_specs" and in_package:
                        caller = next((kw.value for kw in node.keywords if kw.arg == "caller"), None)
                        if not (isinstance(caller, ast.Name) and caller.id == "MCP_CALLER"):
                            offenders.append(f"{rel}:{node.lineno} builds /mcp's tools for a caller other than "
                                             "MCP_CALLER — every /mcp call names the mcp surface")
    pyproject = base / "pyproject.toml"
    if pyproject.is_file():
        import tomllib

        project = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {})
        declared = list(project.get("dependencies", []))
        for extra in project.get("optional-dependencies", {}).values():
            declared += list(extra)
        if any(re.match(r"\s*fastmcp\b", req, re.IGNORECASE) for req in declared):
            offenders.append("pyproject.toml declares fastmcp — /mcp is the MCP SDK's low-level server")
    # Both files are read by path, so a move must fail here, never skip the guard.
    toolspec = base / TOOLSPEC_MODULE
    if not toolspec.is_file():
        offenders.append(f"{TOOLSPEC_MODULE} is missing — teach this check where the specs are built")
    else:
        tree = parsed(toolspec)
        build = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build_specs"), None)
        if build is None:
            offenders.append(f"{TOOLSPEC_MODULE} has no build_specs — teach this check where the specs are built")
        else:
            kw = {a.arg: d for a, d in zip(build.args.kwonlyargs, build.args.kw_defaults)}
            if "caller" not in kw:
                offenders.append("build_specs takes no keyword-only caller: a tool call must name its surface")
            elif kw["caller"] is not None:
                offenders.append("build_specs gives caller a default: a tool call must name its surface")
    auth = base / AUTHOR_MODULE
    if not auth.is_file():
        offenders.append(f"{AUTHOR_MODULE} is missing — teach this check where a tool write learns its author")
    elif "DIRECT_CLIENT_AUTHOR" in auth.read_text(encoding="utf-8"):
        offenders.append(f"{AUTHOR_MODULE} defines a fallback author (DIRECT_CLIENT_AUTHOR) for a surfaceless call")
    return offenders


def _mcp_offenders_in_plugin(base: Path) -> list[str]:
    """The plugin half of :func:`check_mcp_surface`: the marketplace, the manifest, the
    one server against the origin the deploy smoke-tests, and the file list."""
    offenders: list[str] = []
    plugin = base / PLUGIN_DIR
    try:
        market = json.loads((base / MARKETPLACE).read_text(encoding="utf-8"))
        manifest = json.loads((plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        servers = json.loads((plugin / ".mcp.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"the plugin's files do not read as JSON ({exc})"]
    files = sorted(p.relative_to(plugin).as_posix() for p in plugin.rglob("*") if p.is_file())
    if files != sorted(PLUGIN_FILES):
        extra, missing = sorted(set(files) - set(PLUGIN_FILES)), sorted(set(PLUGIN_FILES) - set(files))
        offenders.append(f"{PLUGIN_DIR} holds {extra} beyond PLUGIN_FILES and lacks {missing}: the plugin is its "
                         "manifest, its one server and its skills' files, nothing else")
    entries = market.get("plugins") or []
    if [e.get("name") for e in entries] != ["traen"] or entries[0].get("source") != f"./{PLUGIN_DIR}":
        offenders.append(f"{MARKETPLACE} lists {entries!r}: it lists one plugin, traen, at ./{PLUGIN_DIR}")
    else:
        if entries[0].get("version") != manifest.get("version"):
            offenders.append(f"the marketplace says version {entries[0].get('version')!r} and plugin.json "
                             f"{manifest.get('version')!r} — Claude reads plugin.json's; bump both together")
        if "strict" in entries[0]:
            offenders.append(f"{MARKETPLACE} sets strict on traen's entry: leave it unset (E-A24)")
    if manifest.get("name") != "traen" or not manifest.get("version"):
        offenders.append("plugin.json names the plugin traen and carries a version (raise it on every change)")
    if "skills" in manifest:
        offenders.append("plugin.json has a skills key: the default skills/ scan finds the skill (E-A24)")
    mcp_servers = servers.get("mcpServers") or {}
    server = mcp_servers.get("traen") or {}
    if list(mcp_servers) != ["traen"] or server.get("type") != "http" or set(server) != {"type", "url"}:
        offenders.append(f".mcp.json declares {mcp_servers!r}: one http server, traen, with only its url")
    checks = base / ".github" / "workflows" / "checks.yml"
    smoke = re.search(r"--smoke-url (https://[^/\s]+)/health\b", checks.read_text(encoding="utf-8")) \
        if checks.is_file() else None
    if checks.is_file() and smoke is None:
        offenders.append("checks.yml's deploy passes no `--smoke-url https://<host>/health`: the plugin's url "
                         "is read from it")
    if smoke is not None and server.get("url") != f"{smoke.group(1)}/mcp":
        offenders.append(f".mcp.json points at {server.get('url')!r}, but the deploy serves {smoke.group(1)}: "
                         f"the plugin's url is {smoke.group(1)}/mcp")
    return offenders


def check_mcp_surface(root: Path | None = None) -> CheckResult:
    """`/mcp` is the traen plugin's server: the tool registry and nothing else.

    Fails when a prompt, resource, completion or log-level handler (`MCP_NON_TOOL_HANDLERS`) is
    registered in `traen/app/mcp/` or the server gets `instructions`; `tools/list` is not `iter_tools()`
    in order, each with toolspec's description and schema, a title and both behaviour hints; the SDK's
    server is imported outside `traen/app/mcp/`, `fastmcp` is imported or declared, or an app is mounted
    at `/mcp`; `build_specs` gives `caller` a default, `traen/app/surface.py` defines `DIRECT_CLIENT_AUTHOR`
    (either file missing fails too: `TOOLSPEC_MODULE`, `AUTHOR_MODULE`), or a `build_specs` call in the
    package passes other than `MCP_CALLER`; or `plugins/traen/` holds any file but exactly
    `PLUGIN_FILES` (the manifest, `.mcp.json`, the `athlete-notes` skill's `SKILL.md` and
    `assets/project-instructions.md`, and the `training-evidence` skill's `SKILL.md` and theme files),
    `plugin.json` has a `skills` key or the marketplace entry sets
    `strict` (the default `skills/` scan finds the skill, E-A24), the marketplace version differs, or
    the one `http` server is not `checks.yml`'s `--smoke-url` origin plus `/mcp` (a `checks.yml` whose
    deploy names no `https://<host>/health` smoke URL fails too, rather than skip that). Why: the owner's
    brief (2026-10-16), all the tools and nothing else, every call authored `mcp`; since WP35 the
    plugin also ships skills (`athlete-notes`; `training-evidence` since D238), whose shape and caps
    `plugin-skill` holds. Fix: keep the surface to
    that shape; a new plugin file is added to `PLUGIN_FILES` with its own decision. `root` is for tests."""
    base = root if root is not None else _paths.ROOT
    offenders = _mcp_offenders_in_source(base) + _mcp_offenders_in_plugin(base)
    if root is None:
        from traen.app import tools as app_tools
        from traen.app.mcp.server import published_tools
        from traen.app.mcp.toolspec import description_for, schema_for

        published = published_tools()
        registry = list(app_tools.iter_tools())
        if [t.name for t in published] != [name for name, _ in registry]:
            offenders.append("tools/list is not the tool registry, in its order")
        for tool, (name, fn) in zip(published, registry):
            if tool.description != description_for(fn) or tool.inputSchema != schema_for(fn):
                offenders.append(f"/mcp publishes {name} with another description or schema than toolspec renders")
            hints = tool.annotations
            if not tool.title or hints is None or hints.readOnlyHint is None or hints.destructiveHint is None:
                offenders.append(f"/mcp publishes {name} without a title and both behaviour hints")
    if offenders:
        return CheckResult(
            "mcp-surface", False,
            "/mcp must publish the tool registry and nothing else, name its surface on every call, and stay the "
            "one plugin's one server beside its skills:\n" + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "mcp-surface", True,
        "/mcp publishes the tool registry and nothing else, every call names the mcp surface, and the plugin is "
        "its manifest, its one server and its skills.",
    )


#: A skill's name as published (E-A25): lowercase letters and digits, single hyphens between them.
_SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
#: A path a skill's body names for a file beside its SKILL.md (relative to the skill's folder).
_SKILL_FILE_REF = re.compile(r"(?<![\w./-])((?:assets|references|scripts)/[\w./-]*[\w-])")


def _skill_problems(folder: Path) -> list[str]:
    """What breaks the rules of `check_plugin_skills` in one skill folder."""
    import yaml

    rel = folder.name
    problems: list[str] = []
    texts: dict[str, str] = {}
    files = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
    for name in files:
        # Bytes, not read_text: text mode would turn a CRLF into LF before it could be seen.
        raw = (folder / name).read_bytes()
        if b"\r" in raw:
            problems.append(f"{rel}/{name} holds a CR: the skill's files are LF")
        try:
            texts[name] = raw.decode("utf-8")
        except UnicodeDecodeError:
            problems.append(f"{rel}/{name} is not UTF-8")
    if "SKILL.md" not in files:
        return [*problems, f"{rel} has no SKILL.md: a skill is a folder holding SKILL.md"]
    if "SKILL.md" not in texts:
        return problems
    lines = texts["SKILL.md"].replace("\r\n", "\n").split("\n")
    close = next((i for i, line in enumerate(lines[1:], 1) if line == "---"), None) if lines[0] == "---" else None
    if close is None:
        return [*problems, f"{rel}/SKILL.md does not open with a frontmatter between two '---' lines"]
    try:
        front = yaml.safe_load("\n".join(lines[1:close]))
    except yaml.YAMLError as exc:
        return [*problems, f"{rel}/SKILL.md's frontmatter is not YAML ({type(exc).__name__})"]
    if not isinstance(front, dict) or set(front) != {"name", "description"}:
        keys = sorted(map(str, front)) if isinstance(front, dict) else front
        problems.append(f"{rel}/SKILL.md's frontmatter holds {keys}: exactly name and description")
    front = front if isinstance(front, dict) else {}
    name, description = front.get("name"), front.get("description")
    if name is not None:
        name = str(name)
        if name != folder.name:
            problems.append(f"{rel}/SKILL.md's name {name!r} is not its folder's, {folder.name!r}")
        if (not 1 <= len(name) <= 64 or not _SKILL_NAME.fullmatch(name)
                or "anthropic" in name or "claude" in name):
            problems.append(f"{rel}/SKILL.md's name {name!r} breaks the skill name rule: 1 to 64 lowercase "
                            "letters, digits and single inner hyphens, without 'anthropic' or 'claude'")
    if description is not None:
        description = str(description)
        if not 1 <= len(description) <= SKILL_DESCRIPTION_CAP_CHARS:
            problems.append(f"{rel}/SKILL.md's description is {len(description)} characters "
                            f"(cap {SKILL_DESCRIPTION_CAP_CHARS}); it needs at least 1")
        if "<" in description or ">" in description:
            problems.append(f"{rel}/SKILL.md's description holds '<' or '>': no XML tags")
    body = "\n".join(lines[close + 1:])
    if len(body) > SKILL_BODY_CAP_CHARS:
        problems.append(f"{rel}/SKILL.md's body is {len(body)} characters (cap {SKILL_BODY_CAP_CHARS})")
    named = set(_SKILL_FILE_REF.findall(body))
    present = set(files) - {"SKILL.md"}
    problems += [f"{rel}/SKILL.md: the body names {ref}, which is not in the folder"
                 for ref in sorted(named - present)]
    problems += [f"{rel}/{ref} is in the folder, but the body never names it" for ref in sorted(present - named)]
    problems += [f"{rel}/{name} is {len(texts[name])} characters (cap {SKILL_FILE_CAP_CHARS})"
                 for name in sorted(present) if name in texts and len(texts[name]) > SKILL_FILE_CAP_CHARS]
    if folder.name == EVIDENCE_SKILL:
        problems += [f"{rel}/SKILL.md's body does not define the grade **{grade}.**"
                     for grade in EVIDENCE_GRADES if f"**{grade}.**" not in body]
        problems += [problem for name in sorted(present) if name.startswith("references/") and name in texts
                     for problem in _evidence_problems(f"{rel}/{name}", texts[name])]
    return problems


#: An evidence file's date line, second in the file: `Reviewed: YYYY-MM-DD`.
_EVIDENCE_DATE = re.compile(r"Reviewed: \d{4}-\d{2}-\d{2}\b")
#: A list item's marker: `-`, `*` or `+`, or `1.` / `1)`, after any indent.
_EVIDENCE_MARKER = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
#: A citation: `PMID 123` (or `PMID: 123`), or a DOI as `doi:10.x/…`, `https://doi.org/10.x/…` or `DOI 10.x/…`.
_EVIDENCE_CITATION = re.compile(r"\bPMID:? ?\d+|\bdoi(?::|\.org/) ?10\.\d+/\S+|\bDOI:? ?10\.\d+/\S+",
                                re.IGNORECASE)


def _evidence_items(text: str) -> list[tuple[str, str]]:
    """``(heading, item)`` for each list item in an evidence file, its wrapped lines joined: every line up to
    the next blank line, list item or heading continues it, indented or not. ``heading`` is the `## `
    heading above it, or "" before the first."""
    items: list[tuple[str, list[str]]] = []
    heading = ""
    current: list[str] | None = None
    for line in text.split("\n"):
        if line.startswith("#"):
            heading = line[3:].strip() if line.startswith("## ") else heading
            current = None
        elif _EVIDENCE_MARKER.match(line):
            current = [_EVIDENCE_MARKER.sub("", line, count=1)]
            items.append((heading, current))
        elif not line.strip():
            current = None
        elif current is not None:
            current.append(line.strip())
    return [(head, " ".join(" ".join(lines).split())) for head, lines in items]


def _evidence_problems(label: str, text: str) -> list[str]:
    """What breaks the evidence rules of `check_plugin_skills` in one theme file of `EVIDENCE_SKILL`."""
    problems: list[str] = []
    lines = [line for line in text.split("\n") if line.strip()]
    if not lines or not lines[0].startswith("# "):
        problems.append(f"{label} does not open with a '# ' title")
    if len(lines) < 2 or not _EVIDENCE_DATE.match(lines[1]):
        problems.append(f"{label}'s second line does not open with 'Reviewed: YYYY-MM-DD'")
    flat = _flat(text)
    for pattern in EVIDENCE_BANNED_PATTERNS:
        found = re.search(pattern, flat, re.IGNORECASE)
        if found:
            problems.append(f"{label} says {found.group(0).lower()!r}: a finding is stated, never prescribed "
                            "(D119, D238)")
    for heading, item in _evidence_items(text):
        where = f"{label}, {heading or 'before the first heading'}"
        grade = re.match(r"\*\*(\w+)\.\*\*", item)
        if grade is None or grade.group(1) not in EVIDENCE_GRADES:
            problems.append(f"{where}: a finding does not open with a bold grade "
                            f"({', '.join(EVIDENCE_GRADES)}): {item[:50]!r}")
        elif (grade.group(1) != "Untested" and not heading.lower().startswith("in short")
              and not _EVIDENCE_CITATION.search(item)):
            problems.append(f"{where}: a finding cites no PMID or DOI: {item[:50]!r}")
    return problems


def check_plugin_skills(root: Path | None = None) -> CheckResult:
    """Each skill the plugin ships keeps the published frontmatter, its caps and its files.

    For every folder under `SKILLS_DIR` (`plugins/traen/skills/`; today `athlete-notes` and
    `training-evidence`) it fails when:
    the folder has no `SKILL.md`; a file in it holds a CR or is not UTF-8; `SKILL.md` does not open
    with a frontmatter between two `---` lines, or the frontmatter (YAML) holds other keys than
    exactly `name` and `description`; `name` is not the folder's name or breaks the published rule
    (1 to 64 characters of lowercase letters, digits and single inner hyphens, neither "anthropic"
    nor "claude" in it); `description` is not 1 to `SKILL_DESCRIPTION_CAP_CHARS` characters or holds
    `<` or `>`; the body, counted in characters from the line after the frontmatter's closing `---`
    to the end of the LF text, is over `SKILL_BODY_CAP_CHARS`; or a path the body names under
    `assets/`, `references/` or `scripts/` is missing, a file beside `SKILL.md` is never named, or one
    is over `SKILL_FILE_CAP_CHARS`. In `EVIDENCE_SKILL` it also fails when the body does not define
    each of `EVIDENCE_GRADES` in its bold form (`**Moderate.**`), or a theme file under `references/`
    does not open with a `# ` title and a `Reviewed: YYYY-MM-DD` line, matches one of
    `EVIDENCE_BANNED_PATTERNS`, holds a list item anywhere (`-`, `*`, `+`, `1.` or `1)`, its wrapped
    lines up to the next blank line, item or heading; `_evidence_items`) that does not open with a
    bold grade, or a graded item under a heading that does not start "In short", not `Untested`, that
    cites no PMID or DOI (`_EVIDENCE_CITATION`). It cannot see a second grade inside a finding: a
    finding of another grade is a list item of its own. Why: claude.ai accepts only the published
    frontmatter and fails a skill on anything else (E-A25);
    the description sits in every conversation the athlete's Claude holds, and the body loads whole
    whenever the skill matches (E-A26, E-A28), so both are a budget the tool budget
    (`traen/app/mcp/budget.py`) does not count; a file the body never names is never read. The
    shipped files are byte copies of the frozen texts, and a CRLF checkout would change them. An
    evidence finding is evidence to weigh, never a rule: its grade and its paper let the athlete's
    Claude weigh it and fetch the source, and an instruction or red-flag list is what D119 keeps out.
    Fix: trim the text under its cap, or raise the cap here with the decision that needs it; name
    each file the skill ships, or drop it; grade and cite each finding, and state it in the
    indicative. `root` is for tests."""
    base = root if root is not None else _paths.ROOT
    skills = base / SKILLS_DIR
    folders = sorted(p for p in skills.iterdir() if p.is_dir()) if skills.is_dir() else []
    problems = [problem for folder in folders for problem in _skill_problems(folder)]
    if not folders:
        problems.append(f"{SKILLS_DIR} holds no skill folder (mcp-surface lists the plugin's skills)")
    if problems:
        return CheckResult(
            "plugin-skill", False,
            "A plugin skill breaks its frontmatter, caps, files or evidence rules:\n"
            + "\n".join(f"  - {p}" for p in problems),
        )
    return CheckResult(
        "plugin-skill", True,
        f"{len(folders)} plugin skill(s): the published frontmatter, description within "
        f"{SKILL_DESCRIPTION_CAP_CHARS} characters, body within {SKILL_BODY_CAP_CHARS}, LF UTF-8, every file named.",
    )


def check_mcp_tool_budget(
    published: list[tuple[str, Callable]] | None = None, optional: list[tuple[str, Callable]] | None = None,
) -> CheckResult:
    """The tool definitions `/mcp` publishes stay inside their character budget.

    The metric and every cap are `traen.app.mcp.budget`'s, imported rather than copied: per tool, the
    description plus the JSON Schema `tools/list` sends. Fails when the published set (`iter_tools()`)
    costs more than `HARD_CAP_CHARS`, a published or optional tool more than its `tool_cap`
    (`PER_TOOL_CAPS` for the larger ones), a description more than `DESCRIPTION_CAP_CHARS`, or a
    parameter description, at any depth, more than `PARAMETER_CAP_CHARS`. Each run reports the total
    against `TARGET_CHARS` with every tool's size; `python -m traen.app.mcp.budget` prints it locally.
    Why: every definition is paid in every conversation the athlete's Claude holds, and nothing at
    runtime says the budget is spent. Fix: shorten the docstring or schema (rationale goes in a code
    comment); a total over `HARD_CAP_CHARS` can also be cut by moving a tool to `OPTIONAL_TOOLS`, whose
    tools are held to the per-tool caps too, since publishing one is moving it into `ALL_TOOLS`.
    `published` and `optional` are for its own test.
    """
    name = "mcp-tool-budget"
    from traen.app import tools as app_tools
    from traen.app.mcp import budget
    from traen.app.mcp.toolspec import description_for, schema_for

    published = list(app_tools.iter_tools()) if published is None else published
    optional = list(app_tools.iter_optional_tools()) if optional is None else optional
    published_sizes, optional_sizes = budget.sizes(published), budget.sizes(optional)
    total = budget.total_chars(published_sizes)
    problems: list[str] = []
    if total > budget.HARD_CAP_CHARS:
        problems.append(
            f"the {len(published)} published tools cost {total:,} characters, over the hard cap of "
            f"{budget.HARD_CAP_CHARS:,}: shorten descriptions or schemas, or move a tool to OPTIONAL_TOOLS"
        )
    for tier, sizes in (("published", published_sizes), ("optional", optional_sizes)):
        for tool, description, schema in sizes:
            if description + schema > budget.tool_cap(tool):
                problems.append(
                    f"{tier} tool {tool} costs {description + schema:,} characters (description {description:,} + "
                    f"schema {schema:,}), over its cap of {budget.tool_cap(tool):,}"
                )
    for tool, fn in [*published, *optional]:
        description = description_for(fn)
        if len(description) > budget.DESCRIPTION_CAP_CHARS:
            problems.append(
                f"{tool}'s description is {len(description):,} characters, over {budget.DESCRIPTION_CAP_CHARS}: "
                "one paragraph of what it returns, when to use it and what to call next"
            )
        for path, text in budget.parameter_descriptions(schema_for(fn)):
            if len(text) > budget.PARAMETER_CAP_CHARS:
                problems.append(
                    f"{tool}'s parameter {path} has a {len(text)}-character description, over "
                    f"{budget.PARAMETER_CAP_CHARS}: units, the default and the allowed values"
                )
    headline = (
        f"{len(published)} published tools, {total:,} characters (target {budget.TARGET_CHARS:,}, hard cap "
        f"{budget.HARD_CAP_CHARS:,}); {len(optional)} optional, {budget.total_chars(optional_sizes):,}"
    )
    rows = [f"| `{tool}` | {d:,} | {s:,} | {d + s:,} | {budget.tool_cap(tool):,} |" for tool, d, s in published_sizes]
    report = "\n".join([
        f"**{name}**: {headline}", "",
        "<details><summary>published tool definitions (characters)</summary>", "",
        "| tool | description | schema | total | cap |", "|---|---:|---:|---:|---:|", *rows, "", "</details>",
    ])
    if problems:
        return CheckResult(
            name, False,
            f"The tool definitions /mcp publishes are over their budget ({headline}):\n"
            + "\n".join(f"  - {p}" for p in problems),
            report=report,
        )
    return CheckResult(name, True, f"{headline}; every tool within its caps.", report=report)


_ZONE_TOKEN = re.compile(r"\bZ\d[a-z]?\b")
#: A structured target, zone first: one flow mapping (``{zone: Z4, of: ftp}``) or a block
#: mapping across lines (``zone: Z3`` then ``of: css`` on the next line).
_STRUCTURED_TARGET = re.compile(
    r"""["']?\bzone["']?\s*:\s*["']?([A-Za-z0-9+-]+)["']?[^{}]{0,40}?["']?\bof["']?\s*:\s*["']?([a-z_]+)"""
)
#: The same target written anchor first, inside one flow mapping (``{of: css, zone: Z3}``).
_STRUCTURED_TARGET_OF_FIRST = re.compile(
    r"""["']?\bof["']?\s*:\s*["']?([a-z_]+)["']?[^{}\n]{0,40}?["']?\bzone["']?\s*:\s*["']?([A-Za-z0-9+-]+)"""
)
_BOUND_CELL = re.compile(r"^\s*(<|>)?\s*(\d+(?:\.\d+)?)\s*%?\s*(?:[–-]\s*(\d+(?:\.\d+)?))?\s*%\s*$")


def taught_zone_problems(page: str, text: str) -> list[str]:
    """What one served page teaches about zones that the zone sets do not hold.

    Three readings, each against the canonical zone sets (``traen.zone_defaults``,
    whose names the one intensity table, ``traen.intensity_domains``, keys):

    1. a structured target (``zone: Z4, of: threshold_pace``, JSON or YAML, a flow
       mapping in either order or a block mapping across lines) must name a zone the
       ``of`` anchor's zone set holds (a ``-low``/``-mid``/``-high`` sub-zone suffix
       allowed) — on every page;
    2. a zone token in prose (``Z3``, ``Z5b``) must exist in some sport's zone set;
    3. a zone-table row (first cell a zone name, a cell of percent bounds such as
       ``75–90%`` or ``< 55%``) must state one of that zone's canonical bounds.
    """
    from traen.intensity_domains import DOMAIN_TABLE, base_zone_name
    from traen.intensity_resolver import anchor_zone_key
    from traen.zone_defaults import get_defaults

    problems: list[str] = []
    targets = [
        *_STRUCTURED_TARGET.findall(text),
        *((zone, of) for of, zone in _STRUCTURED_TARGET_OF_FIRST.findall(text)),
    ]
    for zone, of in targets:
        try:
            key = anchor_zone_key(of)
        except KeyError:
            problems.append(f"{page}: a target names unknown anchor `of: {of}`")
            continue
        if base_zone_name(zone) not in DOMAIN_TABLE[key]:
            problems.append(f"{page}: `zone: {zone}, of: {of}` is not in the {key} zone set")

    systems = tuple(DOMAIN_TABLE)
    known = {name for key in systems for name in DOMAIN_TABLE[key]}
    for token in sorted(set(_ZONE_TOKEN.findall(text)) - known):
        problems.append(f"{page}: teaches zone {token!r}, which no sport's zone set holds")

    canonical: dict[str, set[tuple[float, float | None]]] = {}
    for key in systems:
        for zone in get_defaults(*key):
            upper = round(float(zone["upper"]) * 100, 1) if zone["upper"] is not None else None
            canonical.setdefault(str(zone["name"]), set()).add((round(float(zone["lower"]) * 100, 1), upper))
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if not cells or cells[0] not in canonical:
            continue
        for cell in cells[1:]:
            bound = _BOUND_CELL.match(cell)
            if bound is None:
                continue
            sign, first, second = bound.groups()
            if sign == "<":
                stated = (0.0, float(first))
            elif sign == ">":
                stated = (float(first), None)
            elif second is not None:
                stated = (float(first), float(second))
            else:
                break
            if stated not in canonical[cells[0]]:
                problems.append(
                    f"{page}: row {cells[0]} states {cell}, not its canonical bounds "
                    f"({', '.join(sorted(_fmt_bounds(b) for b in canonical[cells[0]]))})"
                )
            break
    return problems


def _fmt_bounds(bounds: tuple[float, float | None]) -> str:
    lower, upper = bounds
    if upper is None:
        return f"> {lower:g}%"
    return f"< {upper:g}%" if lower == 0 else f"{lower:g}–{upper:g}%"


def check_taught_zones_resolve() -> CheckResult:
    """Every zone name the served authoring contract teaches resolves in a zone set.

    The resolver matches zone names exactly (`intensity_resolver._find_zone`), so a name the served text
    teaches but the zone set does not hold is accepted and then silently falls back — every reader (the
    forecast, the audit's distribution) loses the target.
    Over `docs/mcp/authoring-contract.md` (:func:`taught_zone_problems`), against the canonical sets in
    `traen/zone_defaults.py`: a structured target must name a zone its anchor's set holds, a prose zone token
    must exist in some sport's set, and a zone-table row must state its zone's canonical bounds.
    Fix: write the zone, and its bounds, as `traen/zone_defaults.py` holds them.
    Incident: 2026-09-29 — the served skills (since deleted) taught three zone names no set held.
    """
    contract = _paths.ROOT / AUTHORING_CONTRACT
    problems = taught_zone_problems(_rel(contract), contract.read_text(encoding="utf-8"))
    if problems:
        return CheckResult(
            "taught-zones-resolve",
            False,
            "The authoring contract teaches zones no zone set holds (a target written from them "
            "silently falls back); the canonical sets are traen/zone_defaults.py:\n"
            + "\n".join(f"  - {p}" for p in problems),
        )
    return CheckResult("taught-zones-resolve", True, "Every zone the authoring contract teaches resolves.")


# ── The query tool's data dictionary ─────────────────────────────────────────
_QUERY_TYPES = ("INTEGER", "REAL", "TEXT")


def query_dictionary_problems(ddl: str, tables: tuple) -> list[str]:
    """How the dictionary ``tables`` and the snapshot's ``ddl`` disagree, both ways."""
    import sqlite3

    from traen.analytics.training_query.dictionary import MEASURED_BY, UNIT_SUFFIXES

    db = sqlite3.connect(":memory:")
    try:
        db.executescript(ddl)
        made = {
            name: kind for name, kind in db.execute(
                "SELECT name, type FROM sqlite_master WHERE type IN ('table', 'view')"
            )
        }
        real = {name: [(row[1], row[2]) for row in db.execute(f'PRAGMA table_info("{name}")')] for name in made}
    finally:
        db.close()
    problems: list[str] = []
    described = {t.name: t for t in tables}
    problems += [f"the snapshot's {made[n]} {n} is not in the dictionary" for n in sorted(made.keys() - described)]
    problems += [
        f"the dictionary's {described[n].kind} {n} is not in the snapshot" for n in sorted(described.keys() - made)
    ]
    for name in sorted(set(made) & set(described)):
        t = described[name]
        if t.kind != made[name]:
            problems.append(f"{name} is a {made[name]} in the snapshot, a {t.kind} in the dictionary")
        names = [c.name for c in t.columns]
        built = [col for col, _ in real[name]]
        if names != built:
            missing, extra = [c for c in built if c not in names], [c for c in names if c not in built]
            problems.append(
                f"{name}'s columns differ: the snapshot's {built} against the dictionary's {names}"
                + (f" (not described: {missing})" if missing else "") + (f" (not built: {extra})" if extra else "")
            )
        if t.kind == "table":
            types = dict(real[name])
            problems += [
                f"{name}.{c.name} is {types[c.name]} in the snapshot, {c.type} in the dictionary"
                for c in t.columns if c.name in types and types[c.name] != c.type
            ]
        for c in t.columns:
            if c.type not in _QUERY_TYPES:
                problems.append(f"{name}.{c.name}'s type {c.type!r} is none of {', '.join(_QUERY_TYPES)}")
            if c.measured_by not in MEASURED_BY:
                problems.append(f"{name}.{c.name} is measured by {c.measured_by!r}, none of {', '.join(MEASURED_BY)}")
            suffix = UNIT_SUFFIXES.get(c.unit) if c.unit else None
            if c.unit and suffix is None:
                problems.append(f"{name}.{c.name}'s unit {c.unit!r} has no name ending in dictionary.UNIT_SUFFIXES")
            elif suffix and not c.name.endswith(suffix):
                problems.append(f"{name}.{c.name} is in {c.unit} but does not end in {suffix}")
    return problems


def check_query_dictionary(ddl: str | None = None, tables: tuple | None = None) -> CheckResult:
    """The query tool's data dictionary describes exactly the snapshot's columns, both ways.

    `query_training_data` (WORKLOG D206) answers SQL over a per-athlete SQLite snapshot whose tables are
    written out in `traen/analytics/training_query/schema.py` (`DDL`), and Claude learns them from the
    `data_dictionary` table, generated from the one constant `dictionary.TABLES`. This runs `DDL` in an
    empty in-memory database and fails when a table or view, or a column of one, is on one side only,
    in another order, of another kind, or (a table's) of another type; when a column's type is not
    INTEGER, REAL or TEXT or its `measured_by` is not one of `MEASURED_BY`; and when a column with a unit
    does not end in that unit's suffix (`dictionary.UNIT_SUFFIXES`). Why: a dictionary that drifts from the
    snapshot sends Claude after a column that is not there, or hides one that is, and the unit in
    the name is how a query reads it. Fix: change `schema.DDL` and `dictionary.TABLES` together.
    `ddl` and `tables` are for its own test.
    """
    name = "query-dictionary"
    from traen.analytics.training_query import dictionary, schema

    ddl = schema.DDL if ddl is None else ddl
    tables = dictionary.TABLES if tables is None else tables
    try:
        problems = query_dictionary_problems(ddl, tables)
    except Exception as exc:  # noqa: BLE001 - a DDL SQLite cannot run is the failure to report
        return CheckResult(name, False, f"The snapshot's DDL does not run: {_exception_text(exc)}")
    if problems:
        return CheckResult(
            name, False,
            "The query tool's data dictionary and its snapshot disagree (change schema.DDL and "
            "dictionary.TABLES together):\n" + "\n".join(f"  - {p}" for p in problems),
        )
    columns = sum(len(t.columns) for t in tables)
    return CheckResult(name, True, f"The data dictionary describes the snapshot's {len(tables)} tables and "
                                   f"views, {columns} columns, exactly.")
