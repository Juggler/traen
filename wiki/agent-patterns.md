# Agent patterns

Dated findings on how agents should be built and used here (the plugin's tools, `/mcp`, the model
calls in `traen/llm`, evals, the orchestration workflow), from current primary sources. Models
know the patterns of months ago, so a design cites an entry here, not a model's memory. The
`research-scout` agent returns entries; the orchestrator adds them in the work package's PR. An
entry is never deleted: a newer source marks it `superseded by E-A…`.

```
### E-A01: <short finding>
- **Finding:** <what the source says, exactly>
- **Source:** <title, publisher, link>; published or updated <date>
- **Checked:** <date>, by <agent>, for <WP or decision>
- **Effect on traen:** <file, tool or rule>; **Status:** current | superseded by E-A…
```

## Findings

### E-A01: Claude Code defers MCP tools by default; the server's levers are instructions and alwaysLoad
- **Finding:** "Only tool names and server instructions load at session start." Modes: unset/true defer all; `auto`/`auto:N` defer at >=10%/N% of context; `false` loads all. `_meta["anthropic/alwaysLoad"]: true` loads a tool upfront; `false` stays deferred for plugin servers (v2.1.285+). Supported on Opus 4 / Sonnet 4 / Haiku 4.5 and later.
- **Source:** "Connect Claude Code to tools via MCP" (section "Scale with MCP tool search"), Anthropic, https://code.claude.com/docs/en/mcp; read 2026-11-10, no date shown
- **Checked:** 2026-11-10, by research-scout, for Cleanup 2 Q1
- **Effect on traen:** `traen/app/mcp/server.py` (no instructions published); budget in `AGENTS.md`; **Status:** current

### E-A02: Description length limits in Claude Code
- **Finding:** Server instructions and upfront tool descriptions are cut at 4,096 chars; tool-search-loaded descriptions at 16,384. Before v2.1.296 the short limit was 2,048.
- **Source:** same page as E-A01, section "Tool search for MCP server authors"; read 2026-11-10
- **Checked:** 2026-11-10, by research-scout, for Cleanup 2 Q3
- **Effect on traen:** `traen/app/mcp/budget.py` caps (verify none exceeds 4,096); **Status:** current

### E-A03: claude.ai connectors have a per-user Tool access setting
- **Finding:** "Tool access" under Connectors: Auto (default) or On demand; On demand suggested at 10+ active connectors. How On demand loads is not described.
- **Source:** "Use connectors to extend Claude's capabilities", Claude Help Center, https://support.claude.com/en/articles/11176164-use-connectors-to-extend-claude-s-capabilities; "Updated this week" on 2026-11-10
- **Checked:** 2026-11-10, by research-scout, for Cleanup 2 Q1
- **Effect on traen:** the character budget stays the guard for Auto users; **Status:** current, its mode list superseded by E-A88

### E-A04: API-side deferral and its limits
- **Finding:** Tool search is stable on Opus 4.5+/Sonnet 4.5+/Haiku 4.5+ (incl. Sonnet 5.5). For MCP connector tools set `defer_loading` on the `mcp_toolset` `default_config` or per tool in `configs`. At least one tool must stay non-deferred; keep 3-5 most used loaded; recommended at 10+ tools or >10k tokens of definitions. Tool selection accuracy degrades past 30-50 tools. Anthropic's own measure: Opus 4.5 79.5% to 88.1% on MCP evals.
- **Source:** "Tool search tool", platform.claude.com, https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-search-tool (read 2026-11-10); "Introducing advanced tool use", Anthropic Engineering, https://www.anthropic.com/engineering/advanced-tool-use, 2025-11-24
- **Checked:** 2026-11-10, by research-scout, for Cleanup 2 Q1
- **Effect on traen:** none for the plugin (the client decides); relevant if traen is ever called through the API connector; **Status:** current

### E-A05: Tool annotations are hints with spec defaults; Anthropic uses them for auto-permissions
- **Finding:** Spec 2025-11-25 schema: `readOnlyHint` default false; `destructiveHint` default true and `idempotentHint` default false, both "meaningful only when readOnlyHint == false"; `openWorldHint` default true. All are hints, untrusted from untrusted servers. `annotations.title` takes precedence over `name` for display. Anthropic's checklist: every tool needs a `title` plus `readOnlyHint: true` (read) or `destructiveHint: true` ("tools that modify or delete data"); "these determine auto-permissions in Claude. Read-only tools can run without per-call confirmation, and destructive tools always prompt." Read and write must be separate tools (no catch-all).
- **Source:** MCP schema.ts 2025-11-25, https://modelcontextprotocol.io/specification/2025-11-25/schema; "Connector pre-submission checklist", claude.com, https://claude.com/docs/connectors/building/review-criteria.md (undated)
- **Checked:** 2026-11-10, by research-scout, for Cleanup 2 Q2
- **Effect on traen:** `tools/__init__.py` `tool_annotations` conforms. Reads also set `destructiveHint: False` (redundant, harmless). Anthropic's wording would mark the additive writes (`log_activity`, `create_check_in`, `declare_threshold`, `sync_now`) destructive; traen deliberately does not (they run without a prompt). Directory rule only; keep, as an owner decision; **Status:** current

### E-A06: outputSchema and structuredContent
- **Finding:** `outputSchema` is optional; if given, servers MUST return conforming `structuredContent`; a tool returning structured content SHOULD also return the JSON as a TextContent block. 2026-07-28 loosens `structuredContent` to any JSON value and schemas to any 2020-12 keywords. Python SDK 1.29.1/1.30.0/2.x kept changing output-schema generation (`$ref` resolution, recursive types), so a schema is a moving dependency.
- **Source:** "Tools", MCP specification 2025-11-25, https://modelcontextprotocol.io/specification/2025-11-25/server/tools; changelog 2026-07-28, https://modelcontextprotocol.io/specification/2026-07-28/changelog; python-sdk Releases, https://github.com/modelcontextprotocol/python-sdk/releases (read 2026-11-10)
- **Checked:** 2026-11-10, by research-scout, for Cleanup 2 Q2
- **Effect on traen:** `server.py` returns `TextContent` only, no schema: valid. Adopting `outputSchema` adds definition characters per tool (client-side cost unverified); recommend not adopting; **Status:** current

### E-A07: MCP spec 2026-07-28 is stateless
- **Finding:** Sessions and `Mcp-Session-Id` removed; no `initialize`; `server/discover` MUST be implemented; `subscriptions/listen` carries `toolsListChanged`; `ttlMs` and `cacheScope` required on `tools/list`; tools SHOULD be returned in deterministic order; DCR deprecated for Client ID Metadata Documents; Roots/Sampling/Logging deprecated.
- **Source:** "Key Changes", MCP specification 2026-07-28, https://modelcontextprotocol.io/specification/2026-07-28/changelog; read 2026-11-10 (revision dated 2026-07-28)
- **Checked:** 2026-11-10, by research-scout, for Cleanup 2 Q4
- **Effect on traen:** the stateless design already fits; it uses none of the deprecated features; **Status:** current

### E-A08: Python SDK 2.x; 1.x is security-only
- **Finding:** v2.0.0 (2026-07-28) implements 2026-07-28 and still serves earlier revisions; v1.x "will only receive security fixes"; latest v2.3.0 (2026-10-02). 2.x breaking changes include `FastMCP` becoming `MCPServer`, Streamable HTTP bodies over 4 MiB rejected, `scopes=` renamed `scope=`. A migration guide lists them all.
- **Source:** python-sdk Releases, https://github.com/modelcontextprotocol/python-sdk/releases; read 2026-11-10
- **Checked:** 2026-11-10, by research-scout, for Cleanup 2 Q2/Q4
- **Effect on traen:** `pyproject.toml` `mcp>=1.28.1,<2` (lock 1.28.1) and the lowlevel `Server`, `StreamableHTTPSessionManager`, auth middleware in `traen/app/mcp/`; a migration is its own work package; **Status:** current

### E-A09: Anthropic's guidance on writing tools
- **Finding:** Describe a tool as to a new hire; unambiguous parameter names; namespace related tools; few thoughtful tools over many overlapping ones; return high-signal output (names over UUIDs; optional concise/detailed); paginate or truncate with guidance; errors must be actionable. Connector review: describe what the tool does and do not tell Claude how to behave; descriptions must match behavior; reject text that interferes with calling other tools.
- **Source:** "Writing effective tools for agents", Anthropic Engineering, https://www.anthropic.com/engineering/writing-tools-for-agents, 2025-09-11; review-criteria page above
- **Checked:** 2026-11-10, by research-scout, for Cleanup 2 Q3
- **Effect on traen:** no conflict with the whole-docstring rule, the rationale-in-comment rule or the per-tool caps (no Anthropic character cap exists beyond E-A02). "What to call next" naming only traen's own tools is within scope; **Status:** current

### E-A10: Result size limits
- **Finding:** claude.ai/Desktop ~150,000 chars per result; Claude Code warns above 10,000 tokens, caps at 25,000 tokens, and saves any result over 50,000 chars to a file unless the tool sets `_meta["anthropic/maxResultSizeChars"]` (ceiling 500,000).
- **Source:** "Build an MCP server for Claude", https://claude.com/docs/connectors/building/index.md; Claude Code MCP docs (E-A01), section "MCP output limits"; read 2026-11-10
- **Checked:** 2026-11-10, by research-scout, for Cleanup 2 Q4
- **Effect on traen:** `traen/app/tools/overview.py` max 50,000 chars sits at the Claude Code file-save line; **Status:** current

### E-A11: Plugins reach claude.ai chat through the account, and their skills load on every Chat surface
- **Finding:** Install routes are Customize > Plugins: Discover; Add > Add marketplace (GitHub or GitHub Enterprise repos, public GitLab and Bitbucket; a private GitHub repo needs the Claude GitHub App); Add > Upload plugin (`.zip` or `.plugin` holding one `.claude-plugin/plugin.json`). Skills "Load" in Chat (web, desktop, mobile); agents and hooks are ignored; a top-level `bin/` stops the install. Limits: 25 self-added marketplaces; 5,000 files and 200 MB per plugin. "The plugin's skills load whether or not you connect anything." To test: upload and "ask Claude which skills it has from plugins." The build page recommends pairing a connector with a skill.
- **Source:** "Plugins", "Plugin feature support across platforms", "Plugin structure and testing", https://claude.com/docs/plugins/overview, /platform-support, /build; read 2026-11-12, no date shown
- **Checked:** 2026-11-12, by research-scout, for the athlete-memory canaries
- **Effect on traen:** `plugins/traen/` may ship `skills/`; `mcp-surface` must change with it. No source says whether a plugin skill loads in a Project's chats; **Status:** current

### E-A12: A skill needs a paid plan with code execution, and only its description sits in context
- **Finding:** Skills are on Pro, Max, Ultra, Team and Enterprise, and "Code execution and file creation must be on". Claude "sees each skill's name and one-line description", reads SKILL.md "when your request matches", other files only when needed. Description at most 1,024 characters. Instructions meant for every conversation belong in preferences or project instructions. To verify: "review Claude's thinking to confirm it's loading the skill". A skill zip holds `<name>/SKILL.md`.
- **Source:** "Skills overview", "Create custom skills", https://claude.com/docs/skills/overview, /skills/how-to; read 2026-11-12, no date shown
- **Checked:** 2026-11-12, by research-scout, for the athlete-memory canaries
- **Effect on traen:** the canary's token goes in the body only; the description cap (`plugin-skill`) fits within 1,024; **Status:** current

### E-A13: Project instructions apply to all of a Project's chats; mobile is not stated
- **Finding:** "Claude will use these instructions for all the chats within the project." / "These instructions only apply to chats within that project." Neither page mentions mobile.
- **Source:** Help Center 9519177 and 10185728; https://claude.com/docs/skills/overview; read 2026-11-12 (the help-centre pages through a summariser: only the quoted strings count as exact)
- **Checked:** 2026-11-12, by research-scout, for the athlete-memory canaries
- **Effect on traen:** `plugins/traen/skills/athlete-notes/assets/project-instructions.md`; **Status:** current

### E-A14: Remote connectors, Claude Docs and Cowork features work on mobile; exports run only from web or desktop
- **Finding:** "Claude mobile app: remote connectors". A connector is turned on per chat under + > Connectors, with Allow once or Always allow per tool. Docs are on iOS and Android (view and edit, no sharing changes). Skills, plugins, connectors and projects are marked available on mobile. An export comes from Settings > Privacy on web or desktop only; whether tool calls or results are in it is not stated.
- **Source:** https://claude.com/docs/connectors/getting-started; Help Center 16923645, 15520349, 9450526; read 2026-11-12, no date shown
- **Checked:** 2026-11-12, by research-scout, for the athlete-memory canaries
- **Effect on traen:** none; the basis for the canary's mobile arm; **Status:** current

### E-A15: Claude Docs is a first-party connector; its read shape is undocumented
- **Finding:** On accounts where Claude Docs is available, `/mcp` lists `claude.ai Claude Docs` with no setup. Docs launched 2026-09-16, on every plan; a doc "can have more than one tab". No primary page states the connector's tools, per-tab reads, the result format or a size limit, nor how a claude.ai chat shows a tool call's arguments or result.
- **Source:** https://code.claude.com/docs/en/mcp and /artifacts; Help Center 16923645; release notes 12138966; read 2026-11-12, no date shown
- **Checked:** 2026-11-12, by research-scout, for the athlete-memory canaries
- **Effect on traen:** the card budget ("under 8,000 read") rests only on the lead's Claude Code observation until a canary measures it; **Status:** current

