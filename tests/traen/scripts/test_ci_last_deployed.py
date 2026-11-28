"""A push to main deploys whatever changed since the last commit that was actually deployed.

`checks.yml` gives main one concurrency group that keeps ONE pending run, and a newer push
replaces it. On 2026-11-10 #646 (Dockerfile, pyproject.toml, uv.lock) merged, its run was still
pending when #648 (wiki only) merged and replaced it, and the replacing run's deploy filter
compared with its own push's `before`, saw wiki files and deployed nothing. Production stayed
on the old image. So the `changes` job asks scripts/ci/last_deployed_sha.sh for the commit
production runs, the one whose roll step succeeded last, and hands it to the `app` filter as
`base`. Last by when the roll completed, not by when its run was created: a push run that waited
behind another, or an old run re-run, rolls an older image after a newer one.

The dangerous answer is a base that is too NEW (a skipped deploy stays skipped); one that is too
old only deploys again. Any doubt (the API failing, nothing deployed within the look-back, a
commit that cannot be fetched) gives an empty base, which is exactly today's behaviour, and the
step never fails the run.

Each case builds a real git history (an `origin` and a clone, so the fetch is real) and a fake
``gh`` that serves the runs list and each run's jobs through the script's own --jq. Whether a
base "deploys" is judged as paths-filter judges it: `git diff base..HEAD` against checks.yml's
own `app` patterns.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "ci" / "last_deployed_sha.sh"
CHECKS = ROOT / ".github" / "workflows" / "checks.yml"
THIS_RUN = "900"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None or shutil.which("jq") is None,
    reason="a bash script CI runs on Linux; the fake gh is a shebang script and reads --jq through jq",
)

#: GitHub as the script sees it, answering through the script's own --jq (the real jq): the runs
#: list is FAKE_RUNS, and a run's jobs are FAKE_JOBS's document for it (none named: no jobs).
FAKE_GH = """#!{python}
import json, os, subprocess, sys
args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\\n")
kind = "jobs" if "/jobs" in args[1] else "runs"
if os.environ.get("FAKE_FAIL") == kind:
    sys.stderr.write("HTTP 502: Bad Gateway\\n")
    sys.exit(1)
if kind == "runs":
    doc = {{"workflow_runs": json.loads(os.environ["FAKE_RUNS"])}}
else:
    run_id = args[1].split("/runs/")[1].split("/")[0]
    doc = json.loads(os.environ.get("FAKE_JOBS", "{{}}")).get(run_id, {{"jobs": []}})
jq = args[args.index("--jq") + 1]
sys.stdout.write(subprocess.run(["jq", "-r", jq], input=json.dumps(doc), text=True, capture_output=True,
                                check=True).stdout)
"""

ROLL_STEP = "Migrate, roll, smoke-test"


def _at(minute: int) -> str:
    """A time on the day of these runs, as the API writes it."""
    return f"2026-11-28T{10 + minute // 60:02d}:{minute % 60:02d}:00Z"


def _jobs(*, deploy: str = "success", roll: str = "success", completed: str | None = None) -> dict:
    """A run's jobs as the API lists them: the gate, and a deploy job with its steps."""
    steps = [{"name": "Check this run still deploys main's newest commit", "conclusion": "success"},
             {"name": ROLL_STEP, "conclusion": roll, "completed_at": completed}]
    return {"jobs": [{"name": "repo harness", "conclusion": "success", "steps": []},
                     {"name": "deploy to scaleway", "conclusion": deploy, "steps": steps}]}


def _fake_jobs(rolled: dict[str, int] | None, jobs: dict[str, dict] | None) -> str:
    """FAKE_JOBS: each run in `rolled` rolled at that minute; `jobs` gives whole documents."""
    docs = {run_id: _jobs(completed=_at(minute)) for run_id, minute in (rolled or {}).items()}
    return json.dumps({**docs, **(jobs or {})})


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)
    return done.stdout.strip()


