"""The restore drill proves a backup without ever hurting the live database (m002 TASK-009).

`scripts/infra/restore_drill.py` touches production once a month. These hold it to:
- the census's NO FORCE window rolls back, so every forced table is still forced
  afterwards (run against the real test database);
- a quiet database compares equal, a table that moved during the backup is "in flight"
  only when its restored count lies between the live counts, and anything else fails;
- the drill deletes only `restore_drill`, removes a leftover first, cleans up when a
  later step fails, and honours `--keep`.

Scaleway is a recorder, so no backup is taken and nothing is deleted.
"""

from __future__ import annotations

import datetime as dt
import os

import pytest
from sqlalchemy import create_engine, text

from scripts.infra import restore_drill
from scripts.infra.restore_drill import Census

OWNER_URL = "postgresql+psycopg://traen_owner:pw@192.0.2.1:5432/traen?sslmode=require&channel_binding=require"


@pytest.fixture(autouse=True)
def _instance_from_the_listing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SCW_RDB_INSTANCE_ID", raising=False)


def _census(counts: dict[str, int], *, forced: int = 2, policies: int = 2, head: str = "c2e4") -> Census:
    return Census(counts=counts, forced=forced, policies=policies, head=head)


def test_the_census_window_rolls_back_and_leaves_every_table_forced() -> None:
    url = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
    engine = create_engine(os.environ["DATABASE_URL"])
    forced_sql = text(
        "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE c.relkind = 'r' AND c.relforcerowsecurity AND n.nspname = 'public'"
    )
    with engine.connect() as conn:
        forced_before = conn.execute(forced_sql).scalar_one()
    result = restore_drill.census(url)
    with engine.connect() as conn:
        assert conn.execute(forced_sql).scalar_one() == forced_before > 0
    engine.dispose()
    assert result.forced == forced_before
    assert "public.alembic_version" in result.counts and result.head
    assert result.policies > 0 and all(n >= 0 for n in result.counts.values())



