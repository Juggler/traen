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

## Open, ranked

1. **Four rating scales**: difficulty 3/10, expected RPE, effort 1 to 10 and feel 1 to 5, and the
   check-in's 0 to 10. Effort and feel after a session are their own thread since 12-02 (the watch's
   answers first): the redesign leaves those answers alone.
2. **"Off range" marks only an adverse day's counted channels** (E-S183): a channel whose 7-day average
   is out on its own, or HRV on watch beside two counted channels, has its line and no mark, and the
   screen does not say what the mark counts. The science keeps the rule; the words for it are open.
3. **A done strength session says done several times**: the card's Done, the Completed pill, "Completed
   9 of 9", the count and the dots. Its log says "Autosaves" above a "Save session" button (the button
   also stops the clock). A watch-recorded log is read only but still draws its set controls.
4. **The kit's shoe row** has five pieces for one shoe (the pick's rule as an arrow, which is the
   science-reviewed line in the shoe rules, "Not confirmed" beside Confirm, the 800 km line in amber);
   Today's run card repeats it. The activity's kit picks its shoe from a select.
5. **The session card's figures**: under a one-line title a band of up to 120 px stands beside the photo
   above them (round 8: neither a shorter photo nor figures beside the curve holds on every session); the
   main set's legend repeats its target ("CSS 1:50 /100 m") under its figure; the top figures and the main
   set's sit on different columns.
6. **The activity's result** can be one duration row beside the card's time (a caption with the plan
   wraps the card's four figures); the "Training load / Load 42" group of one row. On a wide screen the
   activities list's figures end in one edge but are not columns.
7. **After a session**: one place to write (the note and the post-session record are two).
8. **Plan's density**, Profile's shoe-per-run selects; a motion review.
9. **A title longer than a name** (five lines of display type) is the authoring contract's to cap,
   a tier 2 change for the plugin, not a screen fix.
