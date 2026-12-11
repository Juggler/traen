"""scripts/ci/uptime_check.sh: one `app-down` issue while traen.org's health route does not answer ok.

The uptime workflow (.github/workflows/uptime.yml) runs it every 10 minutes. It holds three
promises: a run tries for minutes before it calls the app down, so a roll or a restart does not
alarm; the first down run opens the issue and mentions the owner once, which is the email; a later
down run only rewrites the issue's last line, never comments, so a long outage sends one email, not
one every 10 minutes; and the first run that answers ok closes it. Fakes for ``curl``, ``gh`` and
``sleep`` on PATH record every call, so nothing reaches GitHub or the network and nothing waits.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "ci" / "uptime_check.sh"
WORKFLOWS = ROOT / ".github" / "workflows"
URL = "https://traen.example/health"
RUN_URL = "https://github.com/o/r/actions/runs/42"
MARK = "<!-- uptime-check:last-checked -->"
OK = (0, 200, '{"status":"ok","commit":"abc1234"}')
UNAVAILABLE = (0, 503, '{"status":"unavailable","commit":"abc1234"}')
SHELL = (0, 200, "<!doctype html><title>traen</title>")
REFUSED = (7, 0, "")
TIMED_OUT = (28, 0, "")

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="a bash script CI runs on Linux; the fakes are shebang scripts",
)

#: Logs each call as one JSON line ({"tool", "args", "stdin"}) to FAKE_LOG.
_LOG = """
def log(tool, args, stdin=None):
    with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as out:
        out.write(json.dumps({{"tool": tool, "args": args, "stdin": stdin}}) + "\\n")
"""

#: curl: answers each call with the next of FAKE_CURL (exit code, HTTP status, body), the last from
#: then on, writing the body to --output and the status for --write-out, as curl does.
FAKE_CURL = """#!{python}
import json, os, sys
""" + _LOG + """
args = sys.argv[1:]
log("curl", args)
answers = json.loads(os.environ["FAKE_CURL"])
count_file = os.environ["FAKE_LOG"] + ".curl"
served = int(open(count_file).read()) if os.path.exists(count_file) else 0
open(count_file, "w").write(str(served + 1))
code, status, body = answers[min(served, len(answers) - 1)]
if code:
    sys.stderr.write(f"curl: ({{code}}) the fake's failure\\n")
    sys.stdout.write("000")
    sys.exit(code)
open(args[args.index("--output") + 1], "w", encoding="utf-8").write(body)
sys.stdout.write(str(status))
"""

#: gh: answers `issue list` with FAKE_GH_OPEN_ISSUE (or fails, as an outage would) and `issue view`
#: with FAKE_GH_BODY; logs any body piped to `--body-file -`.
FAKE_GH = """#!{python}
import json, os, sys
""" + _LOG + """
args = sys.argv[1:]
piped = "--body-file" in args and args[args.index("--body-file") + 1] == "-"
log("gh", args, sys.stdin.read() if piped else None)
if args[:2] == ["issue", "list"]:
    if os.environ.get("FAKE_GH_LIST_FAILS"):
        sys.stderr.write("HTTP 502: Bad Gateway\\n")
        sys.exit(1)
    print(os.environ.get("FAKE_GH_OPEN_ISSUE", ""))
if args[:2] == ["issue", "view"]:
    print(os.environ["FAKE_GH_BODY"])
