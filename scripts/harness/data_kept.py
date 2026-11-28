"""Checks that athlete data is never erased or written twice: completions, session reports, withdrawn
and flagged activities, flag readers and one result per raw activity."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from scripts.harness import paths as _paths
from scripts.harness.common import CheckResult, _iter_py, parsed, walked


def check_completion_claim() -> CheckResult:
    """One planned session has one live completion, and a UNIQUE index says so.

    Structural, three parts: (1) `traen/db/models.py` declares the unique, partial index
    `uq_raw_activity_completion_claim (athlete_id, completion_claim)` with a `postgresql_where`;
    (2) `log_manual_activity` in `traen/sync/manual.py` inserts with `on_conflict_do_nothing` on
    `index_elements=["athlete_id", "completion_claim"]`; (3) `materialize_completion` passes
    `completion_claim=` to it. Why: a look-then-insert lets a double click or a retry write two
    completions, and the session counts twice in load and stats. Fix: keep all three; a lookup before
    the insert is the race again. The behaviour is proved in
    `tests/traen/test_manual_completion_concurrency.py`.
    Incident: #262 — a double completion, reproduced 3/3 while the serial round-trip test stayed green.
    """
    index_name = "uq_raw_activity_completion_claim"
    key = ("athlete_id", "completion_claim")
    offenders: list[str] = []

    def _name(call: ast.Call) -> str | None:
        if isinstance(call.func, ast.Name):
            return call.func.id
        if isinstance(call.func, ast.Attribute):
            return call.func.attr
        return None

    models_rel = "traen/db/models.py"
    models_tree = parsed(_paths.ROOT / models_rel)
    declared = [
        call
        for call in walked(models_tree)
        if isinstance(call, ast.Call)
        and _name(call) == "Index"
        and tuple(a.value for a in call.args if isinstance(a, ast.Constant)) == (index_name, *key)
        and any(
            kw.arg == "unique" and isinstance(kw.value, ast.Constant) and kw.value.value is True
            for kw in call.keywords
        )
    ]
    if not declared:
        offenders.append(
            f"{models_rel} no longer declares a UNIQUE Index({index_name!r}, {', '.join(map(repr, key))}) "
            "— without it two overlapping completed-clicks can both write (#262)"
        )
    elif not any(kw.arg == "postgresql_where" for call in declared for kw in call.keywords):
        offenders.append(
            f"{models_rel}:{index_name} lost its partial predicate — a self-report a device "
            "sync superseded emits no result and must release its claim"
        )

    manual_rel = "traen/sync/manual.py"
    manual_tree = parsed(_paths.ROOT / manual_rel)
    funcs = {
        node.name: node
        for node in walked(manual_tree)
        if isinstance(node, ast.FunctionDef)
    }

    writer = funcs.get("log_manual_activity")
    if writer is None:
        offenders.append(f"{manual_rel} no longer defines log_manual_activity — the claim is gone")
    else:
        # The keyword itself, never the source text: the module's docstrings name
        # the index, so a text search would be satisfied by prose.
        conflicts = [
            call
            for call in ast.walk(writer)
            if isinstance(call, ast.Call) and _name(call) == "on_conflict_do_nothing"
        ]
        if not conflicts:
            offenders.append(
                f"{manual_rel}:log_manual_activity no longer claims with ON CONFLICT DO NOTHING "
                "— a lookup before an insert is exactly the #262 race"
            )
        elif not any(
            kw.arg == "index_elements"
            and isinstance(kw.value, ast.List)
            and tuple(e.value for e in kw.value.elts if isinstance(e, ast.Constant)) == key
            for call in conflicts
            for kw in call.keywords
        ):
            offenders.append(
                f"{manual_rel}:log_manual_activity does not infer {index_name!r} from "
                f"index_elements={list(key)} — the insert must target the index the model declares"
            )

    click = funcs.get("materialize_completion")
    if click is None:
        offenders.append(f"{manual_rel} no longer defines materialize_completion")
    elif not any(
        kw.arg == "completion_claim"
        for call in ast.walk(click)
        if isinstance(call, ast.Call) and _name(call) == "log_manual_activity"
        for kw in call.keywords
    ):
        offenders.append(
            f"{manual_rel}:materialize_completion no longer passes completion_claim= to "
            "log_manual_activity — the index is then a column nobody claims, and every "
            "existing test stays green while the race comes back"
        )

    if offenders:
        return CheckResult(
            "completion-claim",
            False,
            "The dashboard completion is idempotent only by luck again (issue #262):\n"
            + "\n".join(f"  - {o}" for o in dict.fromkeys(offenders)),
        )
    return CheckResult(
        "completion-claim",
        True,
        f"A planned session's completion is claimed with ON CONFLICT DO NOTHING against "
        f"{index_name}; the completed-click passes the claim.",
    )


#: The two reads of a detached post-session record: they find a row to re-attach, and neither is
#: a read of what the athlete said (``traen/db/session_report_models.py``'s docstring).
SESSION_REPORT_DETACHED_FINDERS = frozenset({
    ("traen/db/scoped.py", "detached_sessions"),
    ("traen/db/scoped.py", "newest_detached_report"),
})
_SESSION_REPORT_ERASE = re.compile(r"\b(?:delete\s+from|truncate(?:\s+table)?)\s+session_reports\b", re.IGNORECASE)
_SESSION_REPORT_SQL_READ = re.compile(r"\bselect\b.*?\bfrom\s+session_reports\b", re.IGNORECASE | re.DOTALL)
_SESSION_REPORT_ASKS_DETACHED = re.compile(r"raw_activity_id(?:\.is_\(None\)|\s*==\s*None|=None)")


def _naming(base: Path, *words: str):
    """Each ``(path, text)`` under ``base`` whose text holds one of ``words``, or ``delete`` or
    ``truncate``, in any case. A kept-data rule needs the model's or the table's name in the file, or an
    erase whose SQL spells the table in pieces, so a file holding none of them is not parsed."""
    for path in _iter_py(base):
        text = path.read_text(encoding="utf-8")
        lowered = text.lower()
        if any(word.lower() in lowered for word in (*words, "delete", "truncate")):
            yield path, text


def _session_report_offenders(tree: ast.AST, key: str) -> list[str]:
    """What one module does that ``session-report-detached`` refuses."""
    parents = {child: node for node in walked(tree) for child in ast.iter_child_nodes(node)}

    def names_the_table(node: ast.AST) -> bool:
        """``SessionReport``, read off its module too (``models.SessionReport``), or a column of it."""
        if isinstance(node, ast.Attribute) and node.attr != "SessionReport":
            node = node.value
        return (isinstance(node, ast.Name) and node.id == "SessionReport") or (
            isinstance(node, ast.Attribute) and node.attr == "SessionReport")

    def reads_the_table(call: ast.Call, called: str | None) -> bool:
        """``select`` or the ORM's ``query`` naming it anywhere in its columns (``func.max(...)``
        included), or ``select_from``."""
        if called in ("select", "query"):
            return any(names_the_table(node) for arg in call.args for node in ast.walk(arg))
        return called == "select_from" and any(names_the_table(arg) for arg in call.args)

    def keyed(chain: ast.AST) -> bool:
        """The chain's own ``.where``, ``.filter`` or ``.join`` names the key, not merely its columns, or
        its ``.filter_by`` takes ``raw_activity_id=``."""
        return any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and (
                (call.func.attr in ("where", "filter", "join")
                 and any("SessionReport.raw_activity_id" in ast.unparse(arg) for arg in call.args))
                or (call.func.attr == "filter_by" and any(kw.arg == "raw_activity_id" for kw in call.keywords))
            )
            for call in ast.walk(chain)
        )

    def chain_of(call: ast.Call) -> ast.AST:
        """The whole statement a ``select(...)`` opens: ``.where``, ``.join`` and the rest."""
        node: ast.AST = call
        while True:
            parent = parents.get(node)
            if isinstance(parent, ast.Attribute) or (isinstance(parent, ast.Call) and parent.func is node):
                node = parent
            else:
                return node

    def function_of(node: ast.AST) -> str | None:
        while (node := parents.get(node)) is not None:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node.name
        return None

    offenders: list[str] = []
    bound_to_a_report: set[tuple[str | None, str]] = set()
    for node in walked(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if _SESSION_REPORT_ERASE.search(node.value):
                offenders.append(f"{key}:{node.lineno}: erases session_reports in SQL")
            if _SESSION_REPORT_SQL_READ.search(node.value):
                offenders.append(f"{key}:{node.lineno}: reads session_reports in SQL")
        if not isinstance(node, ast.Call):
            continue
        called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
        # Core's `delete(SessionReport)`, and the ORM's bulk `s.query(SessionReport)....delete()`.
        if called == "delete" and (any(names_the_table(arg) for arg in node.args) or (
            not node.args and isinstance(node.func, ast.Attribute)
            and any(names_the_table(inner) for inner in ast.walk(node.func.value))
        )):
            offenders.append(f"{key}:{node.lineno}: deletes from SessionReport")
        if called == "get" and node.args and names_the_table(node.args[0]):
            offenders.append(f"{key}:{node.lineno}: reads a SessionReport by its id, which reaches a detached row")
        if not reads_the_table(node, called):
            continue
        chain = chain_of(node)
        spelled = ast.unparse(chain)
        if ".outerjoin(" in spelled or "isouter=True" in spelled:
            offenders.append(f"{key}:{node.lineno}: an outer join on SessionReport reaches a detached row")
        elif not keyed(chain):
            offenders.append(f"{key}:{node.lineno}: selects SessionReport without keying on its raw_activity_id")
        elif _SESSION_REPORT_ASKS_DETACHED.search(spelled) and (
            (key, function_of(node)) not in SESSION_REPORT_DETACHED_FINDERS
        ):
            offenders.append(f"{key}:{node.lineno}: selects the detached rows")
        statement = parents.get(chain)
        while statement is not None and not isinstance(statement, ast.stmt):
            statement = parents.get(statement)
        if isinstance(statement, ast.Assign):
            bound_to_a_report |= {
                (function_of(statement), target.id) for target in statement.targets if isinstance(target, ast.Name)
            }
    for node in walked(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "delete"
            and len(node.args) == 1
            and isinstance(node.args[0], ast.Name)
            and (function_of(node), node.args[0].id) in bound_to_a_report
        ):
            offenders.append(f"{key}:{node.lineno}: deletes a post-session record it read")
    return offenders


def check_session_report_detached(root: Path | None = None) -> CheckResult:
    """No post-session record is deleted, and no read reaches a detached one.

    Under `traen/`: (1) every `select`, `select_from` or ORM `query` of `SessionReport` (by its name or
    off its module) names `SessionReport.raw_activity_id` in a `.where`, `.filter` or `.join` of its own
    chain (or passes `raw_activity_id=` to its `.filter_by`), uses no outer join, and asks for the detached
    rows only in `SESSION_REPORT_DETACHED_FINDERS`; no `.get` by id and no SQL string reads the table;
    (2) nothing deletes one: no `delete(SessionReport)`, no bulk `query(SessionReport)....delete()`, no
    `DELETE FROM` or `TRUNCATE` in SQL, no `.delete(name)` of a name bound to such a read. Read by the AST,
    so a statement built in steps is refused on its first line. `root` points it at a scratch `traen/`
    tree. Limit: a file is read only if its text names the model or the table, or says `delete` or
    `truncate` (`_naming`), so a SQL read that spells the table in pieces passes.
    Why: un-ticking keeps the athlete's report with `raw_activity_id` NULL (WORKLOG D19,
    `traen/db/session_report_models.py`); a whole-table read would show it as if the session happened.
    Fix: key every read on the `raw_activity_id` of an activity you hold, and never delete a report.
    """
    base = root if root is not None else _paths.TRAEN
    offenders: list[str] = []
    for path, text in _naming(base, "SessionReport", "session_reports"):
        key = f"traen/{path.relative_to(base).as_posix()}"
        offenders += _session_report_offenders(parsed(path, text), key)
    if offenders:
        return CheckResult(
            "session-report-detached",
            False,
            "A post-session record is deleted, or a read can reach a detached one (OD-8): only an attached "
            "report says anything about a session, and the athlete's words are never deleted:\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "session-report-detached",
        True,
        "Every read of SessionReport keys on raw_activity_id, the detached rows are found by "
        f"{len(SESSION_REPORT_DETACHED_FINDERS)} finders alone, and nothing deletes a record.",
    )


#: Who may name the model: where it is declared, its finders, the delete path that writes a row and the tick
#: that brings one back.
WITHDRAWN_ACTIVITY_MODULES = frozenset({
    "traen/db/models.py",
    "traen/db/scoped.py",
    "traen/sync/manual.py",
})
#: The reads of a kept row: they find a log to bring back, and none is a read of what the athlete did.
WITHDRAWN_ACTIVITY_FINDERS = frozenset({
    ("traen/db/scoped.py", "newest_withdrawn_log"),
    ("traen/db/scoped.py", "withdrawn_log_sessions"),
    ("traen/db/scoped.py", "withdrawn_log_restored_to"),
})
_WITHDRAWN_ERASE = re.compile(r"\b(?:delete\s+from|truncate(?:\s+table)?)\s+withdrawn_activities\b", re.IGNORECASE)
_WITHDRAWN_SQL_READ = re.compile(
    r"\bselect\b.*?\b(?:from|join)\s+withdrawn_activities\b", re.IGNORECASE | re.DOTALL
)


def _withdrawn_activity_offenders(tree: ast.AST, key: str) -> list[str]:
    """What one module does that ``withdrawn-activity-kept`` refuses."""
    parents = {child: node for node in walked(tree) for child in ast.iter_child_nodes(node)}
    allowed = key in WITHDRAWN_ACTIVITY_MODULES

    def names_the_model(node: ast.AST) -> bool:
        return (isinstance(node, ast.Name) and node.id == "WithdrawnActivity") or (
            isinstance(node, ast.Attribute) and node.attr == "WithdrawnActivity"
        )

    def function_of(node: ast.AST) -> str | None:
        while (node := parents.get(node)) is not None:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node.name
        return None

    def names_bound_to(call: ast.Call) -> list[str]:
        """The names a statement binds to this call, however far inside the statement it sits."""
        statement: ast.AST | None = call
        while statement is not None and not isinstance(statement, ast.stmt):
            statement = parents.get(statement)
        if not isinstance(statement, ast.Assign):
            return []
        return [target.id for target in statement.targets if isinstance(target, ast.Name)]

    finders = {name for _, name in WITHDRAWN_ACTIVITY_FINDERS}
    offenders: list[str] = []
    bound_to_a_row: set[tuple[str | None, str]] = set()
    for node in walked(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if _WITHDRAWN_ERASE.search(node.value):
                offenders.append(f"{key}:{node.lineno}: erases withdrawn_activities in SQL")
            if _WITHDRAWN_SQL_READ.search(node.value):
                offenders.append(f"{key}:{node.lineno}: reads withdrawn_activities in SQL")
            if not allowed and node.value == "withdrawn_activities":
                offenders.append(f"{key}:{node.lineno}: names the table, which no read reaches")
        if not allowed:
            if isinstance(node, ast.alias) and "WithdrawnActivity" in (node.name, node.asname):
                offenders.append(f"{key}:{node.lineno}: names WithdrawnActivity, which no read reaches")
            elif names_the_model(node):
                offenders.append(f"{key}:{node.lineno}: names WithdrawnActivity, which no read reaches")
        if not isinstance(node, ast.Call):
            continue
        called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
        if called == "delete" and any(names_the_model(arg) for arg in node.args):
            offenders.append(f"{key}:{node.lineno}: deletes from WithdrawnActivity")
        reads = (
            called in ("select", "select_from", "query")
            and any(names_the_model(inner) for arg in node.args for inner in ast.walk(arg))
        ) or (called == "get" and bool(node.args) and names_the_model(node.args[0]))
        if reads and (key, function_of(node)) not in WITHDRAWN_ACTIVITY_FINDERS:
            offenders.append(f"{key}:{node.lineno}: reads WithdrawnActivity outside the finders")
        if reads or called in finders:
            bound_to_a_row |= {(function_of(node), name) for name in names_bound_to(node)}
    for node in walked(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "delete"
            and len(node.args) == 1
            and isinstance(node.args[0], ast.Name)
            and (function_of(node), node.args[0].id) in bound_to_a_row
        ):
            offenders.append(f"{key}:{node.lineno}: deletes a kept row it read")
    return offenders


def check_withdrawn_activity_kept(root: Path | None = None) -> CheckResult:
    """No kept payload is deleted, and nothing reads one for what it says.

    Under `traen/`: (1) only `WITHDRAWN_ACTIVITY_MODULES` name `WithdrawnActivity` or the table
    `withdrawn_activities`; (2) a `select`, `select_from`, `query` or `.get` of it runs only in
    `WITHDRAWN_ACTIVITY_FINDERS`, and no SQL string reads the table; (3) nothing deletes a row: no
    `delete(WithdrawnActivity)`, no `DELETE FROM` or `TRUNCATE` in SQL, no `.delete(name)` of a name its
    function bound to such a read or a finder's answer. Read by the AST; `root` is a scratch `traen/` tree.
    Why: un-ticking deletes the manual activity but keeps its payload verbatim (WORKLOG D23), since athlete
    data is never deleted; a list of what the athlete logged that took this table in would show a session
    they took back. Fix: read a kept row only through a finder, and never delete one.
    """
    base = root if root is not None else _paths.TRAEN
    offenders: list[str] = []
    for path in _iter_py(base):
        key = f"traen/{path.relative_to(base).as_posix()}"
        offenders += _withdrawn_activity_offenders(parsed(path), key)
    if offenders:
        return CheckResult(
            "withdrawn-activity-kept",
            False,
            "A kept payload is deleted, or a read can reach one (WORKLOG D23): it says nothing about a session, "
            "and what the athlete provided is never deleted:\n" + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "withdrawn-activity-kept",
        True,
        f"Only {len(WITHDRAWN_ACTIVITY_MODULES)} modules name WithdrawnActivity, its rows are read by "
        f"{len(WITHDRAWN_ACTIVITY_FINDERS)} finders alone, and nothing deletes one.",
    )


#: Who may name the flag's model: where it is declared, and the one module that writes the table (and
#: reads it for the transform and the operator). Neither deletes; (2) holds every module to that.
ACTIVITY_FLAG_MODULES = frozenset({
    "traen/db/models.py",
    "traen/sync/activity_flags.py",
})
#: Who may name it to read it alone: the reads' one read of a live flag's reason (``flag_reason``, beside
#: the words it is said in), which sits below the services (code-quality piece 13). (3) holds it to reads.
ACTIVITY_FLAG_READERS = frozenset({
    "traen/analytics/flagged_recording.py",
})
_ACTIVITY_FLAG_ERASE = re.compile(r"\b(?:delete\s+from|truncate(?:\s+table)?)\s+activity_flags\b", re.IGNORECASE)


def _kept_offenders(
    tree: ast.AST, key: str, *, model: str, table: str, modules: frozenset[str], erase: re.Pattern, row: str,
    readers: frozenset[str] = frozenset(),
) -> list[str]:
    """What one module does that a kept-data check refuses for ``model`` (its table ``table``, named only in
    ``modules``, and in ``readers`` only to read it): ``activity-flag-kept`` and ``corrections-kept``."""
    parents = {child: node for node in walked(tree) for child in ast.iter_child_nodes(node)}
    reader = key in readers
    allowed = key in modules or reader
    write_sql = re.compile(rf"\b(?:insert\s+into|update)\s+{re.escape(table)}\b", re.IGNORECASE)

    def names_the_model(node: ast.AST) -> bool:
        return (isinstance(node, ast.Name) and node.id == model) or (
            isinstance(node, ast.Attribute) and node.attr == model
        )

    def function_of(node: ast.AST) -> str | None:
        while (node := parents.get(node)) is not None:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node.name
        return None

    def called(call: ast.Call) -> str | None:
        return call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", None)

    offenders: list[str] = []
    for node in walked(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if erase.search(node.value):
                offenders.append(f"{key}:{node.lineno}: erases {table} in SQL")
            if reader and write_sql.search(node.value):
                offenders.append(f"{key}:{node.lineno}: writes {table} in SQL, which it may only read")
            # A `name=` keyword is a command's name (`traen corrections`), not the table's.
            named = isinstance(parents.get(node), ast.keyword) and parents[node].arg == "name"
            if not allowed and node.value == table and not named:
                offenders.append(f"{key}:{node.lineno}: names the table outside its module")
        if not allowed and (
            (isinstance(node, ast.alias) and model in (node.name, node.asname)) or names_the_model(node)
        ):
            offenders.append(f"{key}:{node.lineno}: names {model} outside its module")
        # Core's `delete(ActivityFlag)`, and the ORM's bulk `s.query(ActivityFlag)....delete()`.
        if isinstance(node, ast.Call) and called(node) == "delete" and (
            any(names_the_model(inner) for arg in node.args for inner in ast.walk(arg))
            or (
                not node.args
                and isinstance(node.func, ast.Attribute)
                and any(names_the_model(inner) for inner in ast.walk(node.func.value))
            )
        ):
            offenders.append(f"{key}:{node.lineno}: deletes from {model}")
        # A reader's write: a row made, Core's `insert(...)` / `update(...)`, the ORM's bulk `.update()`.
        if reader and isinstance(node, ast.Call) and (
            names_the_model(node.func)
            or (called(node) in ("insert", "update") and (
                any(names_the_model(inner) for arg in node.args for inner in ast.walk(arg))
                or (isinstance(node.func, ast.Attribute)
                    and any(names_the_model(inner) for inner in ast.walk(node.func.value)))
            ))
        ):
            offenders.append(f"{key}:{node.lineno}: writes {model}, which it may only read")
    if not any(names_the_model(node) for node in walked(tree)):
        return offenders  # no row of the model can reach a name here

    # Every name a function binds to a flag row, to a fixed point: an assignment or a loop whose value
    # carries the model, a name already bound, or a call to a function of this module that returns one.
    bound: set[tuple[str | None, str]] = set()
    answering: set[str] = set()

    def carries_a_row(node: ast.AST, scope: str | None) -> bool:
        return any(
            names_the_model(inner)
            or (isinstance(inner, ast.Name) and (scope, inner.id) in bound)
            or (isinstance(inner, ast.Call) and called(inner) in answering)
            for inner in ast.walk(node)
        )

    while True:
        before = (len(bound), len(answering))
        for node in walked(tree):
            scope = function_of(node)
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                if carries_a_row(node.value, scope):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    bound |= {(scope, n.id) for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)}
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and carries_a_row(node.iter, scope):
                bound |= {(scope, n.id) for n in ast.walk(node.target) if isinstance(n, ast.Name)}
            elif isinstance(node, ast.Return) and node.value is not None and scope is not None:
                if carries_a_row(node.value, scope):
                    answering.add(scope)
        if (len(bound), len(answering)) == before:
            break
    for node in walked(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "delete"
            and len(node.args) == 1
            and isinstance(node.args[0], ast.Name)
            and (function_of(node), node.args[0].id) in bound
        ):
            offenders.append(f"{key}:{node.lineno}: deletes a {row} row it read")
        if reader and isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            offenders += [
                f"{key}:{node.lineno}: writes a {row} row it read, which it may only read"
                for target in targets
                if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                and (function_of(node), target.value.id) in bound
            ]
    return offenders


def check_activity_flag_kept(root: Path | None = None) -> CheckResult:
    """No flag on a glitched recording is ever deleted.

    Under `traen/`: (1) only `ACTIVITY_FLAG_MODULES` and `ACTIVITY_FLAG_READERS` name `ActivityFlag` or
    the table `activity_flags`; (2) nothing deletes a row: no `delete(ActivityFlag)`, no bulk
    `query(ActivityFlag)...delete()`, no `DELETE FROM` or `TRUNCATE` of the table in SQL, and no
    `.delete(name)` of a name its function bound to a flag row (by assignment, by loop, or from a
    same-module function that returns one); (3) a reader writes nothing: no `ActivityFlag(...)`, no
    `insert(ActivityFlag)` or `update(ActivityFlag)`, no bulk `.update()` off a query of it, no
    `INSERT INTO` or `UPDATE` of the table in SQL, and no assignment to an attribute of a bound flag row,
    so the one writer stays the one store. Read by the AST; `root` points it at a scratch `traen/` tree.
    Limit: a file is read only if its text names the model or the table, or says `delete` or `truncate`
    (`_naming`), so SQL that spells the table in pieces passes unless it erases.
    Why: the flag is athlete-provided data (WORKLOG D31), and a deleted flag would silently put the glitch
    back in the records at the next transform. Fix: unflag by stamping `unflagged_at`
    (`traen/sync/activity_flags.py`); flagging again writes a new row.
    """
    base = root if root is not None else _paths.TRAEN
    offenders: list[str] = []
    for path, text in _naming(base, "ActivityFlag", "activity_flags"):
        key = f"traen/{path.relative_to(base).as_posix()}"
        offenders += _kept_offenders(
            parsed(path, text), key, model="ActivityFlag", table="activity_flags",
            modules=ACTIVITY_FLAG_MODULES, erase=_ACTIVITY_FLAG_ERASE, row="flag", readers=ACTIVITY_FLAG_READERS,
        )
    if offenders:
        return CheckResult(
            "activity-flag-kept",
            False,
            "A flag on a glitched recording is deleted, or the model is named where this check cannot follow it "
            "(WORKLOG D31): what the athlete provided is never deleted, and unflagging stamps unflagged_at:\n"
            + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "activity-flag-kept",
        True,
        f"Only {len(ACTIVITY_FLAG_MODULES)} modules name ActivityFlag and {len(ACTIVITY_FLAG_READERS)} reads it, "
        "nothing deletes a flag row, and a reader writes none.",
    )


#: Who may name a correction's model: where it is declared, and the one module that reads and writes the table.
CORRECTION_MODULES = frozenset({
    "traen/db/hr_quality_models.py",
    "traen/hr_quality/service.py",
})
_CORRECTION_ERASE = re.compile(r"\b(?:delete\s+from|truncate(?:\s+table)?)\s+corrections\b", re.IGNORECASE)


def check_corrections_kept(root: Path | None = None) -> CheckResult:
    """No correction of a recording is ever deleted, only withdrawn (WP47).

    Under `traen/`: (1) only `CORRECTION_MODULES` name `Correction` or the table `corrections`; (2) nothing
    deletes a row: no `delete(Correction)`, no bulk `query(Correction)...delete()`, no `DELETE FROM` or
    `TRUNCATE` of the table in SQL, and no `.delete(name)` of a name its function bound to a correction row.
    The same AST reading as `activity-flag-kept`, with its limit; `root` points it at a scratch `traen/` tree.
    Why: a correction is a decision someone made about a recording (the job's, the athlete's or the
    operator's), and undo is part of it: a deleted one could not be told from one never made, and its stretch
    would silently read as measured again. Fix: undo by stamping `withdrawn_at` with `withdraw_reason`
    (`traen/hr_quality/service.py::withdraw_correction`); applying again writes a new row.
    """
    base = root if root is not None else _paths.TRAEN
    offenders: list[str] = []
    for path, text in _naming(base, "Correction", "corrections"):
        key = f"traen/{path.relative_to(base).as_posix()}"
        offenders += _kept_offenders(
            parsed(path, text), key, model="Correction", table="corrections",
            modules=CORRECTION_MODULES, erase=_CORRECTION_ERASE, row="correction",
        )
    if offenders:
        return CheckResult(
            "corrections-kept",
            False,
            "A correction is deleted, or its model is named where this check cannot follow it (WP47): a "
            "correction is withdrawn, never deleted:\n" + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "corrections-kept",
        True,
        f"Only {len(CORRECTION_MODULES)} modules name Correction, and nothing deletes a correction row.",
    )


#: Every reader of a recording's efforts on the WP34 census, and the predicate it must read: the one
#: ``athlete_flagged`` (``threshold_state/candidates.py``), or ``BLOCKING_ANOMALIES``, the set the flag's code
#: belongs to. A reader added to the census joins here. ``traen/<path>::<function>``.
FLAG_READERS: dict[str, str] = {
    # threshold evidence
    "analytics/threshold_state/candidates.py::_hr_evidence": "athlete_flagged",
    "analytics/threshold_state/candidates.py::_read_protocol": "BLOCKING_ANOMALIES",
    "analytics/threshold_state/lthr_review.py::review_lthr_window": "athlete_flagged",
    "analytics/threshold_state/output_review.py::review_protocol_output": "athlete_flagged",
    "analytics/threshold_state/css_review.py::review_css": "athlete_flagged",
    "analytics/threshold_state/battery_review.py::review_battery": "athlete_flagged",
    "analytics/execution_flags.py::flags_from_rows": "athlete_flagged",
    # records and bests
    "analytics/duration_curve.py::_efforts": "BLOCKING_ANOMALIES",
    "pages/dashboard/bests.py::_farthest": "athlete_flagged",
    "analytics/overview/prepare.py::period_totals": "athlete_flagged",
    "analytics/overview/prepare.py::speed_artefact": "BLOCKING_ANOMALIES",
    "analytics/overview/sections_context.py::_hr_maxima": "athlete_flagged",
    "analytics/overview/sections_context.py::test_session_lines": "athlete_flagged",
    "analytics/overview/sections_training.py::performance": "athlete_flagged",
    "analytics/overview/sections_recent.py::_best": "athlete_flagged",
    "analytics/overview/sections_recent.py::hard_ride": "athlete_flagged",
    "analytics/overview/sections_recent.py::key_sessions": "athlete_flagged",
    # trends, medians and comparisons
    "analytics/overview/prepare.py::aerobic_ef": "athlete_flagged",
    "analytics/benchmarks.py::get_benchmarks": "athlete_flagged",
    "analytics/efficiency.py::_trend_cohort": "athlete_flagged",
    "analytics/efficiency.py::weekly_efficiency_from_rows": "athlete_flagged",
    "pages/dashboard/performance.py::_efficiency": "athlete_flagged",
    "pages/dashboard/performance.py::_aerobic": "athlete_flagged",
    "analytics/session_analysis/history.py::build_history": "athlete_flagged",
    # the one view that says why
    "analytics/activity_view.py::activity_detail_view": "athlete_flagged",
}

#: Where the predicate is defined: the only module that may test the code's membership itself.
_FLAG_PREDICATE_MODULE = "traen/analytics/threshold_state/candidates.py"


def _reads_name(function: ast.AST, name: str) -> bool:
    return any(
        (isinstance(node, ast.Name) and node.id == name) or (isinstance(node, ast.Attribute) and node.attr == name)
        for node in ast.walk(function)
    )


def _rederives_the_flag(node: ast.AST) -> bool:
    """``ATHLETE_FLAGGED in x`` / ``"athlete_flagged" not in x``: the predicate's test, written out again."""
    if not isinstance(node, ast.Compare) or not any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops):
        return False
    left = node.left
    return (isinstance(left, ast.Name) and left.id == "ATHLETE_FLAGGED") or (
        isinstance(left, ast.Constant) and left.value == "athlete_flagged"
    )


