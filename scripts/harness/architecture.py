"""Checks on the dependency direction and the chokepoints of `traen/`: thresholds, streams, effort,
model calls and their jobs' claims, paths from requests, the page cache, the athlete's calendar, the ISO
week, database error text and the athlete's text in a log."""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Mapping
from pathlib import Path

from scripts.harness import paths as _paths
from scripts.harness.common import (
    EXCLUDED_DIRS,
    CheckResult,
    _import_edges,
    _imported_modules,
    _iter_py,
    _module_file,
    _package_of,
    _rel,
    bindings,
    docstring_nodes,
    dotted,
    imports_in_scope,
    parsed,
    resolve_from,
    walked,
)

# Files allowed to import ThresholdAnchorCandidate directly. Everything
# else must go through get_threshold_state / select_authoritative so the
# authoritative value is chosen by the pipeline, not hand-picked.
THRESHOLD_CANDIDATE_ALLOWLIST = {
    "traen/db/models.py",
    "traen/analytics/distribution.py",  # reads source_date only (zone bucketing), not values
}
THRESHOLD_CANDIDATE_ALLOWED_PREFIX = "traen/analytics/threshold_state/"
THRESHOLD_CANDIDATE_SYMBOL = "ThresholdAnchorCandidate"
# A helper inside the pipeline that RETURNS candidates launders them: the caller
# names nothing forbidden and holds the rows anyway. That is gap 2's finding
# ("`from traen.plan.session_read import …` names nothing forbidden and opens a session
# two hops down") in this guard's own terms, so candidate-returning names are
# banned outside the prefix too.
#
# Exceptions are enumerated ONE BY ONE and individually justified, the way
# every guard here enumerates its allowances — a blanket exemption defeats the
# check. There is exactly one, and it is a WRITE echo rather than a read.
#
# Keyed on (path, function) rather than a bare name: a second candidate-returning
# helper defined ANYWHERE under the prefix and happening to share the name would
# otherwise inherit the exemption silently, and two same-named definitions would
# collapse into one set member. The exemption names a definition, not a word.
THRESHOLD_CANDIDATE_RETURN_EXCEPTIONS = {
    # The declare verb returns the row it just inserted so the caller can echo
    # the stored value back (a unit mistake is caught instantly). Receiving the
    # row you just wrote is not selecting a value among candidates, which is the
    # bypass this guard exists to prevent.
    ("traen/analytics/threshold_state/declare.py", "record_declared_candidate"),
}

# LLM cost-accounting chokepoint: every server-side model spend must flow through
# traen/llm/accounting so it lands in the llm_cost_events ledger (provider × model ×
# time × athlete × consumer). A consumer that dodges the wrapper would spend
# unaccounted tokens, so it fails here instead.
#
# Every vendor SDK is BLANKET-guarded: any import of the package outside its allowlist
# is an offence, not just the spending entry point. One allowlist per root, each naming
# exactly the driver that owns it. **Adding a provider means adding a root HERE as well
# as a driver** — widening an allowlist without adding the new root silently opens the
# hole this guard exists to close.
#
# **If a file outside traen/llm/drivers/ names a vendor SDK symbol, it fails.**
#
# `claude_agent_sdk` (the Anthropic Agent SDK) and `agents` (the OpenAI Agents SDK) drove
# the in-app agents' tool loop. They left with those agents in the final-design cleanup
# (2026-10-29), and their roots stay here with NO allowlisted file: an import of either,
# anywhere, is an offence — the guard that the agent loop does not come back unnoticed.
VENDOR_SDK_ALLOWLISTS: dict[str, set[str]] = {
    "anthropic": {"traen/llm/drivers/anthropic.py"},
    "claude_agent_sdk": set(),
    "openai": {"traen/llm/drivers/openai.py"},
    "agents": set(),
}

# The port's own boundary — the second half of the chokepoint (see the check's
# docstring for the re-export audit that made it necessary). The driver files above
# are the only places a vendor symbol is bound; this is the package they live in, the
# port modules that define its Protocols and the lazy factories building a driver, and
# the one module allowed to call a factory and drive what it builds. Every other rule is
# derived from definitions at check time (the names a driver binds from a vendor root,
# the factory functions whose return annotation names a port Protocol), never
# hand-listed.
DRIVER_PACKAGE = "traen/llm/drivers"
DRIVER_PACKAGE_MODULE = "traen.llm.drivers"
# The port (the package `__init__`): its two verbs' factories, `get_structured_driver` (the
# swim parse's and the shoe pick's) and `get_turn_driver` (the data-quiz eval's tool loop),
# each derived as a factory from its Protocol return. A port module's factories are
# importable by the ledger alone, its module object is bound nowhere outside the package,
# and only its factories may import a driver's own names.
PORT_MODULES: dict[str, str] = {
    "traen.llm.drivers": "traen/llm/drivers/__init__.py",
}
LLM_LEDGER = "traen/llm/accounting.py"

# Core-purity guard: the domain core must receive its data-access
# handle and settings from the adapter, never acquire them itself. So these dirs
# must not construct sessions/engines from global settings, nor import the CLI
# framework. Adapters (commands/, cli.py) and the db/ construction helpers are
# exempt — they are where acquisition legitimately lives.
CORE_DIRS = ("traen/analytics", "traen/pages/dashboard", "traen/plan", "traen/coach", "traen/schemas")
# `traen/pages/dashboard` is the dashboard's payload builders, which sat in `traen/analytics` until
# code-quality piece 13 moved them up to the pages that call them; gap 13's rule keeps them here.
# `traen/schemas` is below the core, not part of it, and is here for gap 13's rule:
# moving a model down a layer must not move it out of the guard that protected it.
# Gap 8's validity models and the plan's block/week vocabularies moved down out of
# `traen/analytics` and `traen/plan` (#386); every schema passes this already.
# The app adapter (traen.app: FastAPI/MCP host) sits ABOVE the core — imports flow
# down, so the core must never reach up into it (every module's import of it: `layer-order`).
CORE_FORBIDDEN_PATTERNS = (
    "get_settings(",
    "open_session(",
    "import typer",
    "from typer",
    "from traen.app",
    "import traen.app",
)


def _names_returning(tree: ast.AST, symbol: str) -> set[str]:
    """Module-level function names whose RETURN annotation mentions `symbol`.

    These are the laundering surface: importing one hands the caller the rows
    without ever naming the type.
    """
    out: set[str] = set()
    body = getattr(tree, "body", [])
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns is not None:
            if symbol in ast.unparse(node.returns):
                out.add(node.name)
    return out


def _references_symbol(tree: ast.AST, symbol: str) -> bool:
    """Whether this file names `symbol` in code (`_names_in_code`); a string literal is not a reference."""
    return symbol in _names_in_code(tree)


def _names_in_code(tree: ast.AST) -> set[str]:
    """Every name `tree` names in code: each `Name`'s id, each `Attribute`'s attr (`m.Symbol` after
    `import traen.db.models as m`), and each name an import brings in, under whatever alias
    (`from x import Symbol as S` names `Symbol`; `import a.b as c` names `b`)."""
    names: set[str] = set()
    for node in walked(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.alias):
            names.add(node.name.rsplit(".", 1)[-1])
    return names


#: What a module under `traen/schemas/` may import from `traen`: the bottom of the base
#: layer (`LAYERS`), `schemas`, `db`, `transformers` and `config`, plus two leaf modules
#: that import nothing from `traen` at all, so cannot carry a dependency upward:
#: `traen.enums` and `traen.timezone` (the athlete-zone clock, standard library only,
#: which a manual-activity schema needs to validate a local time). Two more leaves since session stimulus W4a:
#: `traen.zone_defaults` (the served zone sets' bounds, which imports nothing from
#: `traen`) and `traen.intensity_domains` (the one intensity table per sport, which
#: imports only `traen.zone_defaults`), so the plan vocabulary's workout-type map
#: reads the same table the band reader and the audit read. And `traen.plan.dates`, the
#: one home of ISO-week math (`iso-week-home`; standard library only, in a package whose
#: `__init__` imports nothing), so a plan item's week is checked by the rule every reader uses.
SCHEMAS_MAY_IMPORT = (
    "traen.schemas", "traen.db", "traen.transformers", "traen.config", "traen.enums", "traen.timezone",
    "traen.zone_defaults", "traen.intensity_domains", "traen.plan.dates",
)

#: The leaves above, each with the only `traen` modules it may import. They are admitted
#: because they carry no dependency upward, and `check_schemas_at_the_bottom` reads direct
#: imports only, so a leaf that began importing upward would take `schemas` with it
#: unseen; the check holds each leaf to this list (the phase 2 review, P2-07).
SCHEMA_LEAVES: dict[str, tuple[str, ...]] = {
    "traen/enums.py": (),
    "traen/timezone.py": (),
    "traen/zone_defaults.py": (),
    "traen/intensity_domains.py": ("traen.zone_defaults",),
    "traen/plan/__init__.py": (),
    "traen/plan/dates.py": (),
}


def check_schemas_at_the_bottom() -> CheckResult:
    """A module under `traen/schemas/` imports only from the bottom of the stack.

    Every `traen` import in `traen/schemas/`, function-local and relative ones included (resolved by
    `_imported_modules`), must fall under `SCHEMAS_MAY_IMPORT`: direct imports only, a finer
    order inside `layer-order`'s base layer. The leaves that list admits
    (`SCHEMA_LEAVES`) may each import only the `traen` modules their entry names, since an upward
    import in a leaf would carry `schemas` with it unseen.
    Why: a schema that imports a service cannot be imported by a tool module without that service,
    and the documented direction would otherwise claim an enforcement it lacks.
    Fix: move the model a schema needs DOWN into `traen/schemas/`, leaving no re-export behind.
    """
    offenders: list[str] = []
    for path in _iter_py(_paths.TRAEN / "schemas"):
        for module in _imported_modules(path):
            if not module.startswith("traen."):
                continue  # third-party, the standard library, or the bare `traen` package
            if not any(module == allowed or module.startswith(allowed + ".") for allowed in SCHEMAS_MAY_IMPORT):
                offenders.append(f"{_rel(path)} imports `{module}`")
    for leaf, may_import in SCHEMA_LEAVES.items():
        for module in _imported_modules(_paths.ROOT / leaf):
            if module.startswith("traen.") and module not in may_import:
                offenders.append(f"{leaf} imports `{module}`, but schemas may import it only as a leaf")
    if offenders:
        return CheckResult(
            "schemas-at-the-bottom",
            False,
            "traen/schemas/ sits at the bottom of the dependency direction; move what it needs down "
            f"rather than importing up (allowed: {', '.join(SCHEMAS_MAY_IMPORT)}):\n"
            + "\n".join(f"  - {o}" for o in sorted(set(offenders))),
        )
    return CheckResult(
        "schemas-at-the-bottom", True, "traen/schemas/ imports only from the bottom of the dependency direction."
    )


#: traen's layers, bottom first, each with the module prefixes it holds. A module is in the layer of the
#: longest prefix that names it, and a leaf module directly under `traen/` that no prefix names is in the
#: bottom one. The entries that name a module rather than a package place that module apart from its
#: package: they are the check's allowlist, each with its reason.
LAYERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    # The vocabulary and the stores with their reads: the schemas, the ORM and its sessions, the
    # transform, the plan's model and the reads of its sessions, items, commitments, revisions and
    # drift, the athlete's own input, the settings and the leaf helpers.
    ("base", (
        "traen.schemas", "traen.db", "traen.transformers", "traen.plan", "traen.interactions",
        # The heart-rate detector's quantities and the recording's series it reads. The detector and the
        # findings' store are placed above.
        "traen.hr_quality",
        # The supersession rule, pure (the enums, the clock, the matcher): the sync applies it and the
        # sync-health read reports it.
        "traen.sync.supersession",
        # The commitment attribution, pure (the ORM's activity row, the commitment model, the plan's dates):
        # the completion rule (`traen.plan.completion`) excludes a commitment's leg from inference with it,
        # and the check-in schedule in this layer reads that rule.
        "traen.analytics.commitment_match",
        # The model registry, which the settings check every configured ref against; it imports nothing.
        "traen.llm.models",
    )),
    ("analytics", (
        "traen.analytics",
        # The heart-rate detector reads the dropout rule (`traen.analytics.validity.dropout`).
        "traen.hr_quality.detector",
        # The shoe store (a run's derived shoe, a shoe's distance) and the table of kinds it reads: the training
        # query and activity_detail serve them (WORKLOG D244). They import the base and the sync-health read
        # only; the pick job and the screens' views stay with the services.
        "traen.shoes.store", "traen.shoes.rules",
    )),
    # The writes and the jobs: the plan's write path and the draft's reads, the sync, Garmin, the shoe
    # pick, the model calls, push, the integrations, feedback, the job queue.
    ("services", (
        "traen.coach", "traen.sync", "traen.garmin", "traen.shoes", "traen.llm", "traen.notifications",
        "traen.integrations", "traen.feedback", "traen.job_queue",
        # The heart-rate findings' store, which the sync's transform writes through.
        "traen.hr_quality.service",
        # The athlete-input writes that reach the sync's manual write path or a model job.
        "traen.interactions.swim_jobs", "traen.interactions.completion",
        "traen.interactions.session_report_write",
        # The recorded swim reports as eval cases: it labels them through the fill and the gate.
        "traen.interactions.swim_export",
    )),
    ("pages", ("traen.pages",)),
    ("host", ("traen.app",)),
    ("entry", ("traen.cli", "traen.commands")),
)


def _layer_places() -> dict[str, tuple[int, str]]:
    """Each prefix of ``LAYERS`` -> (its layer's rank, the layer's name)."""
    return {prefix: (rank, name) for rank, (name, prefixes) in enumerate(LAYERS) for prefix in prefixes}


def _layer_of(module: str, places: Mapping[str, tuple[int, str]]) -> tuple[int, str] | None:
    """The layer of a dotted ``traen`` module: its longest prefix's, the bottom one for the bare package
    and a leaf module directly under ``traen/`` that no prefix names, and None for a module in a
    package no prefix names."""
    parts = module.split(".")
    for end in range(len(parts), 1, -1):
        prefix = ".".join(parts[:end])
        if prefix in places:
            return places[prefix]
    leaf = _paths.TRAEN / f"{parts[1]}.py" if len(parts) == 2 else None
    if len(parts) == 1 or (leaf is not None and leaf.is_file()):
        return 0, LAYERS[0][0]
    return None


def _running_parents(module: str, runs: dict[str, bool]) -> list[str]:
    """The packages between ``traen`` and a dotted ``module`` whose ``__init__.py`` imports a ``traen``
    module: importing the module runs each of them first. One that imports nothing runs nothing.
    ``runs`` caches the answer per package for one pass of the check."""
    parts = module.split(".")
    running: list[str] = []
    for end in range(2, len(parts)):
        package = ".".join(parts[:end])
        if package not in runs:
            init = _module_file(package)
            runs[package] = init is not None and init.name == "__init__.py" and any(
                imported == "traen" or imported.startswith("traen.") for imported in _imported_modules(init)
            )
        if runs[package]:
            running.append(package)
    return running


