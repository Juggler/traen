---
name: git-repair
description: Recover from git and CI trouble in this repository. Use when a rebase conflicted, a push closed a pull request, a branch or worktree is to be pruned, or a green pull request does not merge.
---

- **Regroup commits** with `git reset --soft <the merge-base taken right after the rebase>`, never `origin/main`.
- **A conflicted rebase leaves HEAD at the base's tip**, and pushing that closes the pull request. Recover: `git
  rebase --abort`, then `git push --force-with-lease=<branch>:<bad-sha> origin <old-sha>:refs/heads/<branch>`, then
  `gh pr reopen <n>`. (A piped, conflicted rebase once force-pushed a base commit this way.)
- **Merged or not:** a squash breaks ancestry, so ask GitHub (`gh pr list --head <branch> --state all`; in a cloud
  session `gh api "repos/<owner>/<repo>/pulls?head=<owner>:<branch>&state=all"`).
- **Pruning:** read a worktree's status and diff first, and `git bundle create` an unmerged branch. Deleting an
  unmerged remote branch is the owner's call. Before deleting something as obsolete, `git ls-tree origin/main --
  <path>`.
- **CI:** a green run wakes nobody; watch it (`gh run watch <id> --exit-status`) and take the verdict from its log. A
  green pull request stranded by a CI outage: `gh run rerun <id>`. Auto-merge takes a green run only at the commit
  it ran on and only when that commit contains `main`; otherwise it merges `main` in and the new run decides.
