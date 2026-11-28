---
summary: "On a wide screen, the week beside the open session."
intent: active
built: done
depends_on: [session-screen]
---

# Split view

Where the screen is wide enough for both, a row opens [its session](../../session-screen/README.md) in a panel beside the week rather than
on its own page, so the athlete can read session after session without losing the week. The week keeps a
phone's width on the left. The panel opens on the athlete's pick when it is in the shown week, else
today's session, else the week's first. Each pick starts at the top of its session, and nothing of the
last one (its scroll, an open section, a draft) carries over.

On a narrower screen, a tablet's included, the week is one centred column and a row opens its session on
its own.

## Works when

- AC-1: WHEN the athlete picks another session in the week THEN the panel shows it from its top, with
  nothing of the last session carried over.
- AC-2: WHEN the athlete steps to a week that does not hold their pick THEN the panel shows that week's
  session for today, else its first.
