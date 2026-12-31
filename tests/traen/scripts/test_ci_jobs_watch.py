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
import http.client
import io
import json
import re
import subprocess
import urllib.error
import urllib.request
import urllib.response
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
    _definition(SYNC_ID, "mirror-sync", "20 * * * *"),
    _definition(EVENING_ID, "evening-push", "0 20 * * *", "Europe/Copenhagen"),
]


class FakeApi:
    """The two Jobs API listings, newest run first, as Scaleway orders them, each run naming the Job
    asked for unless it names another; records every call."""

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
        runs = [{"job_definition_id": query["job_definition_id"], **run} for run in runs]
        return {"job_runs": runs, "total_count": len(runs)}


def _api(sync: list[dict] | None = None, evening: list[dict] | None = None, **kwargs) -> FakeApi:
    """By default both Jobs on time: the sync started 1 h ago, the evening push 16 h ago."""
    return FakeApi({
        SYNC_ID: [_run(dt.timedelta(hours=1))] if sync is None else sync,
        EVENING_ID: [_run(dt.timedelta(hours=16))] if evening is None else evening,
    }, **kwargs)


class FakeGh:
    """`gh`: answers `issue list` with the open issues (or fails, as an outage would) and `issue view`
    with a body (or ``view``, its raw answer); records every call and any body piped to `--body-file -`."""

    def __init__(self, open_issues: tuple[int, ...] = (), body: str = "", list_fails: bool = False,
                 view: str | None = None):
        self.open_issues, self.body, self.list_fails, self.view = open_issues, body, list_fails, view
        self.calls: list[dict] = []

    def __call__(self, args: list[str], stdin: str | None = None) -> str:
        self.calls.append({"args": list(args), "stdin": stdin})
        if args[:2] == ["issue", "list"]:
            if self.list_fails:
                raise watch.WatchError("`gh issue list` failed (exit 1): HTTP 502: Bad Gateway")
            return json.dumps([{"number": number} for number in self.open_issues])
        if args[:2] == ["issue", "view"]:
            return json.dumps({"body": self.body}) if self.view is None else self.view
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
    ("20 * * * *", dt.timedelta(hours=1)),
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
        "mirror-sync last started 2027-03-10 11:01 UTC, 59m ago, within its 1h cadence + 1h 45m grace"
    )
    assert "within its 24h cadence + 3h grace" in verdicts["evening-push"].detail
    # One listing of the Jobs, one of each watched Job's newest runs; nothing for `migrate`.
    assert [path for path, _ in api.calls] == ["job-definitions", "job-runs", "job-runs"]
    assert {query["job_definition_id"] for path, query in api.calls[1:]} == {SYNC_ID, EVENING_ID}
    assert all(query["page_size"] == str(watch.RUNS_READ) for _, query in api.calls[1:])


@pytest.mark.parametrize(("name", "late"), [
    ("mirror-sync", dt.timedelta(hours=2, minutes=44)),  # the next fire created 25 min late, queued 79 min
    ("evening-push", dt.timedelta(hours=26, minutes=50)),  # the autumn's 25 h gap, and a late start
])
def test_a_job_late_within_its_grace_is_not_overdue(name, late):
    runs = {"mirror-sync": "sync", "evening-push": "evening"}
    verdict = _verdicts(_api(**{runs[name]: [_run(late, dt.timedelta(0))]}))[name]
    assert not verdict.overdue, verdict.detail


@pytest.mark.parametrize(("name", "late", "says"), [
    ("mirror-sync", dt.timedelta(hours=2, minutes=46), "2h 46m ago, past its 1h cadence + 1h 45m grace"),
    ("evening-push", dt.timedelta(hours=27, minutes=1), "27h 1m ago, past its 24h cadence + 3h grace"),
])
def test_a_job_past_its_cadence_and_grace_is_overdue(name, late, says):
    runs = {"mirror-sync": "sync", "evening-push": "evening"}
    verdicts = _verdicts(_api(**{runs[name]: [_run(late, dt.timedelta(0))]}))
    assert verdicts[name].overdue and verdicts[name].detail.endswith(says)
    assert [v.name for v in verdicts.values() if v.overdue] == [name]


