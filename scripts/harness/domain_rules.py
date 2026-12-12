"""Checks on the domain vocabularies and boundaries: environment, session assessments, the stored
sex, commitments, test protocols, the past/done override, the brief's marks, the audit and the
overview."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

from scripts.harness import paths as _paths
from scripts.harness.common import (
    CheckResult,
    _exception_text,
    _import_edges,
    _imported_modules,
    _iter_py,
    _module_file,
    _package_of,
    _rel,
    docstring_nodes,
    import_targets,
    parsed,
    resolve_from,
    walked,
)


def _matches(module: str, root: str) -> bool:
    return module == root or module.startswith(root + ".")


def _package_files(package: str) -> list[Path]:
    return list(_iter_py(_paths.ROOT / package))


#: Gap 13's environment package describes the conditions an effort was performed
#: in. It must not be able to reach a session, a plan write, or the load
#: projection — for the reason gap 4 recorded one ledger over: a module that can
#: query can persist, and a persisted environmental derivation is one migration
#: from being read as a measurement. The plan-write ban is gap 9's reasoning: a
#: temperature must never be one line from mutating a plan.
ENVIRONMENT_PURE_MODULES = (
    # `traen/schemas/conditions.py` holds the two BOUNDARY models. It is scanned
    # here rather than left out because it is the same vocabulary and the same
    # purity requirement — and because moving a model down a layer to satisfy a
    # dependency rule must not move it out of the guard that protects it.
    "traen/schemas/conditions.py",
    "traen/analytics/environment/models.py",
    "traen/analytics/environment/resolve.py",
)

ENVIRONMENT_FORBIDDEN_ROOTS = (
    "traen.db.session",
    "traen.db.coach",
    "traen.analytics.forecast",
    "traen.analytics.load",
    "traen.coach",
    "traen.sync",
    "traen.app",
    "traen.llm",
)

#: Reserved by gaps 1, 2, 3, 6 and 19, plus gap 13's own two. `adjusted` and
#: `corrected` are the ones this gap adds and the ones it exists to prevent: a
#: field called `adjusted_pace` would be the whole gap's failure in one
#: identifier. `strain` is gap 2's — a physiological response is not identifiable
#: from dry-bulb temperature and humidity.
ENVIRONMENT_RESERVED_WORDS = (
    "strain", "acclimation", "acclimatis", "acclimatiz",
    "adjusted", "corrected", "readiness", "prediction",
    "response", "significant", "attribution",
)


def check_environment_purity() -> CheckResult:
    """Gap 13's environment package stays pure, and coins no constant.

    Over ``ENVIRONMENT_PURE_MODULES`` (``traen/schemas/conditions.py`` and the environment package's
    ``models.py`` and ``resolve.py``; a missing one fails) it fails when the transitive import closure
    (``_import_edges``) reaches a root in ``ENVIRONMENT_FORBIDDEN_ROOTS`` (a session, the coach layer,
    sync, the app, the LLM, the forecast, the load curve) or imports ``sqlalchemy``, or when a
    module-level assignment carries a numeric literal anywhere in its right-hand side (``X = 10``,
    ``4 / 5``, ``(3, 5)``, ``_round(0.8)``). Limit: a literal inside a function body is not seen.
    This gap deliberately ships none — no physiological threshold, no engineering placeholder, no
    reporting cutoff. A ``CONDITIONS_SPAN_NOTE_C = 10`` was specified, defended as empirically
    separating in this population, and cut at review: a constant that decides only whether a
    sentence prints still decides, on no established effect size and with no reference to travel
    with it (gap 21's rule).
    Why: a module that can query can persist, and a persisted environmental derivation is one
    migration from being read as a measurement. Fix: describe the conditions; drop the import or constant.
    """
    paths = [_paths.ROOT / module for module in ENVIRONMENT_PURE_MODULES]
    missing = [m for m, p in zip(ENVIRONMENT_PURE_MODULES, paths) if not p.exists()]
    if missing:
        return CheckResult("environment-purity", False, f"MISSING: {', '.join(missing)}")

    edges, seen = _import_edges(paths)
    offenders: dict[str, str] = {}
    for rel, chain, module in edges:
        if module == "sqlalchemy" or module.startswith("sqlalchemy."):
            offenders.setdefault(rel, f"{chain} -> imports `{module}`")
            continue
        if not module.startswith("traen"):
            continue
        for forbidden in ENVIRONMENT_FORBIDDEN_ROOTS:
            if _matches(module, forbidden):
                offenders.setdefault(module, f"{chain} -> `{module}`")

    constants: list[str] = []
    for module, path in zip(ENVIRONMENT_PURE_MODULES, paths):
        for node in parsed(path).body:
            if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
                continue
            # The whole right-hand side, not whether it IS a number: `X = 10` alone let `4 / 5`
            # (a BinOp), `(3, 5)` and `_round(0.8)` through (symptom-purity's review; K-19).
            literals = [sub.value for sub in ast.walk(node.value) if isinstance(sub, ast.Constant)
                        and isinstance(sub.value, (int, float)) and not isinstance(sub.value, bool)]
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            constants += [f"{module}:{target.id} carries {literals[0] if len(literals) == 1 else literals}"
                          for target in targets if literals and isinstance(target, ast.Name)]

    problems: list[str] = []
    if offenders:
        problems += [f"reaches a forbidden root: {chain}" for _t, chain in sorted(offenders.items())]
    problems += [
        f"module-level numeric constant `{c}` — gap 13 ships NO constant; a threshold that "
        "decides only whether a sentence prints still decides"
        for c in constants
    ]
    if problems:
        return CheckResult(
            "environment-purity",
            False,
            "The environment package must stay a pure description:\n"
            + "\n".join(f"  - {p}" for p in problems),
        )
    return CheckResult(
        "environment-purity",
        True,
        f"Environment package ({len(seen)} modules in closure) reaches no session and "
        "defines no constant.",
    )


def check_environment_vocabulary() -> CheckResult:
    """Gap 13 may not name a thing it does not observe, or claim to correct one.

    Parses ``ENVIRONMENT_PURE_MODULES`` and ``traen/analytics/environment/__init__.py`` (a missing
    file is skipped) and fails any identifier, function, class, argument or attribute name, or string
    literal with at most three spaces, that contains one of ``ENVIRONMENT_RESERVED_WORDS``
    (``adjusted``, ``corrected``, ``strain``, ``readiness``, …), case-insensitively. Longer prose
    passes; a name assembled at runtime is not seen.
    ``strain`` is the sharp one and it is gap 2's reservation, made in ``EnvironmentDemand``'s own
    docstring (that model went in WP30; the reservation stands here): a physiological response is
    not identifiable from dry-bulb temperature and humidity, and the word is reserved for
    athlete-response data this system does not have.
    Why: the package describes conditions; a field such as ``adjusted_pace`` claims a correction it
    cannot make. Fix: name what is observed (a temperature, a humidity), not a correction or a response.
    """
    targets = [_paths.ROOT / module for module in ENVIRONMENT_PURE_MODULES]
    targets.append(_paths.ROOT / "traen/analytics/environment/__init__.py")

    hits: list[str] = []
    for path in targets:
        if not path.exists():
            continue
        rel = path.relative_to(_paths.ROOT).as_posix()
        tree = parsed(path)
        for node in walked(tree):
            names: list[str] = []
            if isinstance(node, ast.Name):
                names.append(node.id)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.append(node.name)
            elif isinstance(node, ast.arg):
                names.append(node.arg)
            elif isinstance(node, ast.Attribute):
                names.append(node.attr)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                # A name or a label only: a docstring saying why the word is reserved is longer
                # prose, and stays legal.
                if node.value.count(" ") <= 3:
                    names.append(node.value)
            for name in names:
                lowered = name.lower()
                for word in ENVIRONMENT_RESERVED_WORDS:
                    if word in lowered:
                        hits.append(f"{rel}: `{name}` contains reserved `{word}`")
    if hits:
        return CheckResult(
            "environment-vocabulary",
            False,
            "Gap 13 describes conditions and corrects nothing. Reserved by gaps 1, 2, 3, 6, 19 "
            "and 13 itself:\n" + "\n".join(f"  - {h}" for h in sorted(set(hits))),
        )
    return CheckResult(
        "environment-vocabulary",
        True,
        f"No reserved word ({len(ENVIRONMENT_RESERVED_WORDS)} checked) names anything in the "
        "environment package.",
    )


#: The session toolkit (#320) serves observations: what the numbers did, never what
#: the athlete is. These are the pipeline's reservations that its modules may not
#: name — gap 1's `readiness`, gap 3's `predict` / `response`, gaps 3 and 17's
#: `cause`, gap 10's `diagnos`, gap 5's `fatigue`.
SESSION_ASSESSMENT_RESERVED_WORDS = ("readiness", "predict", "response", "cause", "diagnos", "fatigue")

SESSION_ASSESSMENT_PACKAGE = "traen/analytics/session_analysis"

#: What a READER of the session toolkit (#320) can see: its result shapes, stat
#: vocabulary, segment grammar and tool module, plus the analytics package, scanned
#: whole, which is where it lives. Enumerated, never derived from another guard's
#: tuple (gap 11's rule).
SESSION_ASSESSMENT_VOCABULARY_MODULES = (
    "traen/schemas/session_analysis.py",
    "traen/schemas/stat_vocabulary.py",
    "traen/schemas/segment_id.py",
    "traen/app/tools/session_analysis.py",
)


def check_session_assessment_vocabulary() -> CheckResult:
    """The session toolkit names what the numbers did; it may not name a state of the athlete.

    Parses ``SESSION_ASSESSMENT_VOCABULARY_MODULES`` and every module of
    ``traen/analytics/session_analysis`` (a missing file fails) and fails any function, class,
    argument, keyword-argument or import-alias name, any bare name, any attribute store, or any
    non-docstring string literal with at most three spaces, that contains one of
    :data:`SESSION_ASSESSMENT_RESERVED_WORDS` (``readiness``, ``predict``, ``response``, ``cause``,
    ``diagnos``, ``fatigue``). Docstrings are exempt by node identity (``docstring_nodes``) and long
    prose by length; the check is lexical.
    Why: the toolkit serves observations, and a field or enum value named for a state of the athlete
    carries that claim to the reader. Fix: name what the numbers did, not what the athlete is.
    """
    targets = [_paths.ROOT / module for module in SESSION_ASSESSMENT_VOCABULARY_MODULES]
    targets += _package_files(SESSION_ASSESSMENT_PACKAGE)
    missing = [_rel(p) for p in targets if not p.exists()]
    if missing:
        return CheckResult("session-assessment-vocabulary", False, f"MISSING: {', '.join(missing)}")

    hits: list[str] = []
    for path in sorted(targets):
        tree = parsed(path)
        exempt = docstring_nodes(tree)
        for node in walked(tree):
            names: list[str] = []
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.append(node.name)
            elif isinstance(node, ast.Name):
                names.append(node.id)
            elif isinstance(node, ast.arg):
                names.append(node.arg)
            elif isinstance(node, ast.keyword) and node.arg:
                names.append(node.arg)
            elif isinstance(node, ast.alias):
                names.append(node.asname or node.name)
            elif isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
                names.append(node.attr)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                if id(node) not in exempt and node.value.count(" ") <= 3:
                    names.append(node.value)
            for name in names:
                lowered = name.lower()
                for word in SESSION_ASSESSMENT_RESERVED_WORDS:
                    if word in lowered:
                        hits.append(f"{_rel(path)}: `{name[:70]}` contains reserved `{word}`")
    if hits:
        return CheckResult(
            "session-assessment-vocabulary",
            False,
            "The session toolkit reports what the numbers did. It names no readiness, no prediction, "
            "no response, no cause, no diagnosis and no fatigue — reserved by gaps 1, 3, 5, 10 and 17:\n"
            + "\n".join(f"  - {h}" for h in sorted(set(hits))),
        )
    return CheckResult(
        "session-assessment-vocabulary",
        True,
        f"No reserved word ({len(SESSION_ASSESSMENT_RESERVED_WORDS)} checked) names anything in the "
        "session toolkit's shapes, tool or analytics package.",
    )


# ── gap 22: standing commitments are athlete-owned ──────────────────────────
#
# The commitment WRITER may be reached only from the surfaces listed here: the
# owner's own `traen commitments` command (no published tool and no REST route
# writes one). Enumerated rather than blacklisted: a deny-list of coach modules
# would have to be extended every time one is added, and the property being
# guarded ("only these surfaces") is naturally an allow-list.
COMMITMENT_WRITER = "traen/coach/commitments.py"
COMMITMENT_WRITER_ALLOWED = {
    "traen/commands/commitments.py",   # the owner's own hands, at a terminal
}
#: The pure expander. It may not be reachable from the plan write pipeline, or an
#: occurrence could travel down the path that persists a session — which is the
#: whole structural guarantee (an occurrence is never in a WeekFile).
COMMITMENT_EXPANDER = "traen.plan.commitments"
#: The coach's plan write pipeline, a package: no module of it may reach the writer or the expander.
PLAN_WRITE_PATH = "traen/coach/write"


def check_commitment_authorship() -> CheckResult:
    """A standing commitment is the athlete's declaration: the plan write pipeline cannot reach it.

    Under `traen/`: (1) only `COMMITMENT_WRITER_ALLOWED` (the `traen commitments` command) imports the
    writer, `traen/coach/commitments.py`; (2) no module of the plan write package `traen/coach/write/`
    (every `.py` in it is a root) reaches the writer or the expander `traen.plan.commitments`, followed
    transitively through its imports. (A commitment's sport is `traen.enums.SportName`, a planned
    session's vocabulary, so there is no second list.)
    Why: an occurrence must never be persisted as a session. A direct-import list proves nothing: an
    innocent import can reach the writer two hops down. (The availability resolver it once kept apart
    from the expander left in plan-store package 5; the closures are the plan store's fact windows,
    composed at the caller, `traen.analytics.commitment_view`.)
    Fix: reach the writer only from the owner's command.
    """
    offenders: list[str] = []

    writer_module = COMMITMENT_WRITER.removesuffix(".py").replace("/", ".")
    for path in _iter_py(_paths.ROOT / "traen"):
        rel = _rel(path).replace("\\", "/")
        if rel in COMMITMENT_WRITER_ALLOWED or rel == COMMITMENT_WRITER:
            continue
        for module in _imported_modules(path):
            if _matches(module, writer_module):
                offenders.append(
                    f"{rel} imports `{module}` — the commitment writer is athlete-owned; "
                    f"only {sorted(COMMITMENT_WRITER_ALLOWED)} may reach it"
                )

    write_paths = _package_files(PLAN_WRITE_PATH)
    if not (_paths.ROOT / PLAN_WRITE_PATH / "__init__.py").exists():
        offenders.append(f"{PLAN_WRITE_PATH}: MISSING")
    else:
        edges, seen = _import_edges(write_paths)
        for _rel_file, chain, module in edges:
            for forbidden in (writer_module, COMMITMENT_EXPANDER):
                if _matches(module, forbidden):
                    offenders.append(
                        f"the plan write pipeline reaches `{module}`: {chain} -> `{module}`"
                    )

    if offenders:
        return CheckResult(
            "commitment-authorship",
            False,
            "A standing commitment is the athlete's declaration, not the coach's:\n"
            + "\n".join(f"  - {o}" for o in dict.fromkeys(offenders)),
        )
    return CheckResult(
        "commitment-authorship",
        True,
        f"The commitment writer is reachable only from {sorted(COMMITMENT_WRITER_ALLOWED)}; "
        f"the plan write pipeline's closure ({len(seen)} modules) "
        "reaches neither it nor the expander; availability takes no third input.",
    )


def check_test_protocol_registry() -> CheckResult:
    """Every table keyed by test-protocol id names only protocols a session can be authored with.

    The canonical ids are the `BikeTestProtocolId`, `RunTestProtocolId` and `SwimTestProtocolId` Literals
    in `traen/plan/test_protocols.py`, which plan validation holds `general_info.test_protocol_id` to. The
    tables, read by import: `DECLARABLE_TEST_PROTOCOLS` and `PROTOCOL_EXTRACTION_RULES` (`threshold_state`
    config), `PROTOCOL_TYPICAL_ERROR` (`threshold_state` measurement), and
    `CRITERION_TERMINATED_TEST_PROTOCOLS` and `BATTERY_TRIALS` (keys and trial ids) in `test_protocols.py`.
    Why: an id outside the Literals describes a session that can never be authored, dead code that reads as a
    working feature. Set membership only: it does not show a protocol is extractable.
    Fix: add the id to the registry's Literals, or rename or remove it in the table.
    """
    import importlib
    from typing import get_args

    try:
        registry = importlib.import_module("traen.plan.test_protocols")
        ts_config = importlib.import_module("traen.analytics.threshold_state.config")
        measurement = importlib.import_module("traen.analytics.threshold_state.measurement")
    except Exception as exc:  # pragma: no cover - import failure is its own signal
        return CheckResult(
            "test-protocol-registry", False,
            f"could not import a protocol table: {type(exc).__name__}({_exception_text(exc)!r})",
        )

    canonical: set[str] = set()
    for name in ("BikeTestProtocolId", "RunTestProtocolId", "SwimTestProtocolId"):
        canonical |= set(get_args(getattr(registry, name)))
    if len(canonical) < 10:
        return CheckResult(
            "test-protocol-registry", False, f"registry parse looks wrong (only {sorted(canonical)!r})"
        )

    # Each entry: (human label, the ids that table declares).
    tables: list[tuple[str, set[str]]] = [
        ("threshold_state.DECLARABLE_TEST_PROTOCOLS", set(ts_config.DECLARABLE_TEST_PROTOCOLS)),
        ("threshold_state.PROTOCOL_EXTRACTION_RULES", set(ts_config.PROTOCOL_EXTRACTION_RULES)),
        ("threshold_state.PROTOCOL_TYPICAL_ERROR", {k[0] for k in measurement.PROTOCOL_TYPICAL_ERROR}),
        # The stopping-condition set (issue #263). It decides which graded
        # ladder's unreached top rungs are NOT_REACHED rather than MISSED, so a
        # renamed protocol id must not leave it silently naming nothing — that
        # failure mode reinstates "you missed five stages" on a test executed
        # exactly as prescribed.
        (
            "plan/test_protocols.CRITERION_TERMINATED_TEST_PROTOCOLS",
            set(registry.CRITERION_TERMINATED_TEST_PROTOCOLS),
        ),
        # The batteries and their per-trial ids, which the battery review matches one
        # lap per activity against. The only table naming the six trial ids since
        # PROTOCOL_ANCHOR left with the capability ledger (WP30).
        (
            "plan/test_protocols.BATTERY_TRIALS",
            set(registry.BATTERY_TRIALS) | {t for trials in registry.BATTERY_TRIALS.values() for t in trials},
        ),
    ]

    problems: list[str] = []
    for label, ids in tables:
        for orphan in sorted(ids - canonical):
            problems.append(
                f"{label} names '{orphan}', which is not in traen/plan/test_protocols.py — "
                "a session prescribing it would be rejected by plan validation"
            )
    if problems:
        return CheckResult(
            "test-protocol-registry",
            False,
            "Protocol tables name ids that cannot be authored:\n" + "\n".join(f"  - {p}" for p in problems),
        )
    return CheckResult(
        "test-protocol-registry",
        True,
        f"All {len(tables)} protocol tables name only authorable ids ({len(canonical)} canonical).",
    )


#: Gap 14. `AthleteProfile.sex` is stored and DISPLAY-ONLY, and this guard is
#: what makes that a guarantee rather than a coincidence. The modules below may
#: read it to display it (`SEX_FIELD_DISPLAY_READERS`, each with what it renders).
#: Nothing branches on it, and nothing may start.
#:
#: WHY THIS IS A GUARD AND NOT A PREFERENCE. Gap 14's own text warns against
#: interpreting these domains "through a generic male-derived training model".
#: The tempting fix inverts that failure rather than removing it: branch on the
#: stored sex, and the system asks a female athlete about menstrual or pelvic
#: symptoms BECAUSE A FIELD SAYS FEMALE. That is a demographic trigger for an
#: intimate question nobody consented to, minted by no coach's judgment — and it
#: is wrong in both directions, since an athlete may volunteer such a domain
#: without any field prompting it.
#: The served rule is that these are recorded when volunteered and never asked
#: unattended; a `sex` branch is that rule broken by a column read.
#:
#: `traen/db/identity.py` is deliberately NOT here. It declares the column the value
#: moved to (`Athlete.sex`, below), and a declaration is invisible to this matcher, so
#: an entry would exempt the whole model while buying nothing; a validator branching
#: on the value is the likeliest place such a branch gets written, and it must trip
#: this guard. (The season plan's `AthleteProfile.sex` left in plan-store package 5.)
SEX_FIELD_DISPLAY_READERS = (
    "traen/pages/dashboard/profile.py",   # ProfileStat(label="Sex", ...), from athletes.sex
)

#: The MCP pivot's D2 (the owner's decision of 2026-10-16; wiki/architecture.md, the
#: pivot's decisions still in force): the stored value moved off the season plan (`plan_macro.athlete_profile`)
#: onto the athlete registry, `athletes.sex`, which migration `fbecbbc02c79` filled by copying
#: it verbatim, so the season plan can go without moving a female athlete's HR load onto the
#: men's weighting. Its ONE WRITER is the operator's CLI, at onboarding: `traen athlete set-sex`
#: (and `traen athlete sex` to read it back), over `set_athlete_sex` / `read_athlete_sex` in
#: `traen/coach/athlete.py`. That is the scope decision the docstring below asks a new writer
#: for; no tool and no sync writes it. These modules may store, carry and print the value
#: exactly as the display readers may, and never decide on it: the writer's vocabulary is an
#: enum the CLI parses, not a comparison.
SEX_FIELD_WRITERS = (
    "traen/coach/athlete.py",                 # set_athlete_sex / read_athlete_sex
    "traen/commands/athlete.py",              # `traen athlete set-sex` / `traen athlete sex`
)


#: Where a value DECIDES something. A ``sex`` touch inside one of these is a fork
#: taken on the stored demographic, which is what this gap refuses. A bare
#: truthiness test is deliberately NOT here: ``if p.sex:`` is a presence check —
#: what a renderer does to decide whether to print a row — and forbidding it
#: would forbid the two real display sites this guard exists to permit.
def _sex_dispatch_context(tree: ast.AST) -> set[int]:
    """ids of nodes in a deciding position: compared, matched, or used as a key."""
    inside: set[int] = set()
    subtrees: list[ast.AST] = []
    for node in walked(tree):
        if isinstance(node, ast.Compare):
            subtrees.append(node)
        elif isinstance(node, ast.Match):
            subtrees.append(node.subject)
        elif isinstance(node, ast.match_case):
            subtrees.append(node.pattern)
        elif isinstance(node, ast.Subscript):
            subtrees.append(node.slice)
    for sub in subtrees:
        for child in ast.walk(sub):
            inside.add(id(child))
    return inside


def _sex_touches(tree: ast.AST):
    """(node, description) for every syntactic touch of the stored field or of the one
    name it travels under: an attribute, a literal key, a variable read, a keyword
    argument or a parameter called ``sex``. A bare annotated declaration
    (``sex: str | None = Field(...)`` in ``plan/schema.py``) binds a name and reads
    nothing, so it stays invisible, as the note on ``SEX_FIELD_DISPLAY_READERS`` wants."""
    for node in walked(tree):
        if isinstance(node, ast.Attribute) and node.attr == "sex":
            yield node, "touches `.sex`"
        elif isinstance(node, ast.Constant) and node.value == "sex":
            yield node, "names 'sex' in a literal"
        elif isinstance(node, ast.Name) and node.id == "sex" and isinstance(node.ctx, ast.Load):
            yield node, "names a variable `sex`"
        elif isinstance(node, ast.keyword) and node.arg == "sex":
            yield node, "passes `sex=`"
        elif isinstance(node, ast.arg) and node.arg == "sex":
            yield node, "takes a parameter `sex`"


#: Gap 14's scope amendment of 2026-10-02 (the owner's ruling on session stimulus W3f,
#: option 1; decision D6 of b5ff3d60:wiki/overall-project/session-stimulus/README.md), extended the
#: same day to the forecast (the owner's ruling "ok to the woman part" on the W3c/W3f
#: continuation). The HR load is Banister's TRIMP, whose published weighting differs for
#: women and men, so the stored sex is ONE INPUT OF ONE LOAD FORMULA, on the two sides
#: that score with it: the executed side (the sync transform) and the plan side (the
#: forecast of an HR-only bout, which must score as the executed side will). Each chain is
#: read once, carried under the one key ``"sex"``, handed on once and compared once, in the
#: same one comparison. Exactly these two chains, each whole or nothing, each link exactly
#: once. The read is of the athlete registry's column (``athletes.sex``, the MCP pivot's D2;
#: until 2026-10-16 the season plan's ``<profile>.get("sex")``, which no longer counts as one):
#:   transform: 1. ``sync.service.SyncService._get_athlete_metrics`` puts the stored value
#:                 into the transform's inputs, as the one dict entry whose value is exactly
#:                 ``<athlete>.sex`` or ``<athlete>.sex if <athlete> is not None else None``
#:                 — the stored value itself, nothing computed from it;
#:              2. ``garmin._load_anchors`` (the transform's anchors step, which
#:                 ``GarminTransformer.compute`` runs first) passes it on as the one
#:                 ``sex=<inputs>.get("sex")`` of its ``hr_load_model(...)`` call;
#:              3. ``hr_load_model`` takes a ``sex`` parameter and names it once, inside
#:                 the one comparison that picks the weighting.
#:   forecast:  1. ``zones_view.anchor_snapshot`` (the one anchor snapshot behind
#:                 ``resolver_inputs``) puts it into the executed instrument's HR load
#:                 inputs, as the one dict entry ``"sex": <athlete>.sex``, read the same way;
#:              2. ``forecast.estimator._hr_anchored_tss`` passes it on as the one
#:                 ``sex=<inputs>.get("sex")`` of its ``hr_load_model(...)`` call;
#:              3. the same comparison in ``hr_load_model``.
#: It is never a trigger for questions, domains or inferences: a third read, a third
#: hand-off, a second comparison, or a touch anywhere else fails exactly as before.
LOAD_WEIGHTING_SEX_CHAINS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "transform": (
        ("traen/sync/service.py", "SyncService._get_athlete_metrics", "read"),
        ("traen/transformers/garmin.py", "_load_anchors", "hand-off"),
        ("traen/transformers/garmin.py", "hr_load_model", "comparison"),
    ),
    "forecast": (
        ("traen/analytics/zones_view.py", "anchor_snapshot", "read"),
        ("traen/analytics/forecast/estimator.py", "_hr_anchored_tss", "hand-off"),
        ("traen/transformers/garmin.py", "hr_load_model", "comparison"),
    ),
}


def _functions_by_qualname(tree: ast.AST) -> dict[str, ast.AST]:
    """Every function in a module, keyed by its dotted qualname (``Class.method``)."""
    out: dict[str, ast.AST] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{prefix}{child.name}"
                if not isinstance(child, ast.ClassDef):
                    out[name] = child
                visit(child, f"{name}.")
            else:
                visit(child, prefix)

    visit(tree, "")
    return out


def _is_get_of_sex(node: ast.AST) -> bool:
    """``<mapping>.get("sex")``, with nothing else in the call."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
        and len(node.args) == 1
        and not node.keywords
        and isinstance(node.args[0], ast.Constant)
        and node.args[0].value == "sex"
    )


def _column_read_of_sex(node: ast.AST) -> ast.Attribute | None:
    """The stored column read, when ``node`` is exactly that read and nothing more: the bare
    ``<athlete>.sex``, or its None guard ``<athlete>.sex if <athlete> is not None else None``
    (the same name twice). Returns the attribute; else None.

    The value handed on is the stored value itself, as the season plan's
    ``<profile>.get("sex")`` was before D2. An expression that merely CONTAINS one read is no
    link: ``athlete.sex == "Female"``, ``"F" if athlete.sex in (...) else None``,
    ``classify(athlete.sex)`` or ``athlete.sex.lower()`` would each fork on the value, or
    hand it to a second consumer, at the read site, and a sanctioned link is exempt from
    every other rule."""

    def bare_read(expr: ast.AST) -> ast.Attribute | None:
        if (
            isinstance(expr, ast.Attribute)
            and expr.attr == "sex"
            and isinstance(expr.ctx, ast.Load)
            and isinstance(expr.value, ast.Name)
        ):
            return expr
        return None

    if (read := bare_read(node)) is not None:
        return read
    if not isinstance(node, ast.IfExp):
        return None
    read, test = bare_read(node.body), node.test
    guarded = (
        read is not None
        and isinstance(node.orelse, ast.Constant)
        and node.orelse.value is None
        and isinstance(test, ast.Compare)
        and isinstance(test.left, ast.Name)
        and test.left.id == read.value.id
        and len(test.ops) == 1
        and isinstance(test.ops[0], ast.IsNot)
        and len(test.comparators) == 1
        and isinstance(test.comparators[0], ast.Constant)
        and test.comparators[0].value is None
    )
    return read if guarded else None


def _chain_link(function: ast.AST, kind: str) -> set[int] | None:
    """The ids of the touches one link of a ``LOAD_WEIGHTING_SEX_CHAINS`` chain consists of, when
    ``function`` holds exactly that link and no other touch; else None."""
    touches = {id(node) for node, _ in _sex_touches(function)}
    found: list[set[int]] = []
    if kind == "read":
        for node in ast.walk(function):
            if isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values, strict=True):
                    if not (isinstance(key, ast.Constant) and key.value == "sex"):
                        continue
                    column = _column_read_of_sex(value)
                    if column is not None:
                        found.append({id(key), id(column)})
    elif kind == "hand-off":
        for node in ast.walk(function):
            if not isinstance(node, ast.Call):
                continue
            callee = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", None)
            for kw in node.keywords:
                if callee == "hr_load_model" and kw.arg == "sex" and _is_get_of_sex(kw.value):
                    found.append({id(kw), id(kw.value.args[0])})
    elif kind == "comparison":
        params = [a for a in ast.walk(function.args) if isinstance(a, ast.arg) and a.arg == "sex"]
        compared = {
            id(child)
            for node in ast.walk(function)
            if isinstance(node, ast.Compare)
            for child in ast.walk(node)
            if isinstance(child, ast.Name) and child.id == "sex"
        }
        if len(params) == 1 and len(compared) == 1:
            found.append({id(params[0]), *compared})
    if len(found) != 1 or found[0] != touches:
        return None
    return found[0]


