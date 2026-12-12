---
id: 2026-12-11-memory-handoff
question: Which representation or lifecycle rule from a field that keeps a longitudinal record of one person for a series of fresh practitioners would hand the next conversation more of what its decisions need than the plan store and brief do, and does a head-to-head test on synthetic histories replayed through traen's own code bear it out?
lens: transfer
topic: memory
status: finding
data: synthetic
started: 2026-12-11
---

# Which representation or lifecycle rule from a field that keeps a longitudinal record of one person for a series of fresh practitioners would hand the next conversation more of what its decisions need than the plan store and brief do, and does a head-to-head test on synthetic histories replayed through traen's own code bear it out?

**Review** (`review.md`, added by the principal): survives with reservations. The frozen result reproduces exactly,
and with the stub sizes corrected, on a second seed set, H1 still passes its frozen rule in five of six
configurations. The reservations: the configurations carry about 1,300 characters more than their labels say; the
rule delays the index cut rather than keeping durable facts in view (at one durable fact a week the median first cut
moves from week 58 to 84, or from 44 to 72, and by year three neither arm prints more than the floor); up to two
thirds of the gain rests on an unswept, invented rate of ended fact windows; the outcome counts only the gain side;
and the idea is known from agent-memory work the finding does not cite (a current/history split under a budget,
expiry-first eviction, validity intervals on facts). What holds best is the cliff itself: on traen's cut days the
brief left a median of 29 to 57 % of its 24,000 characters unused, and expired items add about 5,000 characters of
index a year. The decisive next test is cheap: the owner's open items counted by kind and age (structure only),
which places the real store on this grid. Scores V3 O1 E2 S2 R2 F4.

The investigation's summary, kept current by its researcher: what is being tested and why it matters for an
athlete or for traen, what was found, at which evidence level (research/README.md, "Evidence"), and what is
left open. The working record is `log.md`; the frozen plan `prereg.md`; the claim, once there is one,
`finding.md`; the review `review.md`.

## Summary

**Tested.** Whether a lifecycle rule from clinical records (the HL7 International Patient Summary keeps the
current Problem List apart from the History of Past Problems; problem lists that only accumulate are a known
failure) hands the next conversation more of the athlete's durable facts than traen's brief does over months of
history. Head to head on synthetic two-year histories written through traen's own store write and read through
its own brief code (`replay.py`, arms monkeypatched in a throwaway worktree), against traen as is, an
always-counted index, and a naive recency cut.

**Found** (empirical observation on synthetic data, preregistered, confirmed on fresh seeds; `finding.md`).
Past week items, ended phases and ended fact windows stay open by design and fill the brief's index until its
all-or-nothing first cut, after which durable facts (standing, no window) are only counted. Reading them as
history raised durable-fact coverage by +0.27 to +0.47 in five of six configurations (undecided, +0.13, in the
lightest); with a graded recency cut added it reached 0.92-1.00 against traen's 0.35-0.87. Recency alone beat
the borrowed rule only where durable facts were many. Pinning durable facts through the cut was not free.

**Open.** Whether a printed line changes a decision (a model-as-subject test); the owner's store's real counts
(how many week items, facts and windows it holds now), which decide when the first cut arrives; reviews'
lessons and closed hypotheses' outcomes, never printed by the brief (code reading).