class History:
    """origin with the commits named in order, and a shallow clone of its tip (like checkout@v4)."""

    def __init__(self, tmp_path: Path, commits: list[tuple[str, str]]):
        origin = tmp_path / "origin"
        origin.mkdir()
        _git(origin, "init", "-q", "-b", "main")
        _git(origin, "config", "user.email", "t@example.invalid")
        _git(origin, "config", "user.name", "t")
        _git(origin, "config", "uploadpack.allowAnySHA1InWant", "true")
        self.sha: dict[str, str] = {}
        for label, path in commits:
            target = origin / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f"{label}\n", encoding="utf-8")
            _git(origin, "add", path)
            _git(origin, "commit", "-q", "-m", label)
            self.sha[label] = _git(origin, "rev-parse", "HEAD")
        self.clone = tmp_path / "clone"
        subprocess.run(
            ["git", "clone", "-q", "--depth=1", f"file://{origin}", str(self.clone)],
            capture_output=True, text=True, check=True,
        )
        self.tip = self.sha[commits[-1][0]]
        self.before = self.sha[commits[-2][0]] if len(commits) > 1 else ""


def _app_patterns() -> list[str]:
    text = CHECKS.read_text(encoding="utf-8")
    steps = yaml.safe_load(text)["jobs"]["changes"]["steps"]
    app_step = next(step for step in steps if step.get("id") == "filter")
    return yaml.safe_load(app_step["with"]["filters"])["app"]


def _deploys(history: History, base: str) -> bool:
    """paths-filter's verdict on a push: `base..HEAD` (or this push's `before`) against `app`."""
    since = base or history.before
    subprocess.run(
        ["git", "fetch", "-q", "--depth=1", "origin", since], cwd=history.clone, capture_output=True, check=False
    )
    changed = _git(history.clone, "diff", "--name-only", f"{since}..HEAD").splitlines()
    prefixes = [p.removesuffix("/**") for p in _app_patterns()]
    return any(path == p or path.startswith(p + "/") for path in changed for p in prefixes)


def _ask(tmp_path: Path, history: History, runs: list[dict], rolled: dict[str, int] | None = None,
         jobs: dict[str, dict] | None = None, **env_extra):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(0o755)
    log = tmp_path / "gh-calls.jsonl"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FAKE_", "DEPLOY_LOOKBACK"))}
    env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", GH_TOKEN="fake", REPO="o/r", RUN_ID=THIS_RUN)
    env.update(FAKE_GH_LOG=str(log), FAKE_RUNS=json.dumps(runs), FAKE_JOBS=_fake_jobs(rolled, jobs))
    env.update(env_extra)
    done = subprocess.run(
        ["bash", str(SCRIPT)], cwd=history.clone, env=env, capture_output=True, text=True, check=False
    )
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    assert done.returncode == 0, done.stderr  # never fails the run
    lines = done.stdout.splitlines()
    assert len(lines) == 1 and lines[0].startswith("base="), done.stdout
    return lines[0].removeprefix("base="), done.stderr, calls


def _run(run_id: str, sha: str, event: str = "push", conclusion: str | None = "success", updated: int = 120) -> dict:
    """A run as the runs list gives it, last updated at minute `updated` (by default after every roll)."""
    return {"id": int(run_id), "head_sha": sha, "event": event, "conclusion": conclusion, "updated_at": _at(updated)}


def test_a_replaced_pending_run_whose_commit_touched_a_deploy_path_deploys(tmp_path):
    """The 2026-11-10 incident, replayed: #646's run was replaced, #648's push is wiki only."""
    h = History(tmp_path, [("deployed", "traen/app.py"), ("image", "Dockerfile"), ("wiki", "wiki/page.md")])
    runs = [
        _run(THIS_RUN, h.sha["wiki"], conclusion=None),
        _run("800", h.sha["image"], conclusion="cancelled"),  # the replaced pending run
        _run("700", h.sha["deployed"]),
    ]
    base, stderr, calls = _ask(tmp_path, h, runs, {"700": 1})

    assert base == h.sha["deployed"]
    assert _deploys(h, base) is True
    assert _deploys(h, "") is False  # today's behaviour: the push's own diff, wiki only
    # Neither this run nor the cancelled one is asked about its jobs.
    asked = [c[1] for c in calls if "/jobs" in c[1]]
    assert asked == ["repos/o/r/actions/runs/700/jobs?filter=all&per_page=100"]
    assert h.sha["deployed"] in stderr


