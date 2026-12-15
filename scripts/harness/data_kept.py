"""Checks that athlete data is never erased or misread: session reports, withdrawn and flagged
activities, and the flag's readers."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from scripts.harness import paths as _paths
from scripts.harness.common import CheckResult, _iter_py, parsed, walked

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
    ``modules``, and in ``readers`` only to read it): ``activity-flag-kept``."""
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
            if not allowed and node.value == table:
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
    "analytics/training_query/snapshot.py::_peak_rows": "BLOCKING_ANOMALIES",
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
