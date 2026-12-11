---
id: 2026-12-11-decision-information
question: Do traen's Overnight readings tell a coach anything about how the day's steady session will go that the training log does not?
lens: decision
topic: decisions
status: negative
data: athlete
started: 2026-12-11
---

# Do traen's Overnight readings tell a coach anything about how the day's steady session will go that the training log does not?

**Review** (`review.md`, added by the principal): survives with reservations. The frozen analysis ran once on data
fetched after the freeze, its output reproduces byte for byte, and the test holds its error rates on the held-out
year's own dependence. The reservations: the bound under 4 % came from a low draw, and three reasonable variants (a
narrower intensity band, a 10-session recent level, paired-sensor heart rate only) turn the verdict undecided, never
reversed; the plan's line contrast flagged only the adverse side while traen's panel flags either side (with the
panel's lines the contrast is +0.7 %, -0.4 % to +2.0 %); and after a flagged morning the athlete trained less often
than the log explains, so the readings are not uninformative about the day's training, only, here, about a steady
session's heart-rate cost. The sentence below that a same-day rule "changes sessions for nothing" goes beyond that.
Scores V3 O2 E2 S2 R1 F3.

**Why it matters.** Every same-day use of the readings (keep, ease or move today's session after a poor night or a
high resting HR) assumes they say something about today's session that the coach cannot already read from the
training log. traen puts them in front of the athlete's Claude for that decision (the Overnight panel, `wellness`,
plan_brief's `latest`). If they carry no such information, a same-day rule built on them changes sessions for
nothing; if they do, it is worth knowing how much.

**What was tested.** For one athlete's steady runs and rides: the heart-rate cost of the session at its output
(log average HR against a past-only model of output and conditions), with and without the six readings as traen
scores them, on top of a training-log model (recent cost level, TSB, the two days' loads before, a late finish,
days since the last session, sport). Exploration on 2021 to 2025; preregistered margins (4 % of the variance, a
2.5 % cost difference for traen's lines); one confirmatory run on the held-out 2026 (`prereg.md`, ledger
`heldout-2026`).

**What was found** (empirical observation, one athlete, preregistered, negative; `finding.md`). On 156 held-out
sessions the six readings explained 1.3 % of what the log left (exact 95 % interval 0 to 1.7 %, p 0.93), and
sessions on mornings with an Overnight line differed by +0.4 % (95 % interval -1.2 % to +2.1 %): by the frozen rule,
no decision-relevant same-day information about the heart's cost of a steady session. Two qualifications carry
equal weight: the bound is short partly by chance (at a typical null draw this design bounds at about 7 %), and
the claim is firmest for resting HR and sleep (an out-of-sample forecast trained on the earlier years gained at
most 1.2 % of the log's error) and weakest for HRV (upper bound 5.7 %, and little history). Perceived effort (RPE,
100 runs) was shown neither way (upper bound 13.7 %).

**Open.** Robustness on this year to the choices the plan did not need (the clip, the steady filter, zero-filled
HRV); HRV with a second year of data (about 290 sessions bring the typical bound under 4 %); outcomes this test does
not see (interval quality, the training response of a block, illness). Working record: `log.md`.
