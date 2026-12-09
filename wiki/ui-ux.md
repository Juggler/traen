# UI/UX

The design source of truth is the approved [design brief](design-direction/traen-design-direction.txt):
"the precision of a training instrument with the photographic character of an endurance field
guide". The [image library](design-direction/README.md#the-image-library) supports it.

The values live in one file: [`web/src/lib/tokens.css`](../web/src/lib/tokens.css). The owner
chose them on 2026-10-03 ("C tuned": one typeface, Archivo, at two widths; the cool neutral
palette with one orange accent; the type scale, radii and spacing as the file names them).
[`tokens.pairs.json`](../web/src/lib/tokens.pairs.json) declares every colour pair the screens
use. The server names no colour: a chart takes its own from the tokens.

Scope: the SPA (`web/`, Svelte 5 → `web/dist`), served single-origin behind Google login. **Rebuild
it (`npm --prefix web run build`) whenever `web/src` changes.** Its screens are Today, Calendar,
Plan (the plan above the sessions, its tab shown once there is a goal, phase, week, gate or rule),
Session, Activity and the activity list, Stats, Profile (overview, zones, suggestions,
notifications) and Login.

## Experience principles

The athlete sees at once what matters now and can open the detail behind it. The same language
serves tired eyes, brief visits and deeper analysis. It is designed for the phone first; nearly all
traffic is mobile.

- **Numbers carry the hierarchy.** Duration and the main target, in absolute units when they
  resolve, are set larger than the session's title, in tabular figures with the unit beside them.
- **Photography is part of the interface**, chosen for the sport and the session and integrated
  through curved crops, never set behind text. It never sits under or over a figure, a target or
  a control, and a screen without a fitting photo still holds its composition.
- **The plan's words sit beside what they are about**: a session's purpose and notes on the
  session, a check-in where it is answered.
- **It must never look like an "AI product."** No futuristic, neon or glassy chrome; no chat
  persona; no gamified badges or streaks; no motivational slogans.

The non-negotiables:

