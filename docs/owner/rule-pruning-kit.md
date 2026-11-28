# Pruning your standing rules before the import

**Spent.** This kit served the one review before the notes import, which ended on 2026-11-23; it is kept as the
record of that review's test (D143) and is not run again.

**Draft 2, 2026-11-22.** For the owner. Run it in your own Claude, in the Project that holds your notes document.

Draft 1 asked "is this rule still needed?" and kept 32 of 36. Your own verdicts on that run (22 November) kept 20
and set a different test: a standing rule is only worth keeping when your Claude could not have worked it out
itself. Draft 2 writes that test down and turns the default around: a rule has to earn its place.

## The principle

Your Claude already knows endurance training and the sports science behind it, reads your data in traen, and plans
the season. A rule that only says what a competent coach would conclude from that is noise: it costs room in every
conversation, freezes a choice that should be weighed again each block, and crowds out the rules that matter.

**Keep a rule only if your Claude could not know it or reach it on its own.** That leaves five kinds:

1. **Your own numbers**: a ceiling, a range or a step size that is yours, not the textbook's (an easy-run heart-rate
   cap, an easy-ride power range, how much a target rises between tests, a fuelling ladder, a side-to-side target).
   A number is not frozen: give it a review date or say what should make your Claude look at it again.
2. **Your life and your arrangements**: time caps per day, sessions someone else runs (a club, a coach), where a
   session sits in your week, a fixed day, a camp or a trip.
3. **Steps you have agreed for a current injury**, written as a condition on a named session ("only when ...",
   "only after ..."), and the order of a staged return.
4. **What you want recorded**: a score, a test or a log you have asked for. Keep it even when a check-in also asks
   for it; the rule is why the check-in exists.
5. **Your own test protocol**: what you test, how, and when.

**Drop everything else.** In particular:

- **General training knowledge**: change one thing at a time, a missing report is not a good report, unload weeks
  keep the shape at less time, nothing new on race day, how to mix carbohydrate. Your Claude knows these.
- **Advice on kit, technique and daily life**: shoes, cadence, a running cue, footwear at home. Useful advice, but it
  does not shape the plan, and your Claude can raise it when it is relevant.
- **Method choices your Claude should weigh again each block**: the loading rhythm, whether runs are steered by heart
  rate or pace, which kinds of session a block leaves out. These belong in the block's plan, with the reason,
  decided anew each time.
- **What the plan already shows**: a session's frequency or importance is in the sessions themselves.
- **Copies and lapsed rules**: one rule that another already covers, or one whose reason has passed.

When in doubt, drop it. A dropped rule is not lost: it is ended with your reason and kept as history, and your
Claude can bring the idea back the day it is needed.

The safety floor (the red flags, the referral line and your own pain-monitoring practice) is not a rule and is not
touched.

## What it takes

About 30 to 45 minutes, my estimate. One chat. Nothing is written to traen.

## The steps

1. **Make the Markdown export of your notes document first**, if you have not, and check that one table came
   through intact. It is the safety copy of the notes as they are today. Keep it outside the repository.
2. **Open a new chat in your Project and paste the prompt below**, all of it.
3. **Your Claude lists every rule in force with a proposal.** It proposes; you decide.
4. **When every rule has your answer, say "write it down".** Your Claude changes your notes one line at a time and
   adds a tab "Rule review" with every rule and your decision. That tab is what the import reads.
5. **Ask for the totals** and send me only that small table. No text from your notes leaves your Claude.

## The prompt (paste all of it)

```
We are pruning the rules in my training notes before they are imported into traen. Do not write anything to traen in this chat. Do not change my notes document until I say "write it down".

The principle: standing rules should be few. You know endurance training, you can read my data in traen, and you plan my season, so a rule that only says what a competent coach would conclude from that is noise. Keep a rule only if you could not know it or reach it on your own. When in doubt, propose DROP.

1. Read every tab of my notes document in full. Find every RULE in force: something that applies again every session, day or week until it is lifted. A one-time decision about one step, which branches on pass or fail, is a GATE, not a rule: leave gates out. The safety floor and my own pain-monitoring practice are not rules: leave them out and never propose changing them. Group copies of the same rule into one.

2. For each rule, apply this test and propose KEEP only if it is one of these:
   - MY NUMBER: a ceiling, range or step size that is mine, not the textbook's.
   - MY LIFE: a time cap, a session someone else runs, where a session sits in my week, a fixed day, a camp or trip.
   - INJURY STEP: an agreed condition on a named session for a current injury, or the order of a staged return.
   - RECORD: a score, test or log I asked for (keep it even if a check-in also asks for it).
   - MY TEST: what I test, how and when.
   Otherwise propose DROP and name the reason in a few words:
   - KNOWLEDGE: general training knowledge you would apply anyway.
   - ADVICE: kit, technique or daily-life advice that does not shape the plan.
   - METHOD: a method choice you should weigh again each block (rhythm, HR or pace, what a block leaves out).
   - SHOWN: the plan's sessions already show it.
   - COPY of Rn, or LAPSED.
   A clinician's limit on what or how much I may train is an INJURY STEP; a clinician's cue or advice is ADVICE, and you say "clinician" so I see it.

3. Show me one table, one line per rule: number (R1, R2, ...); a head of at most 80 characters; the kind or the drop reason from step 2; KEEP or DROP; for a KEEP that holds a number, what should make you review it (a date or an event). Keep reasons to a few words. Do not show copies, character counts or other bookkeeping unless I ask.

4. I answer every rule in one go, or in a few lines. Where I keep a rule and its review is not stated, ask once in a single list; "not stated" is a fine answer. Do not ask me for anything else about rules I drop.

5. Hard limits: never loosen a kept rule by rewording; do not invent anything the notes do not say; a restriction for an injury or illness ends only on my word, which my DROP is, except a clinician's limit on what or how much I may train, which needs the clinician's word.

6. When I say "write it down", change my notes document one line at a time, never rewriting a tab from recall:
   - a dropped rule is marked ended in place, with my reason and today's date in the log tab;
   - a kept rule keeps one text where its fullest copy was; each other copy becomes a pointer to its number;
   - add a tab named "Rule review" with today's date in its first line and one row per rule: number, head, kind or drop reason, decision, review, and the tab where its text now lives.
   Then read the changed lines back and tell me if any change did not land.

7. Finally report COUNTS AND SIZES ONLY, with no text from my notes: rules in force before (count, characters in full); KEEP and DROP counts, and DROP per reason; rules in force after (count, characters in full, each rule once); copies replaced by a pointer; kept rules with no review stated; anything that did not fit this review, in one neutral phrase each, without quoting the notes.
```

## What to send back to me

Only the table from step 7. Glance over its last line and remove anything you do not want to leave your account.

## What happens with it

- The import stores each rule once, as the review tab says: kept rules in force, dropped ones closed with your
  reason, copies not at all.
- The rules in force after the review become the baseline for the check eight weeks after the move: no more than
  that count plus five.
- The fewer rules, the more of the opening read is left for your current training. The never-cut mark is 18,000
  characters (D138).
