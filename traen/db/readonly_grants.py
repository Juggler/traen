"""The database roles' privileges after every migration: the read-only role's fence, the app role's append-only tables.

Two steps, each its own transaction, each ending with a check inside that transaction that raises (and so rolls
the step back to the privileges it found) when the result is not what this module defines:

**The read-only role's fence** (:func:`refresh_readonly_grants`, :func:`apply_readonly_grants`).
``claude_readonly`` (agents' local reads of production; ``security.md``) may ``SELECT`` every table in ``public``
except what is fenced off from it:

- :data:`SECRET_TABLES`: tables that hold a secret (Garmin keys and the retired sign-in, push-device keys);
- :data:`FENCED_TABLES`: tables that hold athlete text the operator must not read. A LITERAL list, the one
  source: an ORM model is marked fenced with a class attribute ``__fenced__ = True`` beside its
  ``__tablename__``, and ``tests/traen/test_readonly_grants.py`` holds the marked models equal to this list, never
  the other way round (dropping a mark would otherwise shrink both sides and pass). Every table named here
  must exist: a missing one fails the step, so a rename cannot walk a table out of the fence;
- :data:`COLUMN_FENCED_TABLES`: a table the role reads only by the columns listed as readable. Any other
  column, whatever its name (a new one, a renamed one), stays unreadable; one not listed as fenced either
  shows in the warning.

``GRANT SELECT ON ALL TABLES`` covers only what exists when it runs, and it re-grants table-level SELECT on
everything, so the whole block runs again after every migration, in ONE transaction, in this order: schema
usage; SELECT on all tables; ``REVOKE ALL`` on every secret, fenced and column-fenced table (which also clears
column grants the owner made); SELECT on the listed readable columns that exist (a listed column that is
missing is a warning, never an error: a rename must not strand a deploy after its migration committed); the
checks (:func:`fence_exposures`); commit. Privileges are transactional, so a concurrent reader never sees the
state between the grant and the revoke, and a failure leaves the previous state (measured on PostgreSQL 16
and 17, ``p2-fence-probe.md``).

The checks are fail-closed and look at objects, not only names:

- no privilege at all on a secret or fenced table (``has_any_column_privilege``: a column grant, by this or
  another grantor, is invisible to ``has_table_privilege``), MAINTAIN and membership of ``pg_maintain``
  included on PostgreSQL 17 or later, where they exist;
- the role is a member of no role at all: a membership with ``INHERIT FALSE, SET TRUE`` shows in no
  privilege test, yet ``SET ROLE`` then reads with the other role's rights;
- no privilege on any column of a column-fenced table outside its readable list (``has_column_privilege``);
- every fenced table has row-level security enabled and forced, with the tenant policy and no other kind;
- every view or materialized view that depends on a secret, fenced or column-fenced table at all is on
  :data:`COUNT_VIEWS`, owned by the tables' owner, with exactly its pinned column names, its definition
  equal to the one pinned in :data:`COUNT_VIEW_DEFINITIONS` and its options exactly ``security_barrier``.
  The names alone are not enough: ``CREATE OR REPLACE VIEW`` under the same names can return ``content``,
  and ``ALTER VIEW … RESET (security_barrier)`` lets a planted function see rows before the aggregate.
  Not judged by the columns ``pg_depend`` records: a whole-row reference records nothing of its own, so
  ``SELECT page, row_to_json(pc) FROM page_cache pc`` records ``page`` alone and returns ``payload``
  (measured on 16). A temporary view owned by another role (one the reader or the app made in its own
  session) is skipped: it reads with its owner's privileges, which the other checks already bound, and it
  is gone with the session; one the tables' owner made is checked like any other. The checks run with
  ``search_path`` set to ``public, pg_temp`` (and restored after), since ``pg_get_viewdef`` qualifies a
  name the session's own path hides, and the pinned digests are of the unqualified text;
- no secret, fenced or column-fenced table has a child (a partition or an inheritance child): the blanket
  grant reaches the child, and a query on it applies the child's policies, not the parent's. Refused
  rather than fenced descendant by descendant: nothing here partitions these tables, and a refusal keeps
  the fence one list of names;
- no ``SECURITY DEFINER`` function or procedure exists in any schema but the system ones, except
  :data:`DEFINER_FUNCTIONS_ALLOWED`, matched by exact signature and only while it returns ``trigger``.
  Who may execute it is not asked: a view in ``public`` calls a function in a schema the role cannot
  name, and an aggregate's transition function is checked against the aggregate's owner, not its
  caller, so revoking EXECUTE from PUBLIC does not keep a definer function from the role (measured).
  The allowed trigger function cannot be called directly, and since the item store's migration
  (``9d27b4e0a6c1``) its EXECUTE is revoked from PUBLIC, so a role that owns a table of its own (a temp
  table) can no longer attach it to one; the check holds it so: neither PUBLIC nor the role may execute
  it (``has_function_privilege``), and it must exist.

A ``GRANT`` or ``REVOKE`` by a role that holds some privilege on the object but does not own it only warns and
changes nothing; by a role that holds none it is an error (42501). Neither is what makes the block
fail-closed: the checks are. A table still unreadable afterwards that is not fenced on purpose (one another
role owns, say) is only returned for the caller to warn about.

**The app role's append-only tables** (:func:`refresh_append_only`, :func:`apply_append_only`). The runtime role
``traen_app`` loses UPDATE, DELETE and TRUNCATE on :data:`APPEND_ONLY_TABLES` and DELETE and TRUNCATE on
:data:`NO_DELETE_TABLES`, then the check: none of them left, column-level UPDATE included. It runs whether or
not the read-only role exists, and only when the app role does. It guards against a bug in the app, not
against whoever holds the owner's address: the owner keeps every right, and a cascade runs as the owner.

Both steps run as the schema owner (``database_url``): ``traen coach upgrade`` after the migrations, and the
restore runbook's ``scripts/infra/bootstrap_db.py grants``. :func:`privilege_audit` runs every check read-only
and changes nothing: ``traen doctor`` (as the app role, which can evaluate another role's privileges and read
the catalogue), the end of ``bootstrap_db.py grants`` and the restore drill call it.

Errors name objects and roles, never data; a database error is reported by its type and SQLSTATE only.
``tests/traen/scripts/test_prod_readonly_role.py`` keeps :data:`SECRET_TABLES` covering every table that holds
ciphertext; a secret column not named ``*_enc`` must be added here by hand.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence

from psycopg import Cursor
from pydantic import BaseModel, ConfigDict
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from traen.config import get_settings

#: The role the fence is for. It is created only by scripts/prod_readonly_role.sql.
READONLY_ROLE = "claude_readonly"
#: The runtime role (APP_DATABASE_URL), created by scripts/infra/bootstrap_db.py init.
APP_ROLE = "traen_app"
#: Every table that holds a secret: Garmin keys and the retired sign-in (Fernet ciphertext) and push-device keys.
SECRET_TABLES = ("garmin_credentials", "push_subscriptions")
#: Every table that holds athlete text the read-only role must not read. A literal: models marked
#: ``__fenced__ = True`` must equal it (`test_readonly_grants.py`). The item store (migration ``9d27b4e0a6c1``).
FENCED_TABLES: tuple[str, ...] = ("plan_items", "plan_item_revisions")


class ColumnFence(BaseModel):
    """A table the read-only role reads by column: what it may read, and what is closed on purpose."""

    model_config = ConfigDict(frozen=True)

    #: The only columns granted. Any other column is unreadable, whatever its name.
    readable: tuple[str, ...]
    #: Columns closed on purpose: left out of the "not listed" warning. Not needed for the fence itself.
    fenced: tuple[str, ...]


#: Tables fenced by column. ``page_cache.payload`` is a stored page: a copy of what the page shows.
COLUMN_FENCED_TABLES: dict[str, ColumnFence] = {
    "page_cache": ColumnFence(
        readable=("athlete_id", "page", "params", "as_of", "zone", "build", "data_version", "built_at"),
        fenced=("payload",),
    ),
    # The in-app coach chat (``traen/db/coach_chat_models.py``): its structure, counts and token usage, never
    # the athlete's words, the coach's replies, a tool's result or a summary.
    "coach_messages": ColumnFence(
        readable=("id", "athlete_id", "thread_id", "seq", "role", "kind", "turn_id", "created_at", "model",
                  "stop_reason", "usage"),
        fenced=("content", "search_text", "search_vector"),
    ),
    "coach_epochs": ColumnFence(
        readable=("id", "athlete_id", "thread_id", "number", "kind", "started_at", "model", "effort", "release",
                  "first_seq"),
        fenced=("system_prompt", "tools", "summary", "kept"),
    ),
    # When the coach asked to be woken, for what and how it ended, never the note it left itself.
    "coach_wake_ups": ColumnFence(
        readable=("id", "athlete_id", "created_at", "awaited", "latest", "sooner", "sooner_ref", "sooner_level",
                  "ended", "ended_at", "turn_id"),
        fenced=("note",),
    ),
    # A second opinion (``traen/db/second_opinion_models.py``): what was decided about, how it ended and its counts,
    # never what the coach asked, what the reader said or why a point was kept.
    "second_opinions": ColumnFence(
        readable=("id", "athlete_id", "created_at", "caller", "decision", "starts_on", "ends_on", "status", "error",
                  "attempts", "claim_token", "started_at", "heartbeat_at", "finished_at", "model", "material",
                  "choices", "withdrawn", "changed", "partly", "kept"),
        fenced=("asked", "report", "answers"),
    ),
}
#: Views allowed to depend on a fenced object, each with its column names pinned, in order.
#: Owned by the tables' owner, never text: the item store's two counts views (migration
#: ``9d27b4e0a6c1``, whose docstring says what each column holds; aggregate-only, the kinds that are
#: health information in themselves read ``other``, with their open state and overdue bucket NULL; no
#: view shows a status), and ``plan_week_roles`` (migration ``c5a19e7f3b20``): each set week's ISO week
#: and its role, folded through the week roles' allow-list, anything else NULL.
COUNT_VIEWS: dict[str, tuple[str, ...]] = {
    "plan_item_counts": ("kind_group", "is_open", "overdue_weeks", "items", "content_bytes"),
    "plan_item_revision_counts": ("kind_group", "revisions", "content_bytes"),
    "plan_week_roles": ("week_key", "role"),
}
#: Each counts view's definition, pinned: the SHA-256 of ``pg_get_viewdef(oid, true)`` with every run of
#: whitespace made one space (:func:`view_definition_digest`). The same on PostgreSQL 16 and 17
#: (measured). A view whose definition differs fails the block, whatever its column names. Changing a
#: view in a migration changes its digest here: ``test_readonly_grants`` prints the new one.
COUNT_VIEW_DEFINITIONS: dict[str, str] = {
    "plan_item_counts": "c79f23eec0cecfd8c504d5b447715a1fde2212bccb71943bb02189deefe3ae13",
    "plan_item_revision_counts": "7a3724c8aa5335b9b79ba7c060fcd0d38fbc97ecedd84737e1e9ecfaae62b6ce",
    "plan_week_roles": "06644eaf6491ab22b3eafab4a8cd815e0430106ffa7b8cbfa6cdd8a11301492f",
}
#: The only reloptions a counts view may carry.
COUNT_VIEW_OPTIONS = ("security_barrier=true",)
#: The only SECURITY DEFINER routines that may exist outside the system schemas, by exact schema-
#: qualified signature, and only while they return ``trigger``: the page-cache trigger function
#: (migration ``e3b7c5a9d2f4``). An overload of the same name, or any other definer routine, fails.
DEFINER_FUNCTIONS_ALLOWED = ("public.bump_athlete_data_version()",)
#: The allowed trigger function, which neither PUBLIC nor the read-only role may execute (its EXECUTE is
#: revoked from PUBLIC by migration ``9d27b4e0a6c1``): with it, a role owning a temp table could make the
#: owner bump another athlete's data version.
TRIGGER_FUNCTION = "public.bump_athlete_data_version()"
#: Tables the app role may only insert into and read.
APPEND_ONLY_TABLES = ("answer_history", "tool_calls", "plan_item_revisions", "athlete_inputs", "coach_messages")
#: Tables the app role may not delete from: nothing in the app deletes an athlete, a second opinion or a wake-up.
NO_DELETE_TABLES = ("athletes", "second_opinions", "coach_wake_ups")

_IDENTIFIER = re.compile(r"[a-z_][a-z0-9_]*")

# Every table-like relation `GRANT ... ON ALL TABLES IN SCHEMA public` reaches.
_VISIBILITY_SQL = (
    "SELECT c.relname, has_table_privilege(%s, c.oid, 'SELECT') "
    "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm', 'f')"
)
_TABLES_SQL = (
    "SELECT c.relname FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace "
    "AND c.relkind IN ('r', 'p') AND c.relname = ANY(%s)"
)
_COLUMNS_SQL = (
    "SELECT a.attname FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
    "WHERE c.relnamespace = 'public'::regnamespace AND c.relname = %s AND a.attnum > 0 AND NOT a.attisdropped "
    "ORDER BY a.attnum"
)
# Any privilege at all, at table or column level, by any grantor. `{extra}` is ", MAINTAIN" on PostgreSQL
# 17 or later, which added it; 16 rejects the word.
_TABLE_EXPOSED_SQL = (
    "SELECT c.relname FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relname = ANY(%s) "
    "AND (has_any_column_privilege(%s, c.oid, 'SELECT, INSERT, UPDATE, REFERENCES') "
    "OR has_table_privilege(%s, c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER{extra}')) "
    "ORDER BY 1"
)
_MAINTAIN_FROM = 170000  # server_version_num
_VIEW_META_SQL = (
    "SELECT c.reloptions, pg_get_viewdef(c.oid, true) FROM pg_class c "
    "WHERE c.relnamespace = 'public'::regnamespace AND c.relname = %s AND c.relkind = 'v'"
)
_FUNCTION_EXPOSED_SQL = (
    "SELECT to_regprocedure(%s) IS NOT NULL, "
    "coalesce(has_function_privilege('public', to_regprocedure(%s), 'EXECUTE'), false), "
    "coalesce(has_function_privilege(%s, to_regprocedure(%s), 'EXECUTE'), false)"
)
_COLUMN_EXPOSED_SQL = (
    "SELECT a.attname FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
    "WHERE c.relnamespace = 'public'::regnamespace AND c.relname = %s AND a.attnum > 0 AND NOT a.attisdropped "
    "AND NOT (a.attname = ANY(%s)) AND has_column_privilege(%s, c.oid, a.attnum, 'SELECT, INSERT, UPDATE, REFERENCES') "
    "ORDER BY a.attnum"
)
_ROW_SECURITY_SQL = (
    "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c "
    "WHERE c.relnamespace = 'public'::regnamespace AND c.relname = ANY(%s) ORDER BY 1"
)
_POLICIES_SQL = (
    "SELECT c.relname, p.polcmd::text, p.polpermissive, p.polroles = '{0}'::oid[], "
    "pg_get_expr(p.polqual, p.polrelid), pg_get_expr(p.polwithcheck, p.polrelid) "
    "FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid "
    "WHERE c.relnamespace = 'public'::regnamespace AND c.relname = ANY(%s)"
)
# Views and materialized views reading a watched table: one row per (view, table, column read; 0 = the
# whole table, which is what both `count(*)` and a whole-row reference record).
_DEPENDENT_VIEWS_SQL = (
    "SELECT DISTINCT vn.nspname, v.relname, t.relname, a.attname, v.relowner = t.relowner, "
    "vn.nspname LIKE 'pg\\_temp\\_%%' "
    "FROM pg_depend d "
    "JOIN pg_rewrite r ON r.oid = d.objid "
    "JOIN pg_class v ON v.oid = r.ev_class "
    "JOIN pg_namespace vn ON vn.oid = v.relnamespace "
    "JOIN pg_class t ON t.oid = d.refobjid "
    "LEFT JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = d.refobjsubid AND d.refobjsubid > 0 "
    "WHERE d.classid = 'pg_rewrite'::regclass AND d.refclassid = 'pg_class'::regclass "
    "AND v.oid <> t.oid AND v.relkind IN ('v', 'm') "
    "AND t.relnamespace = 'public'::regnamespace AND t.relname = ANY(%s)"
)
_VIEW_COLUMNS_SQL = (
    "SELECT a.attname FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
    "WHERE c.relnamespace = 'public'::regnamespace AND c.relname = %s AND a.attnum > 0 AND NOT a.attisdropped "
    "ORDER BY a.attnum"
)
# Every SECURITY DEFINER function or procedure in any schema but the system ones, by its exact signature
# (schema-qualified, independent of search_path) and whether it returns `trigger`. Whoever may execute it
# is NOT asked: an aggregate's support functions are checked against the aggregate's owner, not its
# caller, so a definer transition function with EXECUTE revoked from PUBLIC still runs for any role
# that may call the aggregate (measured on 16 and 17). Executed without parameters: `%` is literal.
_DEFINER_FUNCTIONS_SQL = (
    "SELECT n.nspname || '.' || p.proname || '(' || pg_get_function_identity_arguments(p.oid) || ')', "
    "p.prorettype = 'trigger'::regtype "
    "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
    "WHERE p.prosecdef AND n.nspname NOT IN ('pg_catalog', 'information_schema') "
    "AND n.nspname NOT LIKE 'pg\\_toast%' AND n.nspname NOT LIKE 'pg\\_temp\\_%' ORDER BY 1"
)
# A watched table with children: `GRANT SELECT ON ALL TABLES` reaches a partition or an inheritance
# child, and a query on the child applies the child's policies, not the parent's.
_CHILDREN_SQL = (
    "SELECT p.relname, c.relname FROM pg_inherits i JOIN pg_class p ON p.oid = i.inhparent "
    "JOIN pg_class c ON c.oid = i.inhrelid "
    "WHERE p.relnamespace = 'public'::regnamespace AND p.relname = ANY(%s) ORDER BY 1, 2"
)
_APPEND_ONLY_SQL = (
    "SELECT c.relname, has_table_privilege(%s, c.oid, 'DELETE, TRUNCATE'), "
    "has_any_column_privilege(%s, c.oid, 'UPDATE') "
    "FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relname = ANY(%s) ORDER BY 1"
)


class FenceError(RuntimeError):
    """A privilege step did not leave a role as this module defines; its transaction rolls back."""


class ReadonlyGrantError(FenceError):
    """The read-only role's block failed a check; the role keeps the grants it had."""