1. **Cool white and soft silver, deep black ink.** The page is `--app-bg`, cards are `--surface`,
   panels inside them `--surface-2`. Photographs are black and white with one small item in a
   muted accent orange (the image library's style), so they add no colour beyond the accent.
2. **The orange accent is selective.** The fill (`--accent`) marks only the primary action, a
   selected state and one highlighted mark per chart (a photograph's one orange item aside).
   White text sits on it only as a bold label of 18.66 px or more (3.58:1). Orange text, and a
   fill behind a small white label, use the darker text accent (`--accent-text`). If orange is there to make something pop, remove it.
3. **One typeface, two widths.** Archivo throughout. At 62 % width (`--font-display` with
   `--display-stretch`) it sets screen titles, session titles and key figures; at full width, the
   text. A display title adds `--display-word-space` to its word space, which at that width is too
   narrow to part the words ("Easy run" read as "Easyrun"). Uppercase belongs only to the screen
   title and the wordmark; module labels are in sentence case.
4. **Surfaces are softly sculpted, selectively.** The large radius (`--r-hero`) and the shaped
   photo belong to the session card; other cards are quieter (`--r-card`), and tables, charts and
   controls stay orderly. Fine contour lines (`--contour`) play a supporting role and never run
   under text.
5. **Status is never colour alone.** Done, partial, missed and "keep an eye on it" (`--warn`) each
   come with a word or an icon. Training zones wear the zone colours a watch uses (grey, blue,
   green, amber, red, a plum sixth rank), by the zone's intensity rank, always beside the zone's
   name or the step's figure (`DESIGN.md`, Colour).

## Design system

- **Tokens**: `web/src/lib/tokens.css`, the only place a colour, typeface, size, radius, space or
  motion value is named. Components read them through `var(--…)`; `ui-colour-literals` fails a
  literal anywhere else.
- **Lines**: `--border-1`, `--divider` and `--border-2` only decorate; a control's edge is
  `--border-control` (3:1).
- **Disabled buttons, as few as possible**: a button that sends what the athlete wrote is never
  disabled for an empty box; pressed empty, it says what it needs and puts the cursor there (a grey
  Send read as broken to every reviewer on 12-02; the GOV.UK Design System, "Disabled buttons":
  they "can confuse some users, so avoid them if possible"). Where one must be disabled, it is a flat
  panel (`--surface-2`, its label in `--ink-3`, no edge), never dashed and never faded (a disabled
  field keeps a dashed edge: a field with none reads as plain text). It stays focusable
  (`aria-disabled`) and says why it cannot act, as its description: under it once focused or
  pressed, or at once where the reason is not obvious (`Button.svelte`, `reason` and `explain`).
- **Components**: `web/src/lib/components/` (the intensity profile, the session card, the figure
  block, the photo frame, among others).
- **Cards**: one card, `.card` in `web/src/app.css` (`--surface`, `--r-card`, `--shadow-card`, no
  line around it); a screen's own `.card` rule adds only padding and layout. A recorded activity in
  a list is `activity/ActivityRow.svelte`, on Today and the Activities list alike.
- **Photos**: `web/src/lib/photos.js` picks one photo per session or activity, deterministically
  from its sport and context, from the bundled renditions (`web/src/lib/images/`, written by
  `scripts/images/renditions.py` from the catalog and the masters, which are kept outside the
  repository: [design direction](design-direction/README.md)). **Photos are bundled into the image**
  (owner, 2026-10-03), so each rendition has a byte budget (`ui-image-budget`).
- **Data rendering**: the Structured Authoring Contract is what makes exact set-tables possible:
  every fixed quantitative fact lives in a structured field, never in a `description`, so the
  front-end never parses prose.

## Charts

Stats draws with a small SVG chart kit (`web/src/lib/components/stats/`), one component per kind of
plot, each loaded when its card first mounts. Every chart follows these rules:

1. **One chart, one question.** The title names the question; the takeaway answers it with a
   comparison, a change or a number against a target, as one factual sentence with a number. It
   never repeats the title.
2. **The future goes on the same axis as the past.** A series the plan touches runs through today
   into the plan: history solid, drafted weeks outlined or dashed, and a "today" line.
3. **Show the horizon honestly.** Numbers only where weeks are drafted, and nothing past them: never
   an extrapolated curve. The season plan (phases, goals, gates) is on the Plan screen, read from the
   plan store, and on no chart; nothing reads the old season row (`season-row-dormant`). A
   week's role, intent and phase from the plan show beside the week on Today and the Calendar, never
   on a chart.
4. **No verdicts the data cannot carry.** CTL/ATL/TSB keep their "description of training, not
   fitness" label; nothing reads "on track"; ACWR and ramp have no universal safe zones.
5. **One highlight per chart**, in the orange accent: today's bar, the key session, the current
   week, a record. Everything else is ink, grey or muted tints, except colour that carries a
   meaning (`DESIGN.md`, Colour): zones, the load chart's lines and TSB bands, an activity's
   heart rate, power and pace. A load figure never wears a traffic light.
6. **Sports are told apart by glyph, label and position** (small multiples), never by a rainbow.
   Status is shape plus fill plus an icon or a word, never colour alone.
7. **One y-axis per chart.** Different units get their own panels; mixed-scale series are never
   stacked on a shared axis.
8. **No invented data**: no smoothing on daily data, no lines bridging sparse readings, isolated
   points drawn, and a partial period drawn and labelled as partial, never compared as a full one.
9. **One source per question.** A chart reads the same analytics a tool serves (the load model,
   the forecast, the threshold pipeline, the execution report), so the athlete and their Claude
   never see two answers.
10. **Believable data.** Records pass a plausibility check, commutes are attributed as
    commitments, and unclassified sessions are counted and named, never silently dropped. Axes,
    units and a legend wherever one is needed.

### The Stats card

Every card reads in one order, and holds little: its title on one line; one big number with its unit
and caption; the chips; the plot; one sentence; and a note only where the view has one (CTL's, and the
Years cards' naming the years whose load is mostly estimated). A card has at most **two rows of chips**,
each one way of choosing (a sport, a measure), and a **row of ranges** (3m, 6m, 1y, 2y) after them where
its data reaches back. The chips choose the option: the plot, the number and the sentence follow them.
A combination with no option keeps its chip where it is, drawn disabled (struck through, `aria-disabled`,
its reason on a pointer, passed over by the arrow keys), so no row moves: with Km chosen, All and
Strength are disabled. A range offered is one the data reaches (with a week's grace), a row holds at
least two, and the card opens on the range that was its window; the number and the sentence for each
range are built on the server, and the client only draws the plot from where the range starts, so a
sentence that names a window names the one chosen. A card with one option draws no chips, a chip with
no number draws no figure, and with no plot the sentence takes the plot's place. A plot has at most
three legend entries and one orange mark, x-axis labels thinned so they never collide (a long axis keeps
January, which names its year), and a today line where it crosses today. On a phone the rows wrap: a
card's chips and ranges never take more than two lines but Weekly volume's, whose two rows of chips and
its ranges take three, and its plot keeps 280 px.

A phone swipes the cards one at a time, and each fits one screen at 390 x 844 with the page not
scrolling: the plot takes what the card's words leave, and nothing stands above the cards (the top tiles
went in WP24). Wider than 720 px the same cards lay out in a grid under their chapters' headings, with a size
control beside the index: Small fits as many columns of at least 440 px as the window has room for (three
at 1920 px, two at 1280), Medium at most two and Large one, so a narrower window may give a size the
columns of the one below it. Each size draws its plots at a fixed height that grows with it (260, 360 and
480 px) while text keeps its size, and the browser keeps the choice. A phone held sideways shows the
plot alone, and neither it nor the swiped reel has the size control. No card has a photo. The cards,
their chapters and their order are `web/src/lib/views.js`.

## Copy

The `ui-copy-plurals` check enforces the count rule; the rest is review.

- **Voice.** Factual, concise and training-specific, in the second person ("you"); the system
  rarely speaks in the first person.
- **Vocabulary.** Planned · Completed · Missed · Modified · Build · Recovery · Peak · Taper ·
  Threshold · Endurance · Tempo · VO₂max · Strength · Load · Volume · Distribution · Event · Block ·
  Session. "Session", never "workout"; CTL, ATL and TSB are never "fitness", "fatigue" or "form"
  (E-S95).
- **Never**: "AI says", "Your coach thinks", "Smart recommendation", "Magic", slogans,
  exclamation marks, emoji, streaks or badges.
- **Chart takeaways are factual statements, not advice**: "Best 20-min power in six weeks:
  338 W.", not "I think we should adjust your plan."
- **Labels and buttons are in sentence case**, and an action keeps its name through its flow:
  "Publish", then "Published".
- **Counts agree with their number**: `1 session`, `3 sessions`, never `session(s)` (`fmt_count`).
- **Micro-formatting.** Dates: `Tue 14 May` (no year unless ambiguous). A duration read on its own
  carries its unit: `45 min` under an hour, `1:30 h` from an hour (`fmtDuration` in
  `web/src/lib/durations.js`), never a bare `1:30` and never `45m`, which reads as metres on a swim.
  A chart's day labels may be bare `h:mm` when the chart names the unit once. A step, hold or rest
  of a session: `20 s` under a minute, then `1:30 min`, `10 min`, and `4:35 h` from an hour
  (`duration_text`, `stepDuration`), never a decimal minute such as `0.33 min`. Intervals:
  `3 × 12 min`, `8 × 200 m`; recovery: `6 min easy`. Ranges: an en dash without spaces, low number
  first (`240–256 W`, `4:33–5:08 /km`), and an arrow between zones (`Z1 → Z2`). Paces: `4:18 /km`,
  `1:38 /100 m`. Power: `248 W`. Load: `96 TSS`.
- **Units are set smaller and quieter than the number they follow.**

## Accessibility: the floor

The owner set this floor; it applies to **new and changed UI**, and a screen you touch is a screen
you bring up to it. The
[UX requirements](design-direction/evaluation/ux-requirements.md) state it with explicit thresholds
(UX-014).

1. **Keyboard-operable.** Every interactive control reachable and usable without a pointer; focus
   visible.
2. **Labelled.** Icon-only controls carry an accessible name; form inputs have labels.
3. **Contrast.** Text at least 4.5:1; large text (24 px, or bold from 18.66 px) and non-text UI (a
   control's edge, a focus ring, a chart mark a reader needs) at least 3:1. `ui-token-contrast`
   checks every pair declared in `tokens.pairs.json`; declare a new pair when a component composes
   one.
4. **Colour is never the sole carrier of meaning.**
5. **Reduced motion respected.** Motion only orients (a sheet, a selection, a screen change), lasting
   150 to 300 ms; `app.css` stops it all under `prefers-reduced-motion`.

Primary actions, navigation items, row actions and the answers of a check-in are at least 44 × 44
CSS px; a 0 to 10 scale takes two rows, 0 to 5 and 6 to 10 (owner, 2026-12-02). A chart's mark that
opens a page (a week's bar, a best effort) is as wide as the chart draws it, since a finger's first tap
only shows its readout and the second opens it (`web/src/lib/stats/pointer.js`). A new screen opens
at its top, and Back or Forward returns to where a screen was left (`web/src/lib/scrollMemory.js`).

## Responsive behaviour

- **Designed at 390 px; verified at 375 and 430 px, at 768 px and at 1280 px.** Wider screens keep
  the mobile composition in a centred column, with the side navigation on desktop; they never get a
  composition of their own, with two exceptions by the owner's call: Stats lays its cards out in a
  grid, and from 1360 px the Calendar shows four weeks as rows of days beside each week's figures
  (WORKLOG D220, `wiki/product/ui/calendar/wide-grid/`), verified at 1360, 1440, 1920 and 3440 px.
- Mobile chrome is `BottomNav.svelte` + `PullToRefresh.svelte` in `AppShell.svelte`; desktop is
  `SideNav.svelte`. Horizontal page scroll is a defect at every supported width; wide content
  scrolls inside its own container.

## Reviewing a screen

How a screen is judged and a redesign chosen (WORKLOG D209): measured facts, blind reviewers who
agree, then sketches compared blind. The tools are `scripts/ui_review/`; each file's header says how
to run it.

1. **Capture.** `snapshot.js` freezes a screen into one HTML file, and `render.py shoot` draws it
   390 px wide and whole, the navigation at its foot, and measures it (`measure.js`: text styles,
   off-scale spacing, left edges, truncated text, tap targets, contrast, repeated text, card gaps).
   Two sources: production, through the built-in browser on the owner's PC, which is signed in
   (real text: Claude reviewers only, kept outside git); and the synthetic athlete on a busy day,
   `pytest -m ui_review`, which any reviewer may see, with a tap-through video on request. The
   two score alike (12-02: Today 6 and 6, Session 4–5 and 5–6), so the synthetic one stands in.
2. **Diagnose, blind.** Each reviewer gets the picture and `questions.md`'s *Diagnose*, nothing
   else: three fresh Claude runs (`panel.py`), and Neon, Astra and Fable on the synthetic picture
   (wiki/workflow.md, "Consulting the advisors", told to read nothing but the picture); Neon also
   judges the video's interactions.
3. **Read the agreement.** A finding most reviewers name is acted on; a finding one reviewer names,
   only when a measurement or a rule on this page backs it. A measurement overrules an eye: three
   reviewers called the header's grey text low in contrast, and every pair measured passes. A
   finding against an owner's decision (Today's cards of equal weight, the uppercase screen title)
   is reported, not built.
4. **Sketch.** Two variants as patches on the snapshot (`render.py sketch`): B fixes the agreed
   findings in place, C is bolder within the rules. A patch is CSS and, where CSS cannot reach, a
   little script, so one patch draws on the production and the synthetic snapshot alike; it is a
   sketch of what the Svelte change would do, not the change.
5. **Compare, blind.** The current screen and the sketches, lettered in a new random order for
   each reviewer, with the screen's tasks (`panel.py compare`; the advisors on the synthetic set).
   The majority's first choice wins, with what the panel says to borrow from the others.
6. **Build and read back.** The winner is built as a pull request with the gallery's before and
   after; once deployed, the live screen is captured and measured again.

## Validation

- **Unit tests**: `npm --prefix web run test` (vitest) covers the pure `lib/` logic.
- **Browser smoke and screen floor** (`tests/traen/e2e/`): real chromium against the real app
  serving the built `web/dist`: login → Today → the week → opening a session, held to the floor on
  the screens it visits (mobile chrome at 375 px with no horizontal scroll, the session focusable
  and openable with Enter, no visible control without an accessible name). Failure screenshots and
  console logs land in `.smoke-artifacts/`.
- **Stats, card by card** (`tests/traen/e2e/test_stats_cards.py`): every card, each chip of each row
  with the others on their first, every range and the choices that disable a chip, at 390 x 844 on a
  touch phone (the page does not scroll, nothing is cut off, no two labels overlap, every control is
  44 px) and in the grid at 1280 x 800, and every card in each size at 1280 and 1920 px, each drawing its
  plot on the seed's ten synthetic years.
- **The screen gallery**: `python -m pytest tests/traen/e2e -m gallery` captures every screen at
  375, 390, 430, 768 and 1280 px, in the full, empty, error, long-text and signed-out states, with a
  cold-load request log, into `.gallery/<label>/` (gitignored). It is evidence, not a gate.
- **The UI guards** in `scripts/harness/web_ui.py` hold the token discipline (`ui-colour-literals`,
  `ui-token-contrast`, `ui-image-budget`, `ui-copy-plurals`).
- **Before saying what a screen shows, trace it**: every constructor of the row type, each
  producer's filter (a severity, a kind, a first-N slice), then the client's own list and filter
  code under `web/src/lib/`. A list of consumers is not proof. Read the action builder
  (`sessionView.js::sessionActions`) before designing a flow around a button: a state may offer no
  such button.
- Debugging the SPA: `read_console_messages` misses uncaught errors (inject `window.onerror`); diff
  against `origin/main` first, and compare the bundle hash in a stack trace (`index-<hash>.js`)
  with a fresh build's to tell whether the deployed build is the source you read; a worktree
  preview needs its own Vite server, because the preview tool serves the primary directory.
- **An `$effect` that only starts a fetch** reads the key it tracks and wraps the call in
  `untrack`, and the store keeps a non-reactive in-flight guard (`App.svelte` does this
  throughout). Otherwise everything the action reads before its first `await` becomes the effect's
  dependency, and the action's own write re-runs it: a loop Svelte's depth guard trips only when it
  is synchronous.
- **Running the SPA locally.** A small mock backend on `:8000`, Vite's proxy target, whose
  payloads are built with the real models in `traen/schemas/dashboard.py`, renders it without
  Postgres or Google. Give it full data (past sessions with an `execution` and an `activity_key`):
  minimal data leaves components unrendered and hides the bug. The whole app runs as
  `traen serve` with `AUTH_MODE=dev` and `DEV_SUBJECT` naming a user `traen users add` provisioned,
  on a throwaway database bootstrapped by `traen coach upgrade`; `traen serve` sets the fail-closed
  tenancy itself, and a hand-rolled uvicorn launcher needs `TRAEN_REQUIRE_EXPLICIT_ATHLETE=1`.
