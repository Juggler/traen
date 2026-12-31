"""Did traen's scheduled Scaleway Jobs start on time? Keep ONE open `job-overdue` issue while one has not.

    python3 scripts/ci/jobs_watch.py            judge, then open, update or close the issue
    python3 scripts/ci/jobs_watch.py --report   judge and print only: no issue is read or written

  on time   every Job in GRACES started a run within its cadence plus its grace: close the open
            `job-overdue` issue with a comment, or write nothing when none is open
  overdue   one has not, or is gone, or has lost its cron: open the issue, mentioning @NOTIFY once
            so GitHub emails them; while it is open, rewrite only its last line ("Last checked ...:
            still overdue ...") and comment nothing

A Job's cadence is the longest wait between two fires of its own cron, as Scaleway holds it; its
grace is GRACES below. Its last start is the newest `started_at` among its RUNS_READ newest runs, or,
when none of them started, the Job's creation, so a new Job is not overdue before its first fire; a
time later than now plus CLOCK_SKEW counts for nothing. A run created but never started counts for
nothing: a queue that never drains is overdue too.

Environment: SCW_SECRET_KEY (a key that can read project traen's Jobs; never printed) and
SCW_DEFAULT_PROJECT_ID; unless --report, also GH_TOKEN (issues: write, read by `gh`), REPO
(owner/name), RUN_URL (this run's page) and NOTIFY (the GitHub login to email, without the @).

Used by .github/workflows/jobs-watch.yml every 2 hours, which says why and its limits. It sends
only GETs to Scaleway. As uptime_check.sh, beside it: a repeat must not notify, or a long outage
would email every 2 hours (a comment notifies, an edit of the body that keeps its mention does not);
it exits 0 while a Job is overdue and the issue says so, and 1 only when the Jobs or the issue could
not be read or written, so the alarm itself is broken. Stdlib only: the workflow runs it on the
runner's python3, without the project's environment.
"""

from __future__ import annotations

import argparse
import datetime as dt
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from typing import NamedTuple

#: The Jobs API at v1alpha2, the version the deploy's `scw` and the Terraform provider call. Scaleway still
#: serves v1alpha1, but from 2026-12-29 14:47 UTC it answered this key 403 there on every run, while both
#: of those went on reading the same Jobs with it: the watch was blind for two days.
API = "https://api.scaleway.com/serverless-jobs/v1alpha2/regions/fr-par"

# Each watched Job, by name, and how far past its cadence its newest start may lag before it is
# overdue. The names are infra/scaleway/jobs.tf's slot table: `job-schedule-lockstep` holds them
# equal, each cron readable by cadence(), and each grace at or above START_LAG plus the hours the
# Job's timezone moves its UTC offset by in the year (cadence() reads a cron on the Job's own clock,
# so across the autumn change two 20:00 Copenhagen fires are 25 h apart), and under the first whole
# number of cadences past that floor, so a missed run alarms before the first fire after its latest
# possible start.
# Observed in December 2026 (WORKLOG D269): Scaleway created a run 0-25 min after its cron time,
# and started it up to 21 min after that; on 12-10/11 one sat queued for about an hour. A start
# can so lag its fire by some 1.5 h (START_LAG), and the start before it, from which it is measured,
# by none.
#   mirror-sync    1 h + 1 h 45 m: that 1.5 h and a quarter hour more, under the two cadences that
#                  reach past it (D286); a fire that never ran is overdue 1 h 45 m after its time
#   evening-push  24 h + 3 h: that 1.5 h and half an hour more, plus the hour daylight saving adds
#                  to the autumn gap; alarmed before the next fire is missed too
# The workflow asks every 2 hours, so the alarm comes up to 2 hours (and GitHub's own delay) later.
GRACES = {
    "mirror-sync": dt.timedelta(hours=1, minutes=45),
    "evening-push": dt.timedelta(hours=3),
}
#: The longest a start was seen to lag its cron time (above); no grace is shorter.
START_LAG = dt.timedelta(minutes=90)
#: A start or creation later than now by more than this is a clock or API fault, not a start.
CLOCK_SKEW = dt.timedelta(minutes=5)
#: A 5xx, a URLError or a timeout is asked once more, this many seconds later.
RETRY_AFTER_S = 30
#: A run's state as the issue and the log may show it: Scaleway's are lowercase words (`queued`).
STATE = re.compile(r"[a-z_]{1,32}")
#: How many of a Job's newest runs are read: enough that a run of queued ones never hides an older start
#: that is still within its cadence (10 is 10 hours of the hourly sync, past its 2 h 45 m).
RUNS_READ = 10
LABEL = "job-overdue"
TITLE = "A scheduled Scaleway Job has not started on time"
#: Ends the issue's one line a later overdue run rewrites (an HTML comment: GitHub does not show it).
MARK = "<!-- jobs-watch:last-checked -->"


