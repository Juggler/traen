"""Deploy one image to traen's Scaleway services (milestone m002, TASK-007, ARCH-007, TEST-006).

    python scripts/infra/deploy_scaleway.py --image rg.fr-par.scw.cloud/traen-8bbfed42/app:<sha>
    python scripts/infra/deploy_scaleway.py --image ... --force-failed-migration   # TEST-006

checks.yml's `deploy` job runs this after it has pushed the image, with the
deployer key in the `SCW_*` environment variables. It uses only the standard library, so
the job installs nothing to run it. The steps, in order:

1. **Migrate.** Point the `migrate` Job at the image, start it and wait.
   - Any outcome but `succeeded` stops the deploy there, with nothing rolled.
   - A run that never started (`interrupted` or `internal_error` with no start time, as
     seen in the 2026-10-02 trial) is started once more: the migration is idempotent.
2. **Scheduled Jobs.** Point the scheduled Job definitions (`mirror-sync`, `evening-push`) at the image.
   A run already under way keeps its own image.
3. **Container.** Roll the container to the image, then wait until it is `ready` on that
   image.
4. **Smoke test.** `GET /health` must answer 200 with `status` `ok` and the commit the image's
   tag names: the answer comes from the new container, and that container's pool reaches the
   database (`traen/app/health.py`). A 503, another commit's answer or the SPA's shell is asked
   again, six tries 10 s apart; still wrong after that, the deploy fails. CI passes
   `--smoke-url https://traen.org/health` (ARCH-018); without it, the container's own endpoint.

`--force-failed-migration` gives the migrate run a contextual startup command that exits
1. The deploy must then stop at step 1: the script confirms the container's image is
unchanged and exits 1. A red job is the expected outcome of that dispatch.

A container or Job definition Terraform has not created yet (a project before its first
apply) is reported and skipped; with none of them, the image push is the whole deploy.

Tests: `tests/traen/scripts/test_deploy_scaleway.py`.
"""

from __future__ import annotations

import argparse
import http.client
import json
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.infra.scw_cli import ScwError, json_out  # noqa: E402

NAMESPACE = "traen"
CONTAINER = "traen-app"
MIGRATE = "migrate"
#: The scheduled Jobs the deploy re-images: infra/scaleway/jobs.tf's slot table.
SCHEDULED_JOBS = ("mirror-sync", "evening-push")
FORCED_FAILURE = ("sh", "-c", "echo 'forced migration failure (m002 TEST-006)'; exit 1")
TERMINAL = frozenset({"succeeded", "failed", "canceled", "internal_error", "interrupted"})
NEVER_STARTED = frozenset({"interrupted", "internal_error"})
MIGRATION_LIMIT_S = 65 * 60  # the Job's own timeout is 1 h
ROLL_LIMIT_S = 15 * 60  # the startup probe allows 30 x 10 s; a cold pull adds minutes

Scw = Callable[..., object]


class DeployError(RuntimeError):
    """The deploy stopped. Nothing after the failing step ran."""


def _one(items: list[dict], name: str, what: str) -> dict | None:
    found = [item for item in items if item.get("name") == name]
    if len(found) > 1:
        raise DeployError(f"{len(found)} {what}s named {name}; expected one")
    return found[0] if found else None


def job_definition(scw: Scw, name: str) -> dict | None:
    # `jobs definition list` has no name filter (scw 2.62 refuses `name=`), unlike the
    # container lists: list the project's definitions and pick by name here.
    return _one(scw("jobs", "definition", "list"), name, "Job definition")


def container(scw: Scw) -> dict | None:
    namespace = _one(scw("container", "namespace", "list", f"name={NAMESPACE}"), NAMESPACE, "container namespace")
    if namespace is None:
        return None
    return _one(scw("container", "container", "list", f"namespace-id={namespace['id']}", f"name={CONTAINER}"),
                CONTAINER, "container")


def wait(fetch: Callable[[], dict], done: Callable[[dict], bool], limit_s: float, what: str, *,
         every: float, sleep: Callable[[float], None], clock: Callable[[], float]) -> dict:
    deadline = clock() + limit_s
    while True:
        state = fetch()
        if done(state):
            return state
        if clock() >= deadline:
            last = state.get("state") or state.get("status")
            raise DeployError(f"{what} did not finish within {limit_s / 60:.0f} min (last: {last})")
        sleep(every)


def migrate(scw: Scw, definition: dict, image: str, *, forced: bool, out, sleep, clock) -> None:
    scw("jobs", "definition", "update", definition["id"], f"image-uri={image}")
    for attempt in (1, 2):
        args = ["jobs", "definition", "start", definition["id"]]
        if forced:
            args += [f"startup-command.{i}={part}" for i, part in enumerate(FORCED_FAILURE)]
        started = scw(*args)
        run = (started.get("job_runs") or [started])[0] if isinstance(started, dict) else started[0]
        out(f"migrate: run {run['id']} started{' (forced to fail)' if forced else ''}")
        final = wait(lambda: scw("jobs", "run", "get", run["id"]), lambda r: r.get("state") in TERMINAL,
                     MIGRATION_LIMIT_S, "the migrate run", every=15, sleep=sleep, clock=clock)
        state, reason = final.get("state"), final.get("error_message") or final.get("reason") or ""
        out(f"migrate: run {run['id']} {state}{f' ({reason})' if reason else ''}")
        if state == "succeeded":
            return
        if state in NEVER_STARTED and not final.get("started_at") and attempt == 1:
            out("migrate: the run never started (a platform error); starting it once more")
            continue
        raise DeployError(f"the migration ended {state}; nothing was rolled")