class AppendOnlyError(FenceError):
    """The app role still holds a privilege the append-only step takes away; nothing changed."""


def _quoted(name: str) -> str:
    # Only the hard-coded identifiers above reach SQL; refuse anything else outright.
    if not _IDENTIFIER.fullmatch(name):
        raise ValueError(f"not a plain identifier: {name!r}")
    return f'"{name}"'


def _normalised(expression: str | None) -> str:
    return re.sub(r"\s|\(|\)|::text", "", expression or "").lower()


#: The tenant policy's expression as the migrations write it (``8f75de16fc5b._tenant``), normalised.
_TENANT_EXPRESSION = _normalised("athlete_id = current_setting('app.athlete_id')::uuid")


def role_exists(cur: Cursor, role: str) -> bool:
    cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
    return cur.fetchone() is not None


def _existing(cur: Cursor, tables: Sequence[str]) -> set[str]:
    cur.execute(_TABLES_SQL, (list(tables),))
    return {row[0] for row in cur.fetchall()}


def _columns(cur: Cursor, table: str) -> list[str]:
    cur.execute(_COLUMNS_SQL, (table,))
    return [row[0] for row in cur.fetchall()]


def grant_block(readable_present: Mapping[str, Sequence[str]] | None = None) -> tuple[str, ...]:
    """The statements, in order: schema usage, SELECT on every table, the fenced objects revoked, then
    each column-fenced table's readable columns granted back.

    ``readable_present`` names, per column-fenced table, the listed readable columns that exist (the caller
    reads them from the catalogue); without it every listed column is assumed present.
    """
    role = _quoted(READONLY_ROLE)
    revoked = ", ".join(_quoted(t) for t in (*SECRET_TABLES, *FENCED_TABLES, *COLUMN_FENCED_TABLES))
    statements = [
        f"GRANT USAGE ON SCHEMA public TO {role}",
        f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {role}",
        f"REVOKE ALL ON {revoked} FROM {role}",
    ]
    for table, fence in COLUMN_FENCED_TABLES.items():
        columns = fence.readable if readable_present is None else readable_present.get(table, ())
        if columns:
            listed = ", ".join(_quoted(c) for c in columns)
            statements.append(f"GRANT SELECT ({listed}) ON {_quoted(table)} TO {role}")
    return tuple(statements)