"""

FAKE_SLEEP = """#!{python}
import json, os, sys
""" + _LOG + """
log("sleep", sys.argv[1:])
"""


def _check(tmp_path: Path, *answers: tuple[int, int, str], open_issue: str = "", body: str = "",
           list_fails: bool = False, attempts: int = 3, env: dict | None = None):
    """Run the script as the workflow does, against the fakes. Returns (process, calls by tool)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    for name, fake in (("curl", FAKE_CURL), ("gh", FAKE_GH), ("sleep", FAKE_SLEEP)):
        path = bin_dir / name
        path.write_text(fake.format(python=sys.executable), encoding="utf-8")
        path.chmod(0o755)
    log = tmp_path / "calls.jsonl"
    for stale in (log, Path(f"{log}.curl")):
        stale.unlink(missing_ok=True)
    environment = {k: v for k, v in os.environ.items() if not k.startswith("FAKE_")}
    environment.update(
        PATH=f"{bin_dir}{os.pathsep}{environment['PATH']}",
        GH_TOKEN="fake-token", REPO="o/r", RUN_URL=RUN_URL, NOTIFY="someone", ATTEMPTS=str(attempts),
        FAKE_LOG=str(log), FAKE_CURL=json.dumps(answers), FAKE_GH_OPEN_ISSUE=open_issue, FAKE_GH_BODY=body,
    )
    environment.pop("PAUSE", None)
    environment.pop("MAX_TIME", None)
    if list_fails:
        environment["FAKE_GH_LIST_FAILS"] = "1"
    environment.update(env or {})
    done = subprocess.run(["bash", str(SCRIPT), URL], env=environment, capture_output=True, text=True,
                          check=False)
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    by_tool: dict[str, list[dict]] = {"curl": [], "gh": [], "sleep": []}
    for call in calls:
        by_tool[call["tool"]].append(call)
    return done, by_tool


def _verbs(calls: list[dict]) -> list[list[str]]:
    return [call["args"][:2] for call in calls]


def _after(args: list[str], flag: str) -> str:
    return args[args.index(flag) + 1]


def test_up_with_no_open_issue_writes_nothing(tmp_path):
    done, calls = _check(tmp_path, OK)

    assert done.returncode == 0, done.stderr
    assert len(calls["curl"]) == 1 and calls["sleep"] == []
    assert _verbs(calls["gh"]) == [["issue", "list"]]
    curl = calls["curl"][0]["args"]
    assert curl[-1] == URL and _after(curl, "--max-time") == "20"


def test_a_failed_try_is_asked_again_before_the_app_is_called_down(tmp_path):
    """A deploy's roll or a restart: a 503, then a refused connection, then ok. No alarm."""
    done, calls = _check(tmp_path, UNAVAILABLE, REFUSED, OK, attempts=7)

    assert done.returncode == 0, done.stderr
    assert len(calls["curl"]) == 3
    assert [call["args"] for call in calls["sleep"]] == [["30"], ["30"]]
    assert _verbs(calls["gh"]) == [["issue", "list"]]
    assert "Try 1 of 7: HTTP 503" in done.stdout and "Try 2 of 7: no answer (curl exit 7" in done.stdout


def test_down_with_no_open_issue_opens_one_that_mentions_the_owner_once(tmp_path):
    done, calls = _check(tmp_path, UNAVAILABLE)

    assert done.returncode == 0, done.stderr  # green: the issue says the app is down
    assert len(calls["curl"]) == 3 and [call["args"] for call in calls["sleep"]] == [["30"], ["30"]]
    assert _verbs(calls["gh"]) == [["issue", "list"], ["label", "create"], ["issue", "create"]]
    listing, label, create = (call["args"] for call in calls["gh"])
    assert _after(listing, "--label") == "app-down" and _after(listing, "--state") == "open"
    assert label[2] == "app-down" and "--force" in label
    assert _after(create, "--label") == "app-down"
    assert _after(create, "--title") == "The app is down: traen.example does not answer"
    body = calls["gh"][2]["stdin"]
    assert re.findall(r"@[\w-]+", body) == ["@someone"]
    assert body.startswith(f"@someone {URL} does not answer: HTTP 503, on each of 3 tries 30 s apart.")
    assert RUN_URL in body and "blob/main/.github/workflows/uptime.yml" in body
    last = body.rstrip("\n").splitlines()[-1]
    assert last.startswith("Last checked ") and last.endswith(f"still down (HTTP 503). {RUN_URL} {MARK}")
    assert f"::error::{URL} is down" in done.stdout


