"""The grant step, proved by logging in (plan-store package 2, Frozen 3; p2-security-read L1, S6).

Two LOGIN roles stand in for the read-only role and the app role. Roles are cluster-wide, so they are
uniquely named per run and never ``claude_readonly`` or ``traen_app`` (a role of that name would send
every other test's ``coach upgrade`` down the grant path); the module's two role constants are pointed
at them. The test role creates them (it holds CREATEROLE on PostgreSQL 16 or later: checks.yml,
``scripts/dev_postgres.sh``) and drops them in a ``finally``, after revoking what
they hold (``DROP OWNED BY`` needs the role's privileges, which a creator does not have: measured).

Every refusal is pinned to SQLSTATE 42501 with an athlete that has rows set: an unset or empty
``app.athlete_id`` raises 42704 or 22P02 whatever the privileges, so ``pytest.raises(psycopg.Error)``
would pass with the fence broken. The item store's real tables and counts views are proved with the
real lists, two athletes holding unequal items (``_assert_store_fenced``). The failure paths of the
fenced-table and dependent-view checks are proved on scratch objects this test creates and names
through the monkeypatched lists, which then replace the real ones; each is dropped afterwards.
What a command reads as the reader is proved here too, where a column it may not read would stop it.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterator

import psycopg
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool
from typer.testing import CliRunner

from scripts.infra import bootstrap_db
from tests.traen.chat.night import checked_review
from tests.traen.conftest import TEST_DATABASE_URL
from traen.chat.admin import status_lines
from traen.cli import app
from traen.db import readonly_grants
from traen.db.coach_chat_models import CoachWakeUp
from traen.db.context import use_athlete
from traen.db.second_opinion_models import SecondOpinion
from traen.db.session import open_session
from traen.opinion import store as opinions

URL = make_url(TEST_DATABASE_URL)
ATHLETE_A = uuid.UUID("aaaaaaaa-0000-4000-8000-0000000000a1")
ATHLETE_B = uuid.UUID("bbbbbbbb-0000-4000-8000-0000000000b2")
READABLE = readonly_grants.COLUMN_FENCED_TABLES["page_cache"].readable
DENIED = "42501"
#: The item store's tables, named here rather than read from the list the test proves.
STORE = ("plan_items", "plan_item_revisions")


def _libpq(**changes: str) -> str:
    """The test database's libpq URL, as some role (a socket DSN keeps its host)."""
    return URL.set(drivername="postgresql", **changes).render_as_string(hide_password=False)


def _owner() -> psycopg.Connection:
    return psycopg.connect(_libpq(), autocommit=True)


def _sqlstate(conn: psycopg.Connection, statement: str) -> str | None:
    """The statement's SQLSTATE, or None when it ran."""
    try:
        conn.execute(statement)
    except psycopg.Error as exc:
        return exc.sqlstate
    return None


class Roles:
    """The two stand-ins, their logins, and the scratch objects the test made (dropped afterwards)."""

    def __init__(self, suffix: str, password: str) -> None:
        self.suffix = suffix
        self.readonly = f"p2a_ro_{suffix}"
        self.app = f"p2a_app_{suffix}"
        self.password = password
        self.scratch: list[str] = []  # "DROP ..." statements, run in reverse

    def login(self, role: str, athlete: uuid.UUID = ATHLETE_A) -> psycopg.Connection:
        conn = psycopg.connect(_libpq(username=role, password=self.password), autocommit=True)
        conn.execute("SELECT set_config('app.athlete_id', %s, false)", (str(athlete),))
        return conn


#: Each athlete's items in the store, as (id, kind): unequal counts, a folded kind each, so the counts
#: views can only answer the right numbers for the athlete the session sets.
ITEMS = {
    ATHLETE_A: (("i_a00000000001", "rule"), ("i_a00000000002", "episode")),
    ATHLETE_B: (("i_b00000000001", "rule"), ("i_b00000000002", "gate"), ("i_b00000000003", "fact")),
}
#: Each athlete's week items, as (id, ISO week, status, role), no revisions: the week-roles view answers
#: the set weeks of the athlete the session sets, and never B's withdrawn one.
WEEKS = {
    ATHLETE_A: (("i_a0000000w047", "2026-W47", "set", "step"),),
    ATHLETE_B: (("i_b0000000w047", "2026-W47", "set", "taper"), ("i_b0000000w048", "2026-W48", "withdrawn", "hold")),
}