def check_flag_readers(root: Path | None = None, readers: dict[str, str] | None = None) -> CheckResult:
    """Every reader of a recording's efforts leaves a flagged recording out, through the one predicate.

    Under `traen/`: (1) each `module::function` on `FLAG_READERS` (the WP34 census) exists and reads the
    predicate its entry names: `athlete_flagged`, or `BLOCKING_ANOMALIES` for a reader that refuses every
    suspect file; (2) no module but `_FLAG_PREDICATE_MODULE` tests the code's membership itself
    (`ATHLETE_FLAGGED in anomalies`). A reader missing from the census passes, and the duration curve's
    SQL `LIKE` twin passes by design. `root` and `readers` point it at a scratch tree.
    Why: `traen flag` promises the efforts leave every best, record, threshold, test review and trend at
    once (WORKLOG D63), and a second copy of the test is how two readers come to disagree.
    Fix: call `athlete_flagged` where the reader picks its recordings; add a new reader to `FLAG_READERS`.
    """
    base = root if root is not None else _paths.TRAEN
    wanted = readers if readers is not None else FLAG_READERS
    offenders: list[str] = []
    trees: dict[str, ast.AST] = {}
    for path in _iter_py(base):
        key = f"traen/{path.relative_to(base).as_posix()}"
        tree = parsed(path)
        trees[key] = tree
        if key != _FLAG_PREDICATE_MODULE:
            offenders += [
                f"{key}:{node.lineno}: tests the flag's code itself; call athlete_flagged"
                for node in walked(tree) if _rederives_the_flag(node)
            ]
    for entry, predicate in sorted(wanted.items()):
        module, function = entry.split("::")
        tree = trees.get(f"traen/{module}")
        found = [
            node for node in walked(tree) if tree is not None
            and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function
        ] if tree is not None else []
        if not found:
            offenders.append(f"traen/{entry}: the census reader is gone; update FLAG_READERS")
        elif not any(_reads_name(node, predicate) for node in found):
            offenders.append(f"traen/{entry}: reads a recording's efforts but never {predicate}")
    if offenders:
        return CheckResult(
            "flag-readers",
            False,
            "A reader of a recording's efforts does not leave a flagged recording out through the one predicate "
            "(WORKLOG D63):\n" + "\n".join(f"  - {o}" for o in offenders),
        )
    return CheckResult(
        "flag-readers",
        True,
        f"All {len(wanted)} effort readers on the WP34 census read the flag's predicate; none re-derives it.",
    )


