# Design log

The short record of the redesign that [`DESIGN.md`](../DESIGN.md) directs: each round's decisions,
what an independent critic found, and what is still open. A round is one pull request that goes
live and is read back on production. Pictures of real data stay in the project's files
(`ui-redesign/`), never here.

How a round runs: the screens are captured from the synthetic athlete (`tests/traen/e2e`, marker
`ui_review`; `wiki/ui-ux.md`, "Reviewing a screen") and from production in the owner's built-in
browser, read-only; the weaknesses are ranked; the change is built and rendered; a critic who did
not build it compares the before and after pictures against `DESIGN.md` and scores both; its
findings are fixed or listed below.

## Round 1 (12-02): one chrome, one done, one sheet

Built:

- **An opened screen's bar leads with Back**, named for the screen beneath it ("Today", "Calendar",
  "Activities", "Session", "Profile"), in place of the screen's title and a second Back row in the
  body. The bar keeps its height, so Sync stands in one place on every screen.
- **Done looks one way.** Today's card: the done surface and a tick after its line, its recorded
  time, no chip (the owner, 12-02). The opened session: the same surface and "Done" over its date
  line. Partial, modified and missed keep their word; planned and today say nothing.
- **The session is one card and one sheet.** Under the card, every section (the action, how it went,
  structure, kit, purpose, the record, notes and changes) is part of one surface with inset
  hairlines, not a stack of cards.
- **The session's action comes first** on a session of today or before (Mark completed, or a swim's
  report), directly under its card; it sat about two screens down. Pressed, it stays under the thumb
  and the result appears under it.
- **View activity data** is one outline button at the foot of "How it went" on every sport; a done
  session has no orange fill.
- **Figures make a row.** Two hero figures or more sit in one row below the photo's curve (beside it
  they stacked); one figure stays beside the curve. The small print (pool, difficulty) comes first.
- **Recent activities** on Today: the title on one line, the numbers on the date line.
- **Words, not handles**: the store's ids are dropped from change reasons and notes; time in zone
  shows "–" for no minutes, planned → done; the hero no longer explains a missing intensity profile;
  the watch's "so it stays completed" line is gone (the card already says Done).

The critic (blind to the build, 12-02): before 5/10, after 6/10. Calmer, shorter opened screens and
one look for done; it found the stacked figures, the misaligned tick, the lost hairline on the done
surface, the buried action and two hairline styles, all fixed in the round.

## Round 2 (12-02): the activity joins the system; the structure said once

Built:

- **The activity is a card and a sheet**, as the session is. The card: Done as everywhere (the done
  surface and the word), its sport and day, its title in the display face, where and how it felt on
  one line (they were chips), and its key figures in a row (time, distance, pace or speed, heart
  rate). The sheet: how it went against its session first, then what the athlete records, then the
  recorded detail in its tabs, then the run's shoe as Kit.
- **Spec rows, not tiles**: every metric group (and the weather, which was chips) is a label and a
  value on one baseline, two columns on a phone, divided by hairlines.
- **No text written for the athlete's Claude** on the screen: the heart-rate sensor and terrain
  caveats, which told their reader what not to attribute, are gone (Nerd keeps the raw fields); the
  sensor row says "Wrist", "less exact in hard efforts", in ink. No orange to alarm (the sensor, a high
  training effect), no "Estimated" chip (the load row says it).
- **The structure is said once**: the card's profile keeps each step's figure and drops its names
  (the step list under it names every step; a screen reader still hears them), and once the session is done the list folds to one
  line, "Session structure · 3 steps", as a watch-recorded strength session's exercises do.

The critic (blind to the build, 12-02): before 5/10, after 6.5/10. The activity now reads as the
session does; it found the figures said three times (card, How it went, Overview), a bare strip with no
minutes beside its marks, a zone bar drawn beside "–", and the fold repeating the strength card's count.
Fixed in the round: the Overview leaves out the card's figures and names each group for what it holds
("Heart", "Training load"); How it went keeps only the rows the plan set; the strip's figures are back
(it was drawn bare at first); a side with no minutes draws no bar; the strength fold has no count.

## Round 3 (12-02): picked, not typed; no chip states

Built:

- **Effort and feel are picked**: after a session, effort is ten 44 px answers on two rows of five
  and feel five with "Poor", "Okay" and "Great" under its ends and middle, as the check-in's 0 to 10
  (a number field and a select were two keyboards; DESIGN.md: never a select where a few buttons fit).
  Tapped again, an answer clears. The strength log asks the same way.
- **No chip states**: an estimated load is "(est.)" on the activity's line, the week's role is words
  beside "This week", and a shoe the athlete has not confirmed says "Not confirmed" in words beside
  Confirm (each was an amber or grey chip).
- **The activities list filters Strength** too.