def test_a_failed_deploy_is_caught_up_by_the_next_push(tmp_path):
    h = History(tmp_path, [("deployed", "traen/app.py"), ("image", "uv.lock"), ("wiki", "wiki/page.md")])
    runs = [
        _run(THIS_RUN, h.sha["wiki"], conclusion=None),
        _run("800", h.sha["image"], conclusion="failure"),  # its deploy job failed
        _run("700", h.sha["deployed"]),
    ]
    base, _, _ = _ask(tmp_path, h, runs, {"700": 1}, {"800": _jobs(deploy="failure", roll="failure")})

    assert base == h.sha["deployed"]
    assert _deploys(h, base) is True


def test_only_inert_commits_since_the_last_deploy_do_not_deploy(tmp_path):
    h = History(
        tmp_path,
        [("base", "traen/app.py"), ("deployed", "web/src/x.ts"), ("docs", "wiki/a.md"), ("wiki", "wiki/b.md")],
    )
    runs = [
        _run(THIS_RUN, h.sha["wiki"], conclusion=None),
        _run("850", h.sha["docs"]),  # green, its deploy skipped
        _run("800", h.sha["deployed"], updated=21),
        _run("700", h.sha["base"], updated=11),
    ]
    base, _, calls = _ask(tmp_path, h, runs, {"800": 20, "700": 10}, {"850": _jobs(deploy="skipped", roll="skipped")})

    assert base == h.sha["deployed"]
    assert _deploys(h, base) is False
    # 700 was last updated before 800's roll, so it cannot hold a later one: not asked.
    assert sum("/jobs" in c[1] for c in calls) == 2


def test_the_nightly_and_pull_request_runs_are_never_read_as_deploys(tmp_path):
    h = History(tmp_path, [("deployed", "traen/app.py"), ("wiki", "wiki/page.md")])
    runs = [
        _run(THIS_RUN, h.sha["wiki"], conclusion=None),
        _run("860", h.sha["wiki"], event="schedule"),
        _run("850", h.sha["wiki"], event="pull_request"),
        _run("800", h.sha["deployed"], event="workflow_dispatch"),  # a manual deploy counts
    ]
    base, _, calls = _ask(tmp_path, h, runs, {"860": 3, "850": 2, "800": 1})

    assert base == h.sha["deployed"]
    assert [c[1].split("/runs/")[1].split("/")[0] for c in calls if "/jobs" in c[1]] == ["800"]


def test_this_runs_own_earlier_attempt_is_not_its_base(tmp_path):
    """A re-run of a push that already deployed deploys again, as a re-run does today."""
    h = History(tmp_path, [("deployed", "traen/app.py"), ("app", "traen/b.py")])
    runs = [_run(THIS_RUN, h.sha["app"]), _run("800", h.sha["deployed"])]
    base, _, _ = _ask(tmp_path, h, runs, {THIS_RUN: 2, "800": 1})

    assert base == h.sha["deployed"]


def test_no_deploy_found_falls_back_to_this_pushs_diff(tmp_path):
    h = History(tmp_path, [("old", "traen/app.py"), ("wiki", "wiki/page.md")])
    runs = [_run(THIS_RUN, h.sha["wiki"], conclusion=None), _run("800", h.sha["old"])]
    base, stderr, _ = _ask(tmp_path, h, runs)

    assert base == ""
    assert "this push's own diff" in stderr
    assert _deploys(h, base) is False