@pytest.mark.parametrize("state", ["queued", "initialized", "validated"])
def test_a_run_created_but_never_started_counts_for_nothing(state):
    """A queue that never drains: Scaleway keeps creating runs, none starts, Cockpit sees no failure. Its
    incident of 2026-12-18 to 12-28 left runs `initialized` and `validated`, v1alpha2's words before `queued`."""
    sync = [_run(dt.timedelta(minutes=30), None, state), _run(dt.timedelta(hours=1, minutes=30), None, state),
            _run(dt.timedelta(hours=2, minutes=30), None, state), _run(dt.timedelta(hours=3, minutes=30))]
    verdict = _verdicts(_api(sync=sync))["mirror-sync"]

    assert verdict.overdue
    assert verdict.detail.startswith("mirror-sync last started 2027-03-10 08:31 UTC, 3h 29m ago, past its")
    assert verdict.detail.endswith(f"(its newest run, created 2027-03-10 11:30 UTC, is {state})")


@pytest.mark.parametrize("state", ["Queued", "queued\n::error::spoof", "queued @someone", "q" * 33, "", None, 7])
def test_a_state_that_is_not_a_short_lowercase_word_is_not_shown(state):
    """The state reaches the log and the public issue: only a word like Scaleway's own is shown."""
    sync = [_run(dt.timedelta(minutes=30), None, state), _run(dt.timedelta(hours=3))]
    detail = _verdicts(_api(sync=sync))["mirror-sync"].detail
    assert detail.endswith("(its newest run, created 2027-03-10 11:30 UTC, is in an unknown state)")
    if isinstance(state, str) and state:
        assert state not in detail


def test_the_newest_start_counts_whichever_run_was_created_first():
    sync = [_run(dt.timedelta(hours=1), None, "queued"), _run(dt.timedelta(hours=11), dt.timedelta(hours=9))]
    verdict = _verdicts(_api(sync=sync))["mirror-sync"]
    assert not verdict.overdue and "2h ago" in verdict.detail


def test_none_of_the_newest_runs_started_counts_from_the_job_s_creation():
    queued = [_run(dt.timedelta(hours=h), None, "queued") for h in (1, 2, 3)]
    verdict = _verdicts(_api(sync=queued))["mirror-sync"]
    assert verdict.overdue
    assert verdict.detail.startswith(
        "mirror-sync: none of its 3 newest runs started; the Job was created 2026-12-10 12:00 UTC, 90d ago, past"
    )


def test_a_new_job_is_not_overdue_before_its_first_fire_is_due():
    fresh = [DEFINITIONS[0], _definition(SYNC_ID, "mirror-sync", "20 * * * *", created=NOW - dt.timedelta(hours=2)),
             DEFINITIONS[2]]
    verdict = _verdicts(_api(sync=[], definitions=fresh))["mirror-sync"]
    assert not verdict.overdue
    assert verdict.detail.startswith("mirror-sync has no run; the Job was created 2027-03-10 10:00 UTC, 2h ago")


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


@pytest.mark.parametrize("named", [EVENING_ID, None])
def test_a_run_of_another_job_in_the_listing_is_refused_not_judged(named):
    """A server that ignored the filter could hand the sync the evening push's fresh start."""
    sync = [{**_run(dt.timedelta(hours=1)), "job_definition_id": named}, _run(dt.timedelta(hours=11))]
    with pytest.raises(watch.WatchError, match="listed a run of another Job among mirror-sync's newest runs"):
        _verdicts(_api(sync=sync))


@pytest.mark.parametrize(("ahead", "counted"), [(dt.timedelta(minutes=4), True), (dt.timedelta(minutes=6), False),
                                                (dt.timedelta(days=400), False)])
def test_a_start_later_than_now_counts_only_within_the_clock_skew(ahead, counted):
    sync = [_run(-ahead, dt.timedelta(0)), _run(dt.timedelta(hours=11))]
    verdict = _verdicts(_api(sync=sync))["mirror-sync"]
    assert verdict.overdue is not counted
    assert ("10h 59m ago" in verdict.detail) is not counted


def test_a_job_created_later_than_now_does_not_hold_off_its_alarm():
    future = [DEFINITIONS[0], _definition(SYNC_ID, "mirror-sync", "20 * * * *", created=NOW + dt.timedelta(days=30)),
              DEFINITIONS[2]]
    verdict = _verdicts(_api(sync=[], definitions=future))["mirror-sync"]
    assert verdict == ("mirror-sync", True, "mirror-sync has no run, past its 1h cadence + 1h 45m grace")