def _life_stage_offences(trees: dict[str, ast.AST]) -> list[str]:
    """``check_life_stage_boundary``'s findings over ``{relative path: parsed module}``."""
    allowed = set(SEX_FIELD_DISPLAY_READERS) | set(SEX_FIELD_WRITERS)
    sanctioned: set[int] = set()
    broken: list[str] = []
    for chain, links in LOAD_WEIGHTING_SEX_CHAINS.items():
        held: set[int] = set()
        missing: list[str] = []
        for rel, qualname, kind in links:
            function = _functions_by_qualname(trees[rel]).get(qualname) if rel in trees else None
            link = _chain_link(function, kind) if function is not None else None
            if link is None:
                missing.append(f"{rel} {qualname} ({kind})")
            else:
                held |= link
        if missing:
            broken.append(f"{chain}: " + ", ".join(missing))  # this chain, whole or nothing
        else:
            sanctioned |= held
    offenders: list[str] = []
    for rel, tree in trees.items():
        dispatch = _sex_dispatch_context(tree) if rel in allowed else set()
        for node, what in _sex_touches(tree):
            if id(node) in sanctioned:
                continue
            if rel not in allowed:
                offenders.append(f"{rel}:{node.lineno}: {what}")
            elif id(node) in dispatch:
                offenders.append(
                    f"{rel}:{node.lineno}: {what} in a DECIDING position "
                    "(compared, matched or used as a key) inside a declared display or writer module"
                )
    if offenders and broken:
        offenders.append(
            "a load-weighting chain (gap 14's 2026-10-02 amendment) does not hold exactly "
            "once, so none of that chain is sanctioned: " + "; ".join(broken)
        )
    return offenders