def _tenant_policy_problems(cur: Cursor, tables: Sequence[str]) -> list[str]:
    problems: list[str] = []
    cur.execute(_ROW_SECURITY_SQL, (list(tables),))
    for table, enabled, forced in cur.fetchall():
        if not (enabled and forced):
            problems.append(f"fenced table {table}: row-level security not enabled and forced")
    cur.execute(_POLICIES_SQL, (list(tables),))
    tenant: set[str] = set()
    for table, command, permissive, to_public, using, check in cur.fetchall():
        is_tenant = _normalised(using) == _TENANT_EXPRESSION and _normalised(check) in ("", _TENANT_EXPRESSION)
        if not is_tenant:
            problems.append(f"fenced table {table}: a policy that is not the tenant policy")
        elif permissive and command == "*" and to_public and _normalised(check) == _TENANT_EXPRESSION:
            tenant.add(table)
    problems += [f"fenced table {t}: no tenant policy" for t in sorted(set(tables) - tenant)]
    return problems


def _dependent_view_problems(cur: Cursor) -> list[str]:
    """The view checks, with the session's ``search_path`` pinned while they run: ``pg_get_viewdef``
    qualifies a name that is not visible unqualified (``search_path = pg_catalog``, or a temp table named
    ``plan_items``, prints ``public.plan_items``), so the pinned digests hold for ``public, pg_temp`` only.
    Set for the session and restored after, so it holds in autocommit and inside a transaction alike."""
    cur.execute("SELECT current_setting('search_path')")
    saved = cur.fetchone()[0]
    cur.execute("SELECT set_config('search_path', 'public, pg_temp', false)")
    try:
        return _dependent_view_problems_on_public(cur)
    finally:
        cur.execute("SELECT set_config('search_path', %s, false)", (saved,))


