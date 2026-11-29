# Workflow

How work moves through git, pull requests and CI here. The rules are in
[`AGENTS.md`](../AGENTS.md) ("Branch, PR and sync workflow", "Git safety"); this page holds the
mechanics behind them: the tells and the recoveries. The repository squash-merges, many agents
push at once, and `auto-merge.yml` lands a green `claude/*` PR within minutes, so refs move under
you between two commands.

The `gh pr …` recipes below fail in a cloud session (its proxy refuses GraphQL: HTTP 403); `gh run
…` and `gh api` over REST work there, and [cloud sessions](cloud-sessions.md#github) gives the REST
calls for a PR.

## Before the first edit

- **Check both directions**: `git rev-list --count origin/main..HEAD` (commits only you have) and
  `git rev-list --count HEAD..origin/main` (commits you lack) are both 0 before you branch. A PR
  diffs against `origin/main`, so a stray local commit lands in your PR and in its squash. The
  SessionStart hook's line (fast-forwarded, ahead, or already at `origin/main`) describes a clean
  local `main` when the session started, nothing later and no other branch: check again before you
  branch.
- On a checkout other sessions share, run `git branch --show-current` before every commit, and
  treat a modified or untracked file you do not recognise as someone else's work.
- **Before deleting something as obsolete**, run `git ls-tree origin/main -- <path>`: empty output
  means `main` already removed it. The same check keeps you from re-adding what `main` removed.

## Rebasing and regrouping

- Regroup commits with `git reset --soft <the SHA you rebased onto>` (take it from
  `git merge-base HEAD origin/main` right after the rebase), never `origin/main` itself: a fetch
  between the two commands moves it, and the index then holds stale copies of the new commits'
  files as staged reverts. Run `git status --short` after any reset. A staged file you never
  touched is stale content; an empty `git diff <old base> -- <file>` proves it.
- **A conflicted rebase leaves HEAD at the base's tip.** A push from there makes the PR branch
  equal its base; GitHub then closes the PR as having no diff, and a closed PR gets no
  `pull_request` runs, which looks like a dropped CI event. Recover: `git rebase --abort`; put the
  branch back on the old SHA the push printed (`git push --force-with-lease=<branch>:<bad-sha>
  origin <old-sha>:refs/heads/<branch>`); then `gh pr reopen <n>`, because restoring the branch
  does not reopen the PR.
- Merging `origin/main` into an open PR keeps the commits its runs tested; a rebase and its
  force-push replace them. Either way, auto-merge waits for a green run on the new head.

## Merged or not

- **Ancestry lies here.** A squash mints a new commit, so `git merge-base --is-ancestor <branch>
  origin/main` calls every merged branch unmerged. Ask GitHub instead:
  `gh pr list --head <branch> --state all --json number,state,mergedAt`, or over REST
  `gh api "repos/{owner}/{repo}/pulls?head={owner}:<branch>&state=all" --jq '.[].merged_at'`.
  Auto-merge deletes the remote branch, so a local-only `claude/*` branch whose PR merged is
  finished, not unpushed. With no PR, `git rev-list --count origin/main..<branch>` of 0 means
  `main` holds it.
- A directory under `.claude/worktrees/` that `git worktree list` does not name is a scrap, and
  `git -C <dir>` silently answers for the enclosing repository. Compare the two lists before you
  trust git state read there.
- **Rescue before pruning.** Read a worktree's `git status` and diff first (uncommitted work may
  exist nowhere else), and `git bundle create` an unmerged branch before deleting it. An unmerged
  remote branch is listed for the owner; deleting it is the owner's call.

## Stacked PRs

- When a base PR merges and its branch is deleted, GitHub closes the PR stacked on it. Restore the
  base (`git push origin <old tip>:refs/heads/<base>`), `gh pr reopen`, `gh pr edit --base main`,
  then delete the base again.
- The squash cuts the ancestry, so a plain `git merge origin/main` into the next branch conflicts
  on every file that branch developed further. When `git diff --quiet <base tip> origin/main`
  holds (`main` is exactly the merged base) and the base tip is an ancestor of the next branch,
  `git merge -s ours origin/main` keeps the tested tree and records `main` as a parent. If `main`
  moved past the squash, merge for real and let CI run. `git merge-tree --write-tree` dry-runs a
  chain.

## CI events

- **A green run wakes nobody.** A session that must act after a merge or a deploy watches the run
  itself: `gh run watch <id> --exit-status`, started in the background, outlives a tool timeout.
- Take a gate's verdict from its own log (`gh run view <id> --log`: the check list and the test
  count), not from a builder's summary.
- **Auto-merge may add a merge commit to your branch.** A green run tested the PR merged into
  `main` as `main` was when the run started. When `main` has since changed a path the suite reads
  (anything but the `gate` filter's prose exclusions), auto-merge does not merge on that run:
  GitHub merges `main` into the branch, the PR says so, and the new head's own run decides; it
  merges unless `main` moves again (`scripts/ci/verdict_holds.sh` says when a verdict holds). So
  `git pull --no-rebase` before you push to an open PR again: a push rejected as non-fast-forward
  is that commit. Without an `AUTOMERGE_TOKEN` secret the PR is told to merge `main` itself.
- **A green PR that auto-merge left open** says why on itself (two Alembic heads, or a gate verdict
  it could not read), or its run was displaced while it waited behind another merge, and the
  `displaced` job re-runs it after a later one (`scripts/ci/rerun_displaced_merge.sh`). To keep a
  green PR from merging, mark it draft or close it: an auto-merge run cancelled while it waited
  is re-run (one cancelled after its merge job started is not).
- A job cancelled with zero steps after about 15 minutes in the queue never got a runner:
  `gh run rerun <id>`. A billing refusal also shows zero steps, with the billing message in its
  annotation ([operations](operations.md#incident-lessons)).
- The infra guard (`scripts/infra_guard.py`, its docstring) refuses a shell command whose text
  names a refused infrastructure command, a commit message or a heredoc included: write such text
  to a file and pass it with `git commit -F` or `gh pr create --body-file`.

## Orchestrating agents

Who does what, and when each helper runs, is in [`CLAUDE.md`](../CLAUDE.md), "How work runs
here"; every brief carries the git rules in `AGENTS.md`.

- **Never commit or push in a worktree while an agent works there.** `git commit` takes the whole
  index (the agent's staged files too), an agent that regroups with `reset --soft` folds your
  commit into its own, and a push publishes its work in progress. Apply your own edits between
  agents.
- A subagent that stopped (a usage limit, an error) resumes with `SendMessage` to its id and keeps
  its context, commits and uncommitted edits; a fresh agent starts from nothing.
- Read the clock (`date -u`) before writing a time into a log, a PR or a message: an estimate
  drifts by hours over a long session.
- A change to text that states a training rule (a docstring trim, a rewording) is in the
  `sport-science-reviewer`'s scope even when the rule itself does not change (the scope:
  `.claude/agents/sport-science-reviewer.md`).
- Prove a "no behaviour change" refactor yourself: compare each top-level name's AST, docstrings
  stripped, between the two refs. A builder's own proof is a report.
- **Many decisions at once**: give the owner one form, a tick box per decision, each with a
  recommendation and its argument, plus an "accept every recommendation" box. A quality judgement
  the owner would rather not make can go to blind raters: two per item, an adjudicator, and a key
  the raters never see.
