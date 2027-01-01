---
paths:
  - "plugins/**/*"
  - ".claude-plugin/**/*"
  - "docs/mcp/**/*"
  - "traen/app/tools/**/*"
  - "traen/app/mcp/**/*"
  - "traen/chat/**/*"
---

# What the athlete's Claude and the coach chat read

The athlete installs the plugin from this repository's marketplace (`.claude-plugin/`) and signs in with
the app's own OAuth. A release raises `version` there and in `plugins/traen/.claude-plugin/plugin.json`.

- `/mcp` publishes exactly `ALL_TOOLS` (`traen/app/tools/__init__.py`, the core 35) and serves one
  document, the Structured Authoring Contract (`docs/mcp/authoring-contract.md`, via
  `read_authoring_contract`). `OPTIONAL_TOOLS` (9) are implemented, tested and unpublished; publishing one
  means moving it alone into `ALL_TOOLS`. Registering a tool: that module's docstring.
- **The definitions are a budget**, sent in every conversation: `mcp-tool-budget` holds them to the caps
  `traen/app/mcp/budget.py` states once (`python -m traen.app.mcp.budget [--optional]` prints the sizes).
- **A released tool or definition reaches Claude late**: Claude keeps a connector's tool list for hours, in new
  chats too. The athlete renews it in claude.ai (Settings, Connectors, traen, "Refresh tools list"). Look for
  the tool in a new session before anything rests on it.
- A call runs as the athlete its token names, inside RLS, bound by every gate a writer meets. Tools take
  and return ISO dates; storage keeps `(iso_week, day)`.
- **A definition is the tool's whole docstring and its schema** (`traen/app/mcp/toolspec.py`). Write it for
  that reader, in one paragraph of full sentences: what the tool returns, when to use it, what it leaves to
  another tool. History and rationale go in a code comment above the function, which is not published. A
  nested model's docstring is sent again inside every tool that takes it: one line.
- A definition says what the code does, no more. A result states facts and numbers, never instructions or a
  verdict on the athlete. A read's output feeds a write exactly (stable ids, `extra="forbid"`, a handle's
  lifetime stated).
- **The contract is product**: read by path at runtime and copied into the image, so a rename updates every
  reader. Its examples pass the write gates (`authoring-contract-examples`); it, the skills and every
  definition name only published tools (`prompt-tool-refs`).
- **The skills are product too**: each description sits in every conversation, each body loads when its skill
  matches. `athlete-notes` hands over a Project block (`assets/project-instructions.md`);
  `training-evidence` carries the science reviews, one file per theme (how a theme is written:
  `science/README.md`). Caps, frontmatter and evidence rules: `plugin-skill`.
- **traen ships no health-and-safety instructions** (no floors, red-flag lists or referral rules) in a
  definition, the contract, a skill or a check: the models handle that. An athlete's health records are the
  athlete's data and stay.
- **Say each rule once, where it is canonical**: a tool's semantics in its docstring, the authoring rules in
  the contract, a pipeline rule in its module's docstring. Point to it instead of restating it.
- **The in-app coach's system prompt is its own text** (`traen/chat/prompt.py`), no longer the skills' bodies: a change
  to how the plan is kept is weighed for both. What both look up when they write a record is in the contract.
- Judge a change by the call record too: which tools Claude actually calls (`tool_calls`,
  `scripts/perf/tool_call_census.py`). Everything a write asks for or answers points at the training dose for
  the athlete's goal and state, not at bookkeeping. **Watch for priming:** what fills most of what Claude
  reads, or comes first, draws its attention, so a change reports its text's share and position.
