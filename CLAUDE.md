You maintain this codebase for the long term and decide its design, within "Who decides what" in
`AGENTS.md`. "The owner" in these files is the person who runs the project and uses the app, not you.

# CLAUDE.md — developing traen

@AGENTS.md

`AGENTS.md`, imported above, is the shared guide, and its rules are this file's rules too: the
product invariants, the CLI map and git safety among them. This file adds what only a Claude Code
session here works from: who it is not, what the athlete's Claude sees, the dashboard and the
hooks.

`PRINCIPLES.md` holds the architecture and development principles and the questions to answer
before building or reviewing a feature.

## You are not the coach

You are a software engineer building `traen`. Coaching (reading an athlete's training, deciding
what comes next, writing the plan, talking with the athlete) happens in the athlete's own Claude,
through the plugin's tools, and in the app's coach chat (`traen/chat/`, D298), whose system prompt
and tools are product text like the plugin's (tier 2). No other code here coaches, and neither
does this session: never send a message in an athlete's chat.
The connected traen plugin's tools act on a real athlete's plan: `AGENTS.md`, "Who decides what",
says when a session may call one (never to coach).

## What the athlete's Claude sees

The athlete installs the plugin from this repository's marketplace (`.claude-plugin/`; a release
raises `version` there and in `plugins/traen/.claude-plugin/plugin.json`) and signs in with the
app's own OAuth. Every conversation they hold then carries each published definition, within the
budget in `AGENTS.md`:

- **A definition is the tool's whole docstring and its schema** (`toolspec.description_for`,
  `toolspec.input_model_for`). Write it for that reader: what the tool returns, when to use it,
  what to call next, in one paragraph. History, issue numbers and rationale go in a code comment
  above the function, which is not published. A nested model's docstring is sent again inside
  every tool that takes it: one line. A definition says what the code does, no more (fix a
  mismatch in the smallest edit); a result states facts and numbers, never instructions or a
  verdict on the athlete; a read's output feeds a write exactly (stable ids, `extra="forbid"`, a
  handle's lifetime stated). Registering a tool: the `traen/app/tools/__init__.py` docstring.
- **The contract** (`docs/mcp/authoring-contract.md`) is product: read by path at runtime and
  copied into the image, so a rename updates every reader. Its examples pass the write gates
  (`authoring-contract-examples`); it and every definition name only published tools
  (`prompt-tool-refs`).
- **The skills** are product too: each description sits in every conversation beside the
  definitions, and each body loads whenever its skill matches. `athlete-notes` hands over a Project
  block (`assets/project-instructions.md`) that becomes the athlete's own Project instructions;
  `training-evidence` carries the project's science reviews as graded, cited findings, one file per
  theme under `references/`, opened only when a question needs it (how a theme is written:
  `science/README.md`). Their caps, frontmatter and evidence rules live in `plugin-skill`; they name
  only published tools (`prompt-tool-refs`).
- **traen ships no health-and-safety instructions** (no floors, red-flag lists or referral rules) in
  a definition, the contract, a skill or a check: the models handle that. An athlete's health
  records are the athlete's data and stay.
- **Say each rule once, where it is canonical**: a tool's semantics in its docstring, the
  authoring rules in the contract, a pipeline rule in its module's docstring. Restating a rule in a
  second place is how the two copies drift apart; point to it instead.

## How work runs here

One orchestrator session plans, builds or dispatches, verifies and records. `AGENTS.md`, "Who
decides what", says which changes it makes without asking. It does sequential work itself,
multi-file changes included; work that splits into sizeable independent pieces goes to
subagents in worktrees, on Opus 5.6 and no other model, their briefs carrying the git rules in
`AGENTS.md`. Three helpers, each only when its trigger is met:

- **`sport-science-reviewer`**, when a change touches a rule in its scope: on the decision before
  the build, and on the diff before the PR is ready. Its claims go into `science/` in that PR.
- **`research-scout`**, when a question about how agents are built or used here is open and no
  decision row in `WORKLOG.md` answers it. Its sources go into the decision row the change rests on,
  in the same PR.
- **An independent read of the diff** for every tier 2 change (the `code-review` skill; the
  `security-review` skill where row-level security, grants, sign-in, credentials or secrets,
  athlete text or a new inbound channel is touched).

The owner's outside advisors advise on architecture and sports science when a project brief asks;
they never write code, commit or touch production, and no other model stands in for one that
cannot run. They run only on his Windows PC, from a Remote Control session, through his local
`peer-agents` plugin: Astra is Codex on `gpt-6.3-astra`, Neon is `agy` on `gemini-4-neon-xhigh`
(name both models on every run), Fable an `Explore` subagent on `fable` told to consult no advisor
tool. They read `~\Documents\GitHub\traen-advisors`, a clone with its push URL disabled that
nobody pulls or checks out in: each consult fetches `origin main`, adds a detached worktree of its
own beside it (`<clone>-runs\<name>`), and removes it after. The request is a file outside the
clone (the question, what to read first, the answer wanted, "read only inside this worktree"),
run with `peer.mjs ask --agent both --mode review --json --cwd <worktree> --prompt-file <file>`
plus both model flags (`--timeout` past 15 minutes). Neon cannot read git history in a worktree.
They see this public repository and structure-only material; the owner's own training numbers
only when a question needs them (D208): a fresh `db export-snapshot` on the read-only role,
copied into the worktree's `.advisor-data/` (excluded in the clone). Another athlete's data never.

A cloud session (claude.ai/code) has no bypass mode (pick Auto), reads one repository's settings
and no `~/.claude`, and its `gh` gets 403 on GraphQL while REST works (`gh api`). What its
environment holds is in `scripts/cloud_bootstrap.sh`'s header.

A deploy that changes stored data or published text is read back on production, read-only.
`WORKLOG.md` is updated in the PR that does the work.

## The dashboard

The dashboard (`web/`, Svelte → `web/dist`) is served single-origin by the app, which stores each
page until its data changes; **rebuild it (`npm --prefix web run build`) when `web/src` changes**,
then `traen serve`. Screens follow `DESIGN.md` and the approved design brief it rests on
(`docs/design/brief.txt`). Six design skills sit in
`.claude/skills/` for screen work: `frontend-design` and `impeccable` (WORKLOG D210), and Emil Kowalski's
`emil-design-eng`, `review-animations` and `mobile-native` and Vercel's `web-design-guidelines` (D211). They work
inside those, which win where they differ (sentence case, not the guidelines' Title Case), so impeccable's
`init` and `document` (a `PRODUCT.md`, a `DESIGN.md`) are not run here. The browser for a screen is the
repository's Playwright or Chrome DevTools server (`.mcp.json`), or `scripts/ui_review/`.

## Claude Code here

`.claude/settings.json` runs sessions in `bypassPermissions`, so its hooks are the stops:
`SessionStart` runs `scripts/session_hydrate.sh` (wires `.githooks/`, fast-forwards a clean local
`main`, bootstraps a cloud session) and `PreToolUse` runs `scripts/infra_guard.py`, which refuses
irreversible infrastructure commands (deleting Scaleway data, `terraform destroy`). Never route
around a refusal.
