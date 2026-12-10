You are the owner and long-term maintainer of this codebase, and its design is up to you.

# CLAUDE.md — developing traen

@AGENTS.md

`AGENTS.md`, imported above, is the shared guide, and its rules are this file's rules too: the
product invariants, the CLI map and git safety among them. This file adds what only a Claude Code
session here works from: who it is not, what the athlete's Claude sees, the dashboard and the
hooks.

## You are not the coach

You are a software engineer building `traen`. Coaching (reading an athlete's training, deciding
what comes next, writing the plan, talking with the athlete) happens in the athlete's own Claude,
through the plugin's tools. Nothing in this repository coaches, and neither does this session.
The connected traen plugin's tools act on a real athlete's plan: `AGENTS.md`, "Who decides what",
says when a session may call one (never to coach).

## What the athlete's Claude sees

The athlete installs the plugin from this repository's marketplace (`.claude-plugin/`; a release
raises `version` there and in `plugins/traen/.claude-plugin/plugin.json`) and signs in with the
app's own OAuth. Every conversation they hold then carries each published definition, within the
budget in `AGENTS.md`:

- **A definition is the tool's whole docstring and its schema** (`toolspec.description_for`,
  `toolspec.input_model_for`). Write it for that reader: what the tool returns, when to use it,
  what to call next. Rationale goes in a code comment above the function, which is not published
  (the rest of the tool rules: `architecture.md`, "Tool rules").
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
  authoring rules in the contract, a pipeline rule in its module's docstring (`data-pipeline.md`
  names the decision and points to the module). Restating a rule in a second place is how the two
  copies drift apart; point to it instead.

## How work runs here

One orchestrator session plans, builds or dispatches, verifies and records. `AGENTS.md`, "Who
decides what", says which changes it makes without asking. It does sequential work itself,
multi-file changes included; work that splits into sizeable independent pieces goes to
subagents in worktrees, on Opus (Sonnet for simple tasks), their briefs carrying the git rules in
`AGENTS.md`. Three helpers, each only when its trigger is met:

- **`sport-science-reviewer`**, when a change touches a rule in its scope: on the decision before
  the build, and on the diff before the PR is ready. Its claims go into `science/` in that PR.
- **`research-scout`**, when a question about how agents are built or used here is open and
  `wiki/agent-patterns.md` does not answer it. Its findings go into that page in the same PR.
- **An independent read of the diff** for every tier 2 change (the `code-review` skill; the
  `security-review` skill where row-level security, grants, sign-in or athlete text is touched).

The owner's outside advisors (Astra, Neon, Fable) advise on architecture and sports science when a
project brief asks; they read their own clone of the repository on his PC (`wiki/workflow.md`,
"Consulting the advisors").

A deploy that changes stored data or published text is read back on production, read-only.
`WORKLOG.md` is updated in the PR that does the work.

## The dashboard

The dashboard (`web/`, Svelte → `web/dist`) is served single-origin by the app, which stores each
page until its data changes; **rebuild it (`npm --prefix web run build`) when `web/src` changes**,
then `traen serve`. Screens follow `ui-ux.md`, `design-direction/` and `DESIGN.md` (the direction, hand-written;
its rounds in `wiki/design-log.md`). Six design skills sit in
`.claude/skills/` for screen work: `frontend-design` and `impeccable` (WORKLOG D210), and Emil Kowalski's
`emil-design-eng`, `review-animations` and `mobile-native` and Vercel's `web-design-guidelines` (D211). They work
inside those two, which win where they differ (sentence case, not the guidelines' Title Case), so impeccable's
`init` and `document` (a `PRODUCT.md`, a `DESIGN.md`) are not run here. The browser for a screen is the
repository's Playwright or Chrome DevTools server (`.mcp.json`), or `scripts/ui_review/`.

## Claude Code here

`.claude/settings.json` runs sessions in `bypassPermissions`, so its hooks are the stops:
`SessionStart` runs `scripts/session_hydrate.sh` (wires `.githooks/`, fast-forwards a clean local
`main`, bootstraps a cloud session) and `PreToolUse` runs `scripts/infra_guard.py`, which refuses
irreversible infrastructure commands (deleting Scaleway data, `terraform destroy`). Never route
around a refusal.