def _dependent_view_problems_on_public(cur: Cursor) -> list[str]:
    watched = [*SECRET_TABLES, *FENCED_TABLES, *COLUMN_FENCED_TABLES]
    cur.execute(_DEPENDENT_VIEWS_SQL, (watched,))
    views: dict[tuple[str, str], bool] = {}  # (schema, view) -> owned by every table it reads
    for schema, view, _table, _column, same_owner, temporary in cur.fetchall():
        # Every view that reads a watched table at all, a column-fenced one included: a whole-row
        # reference beside a named column (`SELECT page, row_to_json(pc)`) records the named column
        # only (measured on 16), so no column list can prove a view stays off a closed column.
        if temporary and not same_owner:
            continue  # a session's own temp view: it reads with its maker's privileges (module docstring)
        key = (schema, view)
        views[key] = views.get(key, True) and bool(same_owner)
    problems: list[str] = []
    for (schema, view), same_owner in sorted(views.items()):
        pinned = COUNT_VIEWS.get(view) if schema == "public" else None
        if pinned is None:
            problems.append(f"view {schema}.{view} reads a fenced object and is not on COUNT_VIEWS")
            continue
        if not same_owner:
            problems.append(f"view {schema}.{view}: not owned by the owner of the tables it reads")
        cur.execute(_VIEW_COLUMNS_SQL, (view,))
        if tuple(row[0] for row in cur.fetchall()) != tuple(pinned):
            problems.append(f"view {schema}.{view}: its columns are not the ones pinned in COUNT_VIEWS")
        cur.execute(_VIEW_META_SQL, (view,))
        meta = cur.fetchone()
        if meta is None:  # a materialized view: none is allowed to read a fenced object
            problems.append(f"view {schema}.{view}: not a plain view")
            continue
        options, definition = meta
        if tuple(sorted(options or ())) != COUNT_VIEW_OPTIONS:
            problems.append(f"view {schema}.{view}: its options are not exactly {', '.join(COUNT_VIEW_OPTIONS)}")
        if _digest(definition) != COUNT_VIEW_DEFINITIONS.get(view):
            problems.append(f"view {schema}.{view}: its definition is not the one pinned in COUNT_VIEW_DEFINITIONS")
    return problems


