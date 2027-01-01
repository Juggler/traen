# DESIGN.md — how traen looks and behaves

The visual direction and the rules for every screen of the dashboard (`web/`). It rests on the
approved [design brief](docs/design/brief.txt) ("the precision of a training instrument with the
photographic character of an endurance field guide") and the values in
[`tokens.css`](web/src/lib/tokens.css), chosen by the owner on 2026-10-03 ("C tuned"), its colours
since 2026-12-13 in palettes (Colour, below). The brief
predates the final design: the coach the athlete talks to has one page, Coach, a conversation
(the owner, 2026-12-19; Coach, below); everywhere else, where the brief puts a coach in the
interface, read the plan's own words and the athlete's check-ins beside what they are about. The
rules code cites by number (the non-negotiables, the chart rules, the accessibility floor) are at
the foot of this page; keep their numbers when they change. The rounds of the redesign and their
open list: `git show 6627d08a6:wiki/design-log.md`.

## The idea

traen is read on a phone, before and after training, often tired. Each screen answers one question
at a glance (what is today, what is this session, how did it go, where is the week) and holds the
detail one tap below. It should feel like a well-made instrument: exact figures in a strong
condensed face, quiet structure, one colour that means "act here", the colours a watch gives
intensity wherever intensity is drawn, and photographs that remind the athlete of the road and the
pool. Calm, dense where density helps, never decorated.

## What already works, and stays

- **Archivo at two widths.** The 62 % display width for screen titles, session titles and key
  figures; full width for text. The figures are the loudest thing on a screen.
- **A light page, deep ink, one orange.** The default palette, Mediterranean track (the owner,
  12-13), is warm white and soft apricot with a clay orange; classic, the first, cool white and
  silver with a red-orange. The accent marks the one action, a selection and one chart mark. Among
  the states, green is done. Colour beyond that carries a meaning the athlete already reads on a
  watch (zones, load) or marks the data, never decoration: see Colour below.
- **Black-and-white photos with one orange item**, cut by a curve, on the session card and Today's
  cards only.
- **The intensity profile**, the week's bars and the 0 to 10 check-in in two rows of 44 px buttons
  (the owner, 12-02).

## Principles

1. **An object is a card; a screen is a sheet.** A card holds one thing the athlete can open or
   answer: a session, a check-in, the week, a list. Inside an opened screen, the parts of the one
   thing it shows (how it went, structure, purpose, kit, notes) are sections of one sheet under its
   card, divided by inset hairlines, not a stack of floating cards. Never a card in a card, never a
   grid of grey tiles for figures: figures sit in rows on the sheet.
2. **Figures lead.** A section opens with its figure or its answer, then its label, then the
   explanation. A label is small, sentence case, `--ink-2`; a value is `--ink-0` in tabular
   figures, its unit smaller beside it. Two figures or more make one row, never a column.
3. **One look for each state, everywhere.** Done is the done surface and a tick in a green disc,
   on Today's card, the opened session, the activity and the week alike; never a chip on a card
   that is already green, and never said twice. Partial, modified and missed say their word with
   their mark. Planned says nothing: the date already does.
4. **One action vocabulary.** The orange fill is the single thing to do now (mark it done, send the
   swim, log the sets); a done session has none. A secondary action is an outline button. Going
   somewhere is a row with a chevron, or a button that names the place. An inline action is an
   underlined word. The same action looks the same, in the same place, on every sport.
5. **Quiet chrome.** The six top-level screens carry their uppercase title. An opened screen (a
   session, an activity, the list, a suggestion) leads its bar with Back, named for the screen
   beneath it, and keeps Sync where every screen has it. Its own card carries its title.
6. **Show what the moment needs.** On a session of today or before, its action comes first, right
   under its card: after training the athlete opens it for that. A session ahead reads target,
   structure, kit, purpose. Once done, one screen says all of it with nothing left to open (D305): the
   card says what was done (each figure over the plan's where they differ), then how it went (the
   trace with the plan drawn on it, each effort against its target, time in zone), what the athlete
   adds, every other figure, and the plan it answered, with what the coach made of it
   under its purpose (the key part's figures open with a tap; nothing is drawn until the coach has
   assessed it). An answer already given is one line with "Change", a swim's logged sets one fold to
   write again after them, and there is one place to write.
   An activity no session planned is the same screen without the plan; a recording of a planned session
   opens the session. A long list (laps, changes, shoes) shows its first items and folds the rest.
7. **Words, not handles.** The screen speaks to the athlete: text Claude wrote reads as words (the
   store's ids and rule numbers it cites are not shown, a plan code only where it is the reference the screen
   lists), and a sentence written for the athlete's Claude (a sensor caveat, a rule's reasoning)
   is not set on the screen, except in Memory, which is there to show it. No sentence explains the system ("so it has no intensity profile");
   what is absent is simply not drawn.