def test_down_again_rewrites_the_last_line_and_comments_nothing(tmp_path):
    """The second, third, ... down run: an edit, which sends no email, and the mention left as it was."""
    first, opened = _check(tmp_path / "first", UNAVAILABLE)
    assert first.returncode == 0, first.stderr
    issue_body = opened["gh"][2]["stdin"].rstrip("\n")

    done, calls = _check(tmp_path / "again", TIMED_OUT, open_issue="7", body=issue_body)

    assert done.returncode == 0, done.stderr
    assert _verbs(calls["gh"]) == [["issue", "list"], ["issue", "view"], ["issue", "edit"]]
    assert not any(verb in (["issue", "comment"], ["issue", "create"]) for verb in _verbs(calls["gh"]))
    view, edit = calls["gh"][1]["args"], calls["gh"][2]["args"]
    assert view[2] == "7" and _after(view, "--json") == "body" and edit[2] == "7"
    edited = calls["gh"][2]["stdin"]
    old_lines, new_lines = issue_body.splitlines(), edited.rstrip("\n").splitlines()
    assert new_lines[:-1] == old_lines[:-1], "everything but the last line, the mention too, stays as it was"
    assert new_lines[-1].startswith("Last checked ") and "still down (no answer (curl exit 28" in new_lines[-1]
    assert edited.count(MARK) == 1


def test_up_with_an_open_issue_closes_it_with_a_comment(tmp_path):
    done, calls = _check(tmp_path, OK, open_issue="7")

    assert done.returncode == 0, done.stderr
    assert _verbs(calls["gh"]) == [["issue", "list"], ["issue", "close"]]
    close = calls["gh"][1]["args"]
    assert close[2] == "7"
    comment = _after(close, "--comment")
    assert comment.startswith(f"Up again: {URL} answered ok at ") and RUN_URL in comment


@pytest.mark.parametrize(("answer", "why"), [
    (SHELL, "HTTP 200 without the health route's ok"),  # the SPA's catch-all
    (TIMED_OUT, "no answer (curl exit 28: curl: (28) the fake's failure)"),
])
def test_what_is_not_the_health_route_s_ok_is_down(tmp_path, answer, why):
    done, calls = _check(tmp_path, answer, attempts=1)

    assert done.returncode == 0, done.stderr
    assert calls["sleep"] == []
    assert f"does not answer: {why}, on each of 1 tries" in calls["gh"][-1]["stdin"]


@pytest.mark.parametrize("answer", [OK, UNAVAILABLE])
def test_a_failed_listing_stops_before_any_write(tmp_path, answer):
    done, calls = _check(tmp_path, answer, list_fails=True)

    assert done.returncode != 0
    assert _verbs(calls["gh"]) == [["issue", "list"]]
    assert "could not list" in done.stderr


def test_without_a_login_to_email_it_asks_nothing(tmp_path):
    done, calls = _check(tmp_path, UNAVAILABLE, env={"NOTIFY": ""})

    assert done.returncode != 0 and "NOTIFY" in done.stderr
    assert calls == {"curl": [], "gh": [], "sleep": []}


def test_the_workflow_checks_the_deployed_health_route_every_10_minutes():
    """uptime.yml asks the host the deploy smoke-tests, at minutes 10 apart, and may write issues only."""
    workflow = yaml.safe_load((WORKFLOWS / "uptime.yml").read_text(encoding="utf-8"))
    triggers = workflow[True]  # PyYAML reads the bare `on` key as True
    (schedule,) = triggers["schedule"]
    minutes, *rest = schedule["cron"].split()
    assert rest == ["*", "*", "*", "*"]
    assert [int(m) for m in minutes.split(",")] == list(range(int(minutes.split(",")[0]), 60, 10))
    assert len(minutes.split(",")) == 6 and "workflow_dispatch" in triggers
    assert workflow["permissions"] == {"contents": "read", "issues": "write"}
    assert workflow["concurrency"] == {"group": "uptime", "cancel-in-progress": False}
    (step,) = [s for s in workflow["jobs"]["check"]["steps"] if "run" in s]
    smoke = re.search(r"--smoke-url (\S+)", (WORKFLOWS / "checks.yml").read_text(encoding="utf-8"))
    assert step["run"] == f"bash scripts/ci/uptime_check.sh {smoke.group(1)}"
    assert step["env"]["NOTIFY"] and not step["env"]["NOTIFY"].startswith("@")
    assert set(step["env"]) == {"GH_TOKEN", "REPO", "RUN_URL", "NOTIFY"}