def _seed() -> None:
    """Two athletes with rows: A one stored page and one tool call, B two stored pages; in the item
    store A two items and B three, each with one revision."""
    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        with engine.begin() as conn:
            for athlete, pages in ((ATHLETE_A, 1), (ATHLETE_B, 2)):
                conn.execute(text("INSERT INTO athletes (id, name) VALUES (:a, 'p2a test')"), {"a": athlete})
                conn.execute(text("SELECT set_config('app.athlete_id', :a, true)"), {"a": str(athlete)})
                for n in range(pages):
                    conn.execute(text(
                        "INSERT INTO page_cache (athlete_id, page, params, as_of, zone, build, data_version, payload) "
                        "VALUES (:a, 'today', :p, DATE '2026-11-19', 'Europe/Copenhagen', 'b', 1, :body)"
                    ), {"a": athlete, "p": f'{{"n": {n}}}', "body": b'{"made-up": "page text"}'})
                for item_id, kind in ITEMS[athlete]:
                    conn.execute(text(
                        "INSERT INTO plan_items (id, kind, status, is_open, revision, content) "
                        "VALUES (:id, :kind, 'open', true, 1, '{\"made-up\": \"item text\"}')"
                    ), {"id": item_id, "kind": kind})
                    conn.execute(text(
                        "INSERT INTO plan_item_revisions (id, item_id, revision, content, author, reason, write_id) "
                        "VALUES (gen_random_uuid(), :id, 1, '{\"made-up\": \"item text\"}', 'mcp', 'made-up reason', "
                        "'w_0123456789abcdef')"
                    ), {"id": item_id})
                for item_id, week, status, role in WEEKS[athlete]:
                    conn.execute(text(
                        "INSERT INTO plan_items (id, kind, status, is_open, week_key, revision, content) "
                        "VALUES (:id, 'week', :status, true, :week, 1, "
                        "jsonb_build_object('role', CAST(:role AS text), 'intent', 'made-up intent'))"
                    ), {"id": item_id, "status": status, "week": week, "role": role})
            conn.execute(text("SELECT set_config('app.athlete_id', :a, true)"), {"a": str(ATHLETE_A)})
            conn.execute(text(
                "INSERT INTO tool_calls (id, athlete_id, tool, duration_ms, outcome, caller) "
                "VALUES (gen_random_uuid(), :a, 'plan_week', 3, 'ok', 'cli')"
            ), {"a": ATHLETE_A})
    finally:
        engine.dispose()


def _unseed() -> None:
    engine = create_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        with engine.begin() as conn:  # the schema-owning test role, as the suite's own reset
            conn.execute(text("DELETE FROM athletes WHERE id IN (:a, :b)"), {"a": ATHLETE_A, "b": ATHLETE_B})
    finally:
        engine.dispose()


def _todays_grants(owner: psycopg.Connection, roles: Roles) -> None:
    """The privileges before this PR: the old block for the reader, the bootstrap's blanket DML for the app."""
    ro, app_role = f'"{roles.readonly}"', f'"{roles.app}"'
    owner.execute(f"GRANT USAGE ON SCHEMA public TO {ro}")
    owner.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {ro}")
    owner.execute(f"REVOKE ALL ON garmin_credentials, push_subscriptions FROM {ro}")
    owner.execute(f"GRANT USAGE ON SCHEMA public TO {app_role}")
    owner.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {app_role}")
    owner.execute(f"GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO {app_role}")


