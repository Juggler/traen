"""Browser-smoke fixtures: one chromium, one live app process, artifacts on failure.

Everything expensive is shared and everything stateful is not. The browser and
the app server are started once for this module; the DATA is reset after every
write, the app server's included (it logs them to `db_write_log`). Rows several
tests only read are seeded once for them (`shared_seed`), and the first write
ends that.

Nothing here may leave an event loop running in the pytest process. That rule
cost 104 unrelated failures to learn (`_no_loop_left_running`), and it is why the
browser context is module-scoped and the app server is a SUBPROCESS.

`playwright` is a `dev` extra and chromium is a downloaded binary. Both absent
is a FAILURE with the command that fixes it, never a skip — the same contract
`web-tests` has with npm and pytest has with a live Postgres, and for the same
reason: a smoke that quietly skips is a smoke that reports green on a broken
dashboard.
"""

from __future__ import annotations

import datetime as dt
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
#: Failure artifacts land in ONE known place rather than a per-run temp dir: the
#: first question after a red smoke is "what did the page look like", and the
#: answer has to be findable without reading the pytest header. Gitignored.
ARTIFACTS = ROOT / ".smoke-artifacts"
DIST = ROOT / "web" / "dist"

SMOKE_EMAIL = "smoke@example.com"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Stash each phase's report on the item so a fixture can see the verdict.

    The standard recipe, and the only way a teardown fixture can know whether the
    test it is tearing down actually failed — which is what decides whether a
    screenshot is evidence or litter.
    """
    outcome = yield
    setattr(item, f"rep_{call.when}", outcome.get_result())


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module", autouse=True)
def _no_loop_left_running():
    """After this module, `asyncio.run` must still work. This is not paranoia.

    Playwright's SYNC api drives its async core through a greenlet, and for as
    long as `sync_playwright()` is open it keeps an event loop RUNNING on the
    main thread. Anything that then calls `anyio.run(...)` — half the tool
    tests — dies with `RuntimeError: Cannot run the
    event loop while another loop is running`, in a module with no connection to
    the dashboard.

    That is not hypothetical: the first version of `chromium` below was
    SESSION-scoped, so the loop stayed up for the rest of the run and **104
    unrelated tests failed on Linux CI** (run 34051227842). Measured afterwards,
    outside pytest: `anyio.run` fails while a `sync_playwright()` is open and
    works again the moment `.stop()` returns. So the fix is the scope, and this
    is the tripwire that keeps it — autouse and module-scoped, so it is set up
    before `chromium` and torn down after it. Widen `chromium` back to `session`
    and this assertion fails HERE, naming the cause, instead of reappearing as a
    hundred red tests somewhere else twenty minutes later.
    """
    yield
    import asyncio

    async def _noop() -> None:
        return None

    try:
        asyncio.run(_noop())
    except RuntimeError as exc:  # pragma: no cover - the failure this exists to name
        pytest.fail(
            "the browser smoke left an event loop running on the main thread, which breaks every "
            f"later test that calls anyio.run/asyncio.run ({exc}). `sync_playwright()` must be "
            "closed before this module ends — keep the `chromium` fixture module-scoped."
        )


@pytest.fixture(scope="module")
def chromium():
    """One browser for the module — launching is the expensive part.

    MODULE, never session: see `_no_loop_left_running` for the 104 unrelated
    failures a session-scoped `sync_playwright()` caused, and why the scope IS
    the fix.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - environment, not logic
        pytest.fail(
            "the dashboard browser smoke needs playwright: "
            f'`uv pip install -e ".[dev]"` then `python -m playwright install chromium` ({exc})'
        )
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as exc:  # pragma: no cover - environment, not logic
            pytest.fail(
                "playwright is installed but its chromium build is not: run "
                f"`python -m playwright install chromium` ({exc})"
            )
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture(scope="module")
def dashboard_url(db_write_log):
    """`traen serve`'s real app in its OWN PROCESS, serving the BUILT SPA.

    Two deliberate choices, one of them paid for:

    **A subprocess, never a thread.** A thread works, and it is still the wrong
    shape: this suite has already paid once for an event loop outliving the
    module that started it (`_no_loop_left_running` above), and a server on a
    thread is a second loop in the same process with the same failure surface.
    `_serve.py` carries the rest of the reasoning; the stub for the Google token
    exchange lives there because that is the process serving `/auth/callback`.

    **The built `web/dist`, not the Vite dev server.** The bundle the browser
    loads is the one the image ships (`Dockerfile` stage 1), so a build-time
    breakage is in scope rather than papered over by a dev-mode transform.

    Everything downstream of the one stub is real: the closed-circle provisioning
    refusal, the signed session cookie, `/me`, and every cookie-gated `/api` read.
    """
    if not (DIST / "index.html").is_file():
        pytest.fail(
            f"{DIST.relative_to(ROOT).as_posix()} is not built, so there is no dashboard to smoke — "
            "run `npm --prefix web run build` (CLAUDE.md already requires it whenever web/src changes)."
        )

    port = _free_port()
    env = dict(os.environ)
    env["SMOKE_EMAIL"] = SMOKE_EMAIL
    env["SMOKE_PORT"] = str(port)
    env["SMOKE_WRITE_LOG"] = str(db_write_log)
    # Fail-closed, as `traen serve` runs it: a request path that forgot use_athlete() errors here too.
    env["TRAEN_REQUIRE_EXPLICIT_ATHLETE"] = "1"
    # `web_dist` defaults to the RELATIVE Path("web/dist"), so the child would
    # serve the SPA only if it happened to start from the repo root. Pin it: a
    # server that silently served no SPA would fail on a selector and read as a
    # broken dashboard.
    env["WEB_DIST"] = str(DIST)
    env["PYTHONIOENCODING"] = "utf-8"

    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    log_path = ARTIFACTS / "server.log"
    base = f"http://127.0.0.1:{port}"
    with log_path.open("w", encoding="utf-8") as log:
        # `-m` from the repo root so `tests.traen.e2e._serve` imports; the child
        # inherits the forced test-DB env that `tests/traen/conftest.py` set.
        process = subprocess.Popen(
            [sys.executable, "-m", "tests.traen.e2e._serve"],
            cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        try:
            _await_server(process, base, log_path)
            yield base
        finally:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:  # pragma: no cover - the child ignored SIGTERM
                process.kill()
                process.wait(timeout=15)


def _await_server(process: subprocess.Popen, base: str, log_path: Path) -> None:
    """Block until the app answers, or fail with the child's own log.

    `/me` rather than `/`: it is the cheapest route that proves the app — not just
    a socket — is up, and it needs no session.
    """
    import urllib.error
    import urllib.request

    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            pytest.fail(
                f"the app server exited with {process.returncode} before it served anything:\n"
                + log_path.read_text(encoding="utf-8", errors="replace")[-4000:]
            )
        try:
            with urllib.request.urlopen(f"{base}/me", timeout=2):  # noqa: S310 - loopback, our own server
                return
        except (urllib.error.URLError, OSError, TimeoutError):
            time.sleep(0.1)
    process.terminate()
    pytest.fail(
        "the app server did not answer /me within 60 s:\n"
        + log_path.read_text(encoding="utf-8", errors="replace")[-4000:]
    )


@pytest.fixture
def page_factory(request, chromium):
    """Fresh browser contexts, each recording console + failed requests.

    Returns a callable so one test can open both a signed-in and a signed-out
    context. On failure every context dumps a full-page screenshot, its console
    log and its failed requests under `.smoke-artifacts/<test name>/` — a red
    browser test with no picture is a red browser test nobody can act on.
    """
    contexts = []
    logs: dict[str, list[str]] = {}

    def _open(**context_kwargs):
        context = chromium.new_context(**context_kwargs)
        page = context.new_page()
        name = f"{len(contexts)}"
        entries = logs.setdefault(name, [])
        page.on("console", lambda m: entries.append(f"console.{m.type}: {m.text}"))
        page.on("pageerror", lambda e: entries.append(f"pageerror: {e}"))
        page.on("requestfailed", lambda r: entries.append(f"requestfailed: {r.method} {r.url}"))
        page.on(
            "response",
            lambda r: entries.append(f"http {r.status}: {r.request.method} {r.url}") if r.status >= 400 else None,
        )
        contexts.append((name, context, page))
        return page

    yield _open

    failed = getattr(request.node, "rep_call", None) is None or request.node.rep_call.failed
    if failed:
        out = ARTIFACTS / request.node.name
        out.mkdir(parents=True, exist_ok=True)
        for name, _context, page in contexts:
            try:
                page.screenshot(path=str(out / f"{name}.png"), full_page=True)
                (out / f"{name}.html").write_text(page.content(), encoding="utf-8")
            except Exception as exc:  # pragma: no cover - best effort
                (out / f"{name}.capture-error.txt").write_text(str(exc), encoding="utf-8")
            (out / f"{name}.log.txt").write_text("\n".join(logs.get(name, [])), encoding="utf-8")
        print(f"\nbrowser-smoke artifacts: {out}")
    for _name, context, _page in contexts:
        context.close()


def week_yaml_for(day: dt.date, *, title: str, session_id: str) -> str:
    """One planned session, on `day`, in that day's own ISO week.

    Written against the date the DASHBOARD will resolve rather than a literal,
    because the assertion is "today's session is on the Today screen" — a frozen
    date would stop meaning that the moment the week turned, and this repo has
    already paid for hardcoded fixture dates twice (`dated-fixture-clocks`).
    """
    from traen.plan.dates import iso_week_of

    weekday = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[day.weekday()]
    # Shaped after the authoring contract's worked example of a repeat:
    # `repeat: {count: N}` (not a bare
    # `count:`), and per-sport `activity` vocabulary (`ride`/`easy_spin`, never
    # the sport name). The session models are extra="forbid", so the seed either
    # matches the Structured Authoring Contract or `put_sessions` rejects it — and
    # there is deliberately no `key:` field: the dashboard DERIVES `key`
    # (`schemas.plan_vocabulary.is_key_session`: a session its block names through
    # `general_info.key_session`, or a hard one). This seed carries no link, so its
    # difficulty 7 is what makes the hero render its KEY SESSION marker.
    return (
        f'iso_week: "{iso_week_of(day)}"\n'
        "sessions:\n"
        f"  - id: {session_id}\n"
        f"    day: {weekday}\n"
        "    sport: bike\n"
        f'    title: "{title}"\n'
        "    purpose: threshold development\n"
        "    prescription:\n"
        "      description: threshold intervals\n"
        "      general_info:\n"
        f'        title: "{title}"\n'
        "        purpose: threshold development\n"
        "        workout_type: threshold\n"
        "        estimated_duration_minutes: 55.0\n"
        "        difficulty: 7\n"
        "      session_structure:\n"
        "        - type: segment\n"
        "          name: Warm-up\n"
        "          intent: warmup\n"
        "          activity: easy_spin\n"
        "          prescription: {mode: time, time_minutes: 15.0}\n"
        "        - type: repeat\n"
        "          name: Main intervals\n"
        "          intent: work\n"
        "          repeat: {count: 3}\n"
        "          children:\n"
        "            - type: segment\n"
        "              name: Work\n"
        "              intent: work\n"
        "              activity: ride\n"
        "              prescription: {mode: time, time_minutes: 8.0}\n"
        "            - type: segment\n"
        "              name: Recovery\n"
        "              intent: recovery\n"
        "              activity: easy_spin\n"
        "              prescription: {mode: time, time_minutes: 4.0}\n"
        "        - type: segment\n"
        "          name: Cool-down\n"
        "          intent: cooldown\n"
        "          activity: easy_spin\n"
        "          prescription: {mode: time, time_minutes: 4.0}\n"
    )