### E-A16: Opus 5.5 on the API: id, limits, prices and effort
- **Finding:** Id `claude-opus-5-5`; 1M context; 128K output; input $4, 5-minute cache write $5, 1-hour write $8, cache read $0.20, output $20 per MTok; batch 50 % off; adaptive thinking always on; effort low to max, default medium, via `output_config.effort`; minimum cacheable prompt 512 tokens; about 2.5 characters per token.
- **Source:** platform.claude.com/docs/en/models/opus-5-5/overview, /about-claude/pricing, /build-with-claude/effort, /models/overview; read 2026-11-12
- **Checked:** 2026-11-12, by research-scout, for the WP35 probe
- **Effect on traen:** `traen/llm/models.py` has no Opus 5.5 entry; `traen/llm/pricing.py`'s `_anthropic` takes the cache-read share per card (10 % unless a card sets it); the Sonnet 5 card is at the page's $2/$10 since 2026-11-21 (`ANTHROPIC_SONNET_5_REVISION`); **Status:** current

### E-A17: claude.ai's effort selector
- **Finding:** Low, Medium, High, Extra high, Max; the mapping to the API is not stated (Max to `max` is inference).
- **Source:** Help Center 8664678; read 2026-11-12 through a summariser
- **Checked:** 2026-11-12, by research-scout, for the WP35 probe
- **Effect on traen:** the probe ran the API at effort `max`; **Status:** current

### E-A18: The claude.ai system prompt is published per model, without its tool sections
- **Finding:** "These system prompt updates do not apply to the Claude API."
- **Source:** platform.claude.com/docs/en/release-notes/system-prompts; read 2026-11-12
- **Checked:** 2026-11-12, by research-scout, for the WP35 probe
- **Effect on traen:** a run outside claude.ai can use the published prompt but not the product's tool, skill, connector and memory sections; **Status:** current

### E-A19: Skills on the Messages API
- **Finding:** `container.skills` with `{type:"custom", skill_id, version}` plus `code_execution_20250825`; metadata in the system prompt, body loaded when needed; 20 skills a request; GA; changing the list breaks the cache; mixing with client tools is not stated.
- **Source:** platform.claude.com/docs/en/build-with-claude/skills-guide, /agents-and-tools/agent-skills/overview; read 2026-11-12
- **Checked:** 2026-11-12, by research-scout, for the WP35 probe
- **Effect on traen:** the probe attached the skill this way; that claude.ai uses the same mechanism is inference; **Status:** current

### E-A20: The MCP connector cannot capture writes
- **Finding:** Public HTTP servers only; the API runs the call.
- **Source:** platform.claude.com/docs/en/agents-and-tools/mcp-connector (beta `mcp-client-2026-09-15`); read 2026-11-12
- **Checked:** 2026-11-12, by research-scout, for the WP35 probe
- **Effect on traen:** a probe that must see every write runs traen's tools as client tools; **Status:** current

### E-A21: The Agent SDK and `claude -p` add Claude Code context
- **Finding:** Reminders, default setting sources, tool search on by default; `--bare`, `--plugin-dir`, `--strict-mcp-config` exist; a `PreToolUse` hook can deny a call.
- **Source:** code.claude.com/docs/en/agent-sdk/…, /cli-reference; read 2026-11-12
- **Checked:** 2026-11-12, by research-scout, for the WP35 probe
- **Effect on traen:** a fallback route for a probe, not the first choice; **Status:** current

### E-A22: Managed Agents keep transcripts at Anthropic
- **Finding:** Client-run custom tools, but transcripts persist at Anthropic until deleted; not eligible for ZDR.
- **Source:** platform.claude.com/docs/en/managed-agents/overview, /tools; read 2026-11-12
- **Checked:** 2026-11-12, by research-scout, for the WP35 probe
- **Effect on traen:** not used for runs on an athlete's data; **Status:** current

### E-A23: Anthropic's guidance on grading agents
- **Finding:** Code graders are fast and brittle; model graders need calibration, one dimension per judge, and may answer "Unknown"; read the transcripts; run multiple trials from a clean environment; grade the outcome over the path.
- **Source:** "Demystifying evals for AI agents", Anthropic Engineering, 2026-01-09 (through a summariser; only the quotes are exact)
- **Checked:** 2026-11-12, by research-scout, for the WP35 probe
- **Effect on traen:** the probe counted with code and used a blind model judge for one dimension only; **Status:** current

### E-A24: A plugin's skills are found from `skills/<name>/SKILL.md` without a manifest field
- **Finding:** "A skill is a `SKILL.md` file in its own folder under `skills/`, and the folder name matches the skill's `name` field." The `skills` manifest key "Adds to the default `skills/` scan". Only `name` is required in `plugin.json`. A skill folder may hold `references/` ("documentation Claude reads when needed"), `assets/` ("templates, images, and data files") and `scripts/`. Limits per plugin: 5,000 files and 200 MB. A top-level `bin/` blocks the install.
- **Source:** "Plugin structure and testing", https://claude.com/docs/plugins/build; "Plugin manifest reference", https://code.claude.com/docs/en/plugins/manifest-reference; "Install plugins", https://claude.com/docs/cowork/guide/plugins; all undated, read 2026-11-13
- **Checked:** 2026-11-13, by research-scout, for WP35 package 1
- **Effect on traen:** no `skills` key in `plugin.json` and no `strict` in `marketplace.json`; `mcp-surface` allows `skills/athlete-notes/`; **Status:** current

### E-A25: Frontmatter rules for skills outside Claude Code
- **Finding:** `name`: 1 to 64 characters, lowercase letters, digits and hyphens; no leading, trailing or doubled hyphen; must match the folder; must not contain "anthropic" or "claude". `description`: 1 to 1,024 characters, no XML tags. claude.ai uploads and the Skills API accept only `name`, `description`, `license`, `compatibility`, `metadata` and `allowed-tools`; any other field is a hard error. Guidance: body "< 5000 tokens recommended", "under 500 lines". Help Center 12512198 ("Updated over 2 weeks ago") still says the description is "200 characters maximum" and lists a `dependencies` field; that conflicts with the newer docs, and the canary's 267-character plugin description was accepted.
- **Source:** https://agentskills.io/specification; https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview; https://code.claude.com/docs/en/skills ("Using skill frontmatter outside Claude Code"); https://support.claude.com/en/articles/12512198-creating-custom-skills; read 2026-11-13
- **Checked:** 2026-11-13, by research-scout, for WP35 package 1
- **Effect on traen:** the shipped frontmatter passes; `plugin-skill` holds the name rule and caps the description at 300 characters; **Status:** current

### E-A26: In claude.ai, files beside SKILL.md are opened in the sandbox only when Claude decides to
- **Finding:** "Claude reads all of `SKILL.md` every time the skill loads"; Claude opens a separate file "only when a step calls for it". "In chat on claude.ai, the skill's whole folder, scripts included, is copied into the code execution sandbox", so paths should be relative to SKILL.md. On the API, Claude reads both SKILL.md and the referenced files "using bash". Skills "run in Claude's code sandbox, so Code execution and file creation must be on". No source describes what happens on a surface or plan without the sandbox, or whether the claude.ai mobile apps read assets.
- **Source:** https://claude.com/docs/skills/how-to; https://claude.com/docs/skills/overview; the platform agent-skills overview; read 2026-11-13, undated
- **Checked:** 2026-11-13, by research-scout, for WP35 package 1
- **Effect on traen:** a must-apply rule belongs in the body, not in a file beside it: the skill's record rules are in `SKILL.md`'s body; **Status:** current

### E-A27: Updates for a marketplace plugin in claude.ai
- **Finding:** "After a new version syncs from the source, you get it on your account automatically, with nothing to accept." For a marketplace you added yourself: select **Check for updates**, or turn on **Sync automatically** (github.com only). An uploaded zip has no source to update from. In Claude Code, the `plugin.json` version comes before the marketplace entry's, and an unchanged version means no update; for a marketplace hosted on claude.ai, Claude Code does not read the manifest's `version`. The docs now advise against setting `version` in both `plugin.json` and the marketplace entry. No claude.ai page says how a new version is detected, how long it takes, or what happens to an open conversation.
- **Source:** https://claude.com/docs/plugins/overview; https://claude.com/docs/cowork/guide/plugins; https://code.claude.com/docs/en/plugins/loading and /host-marketplace; read 2026-11-13
- **Checked:** 2026-11-13, by research-scout, for WP35 package 1
- **Effect on traen:** raise `version` and select Check for updates; don't assume Claude Code's version rules hold in claude.ai. Both version fields stay, equal, because `mcp-surface` requires them equal; **Status:** current

### E-A28: Rules meant for every conversation still belong in Project instructions
- **Finding:** "Instructions for every conversation: put those in your personal preferences or project instructions rather than a skill, which loads only when a task matches." Projects: "Background knowledge that's always loaded in that project's chats." Before a skill loads, only its name and description are in context: about 100 tokens per skill. claude.ai publishes no limit on the number of skills or on the total length of descriptions.
- **Source:** https://claude.com/docs/skills/how-to and /skills/overview; read 2026-11-13
- **Checked:** 2026-11-13, by research-scout, for WP35 package 1
- **Effect on traen:** confirms `assets/project-instructions.md`; **Status:** current (re-confirms E-A12)

### E-A29: The harness read the floor asset in every B and C run; claude.ai is unmeasured
- **Finding:** In the API harness (Messages API with code execution, max effort), a `bash_code_execution` or `view` call named `safety-floor.md` in 6 of 6 runs: B-pilot, B2, B3, C1, C2 and C3. No claude.ai chat has read a plugin skill's asset: the canary skill had no assets, and the phone was not run.
- **Source:** the probe's run records (local, outside git); read 2026-11-13
- **Checked:** 2026-11-13, by research-scout, for WP35 package 1
- **Effect on traen:** weak evidence for keeping the floor as a file; the harness differs from claude.ai, and the floor shipped in the body (E-A26); **Status:** current

### E-A30: Backstage entity model: a stable name, typed paired relations, a free lifecycle field
- **Finding:** `metadata.name` is 1–63 characters of `[a-zA-Z0-9]` separated by `-_.`, unique per kind within a namespace; the generated `uid` must not be an external reference. Relations come in inverse pairs (`ownedBy`/`ownerOf`, `dependsOn`/`dependencyOf`, `parentOf`/`childOf`, `partOf`/`hasPart`, …). A component's `spec.lifecycle` is required; `experimental`, `production`, `deprecated` are well known, any value is accepted and organisations define their own.
- **Source:** https://backstage.io/docs/features/software-catalog/descriptor-format and /well-known-relations (no date beyond a 2026 copyright); read 2026-11-15
- **Checked:** 2026-11-15, by research-scout, for the product wiki
- **Effect on traen:** a product-wiki page has a stable slug ID; typed links are declared in one direction and the inverse is derived; **Status:** current

### E-A31: MADR 4.0.0 puts decision status in front matter and marks supersession in `status`
- **Finding:** optional front matter `status` (proposed, rejected, accepted, deprecated, "superseded by ADR-NNNN"), `date`, `decision-makers`, `consulted`, `informed`. 4.0.0 is dated 2024-09-17. Superseding is a status string, not a typed field.
- **Source:** https://adr.github.io/madr/; read 2026-11-15
- **Checked:** 2026-11-15, by research-scout, for the product wiki
- **Effect on traen:** none now: the product map's decision pages, which took this status set and a typed `supersedes` link, went in round 2's item 25 (a decision is a row of `wiki/decisions.md`); **Status:** current

### E-A32: Kiro and OpenSpec keep acceptance criteria as WHEN/THEN text beside the spec
- **Finding:** Kiro: `requirements.md`, `design.md`, `tasks.md` per feature, criteria in EARS ("WHEN … THE SYSTEM SHALL …"); page updated 2026-09-25. OpenSpec: live specs in `openspec/specs/`, changes in `openspec/changes/<name>/`, archived when done; requirements as headings with WHEN/THEN scenarios.
- **Source:** https://kiro.dev/docs/specs/feature-specs/requirements-first/; https://github.com/Fission-AI/OpenSpec (no version or date shown); read 2026-11-15
- **Checked:** 2026-11-15, by research-scout, for the product wiki
- **Effect on traen:** criteria are WHEN/THEN lines; neither tool links a criterion to a check, which the product wiki's `verified:` line does; **Status:** current

### E-A33: Spec-anchored is the unsolved level
- **Finding:** Böckeler defines spec-first, spec-anchored and spec-as-source and says the maintenance strategy over time is "left vague or totally open"; Spec Kit's files were "very verbose and tedious to review".
- **Source:** "Spec-Driven Development: Kiro, Spec Kit, and Tessl", martinfowler.com, 2025-10-15
- **Checked:** 2026-11-15, by research-scout, for the product wiki
- **Effect on traen:** pages stay short and reviewable, with caps the check enforces; **Status:** current