def test_the_census_locks_one_table_at_a_time_and_only_while_it_counts_it(monkeypatch) -> None:
    """`ALTER TABLE ... NO FORCE` locks the table against the app until its rollback. One window
    for the whole census once held every forced table locked until the last count."""
    import psycopg
    from psycopg import sql

    real_connect = psycopg.connect
    held: list[int] = []

    def spying_connect(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        execute = conn.execute

        def execute_and_look(query, *a, **k):
            cursor = execute(query, *a, **k)
            if isinstance(query, sql.Composed) and query.as_string(conn).startswith("SELECT count(*) FROM"):
                held.append(execute(
                    "SELECT count(*) FROM pg_locks WHERE pid = pg_backend_pid() "
                    "AND locktype = 'relation' AND mode = 'AccessExclusiveLock'"
                ).fetchone()[0])
            return cursor

        conn.execute = execute_and_look
        return conn

    monkeypatch.setattr(restore_drill.psycopg, "connect", spying_connect)
    url = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
    result = restore_drill.census(url)

    assert len(held) == len(result.counts) and result.forced > 1
    assert max(held) == 1  # a forced table's own lock, never another's

def test_a_quiet_database_compares_equal() -> None:
    live = _census({"public.a": 3, "public.b": 0})
    lines, ok = restore_drill.compare(live, live, live)
    assert ok and lines == ["2 tables: 2 equal, 0 in flight, 0 mismatched; forced 2, policies 2, head c2e4"]


def test_a_table_written_during_the_backup_is_in_flight_only_within_its_range() -> None:
    before, after = _census({"public.runs": 10, "public.a": 3}), _census({"public.runs": 12, "public.a": 3})
    lines, ok = restore_drill.compare(before, after, _census({"public.runs": 11, "public.a": 3}))
    assert ok and "in flight public.runs: live 10 -> 12 during the backup, restored 11" in lines
    lines, ok = restore_drill.compare(before, after, _census({"public.runs": 13, "public.a": 3}))
    assert not ok and "MISMATCH public.runs: live 10 -> 12, restored 13" in lines


@pytest.mark.parametrize(
    "restored",
    [
        _census({"public.a": 2, "public.b": 0}),  # a row lost on a quiet table
        _census({"public.a": 3}),  # a table missing
        _census({"public.a": 3, "public.b": 0}, forced=1),  # FORCE lost
        _census({"public.a": 3, "public.b": 0}, head="other"),  # another schema version
    ],
)
def test_anything_else_is_a_mismatch(restored: Census) -> None:
    live = _census({"public.a": 3, "public.b": 0})
    lines, ok = restore_drill.compare(live, live, restored)
    assert not ok and any(line.startswith("MISMATCH") for line in lines)


def test_a_restore_that_exposes_a_fenced_object_fails_the_drill() -> None:
    live = _census({"public.a": 3})
    exposed = _census({"public.a": 3}).model_copy(
        update={"exposures": ["claude_readonly: holds a privilege on page_cache.payload"]}
    )
    lines, ok = restore_drill.compare(live, live, exposed)
    assert not ok
    assert "EXPOSED in the restore: claude_readonly: holds a privilege on page_cache.payload" in lines
    assert "MISMATCH privileges: live 0 exposures, restored 1" in lines


def test_the_census_runs_the_privilege_checks_read_only(monkeypatch) -> None:
    # In the test cluster neither role exists, so nothing is checked; a stand-in that holds a
    # secret table's SELECT shows the census reads the exposure, and changes nothing.
    from traen.db import readonly_grants

    url = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
    assert restore_drill.census(url).exposures == []
    monkeypatch.setattr(readonly_grants, "READONLY_ROLE", "pg_checkpoint")
    engine = create_engine(os.environ["DATABASE_URL"])
    try:
        with engine.begin() as conn:
            conn.execute(text("GRANT SELECT ON push_subscriptions TO pg_checkpoint"))
        assert restore_drill.census(url).exposures == ["pg_checkpoint: holds a privilege on push_subscriptions"]
    finally:
        with engine.begin() as conn:
            conn.execute(text("REVOKE ALL ON push_subscriptions FROM pg_checkpoint"))
        engine.dispose()


class FakeScaleway:
    """Records every scw call and answers like the CLI's JSON."""

    def __init__(self, *, databases: set[str] | None = None, backup_status: str = "ready") -> None:
        self.calls: list[tuple[str, ...]] = []
        self.databases = {"rdb", "traen"} | (databases or set())
        self.backup_status = backup_status

    def __call__(self, *args: str):
        self.calls.append(args)
        verb = args[:3]
        if verb == ("rdb", "instance", "list"):
            return [{"id": "inst-1", "name": "traen-db"}, {"id": "inst-2", "name": "traen-db-old"}]
        if verb == ("rdb", "database", "list"):
            return [{"name": name} for name in sorted(self.databases)]
        if verb == ("rdb", "backup", "create"):
            return {"id": "bk-1", "status": "creating"}
        if verb == ("rdb", "backup", "wait"):
            return {"id": "bk-1", "status": self.backup_status, "size": 52_000_000}
        if verb == ("rdb", "backup", "restore"):
            self.databases.add(args[-1].removeprefix("database-name="))
            return {"id": "bk-1", "status": "restoring"}
        if verb == ("rdb", "database", "delete"):
            self.databases.discard(args[-1].removeprefix("name="))
        return {}

    def deletes(self) -> list[tuple[str, ...]]:
        return [c for c in self.calls if c[:3] == ("rdb", "database", "delete")]


def _run(scw: FakeScaleway, *, keep: bool = False, count=None):
    lines: list[str] = []
    live = _census({"public.a": 3})
    status = restore_drill.drill(
        keep=keep, scw=scw, count=count or (lambda url: live), owner_url=lambda: OWNER_URL, out=lines.append,
        now=lambda: dt.datetime(2026, 11, 3, 4, 40, tzinfo=dt.UTC),
    )
    return status, lines


def test_the_drill_restores_grants_compares_and_deletes_only_its_copy() -> None:
    scw = FakeScaleway()
    urls: list[str] = []
    status, lines = _run(scw, count=lambda url: urls.append(url) or _census({"public.a": 3}))
    assert status == 0
    verbs = [c[:3] for c in scw.calls]
    order = [("rdb", "backup", "create"), ("rdb", "backup", "restore"), ("rdb", "privilege", "set"),
             ("rdb", "database", "delete")]
    assert [verbs.index(v) for v in order] == sorted(verbs.index(v) for v in order)
    assert ("rdb", "backup", "create", "instance-id=inst-1", "database-name=traen",
            "name=restore-drill-20261103T044000Z", "expires-at=2026-11-10T04:40:00Z") in scw.calls
    assert scw.deletes() == [("rdb", "database", "delete", "instance-id=inst-1", "name=restore_drill")]
    assert [u.split("/")[-1].split("?")[0] for u in urls] == ["traen", "traen", "restore_drill"]
    assert "privilege: traen_owner granted all on restore_drill" in lines
    assert "cleanup: restore_drill deleted" in lines


def test_a_leftover_copy_is_removed_before_the_backup() -> None:
    scw = FakeScaleway(databases={"restore_drill"})
    status, _ = _run(scw)
    assert status == 0
    first_delete = scw.calls.index(scw.deletes()[0])
    assert first_delete < scw.calls.index(next(c for c in scw.calls if c[:3] == ("rdb", "backup", "create")))


def test_a_failed_restore_census_still_deletes_the_copy() -> None:
    scw = FakeScaleway()

    def count(url: str) -> Census:
        if "restore_drill" in url:
            raise restore_drill.ScwError("the restored database refused the connection")
        return _census({"public.a": 3})

    with pytest.raises(restore_drill.ScwError):
        _run(scw, count=count)
    assert scw.deletes() == [("rdb", "database", "delete", "instance-id=inst-1", "name=restore_drill")]


def test_keep_leaves_the_copy() -> None:
    scw = FakeScaleway()
    status, lines = _run(scw, keep=True)
    assert status == 0 and scw.deletes() == [] and any(line.startswith("--keep") for line in lines)


def test_a_backup_that_is_not_ready_stops_before_any_restore() -> None:
    scw = FakeScaleway(backup_status="error")
    with pytest.raises(restore_drill.ScwError, match="not ready"):
        _run(scw)
    assert not any(c[:3] == ("rdb", "backup", "restore") for c in scw.calls)


def test_a_mismatch_exits_2() -> None:
    counts = iter([_census({"public.a": 3}), _census({"public.a": 3}), _census({"public.a": 2})])
    status, lines = _run(FakeScaleway(), count=lambda url: next(counts))
    assert status == 2 and "MISMATCH public.a: live 3 -> 3, restored 2" in lines


def test_the_rehearsal_copy_can_be_drilled_and_nothing_else() -> None:
    scw = FakeScaleway()
    urls: list[str] = []
    lines: list[str] = []
    status = restore_drill.drill(
        database="traen_rehearsal", scw=scw, count=lambda url: urls.append(url) or _census({"public.a": 3}),
        owner_url=lambda: OWNER_URL, out=lines.append, now=lambda: dt.datetime(2026, 10, 3, 20, 0, tzinfo=dt.UTC),
    )
    assert status == 0
    create = next(c for c in scw.calls if c[:3] == ("rdb", "backup", "create"))
    assert "database-name=traen_rehearsal" in create
    assert [u.split("/")[-1].split("?")[0] for u in urls] == ["traen_rehearsal", "traen_rehearsal", "restore_drill"]
    with pytest.raises(restore_drill.ScwError, match="refusing to drill"):
        restore_drill.drill(database="rdb", scw=FakeScaleway(), owner_url=lambda: OWNER_URL, out=lines.append)


def test_the_delete_guard_refuses_the_live_database(monkeypatch) -> None:
    monkeypatch.setattr(restore_drill, "DRILL_DB", "traen")
    scw = FakeScaleway()
    with pytest.raises(RuntimeError, match="refusing to delete"):
        restore_drill.drop_drill_database("inst-1", scw, print)
    assert scw.deletes() == []


def test_a_database_failure_prints_its_type_and_sqlstate_only(monkeypatch, capsys) -> None:
    """libpq quotes the connection string, password included, into a connection failure: the
    drill's failure line names the error's type and SQLSTATE and nothing of its text (WP31)."""
    import psycopg

    def failing_drill(**kwargs):
        raise psycopg.errors.ConnectionFailure(f'connection failed: "{OWNER_URL}"')

    monkeypatch.setattr(restore_drill, "drill", failing_drill)
    assert restore_drill.main([]) == 1
    err = capsys.readouterr().err
    assert "pw@" not in err and "192.0.2.1" not in err
    assert "ConnectionFailure" in err and "08006" in err


def test_a_scaleway_failure_still_says_what_failed(monkeypatch, capsys) -> None:
    """A `ScwError` never carries a call's output (`scw_cli`), so its message is printed whole."""

    def failing_drill(**kwargs):
        raise restore_drill.ScwError("scw rdb backup create failed (exit 1)")

    monkeypatch.setattr(restore_drill, "drill", failing_drill)
    assert restore_drill.main([]) == 1
    assert "scw rdb backup create failed (exit 1)" in capsys.readouterr().err