@pytest.fixture()
def roles(monkeypatch) -> Iterator[Roles]:
    with _owner() as owner:
        can_create = owner.execute("SELECT rolcreaterole FROM pg_roles WHERE rolname = current_user").fetchone()[0]
        if not can_create:
            pytest.fail(
                "the test role needs CREATEROLE (PostgreSQL 16 or later) to log in as stand-ins: run "
                "`bash scripts/dev_postgres.sh`, or as a superuser `ALTER ROLE traen CREATEROLE`"
            )
        made = Roles(uuid.uuid4().hex[:10], uuid.uuid4().hex)
        try:
            for role in (made.readonly, made.app):
                owner.execute(f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{made.password}'")
                owner.execute(f'GRANT CONNECT ON DATABASE "{URL.database}" TO "{role}"')
            monkeypatch.setattr(readonly_grants, "READONLY_ROLE", made.readonly)
            monkeypatch.setattr(readonly_grants, "APP_ROLE", made.app)
            _seed()
            _todays_grants(owner, made)
            yield made
        finally:
            for statement in reversed(made.scratch):
                owner.execute(statement)
            _unseed()
            # The app stand-in first, CASCADE: a grant it made to the reader goes with its grant option.
            for role in (made.app, made.readonly):
                if owner.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone() is None:
                    continue
                quoted = f'"{role}"'
                for what in ("ALL TABLES IN SCHEMA public", "ALL SEQUENCES IN SCHEMA public",
                             "ALL FUNCTIONS IN SCHEMA public", "SCHEMA public", f'DATABASE "{URL.database}"'):
                    owner.execute(f"REVOKE ALL ON {what} FROM {quoted} CASCADE")
                owner.execute(f"DROP ROLE {quoted}")


def _upgrade():
    return CliRunner().invoke(app, ["coach", "upgrade"])


def _public_tables(owner: psycopg.Connection) -> list[str]:
    return [r[0] for r in owner.execute(
        "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'p', 'v', 'm') "
        "ORDER BY 1"
    ).fetchall()]


def _assert_reader_fenced(roles: Roles) -> None:
    with roles.login(roles.readonly) as reader:
        for table in readonly_grants.SECRET_TABLES:
            assert _sqlstate(reader, f"SELECT * FROM {table}") == DENIED, table
        assert _sqlstate(reader, "SELECT payload FROM page_cache") == DENIED
        assert _sqlstate(reader, "SELECT * FROM page_cache") == DENIED
        assert _sqlstate(reader, "SELECT 1 FROM page_cache WHERE length(payload) > 0") == DENIED
        assert reader.execute("SELECT count(*) FROM page_cache").fetchone()[0] == 1
        rows = reader.execute(f"SELECT {', '.join(READABLE)} FROM page_cache").fetchall()
        assert [row[0] for row in rows] == [ATHLETE_A]
    with roles.login(roles.readonly, ATHLETE_B) as reader:
        assert reader.execute("SELECT count(*) FROM page_cache").fetchone()[0] == 2


def _assert_store_fenced(roles: Roles) -> None:
    """The item store, with the real lists: both tables refused whole, the views answering one athlete's
    counts, and the trigger function no longer the reader's to attach."""
    for athlete, items in ITEMS.items():
        with roles.login(roles.readonly, athlete) as reader:
            for table in STORE:
                for query in (f"SELECT * FROM {table}", f"SELECT count(*) FROM {table}",
                              f"SELECT content FROM {table}"):
                    assert _sqlstate(reader, query) == DENIED, (table, query)
            rows = reader.execute("SELECT kind_group, is_open, overdue_weeks, items FROM plan_item_counts").fetchall()
            named = sorted((kind, 1) for _id, kind in items if kind in ("rule", "gate"))
            assert sorted((r[0], r[3]) for r in rows if r[0] not in ("other", "week")) == named
            assert [r[1:] for r in rows if r[0] == "other"] == [(None, None, 1)]  # the episode or fact
            assert sum(r[3] for r in rows if r[0] == "week") == len(WEEKS[athlete])
            assert reader.execute("SELECT sum(revisions) FROM plan_item_revision_counts").fetchone()[0] == len(items)
            roles_read = reader.execute("SELECT week_key, role FROM plan_week_roles ORDER BY 1").fetchall()
            assert roles_read == [(week, role) for _id, week, status, role in WEEKS[athlete] if status == "set"]
    with roles.login(roles.readonly) as reader:
        assert _sqlstate(reader, "CREATE TEMP TABLE p2b_hook (athlete_id uuid)") is None
        assert _sqlstate(reader, (
            "CREATE TRIGGER p2b_hook AFTER INSERT ON p2b_hook FOR EACH ROW "
            "EXECUTE FUNCTION public.bump_athlete_data_version('athlete_id')"
        )) == DENIED


def _assert_app_append_only(roles: Roles) -> None:
    with roles.login(roles.app) as app_conn:
        assert app_conn.execute("SELECT count(*) FROM tool_calls").fetchone()[0] == 1
        assert _sqlstate(app_conn, (
            "INSERT INTO tool_calls (id, tool, duration_ms, outcome, caller) "
            "VALUES (gen_random_uuid(), 'plan_week', 4, 'ok', 'cli')"
        )) is None
        # The app writes the store (its triggers still fire with EXECUTE revoked from PUBLIC) and cannot
        # delete an item with history: the key's NO ACTION, whatever the app's DELETE on the items.
        assert _sqlstate(app_conn, (
            "INSERT INTO plan_item_revisions (id, item_id, revision, content, author, reason, write_id) "
            "VALUES (gen_random_uuid(), 'i_a00000000001', 2, '{}', 'mcp', 'made-up reason', 'w_0123456789abcdef')"
        )) is None
        assert _sqlstate(app_conn, "DELETE FROM plan_items WHERE id = 'i_a00000000001'") == "23503"
        for table, column in (("tool_calls", "duration_ms"), ("answer_history", "value"),
                              ("plan_item_revisions", "reason")):
            assert _sqlstate(app_conn, f"UPDATE {table} SET {column} = {column}") == DENIED, table
            assert _sqlstate(app_conn, f"DELETE FROM {table}") == DENIED, table
            assert _sqlstate(app_conn, f"TRUNCATE {table}") == DENIED, table
        # A column added after the table (migration a7d3f9c2e614) is no more updatable than the rest.
        assert _sqlstate(app_conn, "UPDATE tool_calls SET refusal_code = refusal_code") == DENIED
        assert _sqlstate(app_conn, f"DELETE FROM athletes WHERE id = '{ATHLETE_A}'") == DENIED
        # Everything else the app does is unchanged: it still writes the athlete's other tables.
        assert _sqlstate(app_conn, "UPDATE athletes SET name = name WHERE false") is None
        assert _sqlstate(app_conn, "DELETE FROM page_cache WHERE false") is None


def test_the_refresh_fences_the_reader_and_makes_the_app_append_only(roles):
    with _owner() as owner, roles.login(roles.readonly) as reader:
        # Today's grant, the starting point: the reader reads a stored page's content and the items' text.
        assert reader.execute("SELECT payload FROM page_cache").fetchone() is not None
        for table in STORE:
            assert reader.execute(f"SELECT content FROM {table}").fetchone() is not None, table
        tables = _public_tables(owner)
    with roles.login(roles.app) as app_conn:
        assert _sqlstate(app_conn, "UPDATE tool_calls SET duration_ms = duration_ms") is None

    for _ in range(2):  # the second run is the one every later deploy makes
        result = _upgrade()
        assert result.exit_code == 0, result.output
        assert "readonly_grants_applied" in result.output and "append_only_applied" in result.output
        assert "readonly_grants_tables_unreadable" not in result.output

    _assert_reader_fenced(roles)
    _assert_store_fenced(roles)
    closed = {*readonly_grants.SECRET_TABLES, *readonly_grants.FENCED_TABLES, *readonly_grants.COLUMN_FENCED_TABLES}
    with roles.login(roles.readonly) as reader:
        for table in sorted(set(tables) - closed):
            assert _sqlstate(reader, f"SELECT * FROM {table} LIMIT 0") is None, table
    _assert_app_append_only(roles)


def test_the_reader_reads_the_chats_status_its_review_checks_and_wake_ups_included(roles):
    """``traen chat status`` runs on this role in production, which may not read a wake-up's note."""
    sent = dt.datetime(2026, 12, 21, 2, 30)
    checked_review(ATHLETE_A, sent, "found", points=24, findings=2, answer="done")
    with use_athlete(ATHLETE_A), open_session() as s:
        s.add(CoachWakeUp(id="wake_1", created_at=sent, note="x", awaited=True, latest=dt.date(2026, 12, 23)))
    assert _upgrade().exit_code == 0
    engine = create_engine(URL.set(username=roles.readonly, password=roles.password), poolclass=NullPool)
    try:
        with Session(engine) as s:
            s.execute(text("SELECT set_config('app.athlete_id', :a, true)"), {"a": str(ATHLETE_A)})
            lines = status_lines(s, now=sent.replace(tzinfo=dt.timezone.utc))
    finally:
        engine.dispose()
    assert lines[-3:] == [
        "  2026-12-21: found, 24 checked, 2 findings; answer done, 0 writes",
        "wake-ups, the last 28 days: 1 set, 1 the athlete waits for; sooner on: nothing 1", "  ended: still open 1"]


def test_the_reader_counts_second_opinions_and_reads_no_word_of_one(roles):
    """``traen chat status`` again: the counts, on the role that may not read what was asked, said or answered. And the
    app role can delete no opinion."""
    with use_athlete(ATHLETE_A), open_session() as s:
        s.add(SecondOpinion(id="o_1", caller="mcp", decision="taper", starts_on=dt.date(2027, 5, 1),
                            ends_on=dt.date(2027, 5, 14), asked={"draft": "x", "told": "", "reasons": "x"},
                            status="done", report={"points": []}, material=1, choices=0, withdrawn=2, kept=1))
    assert _upgrade().exit_code == 0
    engine = create_engine(URL.set(username=roles.readonly, password=roles.password), poolclass=NullPool)
    try:
        with Session(engine) as s:
            s.execute(text("SELECT set_config('app.athlete_id', :a, true)"), {"a": str(ATHLETE_A)})
            lines = opinions.status_lines(s)
    finally:
        engine.dispose()
    assert lines[-1].endswith("taper, asked by mcp, done, 1 material, 0 choice, 2 withdrawn; changed 0, partly 0, "
                              "kept 1, unanswered 0")
    with roles.login(roles.readonly) as reader:
        for column in ("asked", "report", "answers"):
            assert _sqlstate(reader, f"SELECT {column} FROM second_opinions") == DENIED, column
    with roles.login(roles.app) as app:
        assert _sqlstate(app, "DELETE FROM second_opinions") == DENIED


def test_the_restore_runbooks_app_grants_land_append_only(roles):
    with _owner() as owner, owner.transaction():
        bootstrap_db.apply_app_grants(owner.cursor())
    _assert_app_append_only(roles)
    with _owner() as owner:
        audit = readonly_grants.privilege_audit(owner.cursor())
    assert audit.app_checked and not [e for e in audit.exposures if roles.app in e]


# ── the fenced-table and dependent-view checks, on scratch objects ──────────────


@pytest.fixture()
def fenced(roles, monkeypatch) -> str:
    """A forced-RLS scratch table with a text column and the tenant policy, fenced through the list,
    with the fence already applied once (the previous privileges a failed block must leave)."""
    table = f"p2a_fenced_{roles.suffix}"
    with _owner() as owner:
        owner.execute(
            f"CREATE TABLE {table} (athlete_id uuid NOT NULL DEFAULT current_setting('app.athlete_id')::uuid, "
            "body text NOT NULL)"
        )
        roles.scratch.append(f"DROP TABLE IF EXISTS {table} CASCADE")
        owner.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        owner.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        owner.execute(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            "USING (athlete_id = current_setting('app.athlete_id')::uuid) "
            "WITH CHECK (athlete_id = current_setting('app.athlete_id')::uuid)"
        )
        for athlete, n in ((ATHLETE_A, 1), (ATHLETE_B, 2)):
            with owner.transaction():
                owner.execute("SELECT set_config('app.athlete_id', %s, true)", (str(athlete),))
                for _ in range(n):
                    owner.execute(f"INSERT INTO {table} (body) VALUES ('made-up item text')")
    monkeypatch.setattr(readonly_grants, "FENCED_TABLES", (table,))
    result = _upgrade()
    assert result.exit_code == 0, result.output
    return table


def _allow_view(monkeypatch, view: str, columns: tuple[str, ...]) -> None:
    """Put a scratch view on the allow-list in place of the real ones, its definition pinned as it stands."""
    with _owner() as owner:
        digest = readonly_grants.view_definition_digest(owner.cursor(), view)
    monkeypatch.setattr(readonly_grants, "COUNT_VIEWS", {view: columns})
    monkeypatch.setattr(readonly_grants, "COUNT_VIEW_DEFINITIONS", {view: digest})


def _scratch(roles: Roles, create: str, drop: str) -> None:
    with _owner() as owner:
        owner.execute(create)
    roles.scratch.append(drop)


def _assert_refused_and_previous_kept(roles: Roles, table: str, *names: str) -> None:
    result = _upgrade()
    assert result.exit_code == 1, result.output
    assert "readonly_grants_failed" in result.output and "ReadonlyGrantError" in result.output
    for name in names:
        assert name in result.output, name
    assert "made-up" not in result.output  # names, never data
    # Rolled back: the fence as it was, and the planted object not granted.
    _assert_reader_fenced(roles)
    with roles.login(roles.readonly) as reader:
        assert _sqlstate(reader, f"SELECT body FROM {table}") == DENIED
        for name in names:
            if name.startswith("p2a_v_"):
                assert _sqlstate(reader, f"SELECT * FROM {name}") == DENIED, name


def test_a_fenced_table_is_refused_whole(roles, fenced):
    for _ in range(2):
        assert _upgrade().exit_code == 0
    with roles.login(roles.readonly) as reader:
        assert _sqlstate(reader, f"SELECT body FROM {fenced}") == DENIED
        assert _sqlstate(reader, f"SELECT count(*) FROM {fenced}") == DENIED
    _assert_reader_fenced(roles)


def test_a_view_over_a_fenced_table_fails_the_block(roles, fenced):
    view = f"p2a_v_body_{roles.suffix}"
    _scratch(roles, f"CREATE VIEW {view} AS SELECT body FROM {fenced}", f"DROP VIEW IF EXISTS {view}")
    _assert_refused_and_previous_kept(roles, fenced, view)


def test_a_view_over_the_stored_pages_content_fails_the_block(roles, fenced):
    view = f"p2a_v_payload_{roles.suffix}"
    _scratch(roles, f"CREATE VIEW {view} AS SELECT page, convert_from(payload, 'UTF8') AS t FROM page_cache",
             f"DROP VIEW IF EXISTS {view}")
    _assert_refused_and_previous_kept(roles, fenced, view)


def test_a_whole_row_view_over_the_stored_pages_fails_the_block(roles, fenced):
    # pg_depend records a whole-row reference as the table alone, as it does count(*): both fail.
    view = f"p2a_v_whole_{roles.suffix}"
    _scratch(roles, f"CREATE VIEW {view} AS SELECT row_to_json(pc) AS j FROM page_cache pc",
             f"DROP VIEW IF EXISTS {view}")
    _assert_refused_and_previous_kept(roles, fenced, view)


def test_a_whole_row_reference_beside_a_readable_column_fails_the_block(roles, fenced):
    # pg_depend records `page` only for this view, which returns the payload inside `j`.
    view = f"p2a_v_mixed_{roles.suffix}"
    _scratch(roles, f"CREATE VIEW {view} AS SELECT page, row_to_json(pc) AS j FROM page_cache pc",
             f"DROP VIEW IF EXISTS {view}")
    _assert_refused_and_previous_kept(roles, fenced, view)


def test_even_a_view_over_readable_page_columns_must_be_on_the_allow_list(roles, fenced, monkeypatch):
    view = f"p2a_v_pages_{roles.suffix}"
    _scratch(roles, f"CREATE VIEW {view} WITH (security_barrier) AS SELECT page, built_at FROM page_cache",
             f"DROP VIEW IF EXISTS {view}")
    _assert_refused_and_previous_kept(roles, fenced, view)
    _allow_view(monkeypatch, view, ("page", "built_at"))
    result = _upgrade()
    assert result.exit_code == 0, result.output
    with roles.login(roles.readonly) as reader:
        assert reader.execute(f"SELECT count(*) FROM {view}").fetchone()[0] == 1


def test_a_definer_function_fails_the_block_even_with_execute_revoked_from_public(roles, fenced):
    function = f"p2a_f_{roles.suffix}"
    _scratch(roles, (
        f"CREATE FUNCTION {function}() RETURNS text LANGUAGE sql STABLE SECURITY DEFINER "
        f"SET search_path = pg_catalog, public AS $$ SELECT string_agg(body, ',') FROM {fenced} $$"
    ), f"DROP FUNCTION IF EXISTS {function}()")
    _assert_refused_and_previous_kept(roles, fenced, function)
    # Revoking EXECUTE from PUBLIC does not keep it from the reader (an aggregate's transition function
    # runs with the aggregate owner's EXECUTE check), so it still fails.
    with _owner() as owner:
        owner.execute(f"REVOKE EXECUTE ON FUNCTION {function}() FROM PUBLIC")
    _assert_refused_and_previous_kept(roles, fenced, function)


@pytest.mark.parametrize("in_public", [True, False], ids=["public", "other_schema"])
def test_an_aggregate_over_a_revoked_definer_transition_function_fails_the_block(roles, fenced, in_public):
    # The transition function reads the stored pages' content as its owner; EXECUTE on it is revoked
    # from PUBLIC exactly as a migration would, and the aggregate is callable by every role.
    schema = "public" if in_public else f"p2a_s_{roles.suffix}"
    if not in_public:
        _scratch(roles, f"CREATE SCHEMA {schema}", f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        with _owner() as owner:
            owner.execute(f"GRANT USAGE ON SCHEMA {schema} TO PUBLIC")
    step, aggregate = f"{schema}.p2a_step_{roles.suffix}", f"{schema}.p2a_agg_{roles.suffix}"
    _scratch(roles, (
        f"CREATE FUNCTION {step}(acc text, x int) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER "
        "SET search_path = pg_catalog, public AS $$ SELECT coalesce(acc, '') || "
        "coalesce((SELECT string_agg(convert_from(payload, 'UTF8'), ',') FROM page_cache), '') $$"
    ), f"DROP FUNCTION IF EXISTS {step}(text, int) CASCADE")
    with _owner() as owner:
        owner.execute(f"REVOKE EXECUTE ON FUNCTION {step}(text, int) FROM PUBLIC")
    _scratch(roles, f"CREATE AGGREGATE {aggregate}(int) (SFUNC = {step}, STYPE = text)",
             f"DROP AGGREGATE IF EXISTS {aggregate}(int)")
    _assert_refused_and_previous_kept(roles, fenced, f"{step}(acc text, x integer)")


def test_the_allowed_trigger_function_alone_passes(roles, fenced):
    # The fixture's two upgrades already passed with it in place; this pins that it is the only one.
    with _owner() as owner:
        rows = owner.execute(
            "SELECT p.oid::regprocedure::text, p.prorettype = 'trigger'::regtype FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid = p.pronamespace WHERE p.prosecdef "
            "AND n.nspname NOT IN ('pg_catalog', 'information_schema')"
        ).fetchall()
    assert rows == [("bump_athlete_data_version()", True)]
    assert _upgrade().exit_code == 0


def _assert_doctor_reports(*names: str) -> None:
    result = CliRunner().invoke(app, ["doctor", "--all"])
    assert result.exit_code == 1, result.output
    assert "PRIVILEGE_EXPOSED" in result.output
    for name in names:
        assert name in result.output, name


def test_an_overload_of_the_allowed_trigger_function_fails_the_block_and_the_doctor(roles, fenced):
    # Same name as the allowed trigger function, another signature, returns the stored pages' content.
    _scratch(roles, (
        "CREATE FUNCTION public.bump_athlete_data_version(t text) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER "
        "SET search_path = pg_catalog, public AS $$ SELECT string_agg(convert_from(payload, 'UTF8'), ',') "
        "FROM page_cache $$"
    ), "DROP FUNCTION IF EXISTS public.bump_athlete_data_version(text)")
    signature = "public.bump_athlete_data_version(t text)"
    _assert_refused_and_previous_kept(roles, fenced, signature)
    _assert_doctor_reports(signature)


def test_a_definer_function_in_another_schema_fails_the_block_and_the_doctor(roles, fenced):
    schema = f"p2a_s_{roles.suffix}"
    _scratch(roles, f"CREATE SCHEMA {schema}", f"DROP SCHEMA IF EXISTS {schema} CASCADE")
    with _owner() as owner:
        owner.execute(f"GRANT USAGE ON SCHEMA {schema} TO PUBLIC")
        owner.execute(
            f"CREATE FUNCTION {schema}.peek() RETURNS text LANGUAGE sql STABLE SECURITY DEFINER "
            f"SET search_path = pg_catalog, public AS $$ SELECT string_agg(body, ',') FROM {fenced} $$"
        )
    _assert_refused_and_previous_kept(roles, fenced, f"{schema}.peek()")
    _assert_doctor_reports(f"{schema}.peek()")


def test_a_view_in_public_over_a_definer_function_elsewhere_fails_the_block_and_the_doctor(roles, fenced):
    # The view reads no fenced table itself (pg_depend names the function only); the function is what leaks.
    schema = f"p2a_s_{roles.suffix}"
    view = f"p2a_v_wrap_{roles.suffix}"
    _scratch(roles, f"CREATE SCHEMA {schema}", f"DROP SCHEMA IF EXISTS {schema} CASCADE")
    with _owner() as owner:
        owner.execute(
            f"CREATE FUNCTION {schema}.peek() RETURNS text LANGUAGE sql STABLE SECURITY DEFINER "
            f"SET search_path = pg_catalog, public AS $$ SELECT string_agg(body, ',') FROM {fenced} $$"
        )
    _scratch(roles, f"CREATE VIEW {view} AS SELECT {schema}.peek() AS t", f"DROP VIEW IF EXISTS {view}")
    _assert_refused_and_previous_kept(roles, fenced, f"{schema}.peek()")
    with roles.login(roles.readonly) as reader:
        assert _sqlstate(reader, f"SELECT * FROM {view}") == DENIED  # the failed block granted it nothing
    _assert_doctor_reports(f"{schema}.peek()")


def test_a_fenced_table_with_a_child_fails_the_block(roles, fenced):
    child = f"p2a_child_{roles.suffix}"
    _scratch(roles, f"CREATE TABLE {child} () INHERITS ({fenced})", f"DROP TABLE IF EXISTS {child}")
    _assert_refused_and_previous_kept(roles, fenced, f"{fenced} has a child table {child}")
    with roles.login(roles.readonly) as reader:
        assert _sqlstate(reader, f"SELECT body FROM {child}") == DENIED


def test_the_stored_pages_with_a_child_table_fail_the_block(roles, fenced):
    child = f"p2a_pages_child_{roles.suffix}"
    _scratch(roles, f"CREATE TABLE {child} () INHERITS (page_cache)", f"DROP TABLE IF EXISTS {child}")
    _assert_refused_and_previous_kept(roles, fenced, f"page_cache has a child table {child}")


def test_a_fenced_table_without_forced_row_security_fails_the_block(roles, fenced):
    with _owner() as owner:
        owner.execute(f"ALTER TABLE {fenced} NO FORCE ROW LEVEL SECURITY")
    _assert_refused_and_previous_kept(roles, fenced, fenced, "not enabled and forced")


def test_a_column_grant_by_another_grantor_fails_the_block(roles, fenced):
    # The owner's REVOKE ALL removes only its own grants; has_table_privilege would not see this one.
    with _owner() as owner:
        owner.execute(f'GRANT SELECT (body) ON {fenced} TO "{roles.app}" WITH GRANT OPTION')
    with roles.login(roles.app) as app_conn:
        app_conn.execute(f'GRANT SELECT (body) ON {fenced} TO "{roles.readonly}"')
    result = _upgrade()
    assert result.exit_code == 1, result.output
    assert "ReadonlyGrantError" in result.output and f"holds a privilege on {fenced}" in result.output


def test_a_missing_fenced_table_fails_the_block(roles, monkeypatch):
    monkeypatch.setattr(readonly_grants, "FENCED_TABLES", (f"p2a_gone_{roles.suffix}",))
    result = _upgrade()
    assert result.exit_code == 1, result.output
    assert "fenced tables do not exist" in result.output and f"p2a_gone_{roles.suffix}" in result.output


def test_a_count_view_on_the_allow_list_answers_one_athletes_count(roles, fenced, monkeypatch):
    view = f"p2a_counts_{roles.suffix}"
    _scratch(roles, f"CREATE VIEW {view} WITH (security_barrier) AS SELECT count(*) AS items FROM {fenced}",
             f"DROP VIEW IF EXISTS {view}")
    _allow_view(monkeypatch, view, ("items",))
    result = _upgrade()
    assert result.exit_code == 0, result.output
    with roles.login(roles.readonly) as reader:
        assert reader.execute(f"SELECT items FROM {view}").fetchone()[0] == 1
    with roles.login(roles.readonly, ATHLETE_B) as reader:
        assert reader.execute(f"SELECT items FROM {view}").fetchone()[0] == 2

    monkeypatch.setattr(readonly_grants, "COUNT_VIEWS", {view: ("items", "bytes")})
    result = _upgrade()
    assert result.exit_code == 1 and "not the ones pinned" in result.output, result.output


# ── the item store's own counts views and trigger function, with the real lists ──


def _applied(roles: Roles) -> None:
    result = _upgrade()
    assert result.exit_code == 0, result.output


def _assert_block_and_doctor_refuse(*names: str) -> None:
    result = _upgrade()
    assert result.exit_code == 1, result.output
    assert "readonly_grants_failed" in result.output and "ReadonlyGrantError" in result.output
    for name in names:
        assert name in result.output, name
    assert "made-up" not in result.output
    _assert_doctor_reports(*names)


def test_a_counts_view_replaced_under_the_same_names_fails_the_block_and_the_doctor(roles):
    _applied(roles)
    with _owner() as owner:
        (original,) = owner.execute("SELECT pg_get_viewdef('plan_item_counts'::regclass, true)").fetchone()
        owner.execute(
            "CREATE OR REPLACE VIEW plan_item_counts WITH (security_barrier) AS SELECT content::text AS kind_group, "
            "is_open, NULL::text AS overdue_weeks, 1::bigint AS items, 1::bigint AS content_bytes FROM plan_items"
        )
    roles.scratch.append(f"CREATE OR REPLACE VIEW plan_item_counts WITH (security_barrier) AS {original}")
    with _owner() as owner:  # the names are the pinned ones: only the definition tells
        cur = owner.cursor()
        assert readonly_grants.view_definition_digest(cur, "plan_item_counts") != (
            readonly_grants.COUNT_VIEW_DEFINITIONS["plan_item_counts"])
    _assert_block_and_doctor_refuse("plan_item_counts: its definition is not the one pinned")


def test_a_counts_view_without_its_barrier_fails_the_block_and_the_doctor(roles):
    _applied(roles)
    with _owner() as owner:
        owner.execute("ALTER VIEW plan_item_revision_counts RESET (security_barrier)")
    roles.scratch.append("ALTER VIEW plan_item_revision_counts SET (security_barrier = true)")
    _assert_block_and_doctor_refuse("plan_item_revision_counts: its options are not exactly security_barrier=true")


@pytest.mark.parametrize("drift", [
    # The same names and types, the allow-list dropped: a goal's prose `role` would reach the reader.
    "SELECT week_key, content ->> 'role' AS role FROM plan_items WHERE kind = 'week' AND status = 'set'",
    # The same names and types, the status filter dropped: a withdrawn week would show.
    "SELECT week_key, CASE WHEN content ->> 'role' IN ('step', 'hold', 'unload', 'taper', 'off') "
    "THEN content ->> 'role' END AS role FROM plan_items WHERE kind = 'week'",
], ids=["no_allow_list", "no_status_filter"])
def test_the_week_roles_view_replaced_under_the_same_names_fails_the_block_and_the_doctor(roles, drift):
    _applied(roles)
    with _owner() as owner:
        (original,) = owner.execute("SELECT pg_get_viewdef('plan_week_roles'::regclass, true)").fetchone()
        owner.execute(f"CREATE OR REPLACE VIEW plan_week_roles WITH (security_barrier) AS {drift}")
    roles.scratch.append(f"CREATE OR REPLACE VIEW plan_week_roles WITH (security_barrier) AS {original}")
    with _owner() as owner:  # the names and the barrier are the pinned ones: only the definition tells
        cur = owner.cursor()
        assert readonly_grants.view_definition_digest(cur, "plan_week_roles") != (
            readonly_grants.COUNT_VIEW_DEFINITIONS["plan_week_roles"])
    _assert_block_and_doctor_refuse("plan_week_roles: its definition is not the one pinned")


@pytest.mark.parametrize("grantee", ["PUBLIC", "reader"])
def test_the_trigger_function_executable_again_fails_the_block_and_the_doctor(roles, grantee):
    _applied(roles)
    who = "PUBLIC" if grantee == "PUBLIC" else f'"{roles.readonly}"'
    with _owner() as owner:
        owner.execute(f"GRANT EXECUTE ON FUNCTION public.bump_athlete_data_version() TO {who}")
    roles.scratch.append(f"REVOKE EXECUTE ON FUNCTION public.bump_athlete_data_version() FROM {who}")
    expected = "PUBLIC may execute" if grantee == "PUBLIC" else f"{roles.readonly}: may execute"
    _assert_block_and_doctor_refuse(expected)


def test_a_role_membership_of_the_reader_fails_the_block_and_the_doctor(roles):
    # INHERIT FALSE: no privilege test sees the app role's rights on the reader. SET TRUE: SET ROLE gets them.
    _applied(roles)
    with _owner() as owner:
        owner.execute(f'GRANT "{roles.app}" TO "{roles.readonly}" WITH INHERIT FALSE, SET TRUE')
    roles.scratch.append(f'REVOKE "{roles.app}" FROM "{roles.readonly}"')
    with roles.login(roles.readonly) as reader:
        assert _sqlstate(reader, "SELECT content FROM plan_items") == DENIED
        reader.execute(f'SET ROLE "{roles.app}"')
        assert reader.execute("SELECT content FROM plan_items").fetchone() is not None  # the hole itself
    _assert_block_and_doctor_refuse(f"{roles.readonly}: is a member of {roles.app}; it may be a member of no role")


def test_the_view_checks_ignore_the_checking_sessions_search_path(roles):
    """``pg_get_viewdef`` qualifies a name the session's path hides; the checks pin the path while they run."""
    _applied(roles)
    with _owner() as owner:
        cur = owner.cursor()
        for hostile in ("SET search_path = pg_catalog", "CREATE TEMP TABLE plan_items (x int)"):
            owner.execute(hostile)
            assert readonly_grants.fence_exposures(cur) == [], hostile
            assert readonly_grants.privilege_audit(cur).exposures == [], hostile
        assert owner.execute("SELECT current_setting('search_path')").fetchone()[0] == "pg_catalog"  # restored
        owner.execute("RESET search_path")
        assert readonly_grants.fence_exposures(cur) == []  # the temp plan_items, first on the default path


def test_maintain_on_a_fenced_table_fails_the_block_on_17_or_later(roles):
    with _owner() as owner:
        if owner.execute("SELECT current_setting('server_version_num')::int").fetchone()[0] < 170000:
            pytest.skip("MAINTAIN exists from PostgreSQL 17")
    _applied(roles)
    exposed = f"{roles.readonly}: holds a privilege on plan_item_revisions"
    with _owner() as owner:  # the owner's grant: the doctor sees it (the block's REVOKE ALL would clear it)
        owner.execute(f'GRANT MAINTAIN ON plan_item_revisions TO "{roles.readonly}"')
    _assert_doctor_reports(exposed)
    with _owner() as owner:  # another grantor's: the owner's REVOKE ALL leaves it, so the block refuses
        owner.execute(f'REVOKE MAINTAIN ON plan_item_revisions FROM "{roles.readonly}"')
        owner.execute(f'GRANT MAINTAIN ON plan_item_revisions TO "{roles.app}" WITH GRANT OPTION')
    with roles.login(roles.app) as app_conn:
        app_conn.execute(f'GRANT MAINTAIN ON plan_item_revisions TO "{roles.readonly}"')
    _assert_block_and_doctor_refuse(exposed)


def test_a_temp_view_another_role_made_over_a_fenced_table_is_skipped(roles):
    _applied(roles)
    with roles.login(roles.readonly) as reader, roles.login(roles.app) as app_conn:
        for conn in (reader, app_conn):  # each in its own session, held open across the block
            assert _sqlstate(conn, "CREATE TEMP VIEW p2b_peek AS SELECT content FROM plan_items") is None
        result = _upgrade()
        assert result.exit_code == 0, result.output
        assert _sqlstate(reader, "SELECT * FROM p2b_peek") == DENIED  # it reads with its maker's rights
        with _owner() as owner:
            assert not readonly_grants.privilege_audit(owner.cursor()).exposures


def test_a_temp_view_the_tables_owner_made_over_a_fenced_table_fails_the_block(roles):
    _applied(roles)
    with _owner() as owner:
        owner.execute("CREATE TEMP VIEW p2b_peek AS SELECT content FROM plan_items")
        result = _upgrade()  # while the owner's session, and so its temp view, is open
    assert result.exit_code == 1, result.output
    assert "p2b_peek reads a fenced object and is not on COUNT_VIEWS" in result.output