The critic (blind, 12-02): before 5.5/10, after 6.5/10; every change follows a rule, none reaches the
larger problems. Fixed in the round: time in zone is drawn only with a planned and a done minute to
compare, on both screens ("32 → –" was a plan alone; on production a plan with no zone time drew
"– → 24" and "– → 0"); the heart-rate sensor is named without its caveat; the
filters have 8 px between them; the week's strip draws a dot for each key session (four dots stood
over "5 key sessions" where a day held two). It ranked the rest (below): the main set said three times on a
planned run's screen, the amber shoe warning, four rating scales, Today's four counts of progress.

## Round 4 (12-02): said once

Built:

- **The card says its main set once**: the main-set row gives "3 × 10 min" and the profile keeps the
  other steps' figures under their marks, not the main set's (it was the row, the profile and the
  table). The table below stays the full spec; a screen reader still hears every step.
- **A score of one part that the table states is left out**: "100 of 100 · duration only" over
  "Duration 45 → 45" was that row again, and read as a verdict the row did not give. A score of
  several parts still leads.
- **A zero CSS offset reads "CSS"**, not "CSS +0 s/100 m".

The critic (blind, 12-02): before 6/10, after 6.5/10, better by taking out. Fixed in the round: the
activity's "How it went" read "Duration 45 / 45" with no unit (the activity built its own rows; it now
serves the Session screen's, "45 min" and "+2 min"); a step with no target draws no "No target" line
(the profile's key says it once). Its Plan tab "gone" was the capture, which opened no Today first.
Read back on production: the Session screen still showed "100 of 100 · duration only" under its card's
"24 min, planned 22 min" (the card states it, so the table had no row to match); fixed after the round.
It ranked the rest (below): a result of one duration row repeats the card's time; the run's title as a
sentence; the kit's shoe row; "Nerd" and "Load 42" on the activity.

## Round 5 (12-02): the desktop joins the column

Built:

- **One column on a wide screen**: the activity (1080 px, each effort answer 180 px wide) and the
  activities list (860 px) read at the 640 px the session and Today do. The top bar takes the screen's
  column, so Back or the title starts where the content starts and Sync ends where it ends (Profile's
  1040 px, Stats the whole width); the sidebar drops its "Modes" label.
- **The week's count in words**: "3 of 11 done", without the 32 px bar beside it that said it again.
- **"Nerd" is "Raw"**, which says what the tab holds and fits beside the others on a phone.

Tried and taken back: the activity card's time captioned with its plan ("Time · planned 45 min") so the
result could leave its duration row out: the caption pushed the fourth figure onto a second row.

The critic (blind, 12-02): after 7/10; its "before" desktop pictures had lost their stylesheet (old
assets), so its before score says nothing. Fixed in the round: the bar and the content on two grids.
It ranked the rest (below): the activity's result as one duration row, again; the activities list as one
long run with no weeks; Strength A both as Today's done card and as the first recent activity.

## Round 6 (12-02): the list by week; the all-clear said once

Built:

- **The activities list by training week**, Monday to Sunday, newest first: each week is named ("This
  week", "Last week", "16–22 Nov") above its own list with its time and load, and its distance when one
  sport is shown (a swim's and a ride's kilometres do not add up). The four latest weeks are open; the
  rest open under one outline button ("Show 9 earlier weeks"). A week reads as the plan is written,
  in microcycles, and its totals are the weekly volume and load a training log is read by.
- **An estimated load is "≈ 35 load"**, as an estimated distance is "≈ 8.1 km", and a week whose total
  holds one says "≈" too; "(est.)" stood on most rows. The list's card is 20 px inside, as every card.
- **Overnight says the all-clear once**: when the sentence says all three 7-day averages are within the
  range, the HRV row no longer says it of itself.

Fixed on the way: two gallery tests still looked for a planned run's shoe controls in the open (they
sit behind Change since D209) and failed before this round; they open the choice first.

The critic (blind, 12-02): the activities list 4 to 7, Overnight 5 to 6. Taken in the round: the fold as
an outline button, not orange text on the page; the totals end at the rows' arrow on a phone; "≈" for
"(est.)"; 20 px inside the card. Left (below): Overnight's figures do not lead.

## Round 7 (12-02): Overnight's figures lead

Built:

- **Each Overnight row leads with its figure**, in the display face of the screen's other key figures,
  its unit smaller in a column of its own so the three figures end on one edge; the label and its line
  take the label role. The rows keep one rhythm, the closing sentence's hairline included.
- **"Off range" is words** in the warning ink before the figure, no longer a tinted chip (DESIGN.md:
  chips only to choose).
- **The HRV row is named "HRV"**: its figure is one night's, and its line says where the 7-day trend
  stands ("HRV trend" headed a single night's number).

The critic (blind, 12-02): 4 to 6. Taken in the round: the labels' role, the figures on the labels'
last baseline, even rows. Left (below): three figures in a column where Today's week sets them in a row.

## Round 8 (12-02): taken back on read-back

Built and taken back the same night: under a one-line title ("CSS swim") the two key figures stayed beside
the photo's curve instead of below it under a blank band. The seed's swim fit there; on production a real
session's second figure carried a longer caption, did not fit, and the two figures stacked into a column
beside the photo, which DESIGN.md never allows. A test now holds the figures in one row below the curve.
Before that, a shorter photo for such a card was tried: the critic (blind, 12-02, 6 to 6.5) found it
changed the card's shape (two photo sizes, two arcs, the swimmer's cap cut). The band stays open (below).

## Round 9 (12-02): Overnight's figures in a row

Built:

- **Overnight's three figures are one row**, each label under its figure, as Today's week sets its
  figures (DESIGN.md, principle 2). "Off range" is words under the label it marks; a figure from another
  night has its date on a line of its own.
- **Each reading is said under the figures**, a line per channel with its name first. On an adverse day
  each counted channel's line gives its direction, and HRV's its streak, where the sentence said only
  "both outside your usual range" and the rows held the rest. No line's wording changed (the
  sport-science review, post, 12-02: sound, with the builder's own account narrowed to HRV's streak).