def check_one_result_per_raw(models_path: Path | None = None, service_path: Path | None = None) -> CheckResult:
    """One raw activity has one result: the transform locks the raw first, and a UNIQUE constraint says so.

    Structural: (1) `ActivityResult` in `traen/db/models.py` declares
    `UniqueConstraint("raw_activity_id", name="uq_activity_result_raw_activity")`; (2) in
    `traen/sync/service.py`, `_lock_raw` takes the raw row `with_for_update` with `populate_existing=True`,
    and `_transform_raw` calls it as its first statement. `models_path`/`service_path` are for tests.
    Why: the transform replaces a raw's result, and the cron sync, sync-now and `traen db retransform` run
    on their own connections; unserialized, two can both insert. Fix: keep the lock first (before the
    prior result is read) and the constraint in place; the behaviour is proved in
    `tests/traen/test_transform_serialization.py`.
    Incident: 2026-08-12, #145 — the retransform collapsed three duplicate result pairs by hand.
    """
    constraint_name = "uq_activity_result_raw_activity"
    offenders: list[str] = []

    def _name(call: ast.Call) -> str | None:
        if isinstance(call.func, ast.Name):
            return call.func.id
        if isinstance(call.func, ast.Attribute):
            return call.func.attr
        return None

    models_rel = "traen/db/models.py"
    models_tree = parsed(models_path or _paths.ROOT / models_rel)
    result_class = next(
        (node for node in models_tree.body if isinstance(node, ast.ClassDef) and node.name == "ActivityResult"),
        None,
    )
    if result_class is None:
        offenders.append(f"{models_rel} no longer defines ActivityResult")
    elif not any(
        isinstance(call, ast.Call)
        and _name(call) == "UniqueConstraint"
        and tuple(a.value for a in call.args if isinstance(a, ast.Constant)) == ("raw_activity_id",)
        and any(
            kw.arg == "name" and isinstance(kw.value, ast.Constant) and kw.value.value == constraint_name
            for kw in call.keywords
        )
        for call in ast.walk(result_class)
    ):
        offenders.append(
            f"{models_rel}:ActivityResult no longer declares UniqueConstraint('raw_activity_id', "
            f"name={constraint_name!r}) — without it a writer that skips the lock can put a second "
            "result beside the first (#145)"
        )

    service_rel = "traen/sync/service.py"
    service_tree = parsed(service_path or _paths.ROOT / service_rel)
    funcs = {node.name: node for node in walked(service_tree) if isinstance(node, ast.FunctionDef)}

    lock = funcs.get("_lock_raw")
    if lock is None:
        offenders.append(f"{service_rel} no longer defines SyncService._lock_raw — the raw row lock is gone")
    else:
        calls = [call for call in ast.walk(lock) if isinstance(call, ast.Call)]
        if not any(_name(call) == "with_for_update" for call in calls):
            offenders.append(f"{service_rel}:_lock_raw no longer takes the raw row FOR UPDATE")
        if not any(
            kw.arg == "populate_existing" and isinstance(kw.value, ast.Constant) and kw.value.value is True
            for call in calls
            if _name(call) == "execution_options"
            for kw in call.keywords
        ):
            offenders.append(
                f"{service_rel}:_lock_raw no longer re-reads the row under the lock (populate_existing=True) "
                "— the identity map would hand the transform the columns from before its wait"
            )

    transform = funcs.get("_transform_raw")
    if transform is None:
        offenders.append(f"{service_rel} no longer defines SyncService._transform_raw")
    else:
        body = list(transform.body)
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            body = body[1:]  # the docstring
        first = body[0] if body else None
        if not (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Call)
            and _name(first.value) == "_lock_raw"
        ):
            offenders.append(
                f"{service_rel}:_transform_raw does not take _lock_raw as its first statement — a prior "
                "result read before the lock is the #145 race again"
            )

    if offenders:
        return CheckResult(
            "one-result-per-raw",
            False,
            "A raw activity can carry two derived results again (issue #145):\n"
            + "\n".join(f"  - {o}" for o in dict.fromkeys(offenders)),
        )
    return CheckResult(
        "one-result-per-raw",
        True,
        f"_transform_raw locks the raw row first (FOR UPDATE, re-read); {constraint_name} refuses a second result.",
    )
