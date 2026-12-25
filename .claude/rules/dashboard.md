---
paths:
  - "web/**/*"
  - "DESIGN.md"
  - "docs/design/**/*"
  - "scripts/ui_review/**/*"
---

# The dashboard

- `web/` (Svelte, built to `web/dist`) is served single-origin by the app, which stores each page until its
  data changes. Rebuild it (`npm --prefix web run build`) when `web/src` changes, then `traen serve`.
- Screens follow `DESIGN.md` and the approved design brief it rests on (`docs/design/brief.txt`).
- Six design skills sit in `.claude/skills/` for screen work: `frontend-design`, `impeccable` (D210),
  `emil-design-eng`, `review-animations`, `mobile-native` and `web-design-guidelines` (D211). They work inside
  those two documents, which win where they differ (sentence case, not Title Case), so impeccable's `init` and
  `document` are not run here.
- The browser for a screen is the repository's Playwright or Chrome DevTools server (`.mcp.json`), or
  `scripts/ui_review/`.
