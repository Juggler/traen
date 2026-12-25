---
name: old-records
description: "Look up records that left this repository. Use when a comment, a row or a note cites a wiki page, a research/ path, a decision D2 to D240, a finding E-A<n>, or a commit or #n from before 2026-11-28."
---

- **The wiki** (removed 2026-12-11, D241), decisions `D2` to `D240` and agent-design findings `E-A<n>`: `git show
  6627d08a6:wiki/<path>` (`decisions.md`, `agent-patterns.md`; `README.md` there decodes the other labels and the
  short shas comments cite).
- **The research lab** (removed 2026-12-12, D278): `git show fb8819742:research/<path>`.
- **A commit sha or `#n` from before 2026-11-28** is in the private archive this repository was cleaned from: `git
  fetch --depth=1 https://github.com/Juggler/TPAgentLabCC <full sha>`.
- **A landed decision row** (after D240): the shas are listed under "Decisions" in `WORKLOG.md`.