class WatchError(RuntimeError):
    """The Jobs could not be read or judged, or the issue not read or written: the run goes red."""


class Verdict(NamedTuple):
    """One watched Job: overdue or not, and the line that says why."""

    name: str
    overdue: bool
    detail: str


#: GET one Jobs API listing (path under API, query) and return its JSON object.
Fetch = Callable[[str, dict[str, str]], dict]
#: Run `gh` with these arguments (and this stdin); return its stdout, or raise WatchError.
Gh = Callable[..., str]


class _RefuseRedirect(urllib.request.HTTPRedirectHandler):
    """A 3xx is an HTTPError: urllib's own handler resends every header, the key's, to wherever it points."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, msg, headers, fp)


def scaleway_fetch(key: str, pause: Callable[[float], object] = time.sleep) -> Fetch:
    """A Fetch that GETs the Scaleway Jobs API with ``key``, follows no redirect, and asks once more,
    RETRY_AFTER_S later (``pause``), after a 5xx, a URLError or a timeout. A failure names the status or
    the exception's type, never the key, a header or the answer's body."""
    opener = urllib.request.build_opener(_RefuseRedirect)

    def fetch(path: str, query: dict[str, str]) -> dict:
        url = f"{API}/{path}?{urllib.parse.urlencode(query)}"
        request = urllib.request.Request(
            url, headers={"X-Auth-Token": key, "Accept": "application/json"}, method="GET",
        )
        for last in (False, True):
            try:
                with opener.open(request, timeout=30) as response:
                    answer = response.read()
                break
            except urllib.error.HTTPError as exc:  # before URLError, its base
                said, again = f"the Scaleway Jobs API answered HTTP {exc.code} to GET {path}", exc.code >= 500
                if 300 <= exc.code < 400:
                    said += ", a redirect it does not follow"
            except (urllib.error.URLError, TimeoutError) as exc:
                said, again = f"the Scaleway Jobs API did not answer GET {path} ({type(exc).__name__})", True
            except (OSError, http.client.HTTPException) as exc:
                said, again = f"the Scaleway Jobs API did not answer GET {path} ({type(exc).__name__})", False
            except ValueError:  # http.client refuses, before sending, a header value with a line break
                said, again = (f"could not send GET {path}: http.client refused a header (ValueError), as it "
                               "does a SCW_SECRET_KEY that ends in a line break"), False
            if last or not again:
                raise WatchError(said) from None
            pause(RETRY_AFTER_S)
        try:
            return json.loads(answer)
        except ValueError:
            raise WatchError(f"the Scaleway Jobs API's answer to GET {path} is not JSON") from None

    return fetch


def _items(listing: object, key: str) -> list[dict]:
    items = listing.get(key) if isinstance(listing, dict) else None
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise WatchError(f"the Scaleway Jobs API's answer holds no `{key}` list")
    return items


def _when(value: object) -> dt.datetime | None:
    """An API timestamp (``2026-12-12T00:23:21.193074Z``) as an aware UTC time; None when unset."""
    if not value:
        return None
    try:
        when = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise WatchError(f"cannot read the time {str(value)[:40]!r} in the Jobs API's answer") from None
    return when if when.tzinfo else when.replace(tzinfo=dt.timezone.utc)


def _past(value: object, now: dt.datetime) -> dt.datetime | None:
    """_when, and None for a time later than ``now`` plus CLOCK_SKEW."""
    when = _when(value)
    return when if when is not None and when <= now + CLOCK_SKEW else None


def _state(run: dict) -> str:
    """A run's state, or "in an unknown state" for one that is not a short lowercase word: API text
    reaches the log and the public issue."""
    state = run.get("state")
    return state if isinstance(state, str) and STATE.fullmatch(state) else "in an unknown state"


def _stamp(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _span(length: dt.timedelta) -> str:
    """``45m``, ``8h``, ``10h 30m``, ``3d 4h``."""
    minutes = max(0, int(length.total_seconds() // 60))
    days, rest = divmod(minutes, 24 * 60)
    hours, minutes = divmod(rest, 60)
    if days >= 2:
        return f"{days}d {hours}h" if hours else f"{days}d"
    hours += days * 24
    if hours and minutes:
        return f"{hours}h {minutes}m"
    return f"{hours}h" if hours else f"{minutes}m"


def _cron_field(field: str, low: int, high: int) -> set[int]:
    """The values one cron field matches: ``*``, ``n``, ``a-b``, each with an optional ``/step``,
    and lists of them. Raises ValueError for anything else or out of range."""
    values: set[int] = set()
    for part in field.split(","):
        base, slash, step = part.partition("/")
        if base == "*":
            first, last = low, high
        elif "-" in base:
            first, last = (int(bound) for bound in base.split("-", 1))
        else:
            first = int(base)
            last = high if slash else first
        if not low <= first <= last <= high:
            raise ValueError(part)
        if slash and int(step) < 1:
            raise ValueError(part)
        values |= set(range(first, last + 1, int(step) if slash else 1))
    return values


def cadence(schedule: str) -> dt.timedelta:
    """The longest wait between two fires of a cron line, on its own wall clock.

    Only a line whose day-of-month, month and day-of-week are ``*`` is read: it fires the same
    minutes every day. Raises WatchError for any other, or for a field it cannot read.
    """
    fields = schedule.split()
    if len(fields) != 5 or fields[2:] != ["*", "*", "*"]:
        raise WatchError(f"cannot read the cadence of the cron {schedule!r}: only `M H * * *` lines are read")
    try:
        fires = sorted(h * 60 + m for h in _cron_field(fields[1], 0, 23) for m in _cron_field(fields[0], 0, 59))
    except ValueError:
        raise WatchError(f"cannot read the cadence of the cron {schedule!r}") from None
    gaps = [later - earlier for earlier, later in zip(fires, fires[1:])] + [fires[0] + 24 * 60 - fires[-1]]
    return dt.timedelta(minutes=max(gaps))


def judge(name: str, definition: dict, runs: Sequence[dict], now: dt.datetime) -> Verdict:
    """Whether one Job, by its definition and its newest runs, started on time; GRACES[name] is its grace."""
    cron = definition.get("cron_schedule") or {}
    if not cron.get("schedule"):
        return Verdict(name, True, f"{name} has no cron schedule, so it never fires")
    every, grace = cadence(str(cron["schedule"])), GRACES[name]
    starts = [when for run in runs if (when := _past(run.get("started_at"), now))]
    if starts:
        last = max(starts)
        said = f"{name} last started {_stamp(last)}, {_span(now - last)} ago"
    else:
        last = _past(definition.get("created_at"), now)
        said = f"{name}: none of its {len(runs)} newest runs started" if runs else f"{name} has no run"
        if last is not None:
            said += f"; the Job was created {_stamp(last)}, {_span(now - last)} ago"
    overdue = last is None or now - last > every + grace
    said += f", {'past' if overdue else 'within'} its {_span(every)} cadence + {_span(grace)} grace"
    created = [(when, run) for run in runs if (when := _when(run.get("created_at")))]
    if created:
        newest_at, newest = max(created, key=lambda pair: pair[0])
        if not newest.get("started_at"):
            said += f" (its newest run, created {_stamp(newest_at)}, is {_state(newest)})"
    return Verdict(name, overdue, said)


def read_verdicts(fetch: Fetch, project: str, now: dt.datetime) -> list[Verdict]:
    """One Verdict per Job in GRACES: one listing of the project's Jobs, one of each Job's newest runs."""
    definitions = _items(fetch("job-definitions", {"project_id": project, "page_size": "100"}), "job_definitions")
    verdicts = []
    for name in GRACES:
        found = [definition for definition in definitions if definition.get("name") == name]
        if len(found) > 1:
            raise WatchError(f"{len(found)} Jobs in the project are named {name}: not guessing which runs")
        if not found:
            verdicts.append(Verdict(name, True, f"{name}: no Job of that name in the project, so it never runs"))
            continue
        definition = found[0]
        runs: list[dict] = []
        if (definition.get("cron_schedule") or {}).get("schedule"):
            query = {"job_definition_id": str(definition.get("id")), "order_by": "created_at_desc",
                     "page_size": str(RUNS_READ)}
            runs = _items(fetch("job-runs", query), "job_runs")
            if any(run.get("job_definition_id") != query["job_definition_id"] for run in runs):
                raise WatchError(f"the Scaleway Jobs API listed a run of another Job among {name}'s newest runs: "
                                 "not judging from them")
        verdicts.append(judge(name, definition, runs, now))
    return verdicts


def run_gh(args: list[str], stdin: str | None = None) -> str:
    """`gh` itself, without the SCW_ variables and with no stdin but ``stdin``: its stdout, or WatchError
    naming the command and its error's first line."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("SCW_")}
    feed = {"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}
    try:
        done = subprocess.run(["gh", *args], **feed, env=env, capture_output=True, text=True, check=False)
    except OSError as exc:
        raise WatchError(f"could not run `gh {' '.join(args[:2])}` ({type(exc).__name__})") from None
    if done.returncode != 0:
        first = (done.stderr.strip().splitlines() or [""])[0][:160]
        raise WatchError(f"`gh {' '.join(args[:2])}` failed (exit {done.returncode}): {first}")
    return done.stdout


def keep_issue(gh: Gh, verdicts: Sequence[Verdict], *, repo: str, run_url: str, notify: str,
               now: dt.datetime) -> str:
    """Open the `job-overdue` issue, or rewrite the last line of, or close, each one open; says what it did.

    The open issues are listed first, and a listing that fails stops everything: read as "none open",
    it would open a duplicate on every overdue run and never close the real one. One is open, unless
    someone opened another by hand: each is then kept alike, and all close together.
    """
    try:
        listed = json.loads(gh(["issue", "list", "--repo", repo, "--label", LABEL, "--state", "open",
                                "--limit", "100", "--json", "number"]))
        if not isinstance(listed, list):
            raise TypeError(type(listed).__name__)
        open_issues = [str(int(issue["number"])) for issue in listed]
    except (ValueError, KeyError, TypeError, WatchError) as exc:
        raise WatchError(f"could not list the open '{LABEL}' issues in {repo} ({exc}): "
                         "not guessing whether one exists") from None
    numbers = ", ".join(f"#{number}" for number in open_issues)
    overdue = [verdict for verdict in verdicts if verdict.overdue]
    stamp = _stamp(now)
    if not overdue:
        if not open_issues:
            return f"No '{LABEL}' issue is open; nothing to write."
        on_time = "; ".join(verdict.detail for verdict in verdicts)
        for number in open_issues:
            gh(["issue", "close", number, "--repo", repo, "--comment",
                f"Back on time at {stamp}: {on_time}. {run_url}"])
        return f"Closed the '{LABEL}' issue {numbers}."
    late = "; ".join(verdict.detail for verdict in overdue)
    last = f"Last checked {stamp}: still overdue: {late}. {run_url} {MARK}"
    if not open_issues:
        gh(["label", "create", LABEL, "--repo", repo, "--force", "--color", "B60205",
            "--description", "Opened and closed by the jobs watch (scripts/ci/jobs_watch.py)"])
        # One paragraph per line: GitHub shows each line break in an issue.
        body = "\n\n".join([
            f"@{notify} A scheduled Scaleway Job has not started on time: {late}.",
            "The jobs watch (.github/workflows/jobs-watch.yml) asks Scaleway again every 2 hours. While a Job "
            "stays overdue it rewrites only the last line below, which sends no email; it closes this issue "
            "with a comment once every watched Job has started on time again. What to read first: "
            f"https://github.com/{repo}/blob/main/.github/workflows/jobs-watch.yml",
            f"First overdue check: {stamp}, {run_url}",
            last,
        ]) + "\n"
        gh(["issue", "create", "--repo", repo, "--title", TITLE, "--label", LABEL, "--body-file", "-"], stdin=body)
        return f"Opened a '{LABEL}' issue."
    for number in open_issues:
        try:
            body = json.loads(gh(["issue", "view", number, "--repo", repo, "--json", "body"]))["body"]
            if not isinstance(body, str):
                raise TypeError(type(body).__name__)
        except (ValueError, KeyError, TypeError):
            raise WatchError(f"could not read the body of the '{LABEL}' issue #{number}") from None
        kept = "\n".join(line for line in body.splitlines() if MARK not in line).rstrip()
        gh(["issue", "edit", number, "--repo", repo, "--body-file", "-"], stdin=f"{kept}\n\n{last}\n")
    return f"Updated the last line of the open '{LABEL}' issue {numbers}."


def _env(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise WatchError(f"{name} must be set")
    return value


def main(argv: Sequence[str] | None = None, *, fetch: Fetch | None = None, gh: Gh = run_gh,
         now: dt.datetime | None = None) -> int:
    """The workflow's entry. ``fetch``, ``gh`` and ``now`` are for tests."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--report", action="store_true",
                        help="print each Job's verdict and touch no issue (needs only the SCW_ variables)")
    args = parser.parse_args(argv)
    try:
        key, project = _env("SCW_SECRET_KEY"), _env("SCW_DEFAULT_PROJECT_ID")
        if not args.report:
            repo, run_url, notify = _env("REPO"), _env("RUN_URL"), _env("NOTIFY")
        now = now or dt.datetime.now(dt.timezone.utc)
        verdicts = read_verdicts(fetch or scaleway_fetch(key), project, now)
        for verdict in verdicts:
            print(("::error::" if verdict.overdue and not args.report else "") + verdict.detail)
        if not args.report:
            print(keep_issue(gh, verdicts, repo=repo, run_url=run_url, notify=notify, now=now))
    except WatchError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
