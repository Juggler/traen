"""The Scaleway deploy rolls nothing unless the migration succeeded (m002 TASK-007, TEST-006).

`scripts/infra/deploy_scaleway.py` is the app's deploy step. These hold it to ARCH-007's
order and TEST-006's fail-closed rule:
- migrate first; any outcome but `succeeded` stops the deploy before a Job or the
  container moves;
- a run that never started is tried once more;
- the forced failure leaves the container's image unchanged and makes the job red;
- a container that errors, or a smoke test that fails, fails the deploy;
- before Terraform has created the services, the deploy skips them.

Scaleway is a small in-memory model. The smoke check runs against a real local HTTP server.
"""

from __future__ import annotations

import http.server
import json
import threading

import pytest

from scripts.infra import deploy_scaleway as deployer

IMAGE = "rg.fr-par.scw.cloud/traen-8bbfed42/app:abc1234"
OLD = "rg.fr-par.scw.cloud/traen-8bbfed42/app:0ld0000"


class FakeScaleway:
    def __init__(self, *, runs: list[dict] | None = None, created: bool = True, roll_status: str = "ready") -> None:
        self.calls: list[tuple[str, ...]] = []
        self.runs = list(runs or [{"state": "succeeded", "started_at": "t"}])
        self.created = created
        self.roll_status = roll_status
        self.definitions = {name: {"id": f"jd-{name}", "name": name, "image_uri": OLD}
                            for name in ("migrate", *deployer.SCHEDULED_JOBS)} if created else {}
        self.app = {"id": "c-app", "name": "traen-app", "status": "ready", "image": OLD,
                    "public_endpoint": "https://traenxyz-app.functions.fnc.fr-par.scw.cloud"}
        self.started: list[tuple[str, ...]] = []

    def __call__(self, *args: str):
        self.calls.append(args)
        verb = args[:3]
        if verb == ("jobs", "definition", "list"):
            # scw 2.62 has no name filter here: it answers `unknown argument 'name'`, exit 1.
            if len(args) > 3:
                raise deployer.ScwError("scw jobs definition list failed (exit 1)")
            unrelated = {"id": "jd-other", "name": "someone-elses-job", "image_uri": OLD}
            return [*self.definitions.values(), unrelated]
        if verb == ("jobs", "definition", "update"):
            target = next(d for d in self.definitions.values() if d["id"] == args[3])
            target["image_uri"] = args[4].removeprefix("image-uri=")
            return target
        if verb == ("jobs", "definition", "start"):
            self.started.append(args)
            return {"job_runs": [{"id": f"run-{len(self.started)}", "state": "queued"}]}
        if verb == ("jobs", "run", "get"):
            return {"id": args[3], **self.runs[int(args[3].removeprefix("run-")) - 1]}
        if verb == ("container", "namespace", "list"):
            return [{"id": "ns-1", "name": "traen"}]
        if verb == ("container", "container", "list"):
            return [dict(self.app)] if self.created else []
        if verb == ("container", "container", "update"):
            self.app["image"] = args[4].removeprefix("image=")
            self.app["status"] = "updating"
            return dict(self.app)
        if verb == ("container", "container", "get"):
            if self.app["status"] == "updating":
                self.app["status"] = self.roll_status
                if self.roll_status == "error":
                    self.app["error_message"] = "image pull failed"
            return dict(self.app)
        raise AssertionError(args)

    def index(self, verb: tuple[str, ...]) -> int:
        return next(i for i, c in enumerate(self.calls) if c[:len(verb)] == verb)


def _deploy(scw: FakeScaleway, *, forced: bool = False, probe=None):
    lines: list[str] = []
    probed: list[str] = []
    clock = [0.0]

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    status = deployer.deploy(IMAGE, forced=forced, scw=scw, out=lines.append, sleep=sleep,
                             clock=lambda: clock[0], probe=probe or probed.append)
    return status, lines, probed


def test_a_green_deploy_migrates_first_then_rolls_and_smoke_tests() -> None:
    scw = FakeScaleway()
    status, lines, probed = _deploy(scw)
    assert status == 0
    assert all(d["image_uri"] == IMAGE for d in scw.definitions.values())
    assert scw.app["image"] == IMAGE
    first_roll = scw.index(("container", "container", "update"))
    assert scw.index(("jobs", "definition", "start")) < first_roll
    assert max(i for i, c in enumerate(scw.calls) if c[:3] == ("jobs", "run", "get")) < first_roll
    assert probed == ["https://traenxyz-app.functions.fnc.fr-par.scw.cloud/me"]
    assert f"container: ready on {IMAGE}" in lines


@pytest.mark.parametrize("outcome", ["failed", "canceled", "internal_error"])
def test_a_failed_migration_rolls_nothing(outcome: str) -> None:
    scw = FakeScaleway(runs=[{"state": outcome, "started_at": "t", "error_message": "alembic failed"}])
    with pytest.raises(deployer.DeployError, match="nothing was rolled"):
        _deploy(scw)
    assert scw.app["image"] == OLD
    assert all(d["image_uri"] == OLD for name, d in scw.definitions.items() if name != "migrate")
    assert not any(c[:3] == ("container", "container", "update") for c in scw.calls)