def check_layer_order() -> CheckResult:
    """A module under `traen/` imports only from its own layer or a layer below it.

    The layers, bottom first (`LAYERS`): base (the schemas, the ORM, the transform, the plan's model and
    its stores, the athlete's input, the settings, the leaf helpers), analytics, services (the plan's
    write path, the sync and the jobs), pages (the dashboard's payloads), host (`traen.app`) and entry
    (the CLI). A module is in the layer of its longest prefix there; a leaf module directly under
    `traen/` no prefix names is in base. Every `traen` import counts, function-local and relative ones
    included, and a `from package import module` is an edge to that module (`_imported_modules`). Since
    importing `a.b.c` runs `a/__init__.py` and `a/b/__init__.py` first, each package of an imported
    module whose `__init__.py` imports a `traen` module is held to the importer's layer too
    (`_running_parents`): a package placed above a module in it (`traen.sync` over
    `traen.sync.supersession`) keeps its `__init__.py` free of imports. With that, direct edges
    suffice, since a closure of downward edges never goes up. Fails on an import of a higher layer, on
    a module in a package no prefix names ("teach the check"), on a prefix that names no module (a
    stale placement) and on a prefix placed in two layers. The entries that place one module apart
    from its package are the allowlist, each with its reason in a comment.
    What it guarantees: no module reaches code of a layer above its own by importing it, at import
    or at call. So the analytics (the numbers) never reach the plan's write path, the sync, a model
    call or push, and a service never reaches a screen's payload or the app host. It is a direction,
    not a split of reads from writes: base holds the stores, writes beside reads (the ORM,
    `traen.interactions.store`'s `create_check_in`). Limit: an attribute chain is no import, so
    `import traen.db.models` and then `traen.coach.write.put_sessions(...)` passes, working only when
    something else imported `traen.coach.write` first; so does `importlib` by a string.
    Why: the analytics reached the plan's write path through the draft overlay, a page builder through
    the dashboard package, and the sync through the flag's wording, each a cycle a reader could not see
    (code-quality piece 13). Fix: move the code to the layer it belongs in, or move the read it needs
    below it; never import upward.
    """
    name = "layer-order"
    places = _layer_places()
    offenders: list[str] = []
    runs: dict[str, bool] = {}
    seen: set[str] = set()
    for _layer, prefixes in LAYERS:
        for prefix in prefixes:
            if prefix in seen:
                offenders.append(f"LAYERS places {prefix} twice")
            seen.add(prefix)
            if _module_file(prefix) is None:
                offenders.append(f"LAYERS places {prefix}, which names no module: remove it")
    for path in _iter_py(_paths.TRAEN):
        rel = _rel(path)
        module = rel.removesuffix(".py").removesuffix("/__init__").replace("/", ".")
        own = _layer_of(module, places)
        if own is None:
            offenders.append(f"{rel} is in no layer: place its package in LAYERS (teach the check)")
            continue
        for imported in dict.fromkeys(_imported_modules(path)):
            if imported != "traen" and not imported.startswith("traen."):
                continue
            target = _layer_of(imported, places)
            if target is not None and target[0] > own[0]:
                offenders.append(f"{rel} ({own[1]}) imports {imported} ({target[1]})")
                continue
            for parent in _running_parents(imported, runs):
                above = _layer_of(parent, places)
                if above is not None and above[0] > own[0]:
                    init = _rel(_module_file(parent))
                    offenders.append(f"{rel} ({own[1]}) imports {imported}, which runs {init} ({above[1]})")
    if offenders:
        return CheckResult(
            name, False,
            "A module imports a layer above its own (bottom first: "
            + " < ".join(layer for layer, _ in LAYERS)
            + "); move the code, or the read it needs, to the layer it belongs in:\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        name, True,
        f"Every module under traen/ imports only its own layer or one below ({len(LAYERS)} layers, "
        f"{len(places)} placements).",
    )


def check_threshold_pipeline() -> CheckResult:
    """No value-selection bypass: candidates are read only by the pipeline.

    Scans `traen/`, `scripts/` and `alembic/` and fails a module outside
    `traen/analytics/threshold_state/` and `THRESHOLD_CANDIDATE_ALLOWLIST` that names in code (a name,
    an attribute, or an import under any alias: `_names_in_code`) `ThresholdAnchorCandidate`, or a
    pipeline function annotated to return candidates, other than those in
    `THRESHOLD_CANDIDATE_RETURN_EXCEPTIONS`.
    Why: a threshold hand-picked from candidates bypasses selection. Limit: this is about a SYMBOL,
    not a module: its home, `traen/db/models.py`, is imported nearly everywhere, so it does **not** establish
    module-level unreachability.
    Fix: read thresholds through `get_threshold_state` / `select_authoritative`.
    """
    # (path, function) identities — see THRESHOLD_CANDIDATE_RETURN_EXCEPTIONS for
    # why a bare name is not enough.
    exposures: set[tuple[str, str]] = set()
    for path in _iter_py(_paths.ROOT / THRESHOLD_CANDIDATE_ALLOWED_PREFIX):
        tree = parsed(path)
        exposures |= {(_rel(path), n) for n in _names_returning(tree, THRESHOLD_CANDIDATE_SYMBOL)}
    laundering = {n for _p, n in exposures - THRESHOLD_CANDIDATE_RETURN_EXCEPTIONS}

    offenders: list[str] = []
    for base in (_paths.TRAEN, _paths.ROOT / "scripts", _paths.ROOT / "alembic"):
        if not base.exists():
            continue
        for path in _iter_py(base):
            rel = _rel(path)
            if rel in THRESHOLD_CANDIDATE_ALLOWLIST or rel.startswith(THRESHOLD_CANDIDATE_ALLOWED_PREFIX):
                continue
            named = _names_in_code(parsed(path))
            if THRESHOLD_CANDIDATE_SYMBOL in named:
                offenders.append(f"{rel} names {THRESHOLD_CANDIDATE_SYMBOL}")
            elif reached := named & laundering:
                offenders.append(f"{rel} names candidate-returning {', '.join(sorted(reached))}")
    if offenders:
        return CheckResult(
            "threshold-pipeline",
            False,
            "ThresholdAnchorCandidate read outside the selection pipeline "
            "(use get_threshold_state / select_authoritative):\n" + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "threshold-pipeline",
        True,
        "Threshold reads go through the selection pipeline "
        f"({len(exposures)} candidate-returning helper(s) in the pipeline, "
        f"{len(laundering)} fenced and {len(exposures) - len(laundering)} exempted by name; "
        "symbol-level, NOT module-reachability — see the docstring).",
    )


#: Where a stored stream's bytes may be DECODED (#319). `schemas/streams.py` is
#: the codec; `analytics/streams.py` is `read_stream`, the serving chokepoint
#: that hands back the arrays TOGETHER with the coverage block saying which
#: channels the row carries, derived at read, or does not carry. Anchor
#: extraction (`threshold_state/`) reads one named channel over one window and
#: serves no stream, so a coverage block would have no reader there — the one
#: documented exception, and it is a prefix because the three extraction modules
#: share the rule. Two symbols: the codec's own name, and `decompress` — the
#: bytes are zlib, so `zlib.decompress(row.payload)` + `model_validate_json`
#: is the codec re-spelled, and a guard on the name alone would wave it through.
STREAM_DECODE_SYMBOLS = ("decode_stream", "decompress")
STREAM_DECODE_ALLOWLIST = frozenset({"traen/schemas/streams.py", "traen/analytics/streams.py"})
STREAM_DECODE_ALLOWED_PREFIX = "traen/analytics/threshold_state/"


def check_stream_read_chokepoint(root: Path | None = None) -> CheckResult:
    """Only the codec, the ``read_stream`` chokepoint and anchor extraction may decode a stored stream.

    Scans ``traen/`` and fails any module that names ``decode_stream`` or ``decompress`` in code (a
    name, an attribute or an import under any alias, so ``zlib.decompress`` counts; a string literal
    does not), outside
    ``STREAM_DECODE_ALLOWLIST`` (``traen/schemas/streams.py``, ``traen/analytics/streams.py``) and
    ``traen/analytics/threshold_state/``. Limit: a zlib decoder under another name would pass.
    Why: ``read_stream`` returns the arrays together with the coverage block saying which channels
    the row carries, so a result can say "not carried" instead of "no power"; a module that decodes
    the bytes itself serves them bare.
    Fix: call ``traen.analytics.streams.read_stream``.
    ``root`` points the check at a scratch tree for its test.
    """
    base = root if root is not None else _paths.TRAEN
    offenders: list[str] = []
    for path in _iter_py(base):
        rel = path.relative_to(base).as_posix() if root is not None else _rel(path)
        key = rel if root is None else f"traen/{rel}"
        if key in STREAM_DECODE_ALLOWLIST or key.startswith(STREAM_DECODE_ALLOWED_PREFIX):
            continue
        tree = parsed(path)
        named = [symbol for symbol in STREAM_DECODE_SYMBOLS if _references_symbol(tree, symbol)]
        if named:
            offenders.append(f"{key} names {', '.join(named)}")
    if offenders:
        return CheckResult(
            "stream-read-chokepoint",
            False,
            "A stream decoded outside analytics.streams.read_stream is served without its "
            "coverage block (use read_stream; anchor extraction under threshold_state/ is the "
            "one exemption):\n" + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "stream-read-chokepoint",
        True,
        "Served streams are decoded only through read_stream (codec + chokepoint + "
        f"{STREAM_DECODE_ALLOWED_PREFIX} exempt); symbol-level on {', '.join(STREAM_DECODE_SYMBOLS)}.",
    )


SUBJECT_SCOPE_SYMBOL = "scope_transaction_to_subject"
SUBJECT_SCOPE_DEFINED_IN = "traen/db/tenancy.py"
SUBJECT_SCOPE_CALLERS = frozenset({"traen/app/mcp/calls.py"})


def check_subject_scope_callers(root: Path | None = None) -> CheckResult:
    """Only the call recorder may scope a transaction by subject (package 1, PR E).

    Scans ``traen/`` and fails any module that names ``scope_transaction_to_subject`` in code (a
    name, an attribute or an import under any alias; a string does not count) outside ``SUBJECT_SCOPE_CALLERS``
    (``traen/app/mcp/calls.py``); in ``traen/db/tenancy.py``, where it is defined, a call of it
    fails too.
    Why: it sets the database's athlete (``app.athlete_id``) without the Python ``use_athlete``
    scope, so it is for one write in one transaction: a commit starts a new transaction, the engine
    re-stamps it from the thread's scope, and the subject's athlete is gone. Code that reads the
    athlete's zone, commits twice or runs a scoped statement before it would act as another
    athlete, or as none.
    Fix: resolve the athlete and enter ``use_athlete`` (``athlete_context``); a second one-write
    caller that truly needs it joins ``SUBJECT_SCOPE_CALLERS`` with its reason.
    ``root`` points the check at a scratch tree for its test.
    """
    name = "subject-scope-callers"
    base = root if root is not None else _paths.TRAEN
    offenders: list[str] = []
    for path in _iter_py(base):
        key = f"traen/{path.relative_to(base).as_posix()}"
        if key in SUBJECT_SCOPE_CALLERS:
            continue
        tree = parsed(path)
        if key == SUBJECT_SCOPE_DEFINED_IN:
            called = any(isinstance(node, ast.Call) and (
                (isinstance(node.func, ast.Name) and node.func.id == SUBJECT_SCOPE_SYMBOL)
                or (isinstance(node.func, ast.Attribute) and node.func.attr == SUBJECT_SCOPE_SYMBOL))
                for node in walked(tree))
            if called:
                offenders.append(f"{key} calls {SUBJECT_SCOPE_SYMBOL}")
        elif _references_symbol(tree, SUBJECT_SCOPE_SYMBOL):
            offenders.append(f"{key} names {SUBJECT_SCOPE_SYMBOL}")
    if offenders:
        return CheckResult(
            name, False,
            f"{SUBJECT_SCOPE_SYMBOL} scopes one write without use_athlete; only "
            f"{sorted(SUBJECT_SCOPE_CALLERS)} may call it (use athlete_context instead):\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(name, True, f"{SUBJECT_SCOPE_SYMBOL} is called only from {sorted(SUBJECT_SCOPE_CALLERS)}.")


#: The modules that may read which days a check-in is asked: the rule itself, the store that
#: writes the schedule (and its duplicate guard), and the model that declares it.
CHECKIN_SCHEDULE_ALLOWED = frozenset({
    "traen/interactions/schedule.py", "traen/interactions/store.py", "traen/db/interactions_models.py",
})
#: A question's schedule fields. ``cadence`` counts only in a module that imports ``Question``:
#: a FIT record's step cadence is another attribute of the same name.
CHECKIN_SCHEDULE_FIELDS = ("on_sport", "on_workout_type")
CHECKIN_CADENCE_FIELD = "cadence"


def _imports_question(tree: ast.AST) -> bool:
    return any(
        isinstance(node, ast.ImportFrom) and (node.module or "").endswith("interactions_models")
        and any(alias.name == "Question" for alias in node.names)
        for node in walked(tree)
    )


def check_checkin_schedule(root: Path | None = None) -> CheckResult:
    """Which days a check-in is asked is one rule, ``traen/interactions/schedule.py`` (issue 4 of
    the read-tool survey, 2026-11-23).

    Scans ``traen/`` and fails any module outside ``CHECKIN_SCHEDULE_ALLOWED`` that reads a
    question's ``on_sport`` or ``on_workout_type`` (as an attribute), or, in a module importing
    ``Question``, its ``cadence``. Limit: a reader that takes the row under another import, or
    rebuilds the days from the window alone, passes; the cross-reader test
    (``tests/traen/interactions/test_checkin_schedule.py``) holds the readers to the rule's days.
    Why: Today, the missing days, the push and the plan measure each kept a copy of the rule, and
    each fix of one copy left the others wrong: a check-in Today never showed read as fully
    answered, with no missing day.
    Fix: call ``traen.interactions.schedule`` (``schedule``, ``asked_today``, ``describe``).
    ``root`` points the check at a scratch tree for its test.
    """
    name = "checkin-schedule"
    base = root if root is not None else _paths.TRAEN
    offenders: list[str] = []
    for path in _iter_py(base):
        key = f"traen/{path.relative_to(base).as_posix()}"
        if key in CHECKIN_SCHEDULE_ALLOWED:
            continue
        tree = parsed(path)
        fields = set(CHECKIN_SCHEDULE_FIELDS)
        if _imports_question(tree):
            fields.add(CHECKIN_CADENCE_FIELD)
        read = sorted({node.attr for node in walked(tree) if isinstance(node, ast.Attribute) and node.attr in fields})
        if read:
            offenders.append(f"{key} reads a check-in's {', '.join(read)}")
    if offenders:
        return CheckResult(
            name, False,
            "Which days a check-in is asked is traen.interactions.schedule's rule alone (call schedule, "
            "asked_today or describe):\n" + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(name, True, f"A check-in's schedule is read only in {sorted(CHECKIN_SCHEDULE_ALLOWED)}.")


#: The modules that may read an episode's dates (``onset``, ``closed_on``), each with its reason: the
#: format and its validator; the one reader of which days an illness covers (``illness_spans``), which
#: also lists the Profile's episodes; the write check that seals an undated closing
#: (``checks.closing_dated``); the brief, which prints an open episode as written; the Profile, which
#: shows an episode's onset and end as written. None of the last three counts a day.
ILLNESS_DAYS_ALLOWED = frozenset({
    "traen/schemas/plan_items.py", "traen/plan/items_read.py", "traen/coach/items/checks.py",
    "traen/coach/items/brief.py", "traen/pages/dashboard/profile.py",
})
#: An episode's two dates.
EPISODE_DATE_FIELDS = frozenset({"onset", "closed_on"})


def _episode_date_reads(tree: ast.AST) -> list[str]:
    """Each episode date a module reads: as an attribute (``e.onset``), a subscript key
    (``content["closed_on"]``) or a ``get`` key (``after.get("closed_on")``)."""
    read: set[str] = set()
    for node in walked(tree):
        if isinstance(node, ast.Attribute) and node.attr in EPISODE_DATE_FIELDS:
            read.add(node.attr)
        elif (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant)
              and node.slice.value in EPISODE_DATE_FIELDS):
            read.add(node.slice.value)
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get"
              and node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value in EPISODE_DATE_FIELDS):
            read.add(node.args[0].value)
    return sorted(read)


