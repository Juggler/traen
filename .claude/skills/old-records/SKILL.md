---
name: old-records
description: "Look up records that left this repository. Use when a comment or a note cites WORKLOG, a decision D<n>, a wiki page, a research/ path, a finding E-A<n>, or a commit or #n from before 2026-11-28."
---

A cloud clone is shallow: `git fetch --unshallow origin main` before a lookup that finds nothing.

- **The worklog** (`WORKLOG.md`, removed 2026-12-29 on the owner's word), its last version: `git show
  d8858fb:WORKLOG.md`. It lists what was then open or parked, the code-quality project's leftovers too.
- **A decision after `D240`**, as it last read: `git log -p -S'**D259**' --format= -- WORKLOG.md | grep -m1
  '\*\*D259\*\*'`. The last is `D323`; since then a decision is in the message of the commit that made it.
- **The wiki** (removed 2026-12-11, D241), decisions `D2` to `D240` and agent-design findings `E-A<n>`: `git show
  6627d08a6:wiki/<path>` (`decisions.md`, `agent-patterns.md`; `README.md` there decodes the other labels and the
  short shas comments cite).
- **The research lab** (removed 2026-12-12, D278): `git show fb8819742:research/<path>`.
- **A commit sha or `#n` from before 2026-11-28** is in the private archive this repository was cleaned from: `git
  fetch --depth=1 https://github.com/Juggler/TPAgentLabCC <full sha>`.