def check_life_stage_boundary() -> CheckResult:
    """Gap 14 refuses to infer a reproductive-health domain from a demographic.

    Over every module in ``traen/``: outside ``SEX_FIELD_DISPLAY_READERS`` and ``SEX_FIELD_WRITERS``,
    any touch of ``sex`` (an attribute, a ``"sex"`` literal, or a variable, keyword or parameter so
    named) fails; inside them a touch fails in a DECIDING position (compared, matched or used as a
    key), while a bare presence check (``if athlete.sex:``) stays legal. The value is
    ``athletes.sex``; its one writer is the operator's ``traen athlete set-sex``.
    The one exception is ``LOAD_WEIGHTING_SEX_CHAINS``. The HR load
    is Banister's TRIMP, published with a women's and a men's weighting, so the
    stored sex is one input of that one formula, on exactly two chains:

    - the TRANSFORM's: read once from the column (``SyncService._get_athlete_metrics``),
      handed on once (``garmin._load_anchors``' ``hr_load_model`` call, the transform's
      anchors step), compared once (the weighting choice in ``hr_load_model``);
    - the FORECAST's, so an HR-only planned bout scores as the executed side will:
      read once from the column (``zones_view.anchor_snapshot``, the one anchor
      snapshot behind ``resolver_inputs``), handed on once (``estimator._hr_anchored_tss``'s
      ``hr_load_model`` call), compared in the same one comparison.

    It is a load formula's input, never a trigger for questions, domains or
    inferences. Each link must hold exactly once and contain nothing else; each chain is
    sanctioned whole or not at all.
    Why: a demographic is no reason to raise a reproductive-health question; a branch on the stored
    sex would ask a female athlete about menstrual or pelvic symptoms because a field says Female
    (gap 14). Limit: it sees only the field; a name or a sport read the same wrong way is not caught.
    Fix: render the value or test its presence; a new writer, display
    site or formula input is a scope decision for gap 14's spec, not an allowlist entry.
    """
    trees = {_rel(path): parsed(path) for path in _iter_py(_paths.ROOT / "traen")}
    offenders = _life_stage_offences(trees)
    if offenders:
        return CheckResult(
            "life-stage-boundary",
            False,
            "The stored sex (`athletes.sex`) is display-only, except as the one input of the HR "
            "load's weighting. A demographic is no reason to raise a reproductive-health "
            "question:\n"
            + "\n".join(f"  - {o}" for o in sorted(set(offenders)))
            + "\nA DISPLAY surface that needs the value renders it, or checks it is present; "
            "it never compares it. Anything else — a fork on the value, a second formula input, "
            "or a new writer such as a device sync — is a scope decision for gap 14's spec, not "
            "an allowlist entry.",
        )
    return CheckResult(
        "life-stage-boundary",
        True,
        f"`sex` is touched only by its {len(SEX_FIELD_DISPLAY_READERS)} declared display sites and "
        f"its {len(SEX_FIELD_WRITERS)} writer modules (the operator's CLI), which never compare, "
        "match or key on it, and by the two load-weighting chains, the transform's and the "
        "forecast's (one column read and one hand-off each, one shared comparison).",
    )