def check_illness_days(root: Path | None = None) -> CheckResult:
    """Which days a recorded illness covers is one rule, ``traen.plan.items_read.illness_spans``
    (WORKLOG D221).

    Scans ``traen/`` and fails any module outside ``ILLNESS_DAYS_ALLOWED`` that reads an episode's
    ``onset`` or ``closed_on``: as an attribute, a subscript key or a ``get`` key. Limit: a reader that
    takes the dates under another name (a ``getattr`` with a variable, the whole content handed on)
    passes; ``tests/traen/app/test_illness_tool_reads.py`` holds the readers (the wellness and the
    week reads, the query snapshot) to the rule's days.
    Why: the counting rule has edges each copy would settle its own way (an open illness through
    today, a monitored one stopping at its dated last day, an onset in words counting no day, two
    overlapping illnesses holding each day once), and the wellness baselines, the week's overreach
    reading and the statistics must agree on which days were ill.
    Fix: call ``illness_spans``, ``ill_days`` or ``illness_window`` (``traen.plan.items_read``).
    ``root`` points the check at a scratch tree for its test.
    """
    name = "illness-days"
    base = root if root is not None else _paths.TRAEN
    offenders: list[str] = []
    for path in _iter_py(base):
        key = f"traen/{path.relative_to(base).as_posix()}"
        if key in ILLNESS_DAYS_ALLOWED:
            continue
        read = _episode_date_reads(parsed(path))
        if read:
            offenders.append(f"{key} reads an episode's {', '.join(read)}")
    if offenders:
        return CheckResult(
            name, False,
            "Which days an illness covers is traen.plan.items_read's rule alone (call illness_spans, ill_days "
            "or illness_window):\n" + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(name, True, f"An episode's dates are read only in {sorted(ILLNESS_DAYS_ALLOWED)}.")


#: The packages whose reads publish the athlete's effort rating: the analytics, the dashboard's
#: pages, the tool layer and the CLI (``traen activity`` printed the watch's raw ``feel/rpe`` until
#: the WP3 review), and the plan's domain layer. The pages joined when the dashboard builders left
#: ``traen/analytics`` for them, and ``coach`` when ``plan_audit``'s and ``training_forecast``'s
#: DB-backed entries went up to it (code-quality piece 13): a module that moves a layer keeps the
#: guard it had. All of ``coach``, not those two modules: it holds ``plan_brief``'s builder too
#: (``coach/items/brief.py``), and its write path reads no rating column, so the whole package costs
#: no exemption and a read written beside them later is covered.
RPE_RESOLUTION_PACKAGES = ("analytics", "pages", "app", "commands", "coach")
#: The two rating columns of an activity row.
RPE_RATING_COLUMNS = ("rpe", "workout_rpe")
#: The modules that may read a rating column directly: the resolver itself. The dashboard's
#: activity headline handed the raw device columns to the SPA until 2026-12-02, when the
#: post-session record took the watch's answers through ``efficiency.watch_effort``; the
#: threshold reviews' evidence publishes the resolver's answer since the bug hunt's WP7. The
#: transformers and the sync WRITE the columns and sit outside the scanned packages.
RPE_RESOLUTION_ALLOWLIST = frozenset({
    "traen/analytics/efficiency.py",
})
#: The names this tree binds an activity row to. ``rpe`` is a common attribute name (a
#: plan step's RPE target, a list row's resolved figure), so a read of ``.rpe`` counts as a
#: read of ``ActivityResult.rpe`` only on one of these, or on a parameter annotated
#: ``ActivityResult``.
RPE_ROW_NAMES = frozenset({"a", "act", "activity", "activity_result", "manual_act"})


def _is_activity_annotation(node: ast.AST | None) -> bool:
    """``ActivityResult``, ``"ActivityResult"``, ``ActivityResult | None`` or ``Optional[...]``
    of it: an annotation that names ONE row (a list of rows has no ``.rpe``)."""
    if node is None:
        return False
    if isinstance(node, ast.Name):
        return node.id == "ActivityResult"
    if isinstance(node, ast.Attribute):
        return node.attr == "ActivityResult"
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            return _is_activity_annotation(ast.parse(node.value, mode="eval").body)
        except SyntaxError:
            return False
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _is_activity_annotation(node.left) or _is_activity_annotation(node.right)
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == "Optional":
        return _is_activity_annotation(node.slice)
    return False


def _receiver_name(node: ast.AST) -> str | None:
    """The last name in a receiver: ``a`` for ``a``, ``activity`` for ``entry.activity``."""
    return node.id if isinstance(node, ast.Name) else (node.attr if isinstance(node, ast.Attribute) else None)


def _row_rating_read(receiver: ast.AST, column: str, typed: frozenset[str]) -> bool:
    """Whether taking ``column`` off ``receiver`` reads an activity row's rating column:
    ``workout_rpe`` off anything but ``self`` and the class, ``rpe`` off a receiver
    :data:`RPE_ROW_NAMES` names or a parameter annotated ``ActivityResult``."""
    name = _receiver_name(receiver)
    return name not in ("self", "ActivityResult") and (
        column == "workout_rpe"
        or name in RPE_ROW_NAMES
        or (isinstance(receiver, ast.Name) and receiver.id in typed)
    )


def _direct_rating_reads(tree: ast.AST) -> list[tuple[int, str]]:
    """``(line, read)`` for every direct read of a rating column in one module.

    Three spellings of one read. The attribute: ``.workout_rpe`` on any receiver — only the
    activity row and its transformer result carry that name — and ``.rpe`` on a receiver
    :data:`RPE_ROW_NAMES` names (``entry.activity.rpe`` included) or on a parameter annotated
    ``ActivityResult``. The same by string, ``getattr(row, "rpe"[, default])``, on the same
    receivers. And the column selected in a query, ``select(ActivityResult.workout_rpe)``
    (``func.max(...)`` inside it included), which hands the raw number back without a row.
    Never ``self`` (a model reading its own field), and never the class's column
    expression outside ``select``: a reader passes ``ActivityResult.rpe`` to ``load_only``
    so the resolver can read the row it loads."""
    reads: list[tuple[int, str]] = []

    def visit(node: ast.AST, typed: frozenset[str], in_select: bool) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            args = node.args
            params = [*args.posonlyargs, *args.args, *args.kwonlyargs]
            typed = typed | {
                p.arg for p in params if _is_activity_annotation(getattr(p, "annotation", None))
            }
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Load)
            and node.attr in RPE_RATING_COLUMNS
        ):
            receiver = node.value
            if _row_rating_read(receiver, node.attr, typed) or (
                in_select and _receiver_name(receiver) == "ActivityResult"
            ):
                reads.append((node.lineno, f"{ast.unparse(receiver)}.{node.attr}"))
        if isinstance(node, ast.Call):
            func = node.func
            called = _receiver_name(func)
            if (
                called == "getattr"
                and len(node.args) >= 2
                and isinstance(node.args[1], ast.Constant)
                and node.args[1].value in RPE_RATING_COLUMNS
                and _row_rating_read(node.args[0], node.args[1].value, typed)
            ):
                reads.append((node.lineno, ast.unparse(node)))
            if called == "select":
                visit(func, typed, in_select)
                for child in [*node.args, *node.keywords]:
                    visit(child, typed, True)
                return
        for child in ast.iter_child_nodes(node):
            visit(child, typed, in_select)

    visit(tree, frozenset(), False)
    return reads


def check_rpe_resolution(root: Path | None = None) -> CheckResult:
    """Every published read takes the athlete's effort rating from ONE resolver.

    Under ``traen/analytics``, ``traen/pages``, ``traen/app``, ``traen/commands`` and ``traen/coach``, outside
    :data:`RPE_RESOLUTION_ALLOWLIST`, nothing reads ``.workout_rpe`` or a row's ``.rpe``: as an
    attribute, by ``getattr``, or as a column a ``select`` returns (:func:`_direct_rating_reads`).
    Limit: a row bound to another name, a computed ``getattr`` and a ``.where`` filter pass.
    The rating lives in three places on three scales: the post-session record
    (``session_reports.session_rpe``, 1-10, the athlete in traen), a row's own
    ``ActivityResult.rpe`` (1-10: a self-report's log, or that log carried onto the recording
    that superseded it), and the watch's ``ActivityResult.workout_rpe`` (CR10 × 10).
    ``traen.analytics.efficiency.resolve_effort`` is the one order (OD-1: the record, the
    row's own log while it is the athlete's, the watch) and names the source; a reader that
    takes a column itself restates the order, and that copy is the one that drifts.
    A package of :data:`RPE_RESOLUTION_PACKAGES` that is gone fails too: its reads moved, and a
    skipped package would let them leave the guard. Fix: use ``resolve_effort`` (or
    ``reported_rpe`` for the number alone). ``root`` is for tests.
    Incident: 2026-10, BH-09 — no rating reached ``recent_activities`` / ``activity_detail`` when synced.
    """
    base = root if root is not None else _paths.TRAEN
    offenders: list[str] = []
    for package in RPE_RESOLUTION_PACKAGES:
        if not (base / package).is_dir():
            offenders.append(f"traen/{package} is gone: teach this check where its reads went")
            continue
        for path in _iter_py(base / package):
            key = f"traen/{path.relative_to(base).as_posix()}" if root is not None else _rel(path)
            if key in RPE_RESOLUTION_ALLOWLIST:
                continue
            tree = parsed(path)
            offenders += [f"{key}:{line}: reads {read}" for line, read in _direct_rating_reads(tree)]
    if offenders:
        return CheckResult(
            "rpe-resolution",
            False,
            "A published read takes the athlete's effort rating off a column instead of through "
            "traen.analytics.efficiency.resolve_effort (or reported_rpe), which resolves the record, "
            "a self-report's log and the watch in one order and names the source:\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "rpe-resolution",
        True,
        "traen/analytics, traen/pages, traen/app, traen/commands and traen/coach read the effort rating only through "
        f"efficiency.resolve_effort ({len(RPE_RESOLUTION_ALLOWLIST)} allowlisted modules).",
    )


def _module_of(rel: str) -> str:
    """`traen/llm/drivers/anthropic.py` → `traen.llm.drivers.anthropic` (`__init__` is its package)."""
    parts = rel[: -len(".py")].split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _is_vendor_module(module: str) -> bool:
    return any(module == root or module.startswith(root + ".") for root in VENDOR_SDK_ALLOWLISTS)


def _vendor_bound_names(driver: Path) -> set[str]:
    """The module-level names a driver binds from a vendor root — what a re-export launders.

    Read from the driver's own AST (`from anthropic import AsyncAnthropic`,
    `from claude_agent_sdk import query as _sdk_query`, `import openai as oa` → the
    name actually bound), so the set follows the definition and can never lag a hand
    list. Function-local imports bind nothing importable and are not counted.
    """
    names: set[str] = set()
    for node, enclosing in imports_in_scope(parsed(driver)):
        if enclosing is not None:
            continue
        if isinstance(node, ast.ImportFrom) and node.module and _is_vendor_module(node.module):
            names.update(a.asname or a.name for a in node.names)
        elif isinstance(node, ast.Import):
            names.update(
                a.asname or a.name.split(".")[0] for a in node.names if _is_vendor_module(a.name)
            )
    return names


def _driver_factories(port_py: Path) -> set[str]:
    """A port module's factory functions (`PORT_MODULES`): those whose return
    annotation names one of the `Protocol`s the same file defines. Keyed on the
    definition, not on a `get_*` naming convention."""
    tree = parsed(port_py)
    protocols = {
        node.name
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        and any(
            (isinstance(base, ast.Name) and base.id == "Protocol")
            or (isinstance(base, ast.Attribute) and base.attr == "Protocol")
            for base in node.bases
        )
    }
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.returns is not None
        and any(proto in ast.unparse(node.returns) for proto in protocols)
    }


