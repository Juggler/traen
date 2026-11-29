"""The snapshot drill restores a copy, fences it and deletes only that copy.

`scripts/infra/snapshot_drill.py` restores a scheduled snapshot of production as a new instance.
These hold it to:
- the copy's shape must equal the live database's, while its counts, up to six hours old, are
  listed and never fail it; a copy with no rows fails;
- the copy's ACL admits this runner alone before anything connects to it;
- it deletes only the copy its own restore returned (a leftover by its prefix first), never the
  live instance, cleans up when a later step fails, and honours `--keep`.

Scaleway is a recorder, so nothing is restored and nothing is deleted.
"""

from __future__ import annotations

import datetime as dt

import pytest

from scripts.infra import snapshot_drill
from scripts.infra.restore_drill import Census

OWNER_URL = "postgresql+psycopg://traen_owner:pw@192.0.2.1:5432/traen?sslmode=require&channel_binding=require"
NOW = dt.datetime(2026, 11, 29, 18, 0, tzinfo=dt.UTC)


@pytest.fixture(autouse=True)
def _instance_from_the_listing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SCW_RDB_INSTANCE_ID", raising=False)


def _census(counts: dict[str, int], *, head: str = "c2e4", **extra) -> Census:
    return Census(counts=counts, forced=2, policies=2, head=head, **extra)


class FakeScaleway:
    """Records every scw call and answers like the CLI's JSON."""

    def __init__(self, *, leftover: bool = False, copy_status: str = "ready", endpoint: bool = True) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.leftover = leftover
        self.copy_status = copy_status
        self.endpoint = endpoint

    def _copy(self, status: str) -> dict:
        endpoints = [{"ip": "198.51.100.7", "port": 6543, "load_balancer": {}}] if self.endpoint else []
        return {"id": "copy-1", "name": self.name, "status": status, "endpoints": endpoints}

    def __call__(self, *args: str):
        self.calls.append(args)
        verb = args[:3]
        if verb == ("rdb", "instance", "list"):
            if args[3] == "name=traen-db":
                return [{"id": "inst-1", "name": "traen-db"}, {"id": "inst-2", "name": "traen-db-old"}]
            return [{"id": "old-copy", "name": "traen-db-snapshot-drill-20261101t000000z"}] if self.leftover else []
        if verb == ("rdb", "snapshot", "list"):
            return [
                {"id": "snap-old", "instance_id": "inst-1", "name": "traen-db_autobackup", "status": "ready",
                 "created_at": "2026-11-29T09:45:11Z", "node_type": "db-dev-s"},
                {"id": "snap-new", "instance_id": "inst-1", "name": "traen-db_autobackup", "status": "ready",
                 "created_at": "2026-11-29T15:45:23Z", "node_type": "db-dev-s"},
                {"id": "snap-making", "instance_id": "inst-1", "name": "traen-db_autobackup", "status": "creating",
                 "created_at": "2026-11-29T17:45:00Z", "node_type": "db-dev-s"},
                {"id": "snap-other", "instance_id": "inst-2", "name": "traen-db_autobackup", "status": "ready",
                 "created_at": "2026-11-29T17:50:00Z", "node_type": "db-dev-s"},
            ]
        if verb == ("rdb", "snapshot", "restore"):
            self.name = next(a for a in args if a.startswith("instance-name=")).removeprefix("instance-name=")
            return self._copy("provisioning")
        if verb == ("rdb", "instance", "wait"):
            return self._copy(self.copy_status)
        if verb == ("rdb", "endpoint", "create"):
            self.endpoint = True
        return {}

    def deletes(self) -> list[tuple[str, ...]]:
        return [c for c in self.calls if c[:3] == ("rdb", "instance", "delete")]


