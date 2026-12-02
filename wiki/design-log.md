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

## Open, ranked

1. **Activity** has none of the system yet: a grey tile behind every figure, a "Done" chip, the form
   before any figure; its heart-rate caveat is a sentence written for the athlete's Claude, and the
   wrist sensor is set in orange to alarm. Next round.
2. **The session's structure is said three times** (the main-set row, the profile's label row and
   key, the numbered list).
3. **A done strength session** shows its log as if empty ("0 / 8 sets", empty boxes, ×), its
   exercises as cards inside the sheet.
4. **The kit's shoe row** has six pieces for one shoe; Today's run card repeats it.
5. **Chips that state** ("Est." on activity rows, "Hold week" with a bar and a count that repeat the
   figures under them); the activity filters lack Strength.
6. **Words**: "Execution score · duration only", "CSS +0 s/100 m", "by Other source", the
   Overnight closing sentence.
7. **A short title leaves a band beside the photo** once the figures sit below it.
8. **After a session**: one place to write (the note and the post-session record are two), Effort
   and Feel as buttons.
9. **Desktop at 1280 px**, Plan's density, Profile's shoe-per-run selects; a motion review.
10. **A title longer than a name** (five lines of display type) is the authoring contract's to cap,
    a tier 2 change for the plugin, not a screen fix.