def roll_container(scw: Scw, app: dict, image: str, *, out, sleep, clock) -> dict:
    scw("container", "container", "update", app["id"], f"image={image}")
    ready = wait(
        lambda: scw("container", "container", "get", app["id"]),
        lambda c: c.get("status") == "error" or (c.get("status") == "ready" and c.get("image") == image),
        ROLL_LIMIT_S, "the container roll", every=10, sleep=sleep, clock=clock,
    )
    if ready.get("status") == "error":
        raise DeployError(f"the container failed to roll: {ready.get('error_message') or 'no message'}")
    out(f"container: ready on {image}")
    return ready


def image_commit(image: str) -> str | None:
    """The commit an image's tag names (checks.yml tags each image with its commit, the one its
    `BUILD_COMMIT` carries), or None when the tag is not a commit."""
    name = image.rsplit("/", 1)[-1]
    tag = name.rsplit(":", 1)[-1] if ":" in name else ""
    return tag if re.fullmatch(r"[0-9a-f]{7,40}", tag) else None


def smoke(url: str, *, commit: str | None = None, attempts: int = 6, sleep=time.sleep) -> None:
    """GET /health answers 200 with `status` `ok` and, when `commit` is given, that build's commit."""
    last = ""
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}),
                                        timeout=30) as response:
                body = json.loads(response.read().decode("utf-8"))
                healthy = response.status == 200 and isinstance(body, dict) and body.get("status") == "ok"
                if healthy and (commit is None or body.get("commit") == commit):
                    return
                # Another commit: the old container, still answering for a moment after the roll.
                last = (f"200 from commit {body.get('commit')!r}, not {commit!r}" if healthy
                        else f"{response.status} without status ok")
        # OSError covers URLError and timeouts, and also a connection the edge resets or drops
        # while the container warms up, which `getresponse()` raises bare; HTTPException covers a
        # body cut short. Each is a reason to ask again, not to fail a deploy that has rolled.
        except (OSError, http.client.HTTPException, ValueError) as exc:
            last = type(exc).__name__ if not isinstance(exc, urllib.error.HTTPError) else f"HTTP {exc.code}"
        if attempt < attempts - 1:
            sleep(10)
    raise DeployError(f"smoke test GET {url} failed: {last}")


def deploy(image: str, *, forced: bool = False, smoke_url: str | None = None, scw: Scw = json_out,
           out: Callable[[str], None] = print, sleep: Callable[[float], None] = time.sleep,
           clock: Callable[[], float] = time.monotonic, probe: Callable[[str], None] | None = None) -> int:
    probe = probe or (lambda url: smoke(url, commit=image_commit(image), sleep=sleep))
    migrate_job = job_definition(scw, MIGRATE)
    app = container(scw)
    if migrate_job is None:
        if forced:
            raise DeployError("there is no migrate Job to force a failure in yet")
        out("migrate: no Job definition yet (Terraform has not created it); skipped")
    else:
        try:
            migrate(scw, migrate_job, image, forced=forced, out=out, sleep=sleep, clock=clock)
        except DeployError:
            if forced and app is not None:
                after = container(scw)
                same = after is not None and after.get("image") == app.get("image")
                out(f"container: image {'unchanged' if same else 'CHANGED'} after the forced failure")
                if not same:
                    raise DeployError("the container changed although the migration failed") from None
            raise
        if forced:
            raise DeployError("the forced migration failure did not fail; stopping before any roll")
    for name in SCHEDULED_JOBS:
        definition = job_definition(scw, name)
        if definition is None:
            out(f"{name}: no Job definition yet; skipped")
            continue
        scw("jobs", "definition", "update", definition["id"], f"image-uri={image}")
        out(f"{name}: on {image}")
    if app is None:
        out("container: not created yet (Terraform has not created it); skipped")
        return 0
    ready = roll_container(scw, app, image, out=out, sleep=sleep, clock=clock)
    url = smoke_url or ready["public_endpoint"].rstrip("/") + "/health"
    probe(url)
    out(f"smoke: GET {url} answered 200")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Deploy one image to traen's Scaleway container and Jobs.")
    ap.add_argument("--image", required=True, help="rg.fr-par.scw.cloud/<namespace>/app:<sha>")
    ap.add_argument("--force-failed-migration", action="store_true",
                    help="TEST-006: a migration forced to fail must stop the deploy")
    ap.add_argument("--smoke-url", help="the /health URL to smoke-test (default: the container's own endpoint)")
    args = ap.parse_args(argv)
    try:
        return deploy(args.image, forced=args.force_failed_migration, smoke_url=args.smoke_url or None)
    except (DeployError, ScwError) as exc:
        print(f"deploy_scaleway: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