#: Every audit section a reader compares numbers across: the dated audit's (`WeekAudit`).
#: Each must declare an `exposure_scope`, because the sections genuinely do not share
#: one and a total that combines two kinds of exposure without saying so is
#: issue #268. (The availability section, on the season plan's budget and its own
#: scope, went with that budget in WP29 step 6c.)
AUDIT_SECTION_MODELS = (
    "RampSection",
    "DistributionSection",
    "SpacingSection",
    "RecoverySection",
)
#: The closed vocabulary. Adding a kind of exposure means teaching this
#: check and the published `plan_audit` contract, in that order. The third,
#: `recorded_then_authored`, is the training days in a row's alone (WORKLOG D223).
AUDIT_EXPOSURE_SCOPES = (
    "authored_only",
    "authored_and_commitments",
    "recorded_then_authored",
)


def check_audit_exposure_scope() -> CheckResult:
    """Every audit section says which exposures its numbers are counted over.

    In `traen/analytics/audit/models.py`: (1) `ExposureScope` declares exactly `AUDIT_EXPOSURE_SCOPES`;
    (2) every model in `AUDIT_SECTION_MODELS` has an `exposure_scope` field; (3) so does every section
    model `WeekAudit` holds (what `plan_audit` serves), and `plan_audit`'s published description names
    `exposure_scope`. It does not assert which section is on which scope; the builders' tests do.
    Why: the sections count different exposures (authored sessions, with or without commitments), and a
    total that combines two kinds without saying so misleads its reader.
    Fix: give a new section an `exposure_scope`; a new kind of exposure is taught here first.
    Incident: #268 — one authored ride became eleven exposures in `ramp.session_count`.
    """
    offenders: list[str] = []
    models_rel = "traen/analytics/audit/models.py"
    tree = parsed(_paths.ROOT / models_rel)

    declared_scopes = set()
    for node in walked(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "ExposureScope" for t in node.targets
        ):
            declared_scopes = {
                sub.value for sub in ast.walk(node.value)
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str)
            }
    if declared_scopes != set(AUDIT_EXPOSURE_SCOPES):
        offenders.append(
            f"{models_rel}: ExposureScope declares {sorted(declared_scopes)} where this check "
            f"expects {sorted(AUDIT_EXPOSURE_SCOPES)} — teach the check, then change the type"
        )

    classes = {
        node.name: node for node in walked(tree) if isinstance(node, ast.ClassDef)
    }
    for name in AUDIT_SECTION_MODELS:
        node = classes.get(name)
        if node is None:
            offenders.append(f"{models_rel}: {name} is gone — teach this check where it went")
            continue
        fields = {
            target.target.id
            for target in node.body
            if isinstance(target, ast.AnnAssign) and isinstance(target.target, ast.Name)
        }
        if "exposure_scope" not in fields:
            offenders.append(
                f"{models_rel}: {name} declares no exposure_scope — its totals then combine "
                "authored sessions and standing commitments without saying which, which is "
                "issue #268"
            )

    from pydantic import BaseModel

    from traen.analytics.audit.models import WeekAudit
    from traen.app import tools
    from traen.app.mcp.toolspec import description_for

    for name, field in WeekAudit.model_fields.items():
        model = field.annotation
        if isinstance(model, type) and issubclass(model, BaseModel) and "exposure_scope" not in model.model_fields:
            offenders.append(
                f"{models_rel}: WeekAudit.{name} ({model.__name__}) is served by plan_audit with no "
                "exposure_scope — a number in the payload whose basis it does not name"
            )
    if "exposure_scope" not in description_for(tools.plan_audit):
        offenders.append(
            "traen/app/tools/plan.py: plan_audit's published description no longer points at "
            "exposure_scope — the payload's label is how the reader tells the sections' scopes apart"
        )

    if offenders:
        return CheckResult(
            "audit-exposure-scope",
            False,
            "An audit number whose exposure basis is invisible (issue #268):\n"
            + "\n".join(f"  - {o}" for o in dict.fromkeys(offenders)),
        )
    return CheckResult(
        "audit-exposure-scope",
        True,
        f"All {len(AUDIT_SECTION_MODELS)} audit sections declare an exposure_scope from the "
        f"{len(AUDIT_EXPOSURE_SCOPES)}-member vocabulary, and every section plan_audit serves carries its own.",
    )

#: The one function that may take the past/done override, and the module it lives in.
PAST_DONE_OVERRIDE_OWNER = ("traen/coach/write/put.py", "put_sessions")
#: The keyword itself.
PAST_DONE_OVERRIDE = "allow_past_or_done"
#: The core session write, which takes the override and the brief check.
SESSION_WRITE_MODULE = "traen.coach.write"
SESSION_WRITE = "put_sessions"
#: The guard's wrapper in the write package and its own override, which only the owner forwards.
PAST_DONE_GUARD = ("traen/coach/write/txn.py", "guard_past_or_done", "allow")


def _session_write_calls(tree: ast.AST, package: list[str], name: str = SESSION_WRITE) -> list[ast.Call]:
    """Each call in ``tree`` of ``name`` from the write package (the core session write by default):
    by a name an import of it binds (from the package or a module of it, a relative import resolved
    against ``package``), or as an attribute (``write.put_sessions``)."""
    names = {
        alias.asname or alias.name
        for node in walked(tree)
        if isinstance(node, ast.ImportFrom)
        and _matches(resolve_from(node, package) or "", SESSION_WRITE_MODULE)
        for alias in node.names if alias.name == name
    }
    return [
        node for node in walked(tree)
        if isinstance(node, ast.Call) and (
            (isinstance(node.func, ast.Name) and node.func.id in names)
            or (isinstance(node.func, ast.Attribute) and node.func.attr == name))
    ]


def check_past_done_override() -> CheckResult:
    """Nothing in the product or its scripts can get past the past/done guard.

    Under `traen/` and `scripts/`: (1) the only function with an `allow_past_or_done` parameter is
    `put_sessions` in `traen/coach/write/put.py`; (2) no call passes `allow_past_or_done=` at all, no code
    holds the string `"allow_past_or_done"` (a `**{...}` or a kwargs dict) and no call of `put_sessions`
    unpacks `**` keywords, so no command, tool, route or script lifts the guard; (3) every call of the
    guard's wrapper (`guard_past_or_done` in `traen/coach/write/txn.py`, which must still take `allow`)
    names `allow=`, as `False`, or as `allow_past_or_done` inside `put_sessions`, so no other function
    forwards a way past it. The test suite's seeds pass it, from `tests/`, to write a history on record;
    that is outside this scan on purpose.
    Why: a session dated before the athlete's today, or one already matched to an activity, is the record
    of what was planned against what was done (`traen/coach/past_guard.py`). The `traen plan` group's
    `--allow-past-or-done` was the operator's way past it, and it went with the group (WP29 step 6c);
    a new parameter or a new caller would bring a way past the guard back without anyone deciding to.
    Fix: correct a past session's record by a reviewed change, not by a new override.
    """
    owner_rel, owner_name = PAST_DONE_OVERRIDE_OWNER
    guard_rel, guard_name, guard_kw = PAST_DONE_GUARD
    offenders: list[str] = []
    owner_found = guard_found = False
    for root in (_paths.TRAEN, _paths.ROOT / "scripts"):
        for path in _iter_py(root):
            rel = _rel(path).replace("\\", "/")
            if rel.startswith("scripts/harness/"):
                continue  # the harness names the keyword to look for it
            tree = parsed(path)
            package = _package_of(path)
            offenders += [f"{rel}:{call.lineno} calls {SESSION_WRITE} with ** keywords, which cannot be read"
                          for call in _session_write_calls(tree, package)
                          if any(kw.arg is None for kw in call.keywords)]
            in_owner = {
                id(inner) for node in walked(tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and (rel, node.name) == PAST_DONE_OVERRIDE_OWNER
                for inner in ast.walk(node)
            }
            for call in _session_write_calls(tree, package, guard_name):
                allow = next((kw.value for kw in call.keywords if kw.arg == guard_kw), None)
                forwarded = isinstance(allow, ast.Name) and allow.id == PAST_DONE_OVERRIDE and id(call) in in_owner
                if not (isinstance(allow, ast.Constant) and allow.value is False) and not forwarded:
                    offenders.append(
                        f"{rel}:{call.lineno} calls {guard_name}() with {guard_kw}= other than False — only "
                        f"{owner_name} forwards the seeds' {PAST_DONE_OVERRIDE}"
                    )
            for node in walked(tree):
                if isinstance(node, ast.Constant) and node.value == PAST_DONE_OVERRIDE:
                    offenders.append(f"{rel}:{node.lineno} holds the string {PAST_DONE_OVERRIDE!r} — a way to pass it")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    params = [a.arg for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)]
                    guard_found |= (rel, node.name) == (guard_rel, guard_name) and guard_kw in params
                    if PAST_DONE_OVERRIDE in params:
                        if (rel, node.name) == PAST_DONE_OVERRIDE_OWNER:
                            owner_found = True
                        else:
                            offenders.append(
                                f"{rel}:{node.lineno} {node.name}() takes {PAST_DONE_OVERRIDE} — only "
                                f"{owner_name} in {owner_rel} may"
                            )
                elif isinstance(node, ast.Call) and any(kw.arg == PAST_DONE_OVERRIDE for kw in node.keywords):
                    offenders.append(
                        f"{rel}:{node.lineno} passes {PAST_DONE_OVERRIDE}= — nothing outside the tests may"
                    )
    if not guard_found:
        offenders.append(f"{guard_rel}: {guard_name} no longer takes {guard_kw} — teach this check the guard's seam")
    if not owner_found:
        offenders.append(
            f"{owner_rel}: {owner_name} no longer takes {PAST_DONE_OVERRIDE} — the seeds' one seam moved; "
            "teach this check where it went"
        )
    if offenders:
        return CheckResult(
            "past-done-override",
            False,
            "A way past the past/done guard outside the test suite:\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "past-done-override",
        True,
        f"Only {owner_name} takes {PAST_DONE_OVERRIDE}, nothing under traen/ or scripts/ passes it, and only "
        f"{owner_name} forwards it to {guard_name}.",
    )


#: The lock every writer of an activity's plan link takes (its docstring is the rule).
PLAN_LINK_LOCK = "lock_plan_week"
#: The modules where an activity's stored plan link may be assigned, and why each may.
PLAN_LINK_WRITERS = {
    "traen/sync/plan_match.py": "the match, and a self-report's own preset session",
    "traen/sync/strength_capture.py": "a superseded self-report's link, carried onto its recording",
    "traen/analytics/week.py": "the week summary's read model, an activity entry that is never stored",
}
#: Each step that writes the link or leads to one that does, and the only functions that call it:
#: all of them run inside a transform or a supersession verdict, after its week lock.
PLAN_LINK_CALLERS = {
    "keep_preset_link": {("traen/sync/service.py", "_transform_raw")},
    "match_and_score_adherence": {("traen/sync/service.py", "_match_and_score_adherence")},
    "_match_and_score_adherence": {("traen/sync/service.py", "_transform_raw")},
    "apply_strength_capture": {
        ("traen/sync/supersede.py", "_carry_onto_recording"),
        ("traen/sync/strength_capture.py", "restore_superseded_strength_capture"),
        ("traen/sync/session_reports.py", "_take_kept_sets"),
    },
    "_carry_onto_recording": {("traen/sync/supersede.py", "supersede_overlapping_manual")},
    "supersede_overlapping_manual": {
        ("traen/sync/service.py", "_transform_raw"), ("traen/sync/service.py", "_judge_after_pass"),
    },
    "restore_superseded_strength_capture": {("traen/sync/service.py", "_transform_raw")},
    "_take_kept_sets": {("traen/sync/session_reports.py", "_attach_waiting_report")},
    "_attach_waiting_report": {("traen/sync/session_reports.py", "pick_up_detached_report")},
    "pick_up_detached_report": {("traen/sync/service.py", "_transform_raw")},
}
#: (module, function, the call the week lock precedes, whether the lock must sit outside every
#: ``try`` of the function): the match and the tick before their plan read, the match's outside its
#: best-effort ``try``; the supersession verdict before it judges; and the writers that hold a
#: self-report's rows before its transform, which take its week first (the lock order).
PLAN_LINK_LOCKS = (
    ("traen/sync/plan_match.py", "match_and_score_adherence", "prescribed_sessions_in", True),
    ("traen/sync/service.py", "_judge_after_pass", "supersede_overlapping_manual", False),
    ("traen/sync/service.py", "_transform_unprocessed", "_transform_raw", False),
    ("traen/sync/manual.py", "materialize_completion", "find_plan_session", False),
    ("traen/sync/manual.py", "refreeze_strength_plan_loads", "transform_one", False),
    ("traen/interactions/session_report_write.py", "put_session_report", "carried_words", False),
    ("traen/sync/activity_flags.py", "_lock", "execute", False),
)
#: In the transform, the match (which takes the lock) comes before every later step that carries a link.
PLAN_LINK_MATCH_FIRST = (
    "traen/sync/service.py", "_transform_raw", "_match_and_score_adherence",
    ("restore_superseded_strength_capture", "supersede_overlapping_manual", "pick_up_detached_report"),
)