def test_two_jobs_of_one_name_are_refused_not_guessed():
    with pytest.raises(watch.WatchError, match="2 Jobs in the project are named mirror-sync"):
        _verdicts(_api(definitions=[*DEFINITIONS, _definition("def-other", "mirror-sync", "20 * * * *")]))


@pytest.mark.parametrize("answer", [{}, {"job_definitions": "x"}, {"job_definitions": [1]}, []])
def test_an_answer_of_another_shape_is_refused(answer):
    with pytest.raises(watch.WatchError, match="holds no `job_definitions` list"):
        watch.read_verdicts(lambda path, query: answer, "project-0000", NOW)


# ── the Scaleway API: GETs only, the key never shown ─────────────────────────


class FakeNetwork(urllib.request.BaseHandler):
    """The network under urllib's real handler chain (redirects, error statuses): answers each request,
    http or https, with the next of ``answers`` (an exception to raise, or a status, headers and body)
    and records every request it is sent."""

    handler_order = 50  # before the proxy and the real HTTP handlers, so nothing leaves the machine

    def __init__(self, *answers):
        self.answers = list(answers)
        self.sent: list[urllib.request.Request] = []

    def _answer(self, request):
        self.sent.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        status, headers, body = answer
        message = http.client.HTTPMessage()
        for name, value in headers.items():
            message[name] = value
        response = urllib.response.addinfourl(io.BytesIO(body), message, request.full_url, status)
        response.msg = http.client.responses[status]
        return response

    http_open = https_open = _answer


def _network(monkeypatch, *answers) -> FakeNetwork:
    """``answers`` behind the opener scaleway_fetch builds: its own handlers, urllib's defaults, and the fake."""
    network, build = FakeNetwork(*answers), urllib.request.build_opener
    monkeypatch.setattr(watch.urllib.request, "build_opener", lambda *handlers: build(*handlers, network))
    return network


DEFINITIONS_JSON = (200, {"Content-Type": "application/json"}, json.dumps({"job_definitions": []}).encode())


def _fetch(pauses: list[float]) -> dict:
    return watch.scaleway_fetch(KEY, pauses.append)("job-definitions", {"project_id": "project-0000"})


def test_the_api_is_read_with_gets_carrying_the_key_in_its_header(monkeypatch):
    network, pauses = _network(monkeypatch, DEFINITIONS_JSON), []
    answer = watch.scaleway_fetch(KEY, pauses.append)(
        "job-definitions", {"project_id": "project-0000", "page_size": "100"},
    )

    assert answer == {"job_definitions": []} and pauses == []
    (request,) = network.sent
    assert request.get_method() == "GET" and request.data is None
    # Spelled out, not watch.API: where the key goes, and the version (v1alpha1 refuses it since 2026-12-29).
    assert request.full_url == ("https://api.scaleway.com/serverless-jobs/v1alpha2/regions/fr-par/job-definitions"
                                "?project_id=project-0000&page_size=100")
    assert request.get_header("X-auth-token") == KEY and KEY not in request.full_url


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_a_redirect_is_refused_and_the_key_goes_nowhere_else(monkeypatch, status):
    """urllib's own redirect handler would resend the key's header to the new place, http too."""
    network = _network(monkeypatch, (status, {"Location": "http://elsewhere.invalid/steal"}, b""), DEFINITIONS_JSON)
    with pytest.raises(watch.WatchError, match=f"answered HTTP {status} to GET job-definitions, a redirect it does"):
        _fetch([])
    assert [request.full_url for request in network.sent] == [f"{watch.API}/job-definitions?project_id=project-0000"]


@pytest.mark.parametrize("first", [
    (503, {}, b"busy"),
    urllib.error.URLError("refused"),
    TimeoutError("slow"),
])
def test_a_transient_failure_is_asked_once_more_after_a_pause(monkeypatch, first):
    network, pauses = _network(monkeypatch, first, DEFINITIONS_JSON), []
    assert _fetch(pauses) == {"job_definitions": []}
    assert pauses == [watch.RETRY_AFTER_S] and len(network.sent) == 2


