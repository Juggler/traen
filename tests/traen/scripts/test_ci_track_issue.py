"""scripts/ci/track_issue.sh keeps ONE open issue per label, and never guesses.

It is the alarm behind checks.yml's `main health` job (label ``main-red``) and the
time-travel canary's two probes (labels ``time-bomb-7d`` and ``time-bomb``): opened
or commented on by a red run, closed by the next green one. A fake ``gh`` on PATH
records every call, so the four transitions are pinned without touching GitHub.

The listing test matters most. A failed ``gh issue list`` read as "no open issue"
opens a duplicate on every red run and never closes the real one on a green run —
an alarm that cries wolf in one direction and goes quiet in the other — so a failed
listing has to stop the script before it writes anything.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "ci" / "track_issue.sh"
RUN_URL = "https://github.com/o/r/actions/runs/42"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="a bash script CI runs on Linux; the fake gh is a shebang script",
)

#: A stand-in for the GitHub CLI: logs its argv (and any body piped to
#: `--body-file -`) as one JSON line per call, and answers `issue list` from the
#: environment — or fails it, the way a GitHub outage would.
FAKE_GH = """#!{python}
import json, os, sys
args = sys.argv[1:]
piped = "--body-file" in args and args[args.index("--body-file") + 1] == "-"
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({{"args": args, "stdin": sys.stdin.read() if piped else None}}) + "\\n")
if args[:2] == ["issue", "list"]:
    if os.environ.get("FAKE_GH_LIST_FAILS"):
        sys.stderr.write("HTTP 502: Bad Gateway\\n")
        sys.exit(1)
    print(os.environ.get("FAKE_GH_OPEN_ISSUE", ""))
"""


def _track(tmp_path: Path, *argv: str, open_issue: str = "", list_fails: bool = False, body: str | None = None):
    """Run the script as CI does, against the fake gh. Returns (process, gh calls)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(0o755)
    log = tmp_path / "gh-calls.jsonl"
    command = ["bash", str(SCRIPT), "main-red", "main is red", *argv]
    if body is not None:
        body_file = tmp_path / "body.md"
        body_file.write_text(body, encoding="utf-8")
        command.append(str(body_file))
    env = {k: v for k, v in os.environ.items() if not k.startswith("FAKE_GH_")}
    env.update(
        PATH=f"{bin_dir}{os.pathsep}{env['PATH']}",
        GH_TOKEN="fake-token",
        REPO="o/r",
        RUN_URL=RUN_URL,
        FAKE_GH_LOG=str(log),
        FAKE_GH_OPEN_ISSUE=open_issue,
    )
    if list_fails:
        env["FAKE_GH_LIST_FAILS"] = "1"
    done = subprocess.run(command, env=env, capture_output=True, text=True, check=False)
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    return done, calls


def _verbs(calls: list[dict]) -> list[list[str]]:
    return [call["args"][:2] for call in calls]


def _after(args: list[str], flag: str) -> str:
    return args[args.index(flag) + 1]


def test_red_with_no_open_issue_opens_one(tmp_path):
    done, calls = _track(tmp_path, "red", body="`push` run on `abc`: repo harness **failure**\n")

    assert done.returncode == 0, done.stderr
    assert _verbs(calls) == [["issue", "list"], ["label", "create"], ["issue", "create"]]
    listing, label, create = (call["args"] for call in calls)
    assert _after(listing, "--label") == "main-red" and _after(listing, "--state") == "open"
    assert label[2] == "main-red" and "--force" in label
    assert _after(create, "--title") == "main is red" and _after(create, "--label") == "main-red"
    assert calls[2]["stdin"] == "`push` run on `abc`: repo harness **failure**\n"


def test_red_with_an_open_issue_comments_on_it_instead(tmp_path):
    done, calls = _track(tmp_path, "red", open_issue="7", body="still red\n")

    assert done.returncode == 0, done.stderr
    assert _verbs(calls) == [["issue", "list"], ["label", "create"], ["issue", "comment"]]
    assert calls[2]["args"][2] == "7"
    assert calls[2]["stdin"] == "still red\n"


def test_green_closes_the_open_issue_and_links_the_run(tmp_path):
    done, calls = _track(tmp_path, "green", open_issue="7")

    assert done.returncode == 0, done.stderr
    assert _verbs(calls) == [["issue", "list"], ["issue", "close"]]
    close = calls[1]["args"]
    assert close[2] == "7"
    assert RUN_URL in _after(close, "--comment")


def test_green_with_no_open_issue_writes_nothing(tmp_path):
    done, calls = _track(tmp_path, "green")

    assert done.returncode == 0, done.stderr
    assert _verbs(calls) == [["issue", "list"]]


@pytest.mark.parametrize("state", ["red", "green"])
def test_a_failed_listing_stops_before_any_write(tmp_path, state):
    done, calls = _track(tmp_path, state, list_fails=True, body="red\n")

    assert done.returncode != 0
    assert _verbs(calls) == [["issue", "list"]]
    assert "could not list" in done.stderr


def test_the_body_is_cut_to_what_github_accepts(tmp_path):
    """GitHub refuses a body over 65,536 characters; a whole pytest log can be more."""
    done, calls = _track(tmp_path, "red", body="x" * 70_000)

    assert done.returncode == 0, done.stderr
    posted = calls[-1]["stdin"]
    kept, note = posted.split("\n\n", 1)
    assert kept == "x" * 60_000
    assert "Truncated at 60000 bytes" in note and RUN_URL in note


def test_red_without_a_body_file_still_links_the_run(tmp_path):
    done, calls = _track(tmp_path, "red")

    assert done.returncode == 0, done.stderr
    assert calls[-1]["stdin"] == f"See {RUN_URL}\n"


def test_an_unknown_state_is_refused_before_calling_github(tmp_path):
    done, calls = _track(tmp_path, "amber")

    assert done.returncode == 2
    assert calls == []