def _port_boundary_offences(
    rel: str,
    tree: ast.AST,
    *,
    driver_modules: dict[str, str],
    vendor_bound: dict[str, set[str]],
    factories: dict[str, set[str]],
    package_modules: set[str],
) -> list[str]:
    """The port-boundary half of `check_llm_accounting_chokepoint` for one file.

    A driver file is scanned like any other — the sibling driver is "any other file"
    for the purpose of re-exporting ITS vendor names — and is exempt only from rules
    about itself (a module never imports from itself). ``factories`` is each port module's
    own (`PORT_MODULES`), keyed by the module's name; ``package_modules`` every module of
    the package.
    """
    in_package = rel.startswith(DRIVER_PACKAGE + "/")
    # The lazy factories THIS file defines, when it is a port module — the only places a
    # driver's own names may be imported.
    own_factories = factories.get(_module_of(rel), set())
    # Every port's factories, for the import rule. A module inside the package may import
    # a factory, so outside it a factory is refused whichever module of the package it is
    # imported from — or one port module (or any other) would launder another's.
    all_factories = set().union(*factories.values())
    package = _package_of(_paths.ROOT / rel)
    out: list[str] = []
    for node, enclosing in imports_in_scope(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name == DRIVER_PACKAGE_MODULE or a.name.startswith(DRIVER_PACKAGE_MODULE + "."):
                    out.append(
                        f"{rel} binds the port module `{a.name}` — a module object carries every "
                        "vendor symbol its driver bound, and `alias = mod; alias.X` cannot be followed"
                    )
            continue
        module = resolve_from(node, package)
        if module is None:
            continue
        names = [a.name for a in node.names]
        if module == "traen.llm" and "drivers" in names and not in_package:
            out.append(f"{rel} binds the port package `{DRIVER_PACKAGE_MODULE}` via `from traen.llm import drivers`")
        elif module in driver_modules:
            owner = driver_modules[module]
            if owner == rel:
                continue  # a module never imports from itself
            for name in names:
                if name == "*":
                    out.append(f"{rel} star-imports the driver `{module}` (its vendor-bound names come with it)")
                elif name in vendor_bound[owner]:
                    out.append(
                        f"{rel} re-exports the vendor symbol `{name}` bound in {owner} "
                        f"(`from {module} import {name}`)"
                    )
                elif enclosing not in own_factories:
                    where = f"inside `{enclosing}`" if enclosing else "at module level"
                    out.append(
                        f"{rel} imports `{name}` from the driver `{module}` {where} — a driver's own "
                        f"names reach only the lazy factories of the port modules ({', '.join(PORT_MODULES.values())})"
                    )
        elif module == DRIVER_PACKAGE_MODULE or module.startswith(DRIVER_PACKAGE_MODULE + "."):
            # A port module (the package `__init__`) or any other module of the package:
            # what it hands out beyond its own types.
            for name in names:
                if name == "*" and not in_package:
                    out.append(f"{rel} star-imports `{module}`")
                elif f"{module}.{name}" in driver_modules:
                    out.append(
                        f"{rel} binds the driver module `{module}.{name}` — it carries the vendor "
                        "symbols its driver bound, and a module object cannot be followed"
                    )
                elif f"{module}.{name}" in package_modules and not in_package:
                    out.append(
                        f"{rel} binds the port module `{module}.{name}` — what it imported comes "
                        "with it, and a module object cannot be followed"
                    )
                elif name in all_factories and rel != LLM_LEDGER and not in_package:
                    out.append(
                        f"{rel} imports the driver factory `{name}` — a driver built outside "
                        f"{LLM_LEDGER} spends outside the llm_cost_events ledger"
                    )
    return out


def check_llm_accounting_chokepoint() -> CheckResult:
    """Every server-side model call goes through the cost-accounting wrapper.

    Scans every module under `traen/`, `scripts/` and `alembic/`, and fails when a vendor SDK root
    (`VENDOR_SDK_ALLOWLISTS`) is imported outside the one driver allowed it under `traen/llm/drivers/`
    (`claude_agent_sdk` and `agents` have none), or when the port's boundary leaks: any other file imports
    a driver's vendor-bound names or binds a driver module; `import traen.llm.drivers[.x]` fails in
    every file; outside the package a file may not bind a port module with `from ... import` or
    star-import one, nor import a factory unless it is `traen/llm/accounting.py`; and a driver's own
    names are imported anywhere but the port's factories (`PORT_MODULES`). Why: a call made
    around that wrapper spends outside `llm_cost_events`. Fix: call the model through
    `traen.llm.accounting.tracked_message` (a bounded call) or `tracked_turn` (one turn of a tool
    loop). Not followed, by design: `importlib`, `sys.modules`, `getattr`.
    Incident: 2026-08-22 audit — `from traen.llm.drivers.anthropic import AsyncAnthropic` passed green.
    """
    offenders: list[str] = []
    driver_files = sorted({f for files in VENDOR_SDK_ALLOWLISTS.values() for f in files})
    driver_modules = {_module_of(f): f for f in driver_files}
    vendor_bound = {f: _vendor_bound_names(_paths.ROOT / f) for f in driver_files}
    factories = {module: _driver_factories(_paths.ROOT / path) for module, path in PORT_MODULES.items()}
    package_modules = {_module_of(_rel(path)) for path in (_paths.ROOT / DRIVER_PACKAGE).rglob("*.py")}

    bases = [_paths.TRAEN, _paths.ROOT / "scripts", _paths.ROOT / "alembic"]
    for base in bases:
        if not base.exists():
            continue
        for path in _iter_py(base):
            rel = _rel(path)
            tree = parsed(path)
            package = _package_of(path)
            for root, allowlist in VENDOR_SDK_ALLOWLISTS.items():
                if rel in allowlist:
                    continue
                for node in walked(tree):
                    if isinstance(node, ast.ImportFrom):
                        # Resolve the relative level first: `from .anthropic import X`
                        # inside the port names the DRIVER, not the vendor — the port
                        # rule below judges that one, with the right reason.
                        module = resolve_from(node, package)
                        if module and (module == root or module.startswith(root + ".")):
                            names = ", ".join(a.name for a in node.names)
                            offenders.append(f"{rel} imports `{names}` from `{module}`")
                    elif isinstance(node, ast.Import) and any(
                        a.name == root or a.name.startswith(root + ".") for a in node.names
                    ):
                        offenders.append(f"{rel} imports `{root}` directly")
            offenders.extend(
                _port_boundary_offences(
                    rel,
                    tree,
                    driver_modules=driver_modules,
                    vendor_bound=vendor_bound,
                    factories=factories,
                    package_modules=package_modules,
                )
            )
    if offenders:
        return CheckResult(
            "llm-accounting-chokepoint",
            False,
            "Every server-side model call goes through traen/llm/accounting (the "
            "llm_cost_events ledger chokepoint), and every vendor SDK is reachable only "
            "from its own driver under traen/llm/drivers/:\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "llm-accounting-chokepoint", True, "Every model call goes through the cost-accounting wrapper."
    )


def check_core_purity() -> CheckResult:
    """The domain core takes its session, engine and settings from its caller and never reaches up.

    Scans every `.py` under `CORE_DIRS` (`traen/analytics`, the dashboard builders
    `traen/pages/dashboard`, `traen/plan`, `traen/coach`, `traen/schemas`) for a plain-text match
    of `CORE_FORBIDDEN_PATTERNS`: `get_settings(`, `open_session(`, an import of `typer` or of
    `traen.app`; a comment counts too. There is no per-file exemption. That nothing below the app
    host imports it, read from every module's import statements, is `layer-order`'s.
    Why: a core that acquires its own session or settings cannot be handed another, and an import of
    the CLI framework or the app host inverts the layers (imports flow down; tenancy is
    `traen/db/tenancy.py`). Fix: take the session or settings as a parameter; move CLI or app code
    into the adapter.
    """
    offenders: list[str] = []
    for core_dir in CORE_DIRS:
        base = _paths.ROOT / core_dir
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.py")):
            if any(part in EXCLUDED_DIRS for part in path.parts):
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for pattern in CORE_FORBIDDEN_PATTERNS:
                if pattern in text:
                    offenders.append(f"{_rel(path)} uses {pattern!r}")
    if offenders:
        return CheckResult(
            "core-purity",
            False,
            "The domain core must take its session/engine and settings from the adapter "
            "(not get_settings()/open_session()), and must not import typer or the app "
            "adapter (traen.app):\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult("core-purity", True, "Core takes injected handles; no hidden settings/session/typer use.")


# ── Detached model calls ─────────────────────────────────────────────────────
#: The bounded-transport entry points — anything that spends minutes on a model. A
#: request handler that awaits one of these holds an HTTP request open for the whole
#: call, and the swim parse proved what that costs: three highest-effort samples in
#: series plus an escalation against a browser that gave up at two minutes, so every
#: real parse died with the request and the athlete's words went with it. The coach
#: chat learned the same lesson first, until it was deleted (2026-10-29). The parse now
#: runs as detached work the API only starts, polls and stops; the shoe pick (WP45) runs
#: only in its background sweep.
DETACHED_MODEL_CALLS = ("parse_swim_report(", "name_rule_row(", "tracked_message(")

#: What the two job seams need to stay wired: the swim registry adopts orphans at boot,
#: sweeps and hands work back at shutdown, or a deploy silently loses a parse; the shoe
#: pick's sweeper starts at boot (it adopts as it sweeps) and hands its job back at
#: shutdown, or no planned run is ever given a shoe.
JOB_LIFECYCLE = (
    "JOBS.adopt_orphans()", "JOBS.start_sweeper()", "JOBS.shutdown()",
    "SHOE_PICKS.start_sweeper()", "SHOE_PICKS.shutdown()",
)


def check_detached_model_calls() -> CheckResult:
    """No request handler awaits a model call, and both model jobs' lifecycles stay wired.

    (1) No line of a module under `traen/app/` (the REST routes, and the MCP tools and their host, whose
    calls are requests too) calls an entry point in `DETACHED_MODEL_CALLS`; an import, a comment and a
    docstring (a tool's is published prose) are allowed (the scan is textual). (2) `traen/app/server.py`
    keeps every call in `JOB_LIFECYCLE` (the swim parse's and the shoe pick's: adopt or sweep at boot, keep
    sweeping, hand work back at shutdown).
    Why: a model call takes minutes, longer than a request lives, so an inline parse died with the
    request and the athlete's words with it; without the lifecycle a deploy during a parse loses the job.
    Fix: start a job in the registry (`traen/interactions/swim_jobs.py`, `traen/shoes/pick_job.py`) and
    answer at once.
    Incident: 2026-09-10 — `interactions_api.py` awaited `parse_swim_report` behind a 120 s client timeout.
    """
    offenders: list[str] = []
    for path in _iter_py(_paths.TRAEN / "app"):
        text = path.read_text(encoding="utf-8")
        tree = parsed(path, text)
        prose = docstring_nodes(tree)
        prose_lines = {line for node in walked(tree) if id(node) in prose
                       for line in range(node.lineno, node.end_lineno + 1)}
        for needle in DETACHED_MODEL_CALLS:
            for lineno, line in enumerate(text.splitlines(), start=1):
                stripped = line.strip()
                if needle not in stripped or lineno in prose_lines:
                    continue
                if not stripped.startswith(("#", "from ", "import ")):
                    offenders.append(f"{_rel(path)}:{lineno} calls {needle[:-1]} inline")

    server = (_paths.TRAEN / "app" / "server.py").read_text(encoding="utf-8")
    for needle in JOB_LIFECYCLE:
        if needle not in server:
            offenders.append(f"traen/app/server.py no longer runs `{needle}` in the lifespan")

    if offenders:
        return CheckResult(
            "detached-model-calls",
            False,
            "A model call is being awaited inside a request, or a model job's lifecycle is unwired:\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "detached-model-calls",
        True,
        "No request handler awaits a model call; the swim job registry is adopted at boot, "
        "swept, and handed back at shutdown; the shoe pick's sweeper is started and stopped.",
    )


#: The one module that turns a stored instant into the athlete's day or clock
#: (``athlete_day``, ``athlete_local``, ``utc_bounds_for_local_days``), so the one module
#: ``athlete-calendar`` does not read.
ATHLETE_CALENDAR_HOME = "traen/timezone.py"
_UTC_CALENDAR = "UTC's calendar — use athlete_day(x)"
_UTC_CLOCK = "UTC's clock — use athlete_local(x)"
_UTC_FACE = "UTC's calendar and clock face — format athlete_local(x)"
#: The no-argument methods that read an instant's OWN calendar or clock, with what each
#: reads. On a stored instant, which reads back naive UTC, every one is UTC's: the day,
#: the weekday, the ISO week, the day number, the time of day, the printed face.
ATHLETE_CALENDAR_METHODS: dict[str, str] = {
    "date": _UTC_CALENDAR, "weekday": _UTC_CALENDAR, "isoweekday": _UTC_CALENDAR,
    "isocalendar": _UTC_CALENDAR, "toordinal": _UTC_CALENDAR,
    "time": _UTC_CLOCK, "timetuple": _UTC_FACE, "ctime": _UTC_FACE,
}
#: The attributes that are parts of that calendar and clock.
ATHLETE_CALENDAR_ATTRIBUTES: dict[str, str] = {
    "year": _UTC_CALENDAR, "month": _UTC_CALENDAR, "day": _UTC_CALENDAR,
    "hour": _UTC_CLOCK, "minute": _UTC_CLOCK,
}
#: Each site allowed to keep a read of a stored instant's own calendar, keyed (file,
#: enclosing function, the expression as ``ast.unparse`` spells it), with the reason.
#: Explicit by design: a site is fixed or named here; an entry that no longer matches
#: fails the check, so the fix that removes a site trims its entry; and an allowed
#: expression in ANOTHER function of the same file is still an offence. The 2026-10 bug
#: hunt's other work packages fixed their own sites before this guard merged (WP4's
#: execution flags, WP7's battery review and workout candidates, WP9's audit baselines),
#: so none is pending.
ATHLETE_CALENDAR_ALLOWLIST: dict[tuple[str, str, str], str] = {}


def stored_instant_names(db_dir: Path) -> frozenset[str]:
    """Every attribute a ``mapped_column(UTCDateTime, …)`` defines under ``db_dir``: the
    columns that read back as naive UTC (``traen.db.base.UTCDateTime``)."""
    names: set[str] = set()
    for path in sorted(db_dir.rglob("*.py")):
        for node in walked(parsed(path)):
            if not (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
                    and isinstance(node.value, ast.Call)):
                continue
            call = node.value
            called = call.func.id if isinstance(call.func, ast.Name) else getattr(call.func, "attr", None)
            if called == "mapped_column" and any(
                (isinstance(arg, ast.Name) and arg.id == "UTCDateTime")
                or (isinstance(arg, ast.Attribute) and arg.attr == "UTCDateTime")
                for arg in call.args
            ):
                names.add(node.target.id)
    return frozenset(names)


def _athlete_calendar_offences(tree: ast.AST, names: frozenset[str]) -> list[tuple[int, str, str, str]]:
    """``(line, enclosing function, expression, what it reads)`` for every read of a
    stored instant's own calendar or clock in one module."""
    found: list[tuple[int, str, str, str]] = []

    def an_instant(node: ast.AST, *, for_astimezone: bool = False) -> bool:
        # `.replace(...)` keeps the instant's calendar and its naivety: `x.started_at.replace(
        # tzinfo=None).date()` is still UTC's day, and `x.started_at.replace(microsecond=0)
        # .astimezone(zone)` still converts a naive value as process-local time, so a replace
        # is seen through. The one exception is a replace that STAMPS a zone before an
        # `.astimezone`: `x.started_at.replace(tzinfo=UTC).astimezone(zone)` converts. (Its
        # `.date()` without the conversion is still UTC's.)
        while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "replace":
            if for_astimezone and any(
                keyword.arg == "tzinfo"
                and not (isinstance(keyword.value, ast.Constant) and keyword.value.value is None)
                for keyword in node.keywords
            ):
                return False
            node = node.func.value
        return (isinstance(node, ast.Attribute) and node.attr in names) or (
            isinstance(node, ast.Name) and node.id in names)

    def report(node: ast.AST, scope: str, reads: str) -> None:
        found.append((node.lineno, scope, ast.unparse(node), reads))

    def walk(node: ast.AST, scope: str) -> None:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            method, receiver = node.func.attr, node.func.value
            bare = not node.args and not node.keywords
            if method in ATHLETE_CALENDAR_METHODS and bare and an_instant(receiver):
                report(node, scope, ATHLETE_CALENDAR_METHODS[method])
            elif method == "strftime" and an_instant(receiver):
                report(node, scope, _UTC_FACE)
            elif method == "astimezone" and bare:
                report(node, scope, "the PROCESS zone — name the athlete's: athlete_local(x)")
            elif method == "astimezone" and an_instant(receiver, for_astimezone=True):
                report(node, scope, "a naive UTC value as process-local time — use athlete_local(x, zone)")
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "format"
              and node.args and an_instant(node.args[0])):
            report(node, scope, _UTC_FACE)
        elif isinstance(node, ast.JoinedStr) and any(
            isinstance(value, ast.FormattedValue) and value.format_spec is not None and an_instant(value.value)
            for value in node.values
        ):
            report(node, scope, _UTC_FACE)  # `f"{x.started_at:%H:%M}"` is `x.started_at.strftime(...)`
        elif (isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load)
              and node.attr in ATHLETE_CALENDAR_ATTRIBUTES and an_instant(node.value)):
            report(node, scope, ATHLETE_CALENDAR_ATTRIBUTES[node.attr])
        for child in ast.iter_child_nodes(node):
            inner = scope
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                inner = child.name if scope == "<module>" else f"{scope}.{child.name}"
            walk(child, inner)

    walk(tree, "<module>")
    return found


def check_athlete_calendar(
    root: Path | None = None, allowlist: Mapping[tuple[str, str, str], str] | None = None,
) -> CheckResult:
    """Every day and every clock time `traen/` reads off a stored instant is the athlete's.

    A `UTCDateTime` column reads back naive UTC. Anywhere in `traen/` but `traen/timezone.py`, this fails
    on a calendar or clock read off such an instant (`.date()`, `.isocalendar()`, `.hour`, `.strftime()`,
    `format(x, spec)`, `f"{x:%H:%M}"`, …: `ATHLETE_CALENDAR_METHODS` and `ATHLETE_CALENDAR_ATTRIBUTES`),
    on `.astimezone()` with no zone, and on `.astimezone(zone)` of such an instant (it takes it for
    process-local time, and a test under `TZ=UTC` passes on that); a `.replace()` between is seen through,
    except one stamping a zone before `.astimezone`. Receivers are names of `UTCDateTime` columns under
    `traen/db` (a model that copies one keeps its name: `sync_health.SyncAttempt.completed_at`); a renamed
    variable escapes. Each `ATHLETE_CALENDAR_ALLOWLIST`
    entry is (file, function, expression) with a reason; a stale one fails. Why: such a read is UTC's day
    or clock, not the athlete's. Fix: `athlete_day(x)`, `athlete_local(x)` or `utc_bounds_for_local_days`.
    """
    base = root if root is not None else _paths.ROOT
    allowed = ATHLETE_CALENDAR_ALLOWLIST if allowlist is None else allowlist
    names = stored_instant_names(base / "traen" / "db")
    offences: list[str] = []
    matched: set[tuple[str, str, str]] = set()
    for path in _iter_py(base / "traen"):
        rel = path.relative_to(base).as_posix()
        if rel == ATHLETE_CALENDAR_HOME:
            continue
        for line, scope, expression, reads in _athlete_calendar_offences(
            parsed(path), names
        ):
            key = (rel, scope, expression)
            if key in allowed:
                matched.add(key)
                continue
            offences.append(f"{rel}:{line} in {scope}: `{expression}` reads {reads}")
    stale = [
        f"{rel} in {scope}: `{expression}` no longer occurs — remove its allowlist entry"
        for rel, scope, expression in sorted(set(allowed) - matched)
    ]
    if offences or stale:
        detail = []
        if offences:
            detail.append(
                "a stored instant reads back NAIVE UTC: its own calendar is UTC's, and `.astimezone` "
                "takes it for process-local time (traen.timezone converts):\n"
                + "\n".join(f"  - {o}" for o in offences)
            )
        if stale:
            detail.append("allowlisted sites that are gone:\n" + "\n".join(f"  - {s}" for s in stale))
        return CheckResult("athlete-calendar", False, "\n".join(detail))
    return CheckResult(
        "athlete-calendar", True,
        f"every day and clock read off {len(names)} stored-instant names goes through traen.timezone; "
        f"{len(allowed)} site(s) allowlisted by name (file, function, expression).",
    )