def test_a_run_that_never_started_is_started_once_more() -> None:
    scw = FakeScaleway(runs=[{"state": "interrupted", "reason": "technical_error"}, {"state": "succeeded",
                                                                                   "started_at": "t"}])
    status, lines, _ = _deploy(scw)
    assert status == 0 and len(scw.started) == 2
    assert any("never started" in line for line in lines)


def test_a_run_interrupted_after_it_started_is_not_retried() -> None:
    scw = FakeScaleway(runs=[{"state": "interrupted", "started_at": "t"}, {"state": "succeeded", "started_at": "t"}])
    with pytest.raises(deployer.DeployError, match="ended interrupted"):
        _deploy(scw)
    assert len(scw.started) == 1


def test_the_forced_failure_stops_before_the_roll_and_leaves_the_container_alone() -> None:
    scw = FakeScaleway(runs=[{"state": "failed", "started_at": "t"}])
    with pytest.raises(deployer.DeployError, match="nothing was rolled"):
        _deploy(scw, forced=True)
    start = scw.started[0]
    assert ("startup-command.0=sh", "startup-command.1=-c") == start[4:6]
    assert start[6].startswith("startup-command.2=") and "exit 1" in start[6]
    assert scw.app["image"] == OLD and not any(c[:3] == ("container", "container", "update") for c in scw.calls)


def test_a_forced_failure_that_succeeds_still_rolls_nothing() -> None:
    scw = FakeScaleway(runs=[{"state": "succeeded", "started_at": "t"}])
    with pytest.raises(deployer.DeployError, match="did not fail"):
        _deploy(scw, forced=True)
    assert scw.app["image"] == OLD


def test_a_container_that_errors_fails_the_deploy() -> None:
    with pytest.raises(deployer.DeployError, match="image pull failed"):
        _deploy(FakeScaleway(roll_status="error"))


def test_a_container_that_never_gets_ready_times_out() -> None:
    with pytest.raises(deployer.DeployError, match="did not finish"):
        _deploy(FakeScaleway(roll_status="updating"))


def test_before_terraform_creates_the_services_the_push_is_the_deploy() -> None:
    scw = FakeScaleway(created=False)
    status, lines, probed = _deploy(scw)
    assert status == 0 and probed == []
    assert any("no Job definition yet" in line for line in lines) and any("not created yet" in line for line in lines)


class _Me(http.server.BaseHTTPRequestHandler):
    status = 200
    body = {"email": None}

    def do_GET(self):  # noqa: N802 - the stdlib's name
        payload = json.dumps(self.body).encode()
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


@pytest.fixture
def me_server():
    def serve(status: int, body: dict):
        handler = type("Me", (_Me,), {"status": status, "body": body})
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}/me"

    servers: list[http.server.ThreadingHTTPServer] = []
    yield serve
    for server in servers:
        server.shutdown()
        server.server_close()


def test_the_smoke_test_passes_on_200_with_an_email_key(me_server) -> None:
    deployer.smoke(me_server(200, {"email": None}), sleep=lambda s: None)


@pytest.mark.parametrize(("status", "body"), [(500, {"detail": "boom"}), (200, {"ok": True})])
def test_the_smoke_test_fails_otherwise(me_server, status: int, body: dict) -> None:
    with pytest.raises(deployer.DeployError, match="smoke test"):
        deployer.smoke(me_server(status, body), attempts=2, sleep=lambda s: None)


@pytest.fixture
def dropping_server():
    """A /me that closes the first `drops` connections without answering, then answers 200."""

    def serve(drops: int):
        state = {"left": drops}

        class Dropping(_Me):
            def handle_one_request(self):
                if state["left"] > 0:
                    state["left"] -= 1
                    self.rfile.readline()
                    self.close_connection = True
                    return
                super().handle_one_request()

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Dropping)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}/me"

    servers: list[http.server.ThreadingHTTPServer] = []
    yield serve
    for server in servers:
        server.shutdown()
        server.server_close()


def test_a_dropped_connection_is_asked_again(dropping_server) -> None:
    """A cold container's edge resets the first request: `getresponse()` raises
    RemoteDisconnected bare (urlopen wraps only errors while sending), which once escaped the
    retries and failed a deploy that had already rolled."""
    waits: list[float] = []
    deployer.smoke(dropping_server(2), sleep=waits.append)
    assert waits == [10, 10]


def test_a_connection_that_keeps_dropping_fails_the_smoke_test(dropping_server) -> None:
    with pytest.raises(deployer.DeployError, match="RemoteDisconnected"):
        deployer.smoke(dropping_server(99), attempts=2, sleep=lambda s: None)