def _run(scw: FakeScaleway, *, keep: bool = False, count=None):
    lines: list[str] = []
    status = snapshot_drill.drill(
        keep=keep, scw=scw, count=count or (lambda url: _census({"public.a": 3})), owner_url=lambda: OWNER_URL,
        address=lambda: "203.0.113.9", out=lines.append, now=lambda: NOW, clock=lambda: 0.0,
    )
    return status, lines


def test_an_equal_shape_passes_and_counts_that_moved_since_the_snapshot_are_listed() -> None:
    live = _census({"public.a": 3, "public.runs": 12})
    lines, ok = snapshot_drill.compare(live, _census({"public.a": 3, "public.runs": 10}))
    assert ok
    assert "since the snapshot public.runs: copy 10, live 12" in lines
    assert lines[-1].startswith("2 tables: 1 equal, 1 changed since the snapshot, 0 missing; rows copy 13, live 15")


@pytest.mark.parametrize(
    "copy",
    [
        _census({"public.a": 3}),  # a table missing
        _census({"public.a": 3, "public.b": 1}).model_copy(update={"forced": 1}),  # FORCE lost
        _census({"public.a": 3, "public.b": 1}, head="other"),  # another schema version
        _census({"public.a": 3, "public.b": 1}, flags={"public.a": "rls"}),  # a table's flags differ
        _census({"public.a": 3, "public.b": 1}, exposures=["claude_readonly: holds a privilege on page_cache"]),
        _census({"public.a": 0, "public.b": 0}),  # no rows at all
    ],
)
def test_a_shape_that_differs_or_an_empty_copy_fails(copy: Census) -> None:
    live = _census({"public.a": 3, "public.b": 1}, flags={"public.a": "rls+force"})
    lines, ok = snapshot_drill.compare(live, copy)
    assert not ok and any(line.startswith(("MISMATCH", "EXPOSED")) for line in lines)


def test_the_drill_restores_the_newest_ready_snapshot_fences_it_compares_and_deletes_only_it() -> None:
    scw = FakeScaleway()
    urls: list[str] = []
    status, lines = _run(scw, count=lambda url: urls.append(url) or _census({"public.a": 3}))
    assert status == 0
    restore = next(c for c in scw.calls if c[:3] == ("rdb", "snapshot", "restore"))
    assert restore == ("rdb", "snapshot", "restore", "snap-new",
                       "instance-name=traen-db-snapshot-drill-20261129t180000z", "node-type=db-dev-s",
                       "high-availability-mode=disabled")
    acl = next(c for c in scw.calls if c[:3] == ("rdb", "acl", "set"))
    assert acl == ("rdb", "acl", "set", "203.0.113.9/32", "instance-id=copy-1", "descriptions.0=snapshot drill runner")
    # The ACL is set before the copy is counted, and the copy is deleted last.
    verbs = [c[:3] for c in scw.calls]
    assert verbs.index(("rdb", "acl", "set")) < verbs.index(("rdb", "instance", "delete"))
    assert verbs[-1] == ("rdb", "instance", "delete")
    assert scw.deletes() == [("rdb", "instance", "delete", "copy-1")]
    # The live database first, then the copy at its own endpoint, same login and TLS settings.
    assert urls[0] == "postgresql://traen_owner:pw@192.0.2.1:5432/traen?sslmode=require&channel_binding=require"
    assert urls[1] == "postgresql://traen_owner:pw@198.51.100.7:6543/traen?sslmode=require&channel_binding=require"
    assert any("2.2 h ago" in line for line in lines)
    assert "cleanup: traen-db-snapshot-drill-20261129t180000z deleted" in lines
    assert not any("pw" in line or "198.51.100.7" in line for line in lines)


def test_a_copy_without_a_public_endpoint_gets_one() -> None:
    scw = FakeScaleway(endpoint=False)
    status, _ = _run(scw)
    assert status == 0 and ("rdb", "endpoint", "create", "copy-1", "load-balancer=true") in scw.calls