#: The one home of ISO-week and Monday math (``check_iso_week_home``).
ISO_WEEK_HOME = "traen/plan/dates.py"
_OVERVIEW_OFF_PLAN = (
    "the overview brief imports nothing under traen.plan (overview-measured-only), and the home is there"
)
#: Copies that must stay outside the home, as (file, function, expression) with the reason.
ISO_WEEK_ALLOWLIST: dict[tuple[str, str, str], str] = {
    ("traen/analytics/overview/prepare.py", "recent_weeks", "dt.timedelta(days=today.weekday())"): _OVERVIEW_OFF_PLAN,
    ("traen/analytics/overview/sections_context.py", "as_of_line", "data.today.isocalendar()"): _OVERVIEW_OFF_PLAN,
    ("traen/analytics/overview/sections_context.py", "as_of_line", "-W{iso.week}"): _OVERVIEW_OFF_PLAN,
    ("traen/analytics/overview/sections_training.py", "weekly", "start.isocalendar()"): _OVERVIEW_OFF_PLAN,
    ("traen/analytics/overview/sections_training.py", "weekly", "-W{iso.week}"): _OVERVIEW_OFF_PLAN,
}


def _reads_weekday(node: ast.AST) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "weekday"
            and not node.args and not node.keywords)


def _iso_week_copies(tree: ast.AST) -> list[tuple[int, str, str, str]]:
    """``(line, scope, expression, what it computes)`` for each ISO-week or Monday computation. An
    f-string's expression is its label part alone (``-W{iso.week}``), a key that survives an edit to
    the rest of the text."""
    found: list[tuple[int, str, str, str]] = []

    def walk(node: ast.AST, scope: str) -> None:
        what, expression = None, None
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr in ("isocalendar", "fromisocalendar"):
            what = "an ISO week or its days: iso_week_of, week_monday, week_span"
        elif isinstance(node, ast.Call) and (getattr(node.func, "id", None) or getattr(node.func, "attr", None)) \
                == "timedelta" and any(
                    _reads_weekday(inner) for arg in (*node.args, *(k.value for k in node.keywords))
                    for inner in ast.walk(arg)):
            what = "a week's Monday or Sunday: monday_of, sunday_of"
        elif isinstance(node, ast.Subscript) and _reads_weekday(node.slice):
            what = "a weekday's code or name: weekday_code, weekday_name, weekday_abbr"
        elif isinstance(node, ast.JoinedStr):
            labels = [
                field for text, field in zip(node.values, node.values[1:])
                if isinstance(text, ast.Constant) and isinstance(text.value, str) and text.value.endswith("-W")
                and isinstance(field, ast.FormattedValue)
            ]
            if labels:
                what, expression = "an ISO week label: iso_week_of", f"-W{{{ast.unparse(labels[0].value)}}}"
        if what is not None:
            found.append((node.lineno, scope, expression or ast.unparse(node), what))
        for child in ast.iter_child_nodes(node):
            inner = scope
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                inner = child.name if scope == "<module>" else f"{scope}.{child.name}"
            walk(child, inner)

    walk(tree, "<module>")
    return found


def check_iso_week_home(
    root: Path | None = None, allowlist: Mapping[tuple[str, str, str], str] | None = None,
) -> CheckResult:
    """ISO-week and Monday math lives in `traen/plan/dates.py` and nowhere else in `traen/`.

    Anywhere in `traen/` but `ISO_WEEK_HOME`, this fails on `.isocalendar()` and `.fromisocalendar()`,
    on a `timedelta(...)` whose arguments read `.weekday()` (a week's Monday or Sunday), on a subscript
    indexed by `.weekday()` (a weekday table: a code, a name, an abbreviation) and on an f-string that
    builds a `…-W{…}` label. A comparison (`day.weekday() == 0`) and a slice (`WEEKDAY_CODES[i + 1:]`)
    pass. Each `ISO_WEEK_ALLOWLIST` entry is (file, function, expression) with a reason; a stale one
    fails. Why: the math had about 33 copies, each with its own edge (a span that ends before it
    starts, a week label unpadded, a week-53 year), and two views of one dashboard that disagree about
    which week a day fell in is a bug the athlete sees first. Fix: `iso_week_of`, `week_monday`,
    `week_span`, `monday_of`, `sunday_of`, `iso_weeks_between`, `iso_weeks_back`, `weekday_code`,
    `weekday_name`, `weekday_abbr`. `root` and `allowlist` are for tests.
    """
    name = "iso-week-home"
    base = root if root is not None else _paths.ROOT
    allowed = ISO_WEEK_ALLOWLIST if allowlist is None else allowlist
    offences: list[str] = []
    matched: set[tuple[str, str, str]] = set()
    for path in _iter_py(base / "traen"):
        rel = path.relative_to(base).as_posix()
        if rel == ISO_WEEK_HOME:
            continue
        for line, scope, expression, what in _iso_week_copies(parsed(path)):
            key = (rel, scope, expression)
            if key in allowed:
                matched.add(key)
                continue
            offences.append(f"{rel}:{line} in {scope}: `{expression}` computes {what}")
    stale = [
        f"{rel} in {scope}: `{expression}` no longer occurs — remove its allowlist entry"
        for rel, scope, expression in sorted(set(allowed) - matched)
    ]
    if offences or stale:
        detail = []
        if offences:
            detail.append(
                f"ISO-week and Monday math has one home, {ISO_WEEK_HOME}; call it instead of a copy:\n"
                + "\n".join(f"  - {o}" for o in offences)
            )
        if stale:
            detail.append("allowlisted sites that are gone:\n" + "\n".join(f"  - {s}" for s in stale))
        return CheckResult(name, False, "\n".join(detail))
    return CheckResult(
        name, True, f"ISO-week and Monday math is {ISO_WEEK_HOME}'s alone; {len(allowed)} site(s) allowlisted.",
    )


#: The one door from an untrusted string to a filesystem path (``check_contained_paths``),
#: and the module that defines it.
CONTAINED_PATH_HELPER = "contained_path"
CONTAINED_PATH_MODULE = "traen/app/paths.py"

#: FastAPI's route decorators (``@router.get(...)`` and the rest). ``add_api_route(path,
#: endpoint)`` registers a route the same way, spelled as a call.
_ROUTE_DECORATORS = frozenset({"get", "post", "put", "patch", "delete", "head", "options", "api_route", "websocket"})
#: Calls that make a path of a string or open one, by the last part of their name:
#: ``Path(dist, name)``, ``dist.joinpath(name)``, ``FileResponse(name)``.
_PATH_CALLS = frozenset({
    "Path", "PurePath", "PosixPath", "WindowsPath", "PurePosixPath", "PureWindowsPath",
    "joinpath", "FileResponse", "StaticFiles",
})
#: The same by their full spelling: ``open`` and the ``os`` functions that take a path.
#: Every call under :data:`_PATH_MODULES` counts as well.
_PATH_FUNCTIONS = frozenset({
    "open", "io.open", "os.open", "os.stat", "os.lstat", "os.remove", "os.unlink", "os.rmdir",
    "os.mkdir", "os.makedirs", "os.listdir", "os.scandir", "os.walk", "os.rename", "os.replace",
    "os.readlink", "os.symlink", "os.link", "os.chmod", "os.utime", "os.access",
})
_PATH_MODULES = ("os.path.", "posixpath.", "ntpath.", "shutil.")
#: String methods whose result is text made from the string, as untrusted as the string
#: (``full_path.lstrip("/")``). What else a string answers (``startswith``, ``count``) is
#: not text a path is made of.
_TEXT_METHODS = frozenset({
    "strip", "lstrip", "rstrip", "lower", "upper", "casefold", "title", "capitalize", "swapcase",
    "replace", "removeprefix", "removesuffix", "split", "rsplit", "splitlines", "partition",
    "rpartition", "join", "format", "format_map", "expandtabs", "zfill", "ljust", "rjust",
    "center", "translate", "encode", "decode",
})
#: Functions that hand the text back: ``str(name)``, ``unquote(name)``.
_TEXT_FUNCTIONS = frozenset({"str", "bytes", "fspath", "fsdecode", "fsencode", "unquote", "unquote_plus"})


def _admits_free_text(annotation: ast.expr | None) -> bool:
    """Whether a parameter's or a field's type admits free text: ``str`` anywhere in it
    (``str | None``, ``list[str]``, the type inside ``Annotated[...]``, a mapping's
    values), or no annotation at all, which FastAPI reads as a string. A ``Literal`` is
    a closed set, and ``Annotated``'s metadata (a ``Field(description=...)``) is not the
    type."""
    if annotation is None:
        return True
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        try:
            return _admits_free_text(ast.parse(annotation.value, mode="eval").body)
        except SyntaxError:
            return False
    if isinstance(annotation, (ast.Name, ast.Attribute)):
        return dotted(annotation) in {"str", "builtins.str"}
    if isinstance(annotation, ast.BinOp):
        return _admits_free_text(annotation.left) or _admits_free_text(annotation.right)
    if isinstance(annotation, ast.Subscript):
        head = (dotted(annotation.value) or "").rsplit(".", 1)[-1]
        if head in {"Literal", "ClassVar"}:
            return False
        args = list(annotation.slice.elts) if isinstance(annotation.slice, ast.Tuple) else [annotation.slice]
        if head == "Annotated":
            args = args[:1]
        elif head in {"dict", "Dict", "Mapping", "MutableMapping"}:
            args = args[1:]  # a value is what a subscript reads
        return any(_admits_free_text(arg) for arg in args)
    return False


def _is_dependency(annotation: ast.expr | None, default: ast.expr | None) -> bool:
    """A FastAPI dependency (``Depends(...)`` or ``Security(...)``, as the default or in
    ``Annotated``): the server resolves it, the request does not choose it."""
    def injected(node: ast.expr | None) -> bool:
        return isinstance(node, ast.Call) and (dotted(node.func) or "").rsplit(".", 1)[-1] in {
            "Depends", "Security"}
    if injected(default):
        return True
    if isinstance(annotation, ast.Subscript) and (dotted(annotation.value) or "").endswith("Annotated"):
        metadata = annotation.slice.elts[1:] if isinstance(annotation.slice, ast.Tuple) else []
        return any(injected(item) for item in metadata)
    return False


def _request_model(annotation: ast.expr | None) -> str | None:
    """The class a parameter's annotation names, through ``Annotated[...]``,
    ``Optional[...]`` and ``... | None``; None when it names something else."""
    node = annotation
    while node is not None:
        head = (dotted(node.value) or "").rsplit(".", 1)[-1] if isinstance(node, ast.Subscript) else ""
        if head in {"Annotated", "Optional"}:
            node = node.slice.elts[0] if isinstance(node.slice, ast.Tuple) else node.slice
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            members = [m for m in (node.left, node.right) if not (isinstance(m, ast.Constant) and m.value is None)]
            if len(members) != 1:
                return None
            node = members[0]
        else:
            break
    name = dotted(node) if node is not None else None
    return name.rsplit(".", 1)[-1] if name else None


def _from_imports(tree: ast.Module, path: Path, base: Path) -> dict[str, tuple[str, str]]:
    """``local name -> (module, imported name)`` for every ``from ... import ...`` in a
    module, relative imports resolved against its package."""
    package = _package_of(path, base)
    return {
        alias.asname or alias.name: (module, alias.name)
        for node in walked(tree) if isinstance(node, ast.ImportFrom) and (module := resolve_from(node, package))
        for alias in node.names
    }


def _model_text_fields(
    name: str, path: Path, tree: ast.Module, base: Path, depth: int = 0,
) -> set[str]:
    """The free-text fields of the request model ``name``: the ``str`` fields of a class
    defined in the tree (its bases' too), or ``filename`` for an ``UploadFile``."""
    if name == "UploadFile":
        return {"filename"}
    if depth > 4:
        return set()
    cls = next((n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name), None)
    if cls is None:
        source = _from_imports(tree, path, base).get(name)
        found = _module_file(source[0], base) if source else None
        return _model_text_fields(source[1], found, parsed(found), base, depth + 1) if found else set()
    fields = {
        stmt.target.id for stmt in cls.body
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and _admits_free_text(stmt.annotation)
    }
    for parent in cls.bases:
        if parent_name := (dotted(parent) or "").rsplit(".", 1)[-1]:
            fields |= _model_text_fields(parent_name, path, tree, base, depth + 1)
    return fields


def _untrusted_parameters(
    func: ast.FunctionDef | ast.AsyncFunctionDef, path: Path, tree: ast.Module, base: Path,
) -> set[str]:
    """The names in an entry point that hold text a caller chose: each parameter whose
    type admits free text, and ``param.field`` for each free-text field of a request
    model; never a dependency the server resolves."""
    args = func.args
    positional = [*args.posonlyargs, *args.args]
    defaults: list[ast.expr | None] = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    names: set[str] = set()
    for arg, default in [*zip(positional, defaults), *zip(args.kwonlyargs, args.kw_defaults)]:
        if arg.arg in {"self", "cls"} or _is_dependency(arg.annotation, default):
            continue
        if _admits_free_text(arg.annotation):
            names.add(arg.arg)
        elif (model := _request_model(arg.annotation)) is not None:
            names.update(f"{arg.arg}.{field}" for field in _model_text_fields(model, path, tree, base))
    return names


def _function_body_nodes(func: ast.FunctionDef | ast.AsyncFunctionDef):
    """Every node in a function's body, nested functions included (a closure sees the
    enclosing function's names)."""
    for stmt in func.body:
        yield from ast.walk(stmt)


def _carries_untrusted(node: ast.AST | None, untrusted: set[str]) -> bool:
    """Whether ``node``'s value is text made from an untrusted name: the name itself, an
    f-string, ``+`` or ``%`` with it, a slice of it, a string method's result, or
    ``str()``/``unquote()`` of it. A path built from it is not text, and is reported
    where it is built."""
    if node is None:
        return False
    if isinstance(node, (ast.Name, ast.Attribute)):
        return dotted(node) in untrusted
    if isinstance(node, ast.JoinedStr):
        return any(_carries_untrusted(v, untrusted) for v in node.values)
    if isinstance(node, (ast.FormattedValue, ast.Starred, ast.NamedExpr, ast.Await, ast.Subscript)):
        return _carries_untrusted(node.value, untrusted)
    if isinstance(node, ast.BinOp):
        return isinstance(node.op, (ast.Add, ast.Mod)) and (
            _carries_untrusted(node.left, untrusted) or _carries_untrusted(node.right, untrusted))
    if isinstance(node, ast.IfExp):
        return _carries_untrusted(node.body, untrusted) or _carries_untrusted(node.orelse, untrusted)
    if isinstance(node, ast.BoolOp):
        return any(_carries_untrusted(v, untrusted) for v in node.values)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return any(_carries_untrusted(e, untrusted) for e in node.elts)
    if isinstance(node, ast.Call):
        called = dotted(node.func) or ""
        args = [*node.args, *(k.value for k in node.keywords)]
        if called.startswith(_PATH_MODULES):
            return False
        if isinstance(node.func, ast.Attribute) and node.func.attr in _TEXT_METHODS:
            return _carries_untrusted(node.func.value, untrusted) or (
                node.func.attr in {"join", "format", "format_map"}
                and any(_carries_untrusted(a, untrusted) for a in args))
        return called.rsplit(".", 1)[-1] in _TEXT_FUNCTIONS and any(_carries_untrusted(a, untrusted) for a in args)
    return False