def test_the_look_back_is_bounded(tmp_path):
    h = History(tmp_path, [("old", "traen/app.py"), ("wiki", "wiki/page.md")])
    runs = [_run(str(100 + i), h.sha["old"]) for i in range(30)]
    base, _, calls = _ask(tmp_path, h, runs, DEPLOY_LOOKBACK="5")

    assert base == ""
    assert sum("/jobs" in c[1] for c in calls) == 5


@pytest.mark.parametrize("failing", ["runs", "jobs"])
def test_the_api_failing_falls_back_and_never_fails_the_run(tmp_path, failing):
    h = History(tmp_path, [("deployed", "traen/app.py"), ("wiki", "wiki/page.md")])
    runs = [_run(THIS_RUN, h.sha["wiki"], conclusion=None), _run("800", h.sha["deployed"])]
    base, stderr, _ = _ask(tmp_path, h, runs, {"800": 1}, FAKE_FAIL=failing)

    assert base == ""
    assert "this push's own diff" in stderr


def test_a_deployed_commit_that_cannot_be_fetched_falls_back(tmp_path):
    """paths-filter throws on a base it cannot fetch, which would fail the whole run."""
    h = History(tmp_path, [("deployed", "traen/app.py"), ("wiki", "wiki/page.md")])
    gone = "f" * 40
    runs = [_run(THIS_RUN, h.sha["wiki"], conclusion=None), _run("800", gone)]
    base, stderr, _ = _ask(tmp_path, h, runs, {"800": 1})

    assert base == ""
    assert gone in stderr and "this push's own diff" in stderr


def test_a_malformed_sha_falls_back(tmp_path):
    h = History(tmp_path, [("deployed", "traen/app.py"), ("wiki", "wiki/page.md")])
    runs = [_run(THIS_RUN, h.sha["wiki"], conclusion=None), _run("800", "--upload-pack=x")]
    base, _, _ = _ask(tmp_path, h, runs, {"800": 1})

    assert base == ""



def test_a_dispatch_that_rolled_nothing_is_not_a_deploy(tmp_path):
    """A dispatch main had moved past succeeds with its roll skipped. Read as a deploy, its commit
    would be a base newer than production's image, and a later push would skip its deploy."""
    h = History(tmp_path, [("deployed", "traen/app.py"), ("image", "Dockerfile"), ("wiki", "wiki/page.md")])
    runs = [
        _run(THIS_RUN, h.sha["wiki"], conclusion=None),
        _run("850", h.sha["image"], event="workflow_dispatch"),
        _run("700", h.sha["deployed"]),
    ]
    base, _, _ = _ask(tmp_path, h, runs, {"700": 1}, {"850": _jobs(roll="skipped", completed=_at(5))})

    assert base == h.sha["deployed"]
    assert _deploys(h, base) is True


@pytest.mark.parametrize(("deploy", "roll", "counts"), [
    ("success", "success", True), ("success", "skipped", False), ("failure", "failure", False),
])
def test_a_run_counts_as_deployed_only_when_its_roll_succeeded(tmp_path, deploy, roll, counts):
    h = History(tmp_path, [("deployed", "traen/app.py"), ("wiki", "wiki/page.md")])
    runs = [_run(THIS_RUN, h.sha["wiki"], conclusion=None), _run("800", h.sha["deployed"])]
    base, _, _ = _ask(tmp_path, h, runs, jobs={"800": _jobs(deploy=deploy, roll=roll, completed=_at(1))})

    assert base == (h.sha["deployed"] if counts else "")