@pytest.mark.parametrize(("answers", "says"), [
    ([(502, {}, b""), (504, {}, b"")], "answered HTTP 504 to GET job-definitions"),
    ([urllib.error.URLError("refused")] * 2, "did not answer GET job-definitions (URLError)"),
    ([TimeoutError("slow")] * 2, "did not answer GET job-definitions (TimeoutError)"),
])
def test_a_transient_failure_twice_is_a_failure(monkeypatch, answers, says):
    network, pauses = _network(monkeypatch, *answers), []
    with pytest.raises(watch.WatchError) as raised:
        _fetch(pauses)
    assert says in str(raised.value) and pauses == [watch.RETRY_AFTER_S] and len(network.sent) == 2


@pytest.mark.parametrize(("answer", "says"), [
    ((401, {}, b""), "answered HTTP 401 to GET job-definitions"),
    ((403, {}, b""), "answered HTTP 403 to GET job-definitions"),
    ((404, {}, b""), "answered HTTP 404 to GET job-definitions"),
    ((200, {}, b"<html>busy</html>"), "answer to GET job-definitions is not JSON"),
    (ConnectionResetError("reset"), "did not answer GET job-definitions (ConnectionResetError)"),
])
def test_a_lasting_failure_is_not_asked_again(monkeypatch, answer, says):
    network, pauses = _network(monkeypatch, answer, DEFINITIONS_JSON), []
    with pytest.raises(watch.WatchError) as raised:
        _fetch(pauses)
    assert says in str(raised.value) and pauses == [] and len(network.sent) == 1


#: What http.client raises, before sending anything, for a key that ends in a line break.
BAD_HEADER = ValueError(f"Invalid header value {(KEY + chr(10)).encode()!r}")


@pytest.mark.parametrize(("answers", "says"), [
    ([urllib.error.HTTPError(f"{watch.API}/job-definitions?t={KEY}", 401, f"Unauthorized {KEY}", {}, None)],
     "answered HTTP 401 to GET job-definitions"),
    ([urllib.error.HTTPError(f"{watch.API}/job-definitions?t={KEY}", 503, f"Busy {KEY}", {}, None)] * 2,
     "answered HTTP 503 to GET job-definitions"),
    ([urllib.error.URLError(KEY)] * 2, "did not answer GET job-definitions (URLError)"),
    ([TimeoutError(KEY)] * 2, "did not answer GET job-definitions (TimeoutError)"),
    ([OSError(KEY)], "did not answer GET job-definitions (OSError)"),
    ([BAD_HEADER], "could not send GET job-definitions: http.client refused a header (ValueError)"),
    ([(200, {}, f"<html>{KEY}</html>".encode())], "answer to GET job-definitions is not JSON"),
])
def test_an_api_that_fails_is_named_without_the_key(monkeypatch, answers, says):
    """Every failure here carries the key, in its text or its URL: none reaches the message or its chain."""
    assert all(KEY in repr(answer) for answer in answers)
    _network(monkeypatch, *answers)
    with pytest.raises(watch.WatchError) as raised:
        _fetch([])
    assert says in str(raised.value) and KEY not in str(raised.value)
    assert raised.value.__cause__ is None and raised.value.__suppress_context__


def test_a_key_that_ends_in_a_line_break_turns_the_run_red_without_showing_it(env, monkeypatch, capsys):
    _network(monkeypatch, BAD_HEADER)
    gh = FakeGh()
    assert watch.main([], gh=gh, now=NOW) == 1
    out = capsys.readouterr()
    assert "a SCW_SECRET_KEY that ends in a line break" in out.err and "not JSON" not in out.err
    assert KEY not in out.out + out.err and gh.calls == []


def test_an_api_that_fails_turns_the_run_red_and_writes_nothing(env, capsys):
    def failing(path, query):
        raise watch.WatchError("the Scaleway Jobs API answered HTTP 503 to GET job-runs")

    gh = FakeGh(open_issues=(7,))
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

    gh = FakeGh(open_issues=(7,), body=issue_body)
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
    gh = FakeGh(open_issues=(7,))
    assert _watch(_api(), gh) == 0
    assert gh.verbs() == [["issue", "list"], ["issue", "close"]]
    close = gh.calls[1]["args"]
    assert close[2] == "7"
    comment = _after(close, "--comment")
    assert comment.startswith("Back on time at 2027-03-10 12:00 UTC: mirror-sync last started ")
    assert "evening-push last started" in comment and comment.endswith(RUN_URL) and "@" not in comment