def test_a_leftover_copy_is_removed_first() -> None:
    scw = FakeScaleway(leftover=True)
    status, _ = _run(scw)
    assert status == 0
    assert scw.deletes() == [("rdb", "instance", "delete", "old-copy"), ("rdb", "instance", "delete", "copy-1")]
    first_delete = scw.calls.index(scw.deletes()[0])
    assert first_delete < scw.calls.index(next(c for c in scw.calls if c[:3] == ("rdb", "snapshot", "restore")))


def test_a_failed_copy_census_still_deletes_the_copy() -> None:
    def count(url: str) -> Census:
        if "198.51.100.7" in url:
            raise snapshot_drill.ScwError("the copy refused the connection")
        return _census({"public.a": 3})

    scw = FakeScaleway()
    with pytest.raises(snapshot_drill.ScwError):
        _run(scw, count=count)
    assert scw.deletes() == [("rdb", "instance", "delete", "copy-1")]


def test_a_copy_that_never_becomes_ready_is_deleted_and_never_counted() -> None:
    scw = FakeScaleway(copy_status="error")
    urls: list[str] = []
    with pytest.raises(snapshot_drill.ScwError, match="not ready"):
        _run(scw, count=lambda url: urls.append(url) or _census({"public.a": 3}))
    assert len(urls) == 1 and scw.deletes() == [("rdb", "instance", "delete", "copy-1")]
    assert not any(c[:3] == ("rdb", "acl", "set") for c in scw.calls)


def test_keep_leaves_the_copy() -> None:
    scw = FakeScaleway()
    status, lines = _run(scw, keep=True)
    assert status == 0 and scw.deletes() == [] and any(line.startswith("--keep") for line in lines)


def test_a_mismatch_exits_2_and_still_deletes_the_copy() -> None:
    counts = iter([_census({"public.a": 3}), _census({"public.a": 3}, head="older")])
    scw = FakeScaleway()
    status, lines = _run(scw, count=lambda url: next(counts))
    assert status == 2 and any(line.startswith("MISMATCH shape") for line in lines)
    assert scw.deletes() == [("rdb", "instance", "delete", "copy-1")]


@pytest.mark.parametrize(
    "instance",
    [
        {"id": "inst-1", "name": "traen-db-snapshot-drill-x"},  # the live instance's id
        {"id": "copy-9", "name": "traen-db"},  # the live instance's name
        {"id": "copy-9", "name": "restored-traen"},  # not a drill copy
    ],
)
def test_the_delete_guard_refuses_anything_but_a_drill_copy(instance: dict) -> None:
    scw = FakeScaleway()
    with pytest.raises(RuntimeError, match="refusing to delete"):
        snapshot_drill.delete_copy(instance, "inst-1", scw, print)
    assert scw.deletes() == []


def test_a_restore_that_names_its_copy_otherwise_is_not_deleted_by_name() -> None:
    class Renaming(FakeScaleway):
        def __call__(self, *args: str):
            answer = super().__call__(*args)
            if args[:3] in (("rdb", "snapshot", "restore"), ("rdb", "instance", "wait")):
                answer = {**answer, "name": "someone-else"}
            return answer

    scw = Renaming()
    with pytest.raises(snapshot_drill.ScwError, match="not 'traen-db-snapshot-drill-"):
        _run(scw)
    assert scw.deletes() == []


def test_no_ready_snapshot_stops_before_any_restore() -> None:
    class NoSnapshots(FakeScaleway):
        def __call__(self, *args: str):
            if args[:3] == ("rdb", "snapshot", "list"):
                self.calls.append(args)
                return [{"id": "s", "instance_id": "inst-1", "name": "traen-db_autobackup", "status": "creating",
                         "created_at": "2026-11-29T17:45:00Z", "node_type": "db-dev-s"}]
            return super().__call__(*args)

    scw = NoSnapshots()
    with pytest.raises(snapshot_drill.ScwError, match="no ready"):
        _run(scw)
    assert not any(c[:3] == ("rdb", "snapshot", "restore") for c in scw.calls)
