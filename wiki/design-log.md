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

## Open, ranked

1. **A hand-logged strength session's** log, opened, still reads as a form; its exercises are cards
   inside the sheet.
2. **The kit's shoe row** has six pieces for one shoe (the pick rule, "Not confirmed" beside Confirm,
   the 800 km line in amber); Today's run card repeats it.
3. **Chips that state** ("Est." on activity rows, "Hold week" with a bar and a count that repeat the
   figures under them); the activity filters lack Strength.
4. **Words**: "Execution score · duration only" (a score of 100 that rests on duration alone, beside
   28 of 30 min), "CSS +0 s/100 m", "by Other source", the Overnight closing sentence.
5. **A short title leaves a band beside the photo** once the figures sit below it.
6. **After a session**: one place to write (the note and the post-session record are two), Effort
   and Feel as buttons.
7. **Desktop at 1280 px**, Plan's density, Profile's shoe-per-run selects; a motion review.
8. **A title longer than a name** (five lines of display type) is the authoring contract's to cap,
    a tier 2 change for the plugin, not a screen fix.