def _digest(definition: str | None) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", definition or "").strip().encode()).hexdigest()


def view_definition_digest(cur: Cursor, view: str) -> str | None:
    """The digest :data:`COUNT_VIEW_DEFINITIONS` pins for a view in ``public``; None when no such view."""
    cur.execute(_VIEW_META_SQL, (view,))
    meta = cur.fetchone()
    return None if meta is None else _digest(meta[1])


def _function_problems(cur: Cursor, role: str) -> list[str]:
    cur.execute(_FUNCTION_EXPOSED_SQL, (TRIGGER_FUNCTION, TRIGGER_FUNCTION, role, TRIGGER_FUNCTION))
    exists, by_public, by_role = cur.fetchone()
    if not exists:
        return [f"trigger function {TRIGGER_FUNCTION} does not exist"]
    problems = [f"PUBLIC may execute {TRIGGER_FUNCTION}"] if by_public else []
    if by_role:
        problems.append(f"{role}: may execute {TRIGGER_FUNCTION}")
    return problems


def _membership_problems(cur: Cursor, role: str, *, maintain: bool) -> list[str]:
    """The role is a member of no role at all: a membership the privilege checks cannot see (``INHERIT
    FALSE, SET TRUE``) still lets it ``SET ROLE`` into the other role and read with its rights, the app
    role's every athlete's item text included (p2 second read). On 17 or later, ``pg_maintain`` (MAINTAIN
    on every table) is named on its own as well; it can only be reached through a membership."""
    cur.execute(
        "SELECT r.rolname FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.roleid "
        "JOIN pg_roles u ON u.oid = m.member WHERE u.rolname = %s ORDER BY 1",
        (role,),
    )
    problems = [f"{role}: is a member of {row[0]}; it may be a member of no role" for row in cur.fetchall()]
    if maintain:
        cur.execute("SELECT pg_has_role(%s, 'pg_maintain', 'MEMBER')", (role,))
        if cur.fetchone()[0]:
            problems.append(f"{role}: is a member of pg_maintain")
    return problems