- **A sleep score is labelled "Sleep score"**: on a night with no duration the figure is the watch's
  score, not a duration.
- The heading row is the other cards' 44 px.

The critic (blind, 12-02): better than before. Taken: a line per channel, the mark and the date on
lines of their own, the heading's spacing, the score named. Kept: a dated HRV figure beside "HRV: no
reading on" today, two facts (the figure's night, and why HRV is unscored). Left (below): what "Off
range" counts.

## Round 10 (12-03): the strength log joins the sheet

Built:

- **Each exercise is a row of the sheet** under a hairline, not a grey card with a coloured rail: the
  set dots carry its progress. Its dose sits under the title, quieter, the load joined by "·".
- **A set's row**: a round mark, so a logged set is the tick in a green disc; Skip is an underlined
  word (a cross read as delete); no hairline between one exercise's sets.
- **The counter** sits on the sheet over a hairline, not in a well; its meter leaves once every set is
  logged. A session already done offers no Start session, and a watch's read-only log says "From your
  watch".
- **Said once**: a single block titled as its kind ("Main") has no heading under Exercises; a block's
  kind is not set above a title that says it. "Set details and session ratings are athlete-reported"
  left the result (principle 7).
- **After the session** is a section under a hairline, not a well; the duration field is as wide as
  its figure.

Fixed: round 9's line read "HRV:7-day average" on production, the space after the name dropped by the
template; a test now reads each line as the page does.

The critic (blind, 12-03): 4 to 6.5. Taken in the round: the set rows, the dose's weight, the block
heading, Skip as a word, the meter. Left (below): done said several times on a done strength session,
"Autosaves" above a "Save session" button, a watch-recorded log still drawn with its set controls.

## Round 11 (12-03): the week's rows read whole

A whole-app audit (blind, 12-03) ranked the Calendar's rows first: a title cut to a word ("Tempo r…")
and, on Thursday, a pace printed over the line beside it. Built:

- **The title takes the row**, the time alone on the right. The target left the time's column for the
  line under the title, where the state word, Key and the verdict sit.
- **Whole facts, never a cut figure**: the line holds whole items and drops the last that do not fit
  ("≈ 8.1 km" goes, "≈ 8.…" never shows); a screen reader still hears them all.
- **Key is a word**, not a chip; the sport word left (the glyph says it, a screen reader hears it).
- **Planned says nothing** (principle 3): a future session's line opens on Key or its target.
- **A done row says what was done**: Done, the verdict, the distance covered; no longer the plan's
  target labelled "planned".
- **Unplanned rows** match: Unplanned or Standing is a word in the line beside the distance.