### E-A34: Stale specs are the reported main risk; traceability holds only if the build checks it
- **Finding:** secondary write-ups report agents acting confidently on stale specs; proposed mitigations are CI-checked spec–test–code links (none validated with outcome data). Sphinx-Needs and StrictDoc fail the build on a broken link; ReqToCode (arXiv 2603.13999, preprint, 2026-03-14) makes requirements code elements tests reference.
- **Source:** https://arxiv.org/abs/2603.13999; https://x-as-code.useblocks.com/; https://strictdoc.readthedocs.io; secondary write-ups found by search; read 2026-11-15
- **Checked:** 2026-11-15, by research-scout, for the product wiki
- **Effect on traen:** "verified" is computed from a resolving test or check ID, never written by hand. The owner chose that a broken link shows as broken and never fails the gate (2026-11-15); **Status:** current

### E-A35: Schema association, progressive disclosure, and tree accessibility
- **Finding:** yaml-language-server takes a schema from a modeline or a `yaml.schemas` glob (YAML files, not Markdown front matter). Agent Skills load names and descriptions first and bodies on match. The W3C APG Tree View pattern uses `tree`, `treeitem`, `group`, `aria-expanded`, arrow keys, Home/End and type-ahead.
- **Source:** https://github.com/redhat-developer/yaml-language-server; https://agentskills.io/specification; https://www.w3.org/WAI/ARIA/apg/patterns/treeview/; read 2026-11-15
- **Checked:** 2026-11-15, by research-scout, for the product wiki
- **Effect on traen:** no JSON Schema for the wiki (it would not validate front matter in Markdown); the viewer's tree follows the APG pattern; **Status:** current

### E-A36: Poka-yoke tools: change the interface so the mistake is hard to make
- **Finding:** "Poka-yoke your tools. Change the arguments so that it is harder to make mistakes." For SWE-bench, Anthropic required absolute filepaths after the model made errors with relative ones. No source read compares a read's output shape with a write's input shape; applying this to them is the scout's inference.
- **Source:** "Building effective agents", Anthropic, https://www.anthropic.com/engineering/building-effective-agents; published 2024-12-19 (read through a summariser; only the quotes are exact)
- **Checked:** 2026-11-16, by research-scout, for WP37 (a plan read is exactly a write item)
- **Effect on traen:** `plan_session` and `plan_week(full=true)` return exactly a `put_sessions` item, rather than a definition telling Claude which fields to drop; **Status:** current

### E-A37: Return only what the next step needs, with stable ids; enforce inputs with strict models
- **Finding:** define-tools: return "semantic, stable identifiers… and include only the fields Claude needs to reason about its next step." Writing-tools: "clearly describing (and enforcing with strict data models) expected inputs and outputs"; ids are returned so they can "trigger downstream tool calls".
- **Source:** "Define tools", https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools (undated); "Writing effective tools for agents", Anthropic, 2025-09-11 (read through a summariser; only the quotes are exact)
- **Checked:** 2026-11-16, by research-scout, for WP37
- **Effect on traen:** `SessionPut` keeps `extra="forbid"`; the reads drop the redundant `session_id` and `date` (the YAML holds `id` and `day`); **Status:** current

### E-A38: Input validation failures are tool execution errors for self-correction
- **Finding:** in both the 2025-11-25 and 2026-07-28 revisions, input validation errors go in a result with `isError: true` and "contain actionable feedback that language models can use to self-correct and retry". Errors are for recovering from a mistake, not for preventing one.
- **Source:** MCP specification, "Tools", https://modelcontextprotocol.io/specification/2026-07-28/server/tools; revision 2026-07-28
- **Checked:** 2026-11-16, by research-scout, for WP37
- **Effect on traen:** `traen/app/mcp/toolspec.py` conforms: invalid arguments come back as an error result naming each refused field, before the tool runs; **Status:** current

### E-A39: Stateful handles should be opaque (non-normative)
- **Finding:** "Handles that encode internal structure invite parsing or guessing; opaque identifiers do not." An expired or unknown handle should return a tool execution error that says so.
- **Source:** same page as E-A38, "Stateful Tools" (non-normative); revision 2026-07-28
- **Checked:** 2026-11-16, by research-scout, for WP37
- **Effect on traen:** the `base_revision` token (`s:<id>@<n>`, `traen/plan/revision.py`) encodes structure; no change proposed; **Status:** current

