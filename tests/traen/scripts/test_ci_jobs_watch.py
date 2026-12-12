"""scripts/ci/jobs_watch.py: one `job-overdue` issue while a scheduled Scaleway Job has not started on time.

The jobs watch (.github/workflows/jobs-watch.yml) runs it every 2 hours. It holds these promises: a
Job is overdue only once its newest start is older than its own cron's cadence plus its grace, so
Scaleway's usual lateness does not alarm; a run created but never started, a Job gone or a Job
without a cron is overdue too; the first overdue run opens the issue and mentions the owner once,
which is the email; a later overdue run only rewrites the issue's last line, never comments; the
first run that finds every Job on time closes it; and a Jobs API or issue that cannot be read turns
the run red without writing anything. The API is a fake Fetch and `gh` a fake recorder, so nothing
reaches Scaleway, GitHub or the network. Every time and id here is invented.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import re
import urllib.error
from pathlib import Path

import pytest
import yaml

from scripts.ci import jobs_watch as watch

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "jobs-watch.yml"
NOW = dt.datetime(2027, 3, 10, 12, 0, tzinfo=dt.timezone.utc)
RUN_URL = "https://github.com/o/r/actions/runs/42"
KEY = "fake-scw-secret-key-0000"
SYNC_ID, EVENING_ID, MIGRATE_ID = "def-sync", "def-evening", "def-migrate"


def _iso(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _definition(ident: str, name: str, schedule: str | None, timezone: str = "UTC",
                created: dt.datetime = NOW - dt.timedelta(days=90)) -> dict:
    cron = {"schedule": schedule, "timezone": timezone} if schedule else None
    return {"id": ident, "name": name, "cron_schedule": cron, "created_at": _iso(created)}


def _run(created_ago: dt.timedelta, start_after: dt.timedelta | None = dt.timedelta(minutes=1),
         state: str = "succeeded") -> dict:
    created = NOW - created_ago
    started = created + start_after if start_after is not None else None
    return {"state": state, "created_at": _iso(created), "started_at": _iso(started) if started else None,
            "terminated_at": None}


DEFINITIONS = [
    _definition(MIGRATE_ID, "migrate", None),
    _definition(SYNC_ID, "mirror-sync", "20 */8 * * *"),
    _definition(EVENING_ID, "evening-push", "0 20 * * *", "Europe/Copenhagen"),
]


class FakeApi:
    """The two Jobs API listings, newest run first, as Scaleway orders them; records every call."""

    def __init__(self, runs: dict[str, list[dict]], definitions: list[dict] | None = None):
        self.definitions = DEFINITIONS if definitions is None else definitions
        self.runs = runs
        self.calls: list[tuple[str, dict[str, str]]] = []

    def __call__(self, path: str, query: dict[str, str]) -> dict:
        self.calls.append((path, dict(query)))
        if path == "job-definitions":
            return {"job_definitions": self.definitions, "total_count": len(self.definitions)}
        assert path == "job-runs" and query["order_by"] == "created_at_desc"
        runs = self.runs.get(query["job_definition_id"], [])[: int(query["page_size"])]
        return {"job_runs": runs, "total_count": len(runs)}


def _api(sync: list[dict] | None = None, evening: list[dict] | None = None, **kwargs) -> FakeApi:
    """By default both Jobs on time: the sync started 3 h ago, the evening push 16 h ago."""
    return FakeApi({
        SYNC_ID: [_run(dt.timedelta(hours=3))] if sync is None else sync,
        EVENING_ID: [_run(dt.timedelta(hours=16))] if evening is None else evening,
    }, **kwargs)


class FakeGh:
    """`gh`: answers `issue list` with the open issue (or fails, as an outage would) and `issue view`
    with its body; records every call and any body piped to `--body-file -`."""

    def __init__(self, open_issue: int | None = None, body: str = "", list_fails: bool = False):
        self.open_issue, self.body, self.list_fails = open_issue, body, list_fails
        self.calls: list[dict] = []

    def __call__(self, args: list[str], stdin: str | None = None) -> str:
        self.calls.append({"args": list(args), "stdin": stdin})
        if args[:2] == ["issue", "list"]:
            if self.list_fails:
                raise watch.WatchError("`gh issue list` failed (exit 1): HTTP 502: Bad Gateway")
            return json.dumps([{"number": self.open_issue}] if self.open_issue else [])
        if args[:2] == ["issue", "view"]:
            return json.dumps({"body": self.body})
        return ""

    def verbs(self) -> list[list[str]]:
        return [call["args"][:2] for call in self.calls]


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("SCW_SECRET_KEY", KEY)
    monkeypatch.setenv("SCW_DEFAULT_PROJECT_ID", "project-0000")
    monkeypatch.setenv("REPO", "o/r")
    monkeypatch.setenv("RUN_URL", RUN_URL)
    monkeypatch.setenv("NOTIFY", "someone")
    return monkeypatch


def _watch(api: FakeApi, gh: FakeGh, *argv: str) -> int:
    return watch.main(list(argv), fetch=api, gh=gh, now=NOW)


def _after(args: list[str], flag: str) -> str:
    return args[args.index(flag) + 1]


def _verdicts(api: FakeApi) -> dict[str, watch.Verdict]:
    return {verdict.name: verdict for verdict in watch.read_verdicts(api, "project-0000", NOW)}


# ── the cadence, read from the Job's own cron ────────────────────────────────


@pytest.mark.parametrize(("schedule", "longest"), [
    ("20 */8 * * *", dt.timedelta(hours=8)),
    ("0 20 * * *", dt.timedelta(hours=24)),
    ("0 6,18 * * *", dt.timedelta(hours=12)),
    ("0 1,2 * * *", dt.timedelta(hours=23)),  # the longest gap, not the shortest
    ("20,40 * * * *", dt.timedelta(minutes=40)),
    ("15 8-20/4 * * *", dt.timedelta(hours=12)),
])
def test_the_cadence_is_the_longest_wait_between_two_fires(schedule, longest):
    assert watch.cadence(schedule) == longest


@pytest.mark.parametrize("schedule", ["0 20 * * 1", "0 20 1 * *", "@daily", "0 25 * * *", "x 20 * * *", "0 */0 * * *",
                                      "0 */-2 * * *", ""])
def test_a_cron_it_cannot_read_is_refused_not_guessed(schedule):
    with pytest.raises(watch.WatchError, match="cannot read the cadence"):
        watch.cadence(schedule)


# ── the decision ─────────────────────────────────────────────────────────────


def test_on_time_jobs_are_not_overdue_and_each_says_when_it_last_started():
    api = _api()
    verdicts = _verdicts(api)

    assert [v.overdue for v in verdicts.values()] == [False, False]
    assert verdicts["mirror-sync"].detail == (
        "mirror-sync last started 2027-03-10 09:01 UTC, 2h 59m ago, within its 8h cadence + 2h grace"
    )
    assert "within its 24h cadence + 3h grace" in verdicts["evening-push"].detail
    # One listing of the Jobs, one of each watched Job's newest runs; nothing for `migrate`.
    assert [path for path, _ in api.calls] == ["job-definitions", "job-runs", "job-runs"]
    assert {query["job_definition_id"] for path, query in api.calls[1:]} == {SYNC_ID, EVENING_ID}
    assert all(query["page_size"] == str(watch.RUNS_READ) for _, query in api.calls[1:])


@pytest.mark.parametrize(("name", "late"), [
    ("mirror-sync", dt.timedelta(hours=9, minutes=59)),  # a fire created 25 min late, queued an hour
    ("evening-push", dt.timedelta(hours=26, minutes=50)),  # the autumn's 25 h gap, and a late start
])
def test_a_job_late_within_its_grace_is_not_overdue(name, late):
    runs = {"mirror-sync": "sync", "evening-push": "evening"}
    verdict = _verdicts(_api(**{runs[name]: [_run(late, dt.timedelta(0))]}))[name]
    assert not verdict.overdue, verdict.detail


@pytest.mark.parametrize(("name", "late", "says"), [
    ("mirror-sync", dt.timedelta(hours=10, minutes=1), "10h 1m ago, past its 8h cadence + 2h grace"),
    ("evening-push", dt.timedelta(hours=27, minutes=1), "27h 1m ago, past its 24h cadence + 3h grace"),
])
def test_a_job_past_its_cadence_and_grace_is_overdue(name, late, says):
    runs = {"mirror-sync": "sync", "evening-push": "evening"}
    verdicts = _verdicts(_api(**{runs[name]: [_run(late, dt.timedelta(0))]}))
    assert verdicts[name].overdue and verdicts[name].detail.endswith(says)
    assert [v.name for v in verdicts.values() if v.overdue] == [name]


def test_a_run_created_but_never_started_counts_for_nothing():
    """A queue that never drains: Scaleway keeps creating runs, none starts, Cockpit sees no failure."""
    sync = [_run(dt.timedelta(minutes=30), None, "queued"), _run(dt.timedelta(hours=8, minutes=30), None, "queued"),
            _run(dt.timedelta(hours=16, minutes=30))]
    verdict = _verdicts(_api(sync=sync))["mirror-sync"]

    assert verdict.overdue
    assert verdict.detail.startswith("mirror-sync last started 2027-03-09 19:31 UTC, 16h 29m ago, past its")
    assert verdict.detail.endswith("(its newest run, created 2027-03-10 11:30 UTC, is queued)")


def test_the_newest_start_counts_whichever_run_was_created_first():
    sync = [_run(dt.timedelta(hours=1), None, "queued"), _run(dt.timedelta(hours=11), dt.timedelta(hours=9))]
    verdict = _verdicts(_api(sync=sync))["mirror-sync"]
    assert not verdict.overdue and "2h ago" in verdict.detail


def test_none_of_the_newest_runs_started_counts_from_the_job_s_creation():
    queued = [_run(dt.timedelta(hours=h), None, "queued") for h in (1, 9, 17)]
    verdict = _verdicts(_api(sync=queued))["mirror-sync"]
    assert verdict.overdue
    assert verdict.detail.startswith(
        "mirror-sync: none of its 3 newest runs started; the Job was created 2026-12-10 12:00 UTC, 90d ago, past"
    )


def test_a_new_job_is_not_overdue_before_its_first_fire_is_due():
    fresh = [DEFINITIONS[0], _definition(SYNC_ID, "mirror-sync", "20 */8 * * *", created=NOW - dt.timedelta(hours=3)),
             DEFINITIONS[2]]
    verdict = _verdicts(_api(sync=[], definitions=fresh))["mirror-sync"]
    assert not verdict.overdue
    assert verdict.detail.startswith("mirror-sync has no run; the Job was created 2027-03-10 09:00 UTC, 3h ago")


def test_a_job_gone_from_the_project_is_overdue():
    verdicts = _verdicts(_api(definitions=[DEFINITIONS[0], DEFINITIONS[2]]))
    gone = "mirror-sync: no Job of that name in the project, so it never runs"
    assert verdicts["mirror-sync"] == ("mirror-sync", True, gone)
    assert not verdicts["evening-push"].overdue


def test_a_job_that_lost_its_cron_is_overdue_and_its_runs_are_not_read():
    api = _api(definitions=[DEFINITIONS[0], _definition(SYNC_ID, "mirror-sync", None), DEFINITIONS[2]])
    verdicts = _verdicts(api)
    assert verdicts["mirror-sync"] == ("mirror-sync", True, "mirror-sync has no cron schedule, so it never fires")
    assert [query.get("job_definition_id") for _, query in api.calls[1:]] == [EVENING_ID]


def test_two_jobs_of_one_name_are_refused_not_guessed():
    with pytest.raises(watch.WatchError, match="2 Jobs in the project are named mirror-sync"):
        _verdicts(_api(definitions=[*DEFINITIONS, _definition("def-other", "mirror-sync", "20 */8 * * *")]))


@pytest.mark.parametrize("answer", [{}, {"job_definitions": "x"}, {"job_definitions": [1]}, []])
def test_an_answer_of_another_shape_is_refused(answer):
    with pytest.raises(watch.WatchError, match="holds no `job_definitions` list"):
        watch.read_verdicts(lambda path, query: answer, "project-0000", NOW)


# ── the Scaleway API: GETs only, the key never shown ─────────────────────────


class _Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_the_api_is_read_with_gets_carrying_the_key_in_its_header(monkeypatch):
    sent = []

    def urlopen(request, timeout):
        sent.append(request)
        return _Answer(json.dumps({"job_definitions": []}).encode())

    monkeypatch.setattr(watch.urllib.request, "urlopen", urlopen)
    answer = watch.scaleway_fetch(KEY)("job-definitions", {"project_id": "project-0000", "page_size": "100"})

    assert answer == {"job_definitions": []}
    (request,) = sent
    assert request.get_method() == "GET" and request.data is None
    assert request.full_url == f"{watch.API}/job-definitions?project_id=project-0000&page_size=100"
    assert request.get_header("X-auth-token") == KEY and KEY not in request.full_url


@pytest.mark.parametrize(("failure", "says"), [
    (urllib.error.HTTPError("u", 401, "Unauthorized", {}, None), "answered HTTP 401 to GET job-definitions"),
    (urllib.error.URLError("refused"), "did not answer GET job-definitions (URLError)"),
    (TimeoutError("slow"), "did not answer GET job-definitions (TimeoutError)"),
    (None, "answer to GET job-definitions is not JSON"),
])
def test_an_api_that_fails_is_named_without_the_key(monkeypatch, failure, says):
    def urlopen(request, timeout):
        if failure is None:
            return _Answer(b"<html>busy</html>")
        raise failure

    monkeypatch.setattr(watch.urllib.request, "urlopen", urlopen)
    with pytest.raises(watch.WatchError) as raised:
        watch.scaleway_fetch(KEY)("job-definitions", {"project_id": "project-0000"})
    assert says in str(raised.value) and KEY not in str(raised.value)
    assert raised.value.__cause__ is None and raised.value.__suppress_context__


def test_an_api_that_fails_turns_the_run_red_and_writes_nothing(env, capsys):
    def failing(path, query):
        raise watch.WatchError("the Scaleway Jobs API answered HTTP 503 to GET job-runs")

    gh = FakeGh(open_issue=7)
    assert _watch(failing, gh) == 1
    assert gh.calls == []  # not even the listing: an open issue is neither closed nor rewritten
    out = capsys.readouterr()
    assert "::error::the Scaleway Jobs API answered HTTP 503" in out.err and KEY not in out.out + out.err


# ── the issue ────────────────────────────────────────────────────────────────


def test_on_time_with_no_open_issue_writes_nothing(env, capsys):
    gh = FakeGh()
    assert _watch(_api(), gh) == 0
    assert gh.verbs() == [["issue", "list"]]
    listing = gh.calls[0]["args"]
    assert _after(listing, "--label") == "job-overdue" and _after(listing, "--state") == "open"
    assert "::error::" not in capsys.readouterr().out


def test_overdue_with_no_open_issue_opens_one_that_mentions_the_owner_once(env, capsys):
    gh = FakeGh()
    late = _api(sync=[_run(dt.timedelta(hours=11))])

    assert _watch(late, gh) == 0  # green: the issue says the Job is overdue
    assert gh.verbs() == [["issue", "list"], ["label", "create"], ["issue", "create"]]
    label, create = gh.calls[1]["args"], gh.calls[2]["args"]
    assert label[2] == "job-overdue" and "--force" in label
    assert _after(create, "--label") == "job-overdue" and _after(create, "--title") == watch.TITLE
    body = gh.calls[2]["stdin"]
    assert re.findall(r"@[\w-]+", body) == ["@someone"]
    assert body.startswith("@someone A scheduled Scaleway Job has not started on time: mirror-sync last started ")
    assert "evening-push" not in body
    assert RUN_URL in body and "blob/main/.github/workflows/jobs-watch.yml" in body
    last = body.rstrip("\n").splitlines()[-1]
    assert last.startswith("Last checked 2027-03-10 12:00 UTC: still overdue: mirror-sync last started")
    assert last.endswith(f"{RUN_URL} {watch.MARK}")
    out = capsys.readouterr().out
    assert "::error::mirror-sync last started" in out and "::error::evening-push" not in out


def test_overdue_again_rewrites_the_last_line_and_comments_nothing(env):
    """The second, third, ... overdue run: an edit, which sends no email, and the mention left as it was."""
    first = FakeGh()
    assert _watch(_api(sync=[_run(dt.timedelta(hours=11))]), first) == 0
    issue_body = first.calls[2]["stdin"].rstrip("\n")

    gh = FakeGh(open_issue=7, body=issue_body)
    both_late = _api(sync=[_run(dt.timedelta(hours=13))], evening=[], definitions=DEFINITIONS[:2])
    assert _watch(both_late, gh) == 0

    assert gh.verbs() == [["issue", "list"], ["issue", "view"], ["issue", "edit"]]
    view, edit = gh.calls[1]["args"], gh.calls[2]["args"]
    assert view[2] == "7" and _after(view, "--json") == "body" and edit[2] == "7"
    edited = gh.calls[2]["stdin"]
    old_lines, new_lines = issue_body.splitlines(), edited.rstrip("\n").splitlines()
    assert new_lines[:-1] == old_lines[:-1], "everything but the last line, the mention too, stays as it was"
    assert "12h 59m ago" in new_lines[-1] and "evening-push: no Job of that name" in new_lines[-1]
    assert edited.count(watch.MARK) == 1


def test_on_time_with_an_open_issue_closes_it_with_a_comment(env):
    gh = FakeGh(open_issue=7)
    assert _watch(_api(), gh) == 0
    assert gh.verbs() == [["issue", "list"], ["issue", "close"]]
    close = gh.calls[1]["args"]
    assert close[2] == "7"
    comment = _after(close, "--comment")
    assert comment.startswith("Back on time at 2027-03-10 12:00 UTC: mirror-sync last started ")
    assert "evening-push last started" in comment and comment.endswith(RUN_URL) and "@" not in comment


@pytest.mark.parametrize("late", [False, True])
def test_a_failed_listing_stops_before_any_write(env, capsys, late):
    gh = FakeGh(list_fails=True)
    api = _api(sync=[_run(dt.timedelta(hours=11))]) if late else _api()
    assert _watch(api, gh) == 1
    assert gh.verbs() == [["issue", "list"]]
    assert "could not list the open 'job-overdue' issues" in capsys.readouterr().err


def test_a_failed_write_turns_the_run_red(env, capsys):
    class FailingCreate(FakeGh):
        def __call__(self, args, stdin=None):
            if args[:2] == ["issue", "create"]:
                raise watch.WatchError("`gh issue create` failed (exit 1): HTTP 403")
            return super().__call__(args, stdin)

    assert _watch(_api(sync=[_run(dt.timedelta(hours=11))]), FailingCreate()) == 1
    assert "`gh issue create` failed" in capsys.readouterr().err


def test_without_a_login_to_email_it_asks_nothing(env, capsys):
    env.setenv("NOTIFY", "")
    api, gh = _api(), FakeGh()
    assert _watch(api, gh) == 1
    assert api.calls == [] and gh.calls == []
    assert "NOTIFY must be set" in capsys.readouterr().err


def test_without_a_key_it_asks_nothing(env, capsys):
    env.delenv("SCW_SECRET_KEY")
    api, gh = _api(), FakeGh()
    assert _watch(api, gh) == 1
    assert api.calls == [] and gh.calls == []


def test_the_report_reads_the_jobs_and_touches_no_issue(env, capsys):
    for name in ("REPO", "RUN_URL", "NOTIFY"):
        env.delenv(name)
    gh = FakeGh()
    assert _watch(_api(sync=[_run(dt.timedelta(hours=11))]), gh, "--report") == 0
    assert gh.calls == []
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("mirror-sync last started") and "past its" in out[0]
    assert out[1].startswith("evening-push last started") and "within its" in out[1]


def test_gh_itself_names_a_failure_by_its_command_and_first_line(monkeypatch):
    class Done:
        returncode, stdout, stderr = 1, "", "HTTP 502: Bad Gateway\nmore\n"

    monkeypatch.setattr(watch.subprocess, "run", lambda *a, **k: Done())
    with pytest.raises(watch.WatchError, match=r"`gh issue list` failed \(exit 1\): HTTP 502: Bad Gateway$"):
        watch.run_gh(["issue", "list", "--repo", "o/r"])


# ── the workflow ─────────────────────────────────────────────────────────────


def test_the_workflow_watches_every_2_hours_with_the_production_key_and_may_write_issues_only():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    triggers = workflow[True]  # PyYAML reads the bare `on` key as True
    (schedule,) = triggers["schedule"]
    minute, hour, *rest = schedule["cron"].split()
    assert hour == "*/2" and rest == ["*", "*", "*"] and 0 < int(minute) < 60
    assert "workflow_dispatch" in triggers and set(triggers) == {"schedule", "workflow_dispatch"}
    assert workflow["permissions"] == {"contents": "read", "issues": "write"}
    assert workflow["concurrency"] == {"group": "jobs-watch", "cancel-in-progress": False}
    (job,) = workflow["jobs"].values()
    assert job["environment"] == "production" and "env" not in job  # the key reaches one step only
    (step,) = [s for s in job["steps"] if "run" in s]
    assert step["run"] == "python3 scripts/ci/jobs_watch.py"
    assert set(step["env"]) == {"SCW_SECRET_KEY", "SCW_DEFAULT_PROJECT_ID", "GH_TOKEN", "REPO", "RUN_URL", "NOTIFY"}
    assert step["env"]["SCW_SECRET_KEY"] == "${{ secrets.SCW_SECRET_KEY }}"
    assert step["env"]["NOTIFY"] and not step["env"]["NOTIFY"].startswith("@")
    (checkout,) = [s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/checkout@")]
    assert checkout["with"]["sparse-checkout"] == "scripts/ci"


def test_the_script_needs_nothing_but_the_standard_library():
    """The workflow runs it on the runner's python3, without the project's environment."""
    import ast
    import sys

    tree = ast.parse((ROOT / "scripts" / "ci" / "jobs_watch.py").read_text(encoding="utf-8"))
    nodes = list(ast.walk(tree))
    imported = {alias.name.split(".")[0] for node in nodes if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module.split(".")[0] for node in nodes if isinstance(node, ast.ImportFrom) and node.module}
    assert imported - {"__future__"} <= set(sys.stdlib_module_names)