def fence_exposures(cur: Cursor, role: str | None = None) -> list[str]:
    """Everything that breaks the read-only role's fence, by object name; empty when it holds. Reads only.

    ``role`` defaults to :data:`READONLY_ROLE`, which must exist (``has_*_privilege`` raises 42704 for a
    role that does not).
    """
    role = role or READONLY_ROLE
    exposures: list[str] = []
    missing = sorted(set(FENCED_TABLES) - _existing(cur, FENCED_TABLES))
    exposures += [f"fenced table {t} does not exist" for t in missing]
    missing_column_fenced = sorted(set(COLUMN_FENCED_TABLES) - _existing(cur, list(COLUMN_FENCED_TABLES)))
    exposures += [f"column-fenced table {t} does not exist" for t in missing_column_fenced]
    closed = [*SECRET_TABLES, *FENCED_TABLES]
    cur.execute("SELECT current_setting('server_version_num')::int")
    maintain = cur.fetchone()[0] >= _MAINTAIN_FROM
    cur.execute(_TABLE_EXPOSED_SQL.format(extra=", MAINTAIN" if maintain else ""), (closed, role, role))
    exposures += [f"{role}: holds a privilege on {row[0]}" for row in cur.fetchall()]
    exposures += _membership_problems(cur, role, maintain=maintain)
    exposures += _function_problems(cur, role)
    for table, fence in COLUMN_FENCED_TABLES.items():
        if table in missing_column_fenced:
            continue
        cur.execute(_COLUMN_EXPOSED_SQL, (table, list(fence.readable), role))
        exposures += [f"{role}: holds a privilege on {table}.{row[0]}" for row in cur.fetchall()]
    present_fenced = [t for t in FENCED_TABLES if t not in missing]
    if present_fenced:
        exposures += _tenant_policy_problems(cur, present_fenced)
    exposures += _dependent_view_problems(cur)
    cur.execute(_CHILDREN_SQL, ([*SECRET_TABLES, *FENCED_TABLES, *COLUMN_FENCED_TABLES],))
    exposures += [f"{parent} has a child table {child}; a fenced table may have none" for parent, child in cur]
    cur.execute(_DEFINER_FUNCTIONS_SQL)
    exposures += [
        f"SECURITY DEFINER routine {signature} exists; none may but the page-cache trigger function"
        for signature, is_trigger in cur.fetchall()
        if not (signature in DEFINER_FUNCTIONS_ALLOWED and is_trigger)
    ]
    return exposures


