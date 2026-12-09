# DESIGN.md — how traen looks and behaves

The visual direction for every screen of the dashboard (`web/`). It sits on three things that stay:
the approved [design brief](wiki/design-direction/traen-design-direction.txt) ("the precision of a
training instrument with the photographic character of an endurance field guide"), the values in
[`tokens.css`](web/src/lib/tokens.css), and the rules in [`wiki/ui-ux.md`](wiki/ui-ux.md) (the
non-negotiables, copy, charts, accessibility and how a screen is reviewed). Where this page and
`ui-ux.md` differ, `ui-ux.md` wins until this page's change is made there. What changed, round by
round, and what is still open: the [design log](wiki/design-log.md).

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
- **Cool white and silver, deep ink, one orange.** The accent marks the one action, a selection and
  one chart mark. Among the states, green is done. Colour beyond that carries a meaning the athlete
  already reads on a watch (zones, load), never decoration: see Colour below.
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
5. **Quiet chrome.** The five top-level screens carry their uppercase title. An opened screen (a
   session, an activity, the list, a suggestion) leads its bar with Back, named for the screen
   beneath it, and keeps Sync where every screen has it. Its own card carries its title.
6. **Show what the moment needs.** On a session of today or before, its action comes first, right
   under its card: after training the athlete opens it for that. A session ahead reads target,
   structure, kit, purpose. Once done: the result first, the recorded activity at its foot; the
   structure folds to one line; one place to write. A long list (rules, gates, shoes) shows its
   first items and folds the rest.
7. **Words, not handles.** The screen speaks to the athlete: text Claude wrote reads as words (the
   store's ids it cites are not shown, a plan code only where it is the reference the screen
   lists), and a sentence written for the athlete's Claude (a sensor caveat, a rule's reasoning)
   is not set on the screen. No sentence explains the system ("so it has no intensity profile");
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
  One column, 640 px at most, its edges the top bar's too; Stats lays out a grid, and so does the
  Calendar from 1360 px (four weeks, a column for each week's figures, at most 1840 px; D220).
- **Surfaces.** `--app-bg` page; `--surface` card and sheet; `--surface-2` for a selected row or a
  recessed well, never as a tile behind a figure. The large radius only on the session card. On
  the done surface a hairline takes the done colour's soft tint (`--done-soft`).
- **Rows.** A list row is 56 px or more (the week's are 44, so nine sessions fit a phone): glyph,
  title on one line, a meta line under it (date · time · distance · load) with a state, when it says
  one, at its end, the chevron. Numbers ride the meta line in that order, so a title keeps its width,
  the time stands at one place down a list, and the same row reads the same on every screen.
- **Spec rows.** A metric is a label and a value on one baseline, two columns on a phone, divided
  by hairlines; groups under a section label.
- **Controls.** 44 px targets; pill buttons; chips only to choose (filters, ranges), never to state.
  A choice of up to 11 values is a row of buttons, as the check-in, not a select.
- **Selected, one look for each kind.** A chosen answer (a number on the one scale, a swim option, a
  kind) takes the accent's thicker edge and tint and a bold label, so it never rests on colour alone; a
  view of the same figures (a range, a sport, an axis) is the segmented control, a white pill on a
  grey track; a part of a screen is a tab, in ink over an underline as wide as its word; the screen
  you are on is the navigation's orange mark. Never a chip filled in ink.
- **Colour** (the owner, 12-04: "a few more colours... where it makes sense"). Five jobs, each with
  its own tokens, and everything else ink and grey:
  - *Act here*: the orange accent, as above.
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
  Volumes, counts, the plan and every single-series chart stay ink and grey. The photographs stay
  black and white with their one orange item: they are pictures, not data. Every set is checked
  with the dataviz validator (adjacent colours apart under red-green colour blindness) and every
  mark a reader needs clears 3:1, or carries its words beside it. The strongest colour goes to what
  needs attention, never to the expected bulk.
- **Charts and state.** The plan is drawn under what was done, in the quiet grey, with the minutes
  or the figures beside the marks; a state is a word or a shape as well as a colour; a week's
  count runs only to today; a body figure (HRV, resting HR, sleep) is read against the athlete's
  own range, not a score.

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