def check_plan_link_week_lock() -> CheckResult:
    """An activity's link to a planned session is decided under that session's week lock.

    Structural, under `traen/`: (1) the stored link is assigned (`<x>.planned_session_id = ...`, or a
    `planned_session_id=` keyword to `ActivityResult(...)` or `.values(...)`) only in the modules of
    `PLAN_LINK_WRITERS`; (2) each step that writes it, or leads to one that does, is called only from the
    functions `PLAN_LINK_CALLERS` names; (3) each function of `PLAN_LINK_LOCKS` calls `lock_plan_week`
    before the call it names, the match's outside its `try`; (4) in `SyncService._transform_raw` the match
    comes before the steps that carry a link. Name-based: a call is read by the name it calls.
    Why: a plan write locks the week, runs the past/done guard and commits (`traen/coach/past_guard.py`);
    a link committed between its guard and its commit let it change a done session (WORKLOG D266). Fix:
    decide a new link inside the transform, after the match, or take `lock_plan_week` first and read its
    docstring (the rule, the order, the bound); then teach this check the new step. The behaviour is proved in
    `tests/traen/test_plan_match_week_lock.py`.
    """
    offenders: list[str] = []
    trees = {_rel(path): parsed(path) for path in _iter_py(_paths.TRAEN)}

    def _callee(call: ast.Call) -> str | None:
        if isinstance(call.func, ast.Name):
            return call.func.id
        if isinstance(call.func, ast.Attribute):
            return call.func.attr
        return None

    def _functions(tree: ast.AST) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
        return [node for node in walked(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]

    for rel, tree in trees.items():
        for node in walked(tree):
            targets = (
                node.targets if isinstance(node, ast.Assign)
                else [node.target] if isinstance(node, (ast.AugAssign, ast.AnnAssign)) else []
            )
            assigned = any(isinstance(t, ast.Attribute) and t.attr == "planned_session_id" for t in targets)
            passed = isinstance(node, ast.Call) and _callee(node) in {"ActivityResult", "values"} and any(
                kw.arg == "planned_session_id" for kw in node.keywords
            )
            if (assigned or passed) and rel not in PLAN_LINK_WRITERS:
                offenders.append(
                    f"{rel}:{node.lineno} writes an activity's planned_session_id outside "
                    f"{', '.join(sorted(PLAN_LINK_WRITERS))}"
                )
        # The innermost function that holds each call is its caller.
        for function in _functions(tree):
            nested = {id(inner) for child in _functions(function) if child is not function for inner in ast.walk(child)}
            for call in ast.walk(function):
                if not isinstance(call, ast.Call) or id(call) in nested:
                    continue
                allowed = PLAN_LINK_CALLERS.get(_callee(call) or "")
                if allowed is not None and (rel, function.name) not in allowed:
                    offenders.append(
                        f"{rel}:{call.lineno} {function.name}() calls {_callee(call)}(), which decides an "
                        "activity's plan link — only " + ", ".join(sorted(f"{m}:{f}" for m, f in allowed)) + " may"
                    )

    def _calls(rel: str, name: str) -> tuple[ast.AST | None, list[ast.Call]]:
        function = next((f for f in _functions(trees.get(rel, ast.Module(body=[]))) if f.name == name), None)
        if function is None:
            offenders.append(f"{rel} no longer defines {name}() — teach this check where it went")
            return None, []
        return function, sorted((c for c in ast.walk(function) if isinstance(c, ast.Call)), key=lambda c: c.lineno)

    for rel, name, target, outside_try in PLAN_LINK_LOCKS:
        function, calls = _calls(rel, name)
        if function is None:
            continue
        locks = [c.lineno for c in calls if _callee(c) == PLAN_LINK_LOCK]
        steps = [c.lineno for c in calls if _callee(c) == target]
        if not steps:
            offenders.append(f"{rel}:{name}() no longer calls {target}() — teach this check what it guards")
        elif not locks or min(locks) > min(steps):
            offenders.append(f"{rel}:{name}() calls {target}() before it takes {PLAN_LINK_LOCK}()")
        if outside_try and locks:
            in_try = {id(n) for t in ast.walk(function) if isinstance(t, ast.Try) for n in ast.walk(t)}
            if any(id(c) in in_try for c in calls if _callee(c) == PLAN_LINK_LOCK):
                offenders.append(
                    f"{rel}:{name}() takes {PLAN_LINK_LOCK}() inside a try — a wait that runs out must fail the "
                    "transform, not vanish into a best-effort step"
                )

    rel, name, first, later = PLAN_LINK_MATCH_FIRST
    function, calls = _calls(rel, name)
    if function is not None:
        match = [c.lineno for c in calls if _callee(c) == first]
        offenders += [
            f"{rel}:{name}() calls {_callee(c)}() before {first}(), which takes the week lock"
            for c in calls if _callee(c) in later and (not match or c.lineno < min(match))
        ]

    if offenders:
        return CheckResult(
            "plan-link-week-lock",
            False,
            "An activity's plan link decided outside its week lock (the past/done guard's race):\n"
            + "\n".join(f"  - {o}" for o in dict.fromkeys(offenders)),
        )
    return CheckResult(
        "plan-link-week-lock",
        True,
        f"The plan link is written in {len(PLAN_LINK_WRITERS)} modules, by steps called only after the match "
        f"or a {PLAN_LINK_LOCK}() taken first.",
    )


#: The plan store's write, and the keywords every caller of it passes: the brief token's two marks.
ITEM_WRITE_MODULE = "traen/coach/items/write.py"
ITEM_WRITE = "put_items"
ITEM_WRITE_STAMPS = ("expected_stamp", "expected_inputs")
SESSION_WRITE_STAMP = "check_brief"


def check_item_write_stamp() -> CheckResult:
    """Every caller of the plan store's write, and of the session write, passes the brief's marks.

    Under `traen/` and `scripts/`, outside the harness and the defining module
    (`traen/coach/items/write.py`): every call of `put_items`, by that name, an import alias or an
    attribute, passes `expected_stamp=` and `expected_inputs=` (`ITEM_WRITE_STAMPS`) by keyword, each
    with a value that holds no literal `None` (a `**kwargs` does not count); no code refers to
    `put_items` without calling it (handed on, bound, or named to `getattr`), since that call could
    not be read; and at least one caller exists. Every
    call of the core session write (`traen.coach.write.put_sessions`, imported from the package or a
    module of it, relatively too, or read off its module) passes `check_brief=`, the same comparison
    handed in, with no literal `None` (WORKLOG D150: compared before the write instead, an item write
    landed between and the session was written on a stale brief).
    Why: `expected_stamp=None` or `expected_inputs=None` skips a comparison under the athlete's item
    lock, so a published write would land against a plan, or past an athlete's input, its author
    never read (read before write, P4 A.2 and A.7; WORKLOG D200). None is for the test seeds and the
    core's own tests, which live in `tests/`, outside this scan.
    Fix: take the marks from the brief token (`traen.app.tools.plan_gate.signed_marks`) and pass both.
    Not seen: a mark variable that is None at run time (the gate returns two ints or raises).
    """
    name = "item-write-stamp"
    offenders: list[str] = []
    callers = 0
    for root in (_paths.TRAEN, _paths.ROOT / "scripts"):
        for path in _iter_py(root):
            rel = _rel(path).replace("\\", "/")
            if rel == ITEM_WRITE_MODULE or rel.startswith("scripts/harness/"):
                continue
            tree = parsed(path)
            for call in _session_write_calls(tree, _package_of(path)):
                check = next((kw.value for kw in call.keywords if kw.arg == SESSION_WRITE_STAMP), None)
                if check is None or any(isinstance(n, ast.Constant) and n.value is None for n in ast.walk(check)):
                    offenders.append(f"{rel}:{call.lineno} calls {SESSION_WRITE} without {SESSION_WRITE_STAMP}")
            names = {
                alias.asname or alias.name
                for node in walked(tree) if isinstance(node, ast.ImportFrom)
                for alias in node.names if alias.name == ITEM_WRITE
            }

            def is_write(node: ast.AST) -> bool:
                return (isinstance(node, ast.Name) and node.id in names) or (
                    isinstance(node, ast.Attribute) and node.attr == ITEM_WRITE
                )

            called: set[int] = set()
            for node in walked(tree):
                if not isinstance(node, ast.Call) or not is_write(node.func):
                    continue
                callers += 1
                called.add(id(node.func))
                for keyword in ITEM_WRITE_STAMPS:
                    stamp = next((kw.value for kw in node.keywords if kw.arg == keyword), None)
                    if stamp is None:
                        offenders.append(f"{rel}:{node.lineno} calls {ITEM_WRITE} without {keyword}")
                    elif any(isinstance(part, ast.Constant) and part.value is None for part in ast.walk(stamp)):
                        offenders.append(f"{rel}:{node.lineno} passes an {keyword} that can be None")
            for node in walked(tree):
                # A string naming it counts only as ``getattr``'s argument: the formats' Reader
                # markers name the write as text too.
                named = isinstance(node, ast.Call) and getattr(node.func, "id", None) == "getattr" and any(
                    isinstance(arg, ast.Constant) and arg.value == ITEM_WRITE for arg in node.args)
                if named or (id(node) not in called and is_write(node)):
                    offenders.append(f"{rel}:{node.lineno} refers to {ITEM_WRITE} without calling it")
    if not callers:
        offenders.append(f"no caller of {ITEM_WRITE} found: the seam moved; teach this check where it went")
    if offenders:
        return CheckResult(
            name,
            False,
            "A plan-item write past the brief's marks:\n" + "\n".join(f"  - {o}" for o in offenders),
        )
    marks = " and ".join(ITEM_WRITE_STAMPS)
    return CheckResult(name, True, f"Every caller of {ITEM_WRITE} ({callers}) passes {marks}, "
                                   f"every caller of {SESSION_WRITE} {SESSION_WRITE_STAMP}.")


#: The writers of the athlete's input in the app, by module, and the one call each makes: the input
#: log's note (WORKLOG D200). ``_existing_completion`` is the upgrade a capture on a ticked session takes.
INPUT_WRITERS = {
    "traen/interactions/store.py": ("record_check_in_answer", "add_comment"),
    "traen/interactions/session_report_write.py": ("put_session_report",),
    "traen/sync/manual.py": ("log_manual_activity", "remove_completion", "_existing_completion"),
}
INPUT_LOG_MODULE = "traen/interactions/input_log.py"
INPUT_NOTE = "note_input"


def _names_the_note(node: ast.AST) -> bool:
    return (isinstance(node, ast.Name) and node.id == INPUT_NOTE) or (
        isinstance(node, ast.Attribute) and node.attr == INPUT_NOTE)


def check_athlete_input_noted() -> CheckResult:
    """Every writer of the athlete's input in the app notes it, and nothing else does.

    Each function `INPUT_WRITERS` names is defined at module level in its module and calls
    `note_input` (`traen.interactions.input_log`) in its own body, by that name or as an attribute.
    No other code under `traen/` names `note_input`, an import included, but the input log, which
    defines it, and those functions.
    Why: the brief token signs the count of `athlete_inputs` rows, and both plan writes compare it
    under the athlete's item lock (WORKLOG D200). A writer that stops noting lets a plan write pass
    against a brief that never saw the athlete's answer, comment, report, tick or un-tick; a stray
    note, a tool's above all, would make what the athlete's Claude records itself stale its own brief.
    Fix: call `note_input` in the writer, gated by its surface (`input_log.APP`), as its last write; a
    new writer of the athlete's input joins `INPUT_WRITERS`, and a moved one is updated there.
    Not seen: whether every branch reaches the call (`tests/traen/app/test_brief_input_mark.py`
    drives each kind through the dashboard, and each recording through the tools).
    """
    name = "athlete-input-noted"
    offenders: list[str] = []
    for rel, writers in INPUT_WRITERS.items():
        path = _paths.ROOT / rel
        if not path.exists():
            offenders.append(f"{rel} is gone: teach this check where its writers went")
            continue
        defined = {node.name: node for node in parsed(path).body if isinstance(node, ast.FunctionDef)}
        for writer in writers:
            function = defined.get(writer)
            if function is None:
                offenders.append(f"{rel} no longer defines {writer}: teach this check where it went")
            elif not any(isinstance(node, ast.Call) and _names_the_note(node.func) for node in ast.walk(function)):
                offenders.append(f"{rel}:{function.lineno} {writer} does not call {INPUT_NOTE}")
    for path in _iter_py(_paths.TRAEN):
        rel = _rel(path).replace("\\", "/")
        if rel == INPUT_LOG_MODULE:
            continue
        tree = parsed(path)
        allowed: set[int] = set()
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in INPUT_WRITERS.get(rel, ()):
                allowed |= {id(inner) for inner in ast.walk(node)}
        for node in walked(tree):
            imported = isinstance(node, ast.ImportFrom) and any(alias.name == INPUT_NOTE for alias in node.names)
            if imported and rel in INPUT_WRITERS:
                continue
            if (imported or _names_the_note(node)) and id(node) not in allowed:
                offenders.append(f"{rel}:{node.lineno} names {INPUT_NOTE} outside the writers of the athlete's input")
    if offenders:
        return CheckResult(name, False, "The athlete-input mark, written past its writers:\n"
                           + "\n".join(f"  - {o}" for o in offenders))
    writers = sum(len(names) for names in INPUT_WRITERS.values())
    return CheckResult(name, True, f"Each of the {writers} writers of the athlete's input calls {INPUT_NOTE}, "
                                   "and nothing else names it.")


#: The audit's pure assembler. A module under ``traen/`` that names it is the audit's DB-backed
#: entry (``traen/coach/audit_read.py``, above the analytics since code-quality piece 13), and
#: ``check_audit_has_no_acwr`` reads it with the package.
AUDIT_ASSEMBLER = "assemble_dated_audit"
#: The load model, whose ATL over CTL is the ACWR: the audit imports it in no form.
AUDIT_LOAD_MODULE = "traen.analytics.load"
#: The session write's answer, which renders the audit's figures as its dose (WORKLOG D198): read
#: with the audit, and held to two rules more (``check_audit_has_no_acwr``).
DOSE_RENDERER = "traen/coach/dose.py"
#: The spellings of a ratio against a baseline, the one list: the acute:chronic ratio under each name it
#: has had (``acwr``; ``chronic_ratio``, the name it came back under in #425; ``acute_chronic``,
#: ``chronic_ramp``; E-S35), the planned week over the one before (``wow_ratio``, ``ramp_pct``; E-S20) and
#: a period's load over the one before (``load_change_pct``). None has support as more than a description,
#: and a printed ratio invites a threshold, so no tool prints one (WORKLOG D227).
RATIO_NAMES = ("acwr", "chronic_ratio", "acute_chronic", "chronic_ramp", "wow_ratio", "ramp_pct", "load_change_pct")
#: Any of :data:`RATIO_NAMES` inside a name or a string: no name and no string (a dump's key, a ``getattr``)
#: in the audit's code, the dose or :data:`RATIO_FIELD_MODULES` may spell one.
RATIO_FIELD = re.compile("|".join(RATIO_NAMES), re.IGNORECASE)
#: The code that builds ``training_load``'s and ``training_forecast``'s outputs, a file or a package (read
#: with its subpackages): each must exist, so a move cannot take it out of the rule.
RATIO_FIELD_MODULES = (
    "traen/analytics/load.py", "traen/analytics/forecast", "traen/coach/forecast_read.py", "traen/app/tools/reads.py",
)
#: A name, attribute or string that names a CTL or an ATL as a word of its own (``ctl``, ``seed.atl``,
#: ``fx_ctl``, ``row["ctl"]``; not ``exactly``): divided, or divided by, in :data:`RATIO_FIELD_MODULES` it
#: is the acute:chronic ratio, or TSB as a share of CTL, under a name no list holds.
CURVE_OPERAND = re.compile(r"(?:^|_)(?:ctl|atl)(?:_|$)", re.IGNORECASE)
#: A 28-day or previous-week figure: a dose figure divided by one, or one divided by anything, is a
#: ratio against a baseline (E-S35, E-S20). The second form catches the dose's two difference columns,
#: ``vs_prev_week_min`` and ``vs_avg_28d_min`` (item 1b, WORKLOG D201), turned back into a percentage
#: (``vs_avg_28d / avg``). The run spike divides by the 30-day longest, which this misses.
DOSE_BASELINE_OPERAND = re.compile(r"28d|weekly_avg|baseline_weekly|prev_week|wow", re.IGNORECASE)
#: The dose renderer's functions that compute or print a difference against a baseline (D201): no
#: division in any form may stand in them, whatever its operands are named, so a difference cannot
#: turn back into a percentage under a neutral name (``(planned - other) * 100 / other``). Each must
#: exist: a renamed one would leave the rule.
DOSE_DIFFERENCE_FUNCTIONS = ("_less", "_signed", "_sport_row", "_sport_change")


def _named(node: ast.AST) -> list[str]:
    """Every name and attribute an expression reads."""
    return [n.id if isinstance(n, ast.Name) else n.attr for n in ast.walk(node)
            if isinstance(n, (ast.Name, ast.Attribute))]


def _dose_offenders(path: Path, rel: str) -> list[str]:
    """The dose renderer's rules more: no division by or of a 28-day or previous-week figure
    (:data:`DOSE_BASELINE_OPERAND`), and no division at all in :data:`DOSE_DIFFERENCE_FUNCTIONS`, each
    of which must exist, so a difference column stays a subtraction."""
    offenders: list[str] = []
    tree = parsed(path)
    functions = {node.name: node for node in walked(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for name in DOSE_DIFFERENCE_FUNCTIONS:
        if name not in functions:
            offenders.append(f"{rel}: no function {name}, one of the dose's difference functions; teach this check "
                             "where it went")
            continue
        for node in ast.walk(functions[name]):
            if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.FloorDiv)):
                offenders.append(f"{rel}:{node.lineno}: divides {ast.unparse(node.left)} by "
                                 f"{ast.unparse(node.right)} in {name}, a difference function")
            elif isinstance(node, ast.AugAssign) and isinstance(node.op, (ast.Div, ast.FloorDiv)):
                offenders.append(f"{rel}:{node.lineno}: divides {ast.unparse(node.target)} by "
                                 f"{ast.unparse(node.value)} in {name}, a difference function")
    for node in walked(tree):
        operands = None
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.FloorDiv)):
            operands = node.left, node.right
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, (ast.Div, ast.FloorDiv)):
            operands = node.target, node.value
        if operands is not None and any(DOSE_BASELINE_OPERAND.search(n) for o in operands for n in _named(o)):
            offenders.append(f"{rel}:{node.lineno}: divides {ast.unparse(operands[0])} by {ast.unparse(operands[1])}")
    return offenders