8. **Motion only orients.** Transform and opacity only, ease-out (`cubic-bezier(0.23, 1, 0.32, 1)`),
   never ease-in: a press 120 to 160 ms (`scale(0.97)`), a section opening 200 to 240 ms, a sheet
   rising 300 to 400 ms on `cubic-bezier(0.32, 0.72, 0, 1)`. Nothing on load, on a tab switch or on
   a toggle pressed many times a day; none under reduced motion (`emil-design-eng`,
   `review-animations`; Apple's HIG).

## The system

- **Type roles** (tokens name the sizes): screen title `--fs-screen` display uppercase; session title
  `--fs-title` display; hero figure `--fs-figure` display 800; section heading `--fs-lead` 700;
  body `--fs-body`; row title `--fs-ui` 600; label and meta `--fs-meta` 500 `--ink-2`; caption
  `--fs-caption`. A new screen uses these roles, not new sizes. Every figure that stacks or
  updates is set in tabular figures: Archivo's default digits differ in width by a unit or two.
- **Space.** 16 px page gutters on a phone; 20 to 24 px inside a card or sheet; sections 16 px apart
  inside a sheet with a hairline (`--divider`) inset by the sheet's padding, 16 px between cards.
  One column, 640 px at most, its edges the top bar's too, on a phone and up to 1280 px; a desktop
  spreads the screens into columns (Desktop, below).
- **Surfaces.** `--app-bg` page; `--surface` card and sheet; `--surface-2` for a selected row or a
  recessed well, never as a tile behind a figure. The large radius only on the session card. On
  the done surface a hairline takes the done colour's soft tint (`--done-soft`).
- **Rows.** A list row is 56 px or more (the week's are 44, so nine sessions fit a phone): glyph,
  title on one line, a meta line under it (date · time · distance · load) with a state, when it says
  one, at its end, the chevron. Numbers ride the meta line in that order, so a title keeps its width,
  the time stands at one place down a list, and the same row reads the same on every screen. A strength
  row's title is its name alone ("Strength A"); its exercises end the meta line, the one part an ellipsis may
  cut, and one done in part says "5 of 8 sets".
- **Spec rows.** A metric is a label and a value on one baseline, two columns on a phone, divided
  by hairlines; groups under a section label.
- **Figures of a recording.** The value over its name, three to a row on a phone and as many as fit on a
  desktop, in groups under a section label; a figure the recording has not is left out.
- **A recording's trace.** One picture: the power, or the pace, tall, then heart rate and the rest as strips
  under it, on one clock and one crosshair, whole on a phone (no sideways scroll). Each effort is shaded and
  named as in the table under it, and its target drawn at its place, so the plan is read on what happened.
  Straight lines between readings, averaged to the picture's width and never past a pause. It says its
  unit and its scale, and a figure only under the crosshair: the averages and the maxima are the watch's.
  The table says what the plan asked once over a set, and on each row where its efforts were asked
  different things.
- **Controls.** 44 px targets; pill buttons; chips only to choose (filters, ranges), never to state.
  A choice of up to 11 values is a row of buttons, as the check-in, not a select.
- **A strength session, one set at a time** (D319). Start session, on the session's first card, opens the set to do
  over the whole screen: its exercise, what the plan asks and what it was last time, the load and the reps with their
  steps and their unit outside the figure, and one orange button that states what it saves. What was logged last stands
  on top with its Undo in every phase, the rest counts down in the same place and ends by itself, and nothing the
  athlete did not do is ever logged: a bulk log lists its sets first and leaves the optional ones out. Back leaves the
  clock running and the session offers Resume. The exercise list under it is the same log, to read ahead or to log
  afterwards.
- **Strength counts.** The required sets are the count ("5 of 8 required sets"), the optional ones stand beside it, so a
  left-out optional block never makes a finished session look unfinished.
- **Selected, one look for each kind.** A chosen answer (a number on the one scale, a swim option, a
  kind) takes the accent's thicker edge and tint and a bold label, so it never rests on colour alone; a
  view of the same figures (a range, a sport, an axis) is the segmented control, a white pill on a
  grey track, and the lines a chart draws are the same pills, as many on at once as the athlete likes; a part of a screen is a tab, in ink over an underline as wide as its word; the screen
  you are on is the navigation's current page, in its own ink and bold, its glyph or bar in the
  accent. Never a chip filled in ink.
- **Colour** (the owner, 12-04: "a few more colours... where it makes sense"). Six jobs, each with
  its own tokens, and everything else ink and grey:
  - *Act here*: the orange accent, as above.
  - *Data*: one series' bars (`--chart-bar`) and line (`--chart-line`), and the ramp a calendar of
    days or months shades by its total (`--ramp`): cerulean in Mediterranean, grey bars and ink in
    classic. Never the accent, which keeps the one highlight, and never a meaning of its own.
  - *State*: done green, partial amber, missed red, "keep an eye on it" brown; always with a word or
    a mark.
  - *Intensity*: the zone colours watches and training apps use, grey, blue, green, amber, red, and a
    plum for the sixth rank (Coggan's Z6, Friel's Z5c, the swim's Sprint), by the zone's intensity
    rank so one colour means one intensity on every table. Wherever a zone is drawn: the Profile's
    zone tables, a session's intensity profile, time in zone planned against done, an activity's
    zones and laps, and Stats' easy, moderate and hard weeks (blue, amber, red: the zones each
    folds; easy, the bulk of a usual week, a light tint, so the hard minutes are the loudest). Always
    beside the zone's name or the step's figure: a zone row is a solid swatch and its name, not a
    chip. The amber is light, so a red-green colour-blind reader tells it from the accent.
  - *Load*: CTL, the longer average, blue; ATL, the last days' load, red; each past day's TSB bar on
    one diverging scale between them, blue where the last days' load runs below the longer
    average, red above it, pale grey near it, each side darker the further out, so the usual build
    sits in a light step and only the far ones are loud; at Joe Friel's coaching edges (−30, −10,
    +5, +25; E-S195), set out in a key on the number line whose ends say which colour is which.
    Named by load against average, never by risk, readiness or form, and never a traffic light (no
    green); a drafted day has no band, its TSB a dashed line like the CTL and ATL above it.
  - *Streams*: an activity's heart rate red, power violet, pace or speed blue; cadence, elevation
    and the running dynamics ink.
  Counts, the plan and a chart's secondary marks stay ink and grey. The photographs stay black and
  white with their one orange item: they are pictures, not data. Every set is checked with the
  dataviz validator (adjacent colours apart under red-green colour blindness) and every mark a
  reader needs clears 3:1, or carries its words beside it. The strongest colour goes to what needs
  attention, never to the expected bulk.
- **Palettes** (the owner, 12-13: "no color is hardcoded, so we can easily switch and test
  different colors later"; D283). Every colour is a token, and every colour token is declared in
  each palette, one block of `tokens.css` each: Mediterranean track, the default, and classic.
  `?palette=<name>` in the address tries a palette in that browser until `?palette=` clears it
  (`palette.js`). A palette fills every job above, so a new one is a block of values, never a
  screen change; `ui-token-contrast` holds every declared pair to its minimum in every palette, and
  the page's own colours (theme-color, favicon, manifest, home-screen icons) follow the default
  (`scripts/images/app_icons.py`, held by `ui-page-colours`).
- **Charts and state.** The plan is drawn under what was done, in the quiet grey, with the minutes
  or the figures beside the marks; a state is a word or a shape as well as a colour; a week's
  count runs only to today; a body figure (HRV, resting HR, sleep) is read against the athlete's
  own range, not a score.

## Desktop

The owner's mockups of 2026-12-11 (Today, Calendar and Stats on a PC) set the desktop's direction: a
quiet side navigation, a header band over a hairline, and each screen's cards in columns that use the
width; on 12-13 he asked for the whole width, and for a Today that shows more the bigger the screen. They are a template, not a specification: the screens keep their own data, words and rules, and
nothing the app does not have is drawn (no search, "log workout", export, month view or photo panel).
A phone is unchanged, and below 1280 px a screen keeps its one column unless its entry here says where a second begins.

- **The frame.** From 721 px the side navigation replaces the tab bar: the wordmark, then each page as
  its glyph (the tab bar's) and its name; the page you are on a pill in bold, its glyph in the
  accent. The header band holds the screen title (or Back), the freshness stamp and Sync, an
  outlined button, over a hairline as wide as the content (`TopBar`); the band takes the content's
  scrollbar gutters, so its edges are the content's at every width (`AppShell`).
- **Widths** (`desk.js`): from 1280 px Today and the Plan take the window's width, up to 3600 px; a
  session, an activity and Strength read at 1280, a session with its recording at 1760, the activity list at 960, Profile
  and its tabs at 1040 (text keeps a reading width); the Calendar is the grid from 1360 px (four weeks, a column for each week's figures; D220) and,
  like Stats, takes the whole width.
- **Columns are stacks.** A desktop screen is two or more columns, each a stack of cards 16 px apart
  (24 px between columns), top-aligned, never a grid of rows whose cards stretch to each other's height.
  What a screen leads with on the phone leads the first column; the order down a column is the phone's
  order, so the two read alike. A layout keys on the page's own width (a container query), not the
  window's, so the same page in a narrow panel (the Calendar's side sheet) stays one column. Today is the
  exception: never shown in a panel, it moves its cards between columns in the markup (so a keyboard
  walks them in the screen's order), which only the window's width (`desk.js`) can decide.
- **Today** shows more the wider the window: a column more at each step, never narrower than about 410
  px, each step adding the cards its column holds, in this order of worth (`todayLayout`, todayView.js).
  The day's column always leads: its sessions or its rest card, the check-ins, the daily work and
  Overnight (the phone's order). The day's count is of the cards under it; the daily work, a list of its own, is
  said apart ("3 of 3 done · daily work left"). A phone's day that is done has the next session under it, where a
  desktop has Coming up. From 1280 px two columns, the second the week, Coming up and recent
  activities. From 1600 three: the week and recent; then Coming up and the season. From 2080 four: the
  load's curve (Stats' CTL, ATL and TSB card) and the weekly volume. From 2560 five: the intensity and the
  long sessions. From 3040 six: the plan's completion and the thresholds. Coming up is the desktop's own
  card: up to five planned sessions after today, on into the next week (the payload's `upcoming`), daily
  work included, none done or missed. The season is the Plan's, at a glance: how long until the A race
  (else the next goal), the season's line, the phase today is in and its week, the next phase, the other
  goals ahead, the goals no race stands behind, and "Open plan". A chart is Stats' own card from Stats' own read, as a glance: no chips, the
  choice Stats last kept for it, and "Open in Stats" to that card. It and the season load only on a window
  wide enough for them; a card with nothing to show leaves its column, and a column with none is not
  drawn. What the day needs leads, then what comes next and what it is for (the season), then the dose the
  plan and its Claude steer by (AGENTS.md, "Give Claude the right data"), the volume behind it, the
  intensity and the long sessions, the plan kept and the thresholds. Overnight says the HRV, so no chart
  repeats it. A blind panel of three reviewers (12-13) agreed on that order, on a sixth column at 3440 px
  rather than five stretched, and on glance cards.
- **The Plan**: what to act on, and what lies ahead: due and open, the season, the weeks, each rule as one
  line. A line opens its entry in Memory, which holds the rest (D314). Two columns from an 880 px page: what
  is due and the season; the weeks and the rules. A goal is one line here too, its title and its day: what the
  athlete aims at is on the Profile. A goal with no race (a performance, a skill, a habit, a level kept) follows the
  races with its review day: no triangle, no place on the line, no countdown, and no word on whether it is on
  track. From 1500 px three (the rules stand alone), from 2100 four, so no column is narrower than about 480 px. An
  entry opened from here keeps the Plan's tab, and Back returns to its line. A plan with only one of the two halves
  keeps the phone's centred column.
- **The Profile**: what the athlete trains for, what they can do when and their body as it stands today, then what they
  say of themselves (their limits and preferences, their equipment) and their injuries and illnesses, a card each; two
  columns from an 880 px page, in the phone's order. What is the athlete's own is changed where it stands. An injury is
  the coach's to keep and the athlete's to tell it about. A goal says its name, its day, how far off it is, and the target, its time as a figure before the athlete's words, or what the goal is for while they
  have set none; then where its measures stand, the newest figure first. An A race leads with its weeks as a key
  figure; the others say theirs in the text. The races that lead to an A race stand under it, set in behind a line.
  A goal's row opens in place, one at a time, to a form of the athlete's own part (name, day, priority, target):
  above it who changed that part last, what it was and Undo; under it the coach's part, read here and kept in Memory.
  What must be put right is said at its field, and what was typed stays while the page is read again under it. A
  dropped goal folds under the list, with its way back; a race whose day has passed offers no drop, since it could
  not come back.
  My week draws the most each weekday holds as seven bars on one floor, the day's time over each and its fixed sessions
  filling it from below in the data blue; a day nothing was said of has a dash and no bar. Those sessions follow, then
  what lies ahead (trips, closures), a row each with its day in a column of its own. It is edited by the goals' rules:
  a row, or Edit for the bars, opens in place with who changed it last and Undo, and what was removed folds under the
  card. A day's time is a limit and no target, so no screen says how much of it is used or left.
  Limits and preferences, and Equipment, have an entry a row: its name, "Your limit" on one that binds, and its note by
  its first lines. They are edited as My week is; a new one is neither a limit nor a preference until the athlete says
  which. The shoes are Equipment's first row, named and with any warning while it is shut: open, their list is longer
  than the rest of the card.
  Body holds one figure a measure, the newest there is, with its day: Garmin's, the number its Stats card leads with, or
  the athlete's own where nothing newer was measured.
  Whose they are is said once at the card's head, and a row that differs says so. Under them, who the athlete is, and
  Edit for their day of birth, their height and, with no scale in Garmin, a weight of today. The Profile keeps no copy of a
  measured value (the owner, 12-30: a stated weight went stale while Garmin had the data). A threshold stands on
  Zones alone, over the table it sets, with its day, its W/kg and the sport's maximum heart rate.
  An injury's row says its state, its days and the names of the rules it holds the training to, and opens to the coach's
  note and those rules in full.
- **Memory** (Profile; D314): everything the coach keeps about the athlete, as stored and read-only. Its overview is the
  coach's own work and the athlete's words, a card a kind, then the changes; a card shows its first three and links to
  the rest, what no longer counts folded under it. What the Profile shows (goals, the week, the body, limits, preferences
  and equipment, injuries) and the Plan's rules have no card there (the owner, 12-30): the last card, "No longer in use",
  has a line for each that has something past. Each still has its page, and the search is over all of it. A
  row is a title, two lines of its text and its day, and opens in place to every field that says something,
  whom it was said by, what it names and what names it. A second opinion's row says how many problems it raised and
  other ways it named, never that the plan is sound, and how many wait for the coach's answer; open, each point is followed by what the coach did.
  A follow-up, what the coach set itself to look at again (a wake-up in the code), is its note to itself and the day it
  looks by; open, what brings it forward and whether the athlete hears back. One that has ended says how: followed up,
  closed, or settled in the weekly review. The search reads every text and shows where the word
  stands. Two columns from a 900 px window, each cut where the two are nearest one height, the order down them
  the phone's.
- **Strength** (Stats' Strength card, a row an exercise: its last sets, and "≈" before a rep max, since that one is
  worked out; D317): every exercise done, a card a body part. A row is its name, its last
  sets and, where the lift has one, its one and three rep max; what was not done in three months is folded under
  its card. An exercise leads with those figures and their likely range, then the curve with that range behind it
  and the heaviest set of each day as dots, so an estimate never reads as something lifted. The test and a max typed
  in are folded: they are for a day a month. Back from an exercise is the screen that opened it (a session), else the
  list, which then takes the exercise's place in history. Two columns from a 1000 px window, the sessions beside the rest.
- **A session**: its card (title, figures, the intensity profile) on the left, held in view while the
  sheet on the right (the action, structure, kit, purpose, notes, changes) scrolls. A card is held only
  while it fits the window; a taller one scrolls with the page, so its foot is never out of reach.
- **A session with its recording, and an activity**: what happened takes the wide side, with every other
  figure under it; the athlete's record stands under the card and the plan under that, so the result, the
  trace and the questions share the first screenful. From a 1500 px page the plan has a column of its own.
  A phone reads them card, what happened, record, figures, plan.
  With only totals recorded, what the athlete adds takes the wide side instead.
- **The Calendar**: the steps say where they go in full ("Previous 4 weeks", "Next 4 weeks"), and "This
  week", shown when away from it, comes first, so the two steps never move under the pointer; today's
  cell carries the accent's area tint and its date a filled "Today" mark. A day's sessions are quiet
  cards with a hairline edge, the control's 3:1 edge on hover: a tile is a card named by its own text,
  like Today's cards. A day planned over the time the athlete has, or in a sport closed to them then, says so in a line
  of ink under what it holds ("26 min over your 45 min", "No swimming this day"), on a phone too: a fact, so no colour,
  no mark and nothing in the week's figures. The week column reads name and role, count and standing, Trained and Planned as
  figures, the week's TSS ("72 of ≈ 531 TSS"), CTL, ATL and TSB with their bands, then the intent.
- **Stats**: the grid takes the whole width. A card wide enough sets its chips beside its title and
  figure, in at most two lines, rather than under them, so a desktop's cards are shorter. The size sets a
  card's least width, so a wider screen fits more across: Small 416 px (three from 1600 px, at most six), Medium half the row up to 640 px, Large the row up to 1200 px.

## Coach

The second page (`#/coach`, a speech bubble in the tab bar) is one conversation with the coach. It
reads like the chat apps the athlete already knows (the owner asked for Claude's and ChatGPT's feel,
12-19), in traen's tokens: no name, face or avatar, and no greeting. The screens and their logic:
`web/src/lib/components/coach/`, `coach.js`, `coachStore.svelte.js`, `coachMarkdown.js`.

- **The thread.** The athlete's words sit right in a `--surface-2` bubble as they wrote them; the
  coach's answer takes the column's width as plain text on the page, its Markdown drawn by traen's own
  renderer (no HTML passes through, a link opens in a new tab, a table scrolls in its own box, a
  heading never louder than a card's title). A quiet time under each message, a day's name over its
  first ("Today", "Yesterday", `Tue 3 Dec`). A finished answer has a copy button at its foot. One
  column, 760 px on a desktop; on a phone the composer sits on the tab bar, and the tab bar steps
  aside while the keyboard is up.
- **Work in progress.** Until its first word the answer is a line: "Thinking", then the coach's latest
  note in its place, a glint passing over the letters. Each tool the coach calls is a line in the
  answer: its label glinting while it runs, then a tick, or a mark of its own (and "failed" to a screen
  reader). Two calls or more in a row fold to "Used 3 tools", opened by a tap. A subagent the coach hands
  research to is a line of its own, "Research: Drift on long runs", never folded among others: a tap opens
  "What the coach asked" and, once it is in, "Report", or "No report came back." The words stream in
  behind a caret.
- **The composer.** A rounded box that grows from one line to eight, then scrolls; "Message the coach".
  The round button is Send (an up arrow) and, while the coach works, Stop (a square): the box stays
  open for typing meanwhile, and Send returns when the answer is in. Send is never disabled: pressed
  empty it says "Write a message first." On a desktop Enter sends and Shift+Enter breaks the line; on
  a phone Enter breaks the line; a word still being composed (an IME) never sends. The draft survives
  a reload.
- **A new conversation.** After more than an hour without a message, the athlete's next one starts
  a new conversation (the owner, 12-20): what came before folds under one quiet row at the top,
  "Earlier conversation" and its last time, so the screen opens as a fresh start, the invitation in
  its middle (not while the coach is answering). The row opens it again, above what is in view;
  opened, the break shows its time like a day's name, and it stays open, across leaving the screen,
  until the athlete comes back after an hour in which nothing was written or opened.
- **The weekly review.** The review traen sends in the night after Sunday (12-20) is one quiet row,
  a calendar glyph, "Weekly review" and its time, like a day's name, never a bubble: the athlete did
  not write it. Its conversation stays open, its answer in view, until the athlete writes in it (their
  first words after it join it, however late); then it folds like any other. It sends no push, nor do its writes.
  When a check of it found something, the coach's answer to that stands under a row of the same kind, "Review
  check" and its time, in the same conversation; a check that found nothing shows nothing.
- **A look between two reviews.** When something happened, or a follow-up was due, and the coach checked the days
  ahead, the same quiet row, a magnifier, says what it looked at and when: "Looked at your comment and a key session
  recorded short". One that changed the plan, asks something or was promised ("Looked at a follow-up your coach had
  promised") stands open and waits for the athlete like the review, and is the only kind that sends a push, one,
  between 7 and 22. Any other ends on "no change" and folds its answer under the row, which opens it, unless it
  answers something the athlete wrote. A look that failed shows nothing: it is made again.
- **Scrolling.** The thread opens at its end and follows a reply while the athlete is there; scrolled
  up, nothing pulls them down, and a round button returns them. Older messages load at the top
  without moving what is on screen.
- **When it goes wrong.** "The coach could not answer." with Retry; "Stopped" under an answer the
  athlete stopped; the month's limit as the server words it; "Reconnecting" only after three seconds
  without the stream, so a blip says nothing.
- **Motion.** A new message rises 6 px and fades in (220 ms, ease-out), a folded group opens 4 px; the
  glint and the caret are opacity only. Nothing on load, nothing under reduced motion.
- **Read aloud.** The thread is a `log`; a finished answer is announced once, politely, never word by
  word.

## Inspiration, and what we take from it

From the research of 12-02 (`ui-redesign/RESEARCH.md` in the project's files): Apple's Fitness and
Weather for one strong figure per module and grouped sheets; TrainingPeaks and intervals.icu for
planned against done in one table and a status that is a thin mark, not a filled card;
TrainerRoad and Apple's WorkoutKit for a session drawn as a step strip; Oura, Garmin's HRV status
and Polar for a body figure against the athlete's own baseline; Linear and Things for quiet chrome,
rows over cards and restraint in colour; Tufte for data ink, small multiples and labels on the data;
Emil Kowalski and Apple's HIG for short, interruptible motion. We take patterns, not looks.

## Never

Neon, glass, gradients or glows; badges, streaks or slogans; emoji; a second accent colour; orange
to make something pop or to alarm; colour as the only carrier of a state; colour on a figure with
no zone, band or state to show; a traffic light on a load figure; a grey tile behind every
number; a card inside a card; a select where a few buttons fit; rings, dials or a composite score
whose inputs are hidden; a chart that scrolls sideways on a phone; motion on load or on every tap;
a chat persona.

## Rules the code cites

### The non-negotiables

1. **A light page and deep ink, in the palette's tones.** The page is `--app-bg`, cards
   `--surface`, a well inside them `--surface-2`: Mediterranean's warm white and apricot by default,
   classic's cool white and silver. Photographs are black and white with one small muted-orange
   item, so they add no colour beyond the accent; the item is toned to classic's orange, which
   Mediterranean's clay matches within OKLab ΔE 2 (a picture holds no token, so a palette whose
   accent moves further re-tones the photos).
2. **The orange accent is selective** (Colour, above). White text sits on it only as a bold label
   of 18.66 px or more; orange text, and a fill behind a small white label, use `--accent-text`.
3. **One typeface, two widths.** A display title adds `--display-word-space` (without it "Easy
   run" read as "Easyrun"). Uppercase belongs only to the screen title and the wordmark; labels are
   in sentence case.
4. **Surfaces are softly sculpted, selectively.** The large radius (`--r-hero`) and the shaped
   photo belong to the session card; other cards are quieter (`--r-card`). Contour lines
   (`--contour`) never run under text. A photo never sits under or over a figure, a target or a
   control, and a screen without a fitting photo still holds its composition.
5. **Status is never colour alone** (Colour, above).

### Charts

Stats draws with a small SVG kit (`web/src/lib/components/stats/`). Every chart follows these rules:

1. **One chart, one question.** The title names it; the takeaway answers it as one factual sentence
   with a number, and never repeats the title.
2. **The future goes on the same axis as the past**: history solid, drafted weeks outlined or
   dashed, a today line.
3. **The horizon honestly.** Numbers only where weeks are drafted, never an extrapolated curve. The
   season plan is on the Plan screen, on no chart.
4. **No verdicts the data cannot carry.** CTL/ATL/TSB keep their "description of training, not
   fitness" label; nothing reads "on track"; ACWR and ramp have no safe zones.
5. **One highlight per chart**, in the orange accent; colour beyond it only for the data's own
   marks or where it carries a meaning (Colour, above). A load figure never wears a traffic light.
6. **Sports are told apart by glyph, label and position**, never by a rainbow.
7. **One y-axis per chart.** Different units get their own panels.
8. **No invented data**: no smoothing on daily data, no line bridging sparse readings, isolated
   points drawn, a partial period labelled as partial and never compared as a full one.
9. **One source per question.** A chart reads the same analytics a tool serves, so the athlete and
   their Claude never see two answers.
10. **Believable data.** Records pass a plausibility check, commutes are attributed as commitments,
    unclassified sessions are counted and named; axes, units and a legend where one is needed.

### The card

A Stats card reads, in order: its title on one line, one big number with its unit and caption, at
most two rows of chips (each one way of choosing) and a row of ranges the data reaches, the plot,
one sentence, and a note only where the view has one. A chip with no option stays in place, drawn
disabled with its reason, so no row moves. The number and sentence for each range are built on the
server. On a phone the cards swipe one at a time and each fits 390 x 844 without the page
scrolling; wider than 720 px they lay out in a grid with a size control. No card has a photo. The
cards and their order: `web/src/lib/views.js`.

### Copy

`ui-copy-plurals` enforces the count rule; the rest is review.

- **Voice**: factual, concise, training-specific, second person; the system rarely says "I".
- **Words**: "session", never "workout"; CTL, ATL and TSB are never "fitness", "fatigue" or "form"
  (E-S95). Never "AI says", "Your coach thinks", "Smart recommendation", "Magic", slogans or
  exclamation marks. A chart takeaway states; it never advises.
- **Labels and buttons** are in sentence case, and an action keeps its name through its flow
  ("Publish", then "Published"). A count agrees with its number (`fmt_count`).
- **Formats** (`durations.js`, `units.js`, `dates.js`, `words.js`, `traen/clock_text.py`): dates
  `Tue 14 May`; a duration on its own `45 min`, `1:30 h`, never `1:30` or `45m`; a step `20 s`,
  `1:30 min`; intervals `3 × 12 min`; ranges an en dash without spaces, low first (`240–256 W`);
  zones an arrow (`Z1 → Z2`); paces `4:18 /km`, `1:38 /100 m`; power `248 W`; load `96 TSS`. A
  unit is set smaller and quieter than its number.

### Accessibility: the floor

It applies to new and changed UI, and a screen you touch comes up to it.

1. **Keyboard-operable**, focus visible.
2. **Labelled**: icon-only controls carry an accessible name; inputs have labels.
3. **Contrast**: text 4.5:1, large text and non-text UI 3:1 (`ui-token-contrast` checks each pair
   in `tokens.pairs.json` in every palette; declare a new pair when a component composes one).
4. **Colour is never the sole carrier of meaning.**
5. **Reduced motion respected** (principle 8; `app.css` stops it all under
   `prefers-reduced-motion`).

Primary actions, navigation items, row actions and a check-in's answers are at least 44 × 44 px. A
chart mark that opens a page is as wide as it is drawn: the first tap shows its readout, the second
opens it (`stats/pointer.js`). A new screen opens at its top; Back and Forward return to where it
was left (`scrollMemory.js`). Designed at 390 px, verified at 375, 430, 768 and 1280 px; a horizontal
page scroll is a defect at every width.

### Disabled buttons

As few as possible. A button that sends what the athlete wrote is never disabled for an empty box:
pressed empty, it says what it needs and puts the cursor there (a grey Send read as broken to every
reviewer on 12-02). One that must be disabled is a flat panel (`--surface-2`, its label `--ink-3`,
no edge), never dashed or faded (a disabled field keeps its dashed edge); it stays focusable
(`aria-disabled`) and says why (`Button.svelte`, `reason` and `explain`).

### Reviewing a screen

How a screen is judged and a redesign chosen (D209), with `scripts/ui_review/` (each file's header
says how to run it):

1. **Capture**: `snapshot.js` and `render.py shoot`, measured by `measure.js`. Production captures
   go to Claude reviewers only and stay outside git; the synthetic athlete (the gallery's `busy-day`
   snapshots, `pytest -m gallery`) stands in for everyone else (on 12-02 the two scored alike).
2. **Diagnose, blind**: three fresh Claude runs (`panel.py`) on `questions.md`'s *Diagnose*, and the
   advisors (the `outside-advisors` skill) on the synthetic picture only.
3. **Read the agreement**: a finding most reviewers name is acted on; one reviewer's only when a
   measurement or a rule here backs it. A measurement overrules an eye. A finding against an owner
   decision is reported, not built.
4. **Sketch**: CSS patches on the snapshot (`render.py sketch`): B fixes the agreed findings in
   place, C is bolder within the rules.
5. **Compare, blind**: lettered anew for each reviewer (`panel.py compare`); the majority's first
   choice wins, with what the panel says to borrow.
6. **Build and read back**: a PR with the gallery's before and after; once deployed, the live
   screen is captured and measured again.
