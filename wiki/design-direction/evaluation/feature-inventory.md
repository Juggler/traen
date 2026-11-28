# Feature inventory

Everything the athlete can do in the app, screen by screen. A screen must keep every item on its
own list (FEAT-008: nothing the athlete can do is lost in a redesign). This is
the redesign's inventory (milestone m003, 2026-10-03) trimmed to the final design on 2026-10-29:
the Coach screen, coach messages, the inbox's decisions and health screens, "Ask coach", the Logs,
Wiki and Admin pages, the illness form and the held and readiness-rules lines are gone
([decisions](../../decisions.md) D2, D3, D5 and D6's defaults).

## The redesigned screens (FEAT-002)

Today, Session, Week (the Calendar tab) and Stats have layouts built from the brief: each leads
with the thing at hand, then its target or result, then the explanation and the available action,
and each has one primary action. Activity review (the activity page's Overview tab) was planned
for the same layout and was not built; it keeps its earlier layout.

## The restyled screens (FEAT-003)

Profile and its sub-pages (overview, zones, suggestions, notifications), the activity list, the
activity page's other six tabs, Login and the app shell take the tokens, type and shared components
without a new layout.

## What must stay (FEAT-008)

- **Today** (D161): the day's sessions, one compact card each that opens the session; the week's
  progress; the daily work; the day's check-ins from the athlete's Claude (0–10 scales, yes/no and
  free-text questions, answered in place); readiness; recent activities.
- **Session:** the structure table; the completion toggle (it locks after a device match); comments;
  fuel; gear; the swim-report composer; the post-session record; strength logging, clock and
  progression; the expected response where one is recorded.
- **Week:** unplanned and commitment rows, the Today jump, week navigation and the desktop split
  view.
- **Activity:** all seven tabs, sensor caveats and weather.
- **Stats:** the 18 cards in their four chapters (Training, Progress, Body, Years), swiped on a phone
  and in a grid on a wide screen; the grid's size control (Small, Medium, Large), which the browser keeps;
  the index sheet with "Choose and order"; immersive landscape mode; each card's chips, up to two rows
  (a sport and a measure: TSS, hours, kilometres), a chip the others rule out drawn disabled; each
  card's ranges (3m, 6m, 1y, 2y) as far as its data reaches; and links into activities from the best
  efforts and the personal bests. Weekly volume took Weekly load's place and Weekly hours' chips, and
  the Years chapter holds Year over year, Year by year and Months by year (WP24). The three headline tiles were removed on the owner's call
  (2026-11-08, WP24).
- **Profile:** the overview (physiology, thresholds, zones, injuries), the zone tables, the
  suggestion box, and the two notification switches (Check-ins, Plan changes) with the device's
  enable and test controls.
- **Shell:** sync, pull-to-refresh and the freshness stamp.

## Targets, profiles and photos

- **FEAT-004:** sessions show absolute targets wherever the athlete has the relevant threshold
  (watts, pace per kilometre, pace per 100 m, heart rate), resolved on the server through the
  threshold pipeline. Without the threshold the relative target shows, labelled as relative.
- **FEAT-005:** every planned session shows an intensity profile whose shape follows its structure,
  drawn from per-step durations and intensities the server computes; a step with no resolvable
  duration (an open step, a distance step without a speed or CSS threshold, strength) shows as
  unresolved, never as an invented shape.
- **FEAT-006:** photographs from the image library appear where the brief places them: prominent on
  Today and Session, slim on Week. Activity review shows none: its small, contextual photo was
  planned and not built. Stats has none: its last two, on HRV and resting heart rate, were removed
  on the owner's call (2026-11-08, WP24). Each is chosen deterministically from the session's sport
  and context and served as a compressed rendition bundled with the app.