The critic (blind, 12-03): 4 to 7, before its three findings were taken (cut figures, the Planned word,
the plan's target on a done row). Left: rows at 44 px with no chevron (DESIGN.md asks 56 px for a row
that goes somewhere; the nine-session week's floor holds them at two lines); a time under the hour in
minutes, over it in hours.

## Round 12 (12-03): Plan opens on what the athlete does

The audit's third: Plan opened on the plan's bookkeeping (overdue gates in amber, four gap rows) and
put the check-in, the one thing the athlete does there, last; about 25 chips stated things. The
sections keep the owner's order. Built:

- **Due and open leads with the check-ins** that wait, then what is due, each state a word in the
  quiet ink; what is due is the athlete's Claude's to settle, so nothing there alarms.
- **The plan's gaps fold into one line** ("4 gaps in the plan", Show): the weeks below already say
  which have no role.
- **Every state is a word at the row's end**, never a chip: a week's role, a rule's kind, a goal's
  priority and day, Now (in ink; the current phase's bar keeps the orange).
- **One check day, said alike**: a gate and a hypothesis read "Check Sat 28 Nov", passed or not;
  Due and open alone says how late.
- **A change says Added or Withdrawn** in its line; a week's facts break between them, never inside.

The critic (blind, 12-03): 5 to 7, before its fixes were taken (the amber flags, the check day said
two ways, Now in orange, a fact broken across lines). Left: Changes is the longest section and its
additions could fold to one line; a goal's triangle sits over the season's Today label; the measures'
caption explains the system.

## Round 13 (12-03): Claude's reasons in words

Principle 7 at its biggest leak: Claude's reasons cite the store's ids for its own tools, and on
production 49 of the Plan screen's 50 changes did, 352 ids, about two thirds of them in a sentence
("rests on i_…"), where the screen's bracket filter could not reach. The server now words them once,
for Plan's changes and a session's alike: a citation in brackets goes; an id in a sentence reads as
what it names, a shown item by its handle and a session by its title, in quotes; an item of a kind
the page never reads (a note, a fact, a review, a question, an injury note) by its kind alone, so its
text still never reaches the page; a session since removed as "a removed session". A field's value
that cites an id (11 on production) reads alike. Round 12 read back on production: the check-in
first, every state a word, no chip.

## Round 14 (12-03): Plan reads in one pass

Round 13 read back on production: no store id left in Plan's 50 changes (352 before) or a session's;
a hidden kind reads by its kind ("a fact", "an injury or illness note"). On a phone the real Plan ran
13,500 px, its ten changes 6,300 of them and its 13 gates 2,450: principle 6, long lists fold. Built:

- **A change says its day, its item, its reason in three lines and the fields it changed**
  ("Changed: role, intent"), and opens to its whole reason and each before and after. Only a row
  that opens cuts its text; a shut row is one control from edge to edge.
- **A gate says its title, check day and check in two lines**, and opens to what follows and its
  measures; a gate due above is open from the start. The gates with a check day show (at least
  three); the rest fold behind All gates.
- **A due line goes to its item** (a gate, a rule, a hypothesis): a folded gate comes out, opens,
  and takes the focus.

The critic (blind, 12-03): 4.5 to 6.5 on the seed, weighed for the real page (about 8,500 px), before
its fixes were taken (a reason cut with nothing to tap at 320 px, only the title line opening a row,
gates not folding, due lines leading nowhere, "Changed:" in Title Case).

## Round 15 (12-03): orange marks the one action

The audit's third open item. Orange stated things across Profile and its neighbours: the zones link,
the suggestion's icon, a shoe's "First choice", "Set by you" and an injury's "Active" (both chips),
a run's link, "This device", a suggestion's kind, a drill's tag, and every small fold's words. Each is
now a word or a link in ink; the chip tint stays only on an answer the athlete chose, which a test
holds. On the way: Svelte drops the space at the start of an element's text once mounted, so Profile
read "70 kg· declared" and "Training zones→", Plan "Today›" and a zone's bar "12.5min"; each keeps
its space now, under a mount test. "Read-only" is a word, not an outlined pill, and the suggestion row
ends in a chevron.

Round 14 read back on production: Plan 13,500 to 7,500 px on a phone (Changes 6,300 to 2,300,
Gates 2,450 to 600). A due gate's line focused its gate but left it 4,000 px below: the smooth scroll
drew no frame in a hidden pane. It now jumps at once, and the floor test checks the gate lands in view.

The critic (blind, 12-03): colour discipline 8; overall 5, for what remains on Profile: eleven open
shoe-per-run selects (1,500 px), one tall Shoes card, sentences that explain the system.

## Round 16 (12-03): the shoe for each run folds into its row

The open list's third item, first half. Profile drew a select for each kind of run, eleven open at once
(1,500 px on a phone; nine read "traen's order"). Each kind is now one row of 44 px: the run, the shoe
traen uses, its marks ("Set by you", "Stand-in", "Changed") and a chevron. A tap opens that row's choice,
focused, and closes the one open before; a test row has no chevron, since it has no choice.

The critic (blind, 12-03) scored the first cut 4: the shoe was the big line and read "Daily trainer" in
nine rows, the kind that tells them apart a small label above it. The kind now names the row and the
shoe is its value on the same line, in weight only where the athlete set it. Profile on the seed page
runs 2,540 px, from 3,300. Still open from that read: the stand-in sentences, the limit warning in amber
and the double-count paragraph explain the system.

## Round 17 (12-03): said once, on real data

Round 16 read back on production: no choice open, rows of 44 px. The athlete had set every kind, so ten
rows each read "Set by you" in bold, and a long kind beside a long shoe ("ASICS magic speed") broke each
in two, side by side. With every kind set the card now says so once and marks no row; neither half of a
row breaks, and the shoe takes the next line, at the right, when the two do not fit. An end-to-end check
holds the layout and failed on the old one.

The activity page said its time three times: 45:00 on the card, then "How it went" with one row, Duration
45 min against 45 min. The card says the plan in one line under its figures ("Planned 45 min"; as a
caption it pushed heart rate to a row of its own), "How it went" leaves those rows out, and with nothing
else to say (no verdict, score, other row, sets or zones) the section goes: the seed's run page is 1,170 px,
from 1,260. The score's rule, left out when it is one part the screen states, is said once for both screens.

## Round 18 (12-03): the activity's shoe is the kit's row

The activity page drew a run's shoe as an icon, "Shoe", the name, its source, then "Pick a shoe" beside an
open select that read the same name again: five pieces for one shoe, built another way than the session's
kit. It is now the session's kit row: "Shoe" in the label column, the name with Change beside it, where it
came from, the warning, and Confirm as a text button; the choice opens behind Change. The seed's run page
is 1,100 px.

## Round 19 (12-03): said one way

A blind audit of every screen on the seed (12-03) scored the app 6 of 10 overall (Today 7.5, Profile 4):
the parts are good, and the same thing is said or built two to four ways. Three of its findings, small
and sure:

- **No watch line.** The Kit drew "Device: Not sent to your watch" from a plan flag, but traen sends no
  session to a watch, so the line implied the others were sent; on a ride or a swim it was the Kit's one
  row. It is gone, and so is a Kit section with nothing else in it.
- **The activity's card in the session card's words.** "Tue 1 Dec · Run" (it read "Run · Tue 1 Dec") and
  "Duration" (it read "Time").
- **Profile says nothing of the pipeline.** "Anchors come from the threshold pipeline; a dash means no
  current test" explained the system; a row with no test already says "not tested".

Taken back before it shipped: leaving the main set's target out of the structure table because the card
states it. The Expected line under it would then stand where the target stood, which the table's rule
forbids (a prediction never in a target's place). The card and the table each keep it.

## Round 20 (12-03): one look for "selected"

The audit found four looks for a selection: a square black chip (the Activities filter, the chart's axis),
a white pill on a grey track (Stats), an orange tint (effort and feel) and the tab underline; and the
effort scale built apart from the check-in's (five wide answers a row against six, a 1 px edge against
1.5 px). DESIGN.md now says one look for each kind of selection:

- **A chosen answer** keeps the accent's edge and tint, on one scale (a new shared component): the
  check-in's 0 to 10, effort's 1 to 10 in two rows of five and feel's 1 to 5 under it are one size, in
  the same columns. The feedback screen's kind takes the same look.
- **A view of the same figures** (a range, a sport, an axis) is Stats' segmented control: the Activities
  filter and the chart's Time and Distance moved onto it. The black chip and its tokens are gone; a guard
  fails a selection filled in ink.
- **A part of a screen** is a tab: the Profile's Overview and Zones now use the activity's tab bar (words
  left aligned, the accent's underline), not halves of the width with a grey hover fill.

Found on the way: the activity's underline was orange, but its scrolling bar clipped it to 1 px over the
hairline, so it read as black (the audit's "black on another"). The hairline is now drawn under the tabs,
and a browser test fails a cut underline.

The critic (selection 5 to 7 of 10, overall 6 to 6.5) found the switch's grey track invisible on the
page's grey, its chip a circle on "All", a chosen answer marked by colour alone (the accent and the
control edge are alike in greyscale) and the underline running past its word. Fixed: the track has a
hairline, a chip is wider than tall, a chosen answer has a thicker edge and a bold numeral (a browser
test holds it), the underline is as wide as the word. Kept: the chip's edge, its 3:1 against the track.
Left: effort's five a row leave the sixth column empty, the cost of one answer size.

## Round 21 (12-03): one heading on a session

"Session structure", "Kit" and "How it went" were headings, while the purpose, the why, the note and the
changes were rows behind a grey glyph, a small grey label above the purpose: three systems on one sheet.
Now two tiers. Each section of the session (how it went, the structure, the kit, the purpose) opens with
the one heading; the why folds under the purpose it explains (its own heading only when there is no
purpose). The foot is quiet: the notes, an underlined "Add a note" (an inline action, principle 4) and the
changes' row in the body type, under a hairline. The glyphs are gone; tests hold the two tiers.

The first build gave every row the heading (critic: 4 to 6 of 10, "a settings menu": the note an action
dressed as a heading, the foot as loud as the session, "this session" three times in four headings). The
two tiers answer it. The purpose's text no longer leaves a word alone on its last line (`text-wrap: pretty`).

## Round 22 (12-03): the Calendar's rows read as rows

The time sat in a column on the right in the figures' face, cutting every title near it ("Easy aerobic
run along the c…"), against DESIGN.md's row rule (numbers ride the line under the title). A Calendar row
is now the list's row: glyph, title on the row's width, a line under it (state, time, Key, target or
distance) and the chevron that says it opens. The unplanned and standing rows follow it, two lines each;
"Standing" is a word, not a dashed chip. Today's rows no longer say "To do" (planned says nothing,
principle 3; today's band says the day). The week card loses its photo (photos belong to the session
card and Today's cards).

The critic (5 → 6) found the line's state pushing the time to three places down one week ("Done",
"Done · Unplanned"), and three rows' distance dropped. The line now leads with the figures in one order,
time, distance, Key, target (DESIGN.md, Rows), and ends on the state, a mark and a word before the
chevron; an unplanned activity ends on a done mark and "Unplanned", a commitment on "Standing", and a row
with no chevron keeps its place, so the end words line up too. A browser check measures both columns and
fails when a row drops its time or distance; it failed with the state first. The critic's second look:
7. "Unplanned" now sits in the line's quiet ink beside the done mark, so it never outweighs Done. Kept
on purpose: a phone's line holds the time, the distance and one more, so a key run's pace drops before
its distance (the week is read for its load; the pace is one tap away). Making Key a mark by the title,
which would free that place, goes with the week card, where Key is a dot.

## Round 23 (12-03): the week card says its two measures and drops its legends

On Week the strip under the figures carried two legends, "h:mm per day" and "• Key", over rows that
say Key and each state in words: Key had two looks, the legend more ink than it explained. The strip
there now has no legend and no key dots; each day keeps its time under its bar in the quiet ink
(DESIGN.md: the minutes beside the marks) with its state's mark in colour, the figures above saying the
unit; the bars rise on a track nearly twice as tall, so a 15-minute day is a bar, not a hairline. The
week's training time is captioned "Trained", on Week and Today: it counts the unplanned training too,
so beside "Planned" it read as the plan's share done, and beside "Sessions done" as the same count.
Today's column, on both strips, is its letter in the accent; the outline round it was the loudest mark
on the card. The critic: 5 (before) → 6 with the times taken out (a first build that broke the
minutes-beside-the-marks rule) → the times put back. Kept on purpose: "Planned:" before the by-sport
split, so a plan figure never reads as a result once something is done.

## Round 24 (12-03): a strength session the watch recorded reads as its plan

The watch-recorded strength session showed the log as if waiting to be filled: "0 / 8 sets" over an
empty meter beside "From your watch", a grey ring and a grey Skip on every set, and two grey dots per
exercise, under a green Done card. Such a log is now the plan to read, headed "Planned" as How it went
heads its column: each exercise one flat row, its dose, rest and tempo on one line, with no counter,
dots, ticks, Skips or chevrons. A block heads with its title over one quiet line, its kind where blocks
differ by it and a round group's format ("Mobility" over "Flow"); "Main" over the title, "Flow" beside
it and the round counter under them ran together. A bodyweight set no longer says "BW" on every row; the
exercise's line says "Bodyweight" where the plan does. The critic: 4 → 7; its second look's fixes
(no sentence explaining the watch, no "2 rounds" over "2 × 8/side", flat rows) are in. Left: the session
card's "8 Sets" is the plan's count on a done card; the seed's strength title names lifts its list
does not hold.

## Round 25 (12-03): the Profile is one sheet for the athlete

The athlete's name, Physiology, Thresholds and Injuries were five cards, one for a single weight and one
for "No injuries on record", their headings inside while Shoes' and Notifications' sat outside. They are
one sheet now, its sections divided by inset hairlines, with no "Read-only" word; every card carries its
heading inside. Each figure's day stood on its row ("declared 2026-07-01" five times, and the FTP's line
"3.87 W/kg · 2 readings to 2026-10-28 · FTP 2026-10-28" wrapped to three lines with the same day twice); a
day is now a column named once, "Declared" or "Since", in the screens' date form, and the thresholds carry
theirs (D214). The name and the figures take the display width; a shoe's km is on the same step, not over
them. A shoe past its limit no longer says "warn at 800 km" above the warning; Retire waits in a shoe's
edit, so its row's buttons fit a phone. Run kinds keep their shoe and chevron on the first line.
Notifications opens with the phone's state. The critic: 4 → 6, then 7 on its second look, whose fixes
(one day column across the sheet so the figures end at one edge, units in the second ink, even room
around the hairlines) are in.

## Round 26 (12-03): the shoe table folds

"Which shoe for which run" was eleven rows always open, more than half the Profile on a phone. It folds
under its heading now, as the retired shoes do, and opens by itself while a row carries news (a
retirement's note, a change just made); with every kind set, the line "You set the shoe for every kind
of run." says what is behind the fold, and the convention is said only over the rows. The card's three
folds share one look. Notifications keeps the phone's state and folds what a notification shows under it.
"May be counted twice" says what happened and what to do in fewer lines. The critic: 7 → 8; left: the
shoe warning's colour and length (its words are the science's template).

## Round 27 (12-03): Plan's weeks read as the Calendar's, the season's year is whole

Plan's weeks stood in a 56 px column of "W49" over their days, which broke "30 Nov – 6 Dec" over three
lines on a phone. Each week is now named as the Calendar names it (Last week, This week, Next week,
Week 51), its days beside the name and its role at the line's end. The season's line wrote a new year as
"Jan 27", read as a day; it says "Jan 2027", with at most five month labels so a whole year fits beside
the next month. Today is a line down to its word, the word centred under it, so it no longer sits under
the B race's mark as if it labelled it. Today's strip legend drops "h:mm per day", as Week's did: the
figures above say the unit. A done strength card's exercise and set counts say Planned, as a done main
set does. The critic: Plan 5 → 7, Today's strip 7 → 7, the strength card 6 → 7.

## Round 28 (12-03): a shoe's row opens its edit

Every shoe carried a row of pill buttons, Edit and Make first choice, under its name and km, so the card
read as a list of buttons. A shoe's row is now one control that opens its edit in place, with the down
chevron every fold and kind row on the card uses for "opens here"; the first choice is a box in the edit,
as it is when a shoe is added, beside Retire. "Add a shoe" is the card's one button. The limit's warning
keeps its words (the server's sentence, E-S47) and its amber flag, and says them in regular ink: in amber
semibold it read as a second orange. A shoe with no runs no longer says "0 runs" beside its km. The
critic: 5 → 7; its point on the warning's length stays with the science's template.

## Round 29 (12-03): the session card's photo fits its text

The session card's photo stood at a fixed height, so a short title ("Sweet-spot intervals", "CSS swim")
left a band of about 130 px under itself before the figures. The photo is now as tall as the text beside
it, down to a floor that keeps it about square, and the figures come up some 60 px; a long title keeps the
photo at its most, as before. Fitted shorter, the photo keeps its top, where every subject's head and its
one orange item are: a centred crop cut the rider at the forehead and lost the helmet's orange (the
critic's first look). The critic: 6 → 6 on its first look, 7 with the crop held at the top.

## Round 30 (12-03): the season's goals under their own name

Under the season's line the phases and the goals were two lists divided by a hairline, and the critic of
round 27 read them as one list out of date order (a December race under January's Build 1). The goals
now sit under a quiet "Goals" heading, which also names their list for a screen reader.

## Round 31 (12-04/05): colour where it carries meaning

The owner asked for more colour where it helps reading, the zones in the colours other apps use and the
TSB bars coloured by how loaded he is, the black-and-white look gone (D215). Colour now has five jobs,
each with its own tokens, and everything else stays ink and grey (DESIGN.md, "Colour"): act here, state,
intensity, load and streams.
- Zones wear the watch colours by intensity rank, not row, so the swim's Threshold and the bike's Z4 are one
  amber: on the Profile (a solid swatch and the name), a session's profile (each step in its zone's planned
  tint under a top edge in full, the zone read from the athlete's tables), time in zone, laps, and Stats'
  easy, moderate and hard weeks. Fixed on the way: "VO2max" drew in Z2's blue and Z6 in no zone colour.
- The load chart: CTL blue, ATL red, and each past TSB bar on one diverging scale at Friel's coaching edges,
  red where the last days' load is above the longer average, blue below, pale grey near it, darker the
  further out. Not "below −25 is red" as asked: the edges are a coach's experience, not tested (E-S95,
  E-S195), so the bands say where load stands, never risk or readiness, and there is no green to promise a
  safe zone. A key on the number line says which end is which; drafted days are a dashed line, unbanded.
- An activity's heart rate red, power violet, pace or speed blue. Photos stay black and white: pictures,
  not data.

The critic, first look (before → after): reading at a glance 3 → 8, restrained 9 → 6, one meaning per
colour 5 → 7, legible 5 → 6, one calm instrument 8 → 7. Its five problems were taken: the drafted bars'
grey read as the near band (now a dashed line); the key gave numbers, not meaning (now a strip with ends);
the expected bulk was loudest (easy a light tint, the build step lighter, profile steps tinted); the ochre
Z4 read as the accent under deuteranopia (ΔE 0.4; now a light amber, 9.4); zone pills looked like chips.
Second look: 9, 7, 8, 7, 7. Kept as decided: the −10 to −30 step stays a clear salmon, since the owner
asked to see a hard block; Z5a and Z5b share Z5's red, one rank (open below). The science review's
point that the far-above red sits near Z5's (Stats' hard minutes) is kept too: each card has its own key.

## Round 32 (12-09): the Calendar on a wide screen

The owner asked for a Calendar on his PC that reads like TrainingPeaks' (D220). His screen is 3440 px
wide and showed one week at 360 px beside a session. From 1360 px the Calendar is now four weeks as
rows of seven days and a column for each week; below it, the phone's week, unchanged.
- A session is a tile: glyph, title, time and distance (what was done once done, the plan's time
  beside it on a partial or modified one), TSS and Key, the state's mark and word, a thin left edge in
  the state's colour, the done surface when done. Units on every duration; figures wrap whole.
- The week's column scans down the rows: name and role, Trained, Planned, sessions done, CTL, ATL and
  TSB with the band's words beside its swatch (never the swatch alone), the plan's intent last; the
  load chart's note once under the grid.
- Today is its date and word in the accent, no tinted column. The steps move four weeks.
- A tile opens the session in a sheet from the right, over a scrim, its body on the page background so
  the session card is not a card in a card. The split view retired.

Draft 1 went to Neon (review mode, its own worktree); it found the week's "of planned" counting an
unplanned ride (round 23's bug again), a TSB swatch with no words, today said three ways, bare
durations, a glow on the selected tile, 1280 px too narrow, and the Calendar and Stats counting
planned load differently. All taken; the figures are Stats' own. Neon drew the refined design itself
(an HTML page, rendered unedited); the build kept traen's band words where its picture said "Below
baseline". The code review found the week's standing commitments counted from today on the phone
and from Monday in Stats and the grid: each week now carries their minutes over all seven days, so
the three agree, and the column says the standing time Planned holds ("2:30 h standing"). Once
illness registration was live (D221), a week with days ill got its lane under the dates, a quiet band
in the body charts' tint with "Ill" on its first day, and "2 days ill" in the column, by D221's one
counting rule. Read back on production on 12-09 (PR 120, structure and numbers only): the grid at
1360, 1720 and 3440 px with no sideways scroll and no figure cut, capped at 1840 px and centred; one
column at 1359; this week's trained and planned time and TSS equal to Stats'; the side sheet open
and closed with Escape, the focus back on its tile; the first build after the deploy 4.3 s, a stored
page under 0.1 s. Left: a done tile's distance covered (the week's sessions carry none).

## Open, ranked

From the audit of 12-03, merged with what was open.

1. **Today's strip on a day part done**: Thursday's "1:54" is the day's whole time in ink beside done
   days' green times with a tick, and the critic could not tell planned, done or left (the day's head
   says "1:26 h left"). One meaning for every figure in the row, the bar and tick carrying done.
2. **A done session says it several times**: a done strength session's Done, the pressed "Completed"
   toggle and "Completed 12 of 12 planned sets"; "Autosaves" beside "Save session". The toggle in one
   place, its look one state, is a deliberate rule: change it with its reason.
3. **The strength card** says planned twice once done ("Duration · planned 30 min", the counts' Planned)
   and "Difficulty 2/10" does not say whose; the set ticks are 26 px rings in 44 px targets.
4. **Profile's shoes**: the warning repeats the shoe's name on two lines under it (its words are the
   science pre-review's template, E-S47, and the run's shoe pick needs the name); "traen's order is a
   convention; your choice always wins." explains the system over the open table.
5. **Plan's season**: Base 2's Now well and This week's row say now two ways.
6. **One name per quantity**: "TSS" on Stats, "Load" on the activity; "2026-11-23" beside "23 Nov".
7. **The session card's band** is down to 60 to 80 px on a short title, decided by the photo's floor; the
   figures could start under the text beside the receding curve.
8. **Four rating scales**: difficulty 3/10, expected RPE, effort 1 to 10, feel 1 to 5, the check-in's
   0 to 10. Effort and feel after a session are their own thread (the watch's answers first).
9. **"Off range" marks only an adverse day's counted channels** (E-S183), and the screen does not say
   what the mark counts. The science keeps the rule; the words for it are open.
10. **Today's run card** repeats the kit's shoe row; one place to write after a session (the note and the
    post-session record are two).
11. **A title longer than a name** is the authoring contract's to cap (tier 2, the plugin); a cited
    hypothesis reads as its whole claim in quotes inside Claude's reason.
12. **Z5a and Z5b share one red** in the run's tables (one intensity rank); a step between Z5's red and
    the plum would tell them apart. The session structure's rows carry no zone mark beside the profile's.