def _target_names(target: ast.AST) -> list[str]:
    """The dotted names an assignment target binds: ``a``, ``a, b``, ``self.a``."""
    if isinstance(target, (ast.Name, ast.Attribute)):
        name = dotted(target)
        return [name] if name else []
    if isinstance(target, (ast.Tuple, ast.List)):
        return [n for elt in target.elts for n in _target_names(elt)]
    if isinstance(target, ast.Starred):
        return _target_names(target.value)
    return []


def _untrusted_closure(func: ast.FunctionDef | ast.AsyncFunctionDef, seeds: set[str]) -> set[str]:
    """Every name in ``func`` that holds untrusted text: the seeds, and each name
    assigned or looped from an expression that carries one. Flow-insensitive: a name
    that ever holds untrusted text is untrusted in the whole function."""
    untrusted = set(seeds)
    changed = True
    while changed:
        changed = False
        for node in _function_body_nodes(func):
            targets: list[ast.AST] = []
            value: ast.AST | None = None
            if isinstance(node, ast.Assign):
                targets, value = list(node.targets), node.value
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
                targets, value = [node.target], node.value
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                targets, value = [node.target], node.iter
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                targets, value = [node.optional_vars], node.context_expr
            if not _carries_untrusted(value, untrusted):
                continue
            for name in (n for target in targets for n in _target_names(target)):
                if name not in untrusted:
                    untrusted.add(name)
                    changed = True
    return untrusted


def _untrusted_handoffs(
    func: ast.FunctionDef | ast.AsyncFunctionDef, untrusted: set[str],
    defs: dict[str, ast.FunctionDef | ast.AsyncFunctionDef],
) -> list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, set[str]]]:
    """Each call from ``func`` to a function of the same module that hands it untrusted
    text, with the callee's parameters (and ``param.field`` names) that receive it."""
    handoffs = []
    for node in _function_body_nodes(func):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in defs):
            continue
        callee = defs[node.func.id].args
        positional = [*callee.posonlyargs, *callee.args]
        keywords = {p.arg for p in [*positional, *callee.kwonlyargs]}
        received: set[str] = set()

        def give(param: str, expr: ast.expr) -> None:
            if _carries_untrusted(expr, untrusted):
                received.add(param)
            if isinstance(expr, ast.Name):  # a request model handed on whole: its text fields go with it
                prefix = expr.id + "."
                received.update(param + "." + name[len(prefix):] for name in untrusted if name.startswith(prefix))

        for i, arg in enumerate(node.args):
            if isinstance(arg, ast.Starred):
                if _carries_untrusted(arg.value, untrusted):
                    received.update(p.arg for p in positional[i:])
                    received.update([callee.vararg.arg] if callee.vararg else [])
                break
            if i < len(positional):
                give(positional[i].arg, arg)
            elif callee.vararg:
                give(callee.vararg.arg, arg)
        for kw in node.keywords:
            if kw.arg is None:
                if _carries_untrusted(kw.value, untrusted):
                    received.update(keywords)
            elif kw.arg in keywords:
                give(kw.arg, kw.value)
            elif callee.kwarg:
                give(callee.kwarg.arg, kw.value)
        if received:
            handoffs.append((defs[node.func.id], received))
    return handoffs


def _untrusted_path_joins(func: ast.FunctionDef | ast.AsyncFunctionDef, untrusted: set[str]) -> list[ast.AST]:
    """The nodes in ``func`` where untrusted text becomes a path or names a file."""
    joins: list[ast.AST] = []
    for node in _function_body_nodes(func):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            if _carries_untrusted(node.left, untrusted) or _carries_untrusted(node.right, untrusted):
                joins.append(node)
        elif isinstance(node, ast.Call):
            called = dotted(node.func) or ""
            last = node.func.attr if isinstance(node.func, ast.Attribute) else called
            if (last in _PATH_CALLS or called in _PATH_FUNCTIONS or called.startswith(_PATH_MODULES)) and any(
                    _carries_untrusted(a, untrusted) for a in [*node.args, *(k.value for k in node.keywords)]):
                joins.append(node)
    return joins