def test_a_push_run_that_rolls_after_a_dispatch_of_a_newer_commit_is_the_base(tmp_path):
    """A's push run is in its gate; B merges and B's push run waits behind it; a dispatch at B, in
    its own group, rolls B first; then A's deploy rolls A over B. Taken by creation, the dispatch
    would be the base, B's push run would see nothing to deploy, and production would stay on A
    with every run green."""
    h = History(tmp_path, [("a", "traen/a.py"), ("b", "traen/b.py")])
    runs = [
        _run("800", h.sha["b"], event="workflow_dispatch"),  # created last, rolled B at :05
        _run(THIS_RUN, h.sha["b"], conclusion=None),  # B's push run, asking now
        _run("700", h.sha["a"]),  # created first, rolled A at :10
    ]
    base, stderr, _ = _ask(tmp_path, h, runs, {"800": 5, "700": 10})

    assert base == h.sha["a"]
    assert _deploys(h, base) is True
    assert "the latest roll so far" in stderr


def test_a_re_run_of_an_old_push_run_is_the_base_so_the_next_push_deploys_main(tmp_path):
    """Re-running an old push run (a rollback, or one that got no runner) rolls its older image
    after newer ones; the next push deploys main again, even a wiki-only one."""
    h = History(tmp_path, [("old", "traen/a.py"), ("mid", "traen/b.py"), ("new", "traen/c.py"),
                           ("wiki", "wiki/page.md")])
    runs = [
        _run(THIS_RUN, h.sha["wiki"], conclusion=None),
        _run("850", h.sha["new"], updated=21),  # rolled at :20
        _run("800", h.sha["mid"], updated=11),  # rolled at :10, done before :20: not asked
        _run("700", h.sha["old"], updated=31),  # re-run, rolled again at :30
    ]
    base, _, calls = _ask(tmp_path, h, runs, {"850": 20, "800": 10, "700": 30})

    assert base == h.sha["old"]
    assert _deploys(h, base) is True
    assert [c[1].split("/runs/")[1].split("/")[0] for c in calls if "/jobs" in c[1]] == ["850", "700"]


def test_roll_times_are_compared_as_instants_whatever_their_format(tmp_path):
    """The jobs API has written step times with an offset and fractions; as text, 11:00+02:00 sorts
    after 09:30Z, though it is half an hour earlier."""
    h = History(tmp_path, [("earlier", "traen/a.py"), ("later", "traen/b.py"), ("wiki", "wiki/page.md")])
    runs = [_run(THIS_RUN, h.sha["wiki"], conclusion=None), _run("800", h.sha["earlier"]),
            _run("700", h.sha["later"])]
    jobs = {"800": _jobs(completed="2026-11-28T11:00:00.000+02:00"), "700": _jobs(completed="2026-11-28T09:30:00Z")}
    base, _, _ = _ask(tmp_path, h, runs, jobs=jobs)

    assert base == h.sha["later"]


@pytest.mark.parametrize("completed", [None, "", "yesterday", "2026-11-28 10:40:00", "2026-13-28T10:40:00Z"])
def test_a_roll_whose_time_cannot_be_read_is_passed_over_never_taken(tmp_path, completed):
    h = History(tmp_path, [("deployed", "traen/a.py"), ("unread", "traen/b.py"), ("wiki", "wiki/page.md")])
    runs = [_run(THIS_RUN, h.sha["wiki"], conclusion=None), _run("800", h.sha["unread"]),
            _run("700", h.sha["deployed"])]
    base, stderr, _ = _ask(tmp_path, h, runs, {"700": 10}, {"800": _jobs(completed=completed)})

    assert base == h.sha["deployed"]
    assert "run 800 rolled, but when cannot be read" in stderr


def test_the_job_and_roll_step_names_are_checks_yml_s():
    """The script finds a deploy by two names that are copies of the workflow's."""
    job = yaml.safe_load(CHECKS.read_text(encoding="utf-8"))["jobs"]["deploy"]
    (roll,) = [step for step in job["steps"] if "deploy_scaleway.py" in str(step.get("run") or "")]
    script = SCRIPT.read_text(encoding="utf-8")

    assert f'.name == "{job["name"]}"' in script
    assert roll["name"] == ROLL_STEP and f'.name == "{ROLL_STEP}"' in script

# --- the workflow wiring, which no fake-gh test above can see -------------------------------