class GrantWarnings(BaseModel):
    """What the read-only block left that is worth a warning, never a failure."""

    #: Tables and views the role cannot read that are not fenced on purpose.
    unreadable: list[str] = []
    #: Listed readable columns that do not exist (``table.column``): a rename the list has not followed.
    missing_columns: list[str] = []
    #: Columns of a column-fenced table on neither list: closed by default, named so someone decides.
    unlisted_columns: list[str] = []


def apply_readonly_grants(cur: Cursor) -> GrantWarnings:
    """Run the read-only block on ``cur``, inside the caller's transaction, then check its result.

    Raises :class:`ReadonlyGrantError` when a fenced table is missing or a check finds an exposure, so the
    caller's transaction rolls back and the role keeps the grants it had. Returns the warnings.
    """
    missing = sorted(set(FENCED_TABLES) - _existing(cur, FENCED_TABLES))
    if missing:
        raise ReadonlyGrantError(f"{READONLY_ROLE}: fenced tables do not exist {missing}")
    readable_present: dict[str, list[str]] = {}
    warnings = GrantWarnings()
    for table, fence in COLUMN_FENCED_TABLES.items():
        columns = _columns(cur, table)
        readable_present[table] = [c for c in fence.readable if c in columns]
        warnings.missing_columns += [f"{table}.{c}" for c in fence.readable if c not in columns]
        warnings.unlisted_columns += [
            f"{table}.{c}" for c in columns if c not in fence.readable and c not in fence.fenced
        ]
    for statement in grant_block(readable_present):
        cur.execute(statement)
    exposures = fence_exposures(cur)
    if exposures:
        raise ReadonlyGrantError("; ".join(exposures))
    cur.execute(_VISIBILITY_SQL, (READONLY_ROLE,))
    on_purpose = {*SECRET_TABLES, *FENCED_TABLES, *COLUMN_FENCED_TABLES}
    warnings.unreadable = sorted(t for t, ok in cur.fetchall() if not ok and t not in on_purpose)
    return warnings