def _ratio_field_offenders(path: Path, rel: str) -> list[str]:
    """Every name, attribute, argument, keyword, definition, import or string in ``path`` that spells a
    :data:`RATIO_FIELD`; a docstring may name one, to say why it is absent."""
    tree = parsed(path)
    prose = docstring_nodes(tree)
    offenders: list[str] = []
    for node in walked(tree):
        names: list[str] = []
        if isinstance(node, ast.Name):
            names.append(node.id)
        elif isinstance(node, ast.Attribute):
            names.append(node.attr)
        elif isinstance(node, ast.arg):
            names.append(node.arg)
        elif isinstance(node, ast.keyword) and node.arg:
            names.append(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names += [alias.asname or alias.name for alias in node.names]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose:
            names.append(node.value)
        offenders += [f"{rel}:{node.lineno}: {name}" for name in names if RATIO_FIELD.search(name)]
    return offenders


def _curve_division_offenders(path: Path, rel: str) -> list[str]:
    """Every ``/`` or ``//`` in ``path``, augmented too, with an operand that names a CTL or an ATL
    (:data:`CURVE_OPERAND`, in a name, an attribute or a string such as a row's key)."""
    offenders: list[str] = []
    for node in walked(parsed(path)):
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.FloorDiv)):
            operands = node.left, node.right
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, (ast.Div, ast.FloorDiv)):
            operands = node.target, node.value
        else:
            continue
        words = [n for o in operands for n in _named(o)] + [
            c.value for o in operands for c in ast.walk(o) if isinstance(c, ast.Constant) and isinstance(c.value, str)
        ]
        if any(CURVE_OPERAND.search(word) for word in words):
            offenders.append(f"{rel}:{node.lineno}: divides {ast.unparse(operands[0])} by "
                             f"{ast.unparse(operands[1])}, a CTL or an ATL")
    return offenders


def _ratio_field_paths() -> tuple[list[Path], list[str]]:
    """The files of :data:`RATIO_FIELD_MODULES`, a package's subpackages included, and a finding for
    each one that is gone."""
    files: list[Path] = []
    missing: list[str] = []
    for rel in RATIO_FIELD_MODULES:
        path = _paths.ROOT / rel
        if path.is_dir():
            files += sorted(path.rglob("*.py"))
        elif path.is_file():
            files.append(path)
        else:
            missing.append(f"{rel} is missing: it builds a load tool's output; teach this check where it went")
    return files, missing


def _audit_entries(package: Path) -> list[Path]:
    """Every module under ``traen/`` outside ``package`` that names :data:`AUDIT_ASSEMBLER` in code: imports
    it, or reads it off its module (``dated.assemble_dated_audit``)."""
    entries: list[Path] = []
    for path in _iter_py(_paths.TRAEN):
        if path.is_relative_to(package) or AUDIT_ASSEMBLER not in path.read_text(encoding="utf-8"):
            continue
        if any(
            (isinstance(node, ast.alias) and node.name == AUDIT_ASSEMBLER)
            or (isinstance(node, ast.Name) and node.id == AUDIT_ASSEMBLER)
            or (isinstance(node, ast.Attribute) and node.attr == AUDIT_ASSEMBLER)
            for node in walked(parsed(path))
        ):
            entries.append(path)
    return entries