def test_every_open_issue_is_listed_and_each_closed_when_on_time(env, capsys):
    """One is open unless someone opened another by hand; none is left open once the Jobs are on time."""
    gh = FakeGh(open_issues=(7, 9))
    assert _watch(_api(), gh) == 0
    assert int(_after(gh.calls[0]["args"], "--limit")) >= 100
    assert gh.verbs() == [["issue", "list"], ["issue", "close"], ["issue", "close"]]
    assert [call["args"][2] for call in gh.calls[1:]] == ["7", "9"]
    assert "Closed the 'job-overdue' issue #7, #9." in capsys.readouterr().out


def test_every_open_issue_gets_its_last_line_rewritten_while_overdue(env):
    body = f"@someone A scheduled Scaleway Job has not started on time.\n\nLast checked earlier. {watch.MARK}"
    gh = FakeGh(open_issues=(7, 9), body=body)
    assert _watch(_api(sync=[_run(dt.timedelta(hours=11))]), gh) == 0
    assert gh.verbs() == [["issue", "list"], ["issue", "view"], ["issue", "edit"], ["issue", "view"], ["issue", "edit"]]
    assert [call["args"][2] for call in gh.calls[1:]] == ["7", "7", "9", "9"]
    assert all(call["stdin"].count(watch.MARK) == 1 for call in gh.calls if call["args"][:2] == ["issue", "edit"])


@pytest.mark.parametrize("view", ["not json", "{}", "[]", json.dumps({"body": None})])
def test_an_issue_whose_body_cannot_be_read_turns_the_run_red_and_is_not_edited(env, capsys, view):
    gh = FakeGh(open_issues=(7,), view=view)
    assert _watch(_api(sync=[_run(dt.timedelta(hours=11))]), gh) == 1
    assert gh.verbs() == [["issue", "list"], ["issue", "view"]]
    assert "could not read the body of the 'job-overdue' issue #7" in capsys.readouterr().err


@pytest.mark.parametrize("listing", ["not json", "{}", json.dumps([{"title": "x"}]), json.dumps([{"number": "x"}])])
def test_a_listing_of_another_shape_stops_before_any_write(env, capsys, listing):
    class OddListing(FakeGh):
        def __call__(self, args, stdin=None):
            answer = super().__call__(args, stdin)
            return listing if args[:2] == ["issue", "list"] else answer

    gh = OddListing()
    assert _watch(_api(sync=[_run(dt.timedelta(hours=11))]), gh) == 1
    assert gh.verbs() == [["issue", "list"]]
    assert "could not list the open 'job-overdue' issues" in capsys.readouterr().err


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


def test_gh_runs_without_the_scaleway_key_and_reads_no_stdin_but_its_body(monkeypatch):
    monkeypatch.setenv("SCW_SECRET_KEY", KEY)
    monkeypatch.setenv("SCW_DEFAULT_PROJECT_ID", "project-0000")
    monkeypatch.setenv("GH_TOKEN", "fake-gh-token")
    seen = []

    class Done:
        returncode, stdout, stderr = 0, "[]", ""

    def run(command, **kwargs):
        seen.append(kwargs)
        return Done()

    monkeypatch.setattr(watch.subprocess, "run", run)
    assert watch.run_gh(["issue", "list"]) == "[]"
    watch.run_gh(["issue", "create", "--body-file", "-"], stdin="the body")

    bare, fed = seen
    for kwargs in seen:
        assert not [name for name in kwargs["env"] if name.startswith("SCW_")]
        assert kwargs["env"]["GH_TOKEN"] == "fake-gh-token" and KEY not in kwargs["env"].values()
    assert bare["stdin"] is subprocess.DEVNULL and "input" not in bare
    assert fed["input"] == "the body" and "stdin" not in fed


def test_a_missing_gh_is_a_watch_error(monkeypatch):
    def run(command, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", "gh")

    monkeypatch.setattr(watch.subprocess, "run", run)
    with pytest.raises(watch.WatchError, match=r"could not run `gh issue list` \(FileNotFoundError\)"):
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