def _changes_job() -> dict:
    return yaml.safe_load(CHECKS.read_text(encoding="utf-8"))["jobs"]["changes"]


def test_the_app_filter_compares_with_the_last_deployed_commit_on_a_push():
    job = _changes_job()
    steps = job["steps"]
    ids = [step.get("id") for step in steps]
    found = steps[ids.index("deployed")]

    assert ids.index("deployed") < ids.index("filter")
    assert str(found.get("if")).strip() == "github.event_name == 'push'"
    assert "bash scripts/ci/last_deployed_sha.sh" in found["run"]
    assert found.get("continue-on-error") is True
    # Without a token and `actions: read` every call 403s and the fallback hides it forever.
    assert found["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert found["env"]["RUN_ID"] == "${{ github.run_id }}"
    assert job["permissions"].get("actions") == "read"
    assert "write" not in job["permissions"].values()

    assert steps[ids.index("filter")]["with"]["base"] == "${{ steps.deployed.outputs.base }}"
    # The gate filter keeps its own push's diff.
    assert "base" not in steps[ids.index("gatefilter")]["with"]


def test_a_deploy_always_runs_the_full_tier():
    """A wiki-only push that deploys an earlier image change must run the suite on it first.

    With `base` reaching back past this push, `app` can be true while `gate` (this push's own
    diff) is false. Every app path is gate-relevant (`gate-filter-polarity`), so on one diff
    `app` implies `gate` already; this keeps the implication when the diffs differ.
    """
    tier = next(step for step in _changes_job()["steps"] if step.get("id") == "tier")
    gate = str(tier["env"]["GATE"])
    assert "steps.filter.outputs.app == 'true' && 'true'" in gate
    assert gate.index("steps.filter.outputs.app") < gate.index("steps.gatefilter.outputs.gate")


def _replay(tmp_path: Path, history: History, runs, rolled, **env_extra) -> str:
    """Run the served step's `run:` text as the runner does (`bash -e`), with a fake gh."""
    step = next(step for step in _changes_job()["steps"] if step.get("id") == "deployed")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(0o755)
    shutil.copytree(ROOT / "scripts" / "ci", history.clone / "scripts" / "ci", dirs_exist_ok=True)
    output = tmp_path / "github-output"
    env = {k: v for k, v in os.environ.items() if not k.startswith("FAKE_")}
    env.update(PATH=f"{bin_dir}{os.pathsep}{env['PATH']}", GH_TOKEN="fake", REPO="o/r", RUN_ID=THIS_RUN)
    env.update(FAKE_GH_LOG=str(tmp_path / "log"), FAKE_RUNS=json.dumps(runs), FAKE_JOBS=_fake_jobs(rolled, None))
    env.update(GITHUB_OUTPUT=str(output), **env_extra)
    done = subprocess.run(
        ["bash", "-e", "-c", step["run"]], cwd=history.clone, env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    return output.read_text(encoding="utf-8")


def test_the_served_step_writes_the_base_for_the_filter(tmp_path):
    h = History(tmp_path, [("deployed", "traen/app.py"), ("image", "Dockerfile"), ("wiki", "wiki/page.md")])
    runs = [_run("800", h.sha["image"], conclusion="cancelled"), _run("700", h.sha["deployed"])]

    assert _replay(tmp_path, h, runs, {"700": 1}) == f"base={h.sha['deployed']}\n"


def test_the_served_step_survives_a_missing_script(tmp_path):
    """Even a script that dies (here: absent) leaves an empty base and a green step."""
    h = History(tmp_path, [("deployed", "traen/app.py"), ("wiki", "wiki/page.md")])
    step = next(step for step in _changes_job()["steps"] if step.get("id") == "deployed")
    output = tmp_path / "github-output"
    env = {**os.environ, "GITHUB_OUTPUT": str(output)}
    done = subprocess.run(
        ["bash", "-e", "-c", step["run"]], cwd=h.clone, env=env, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    assert output.read_text(encoding="utf-8") == "base=\n"