def append_only_exposures(cur: Cursor, role: str | None = None) -> list[str]:
    """Every privilege the app role holds that the append-only step takes away; empty when none. Reads only."""
    role = role or APP_ROLE
    watched = [*APPEND_ONLY_TABLES, *NO_DELETE_TABLES]
    cur.execute(_APPEND_ONLY_SQL, (role, role, watched))
    found = {table: (delete, update) for table, delete, update in cur.fetchall()}
    exposures = [f"append-only table {t} does not exist" for t in watched if t not in found]
    for table, (delete, update) in sorted(found.items()):
        if delete:
            exposures.append(f"{role}: may delete from {table}")
        if update and table in APPEND_ONLY_TABLES:
            exposures.append(f"{role}: may update {table}")
    return exposures


def apply_append_only(cur: Cursor) -> None:
    """Take UPDATE, DELETE and TRUNCATE from the app role on the append-only tables (DELETE and TRUNCATE on
    :data:`NO_DELETE_TABLES`), inside the caller's transaction, then check; raises :class:`AppendOnlyError`."""
    role = _quoted(APP_ROLE)
    append_only = ", ".join(_quoted(t) for t in APPEND_ONLY_TABLES)
    no_delete = ", ".join(_quoted(t) for t in NO_DELETE_TABLES)
    cur.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON {append_only} FROM {role}")
    cur.execute(f"REVOKE DELETE, TRUNCATE ON {no_delete} FROM {role}")
    exposures = append_only_exposures(cur)
    if exposures:
        raise AppendOnlyError("; ".join(exposures))


class GrantRefresh(BaseModel):
    """What :func:`refresh_readonly_grants` did: whether the role existed, and its warnings."""

    applied: bool
    warnings: GrantWarnings = GrantWarnings()


def _owner_engine():
    # The migration role (traen_owner in production, the one Alembic uses), never the runtime
    # app_database_url: only a table's owner can grant and revoke on it.
    return create_engine(get_settings().database_url, poolclass=NullPool)


def refresh_readonly_grants() -> GrantRefresh:
    """Re-apply the read-only block as the schema owner, if the role exists; one transaction.

    Returns ``applied=False``, changing nothing, when no read-only role exists (every dev and test cluster).
    Never creates the role, alters its settings or sets a password.
    """
    engine = _owner_engine()
    try:
        with engine.begin() as conn:
            cur = conn.connection.driver_connection.cursor()
            if not role_exists(cur, READONLY_ROLE):
                return GrantRefresh(applied=False)
            warnings = apply_readonly_grants(cur)
        return GrantRefresh(applied=True, warnings=warnings)
    finally:
        engine.dispose()


def refresh_append_only() -> bool:
    """Apply the append-only step as the schema owner, if the app role exists; one transaction.

    Returns whether it ran: False, changing nothing, when no app role exists (every dev and test cluster).
    """
    engine = _owner_engine()
    try:
        with engine.begin() as conn:
            cur = conn.connection.driver_connection.cursor()
            if not role_exists(cur, APP_ROLE):
                return False
            apply_append_only(cur)
        return True
    finally:
        engine.dispose()


class PrivilegeAudit(BaseModel):
    """Every check, run read-only: which roles were there to check, and what is exposed."""

    readonly_checked: bool
    app_checked: bool
    exposures: list[str] = []


def privilege_audit(cur: Cursor) -> PrivilegeAudit:
    """Run every check on ``cur`` and change nothing; a role that does not exist is not checked."""
    readonly = role_exists(cur, READONLY_ROLE)
    app = role_exists(cur, APP_ROLE)
    exposures = (fence_exposures(cur) if readonly else []) + (append_only_exposures(cur) if app else [])
    return PrivilegeAudit(readonly_checked=readonly, app_checked=app, exposures=exposures)


def audit_privileges() -> PrivilegeAudit:
    """:func:`privilege_audit` on the runtime role's connection, in a READ ONLY transaction (``traen doctor``)."""
    settings = get_settings()
    engine = create_engine(
        settings.app_database_url or settings.database_url,
        poolclass=NullPool,
        connect_args={"options": "-c default_transaction_read_only=on"},
    )
    try:
        with engine.begin() as conn:
            return privilege_audit(conn.connection.driver_connection.cursor())
    finally:
        engine.dispose()
