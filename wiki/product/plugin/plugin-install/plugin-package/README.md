---
summary: "One manifest, one server address and one skill; a release raises its version in two places together."
intent: active
built: done
---

# Plugin package

The plugin is what Claude installs. traen's repository is its marketplace and lists exactly one plugin,
traen. The plugin holds a manifest with its name and version, one remote server (the app's own address
with the tool path) and one skill, athlete-notes, with the Project block it hands over. It carries no
commands, agents, hooks or other skills: all of traen's tools and nothing else (the owner's decision of
16 October 2026), widened by the one skill (WORKLOG D72).

A release raises the version in the marketplace entry and the manifest together; Claude Code reads the
manifest's, and which one claude.ai reads is not documented. The server address is the deployed app's own
origin, so the plugin always reaches production. A new file in the package needs its own decision.

## Works when

- AC-1: WHEN the plugin is released THEN it holds only its manifest, its one server and the one skill's
  two files.
  verified: mcp-surface
- AC-2: WHEN the marketplace's version differs from the manifest's THEN the release is refused.
  verified: mcp-surface
- AC-3: WHEN the plugin's server is anything but one HTTP server at the deployed origin's tool path THEN
  the release is refused.
  verified: mcp-surface