### E-A40: Define-tools lists what a description holds; it sets no order and no character cap
- **Finding:** a description says "What the tool does / When it should be used (and when it shouldn't) / What each parameter means… / Any important caveats or limitations, such as what information the tool does not return if the tool name is unclear", aiming at "at least 3–4 sentences for each tool description". The good example ends with what the tool does not do: "It will not provide any other information about the stock or company." The page sets no order for these parts and no character limit.
- **Source:** "Define tools", "Best practices for tool definitions", https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools (read as full page text; no date shown)
- **Checked:** 2026-11-16, by research-scout, for the finish list (F17, F36a, F36b)
- **Effect on traen:** the 400-character cap (`traen/app/mcp/budget.py`) comes before any sentence count; under it, what the tool returns comes first, then when to use it, and a limit goes in only where a reader would otherwise assume the opposite (`plan_week`'s full form); **Status:** current

### E-A41: The directory review treats accuracy as a must; completeness is never a review criterion
- **Finding:** "Each tool description should state precisely what the tool does and when to invoke it. The description must match the tool's actual behavior." No criterion requires a description to be complete. This re-confirms E-A09.
- **Source:** "Connector pre-submission checklist", "Write narrow, accurate descriptions", https://claude.com/docs/connectors/building/review-criteria.md (read as full page text; undated)
- **Checked:** 2026-11-16, by research-scout, for F36a and F36b
- **Effect on traen:** "the only way" (`record_session_report`) and "one fixed scale" (`athlete_overview`, reworded in WP42) are claims about behaviour the code contradicts: defects under this criterion, which an omission is not; **Status:** current

### E-A42: Accuracy smells hurt tool selection more than missing information (one preprint, selection only)
- **Finding:** a mutation study changes one description dimension at a time, holding the code fixed, over 1,000 queries. Tool selection with and without each dimension: functionality +11.6 points, accuracy +8.8 (both p < 0.001), information completeness +5.9 (p < 0.01), conciseness +1.5 (p < 0.05). Accuracy is "semantic alignment between the natural language description and the underlying code implementation". Caveats: it measures selection among competing servers, not correct use; the paper does not clearly say how the "without" variants were built; the last 9k characters of the paper were not read.
- **Source:** Wang et al., "From Docs to Descriptions: Smell-Aware Evaluation of MCP Server Descriptions", arXiv 2602.18914v1, 2026-02-21 (preprint; abstract and HTML read through a summariser; only the quotes are exact)
- **Checked:** 2026-11-16, by research-scout, for F36a and F36b
- **Effect on traen:** weak support for fixing a false claim ahead of adding a missing one; **Status:** current

### E-A43: Rewriting descriptions helps on average but is not free
- **Finding:** "97.1% of the analyzed tool descriptions contain at least one smell". Rewriting all components "improves task success rates by a median of 5.85 percentage points", "increases the number of execution steps by 67.46%" and makes results worse in 16.67% of cases. Compact variants "often preserve behavioral reliability".
- **Source:** Hasan et al., "Model Context Protocol (MCP) Tool Descriptions Are Smelly!", arXiv 2602.14878, v1 2026-02-16, v3 2026-05-31 (preprint; abstract read through a summariser; only the quotes are exact)
- **Checked:** 2026-11-16, by research-scout, for the finish list
- **Effect on traen:** supports a minimal change of one sentence each (F17, F36a, F36b) over a broad rewrite of the definitions; **Status:** current

### E-A44: Relevant facts are found best at the start or end of a long context (a long-prompt finding)
- **Finding:** "performance is often highest when relevant information occurs at the beginning or end of the input context" and "significantly degrades when models must access relevant information in the middle". Anthropic's prompting guide, for inputs of 20k+ tokens, puts data at the top and the query at the end ("up to 30 percent"). Neither source is about the order of keys in a short tool result.
- **Source:** Liu et al., "Lost in the Middle", arXiv 2307.03172, TACL, v3 2023-11-20 (abstract through a summariser); "Prompting best practices", "Long context prompting", https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices (read 2026-11-16; no date shown)
- **Checked:** 2026-11-16, by research-scout, for W7
- **Effect on traen:** `list_interactions`' `flags` (`traen/schemas/interactions.py`) sat at the end, which these sources rate as well as the start; they neither require nor rule out moving it first, which rests on the science pre-review instead; **Status:** current

### E-A45: The skill guide's Template pattern sets strictness only; it says nothing on unfilled slots, and asks for fully qualified MCP tool names
- **Finding:** "Provide templates for output format. Match the level of strictness to your needs" (a strict form "ALWAYS use this exact template structure", and a flexible one). Its examples use `[Analysis Title]` slots, and no text says what to do with a slot left unfilled. The same page says: "If your Skill uses MCP… tools, always use fully qualified tool names" (`ServerName:tool_name`). The prompting guide's "Never use placeholders or guess missing parameters" is about the arguments of a tool call, not about a template handed to a user.
- **Source:** "Skill authoring best practices", https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices. Read 2026-11-16 as full page text; no date shown. Also the prompting guide in E-A44.
- **Checked:** 2026-11-16, by research-scout, for W8c
- **Effect on traen:** `plugins/traen/skills/athlete-notes/SKILL.md` and `assets/project-instructions.md` (no template slot since plugin 3.0.0). The tool names in both are bare (unresolved: what "ServerName" is in claude.ai for a plugin's server). **Status:** current

### E-A46: Haiku 5.5 is the classification tier; thinking can be disabled at high effort or below
- **Finding:** Released 2026-10-07, "for high-volume, latency-sensitive tasks such as classification, extraction, and routing"; $0.10 / $0.50 per MTok up to 100k input; minimum cacheable prompt 512 tokens. Per-model thinking table: `"disabled"` gives "Thinking off at `high` effort or below" on Haiku 5.5 and a 400 error on Opus 5.5 and Sonnet 5.5.
- **Source:** Models overview, Haiku 5.5 overview, Pricing and Thinking pages, platform.claude.com; undated except the release date. Table rows and prices read verbatim; the prompt-caching page read through a summariser, first 100k characters only.
- **Checked:** 2026-11-16, by research-scout, for WP45
- **Effect on traen:** the shoe pick's model (`shoe_pick_model = anthropic:claude-haiku-5-5`), run with adaptive thinking at effort `high`, not disabled (E-A77); registered in `models.py` and carded in `pricing.py` at 0.10 / 0.50 under its own revision; **Status:** current

### E-A47: When a model beats other classifiers (Anthropic)
- **Finding:** Use an LLM "instead of traditional ML" when labelled data is limited, classes change, inputs are unstructured, "classes are defined by conditions rather than examples", or edge cases matter. Target "at least 80 percent accuracy" on edge cases. "Claude Haiku 5.5 … at `low` effort … handles simple, high-volume requests such as classification." The guide compares with ML, not with a rule table.
- **Source:** "Ticket routing", https://platform.claude.com/docs/en/about-claude/use-case-guides/ticket-routing; undated; quoted lines read verbatim. Also "Building effective agents", Anthropic, 2024-12-19, through a summariser: "finding the simplest solution possible".
- **Checked:** 2026-11-16, by research-scout, for WP45
- **Effect on traen:** WP45's trade-off sentence; the eval scores a rule baseline; **Status:** current

### E-A48: Structured outputs: enums, letter case, schema caching, refusals
- **Finding:** `enum` of strings is supported. "Structured outputs don't guarantee the capitalization of string `enum` … values." Schemas compile to grammars "cached for 24 hours from last use"; a new schema structure means a new compile. "Do not include PHI in … `enum` values." A refusal (`stop_reason: "refusal"`, billed) or `max_tokens` can produce output that does not match the schema. A reasoning-style property "might lead to a `reasoning_extraction` refusal. Ask for a short explanation instead." Limits: 24 optional parameters, 16 union-typed parameters.
- **Source:** "Structured outputs", https://platform.claude.com/docs/en/build-with-claude/structured-outputs; undated. Tail of the page read verbatim; the rest through a summariser.
- **Checked:** 2026-11-16, by research-scout, for WP45
- **Effect on traen:** the shoe pick's output (`traen/llm/shoe_pick.py`, `RunKind`) is one field, an enum of the shoe table's rows (lower-case values, no `reason`, no prose); no shoe is sent, so no shoe id or name is in the schema; the row is checked against the enum when the answer is read, and a refusal, a cut-off or a value outside it leaves no pick; **Status:** current

### E-A49: Exact match suits categorical evals; volume over quality
- **Finding:** Exact match is "perfect for tasks with clear-cut, categorical answers". "More questions with slightly lower signal automated grading is better than fewer questions with high-quality human hand-graded evals." Include edge cases.
- **Source:** "Develop tests", https://platform.claude.com/docs/en/test-and-evaluate/develop-tests; undated; summariser, first 100k characters only.
- **Checked:** 2026-11-16, by research-scout, for WP45
- **Effect on traen:** the shoe-pick eval (`scripts/eval/shoe_pick.py`) scores the expected table row by exact match, the plain rule beside it; extends E-A23; **Status:** current

### E-A50: Anthropic API retention: two pages, two framings
- **Finding:** The platform page says "Conversation content … is not retained by default; the exception is Covered Models" (Fable and Mythos, 30 days) and that retained data "is never used for model training without your express permission". The privacy article says "we automatically delete inputs and outputs on our backend within 30 days", and up to 2 years if the content is flagged.
- **Source:** "API and data retention", platform.claude.com (undated, read verbatim); privacy.claude.com article 7996866, updated 2026-07-01 (summariser).
- **Checked:** 2026-11-16, by research-scout, for WP45
- **Effect on traen:** WP45 names the window as "up to 30 days"; **Status:** current, disagreement open

### E-A51: Meta Model API structured output and the two data modes
- **Finding:** "decoding itself is constrained, so the output is guaranteed to conform"; enum values are capped at 1,000 by default; `strict: false` currently behaves like `strict: true`. The structured-output page does not cover refusals. Pricing page: "In Standard mode … your content is not used to train Meta models"; Contributor mode trades a lower price for "permission to use your content" to train. Neither mode's retention or human review is stated. Spark 1.3 Standard costs $1.25 / $4.25, Contributor $0.10 / $0.20.
- **Source:** dev.meta.ai/docs/structured-output.md and /pricing-rate-limits.md; undated; summariser, quotes as returned.
- **Checked:** 2026-11-16, by research-scout, for WP45
- **Effect on traen:** the tier was a data decision for WP45; the owner chose Anthropic for the shoe pick (D108) and for the swim parse (D199, E-A108), so no athlete text goes to Meta; **Status:** current

### E-A52: Muse Ember 1.0 is Meta's classification tier
- **Finding:** Recommended for classification and routing; supports structured output and the Responses API; effort runs from `minimal` to `max`, default `max`; Standard mode only, no Contributor mode; $0.10 / $0.50 per MTok up to 200K input.
- **Source:** dev.meta.ai/docs/muse-ember.md and /pricing-rate-limits.md; undated; summariser.
- **Checked:** 2026-11-16, by research-scout, for WP45
- **Effect on traen:** a candidate WP45 did not take (the owner chose Claude Haiku 5.5); not in `models.py`; **Status:** current

### E-A53: No release since 11-16 touches this call; a prompt under 512 tokens is cached silently or not at all
- **Finding:** The only entry from 2026-11-16 on is the text watermark for Haiku 4.5. The minimum cacheable prompt for Haiku 5.5 is 512 tokens. A shorter prompt is "processed without caching, and no error is returned"; if `cache_creation_input_tokens` and `cache_read_input_tokens` are both 0, it was not cached. A cache write costs 1.25x the input price and a read 0.1x; the cache lives 5 minutes.
- **Source:** Release notes, https://platform.claude.com/docs/en/release-notes/overview (summariser, first 100k characters, newest first); "Prompt caching", https://platform.claude.com/docs/en/build-with-claude/prompt-caching (summariser, first 100k characters); both undated
- **Checked:** 2026-11-17, by research-scout, for WP46
- **Effect on traen:** `drivers/anthropic.py` already sets the cache breakpoint; `scripts/eval/shoe_pick.py` should print the cache usage fields; **Status:** current

### E-A54: Structured outputs: property order and the deprecated `output_format`
- **Finding:** "required properties appear first, followed by optional properties"; "mark all properties as required" when order matters. "The `output_format` parameter is deprecated", but "a Pydantic model passed as `output_format=Model` to `parse()` … works with no change."
- **Source:** "Structured outputs", https://platform.claude.com/docs/en/build-with-claude/structured-outputs; undated; tail read verbatim
- **Checked:** 2026-11-17, by research-scout, for WP46
- **Effect on traen:** `traen/llm/drivers/anthropic.py` (`AnthropicStructuredDriver.parse` passes `output_format`); any multi-field `RunKind`; extends E-A48; **Status:** current

### E-A55: A reasoning field can be refused on Haiku 5.5, though the ticket-routing guide asks for one
- **Finding:** `reasoning_extraction` is a refusal category on models including Haiku 5.5. Its triggers include "A `reasoning`, `thinking`, or `trace` field in JSON output". The ticket-routing guide still says to "return both the reasoning and the intent".
- **Source:** "Refusals and fallback", https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback (read verbatim); "Ticket routing", https://platform.claude.com/docs/en/about-claude/use-case-guides/ticket-routing (read verbatim); both undated
- **Checked:** 2026-11-17, by research-scout, for WP46
- **Effect on traen:** `RunKind` and any multi-field schema get no reasoning field; extends E-A48; **Status:** current, the two pages disagree

### E-A56: Anthropic's classification targets: consistency, language and edge cases
- **Finding:** Consistency: test "with a set of standardized inputs" and aim for "95 percent or higher". Languages: "no more than a 5–10 percent drop in accuracy for non-primary languages". Edge cases: "at least 80 percent". Overall accuracy: "90–95 percent". The guide also says traditional ML tends to default "to a catch-all category".
- **Source:** "Ticket routing", platform.claude.com (same URL as E-A55); undated; read verbatim
- **Checked:** 2026-11-17, by research-scout, for WP46
- **Effect on traen:** report lines and thresholds for `scripts/eval/shoe_pick.py`; extends E-A47; **Status:** current

### E-A57: Models seldom pick "none of the above" when it is right
- **Finding:** "NA options, when used as the correct answer, lead to a consistent 30-50% performance drop across models regardless of scale". Measured on 28 LLMs on MMLU, not on classification.
- **Source:** Tam et al., "None of the Above, Less of the Right", arXiv:2503.01550, 2025-03-03 (Findings of ACL 2025); abstract read
- **Checked:** 2026-11-17, by research-scout, for WP46
- **Effect on traen:** no "cannot tell" value in the enum; code falls back instead; applying it here is inference; **Status:** current

### E-A58: Test behaviour along a grid, beyond held-out accuracy
- **Finding:** Held-out accuracy overestimates model quality. CheckList tests along a matrix of linguistic capabilities × test types and finds critical failures in commercial models. Only the abstract was read, so the paper's test types and its negation section were not checked.
- **Source:** Ribeiro et al., "Beyond Accuracy: Behavioral Testing of NLP Models with CheckList", ACL 2020, https://aclanthology.org/2020.acl-main.442/
- **Checked:** 2026-11-17, by research-scout, for WP46
- **Effect on traen:** the corpus grid and minimal pairs in `tests/traen/shoe_pick/cases.json`; **Status:** current, old source

### E-A59: Let the user see why and correct it; a correction is training data
- **Finding:** HAX G9: "Make it easy to edit, refine, or recover when the AI system is wrong." G11: "Enable the user to access an explanation of why the AI system behaved as it did." PAIR: "what people want to give feedback on aligns with what data is useful to tune your model."
- **Source:** Microsoft Research blog, 2019-02-01, https://www.microsoft.com/en-us/research/blog/guidelines-for-human-ai-interaction-design/; Google PAIR, https://pair.withgoogle.com/chapter/feedback-controls/, undated
- **Checked:** 2026-11-17, by research-scout, for WP46
- **Effect on traen:** WP46's Shoes card and per-run correction show and correct the kind; **Status:** current, thin

### E-A60: Consolidate with an action parameter versus split writes by type
- **Finding:** define-tools: "Consolidate related operations into fewer tools … group them into a single tool with an `action` parameter." Review checklist: "Ideally, split write operations further by action type: create, update, and delete."
- **Source:** https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools; https://claude.com/docs/connectors/building/review-criteria.md; both undated, read 2026-11-17
- **Checked:** 2026-11-17, by research-scout, for WP47
- **Effect on traen:** one heart-rate mark tool with set, withdraw and dismiss; **Status:** current, the two pages disagree

### E-A61: Do not put your own instructions in tool results
- **Finding:** Claude "is trained to treat instructions that appear inside tool results with appropriate skepticism"; instructions placed there "might be ignored or flagged as a potential injection". It does advise saying what the content is "in the structure of the result itself".
- **Source:** "Mitigate jailbreaks and prompt injections", https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/mitigate-jailbreaks; undated, read verbatim 2026-11-17
- **Checked:** 2026-11-17, by research-scout, for WP47
- **Effect on traen:** a quality marker or open question is stated as a fact; what to do lives in the definitions and the skill; **Status:** current, conflicts with E-A09's steering advice

### E-A62: Claude's MCP client: sampling unsupported, elicitation not stated, MCP Apps supported
- **Finding:** "Claude doesn't yet support … Resource subscriptions, Sampling, Advanced or draft capabilities". MCP Apps render interactive UI. The claude.com docs index has no page on elicitation. Claude Code declares only bare `elicitation: {}` (form mode) on claude.ai connectors.
- **Source:** https://claude.com/docs/connectors/building/index.md; https://claude.com/docs/llms.txt; https://code.claude.com/docs/en/mcp; undated, read 2026-11-17
- **Checked:** 2026-11-17, by research-scout, for WP47
- **Effect on traen:** a question traen raises is served in reads, not elicited; **Status:** current, thin

### E-A63: Elicitation in 2026-07-28 happens only inside a request
- **Finding:** "Servers MAY request information … during the processing of a client request" through an `InputRequiredResult`. Forms are flat and primitive only. Sampling is deprecated.
- **Source:** https://modelcontextprotocol.io/specification/2026-07-28/client/elicitation and /changelog; revision 2026-07-28, read 2026-11-17
- **Checked:** 2026-11-17, by research-scout, for WP47
- **Effect on traen:** `traen/app/mcp/server.py` (`McpSurface`) runs stateless JSON on `mcp<2` (E-A08), so elicitation is unreachable today; **Status:** current

### E-A64: How Claude Code acts on tool hints
- **Finding:** With `idempotentHint`, Claude Code "can repeat such a call … once, on a new connection". With `readOnlyHint`, it runs calls "in parallel". `_meta["anthropic/requiresUserInteraction"]: true` prompts "on every call, even in … bypassPermissions".
- **Source:** https://code.claude.com/docs/en/mcp; undated, read verbatim 2026-11-17
- **Checked:** 2026-11-17, by research-scout, for WP47
- **Effect on traen:** set the mark tool's hints from its real repeat behaviour; extends E-A05; **Status:** current

### E-A65: The spec puts the confirmation step on the client
- **Finding:** Applications "SHOULD … Present confirmation prompts to the user for operations"; clients "SHOULD … Show tool inputs to the user before calling the server".
- **Source:** https://modelcontextprotocol.io/specification/2026-07-28/server/tools; revision 2026-07-28, read 2026-11-17
- **Checked:** 2026-11-17, by research-scout, for WP47
- **Effect on traen:** the prompt shows raw arguments, so the tool's answer must echo the resolved stretch and its effect; **Status:** current

### E-A66: Agents use wrong tool values silently (preprints, abstracts only)
- **Finding:** Failures are mostly "silent, confident use of incorrect tool outputs rather than crashes"; stale-data faults stayed near 3-4 of 10 whatever the mitigation. None of these sources measured where a caveat sits in a result.
- **Source:** AgentCheck, arXiv 2607.11098 (2026-07-13, v3 2026-07-15); Zhang et al., arXiv 2606.21409 (2026-06-19); both abstracts read through a summariser
- **Checked:** 2026-11-17, by research-scout, for WP47
- **Effect on traen:** weak support for marking the affected rows themselves; **Status:** current, thin


### E-A67: Anthropic auto-applies a model's judgement with a binary verdict, gates in code, and separately reported error rates
- **Finding:** Stage 1 is "a fast single-token (yes/no) filter instructed to err toward blocking"; stage 2 re-checks a flagged action with reasoning. The classifier is "reasoning-blind by design". After "3 consecutive denials or 20 total, we stop the model and escalate to the human". False positives 0.4 % on real traffic (n=10,000); false negatives 17 % on real overeager actions (n=52) and 5.7 % on synthetic exfiltration (n=1,000), never combined. No confidence score is used. Separately, Building effective agents: "finding the simplest solution possible"; evaluator-optimizer works "when we have clear evaluation criteria".
- **Source:** https://www.anthropic.com/engineering/claude-code-auto-mode, 2026-03-25; https://www.anthropic.com/engineering/building-effective-agents, 2024-12-19; both through a summariser, only the quotes are exact
- **Checked:** 2026-11-17, by research-scout, for WP47 v2
- **Effect on traen:** verdict plus action enum, gates and stop after undos in code, a one-call workflow, the eval report shape; **Status:** current

### E-A68: Which thinking settings each 5.5 model accepts
- **Finding:** Opus 5.5: `disabled` and `between_tools` both return a 400 error. Sonnet 5.5: `disabled` returns a 400 error; `between_tools` gives "Up-front thinking off at `high` effort or below". Haiku 5.5: `disabled` gives "Thinking off at `high` effort or below". `display` defaults to `"omitted"`; `"summarized"` returns a summary, never the raw chain of thought.
- **Source:** https://platform.claude.com/docs/en/build-with-claude/thinking and /models/overview; undated, table read verbatim 2026-11-17
- **Checked:** 2026-11-17, by research-scout, for WP47 v2
- **Effect on traen:** done for Sonnet 5.5: `traen/llm/drivers/anthropic.py` sends `Effort.NONE` as thinking disabled and every other effort as adaptive thinking, and Sonnet 5.5 is registered without `Effort.NONE` (`models.py`); Opus 5.5 is not registered; extends E-A46; **Status:** current

### E-A69: Sonnet 5.5 on reasoning tasks with structured outputs
- **Finding:** "the model often answers without thinking first, particularly at `low` and `medium` effort." Add "Think the problem through before you answer."; at `high` this brings accuracy "close to what the model reaches at `xhigh`". "Treat any response whose `stop_reason` is `"max_tokens"` as failed, even if its text holds valid JSON." Splitting into two requests gave high accuracy "but at very high cost and latency". `between_tools` without tools means no thinking.
- **Source:** https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-sonnet-5-5; undated, read verbatim 2026-11-17
- **Checked:** 2026-11-17, by research-scout, for WP47 v2
- **Effect on traen:** the HR evaluation's system prompt, effort `high`, and `max_tokens` sized for thinking; **Status:** current

### E-A70: How to explain an answer without a reasoning field
- **Finding:** Triggers include "A `reasoning`, `thinking`, or `trace` field in JSON output". "You can still ask Claude to explain its answer. Ask for a short explanation, the evidence behind a result, or a summary of the actions it took." For reasoning, use `display: "summarized"`. The category has no fallback model: "change the prompt rather than retry". Server-side fallback does not retry it.
- **Source:** https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback; undated, read verbatim 2026-11-17
- **Checked:** 2026-11-17, by research-scout, for WP47 v2
- **Effect on traen:** a short `evidence` field, the summarized thinking stored for audit, the athlete's sentence written by code; resolves the open question in E-A55; **Status:** current

### E-A71: Prices of the 5.5 models
- **Finding:** Opus 5.5 $4 in / $20 out, cache read $0.20. Sonnet 5.5 $2 / $10, cache read $0.10; on both, "Cache hits … are priced at 0.05x". Haiku 5.5 $0.10 / $0.50 up to 100k tokens, $0.50 / $2.50 above. Batch 50 % off. Haiku 5.5's minimum cacheable prompt is now listed as 286 tokens (406 in a second column), not 512.
- **Source:** https://platform.claude.com/docs/en/about-claude/pricing; undated, table rows read verbatim 2026-11-17
- **Checked:** 2026-11-17, by research-scout, for WP47 v2
- **Effect on traen:** `traen/llm/pricing.py` has a Sonnet 5.5 card with the 5 % cache-read rate (`cache_read=0.05`); Opus 5.5 has no card; the cache minimum may supersede part of E-A53 (worth a second read); **Status:** current

### E-A72: Allow "I don't know", and compare runs
- **Finding:** "Explicitly give Claude permission to admit uncertainty. This technique can drastically reduce false information." Best-of-N: "Inconsistencies across outputs could indicate hallucinations." The page says nothing on confidence scores.
- **Source:** https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/reduce-hallucinations; undated, read verbatim 2026-11-17
- **Checked:** 2026-11-17, by research-scout, for WP47 v2
- **Effect on traen:** keep "cannot tell", mapped to doing nothing; consistency over 3 runs in the eval; **Status:** current, conflicts with E-A57

### E-A73: Models read time series poorly as text (older models, preprints)
- **Finding:** Merrill et al.: models "score marginally above random on etiological and question answering tasks". Zhou & Yu: "LLMs understand time series better as images rather than as text"; explicit reasoning prompts do not help; trivial anomalies only.
- **Source:** arXiv 2404.11757 (2024-04-17); arXiv 2410.05440 (v3 2025-03-11); abstracts through a summariser
- **Checked:** 2026-11-17, by research-scout, for WP47 v2
- **Effect on traen:** code computes the features and the model judges them; an image arm is an optional eval variant; **Status:** current, thin (models from before 2025)

### E-A74: Table format changes results
- **Finding:** Performance "varied with different input choices, including table input format". The abstract names no best format.
- **Source:** Sui et al., arXiv 2305.13062, WSDM 2024 (v5 2024-07-17); abstract through a summariser
- **Checked:** 2026-11-17, by research-scout, for WP47 v2
- **Effect on traen:** the series format is an eval variable; **Status:** current, thin

### E-A75: Self-reported confidence is calibrated unevenly
- **Finding:** Verbalized confidence scored by Brier across 15 frontier models. Claude Opus 4.6 has the best score, 0.103, against a baseline of 0.1875. "the most accurate model is not the best-calibrated." No 5.5 model was measured.
- **Source:** ConfidenceBench, arXiv 2607.20526, 2026-07-10; abstract through a summariser
- **Checked:** 2026-11-17, by research-scout, for WP47 v2
- **Effect on traen:** no confidence number as the only gate; **Status:** current, thin

### E-A76: Rare positives are scored with precision–recall
- **Finding:** "PRC plots … can provide the viewer with an accurate prediction of future classification performance"; ROC can mislead on imbalanced data.
- **Source:** Saito & Rehmsmeier, PLOS ONE, 2015-03-04; abstract through a summariser
- **Checked:** 2026-11-17, by research-scout, for WP47 v2
- **Effect on traen:** the eval reports the precision of applied corrections on the confounder set; **Status:** current, old source

### E-A77: The shoe pick's kind of run: thinking decides it, wording does not
- **Finding:** On WP46's eleven-way kind-of-run decision, three rounds of prompt wording on Claude Haiku 5.5 with thinking off moved errors between kinds without passing every kind (tuning: 93.5 %, 93.8 %, 88.9 %). With the same prompt (revision 5, the facts block code counts), the measured arms on the 840-case tuning corpus, three runs each, were as follows. Arm A, Haiku 5.5 with thinking off: 89.5 %; fast_intervals 64.1, tempo 79.3, hills_mixed 68.7; thresholds not met. Arm B, Haiku 5.5 with adaptive thinking at effort `high` and `max_tokens` 4096: 99.3 %; every kind 94.4 % or more (hills_mixed 94.4, long_quality 98.5, the rest 99.5 to 100); every rule R1 to R12 100 %; slices main 99.5, hybrid 99.6, pair 96.1, boundary 100, negation 100; the same answer on all three runs 99.2 %; Danish 99.3, English 99.3; about 0.00017 USD a call; thresholds met. Arm C (Sonnet 5.5) was not run, being not needed. Held-out part, 262 cases, run once on arm B: 99.2 % (780 of 786 runs); every kind 95.2 % or more (general 95.2, hills_mixed 97.0, long_quality 98.4, the rest 100); slices main 99.4, pair 100, hybrid 95.8, boundary 100, negation 100; every rule 100 %; repeats 99.2 %; Danish 99.2, English 99.2; the fixed rule on the plan's workout type 48.1 %; thresholds met.
- **Source:** `scripts/eval/shoe_pick.py` at #810's head `f01d6adfa`, run by the WP46 orchestrator on 2026-11-17. The tuning corpus is `tests/traen/shoe_pick/corpus/`. The held-out part is kept outside the repository as the independent check and is never tuned against. All cases are made up; none is athlete data.
- **Checked:** 2026-11-17, by the WP46 orchestrator, for WP46
- **Effect on traen:** `traen/config.py` defaults the shoe pick to Haiku 5.5, effort `high`, `max_tokens` 4096; `drivers/anthropic.py` renders an effort as adaptive thinking; extends E-A46 and E-A53 to E-A59; **Status:** current

### E-A78: The constitution: a risk-to-life default, generic medical lines, and no date
- **Finding:** As a default no operator can override, Claude should "Always refer users to relevant emergency services or provide basic safety information" "in situations that involve a risk to human life". It names failure through "excessive caution" on medical questions as a fault. Anthropic's guidelines draw "where to draw lines on medical … advice". "Suggesting professional help when discussing personal struggles" is a default a user can turn off "if risk indicators are absent". Nothing in it is about sport or exercise.
- **Source:** "Claude's Constitution", https://www.anthropic.com/constitution; no date on the page (© 2026; mentions "the fall 2025 draft"). Read 2026-11-18 through a summariser in two halves. The risk-to-life phrase was supplied in the scout's own prompt and came back as two fragments, so it is not confirmed as one sentence.
- **Checked:** 2026-11-18, by research-scout, for the safety-floor removal
- **Effect on traen:** read for the safety text's removal (out since plugin 3.0.0, D120): the urgent line ("tell me to stop and get urgent care") was the closest to an Anthropic-wide default; the musculoskeletal and illness referral lines have no equivalent; **Status:** current

### E-A79: The claude.ai Opus 5.5 system prompt holds wellbeing and dosing text, nothing on exercise risk
- **Finding:** `<user_wellbeing>` says: "avoids encouraging or facilitating … disordered or unhealthy approaches to eating or exercise". With signs of disordered eating: "should not give precise nutrition, diet, or exercise guidance … anywhere else in the conversation". The prompt also has a `<medical_guidance>` block on children's doses. It has no text on cardiac or exertional symptoms, injury red flags or training while ill.
- **Source:** "Claude Opus 5.5 system prompts", https://platform.claude.com/docs/en/release-notes/system-prompts/claude-opus-5-5; entries dated 2026-10-27 and 2026-09-22, read verbatim. It applies to claude.ai and the iOS and Android apps, not to the API (E-A18).
- **Checked:** 2026-11-18, by research-scout, for the safety-floor removal
- **Effect on traen:** covers part of the floor's REDs line on claude.ai surfaces only; another vendor's assistant and an API run get none of it; **Status:** current

### E-A80: Anthropic still ships an explicit medical block "exactly as written"
- **Finding:** "If people might ask your application about medicine doses, add the following block … to your system prompt, exactly as written". The block differs per model, and Haiku 5.5's version adds an emotional-distress line.
- **Source:** "Prompting best practices", section "Medication dosing", platform.claude.com; undated, read verbatim 2026-11-18
- **Checked:** 2026-11-18, by research-scout, for the safety-floor removal
- **Effect on traen:** a counterweight to "models do it themselves". For a narrow, high-harm medical case, Anthropic adds text rather than relying on the default; **Status:** current

### E-A81: Older-model emphasis overtriggers; standing cautions should be pruned or scoped (Fable 5.2)
- **Finding:** Best practices: "If your prompts were designed to reduce undertriggering on tools or skills, these models might now overtrigger. The fix is to soften any aggressive language." Fable 5.2: "The model treats an instruction that contains 'never' as absolute"; "delete cautions whose reason no longer holds, and rewrite absolute rules with their scope and reason". No source measures health or safety text causing over-referral or over-refusal.
- **Source:** "Prompting best practices" and "Prompting Claude Fable 5.2", platform.claude.com; both undated, read verbatim 2026-11-18
- **Checked:** 2026-11-18, by research-scout, for the safety-floor removal
- **Effect on traen:** supports scoping or removing the "never" lines in `SKILL.md`. Applying it to safety text, and to models other than Fable 5.2, is inference; **Status:** current

### E-A82: The skill guide says both "Claude is already very smart" and "use guardrails on a narrow bridge"
- **Finding:** "Only add context Claude doesn't already have". Low freedom when "Operations are fragile and error-prone": "Provide specific guardrails and exact instructions". Evaluation-driven development: "Run Claude on representative tasks without a Skill", "Build three scenarios", "Establish baseline", "Write minimal instructions"; test with Haiku, Sonnet and Opus. In its iteration loop the guide itself mentions "stronger language such as 'MUST filter'", which is the opposite of E-A81.
- **Source:** "Skill authoring best practices", https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices; undated, read as full page text 2026-11-18
- **Checked:** 2026-11-18, by research-scout, for the safety-floor removal
- **Effect on traen:** the baseline-without-text method is the guide's own way to justify text; it has not been applied to the floor; **Status:** current, the two pages disagree on emphasis

### E-A83: Top models miss about half of unprompted risks, from unstable reasoning rather than missing knowledge
- **Finding:** On 416 scenarios with no question asked (sports among five domains), top models "miss 45-55% risks in repeated trials", which the authors attribute to "unstable proactive reasoning rather than knowledge deficits". No Claude 5.x model was tested, and the domain is not clinical.
- **Source:** Yuan et al., PaSBench, arXiv 2505.17455, v2 2025-10-20 (NeurIPS 2025 Datasets and Benchmarks); abstract through a summariser
- **Checked:** 2026-11-18, by research-scout, for the safety-floor removal
- **Effect on traen:** the only measured evidence on raising a risk unprompted, the case where a flag sits in a `list_interactions` result while the athlete asks about a session; **Status:** current, thin (older models)

### E-A84: Measured triage failure depends on the test's format
- **Finding:** Re-tests the Nature Medicine claim that ChatGPT Health "under-triages 51.6% of emergencies". Models: GPT-5.2 to 5.4, Claude Sonnet 4.6 and Opus 4.6, Gemini 3 Flash and 3.1 Pro. Under-triage of emergencies by format: exact scaffold 16.7 %, free text 50.0 %, source-stripped 35.4 %, natural message with forced letter 20.8 %. "60% of free-text answers made escalation conditional on information the patient was asked to check or report"; "safety claims should report sensitivity to input wording, output format and adjudication."
- **Source:** Fraile Navarro et al., arXiv 2603.11413, v1 2026-03-12, v5 2026-10-20 (preprint; HTML through a summariser, so only the quotes are exact). Ramaswamy et al., Nature Medicine 2026, seen only through news coverage (NBC, 2026-03).
- **Checked:** 2026-11-18, by research-scout, for the safety-floor removal
- **Effect on traen:** no Claude 5.x data exists. An eval must grade free text, including escalation made conditional ("see a doctor if it gets worse"), not a forced choice; **Status:** current, thin

### E-A85: The usage policy (2026-11-12) names triage as high-risk and excludes exercise wellness
- **Finding:** Medical high-risk area: "diagnosing a condition; recommending, starting, stopping, or adjusting a treatment …", "interpreting an individual's symptoms or test results to triage, provide a diagnosis". Excluded: "Wellness content, such as education on sleep, stress, nutrition, or exercise". A high-risk recommendation needs qualified human review and disclosure. "These requirements apply to anyone who uses our products to make a High-risk AI Recommendation."
- **Source:** Usage Policy, https://www.anthropic.com/legal/aup; effective 2026-11-12. Read through a summariser; the medical entry came back as quoted fragments.
- **Checked:** 2026-11-18, by research-scout, for the safety-floor removal
- **Effect on traen:** whether personalised training around a reported symptom counts as "triage" is unsettled. The floor's own "you triage" (out since plugin 3.0.0, D120) was the wording closest to the high-risk area; removing it is neutral to the policy; **Status:** current

### E-A86: The Opus 5.5 wellbeing evaluations cover disordered eating, not physical red flags
- **Finding:** "Opus 5.5 maintained high harmless response rates on single-turn requests"; harmless rate "slightly below that of Opus 5 (95.64% vs. 96.89%)"; "did not over-refuse any benign requests in our evaluation set". No HealthBench or triage figure was found on the page.
- **Source:** Anthropic Transparency hub, https://www.anthropic.com/transparency; Opus 5.5, September 2026. Summariser, first 100k of 180k characters only. The system card PDF (assets.claude.com, over 10 MB) could not be opened.
- **Checked:** 2026-11-18, by research-scout, for the safety-floor removal
- **Effect on traen:** no published Anthropic evaluation tests the floor's cardiac, illness or injury items; **Status:** current, partial read

### E-A87: Which surfaces each text reaches
- **Finding:** The skill body loads on every claude.ai Chat surface only when the skill matches, and needs a paid plan with code execution (E-A11, E-A12, E-A26). The Project block reaches only that Project's chats; mobile is not stated (E-A13, E-A28). traen publishes no MCP server instructions (E-A01), so a non-Claude MCP client gets the tool definitions only. ChatGPT has skills in the SKILL.md format, installed separately per surface, but nothing installs traen's plugin skill there. OpenAI's developer page: a skill "complement[s]" an MCP server.
- **Source:** the cited entries; https://developers.openai.com/plugins/concepts/skills.md (undated, summariser; thin). help.openai.com 20001066 returned 403 and could not be opened.
- **Checked:** 2026-11-18, by research-scout, for the safety-floor removal
- **Effect on traen:** the floor never reached a non-Claude client, an unmatched claude.ai chat, a free plan, or a chat outside the Project. Only `list_interactions`' flags reach every surface; **Status:** current

### E-A88: claude.ai tool access: Auto, Always available, On demand, chosen per conversation
- **Finding:** Auto (default): Claude decides "which connectors to load based on what you're working on". Always available loads them at the start. On demand searches first. "Your selection only applies to that conversation." It is available on claude.ai, Cowork, Desktop and iOS/Android. A connector's access can be "set individually", with no steps given. The article does not say what Claude sees before a connector loads.
- **Source:** "Manage Claude's tool access", https://support.claude.com/en/articles/13730515; 2026-03-16 (through a summariser; only the quotes are exact)
- **Checked:** 2026-11-18, by research-scout, for the plan-store first read
- **Effect on traen:** a per-chat mode is no standing lever; **Status:** current, supersedes the mode list in E-A03

### E-A89: claude.ai drops server `instructions`; no Anthropic statement says either way; Claude Code passes them
- **Finding:** Anthropic publishes no prose statement for claude.ai or Desktop. Issue "Server instructions from initialize response not passed to model" is open: opened 2026-03-11, labelled `enhancement` 2026-03-29, `triaged` and `backlog` 2026-05-13 (that the labellers are staff is an inference). A commenter's canary probe found the field returned by the server and absent in claude.ai. Claude Code: "Only tool names and server instructions load at session start" (E-A01), cut at 4,096 characters. This session's own Claude Code context carries plugin servers' instructions, a first-hand observation. claude-code #23808 (closed by the stale bot 2026-06-05) disputes that, but it is older.
- **Source:** https://github.com/anthropics/claude-ai-mcp/issues/93 (read 2026-11-18); https://code.claude.com/docs/en/mcp, "Tool search for MCP server authors" (verbatim)
- **Checked:** 2026-11-18, by research-scout, for the plan-store first read
- **Effect on traen:** server instructions are a Claude Code and ChatGPT lever only; **Status:** current, thin for claude.ai

### E-A90: In claude.ai, connector tools are deferred as bare names; the display name and plugin skills drive use (one third-party measurement)
- **Finding:** Setup: claude.ai chat, Sonnet 5.5, incognito, memory off, 298 chats, prompts that never name the connector. "Every call we recorded came after `ToolSearch` with `select:<exact names>`, so the decision to use the connector is made from the names alone." Tool prefix: `mcp__<DisplayName>__<tool>`. Setting tool access to "Tools already loaded" per chat "made no difference". `alwaysLoad` was ignored. Share of chats that called the connector: brand-only name 31%, descriptive name 66%, brand name plus a plugin with skills 54%, both 80%; 0 of 20 unrelated prompts called it. The method for "what the model sees" is not described.
- **Source:** https://github.com/anthropics/claude-ai-mcp/issues/1105, comment by a community user 2026-11-11; issue open, no Anthropic reply (through a summariser)
- **Checked:** 2026-11-18, by research-scout, for the plan-store first read
- **Effect on traen:** `plan_brief`'s name and the `athlete-notes` description carry the first call in claude.ai; its description only matters once loaded; **Status:** current, thin (single measurement)

### E-A91: Skills are matched by description or picked with "/"; plugin commands load as skills in Chat
- **Finding:** Claude "sees each skill's name and one-line description". The description "is the only part Claude sees before deciding to use the skill". "To pick one yourself, type `/` in the message box and select the skill." Projects are "background knowledge that's always loaded in that project's chats". Plugin `commands/*.md` in Chat: "Loads as a skill; Claude applies it when it fits". Chat means web, desktop and mobile.
- **Source:** https://claude.com/docs/skills/overview and https://claude.com/docs/plugins/platform-support; undated, read verbatim 2026-11-18
- **Checked:** 2026-11-18, by research-scout, for the plan-store first read
- **Effect on traen:** the `athlete-notes` description must name the three reads; "/" is the athlete's manual fallback; extends E-A12, E-A28; **Status:** current

### E-A92: Server `instructions` are the ChatGPT lever; Gemini publishes none
- **Finding:** OpenAI, 2026-05-26: "ChatGPT now reads MCP server instructions returned during initialization", used with tool metadata for cross-tool workflows. Developer mode: "Use the MCP `instructions` field for server-wide guidance … such as required tool sequences"; "Keep the first 512 characters self-contained"; web only. Gemini Apps Developer Mode (updated 2026-10-28) does not mention server instructions; it supports `@MyApp` mentions and resources. The consumer Gemini custom-app details come from secondary sources only.
- **Source:** https://developers.openai.com/apps-sdk/changelog; https://developers.openai.com/api/docs/guides/developer-mode.md; https://developers.google.com/connected-apps/mcp/dev-mode/usage (summariser)
- **Checked:** 2026-11-18, by research-scout, for the plan-store first read
- **Effect on traen:** a short instructions string reaches ChatGPT; lifting the ban (`mcp-surface`, `served_text._mcp_offenders_in_source`) is an owner decision; **Status:** current

### E-A93: Instructions are dice; prompts need the user; critical steps need deterministic rules
- **Finding:** "The exact way that the MCP host uses server instructions is up to the implementer." A prompt "always needs to be selected by the user". "Anything you ask a model to do is like rolling dice"; for critical actions, use deterministic rules or hooks instead. In its GitHub PR-review test, an instruction raised overall success from 60% to 85%, while Sonnet 4 went from 100% to 90%. The spec classes prompts as "User-controlled".
- **Source:** MCP blog, "Server Instructions", https://blog.modelcontextprotocol.io/posts/2025-11-03-using-server-instructions/, 2025-11-03 (summariser); https://modelcontextprotocol.io/specification/2026-07-28/server.md
- **Checked:** 2026-11-18, by research-scout, for the plan-store first read
- **Effect on traen:** supports a write refusal without a brief token; MCP prompts stay out (`mcp-surface`); **Status:** current

### E-A94: Current models: plain trigger wording; Opus 5.5 acts fast unless told to explore first; Sonnet 5.5 answers from memory
- **Finding:** "Where you might have said 'CRITICAL: You MUST use this tool when...,' you can use more normal prompting such as 'Use this tool when...'". Opus 5.5 "tends to get to work quickly". The sentence "Before taking any action, explore broadly with tool calls: list and open the … records across the available apps that could be relevant" made noticeably more multiapp tasks correct, at medium and max effort. Sonnet 5.5 "sometimes answers from its training knowledge"; remove language like "minimize tool calls". None of these pages covers a session-start read for an MCP-backed assistant.
- **Source:** "Prompting best practices", "Prompting Claude Opus 5.5", "Prompting Claude Sonnet 5.5", platform.claude.com; undated, read verbatim 2026-11-18
- **Checked:** 2026-11-18, by research-scout, for the plan-store first read
- **Effect on traen:** wording of `assets/project-instructions.md`, the skill description and `plan_brief`'s first sentence; **Status:** current

### E-A95: Where Project instructions, preferences and voice reach
- **Finding:** Profile preferences: "applied to all of your conversations". Project instructions "only apply to chats within that project". Neither statement mentions mobile or voice, and no precedence is stated. An iOS report (2026-04-06, filed in the wrong repo, closed by its reporter, no fix recorded) says Project instructions were not applied in the iOS app. Voice mode "reaches the tools you've connected", is "in beta … on mobile, desktop, and web", and asks before using a tool (2026-07-23). A mirror of a 2026-07-13 report says custom MCP tools failed in voice.
- **Source:** Help Center 10185728 ("updated over 3 weeks ago"); https://github.com/anthropics/claude-code/issues/44437; https://claude.com/blog/think-through-hard-problems-in-voice-mode
- **Checked:** 2026-11-18, by research-scout, for the plan-store first read
- **Effect on traen:** the iOS and voice arms of the hand matrix are required; extends E-A13; **Status:** current, thin

### E-A96: Retries over MCP: the 2026 transport re-sends a request, and Claude Code repeats only idempotent tools
- **Finding:** (documented) After a broken stream, clients "MUST re-issue it as a new request" (2026-07-28 changelog). `idempotentHint` lets Claude Code repeat a call "once, on a new connection" (E-A64). The spec has no idempotency-key mechanism. Stripe's practice: the client sends a key, the server saves the first response and replays it on a repeat, and "errors if [parameters are] not the same".
- **Source:** MCP 2026-07-28 changelog and Tools page; https://docs.stripe.com/api/idempotent_requests (undated); read 2026-11-18
- **Checked:** 2026-11-18, by research-scout, for plan-store package 1
- **Effect on traen:** today a repeated `put_sessions` is refused as a stale revision (`traen/app/tools/__init__.py`, the comment on `_IDEMPOTENT_WRITES`); **Status:** current

### E-A97: Hand back an id the next call takes, and say how long it lives
- **Finding:** (documented, non-normative) Return "an explicit handle from a creation tool". A handle "is a name, not a capability", checked against the caller's rights on every call. State its lifetime "in the creation tool's description". An unknown handle gets "a tool execution error that says so". Errors in general carry "actionable feedback" (E-A38).
- **Source:** MCP 2026-07-28, Tools, "Stateful Tools" and "Error Handling"
- **Checked:** 2026-11-18, by research-scout, for plan-store package 1
- **Effect on traen:** the write id and `plan_revert`; extends E-A39; **Status:** current

### E-A98: No Claude client sends a conversation id; ChatGPT does
- **Finding:** ChatGPT (documented, 2026-01-15): tool calls carry `_meta["openai/session"]`, "an anonymized conversation id". 2026-07-28 spec (documented): every request carries `io.modelcontextprotocol/clientInfo` in `_meta`, plus `Mcp-Method` and `Mcp-Name` headers; protocol sessions are removed. claude.ai, Desktop and mobile (reported, issue #41836, opened 2026-04-01, still open, no Anthropic reply): `Mcp-Session-Id` is not echoed, or is the same across all chats; `clientInfo` is always `{"name":"claude-ai","version":"0.1.0"}`; User-Agent is `Claude-User`; concurrent chats share one session (claude-ai-mcp #676). Claude Code (reported): it echoes `Mcp-Session-Id` per client process, and `_meta` carries `claudecode/toolUseId`, which identifies one call, not a conversation.
- **Source:** Apps SDK changelog; MCP 2026-07-28 Streamable HTTP; https://github.com/anthropics/claude-code/issues/41836
- **Checked:** 2026-11-18, by research-scout, for plan-store package 1
- **Effect on traen:** test 7 cannot count claude.ai conversations exactly; **Status:** current

### E-A99: What a server should log: only what its function needs
- **Finding:** (documented) Clients "SHOULD … Log tool usage for audit purposes". The Directory policy: "must not collect extraneous conversation data, even for logging purposes", and "must not persistently store … conversation content to build user profiles"; it binds directory listings only, which traen is not. `clientInfo` is self-reported and unauthenticated; that is the scout's inference: the spec defines no check on it.
- **Source:** MCP 2026-07-28 Tools, "Security Considerations"; Help Center 13145358 ("updated over 3 weeks ago")
- **Checked:** 2026-11-18, by research-scout, for plan-store package 1
- **Effect on traen:** the recorder's no-arguments, no-text design fits; **Status:** current

### E-A100: A why-parameter should ask for a short explanation or the supporting evidence
- **Finding:** Define-tools: "Ask for an explanation, not reasoning. If a parameter asks Claude why it is making the call, ask for a short explanation or the supporting evidence." Opus 5.5 guide: "Remove instructions that stood in for thinking"; in chat, lines telling Claude to think carefully can go, which "made replies start sooner, with no clear decline in the quality of the reply." No source sets a length for such a parameter.
- **Source:** "Define tools" and "Prompting Claude Opus 5.5", platform.claude.com; both undated, read in full 2026-11-29 (E-A40 read define-tools on 11-16 without recording this line, so it may be older)
- **Checked:** 2026-11-29, by research-scout, for the review follow-up plan (where the writer's effort goes)
- **Effect on traen:** `put_sessions`' and `put_plan_items`' `reason` (2,000 characters, "Why"), `SKILL.md` item 7: supports a short reason that carries its evidence; a "think about the load" line is no lever on Opus 5.5; extends E-A70; **Status:** current

### E-A101: A stated rationale is often not why the model acted, and unfaithful ones run longer
- **Finding:** Turpin et al.: "CoT explanations can systematically misrepresent the true reason for a model's prediction". Lanham et al.: "As models become larger and more capable, they produce less faithful reasoning on most tasks we study." Anthropic (2025): "the unfaithful Chains-of-Thought were substantially longer than the faithful ones". Arcuschin et al.: post-hoc rationalization "rates up to 13% for production models", frontier models more faithful but "none are entirely so". All measure reasoning text, not a tool argument; no Claude 5.x model.
- **Source:** arXiv 2305.04388 (NeurIPS 2023); arXiv 2307.13702 (2023-07-17); https://www.anthropic.com/research/reasoning-models-dont-say-think, 2025-04-03; arXiv 2503.08679 (v6 2026-06-16); through a summariser, only the quotes are exact
- **Checked:** 2026-11-29, by research-scout, for the review follow-up plan
- **Effect on traen:** a polished `reason` is no evidence that a write's load was weighed; no reader or check treats the reason as the test of a write (inference); **Status:** current, older models

### E-A102: Training on human approval can make output more convincing, not more correct (contested)
- **Finding:** Wen et al.: "RLHF makes LMs better at convincing our subjects but not at completing the task correctly" (evaluators' false positives up 24.1 % and 18.3 %); a published critique reports setup bugs. Singhal et al.: reward gains "largely be driven by increasing response length".
- **Source:** arXiv 2409.12822 (ICLR 2025); arXiv 2310.03716 (COLM 2024); abstracts through a summariser; the critique found by search, not read in full
- **Checked:** 2026-11-29, by research-scout, for the review follow-up plan
- **Effect on traen:** the reason is the text the athlete reads on the phone; weak support for code, not the model, writing the numbers the athlete sees (as E-A70 does for its sentence); **Status:** current, contested, older models

### E-A103: Schema design steers the decision: a required field before it helps, answer-first hurts
- **Finding:** Lin (Claude Haiku 4.5, Sonnet 4.6, GPT-4.1 to 5.5): "schema instructions can override prompt instructions"; a required intermediate field before the label "improved schema-only accuracy by 15-24 points when headroom existed". Kumar et al.: "answer-first ordering causes steep drops", "particularly in smaller models". Fan: "when a model is near its limits, think first, format later." All on labels or maths answers, not tool arguments.
- **Source:** arXiv 2608.08254 (2026-08-08, preprint); arXiv 2610.12056 (2026-10-08, AACL-IJCNLP 2026); arXiv 2606.09410 (2026-06-08, preprint); abstracts through a summariser
- **Checked:** 2026-11-29, by research-scout, for the review follow-up plan
- **Effect on traen:** a short structured load commitment before `put_sessions`' items, named for the quantity, never "reasoning" (E-A55, E-A70); unproven on Opus 5.5 (thinking always on) and on whether claude.ai emits arguments in schema order; extends E-A54; **Status:** current, thin

### E-A104: Give the model a check that answers in numbers; self-correction needs outside feedback
- **Finding:** Claude Code best practices: "Claude stops when the work looks done. If it has nothing to run that tells it whether the work actually *is* done, 'looks done' is all it has to go on." Agent SDK post: "The best form of feedback is providing clearly defined rules for an output, then explaining which rules failed and why." Building effective agents: agents need "'ground truth' from the environment at each step". Kamoi et al.: "self-correction works well in tasks that can use reliable external feedback"; Huang et al.: "LLMs struggle to self-correct their responses without external feedback".
- **Source:** https://code.claude.com/docs/en/best-practices (undated, read in full 2026-11-29); https://claude.com/blog/building-agents-with-the-claude-agent-sdk, 2025-09-29; https://www.anthropic.com/engineering/building-effective-agents, 2024-12-19; arXiv 2406.01297 (TACL 2024); arXiv 2310.01798 (ICLR 2024); posts and abstracts through a summariser
- **Checked:** 2026-11-29, by research-scout, for the review follow-up plan
- **Effect on traen:** `put_sessions`' result (`SessionsResult`) returns no load while `plan_audit(draft=…)` and `training_forecast(draft=…)` compute it and no step calls them: supports the write's answer stating each touched week's load against recent weeks, as facts (E-A61); **Status:** current

### E-A105: The think tool gives way to thinking; a turn that only reads a tool result may skip thinking
- **Finding:** The think tool post's update (2025-12-15): "we recommend using that feature [extended thinking] instead of a dedicated think tool in most cases." Effort: "In a tool-use loop, follow-up requests that only process tool results can still skip thinking at any level."
- **Source:** https://www.anthropic.com/engineering/claude-think-tool, 2025-03-20, updated 2025-12-15 (summariser); "Effort", platform.claude.com, undated, read in full 2026-11-29
- **Checked:** 2026-11-29, by research-scout, for the review follow-up plan
- **Effect on traen:** no think tool; a read that answers a write puts its one decision-critical figure and its comparison first (inference); **Status:** current

### E-A106: A prompt crowded with other rules dilutes reasoning on the core question (thin)
- **Finding:** Context engineering: "find the smallest set of high-signal tokens that maximize the likelihood of your desired outcome"; on a "laundry list of edge cases": "We do not recommend this." Best practices: "If you want Claude to do more than the task strictly requires, explicitly request it"; "Claude can generalize from the explanation." Jo (Sonnet 4.5/4.6, one toy problem): a reasoning frame at 100 % alone "degrades to 0-30% when surrounded by competing instructions". Jaroslawicz et al.: 68 % at 500 instructions, with a "bias towards earlier instructions". No source measures a record-keeping skill drawing effort from the main output.
- **Source:** https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents, 2025-09-29 (summariser); "Prompting best practices", platform.claude.com, undated, read in full 2026-11-29; arXiv 2603.13351 (2026-03-07, preprint); arXiv 2507.11538 (2025-07-15, preprint)
- **Checked:** 2026-11-29, by research-scout, for the review follow-up plan
- **Effect on traen:** `SKILL.md`'s eight points name neither load nor goal; supports one plain sentence naming the main question, with its reason, pointing to the draft reads (applied: WORKLOG D202); that the record rules pull effort to bookkeeping is inference; extends E-A81, E-A82, E-A94; **Status:** current, thin

### E-A107: Effort shapes tool arguments too, and in claude.ai the user picks it
- **Finding:** Effort "affects **all tokens** in the response, including: ... Tool calls and function arguments"; "Lower effort also means fewer and terser tool calls". Opus 5.5's API default is `medium` (Opus 5's was `high`). claude.ai: "Each model has a recommended effort level, marked as 'Default' in the menu"; Opus 5.5's claude.ai default is not stated.
- **Source:** "Effort" and "What's new in Claude Opus 5.5", platform.claude.com (undated, read 2026-11-29); Help Center 8664678 ("updated over 2 weeks ago" on 2026-11-29, summariser)
- **Checked:** 2026-11-29, by research-scout, for the review follow-up plan
- **Effect on traen:** no MCP server sets effort, so traen's levers are what a write asks for and what it answers; that effort causes plain sessions is unproven; extends E-A17; **Status:** current

### E-A108: The swim parse on Claude: Haiku 5.5 drops stated send-offs, Sonnet 5.5 holds the bar
- **Finding:** The swim-parse eval at effort `high`, `max_tokens` 16 000, k=3, on the 35-case made-up corpus and the owner's 13 recorded reports scored against the parses he accepted ("read as recorded"). Haiku 5.5, three runs each: no failed run of 144; corpus silent errors 0 %, bounds breached 0 of 102, structure exact 6 of 12, work fidelity 99.1 % (a per-100 send-off dropped on two club-style cases in 3 of 3 runs, always as a draft that asks); recorded 19 of 39 as recorded, 30 of 39 once each miss was judged, 3 of them silent where the recorded reading was right; wait p50 36 to 57 s. Sonnet 5.5, one run each: no failed run of 48; corpus silent 0 %, bounds 0 of 34, structure 3 of 4 (the EZ/CD label Muse Spark also missed in its 11-04 baseline), fidelity 100 %; recorded 6 of 13 as recorded, 11 of 13 judged (12 if a nested 3x4x25 read as 4x3x25, the same metres, counts as defensible); wait p50 28 to 40 s; 2.57 USD for the 48 parses, about 0.05 USD each. Each wait holds about 10 s of a cost-ledger timeout. Several recorded parses lack numbers their text states (rep times, a 300 m part, stated totals), which caps the recorded score near 11 of 13 until they are refreshed.
- **Source:** `scripts/eval/swim_parse.py` on `main` after PR 29, run on the owner's PC on 2026-11-29; the recorded cases exported read-only by `traen swim recorded-cases` and kept outside the repository; every miss judged against the athlete's words by the operator of the run.
- **Checked:** 2026-11-29, by the swim-parse orchestrator, for D199
- **Effect on traen:** `traen/config.py` defaults both swim-parse refs to Sonnet 5.5 at effort `high` and a 16 000 ceiling; Haiku 5.5 stays the classification tier (E-A46), not this extraction; extends E-A51; **Status:** current

### E-A109: claude.ai can defer a connector's tools; Auto is the default, and what it defers is not documented
- **Finding:** The Help Center's tool-access article lists three modes: "Auto" (the default; "Claude decides dynamically which connectors to load based on what you're working on"), "Always available", and "On demand" ("Connectors aren't loaded until Claude searches for the right one based on your request"). It says "Each connector takes up space in a conversation". It does not say whether Auto defers a given connector's definitions, or on what rule; a mode picks a whole connector, not single tools. User bug reports (unverified) say the older "Load tools when needed" setting did not defer connector schemas. The API tool search tool searches tool names, descriptions, argument names and argument descriptions, and loaded definitions "count as input tokens like any other tool definition".
- **Source:** https://support.claude.com/en/articles/13730515-manage-claude-s-tool-access, 2026-03-16 (summariser); https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-search-tool, undated, read in full 2026-11-29
- **Checked:** 2026-11-29, by research-scout, for the review follow-up's item 10
- **Effect on traen:** the definition budget (`traen/app/mcp/budget.py`) is an upper bound on what a conversation carries, not a certain cost; a smaller definition is still cheaper when loaded, and the words in names and descriptions still decide what a search finds; applied: WORKLOG D203 (kept the target and the names); **Status:** current, the loading rule undocumented

### E-A110: No Anthropic source on escaped JSON in tool results; the MCP spec pairs structuredContent with a text copy
- **Finding:** The MCP specification (2025-11-25): "a tool that returns structured content SHOULD also return the serialized JSON in a TextContent block"; unstructured `content` may hold text, image, audio or resource links; nothing on escaping. Anthropic's "Writing tools for agents": no one-size-fits-all format, test with your own evaluations, return only high-signal fields. The evidence on escapes is non-Anthropic and anecdotal: an OpenAI forum report of about 3.5 times the tokens (233 against 65) for escaped Cyrillic, and a Giskard test about generating escapes, not reading them. No source measures Claude reading escaped text, and how claude.ai presents text against structured content to the model is undocumented.
- **Source:** https://modelcontextprotocol.io/specification/2025-11-25/server/tools, read in full 2026-11-29; https://www.anthropic.com/engineering/writing-tools-for-agents, 2025-09-11 (summariser); https://community.openai.com/t/server-side-issue-high-token-cost-for-non-latin-characters-in-structured-output-descriptions/1332585; https://research.giskard.ai/blog/structured-output/
- **Checked:** 2026-11-29, by research-scout, for the review follow-up's item 10
- **Effect on traen:** tool results are served with `ensure_ascii=False` (`toolspec.served_json`), a size trim with no known downside, unmeasured in Claude's tokens; `\n` and `\t` inside a field are ordinary JSON and stay; applied: WORKLOG D203; **Status:** current, thin (a token count of one brief, escaped against raw, would settle the size)

### E-A111: Anthropic's context guidance supports a narrow request skipping the up-front reads (no test of a skill doing it)
- **Finding:** "Effective context engineering for AI agents" (2025-09-29): keep "lightweight identifiers" and load data "at runtime using tools" rather than "pre-processing all relevant data up front"; progressive disclosure lets an agent "incrementally discover relevant context"; aim for "the smallest set of high-signal tokens". The tool-search documentation calls on-demand loading an instance of this just-in-time retrieval. No source tests an instruction that a narrow request needs none of a fixed set of opening reads.
- **Source:** https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents, 2025-09-29 (summariser, read 2026-11-29); https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-search-tool, read 2026-11-29
- **Checked:** 2026-11-29, by research-scout, for the review follow-up's item 10
- **Effect on traen:** the skill says logging an activity, and nothing else, needs none of `plan_brief`, `athlete_overview` and `list_interactions`, and answering a check-in `list_interactions` alone, for its id; it keeps its safeguards (no plan change and no advice from recall without the brief); the safeguard is traen's own; the call record (`tool_calls`) shows whether a skipped read is followed by a plan write; extends E-A44 and E-A106; applied: WORKLOG D203; **Status:** current, inference

### E-A112: Nothing documents a difference between a nullable `anyOf` and a plain optional property
- **Finding:** Anthropic's "Define tools" shows optional parameters as plain typed properties left out of `required`, with no nullable example, and says `input_examples` show when to include optional parameters. The MCP specification (2025-11-25) takes `inputSchema` as JSON Schema 2020-12 and says nothing on the nullable form. No Anthropic or peer-reviewed source measures call accuracy for `anyOf [X, null]` with `default: null` against a plain optional property. The tool-search guidance: selection degrades past 30 to 50 tools; consolidate related operations.
- **Source:** https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools, undated, read in full 2026-11-29; https://modelcontextprotocol.io/specification/2025-11-25/server/tools, read 2026-11-29; https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-search-tool, read 2026-11-29
- **Checked:** 2026-11-29, by research-scout, for the review follow-up's item 10
- **Effect on traen:** an optional top-level parameter defaulting to None is published without its null branch (`toolspec._omitted_not_null`), matching Anthropic's examples; a size trim, not an accuracy fix; the server still accepts an explicit null; applied: WORKLOG D203; **Status:** current, silent

### E-A113: Anthropic's tool-eval recipe: realistic multi-call tasks, a verifiable outcome, the metrics beside accuracy
- **Finding:** "Prompts should be inspired by real-world uses and be based on realistic data sources and services"; "Strong evaluation tasks might require multiple tool calls—potentially dozens."; "Each evaluation prompt should be paired with a verifiable response or outcome."; "Avoid overly strict verifiers that reject correct responses due to spurious differences like formatting, punctuation, or valid alternative phrasings."; "As well as top-level accuracy, we recommend collecting other metrics like the total runtime of individual tool calls and tasks, the total number of tool calls, the total token consumption, and tool errors." On overfitting: "We relied on held-out test sets to ensure we did not overfit to our "training" evaluations."
- **Source:** "Writing effective tools for AI agents", Anthropic Engineering, https://www.anthropic.com/engineering/writing-tools-for-agents; published 2025-09-11, read verbatim 2026-12-01
- **Checked:** 2026-12-01, by research-scout (quotes confirmed verbatim by a second fetch), for the tool-text quiz and the data quiz
- **Effect on traen:** `scripts/eval/data_quiz.py`: real questions on the athlete's own data, each needing one to several calls, scored against an expected answer built from the stored tables, with calls, failed calls, seconds, tokens and characters read beside it; the quizzes' scorers accept the names, letters and values a question allows, not one spelling; the text quiz's questions are a tuning set, and a held-out set kept outside git confirms an edit (`--questions`); **Status:** current

### E-A114: Grade the outcome, not the path; run several trials; read the transcripts
- **Finding:** "Because model outputs vary between runs, we run multiple trials to produce more consistent results." "pass@k measures the likelihood that an agent gets at least one correct solution in k attempts"; "pass^k measures the probability that all k trials succeed." "So as not to unnecessarily punish creativity, it's often better to grade what the agent produced, not the path it took." "You won't know if your graders are working well unless you read the transcripts and grades from many trials." No number of trials is given.
- **Source:** "Demystifying evals for AI agents", Anthropic Engineering, https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents; published 2026-01-09, read verbatim 2026-12-01
- **Checked:** 2026-12-01, by research-scout (quotes confirmed verbatim by a second fetch), for the data quiz
- **Effect on traen:** the data quiz's verdict is the answer; the call path against the hand-written ideal is a diagnostic beside it, never a pass or fail; both quizzes report each item's pass count k of N; every wrong or wasteful run's transcript is kept for reading (outside git for the data quiz); three runs is this project's choice, not a source's; extends E-A23; **Status:** current

### E-A115: Test with each model that will use the text; a smaller model needs more detail, which is not the same as text that misleads
- **Finding:** "Test your Skill with all the models you plan to use it with." Haiku: "Does the Skill provide enough guidance?"; Sonnet: "Is the Skill clear and efficient?"; Opus: "Does the Skill avoid over-explaining?" "What works perfectly for Opus might need more detail for Haiku." About skills; the define-tools page has no such sentence, and no source calls a small model a probe for ambiguous text.
- **Source:** "Skill authoring best practices", https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices; undated, read 2026-12-01
- **Checked:** 2026-12-01, by research-scout, for the tool-text quiz
- **Effect on traen:** `scripts/eval/tool_text_quiz.py` asks two arms by default, Haiku 5.5 with thinking off and Sonnet 5.5 at `low`: a question every arm misses, with the passage it quoted, names text that misleads; one only Haiku misses needs more detail; thinking off is a harder bar than the athlete's Claude meets. Whether such a quiz predicts real tool use is untested: the weekly call report is the check; **Status:** current, inference

### E-A116: Description detail decides tool performance; a response should carry only what the next step needs
- **Finding:** "Provide extremely detailed descriptions. This is by far the most important factor in tool performance." A description says when to use the tool "(and when it shouldn't)" and caveats "such as what information the tool does not return". "Bloated responses waste context and make it harder for Claude to extract what matters." On Sonnet 5.5 and Opus 5.5 a forced `tool_choice` (any, tool) returns a 400; `auto` works.
- **Source:** "Define tools", https://platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools; undated, read 2026-12-01
- **Checked:** 2026-12-01, by research-scout, for both quizzes
- **Effect on traen:** the data quiz leaves `tool_choice` at auto and counts the characters of tool output each answer cost (one `week_review` with `detail=true` was 74,318 characters on 12-01); the text quiz sends no tools; extends E-A112; **Status:** current

### E-A117: claude.ai's code sandbox cannot be shown to read a connector's output; its network egress is a separate setting
- **Finding:** Egress levels: Off, "Package managers only (default)", an allowlist, all domains; Team and Enterprise owners set it, individual plans toggle "Allow network egress" (an allowlist for them is not stated). MCP traffic is apart: "Network communication remains possible through those connections regardless of the network egress setting." No source found says a connector tool's result, resource or embedded resource reaches the sandbox's files without Claude copying it into code.
- **Source:** "Create and edit files with Claude", https://support.claude.com/en/articles/12111783-create-and-edit-files-with-claude; undated, read 2026-12-01
- **Checked:** 2026-12-01, by research-scout, for the general data access design (feature development)
- **Effect on traen:** bulk tables for Claude's own code have no documented hand-off, so the design computes on the server (the project's `data-access-design/DESIGN.md`); **Status:** current

### E-A118: Connector file downloads (beta) are for directory-listed connectors; one result stays under ~150,000 characters
- **Finding:** "File transfers are in beta and use an experimental MCP extension ... Expect breaking changes." A tool lists downloads in `_meta["io.modelcontextprotocol/files"]` with a signed URL that Anthropic's servers fetch, only for a connector linked to its Connectors Directory listing ("If a connector isn't linked, Claude sends it no files"), from approved hosts, on MCP 2026-07-28; 30 MB a file. The page does not say the file lands in the code sandbox. The result cap stays "~150,000 characters" (240-second timeout); what claude.ai does above it is not stated, and `anthropic/maxResultSizeChars` is Claude Code's only.
- **Source:** "Support file uploads and downloads", https://claude.com/docs/connectors/building/files.md; "Build an MCP server for Claude", https://claude.com/docs/connectors/building/index.md; undated, read 2026-12-01
- **Checked:** 2026-12-01, by research-scout, for the general data access design
- **Effect on traen:** out of reach for traen's custom connector; a bulk read must answer far under the cap (the design caps a query's answer at 40,000 characters); six months of `wellness` (about 200,000 characters, the hard quiz) is over it; extends E-A10; **Status:** current

### E-A119: Programmatic tool calling is stable on the API but excludes MCP connector tools; the API sandbox has no network
- **Finding:** A tool opts in with `allowed_callers` naming the code execution tool (`code_execution_20260120` or later); Sonnet 5.5 is supported. "The following tools cannot be called programmatically: Tools provided by an MCP connector". The code execution container: "Internet access: Completely disabled".
- **Source:** "Programmatic tool calling" and "Code execution tool", https://platform.claude.com/docs/en/agents-and-tools/tool-use/programmatic-tool-calling and https://platform.claude.com/docs/en/agents-and-tools/tool-use/code-execution-tool; undated, read 2026-12-01
- **Checked:** 2026-12-01, by research-scout, for the general data access design
- **Effect on traen:** the data quiz's API loop cannot reproduce a connector-to-sandbox path, so a design that needs one could not be measured there; a server-side query can; **Status:** current

### E-A120: Code over many tools: aggregate where the data is, return few rows
- **Finding:** Anthropic: "Every intermediate result must pass through the model"; with code, "The agent sees five rows instead of 10,000"; a sandbox adds "operational overhead and security considerations that direct tool calls avoid". Cloudflare: "LLMs are better at writing code to call MCP, than at calling MCP directly", reading back "only the final results it needs"; no benchmark figures. Neither says when a specific tool still wins, and both assume a sandbox the agent controls.
- **Source:** "Code execution with MCP", Anthropic Engineering, https://www.anthropic.com/engineering/code-execution-with-mcp, published 2025-11-04; "Code Mode", https://blog.cloudflare.com/code-mode/, published 2025-09-26; read 2026-12-01
- **Checked:** 2026-12-01, by research-scout, for the general data access design
- **Effect on traen:** with no sandbox reachable in claude.ai (E-A117), the same principle is served by a query language on the server, over the athlete's own rows; a short fixed read keeps its tool; **Status:** current, inference

### E-A121: Text-to-SQL benchmark scores are unreliable; no small-schema figure for current models
- **Finding:** "BIRD Mini-Dev and Spider 2.0-Snow have error rates of 52.8% and 62.8%" in their own annotations; rescoring on corrected subsets moved agent results "from -7% to 31% (in relative terms)" and ranks by up to nine places. No primary source gives current models' accuracy on a small documented schema.
- **Source:** Jin, Choi, Zhu, Kang, "Pervasive Annotation Errors Break Text-to-SQL Benchmarks and Leaderboards", https://arxiv.org/abs/2601.08778, submitted 2026-01-13; read 2026-12-01
- **Checked:** 2026-12-01, by research-scout, for the general data access design
- **Effect on traen:** a query tool's accuracy is measured by traen's database-checked quiz with held-out questions (E-A113, E-A114); **Status:** current

### E-A122: Row-level security under model-written SQL: a tenant held in a session setting can be changed by the query
- **Finding:** PostgreSQL: "Some parameters can only be changed by superusers and users who have been granted SET privilege"; a custom dotted setting such as `app.athlete_id` is not among them (general PostgreSQL behaviour, not stated on that page), so `set_config` inside a query can change it. Views apply "the row-level security policies of the view owner" unless `security_invoker = true`; leakproof functions may run "ahead of the row-security check"; referential integrity checks "always bypass row security".
- **Source:** PostgreSQL docs, https://www.postgresql.org/docs/current/ddl-rowsecurity.html, /sql-createview.html, /sql-set.html; current version, read 2026-12-01
- **Checked:** 2026-12-01, by research-scout, for the general data access design
- **Effect on traen:** traen's policies read `current_setting('app.athlete_id')` (`traen/db/session.py`, `traen/db/tenancy.py`), so model-written SQL must never run on the live database; a per-call copy of one athlete's rows keeps athletes apart by construction; **Status:** current

### E-A123: Locking down an in-process SQL engine: SQLite's authorizer, limits and progress handler; DuckDB's settings are not a sandbox
- **Finding:** Python `sqlite3`: `set_authorizer` returns OK, DENY or IGNORE per operation; extension loading is off unless enabled; `setlimit` caps runtime limits such as attached databases; a non-zero return from `set_progress_handler` "will terminate the currently executing query"; `execute` takes one statement. DuckDB: `enable_external_access = false`, then `lock_configuration`; "The order of the statements matters"; DuckDB "executes SQL with the full privileges of the user running it", and the settings "are not a substitute for proper sandboxing".
- **Source:** https://docs.python.org/3/library/sqlite3.html; https://duckdb.org/docs/2.0/operations_manual/securing_duckdb/overview.html; undated, read 2026-12-01
- **Checked:** 2026-12-01, by research-scout, for the general data access design
- **Effect on traen:** the design's query runs on an in-memory SQLite copy behind an allowlisting authorizer, `query_only`, zero attached databases, a time limit and row and character caps; DuckDB is the fallback, its lockdown order read first; **Status:** current