def check_audit_has_no_acwr(package: Path | None = None) -> CheckResult:
    """The plan audit computes no acute:chronic workload ratio (the agent design's G5, card 14), and no
    tool prints a ratio against a baseline (WORKLOG D227).

    The ratio lacks causal support and is statistically flawed (Impellizzeri et al. 2020, 2021); in a
    5,200-runner cohort a single run more than 10 % longer than the longest of the last 30 days raised
    the injury rate while the week-to-week ratio did not (Frandsen et al. 2025). So the audit keeps the running spike
    check and shows the 28-day average and the week before only as numbers. This reads the audit's code,
    `traen/analytics/audit/` and every module under `traen/` that names its assembler `AUDIT_ASSEMBLER` in
    code (its DB-backed entry, `traen/coach/audit_read.py`), and fails on an import of
    `traen.analytics.load` (whose ATL over CTL is the ACWR) in any form (`import`, `from traen.analytics
    import load`, a relative import; `import_targets`), or a `FlagCode` value naming a ratio. It fails too
    when no module outside the package names the assembler: the entry was renamed or moved, and would
    have left the guard (code-quality piece 13). It reads the session write's dose renderer too
    (`DOSE_RENDERER`, which shows the audit's figures to the model after every write, WORKLOG D198)
    under the same rules and two more (`_dose_offenders`): no division by or of a 28-day or
    previous-week figure, so planned ÷ the week before (E-S20) and planned ÷ 28-day average (E-S35)
    never reach the write's answer, and its two difference columns (planned minus each, D201) stay
    subtractions (E-S193): any division inside the functions that compute them
    (`DOSE_DIFFERENCE_FUNCTIONS`) fails, whatever its operands are named, and so does one of them gone
    missing; the run spike, over the 30-day longest, is the one percentage there. A missing renderer
    fails too. Then no ratio name (`RATIO_NAMES`: the acute:chronic ratio under each of its names, and
    `wow_ratio`, `ramp_pct` and `load_change_pct`, which `plan_audit`, `training_forecast` and
    `training_load` printed until 2026-12-09) may be spelled as a name or a string, a docstring
    excepted, in the audit's code, the dose or the code that builds `training_load` and
    `training_forecast` (`RATIO_FIELD_MODULES`, each of which must exist, a package read with its
    subpackages; `_ratio_field_offenders`). Last, the load tools' code, which holds the CTL and ATL, may
    divide neither by nor into one (`CURVE_OPERAND`, `_curve_division_offenders`): the ratio under a new
    name. Comments and docstrings may say why a ratio is absent. Fix: drop the ratio, or teach the check
    where the entry, the renderer or the module went. `package` is for tests.
    Incident: 2026-09-28, #425 — removed after it had come back as `chronic_ratio` under another name.
    """
    package = package or _paths.ROOT / "traen" / "analytics" / "audit"
    audit = sorted(package.rglob("*.py"))
    offenders: list[str] = []
    entries = _audit_entries(package)
    if not entries:
        offenders.append(
            f"no module under traen/ names {AUDIT_ASSEMBLER}: the audit's DB-backed entry moved or was "
            "renamed; teach this check where it went"
        )
    dose = _paths.ROOT / DOSE_RENDERER
    if dose.is_file():
        offenders += _dose_offenders(dose, DOSE_RENDERER)
        entries.append(dose)
    else:
        offenders.append(f"{DOSE_RENDERER} is missing: the dose renderer moved or was renamed; teach this check "
                         "where it went")
    for path in [*audit, *entries]:
        under_root = path.is_relative_to(_paths.ROOT)
        rel = path.relative_to(_paths.ROOT).as_posix() if under_root else path.name
        own_package = _package_of(path) if under_root else []
        for node in walked(parsed(path)):
            if isinstance(node, (ast.Import, ast.ImportFrom)) and any(
                    _matches(target, AUDIT_LOAD_MODULE) for target in import_targets(node, own_package)):
                offenders.append(f"{rel}:{node.lineno}: imports {AUDIT_LOAD_MODULE}")
            if (
                isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "FlagCode" for t in node.targets)
            ):
                offenders += [
                    f"{rel}:{node.lineno}: flag code {c.value}"
                    for c in ast.walk(node.value)
                    if isinstance(c, ast.Constant) and isinstance(c.value, str)
                    and (RATIO_FIELD.search(c.value) or "RATIO" in c.value)
                ]
    load_tools, missing = _ratio_field_paths()
    offenders += missing
    for path in [*audit, *entries, *load_tools]:
        rel = path.relative_to(_paths.ROOT).as_posix() if path.is_relative_to(_paths.ROOT) else path.name
        offenders += _ratio_field_offenders(path, rel)
    for path in load_tools:
        offenders += _curve_division_offenders(path, path.relative_to(_paths.ROOT).as_posix())
    if offenders:
        return CheckResult(
            "audit-no-acwr", False,
            "a ratio against a baseline is back in the plan audit or a load tool; the audit keeps the running "
            "spike check, and the 28-day average and the week before are numbers only:\n"
            + "\n".join(f"  - {o}" for o in dict.fromkeys(offenders)),
        )
    return CheckResult(
        "audit-no-acwr", True,
        "the plan audit computes no acute:chronic ratio and imports no load model (traen/analytics/audit/, "
        + ", ".join(_rel(path) for path in entries) + "), and no ratio field is spelled there or in "
        + ", ".join(RATIO_FIELD_MODULES) + ", where no CTL or ATL is divided.",
    )


#: What the overview brief (``athlete_overview``) must never read (owner decision, 2026-10-09): it is
#: MEASURED data and what the system derives from it. The wiki and its claims, the
#: declared profile, goals, blocks, availability and commitments (``coach_models`` holds
#: ``plan_macro``; ``commitment_models``), the plan and its loaders, the athlete's own
#: words (answers, comments, post-session reports, health screens, illness and injury
#: records) and the coach's own records (logs, decisions, beliefs, routine runs, chat,
#: costs) are all out. `traen.wiki`, `traen.chat` and `traen.routine` are not packages
#: now; they stay listed so the brief cannot import one if it returns.
OVERVIEW_FORBIDDEN_MODULES = (
    "traen.wiki", "traen.plan", "traen.coach", "traen.interactions", "traen.chat", "traen.routine",
    "traen.db.coach_models", "traen.db.interactions_models",
    "traen.db.session_report_models", "traen.db.commitment_models",
    "traen.db.cost_models",
)
#: The athlete's own words ON an activity row, and the reader that resolves them.
OVERVIEW_FORBIDDEN_NAMES = ("rpe", "feel", "workout_rpe", "athlete_notes", "reported_rpe")


def check_overview_measured_only(package: Path | None = None) -> CheckResult:
    """The overview brief (`athlete_overview`) reads measured data only (`traen/analytics/overview`).

    Reads the package's own modules and fails on an import of a module in `OVERVIEW_FORBIDDEN_MODULES`
    or below it (the plan, the coach package, interactions, commitments, session reports, costs), or
    on a name, attribute or imported name in `OVERVIEW_FORBIDDEN_NAMES` (the athlete's own ratings and
    notes on an activity row). Why: the brief hands an analyst what the devices measured and what traen
    derives from it, nothing declared, planned or said (the owner's decision); one convenient import
    would undo that. Fix: leave the declared or reported source out of the brief. CEILING: a helper in
    another package is not followed; `tests/traen/analytics/overview/test_overview_brief.py` seeds every forbidden
    source with a marker and asserts none reaches the brief. `package` is for tests.
    """
    package = package or _paths.ROOT / "traen" / "analytics" / "overview"
    offenders: list[str] = []

    def forbidden_module(name: str) -> bool:
        return any(name == root or name.startswith(root + ".") for root in OVERVIEW_FORBIDDEN_MODULES)

    for path in sorted(package.glob("*.py")):
        tree = parsed(path)
        rel = path.relative_to(_paths.ROOT).as_posix() if path.is_relative_to(_paths.ROOT) else path.name
        for node in walked(tree):
            if isinstance(node, ast.Import):
                offenders += [f"{rel}:{node.lineno}: imports {a.name}" for a in node.names if forbidden_module(a.name)]
            elif isinstance(node, ast.ImportFrom) and node.module:
                if forbidden_module(node.module):
                    offenders.append(f"{rel}:{node.lineno}: imports {node.module}")
                offenders += [
                    f"{rel}:{node.lineno}: imports {a.name} from {node.module}"
                    for a in node.names
                    if a.name in OVERVIEW_FORBIDDEN_NAMES or forbidden_module(f"{node.module}.{a.name}")
                ]
            elif isinstance(node, ast.Attribute) and node.attr in OVERVIEW_FORBIDDEN_NAMES:
                offenders.append(f"{rel}:{node.lineno}: reads .{node.attr}")
            elif isinstance(node, ast.Name) and node.id in OVERVIEW_FORBIDDEN_NAMES:
                offenders.append(f"{rel}:{node.lineno}: uses {node.id}")
    if offenders:
        return CheckResult(
            "overview-measured-only", False,
            "The overview brief (athlete_overview) is measured data only — no wiki, profile, plan or athlete's own "
            "words:\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "overview-measured-only", True,
        "the overview package imports no wiki, profile, plan or athlete-input source and reads no rating or note.",
    )


#: The old season row (``plan_macro``) stays, dormant (WORKLOG D9, D169): its ORM class and the
#: module that registers every model (the one-shot carry-over that read it once, D166, has left).
#: The migrations are not scanned.
SEASON_ROW_ALLOWED = frozenset({
    "traen/db/coach_models.py",
    "traen/db/session.py",
})
SEASON_ROW_CLASS = "PlanMacro"
SEASON_ROW_TABLE = "plan_macro"


def check_season_row_dormant(roots: tuple[Path, ...] | None = None) -> CheckResult:
    """Nothing reads or writes the old season row (`plan_macro`) but its ORM module and `register_models`.

    Walks every module under `traen/` and `scripts/` (the harness aside) and fails on the class
    `PlanMacro` imported (also as another name), used by name or read as an attribute, and on a string
    that is not a docstring and names the table `plan_macro` (a `Table()`, a reflection, raw SQL), in
    any module outside `SEASON_ROW_ALLOWED` (`traen/db/coach_models.py`, `traen/db/session.py`). A
    comment or docstring may name it. The migrations are not walked. AST, so a read assembled at run
    time is not seen.
    Why: plan-store package 5 moved every reader of the season row to the plan store (the Profile's
    values and injuries, the commitment filter's windows, the declared weight) and the restore stopped
    validating against it; the rows stay as the record (D9), and a new reader would show values that go
    stale beside the athlete's own facts. Fix: read the plan store (`traen.plan.items_read`); a drop of
    the table is the owner's, after a verified export (D4).
    `roots` is for its own tests.
    """
    name = "season-row-dormant"
    bases = roots if roots is not None else (_paths.ROOT / "traen", _paths.ROOT / "scripts")
    offenders: list[str] = []
    scanned = 0
    for base in bases:
        for path in _iter_py(base):
            rel = _rel(path).replace("\\", "/")
            if rel in SEASON_ROW_ALLOWED or rel.startswith("scripts/harness/"):
                continue
            scanned += 1
            tree = parsed(path)
            prose = docstring_nodes(tree)
            for node in walked(tree):
                if isinstance(node, ast.ImportFrom) and any(a.name == SEASON_ROW_CLASS for a in node.names):
                    offenders.append(f"{rel}:{node.lineno} imports {SEASON_ROW_CLASS}")
                elif isinstance(node, ast.Name) and node.id == SEASON_ROW_CLASS:
                    offenders.append(f"{rel}:{node.lineno} uses {SEASON_ROW_CLASS}")
                elif isinstance(node, ast.Attribute) and node.attr == SEASON_ROW_CLASS:
                    offenders.append(f"{rel}:{node.lineno} reads .{SEASON_ROW_CLASS}")
                elif (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose
                      and re.search(rf"\b{SEASON_ROW_TABLE}\b", node.value)):
                    offenders.append(f"{rel}:{node.lineno} names the table {SEASON_ROW_TABLE}")
    if not scanned:
        return CheckResult(name, False, "no module scanned: the walk is broken; teach the check where traen is")
    if offenders:
        return CheckResult(
            name, False,
            "the old season row is dormant; read the plan store instead (traen.plan.items_read):\n"
            + "\n".join(f"  - {o}" for o in dict.fromkeys(offenders)),
        )
    return CheckResult(
        name, True,
        f"{scanned} modules leave the old season row alone; only {len(SEASON_ROW_ALLOWED)} allowed modules name it.",
    )


#: Where the item formats live, imported inside the check (the harness imports only the standard
#: library at module level).
ITEM_FORMATS_MODULE = "traen.schemas.plan_items"


def _model_types(annotation: object, found: list[type]) -> None:
    """Every Pydantic model a field's annotation holds, at any depth (lists, unions, ``Annotated``)."""
    import typing

    if isinstance(annotation, type) and hasattr(annotation, "model_fields"):
        if annotation not in found:
            found.append(annotation)
        return
    for arg in typing.get_args(annotation):
        _model_types(arg, found)