def check_contained_paths(root: Path | None = None) -> CheckResult:
    """An untrusted string becomes a filesystem path only through `contained_path` (`traen/app/paths.py`).

    Under `traen/app/`, untrusted is a free-text parameter (`str`, `str | None`, `list[str]`, unannotated)
    of a route handler or a public tool in `traen/app/tools/`, a `str` field of a request model defined in
    the tree, an `UploadFile`'s `filename`, text built from any of these, and the same-module parameter it
    is passed to. It fails when such a value reaches a `/` join or a call in `_PATH_CALLS` (`Path`,
    `joinpath`, `FileResponse` …), `_PATH_FUNCTIONS` (`open`, `os` path calls) or `_PATH_MODULES`
    (`os.path.*`, `shutil.*` …); calls into other modules are not followed. Why: neither uvicorn nor
    Starlette removes dot segments, so a joined request path can read any file. Fix:
    `contained_path(root, untrusted)`, its result under a name of its own (statement order is ignored).
    Incident: 2026-10-03 — the SPA catch-all served `dist / full_path` and read the source before login.
    """
    base = root if root is not None else _paths.ROOT
    app_dir = base / "traen" / "app"
    offenders: list[str] = []
    helper = base / CONTAINED_PATH_MODULE
    if not helper.is_file() or not any(
            isinstance(node, ast.FunctionDef) and node.name == CONTAINED_PATH_HELPER
            for node in parsed(helper).body):
        offenders.append(
            f"{CONTAINED_PATH_MODULE} defines no {CONTAINED_PATH_HELPER}() — teach this check where the door is now")
    entry_points = 0
    for path in sorted(app_dir.rglob("*.py")) if app_dir.is_dir() else []:
        rel = path.relative_to(base).as_posix()
        tree = parsed(path)
        defs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        registrations = [
            node for node in walked(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_api_route"
        ]
        endpoints = [
            node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "endpoint"), None)
            for node in registrations
        ]
        registered = {node.id for node in endpoints if isinstance(node, ast.Name)}
        is_tool_module = app_dir / "tools" in path.parents
        seeds: dict[ast.AST, set[str]] = {}
        for node in walked(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            is_route = node.name in registered or any(
                isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in _ROUTE_DECORATORS
                for d in node.decorator_list)
            is_tool = is_tool_module and defs.get(node.name) is node and not node.name.startswith("_")
            if is_route or is_tool:
                entry_points += 1
                seeds[node] = _untrusted_parameters(node, path, tree, base)
        analysed: dict[ast.AST, set[str]] = {}
        pending = [func for func, names in seeds.items() if names]
        while pending:
            func = pending.pop()
            untrusted = _untrusted_closure(func, seeds[func])
            if analysed.get(func) == untrusted:
                continue
            analysed[func] = untrusted
            for callee, received in _untrusted_handoffs(func, untrusted, defs):
                known = seeds.setdefault(callee, set())
                if not received <= known:
                    known |= received
                    pending.append(callee)
        lines: set[int] = set()
        for func, untrusted in analysed.items():
            for node in _untrusted_path_joins(func, untrusted):
                if node.lineno not in lines:
                    lines.add(node.lineno)
                    offenders.append(f"{rel}:{node.lineno} in {func.name}(): {ast.unparse(node)[:100]}")
    if entry_points == 0:
        offenders.append("found no route handler or tool under traen/app — teach this check where they are now")
    if offenders:
        return CheckResult(
            "contained-paths", False,
            "An untrusted string reaches a filesystem path other than through "
            "traen.app.paths.contained_path() (a route or tool parameter, a request model's text "
            "field, or text made from one):\n"
            + "\n".join(f"  - {o}" for o in sorted(offenders))
            + "\nResolve it with contained_path(root, untrusted) and use the path it returns; "
            "None means it names nothing inside root.",
        )
    return CheckResult(
        "contained-paths", True,
        f"no route or tool parameter reaches a filesystem path except through contained_path() "
        f"({entry_points} entry points read).",
    )


#: The package the stored pages are built and served from (WP21): its import closure is what a page
#: can read.
PAGES_PACKAGE = "traen/pages"

#: The cache's own tables, which ``traen.pages.cache`` reads and writes to serve a page, and the
#: record of what is served (``traen.pages.views``, WP22), which no page's builder reads: enumerated
#: per module, so another module naming them still fails.
PAGE_CACHE_OWN_READS = {
    ("traen/pages/cache.py", "page_cache"),
    ("traen/pages/cache.py", "athlete_data_versions"),
    ("traen/pages/views.py", "page_views"),
}

#: SQL that reads or writes a table, in a string the code runs (docstrings are prose).
_SQL_TABLE_VERBS = r"(?:from|join|into|update)\s+\"?"


def check_page_cache_reads() -> CheckResult:
    """No module a stored page imports reads a table the page cache treats as unread (WP21, D47).

    Walks the first-party import closure of `traen/pages/` and fails a module in it that names the ORM
    class of a table in `traen.pages.cache.UNREAD_TABLES` (imported, used by name, or as a module
    attribute), except the module defining it, or runs SQL (`FROM`/`JOIN`/`INTO`/`UPDATE`) on one in a
    string that is not a docstring, except the cache's own tables (`PAGE_CACHE_OWN_READS`). Module-level,
    so a name in an uncalled function fails too; a read assembled at run time is not seen.
    Why: a page is served until the athlete's data version moves, and only a write to a table in
    `page_tables()` moves it, so a page reading an unread table would stay stale. Fix: take the table off
    `UNREAD_TABLES` and give it the version trigger in a migration
    (`tests/traen/pages/test_page_cache_schema.py`), or stop the read.
    """
    name = "page-cache-reads"
    from traen.db.base import Base
    from traen.db.session import register_models
    from traen.pages.cache import UNREAD_TABLES, page_tables

    register_models()
    classes: dict[str, list[tuple[str, str]]] = {}
    for mapper in Base.registry.mappers:
        table = mapper.local_table.name
        if table in UNREAD_TABLES:
            module = mapper.class_.__module__.replace(".", "/") + ".py"
            classes.setdefault(table, []).append((mapper.class_.__name__, module))
    read_tables = page_tables()
    read_classes = {mapper.class_.__name__ for mapper in Base.registry.mappers
                    if mapper.local_table.name in read_tables}
    entries = sorted((_paths.ROOT / PAGES_PACKAGE).rglob("*.py"))
    if not entries:
        return CheckResult(name, False, f"MISSING: {PAGES_PACKAGE}/")
    _edges, seen = _import_edges(entries)
    sql = {table: re.compile(_SQL_TABLE_VERBS + re.escape(table) + r"\b", re.IGNORECASE) for table in UNREAD_TABLES}
    offenders: list[str] = []
    reads_seen: set[str] = set()
    for rel in sorted(seen):
        tree = parsed(_paths.ROOT / rel)
        named = _names_in_code(tree)
        reads_seen |= {cls for cls in read_classes if cls in named}
        prose = docstring_nodes(tree)
        strings = [node.value for node in walked(tree)
                   if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose]
        for table, defined in classes.items():
            for cls, module in defined:
                if rel != module and cls in named:
                    offenders.append(f"{rel} names {cls} ({table})")
        for table, pattern in sql.items():
            if (rel, table) not in PAGE_CACHE_OWN_READS and any(pattern.search(s) for s in strings):
                offenders.append(f"{rel} runs SQL on {table}")
    if offenders:
        return CheckResult(
            name, False,
            "A module the pages import reads a table the page cache treats as unread, so a write to it "
            "would leave a stale page served. Take the table off traen.pages.cache.UNREAD_TABLES and give it "
            "the bump trigger in a migration (or stop the read):\n" + "\n".join(f"  - {o}" for o in offenders),
        )
    if not reads_seen:
        # A walk that found no page table read at all walked nothing: the pages read their data.
        return CheckResult(name, False, f"the closure of {PAGES_PACKAGE}/ names no page table's model: a broken walk")
    return CheckResult(
        name, True,
        f"The pages' closure ({len(seen)} modules, naming {len(reads_seen)} page-table models) reads none of the "
        f"{len(UNREAD_TABLES)} unread tables (module-level; see the docstring).",
    )


#: The model jobs: the code that sends athlete data to a model (the swim-report parse, the shoe pick)
#: and the model layer itself. A glob or a file, each under the tree's root.
MODEL_JOB_ENTRIES = ("traen/llm/**/*.py", "traen/interactions/swim_jobs.py", "traen/shoes/pick_job.py")
#: The plan store's modules (its write package, and its read, which sits below the analytics in
#: ``traen.plan``: a move down a layer must not take a module out of the guard that protects it), its
#: models' module, and the one module allowed to import those models (``register_models`` imports
#: every models module, so the closure reaches it through any session).
PLAN_STORE_MODULES = ("traen.coach.items", "traen.plan.items_read")
PLAN_STORE_MODELS = "traen/db/plan_item_models.py"
#: The one module a model job's closure may import a fenced models module from.
MODEL_JOB_MODELS_IMPORTER = "traen/db/session.py"
PLAN_STORE_SYMBOLS = ("PlanItem", "PlanItemRevision")
#: A module every model job's closure holds: the walk is broken without it.
MODEL_JOB_SANITY_MODULE = "traen/llm/accounting.py"


def _model_job_fence(
    name: str, *, packages: tuple[str, ...], models: str, symbols: tuple[str, ...],
    sql_tables: tuple[str, ...], named_tables: tuple[str, ...], said: str, kept: str,
) -> CheckResult:
    """The walk both model-job fences share (`store-not-in-model-jobs`, `page-cache-not-in-model-jobs`):
    the first-party import closure of `MODEL_JOB_ENTRIES` (`_import_edges`, package inits included).
    A module in it fails that imports one of `packages` or below; imports `models` but from
    `traen/db/session.py` (whose `register_models` imports every models module, so the closure reaches
    it through any session); names one of `symbols` (imported, by name or as a module attribute)
    outside `models`; runs SQL
    (`FROM`/`JOIN`/`INTO`/`UPDATE`) on one of `sql_tables` in a string that is not a docstring; or,
    outside `models`, holds a string equal to one of `named_tables` (a `Table()`, a reflection). An
    entry that matches no file fails ("teach the check"), and so does a closure without
    `MODEL_JOB_SANITY_MODULE` (a broken walk). Module-level: a read assembled at run time is not seen.
    """
    entries: list[Path] = []
    for entry in MODEL_JOB_ENTRIES:
        found = sorted(_paths.ROOT.glob(entry))
        if not found:
            return CheckResult(name, False, f"MODEL_JOB_ENTRIES: {entry} matches no file; teach the check")
        entries += found
    seen = _import_edges(entries)[1]
    if MODEL_JOB_SANITY_MODULE not in seen:
        return CheckResult(name, False, f"the model jobs' closure lacks {MODEL_JOB_SANITY_MODULE}: a broken walk")
    sql = {table: re.compile(_SQL_TABLE_VERBS + re.escape(table) + r"\b", re.IGNORECASE) for table in sql_tables}
    models_module = models.removesuffix(".py").replace("/", ".")
    offenders: list[str] = []
    for rel in sorted(seen):
        path = _paths.ROOT / rel
        tree = parsed(path)
        for module in _imported_modules(path):
            if any(module == root or module.startswith(root + ".") for root in packages) or (
                    module == models_module and rel != MODEL_JOB_MODELS_IMPORTER):
                offenders.append(f"{rel} imports {module}")
        prose = docstring_nodes(tree)
        strings = [node.value for node in walked(tree)
                   if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose]
        offenders += [f"{rel} runs SQL on {table}" for table, pattern in sql.items()
                      if any(pattern.search(s) for s in strings)]
        if rel != models:
            offenders += [f"{rel} names {symbol}" for symbol in symbols if _references_symbol(tree, symbol)]
            offenders += [f"{rel} names the table {table}" for table in named_tables if table in strings]
    if offenders:
        return CheckResult(name, False, f"A model job reaches {said}:\n"
                           + "\n".join(f"  - {o}" for o in dict.fromkeys(offenders)))
    return CheckResult(name, True, f"The model jobs' closure ({len(seen)} modules from {len(entries)} entries) "
                                   f"reaches neither {kept} nor their tables (module-level; see the docstring).")


def check_store_not_in_model_jobs() -> CheckResult:
    """No model job reaches the plan store: its items are the planner's notes on the athlete's
    health and plan, never a model's input.

    `_model_job_fence` over the store's write package and its read (`PLAN_STORE_MODULES`), its models
    (`PlanItem`, `PlanItemRevision` in `traen/db/plan_item_models.py`), SQL on a fenced table
    (`readonly_grants.FENCED_TABLES`) or a counts view (`COUNT_VIEWS`), and a fenced table's name.
    Why: the model calls are detached background jobs over one athlete's record (the swim parse, the
    shoe pick); the item store holds what the athlete and his clinician said about his health, kept
    behind the read-only role's fence, and a model job's prompt is the one way it could leave the app.
    Fix: pass the job what it needs from its own tables, or stop the read.
    """
    from traen.db.readonly_grants import COUNT_VIEWS, FENCED_TABLES

    return _model_job_fence(
        "store-not-in-model-jobs", packages=PLAN_STORE_MODULES, models=PLAN_STORE_MODELS,
        symbols=PLAN_STORE_SYMBOLS, sql_tables=(*FENCED_TABLES, *COUNT_VIEWS), named_tables=tuple(FENCED_TABLES),
        said="the plan store, whose items must never be a model's input", kept="the plan store",
    )


#: The stored pages' package, their models' module, their models and their tables: what
#: ``page-cache-not-in-model-jobs`` keeps out of the model jobs.
PAGES_IMPORT = "traen.pages"
PAGE_CACHE_MODELS = "traen/db/page_cache_models.py"
PAGE_CACHE_SYMBOLS = ("PageCacheEntry", "AthleteDataVersion", "PageView")
PAGE_CACHE_TABLES = ("page_cache", "athlete_data_versions", "page_views")


def check_page_cache_not_in_model_jobs() -> CheckResult:
    """No model job reads a stored page: the Plan page (and Today, the Calendar, the Profile) copy
    item text into `page_cache.payload`, a route around `store-not-in-model-jobs`.

    `_model_job_fence` over `traen.pages`, `traen/db/page_cache_models.py` and its models
    (`PageCacheEntry`, `AthleteDataVersion`, `PageView`), and their tables (`page_cache`,
    `athlete_data_versions`, `page_views`) in SQL or by name.
    Why: the model calls are detached background jobs whose prompt is the one way athlete text could
    leave the app; the item store is fenced from them, and a stored page holds the same text.
    Fix: pass the job what it needs from its own tables, never a page.
    """
    return _model_job_fence(
        "page-cache-not-in-model-jobs", packages=(PAGES_IMPORT,), models=PAGE_CACHE_MODELS,
        symbols=PAGE_CACHE_SYMBOLS, sql_tables=PAGE_CACHE_TABLES, named_tables=PAGE_CACHE_TABLES,
        said="the stored pages, whose payloads hold the plan store's text", kept="the stored pages",
    )


#: The model jobs' queues: each module, its job model and that model's table (``job-claim-writes``).
JOB_QUEUES = {
    "traen/interactions/swim_jobs.py": ("SwimParseJob", "swim_parse_jobs"),
    "traen/shoes/pick_job.py": ("ShoePickJob", "shoe_pick_jobs"),
}
#: A job row's ownership: what ``traen.job_queue``'s claim, beat, settle and hand-back write.
JOB_OWNERSHIP_FIELDS = frozenset({"status", "attempts", "heartbeat_at"})
#: The writes of a job row that no claimant makes, each named by its function (a definition, not a word),
#: with why it cannot overwrite a claim.
JOB_WRITES_OUTSIDE_A_CLAIM = frozenset({
    # The athlete's Cancel: conditional on an active row, so a claimant's next attempt-bound write finds it gone.
    ("traen/interactions/swim_jobs.py", "cancel_active"),
    # A confirm marks the session's drafts written: a draft is settled, and no claim holds it.
    ("traen/interactions/swim_jobs.py", "settle_drafts"),
    # The sweep queues settled jobs again (a rested ``unavailable``, an older prompt revision).
    ("traen/shoes/pick_job.py", "enqueue"),
    # The athlete took their kind off a run: its settled job is asked again.
    ("traen/shoes/pick_job.py", "set_session_kind"),
})


def _job_row_writes(tree: ast.Module, model: str, table: str) -> list[tuple[str, str]]:
    """Each write of a ``model`` row's ownership in ``tree``, with the qualname of the function it sits in
    (``<module>`` at the top): an ``update(model)``, an assignment to a ``JOB_OWNERSHIP_FIELDS`` attribute
    (in a tuple too), or SQL that updates ``table`` in a string that is not a docstring."""
    prose = docstring_nodes(tree)
    sql = re.compile(r"\bupdate\s+\"?" + re.escape(table) + r"\b", re.IGNORECASE)
    found: list[tuple[str, str]] = []

    def targets(node: ast.AST):
        if isinstance(node, (ast.Tuple, ast.List)):
            for element in node.elts:
                yield from targets(element)
        else:
            yield node

    def visit(node: ast.AST, where: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                visit(child, child.name if where == "<module>" else f"{where}.{child.name}")
                continue
            if (isinstance(child, ast.Call) and child.args and isinstance(child.args[0], ast.Name)
                    and child.args[0].id == model
                    and ((isinstance(child.func, ast.Name) and child.func.id == "update")
                         or (isinstance(child.func, ast.Attribute) and child.func.attr == "update"))):
                found.append((where, f"update({model})"))
            elif isinstance(child, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                for target in (child.targets if isinstance(child, ast.Assign) else [child.target]):
                    found.extend((where, f".{t.attr} =") for t in targets(target)
                                 if isinstance(t, ast.Attribute) and t.attr in JOB_OWNERSHIP_FIELDS)
            elif (isinstance(child, ast.Constant) and isinstance(child.value, str) and id(child) not in prose
                  and sql.search(child.value)):
                found.append((where, f"SQL updating {table}"))
            visit(child, where)

    visit(tree, "<module>")
    return found


def check_job_claim_writes(root: Path | None = None) -> CheckResult:
    """A model job's row is written by its claimant only through ``traen.job_queue``, bound to the claim's
    attempt (WORKLOG D267).

    Scans the queues in ``JOB_QUEUES`` (the swim parse, the shoe pick) and fails a write of a job row's
    ownership (``status``, ``attempts``, ``heartbeat_at``) outside ``job_queue``'s helpers: an
    ``update(<job model>)``, an assignment to one of those attributes, or SQL updating the job's table.
    The writes no claimant makes are named one by one in ``JOB_WRITES_OUTSIDE_A_CLAIM``, each with why
    it cannot overwrite a claim; an entry that names no write fails too (stale), and so does a queue
    module that is gone ("teach the check"). Limit: by function and syntax, so a write inside an allowed
    function, or one assembled at run time, passes; ``tests/traen/app/test_swim_parse_jobs.py`` and
    ``tests/traen/test_shoe_pick_job.py`` hold the behaviour.
    Why: a slow worker whose job another adopted as stale used to land its outcome, or hand the row
    back, under the adopter: every write matched ``running`` alone. ``job_queue.owned`` matches the
    claim's attempt, and a write that skips it brings that back.
    Fix: write through ``job_queue.hold``, ``settle`` or ``requeue`` (or the queue's wrappers of them);
    a write no claimant makes joins ``JOB_WRITES_OUTSIDE_A_CLAIM`` with its reason.
    ``root`` points the check at a scratch ``traen/`` tree for its test.
    """
    name = "job-claim-writes"
    base = root if root is not None else _paths.TRAEN
    offenders: list[str] = []
    seen: set[tuple[str, str]] = set()
    for rel, (model, table) in JOB_QUEUES.items():
        path = base / rel.removeprefix("traen/")
        if not path.is_file():
            return CheckResult(name, False, f"JOB_QUEUES: {rel} is gone; teach the check")
        for where, what in _job_row_writes(parsed(path), model, table):
            if (rel, where) in JOB_WRITES_OUTSIDE_A_CLAIM:
                seen.add((rel, where))
            else:
                offenders.append(f"{rel}:{where} writes {what}")
    offenders += [f"JOB_WRITES_OUTSIDE_A_CLAIM names {rel}:{where}, which writes no job row: remove it"
                  for rel, where in sorted(JOB_WRITES_OUTSIDE_A_CLAIM - seen)]
    if offenders:
        return CheckResult(
            name, False,
            "A job row's ownership is written through traen.job_queue (hold, settle, requeue), bound to the "
            "claim's attempt:\n" + "\n".join(f"  - {o}" for o in dict.fromkeys(offenders)),
        )
    return CheckResult(
        name, True,
        f"The {len(JOB_QUEUES)} model-job queues write a job's ownership only through traen.job_queue, "
        f"besides the {len(JOB_WRITES_OUTSIDE_A_CLAIM)} writes no claimant makes.",
    )


#: Packages whose exceptions are database errors: a handler naming one of their exception
#: classes (resolved through the module's imports) can catch a database error. SQLAlchemy's
#: exceptions live in ``sqlalchemy.exc`` and ``sqlalchemy.orm.exc``.
DB_EXCEPTION_PACKAGES = ("psycopg", "psycopg2", "psycopg_pool", "asyncpg")
#: The calls that make a try body's own work database work: a broad handler around one of
#: these is a database handler for the traceback rule.
DB_WORK_CALLS = frozenset({
    "open_session", "session_scope", "use_athlete", "execute", "commit", "flush", "rollback",
    "connect", "scalar", "scalars", "begin", "begin_nested",
})
#: Calls that put their arguments into a printed or logged line.
DB_TEXT_SINKS = frozenset({
    "print", "echo", "secho", "write", "debug", "info", "warning", "warn", "error", "exception",
    "critical", "fatal", "log", "msg",
})
#: The ``traceback`` functions that render an exception's text.
DB_TRACEBACK_RENDERERS = frozenset({"format_exc", "print_exc", "format_exception", "print_exception"})


def _db_handler_children(node: ast.AST):
    """``node``'s descendants inside one except handler, without descending into a nested
    handler (judged on its own) or a nested function or class (it runs elsewhere)."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.ExceptHandler, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        yield child
        yield from _db_handler_children(child)


def _db_text_uses(
    handler: ast.ExceptHandler, *, traceback_too: bool, resolve: Callable[[ast.AST], str],
) -> list[str]:
    """The ways ``handler`` renders its exception as text (see ``check_no_db_exception_text``);
    ``resolve`` names what a name or attribute stands for through the module's imports."""
    name = handler.name
    found: list[str] = []

    def is_exc(node: ast.AST | None) -> bool:
        return name is not None and isinstance(node, ast.Name) and node.id == name

    for node in _db_handler_children(ast.Module(body=handler.body, type_ignores=[])):
        if isinstance(node, ast.FormattedValue) and is_exc(node.value):
            found.append(f"formats {{{name}}}")
        elif isinstance(node, ast.Attribute) and is_exc(node.value) and node.attr == "args":
            found.append(f"reads {name}.args")
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and (
            is_exc(node.right) or (isinstance(node.right, ast.Tuple) and any(is_exc(e) for e in node.right.elts))
        ):
            found.append(f"%-formats {name}")
        elif isinstance(node, ast.Call):
            func = node.func
            called = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            values = [*node.args, *(k.value for k in node.keywords if k.arg != "exc_info")]
            if isinstance(func, ast.Name) and called in {"str", "repr", "ascii", "format"} and node.args \
                    and is_exc(node.args[0]):
                found.append(f"{called}({name})")
            elif called == "format" and isinstance(func, ast.Attribute) and any(is_exc(v) for v in values):
                found.append(f".format({name})")
            elif called in DB_TEXT_SINKS and any(is_exc(v) for v in values):
                found.append(f"passes {name} to {called}()")
            if not traceback_too:
                continue
            if isinstance(func, ast.Attribute) and called == "exception":
                found.append("logs a traceback (.exception())")
            elif (isinstance(func, ast.Attribute) and called in DB_TRACEBACK_RENDERERS) or (
                    isinstance(func, ast.Name) and resolve(func) in {f"traceback.{r}" for r in DB_TRACEBACK_RENDERERS}):
                found.append(f"renders a traceback ({resolve(func).rsplit('.', 1)[-1]}())")
            for keyword in node.keywords:
                value = keyword.value
                if keyword.arg != "exc_info":
                    continue
                if isinstance(value, ast.Constant) and not value.value:
                    continue
                if isinstance(value, ast.Call) and isinstance(value.func, (ast.Name, ast.Attribute)) and (
                    getattr(value.func, "id", None) or getattr(value.func, "attr", None)
                ) == "loggable_traceback":
                    continue
                found.append(f"logs a traceback (exc_info={ast.unparse(value)})")
    return found


def check_no_db_exception_text(root: Path | None = None) -> CheckResult:
    """No code under `traen/` or `scripts/` prints, logs or stores the text of a possible database error.

    Handlers judged: one naming a class from `DB_EXCEPTION_PACKAGES`, `sqlalchemy.exc` or
    `sqlalchemy.orm.exc` (resolved through imports), and a broad one (`Exception`, `BaseException`, bare).
    Text is `str`/`repr`/`ascii`/`format` of the exception, an f-string field, `%` or `.format`,
    `exc.args`, or passing it to a `DB_TEXT_SINKS` call; a traceback (`exc_info=`, `.exception()`,
    `traceback.format_exc` and kin, by attribute or by a name imported from `traceback`) also fails
    where the handler names a database class or its try body calls `DB_WORK_CALLS`.
    Why: libpq quotes the connection string, password included, into the error.
    Fix: `traen.db.errors` (`safe_text`, `failure_text`, `error_fields`, `loggable_traceback`), or
    `type(exc).__name__` and `exc.sqlstate`. `root` is for tests.
    Incident: 2026-10-06 — a production password leaked into a session transcript through such text.
    """
    name = "no-db-exception-text"
    base = root if root is not None else _paths.ROOT
    offenders: list[str] = []
    for top in ("traen", "scripts"):
        if not (base / top).is_dir():
            continue
        for path in _iter_py(base / top):
            rel = path.relative_to(base).as_posix()
            tree = parsed(path)
            imported = bindings(tree, _package_of(path, base))

            def resolve(expr: ast.AST) -> str:
                return dotted(expr, imported) or ""

            for try_node in walked(tree):
                if not isinstance(try_node, (ast.Try, ast.TryStar)):
                    continue
                does_db_work = any(
                    isinstance(n, ast.Call) and (
                        getattr(n.func, "id", None) or getattr(n.func, "attr", None)
                    ) in DB_WORK_CALLS
                    for statement in try_node.body for n in ast.walk(statement)
                )
                for handler in try_node.handlers:
                    types = [] if handler.type is None else (
                        handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
                    )
                    caught = [resolve(t) for t in types]
                    names_db = any(
                        c.split(".")[0] in DB_EXCEPTION_PACKAGES
                        or c.startswith(("sqlalchemy.exc.", "sqlalchemy.orm.exc."))
                        for c in caught
                    )
                    broad = handler.type is None or any(c in {"Exception", "BaseException"} for c in caught)
                    if not (names_db or broad):
                        continue
                    uses = _db_text_uses(handler, traceback_too=names_db or does_db_work, resolve=resolve)
                    if uses:
                        offenders.append(f"{rel}:{handler.lineno} {', '.join(dict.fromkeys(uses))}")
    if offenders:
        return CheckResult(
            name, False,
            "A handler that can catch a database error turns the exception into text; libpq quotes the "
            "connection string, password included. Say it through traen.db.errors (safe_text, failure_text, "
            "error_fields, exc_info=loggable_traceback(exc)) or as type(exc).__name__ and its SQLSTATE:\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(name, True, "No handler that can catch a database error prints, logs or stores its text.")


#: The athlete's text and login, by the attribute names the models give them: an activity's ``title``, a
#: planned session's ``purpose``, ``notes`` and ``description``, a check-in's ``prompt``, a ``note``, a
#: comment's or suggestion's ``body``, a stored ``text``, a ``why``, an ``email``. A call (``x.title()``)
#: is not a read.
LOG_ATHLETE_TEXT_ATTRIBUTES = frozenset(
    {"title", "purpose", "notes", "note", "prompt", "description", "body", "text", "why", "email"}
)
#: The keys a Garmin payload carries the athlete's text or name under, read by subscript or ``.get``.
LOG_ATHLETE_TEXT_KEYS = frozenset(
    {"activityName", "description", "locationName", "ownerFullName", "ownerDisplayName"}
)
#: The methods a structlog or standard-library logger logs by, and ``bind``, which puts a value on every
#: later line of that logger.
LOG_METHODS = frozenset(
    {"debug", "info", "warning", "warn", "error", "exception", "critical", "fatal", "msg", "log", "bind"}
)


def _athlete_text_reads(call: ast.Call) -> list[str]:
    """The reads of the athlete's text among ``call``'s arguments (``check_log_no_athlete_text``)."""
    called = {id(n.func) for n in ast.walk(call) if isinstance(n, ast.Call)}
    found: list[str] = []
    for value in [*call.args, *(k.value for k in call.keywords)]:
        for node in ast.walk(value):
            if isinstance(node, ast.Attribute) and node.attr in LOG_ATHLETE_TEXT_ATTRIBUTES and id(node) not in called:
                found.append(f".{node.attr}")
            key = None
            if isinstance(node, ast.Subscript):
                key = node.slice
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" \
                    and node.args:
                key = node.args[0]
            if isinstance(key, ast.Constant) and key.value in LOG_ATHLETE_TEXT_KEYS:
                found.append(f"[{key.value!r}]")
    return found


def check_log_no_athlete_text(root: Path | None = None) -> CheckResult:
    """No logger call under `traen/` or `scripts/` passes the athlete's text.

    A logger call is `<receiver>.<method>(...)` with a `LOG_METHODS` method on a receiver whose source
    names a log (`logger`, `log`, `structlog.get_logger()`). Its arguments may not read an attribute in
    `LOG_ATHLETE_TEXT_ATTRIBUTES` (an activity's title, a session's purpose or notes, a check-in's prompt,
    an email) or a payload key in `LOG_ATHLETE_TEXT_KEYS` (a Garmin activity's name or place). What it
    cannot see: the text put in a variable first, a logger under a name without "log", a field it does not
    name, and `print`/`typer.echo` (a command's output; the doctor's is held by its own test).
    Why: a log line goes to the Scaleway Jobs' and the app's logs, which carry ids, counts and an
    exception's type, never the athlete's text (AGENTS.md, "Production and athlete data"). The sync logged
    a Garmin activity's name and a superseded self-report's title until 2026-12-12.
    Fix: name the row by its id (`provider_activity_id`, a session id) and say its sport, day or counts.
    A login passed as `subject` is not judged here yet: `record_seen` (`traen/db/tenancy.py`) logs one.
    That the scheduled commands print no email, and the doctor no adherence detail, is held by
    `tests/traen/commands/test_job_log_names.py`. `root` is for tests.
    """
    name = "log-no-athlete-text"
    base = root if root is not None else _paths.ROOT
    offenders: list[str] = []
    for top in ("traen", "scripts"):
        if not (base / top).is_dir():
            continue
        for path in _iter_py(base / top):
            rel = path.relative_to(base).as_posix()
            for node in walked(parsed(path)):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr in LOG_METHODS and "log" in ast.unparse(node.func.value).lower()):
                    continue
                reads = _athlete_text_reads(node)
                if reads:
                    offenders.append(f"{rel}:{node.lineno} reads {', '.join(dict.fromkeys(reads))}")
    if offenders:
        return CheckResult(
            name, False,
            "A logger call passes the athlete's text; a log carries ids, counts and types only. Name the row "
            "by its id and say its sport, day or counts:\n" + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(name, True, "No logger call passes an activity's title or name or other athlete text.")


#: The module that holds the literal list of fenced tables, and the list's name.
FENCED_LIST_MODULE = "traen/db/readonly_grants.py"
FENCED_LIST_NAME = "FENCED_TABLES"
#: The class attribute that marks an ORM model fenced (``__fenced__ = True``).
FENCED_MARK = "__fenced__"


def _assigned(node: ast.stmt, name: str) -> ast.expr | None:
    """The value ``node`` assigns to ``name`` (plain or annotated assignment), else None."""
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, ast.AnnAssign):
        targets = [node.target]
    else:
        return None
    if any(isinstance(t, ast.Name) and t.id == name for t in targets):
        return node.value
    return None


def _class_constant(cls: ast.ClassDef, name: str) -> object:
    for node in cls.body:
        value = _assigned(node, name)
        if isinstance(value, ast.Constant):
            return value.value
    return None


def check_fenced_tables(root: Path | None = None) -> CheckResult:
    """The ORM models marked fenced (``__fenced__ = True``) are exactly the literal ``FENCED_TABLES``.

    Reads ``FENCED_TABLES`` in ``traen/db/readonly_grants.py`` as a literal (a tuple or list of table
    names; anything computed fails), and every class under ``traen/`` whose body sets ``__fenced__ =
    True`` beside a literal ``__tablename__``. Fails on a marked model whose table is not listed, a
    listed table no model marks, a class that sets the mark without a literal ``__tablename__`` (a
    mixin or base: the mark is never inherited, because a scan of class bodies cannot follow it), a
    mark that is not a literal ``True``, or a list that is not a literal. ``test_readonly_grants``
    also compares the list with the mark as Python resolves it, inheritance included.
    Why: ``FENCED_TABLES`` is what the grant step revokes from the read-only role and checks for row-
    level security; a table holding athlete text that is left off it is readable by the operator's
    role after the next deploy. The list is the source and the marks are checked against it, never
    derived from them: a derived list shrinks with a dropped mark and passes (p2-security-read S1). The
    dependent-view and definer-function rules are checked on the database by the grant step itself.
    Fix: list the table in ``FENCED_TABLES`` and mark its model in the same PR (the test pinning the
    list changes with them); to unfence a table, remove both. ``root`` is for tests.
    """
    name = "fenced-tables"
    base = root if root is not None else _paths.ROOT
    tree = parsed(base / FENCED_LIST_MODULE)
    values = [v for v in (_assigned(node, FENCED_LIST_NAME) for node in tree.body) if v is not None]
    try:
        listed = ast.literal_eval(values[-1]) if values else None
    except ValueError:
        listed = None
    if not isinstance(listed, (tuple, list)) or not all(isinstance(t, str) for t in listed):
        return CheckResult(name, False, f"{FENCED_LIST_MODULE}: {FENCED_LIST_NAME} is not a literal tuple of names")
    offences: list[str] = []
    marked: dict[str, str] = {}
    for path in _iter_py(base / "traen"):
        rel = path.relative_to(base).as_posix()
        for node in walked(parsed(path)):
            if not isinstance(node, ast.ClassDef):
                continue
            values = [v for v in (_assigned(stmt, FENCED_MARK) for stmt in node.body) if v is not None]
            if not values:
                continue
            table = _class_constant(node, "__tablename__")
            if not all(isinstance(v, ast.Constant) and v.value is True for v in values):
                offences.append(f"{rel}: {node.name} sets {FENCED_MARK} to something other than a literal True")
            elif not isinstance(table, str):
                # A mixin or base carrying the mark would fence whatever inherits it, unseen here.
                offences.append(f"{rel}: {node.name} is marked fenced without a literal __tablename__ "
                                "(the mark is never inherited: set it on the model itself)")
            else:
                marked[table] = f"{rel}: {node.name}"
    offences += [f"{where} is marked fenced; {table} is not in {FENCED_LIST_NAME}"
                 for table, where in sorted(marked.items()) if table not in listed]
    offences += [f"{table} is in {FENCED_LIST_NAME}; no model marks it {FENCED_MARK} = True"
                 for table in sorted(set(listed) - set(marked))]
    if offences:
        return CheckResult(
            name, False,
            "The fenced models and FENCED_TABLES disagree (list the table and mark its model together):\n"
            + "\n".join(f"  - {o}" for o in offences),
        )
    return CheckResult(name, True, f"{len(listed)} fenced tables, each listed and marked.")


#: Where the refusal code's pattern is stated, once, and its name there.
REFUSAL_CODE_MODULE = "traen/db/tool_call_models.py"
REFUSAL_CODE_PATTERN_NAME = "REFUSAL_CODE_PATTERN"
#: The constructors that take a refusal's code, by name, with the code's position (or keyword ``code``).
REFUSAL_CODE_CALLS: dict[str, int] = {
    "CodedRefused": 0, "refused": 1, "PlanItemsRefused": 0, "BriefTokenRefused": 0, "QueryFailure": 0,
}
#: The plan write errors, which take a code by keyword only (``traen.coach.write.txn.PlanWriteError``).
REFUSAL_CODE_KEYWORD_CALLS = ("PlanWriteError", "PlanWriteConflict", "PastOrDoneRefused")
#: The one function that forwards its own ``code`` parameter: its callers are held to the rule instead.
REFUSAL_CODE_FORWARDERS = {("traen/app/tools/plan_gate.py", "refused")}
#: The coded refusals whose ``.code`` a handler passes on, as ``except <one> as exc: ... exc.code``.
REFUSAL_CODE_EXCEPTIONS = ("CodedRefused", "PlanItemsRefused", "BriefTokenRefused", "QueryFailure")
#: Every other ``.code`` a coded raise may pass, by file and expression, each a code its type holds to
#: traen's own: the item store's fault (``Fault.code`` is the ``Code`` Literal of
#: ``traen.coach.items.checks``) and the validation gate's first blocking finding (``Violation.code``,
#: set from ``traen.plan.validation``'s own literals), and the query tool's process answer, held to
#: ``sqlite_run.QUERY_CODES`` (its own literals) before it is raised.
REFUSAL_CODE_READS = {
    ("traen/coach/items/write.py", "fault.code"),
    ("traen/coach/write/validate.py", "blocking[0].code"),
    ("traen/analytics/training_query/sqlite_run.py", "code"),
}


def _caught_by_coded_handler(tree: ast.AST) -> dict[int, set[str]]:
    """Each node inside an ``except`` that catches a ``REFUSAL_CODE_EXCEPTIONS`` class ``as`` a name:
    the names so bound around it."""
    bound: dict[int, set[str]] = {}
    for handler in walked(tree):
        if not isinstance(handler, ast.ExceptHandler) or handler.name is None or handler.type is None:
            continue
        types = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
        if not any((getattr(t, "id", None) or getattr(t, "attr", None)) in REFUSAL_CODE_EXCEPTIONS for t in types):
            continue
        for statement in handler.body:
            for inner in ast.walk(statement):
                bound.setdefault(id(inner), set()).add(handler.name)
    return bound


def _refusal_code_pattern(base: Path) -> re.Pattern[str] | None:
    module = base / REFUSAL_CODE_MODULE
    if not module.is_file():
        return None
    values = [v for v in (_assigned(node, REFUSAL_CODE_PATTERN_NAME) for node in parsed(module).body) if v]
    if values and isinstance(values[-1], ast.Constant) and isinstance(values[-1].value, str):
        return re.compile(values[-1].value)
    return None


def _refusal_code_argument(call: ast.Call) -> tuple[str, ast.expr | None] | None:
    """The callee and the code a call of a coded constructor passes; None for any other call."""
    callee = getattr(call.func, "id", None) or getattr(call.func, "attr", None)
    keyword = next((kw.value for kw in call.keywords if kw.arg == "code"), None)
    if callee in REFUSAL_CODE_CALLS:
        at = REFUSAL_CODE_CALLS[callee]
        if len(call.args) > at and not isinstance(call.args[at], ast.Starred):
            return callee, call.args[at]
        return callee, keyword
    if callee in REFUSAL_CODE_KEYWORD_CALLS and keyword is not None:
        return callee, keyword
    return None


def check_refusal_codes(root: Path | None = None) -> CheckResult:
    """Every refusal code traen raises is a literal that fits the call record's pattern, or another refusal's.

    Under `traen/`, each call of a `REFUSAL_CODE_CALLS` constructor passes its code (at its position, or as
    `code=`), and each call of a `REFUSAL_CODE_KEYWORD_CALLS` error that passes `code=` passes it, as:
    a string literal that fits `REFUSAL_CODE_PATTERN` (read as a literal from `REFUSAL_CODE_MODULE`);
    `exc.code` where `exc` is bound by an enclosing `except` of a `REFUSAL_CODE_EXCEPTIONS` class (a code
    another constructor made, held to this rule); one of the `REFUSAL_CODE_READS` in its file (a code its
    type holds to a `Literal` or to traen's literals); or the code parameter inside a
    `REFUSAL_CODE_FORWARDERS` function, whose callers are judged instead. Anything else fails: a name, an
    f-string, a call, another object's `.code`. So does a listed read or forwarder no longer found.
    Why: the call record keeps a refused call's code (`tool_calls.refusal_code`, read by
    `traen.app.mcp.calls.refusal_code_of`) and says it is a code from traen's own code, never text the
    caller sent. The database holds it to the pattern, so a code that does not fit is stored as NULL
    without a word, and a code built from the caller's input could still fit it. Fix: raise with a literal
    code in upper snake case, or re-raise a caught refusal's `.code`; a new kind of read joins
    `REFUSAL_CODE_READS` with the reason its type holds it to traen's own codes. `root` is for tests.
    """
    name = "refusal-codes"
    base = root if root is not None else _paths.ROOT
    pattern = _refusal_code_pattern(base)
    if pattern is None:
        return CheckResult(name, False, f"{REFUSAL_CODE_MODULE}: {REFUSAL_CODE_PATTERN_NAME} is not a literal string")
    offences: list[str] = []
    checked = 0
    seen: set[tuple[str, str]] = set()
    for path in _iter_py(base / "traen"):
        rel = path.relative_to(base).as_posix()
        tree = parsed(path)
        forwarded: dict[int, set[str]] = {}
        for node in walked(tree):
            is_function = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            if is_function and (rel, node.name) in REFUSAL_CODE_FORWARDERS:
                seen.add((rel, node.name))
                for inner in ast.walk(node):
                    forwarded[id(inner)] = {a.arg for a in node.args.args}
        caught = _caught_by_coded_handler(tree)
        for call in walked(tree):
            found = _refusal_code_argument(call) if isinstance(call, ast.Call) else None
            if found is None:
                continue
            callee, code = found
            checked += 1
            if isinstance(code, ast.Constant) and isinstance(code.value, str):
                if not pattern.fullmatch(code.value):
                    offences.append(f"{rel}:{call.lineno} {callee}() raises {code.value!r}, which does not fit "
                                    f"{pattern.pattern}")
                continue
            read = (rel, ast.unparse(code)) if code is not None else None
            if read in REFUSAL_CODE_READS:
                seen.add(read)
                continue
            if (isinstance(code, ast.Attribute) and code.attr == "code" and isinstance(code.value, ast.Name)
                    and code.value.id in caught.get(id(call), set())):
                continue
            if isinstance(code, ast.Name) and code.id in forwarded.get(id(call), set()):
                continue
            offences.append(f"{rel}:{call.lineno} {callee}() takes a code that is neither a literal nor a caught "
                            f"refusal's .code nor a listed read: {read[1] if read else 'none'}")
    offences += [f"{rel}: {what} is listed in REFUSAL_CODE_READS or REFUSAL_CODE_FORWARDERS and no longer found"
                 for rel, what in sorted((REFUSAL_CODE_READS | REFUSAL_CODE_FORWARDERS) - seen)]
    if offences:
        return CheckResult(
            name, False,
            "A refusal code the call record cannot hold as a code from traen's own code:\n"
            + "\n".join(f"  - {o}" for o in offences),
        )
    return CheckResult(name, True, f"{checked} coded refusals, each a literal code or another refusal's.")
