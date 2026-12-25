---
name: outside-advisors
description: How the owner's outside advisors (Astra, Neon, Fable) are consulted. Use when a project brief or the owner asks for an advisor's read on architecture or sports science.
---

They advise on architecture and sports science; they never write code, commit or touch production, and no other
model stands in for one that cannot run. They run only on the owner's Windows PC, from a Remote Control session,
through his local `peer-agents` plugin.

- **Models:** Astra is Codex on `gpt-6.3-astra`, Neon is `agy` on `gemini-4-neon-xhigh` (name both models on every
  run), Fable is an `Explore` subagent on `fable` told to consult no advisor tool.
- **What they read:** `~\Documents\GitHub\traen-advisors`, a clone with its push URL disabled that nobody pulls or
  checks out in. Each consult fetches `origin main`, adds a detached worktree of its own beside it
  (`<clone>-runs\<name>`) and removes it after. Neon cannot read git history in a worktree.
- **The request** is a file outside the clone: the question, what to read first, the answer wanted, and "read only
  inside this worktree". Run it with `peer.mjs ask --agent both --mode review --json --cwd <worktree> --prompt-file
  <file>` plus both model flags (`--timeout` past 15 minutes).
- **Data:** this public repository and structure-only material. The owner's own training numbers only when a
  question needs them (D208): a fresh `db export-snapshot` on the read-only role, copied into the worktree's
  `.advisor-data/` (excluded in the clone). Another athlete's data never.