def _literal_strings(node: ast.AST) -> set[str]:
    """The string constants of a literal tuple, list, set or dict (keys and values)."""
    elements = node.keys + node.values if isinstance(node, ast.Dict) else getattr(node, "elts", [])
    return {e.value for e in elements if isinstance(e, ast.Constant) and isinstance(e.value, str)}


def _stdlib_receivers() -> frozenset[str]:
    """Names that are a standard-library module or a built-in or standard type: ``date.min`` names
    no field of an item."""
    import builtins

    types = {name for name in dir(builtins) if isinstance(getattr(builtins, name), type)}
    return frozenset(sys.stdlib_module_names | types | {
        "date", "datetime", "time", "timedelta", "timezone", "Decimal", "Fraction", "Path", "UUID",
    })


def _stdlib_aliases(tree: ast.Module) -> set[str]:
    """The names a module binds to a standard-library module or one of its members, by any
    import: ``import datetime as dt`` binds ``dt``, ``from datetime import date as d`` binds ``d``."""
    aliases: set[str] = set()
    for node in walked(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in sys.stdlib_module_names:
                    aliases.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module.split(".")[0] in sys.stdlib_module_names:
                aliases.update(alias.asname or alias.name for alias in node.names)
    return aliases


def _leftmost_name(node: ast.Attribute) -> str | None:
    """The name an attribute chain starts from, through calls and subscripts: ``datetime`` for
    ``datetime.date.min`` and for ``datetime.date.today().min``."""
    value: ast.AST = node.value
    while isinstance(value, ast.Attribute | ast.Call | ast.Subscript):
        value = value.func if isinstance(value, ast.Call) else value.value
    return value.id if isinstance(value, ast.Name) else None


def _is_fields_constant(name: str) -> bool:
    """A module-level literal whose strings count as field names: ``REF_FIELDS`` or any ``*_FIELDS``."""
    return name == "REF_FIELDS" or name.endswith("_FIELDS")


def _reader_names(path: Path, function: str, trees: dict[Path, ast.Module | None]) -> set[str] | None:
    """The names a top-level function's body references: an attribute whose receiver is not a
    standard-library name, a string constant that is not a docstring, and the strings of a
    module-level ``*_FIELDS`` literal (``REF_FIELDS``) it names. None: no such function."""
    if path not in trees:
        trees[path] = parsed(path) if path.is_file() else None
    tree = trees[path]
    if tree is None:
        return None
    node = next(
        (n for n in tree.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name == function), None
    )
    if node is None:
        return None
    constants = {
        target.id: _literal_strings(stmt.value)
        for stmt in tree.body if isinstance(stmt, ast.Assign | ast.AnnAssign) and stmt.value is not None
        for target in (stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target])
        if isinstance(target, ast.Name) and _is_fields_constant(target.id)
    }
    skipped, receivers = docstring_nodes(node), _stdlib_receivers() | _stdlib_aliases(tree)
    names: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute):
            if _leftmost_name(sub) not in receivers:
                names.add(sub.attr)
        elif isinstance(sub, ast.Constant) and isinstance(sub.value, str) and id(sub) not in skipped:
            names.update(sub.value.split("."))
        elif isinstance(sub, ast.Name) and sub.id in constants:
            for text in constants[sub.id]:
                names.update(text.split("."))
    return names


def _is_text(annotation: object) -> bool:
    """``str``, ``str | None`` or ``dict[..., str]``: the annotations a ``Prose`` field may have."""
    import types
    import typing

    if annotation is str:
        return True
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    if origin in (typing.Union, types.UnionType):
        return set(args) == {str, type(None)}
    return origin is dict and len(args) == 2 and args[1] is str


def check_typed_field_readers(formats=None, count_views=None) -> CheckResult:
    """Every typed field of the plan store's item formats names the code that reads it.

    Walks every model in `traen.schemas.plan_items.ITEM_FORMATS` and every model nested in one (a
    week's `HoursRange`, a review's `Deviation`, each `MeasureRef` variant). A field marked `Prose`
    (a text, read by a person or the planner) needs a `cap`. Every other field needs one or more
    `Reader` markers, and each must resolve: `"module:function"` names a function defined at the top
    of that module's file under `traen/`, whose body references the field's name as an attribute or
    a string constant (a dotted constant counts by its parts; a docstring does not count; an
    attribute chain that starts from a standard-library name or an import alias of one, such as
    `date.min`, `datetime.date.min` or `d.min` after `from datetime import date as d`, does not
    count; a known limit: a third-party receiver such as `np.nan` still counts; the strings of a
    module-level `*_FIELDS` literal the body names count: `checks.refs_exist`'s `REF_FIELDS`);
    `"view:<name>"` names a key of `readonly_grants.COUNT_VIEWS`. Fails on a typed field with no
    marker, a field with both markers, a `Prose` without a cap or on a field that is not a text
    (`str`, `str | None`, `dict[..., str]`), a reader that does not exist or does not reference its
    field, and an empty `ITEM_FORMATS` (a broken walk).
    Why: the design admits a typed field only with its reader (design §2); a field no code reads is
    prose with a schema's cost, and a reader renamed away leaves the field read by nothing.
    Fix: name the field in its reader, correct the marker, or make the field a `Prose` text.
    Registered with the brief, the last of its readers (P2-FORMATS-SPEC §8.2). A view reader's
    definition is not yet read for its content key: the counts views' definitions are pinned as
    digests, not SQL.
    `formats` and `count_views` are for its own tests.
    """
    name = "typed-field-readers"
    import importlib

    module = importlib.import_module(ITEM_FORMATS_MODULE)
    if formats is None:
        formats = module.ITEM_FORMATS
    if count_views is None:
        from traen.db.readonly_grants import COUNT_VIEWS as count_views
    if not formats:
        return CheckResult(name, False, "ITEM_FORMATS is empty: the walk of the item formats is broken")
    models: list[type] = []
    for model in formats.values():
        _model_types(model, models)
    for model in models:  # the list grows as it is walked, so a model nested at any depth is reached
        for info in model.model_fields.values():
            _model_types(info.annotation, models)
    trees: dict[Path, ast.Module | None] = {}
    faults: list[str] = []
    fields = 0
    for model in models:
        for field, info in model.model_fields.items():
            fields += 1
            where = f"{model.__name__}.{field}"
            readers = [m for m in info.metadata if isinstance(m, module.Reader)]
            prose = [m for m in info.metadata if isinstance(m, module.Prose)]
            if readers and prose:
                faults.append(f"{where} carries both a Reader and a Prose marker: a field is typed or a text")
                continue
            if prose:
                if any(p.cap is None for p in prose):
                    faults.append(f"{where} is Prose with no cap")
                if not _is_text(info.annotation):
                    faults.append(f"{where} is Prose but not a text (str, str | None or dict[..., str])")
                continue
            if not readers:
                faults.append(f"{where} is a typed field with no Reader marker")
                continue
            for reader in readers:
                target = reader.target
                if target.startswith("view:"):
                    if target[len("view:"):] not in count_views:
                        faults.append(f"{where}: reader {target} is not a view on readonly_grants.COUNT_VIEWS")
                    continue
                dotted, _, function = target.partition(":")
                path = _module_file(dotted) if dotted.startswith("traen.") else None
                names = _reader_names(path, function, trees) if path is not None and function else None
                if names is None:
                    faults.append(f"{where}: reader {target} does not exist")
                elif field not in names:
                    faults.append(f"{where}: reader {target} does not reference `{field}`")
    if faults:
        return CheckResult(
            name, False,
            "a typed field of the item formats has no reader that names it:\n" + "\n".join(f"  - {f}" for f in faults),
        )
    return CheckResult(
        name, True, f"{len(models)} item-format models, {fields} fields: every typed field names its reader."
    )


#: The one module that turns an authored RPE target (a ``rpe_min`` / ``rpe_max`` pair) into a rating.
AUTHORED_RPE_OWNER = "traen/rpe.py"
_RPE_BOUNDS = {"rpe_min", "rpe_max"}


def _bound_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Attribute) and node.attr in _RPE_BOUNDS:
        return node.attr
    if isinstance(node, ast.Name) and node.id in _RPE_BOUNDS:
        return node.id
    return None


def check_authored_rpe_reading() -> CheckResult:
    """An authored RPE range is turned into one rating only in `traen/rpe.py`.

    Under `traen/`: no conditional expression or `or` picks between an `rpe_min` and an `rpe_max` (one
    bound if the other is missing) outside `traen/rpe.py`; readers call `authored_rpe` (the reading)
    or `shown_rpe` (the row's display).
    Why: four readers copied `rpe_max if rpe_max is not None else rpe_min`, so a planned easy run
    authored RPE 2-3 read its top, 3, which is tempo on Coggan's table: easy runs read tempo in
    `week_review` and the audit (the read-tool survey's issue 1, 2026-11-23). The range's meaning lives
    in one place so a fifth copy cannot read it differently.
    Fix: call `traen.rpe.authored_rpe(rpe_min, rpe_max)`; `response.expected` reads each end on purpose
    through `rpe_reading`, which is not a pick.
    """
    offenders: list[str] = []
    for path in _iter_py(_paths.TRAEN):
        rel = _rel(path).replace("\\", "/")
        if rel == AUTHORED_RPE_OWNER:
            continue
        tree = parsed(path)
        for node in walked(tree):
            names: set[str | None] = set()
            if isinstance(node, ast.IfExp):
                names = {_bound_name(node.body), _bound_name(node.orelse)}
            elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
                names = {_bound_name(v) for v in node.values}
            if _RPE_BOUNDS <= names:
                offenders.append(f"{rel}:{node.lineno} picks one RPE bound — call traen.rpe.authored_rpe")
    if offenders:
        return CheckResult("authored-rpe-reading", False, "\n".join(offenders))
    return CheckResult("authored-rpe-reading", True, "an authored RPE range is read only in traen/rpe.py")


#: The title's writer and the keyword that hands it a session's parts (`session_parts.py`).
TITLE_WRITER = "generate_title"
TITLE_PARTS = "parts"
TITLE_WRITER_MODULE = "traen/transformers/title_generator.py"


def check_title_reads_session_parts() -> CheckResult:
    """Every title written from laps is handed the session's parts.

    Under `traen/`, each call of `generate_title` either passes `parts=` other than a literal
    None (the structure `session_parts` read from the watch's steps, the pressed laps or none) or passes
    `splits=[]` (a summary-only or volume-only row, which has no laps to misread). The tests
    call it with laps alone on purpose, to pin the swim and legacy lap path; they are outside
    this scan.
    Why: survey finding H2 (2026-11-23, WORKLOG D164). An easy run's 1 km auto-laps were titled
    as reps because the title read each lap's zone guess; four earlier fixes each patched one
    reader around that guess. A second title path that reads laps without the parts would bring
    the auto-lap reps back without anyone deciding to.
    Fix: pass `parts=session_parts(...)` (None for a swim or a multisport file is a decision the
    caller makes and states), or `splits=[]` where the row has no laps.
    """
    offenders: list[str] = []
    calls = 0
    for path in _iter_py(_paths.TRAEN):
        rel = _rel(path).replace("\\", "/")
        if rel == TITLE_WRITER_MODULE:
            continue
        tree = parsed(path)
        for node in walked(tree):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
            if name != TITLE_WRITER:
                continue
            calls += 1
            keywords = {kw.arg: kw.value for kw in node.keywords}
            no_laps = isinstance(keywords.get("splits"), ast.List) and not keywords["splits"].elts
            given = keywords.get(TITLE_PARTS)
            if (given is None or (isinstance(given, ast.Constant) and given.value is None)) and not no_laps:
                offenders.append(f"{rel}:{node.lineno} titles laps without {TITLE_PARTS}=")
    if calls == 0:
        offenders.append(f"no call of {TITLE_WRITER} under traen/: the writer moved; teach this check where")
    if offenders:
        return CheckResult(
            "title-reads-session-parts",
            False,
            "A title written from laps without the session's parts:\n" + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "title-reads-session-parts", True, f"All {calls} title calls pass {TITLE_PARTS}= or have no laps."
    )
