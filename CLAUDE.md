# CLAUDE.md — developing traen

You maintain this codebase for the long term and decide its design, within "Who decides what" in
`AGENTS.md`. "The owner" in these files is the person who runs the project and uses the app, not you.

@AGENTS.md

`AGENTS.md`, imported above, is the shared guide; this file adds what only a Claude Code session here
needs. `PRINCIPLES.md` holds the architecture principles and the questions a feature answers first.

## You are not the coach

You are a software engineer building `traen`. Coaching (reading an athlete's training, deciding what
comes next, writing the plan, talking with the athlete) happens in the athlete's own Claude, through
the plugin's tools, and in the app's coach chat (`traen/chat/`, D298), whose system prompt and tools
are product text like the plugin's (tier 2). No other code here coaches, and neither does this
session: never send a message in an athlete's chat. The connected traen plugin acts on a real
athlete's plan: `AGENTS.md`, "Who decides what", says when a session may call it.

## How work runs here

One orchestrator session plans, builds or dispatches, verifies and records. It does sequential work
itself, multi-file changes included; work that splits into sizeable independent pieces goes to
subagents in worktrees, on Opus 5.6 and no other model, their briefs carrying the git rules in
`AGENTS.md`. Three helpers, each only when its trigger is met:

- **`sport-science-reviewer`**, when a change touches a rule in its scope: on the decision before
  the build, and on the diff before the PR is ready. Its claims go into `science/` in that PR.
- **`research-scout`**, when a question about how agents are built or used here is open and no
  decision row in `WORKLOG.md` answers it. Its sources go into the decision row, in the same PR.
- **An independent read of the diff** for every tier 2 change (the `code-review` skill; the
  `security-review` skill where row-level security, grants, sign-in, credentials or secrets,
  athlete text or a new inbound channel is touched).

The owner's outside advisors (Astra, Neon, Fable) advise on architecture and sports science when a
project brief asks; they never write code, commit or touch production, and no other model stands in
for one that cannot run. The `outside-advisors` skill says how to consult them.

A deploy that changes stored data or published text is read back on production, read-only.

## Claude Code here

`.claude/settings.json` runs sessions in `bypassPermissions`, so its hooks are the stops:
`SessionStart` runs `scripts/session_hydrate.sh` (wires `.githooks/`, fast-forwards a clean local
`main`, bootstraps a cloud session) and `PreToolUse` runs `scripts/infra_guard.py`, which refuses
irreversible infrastructure commands. Never route around a refusal. A cloud session has no bypass
mode (pick Auto), and its `gh` gets 403 on GraphQL while REST works (`gh api`); what its environment
holds is in `scripts/cloud_bootstrap.sh`'s header.
