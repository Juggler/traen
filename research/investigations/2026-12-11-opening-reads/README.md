---
id: 2026-12-11-opening-reads
question: Which property of what the plugin's tools return to the athlete's Claude most plausibly misleads or under-informs a coaching decision, and does the premise hold in what the tools actually return, the call record's counts or the literature?
lens: coach-cognition
topic: representation
status: inconclusive
data: synthetic,athlete
started: 2026-12-11
---

# Which property of what the plugin's tools return to the athlete's Claude most plausibly misleads or under-informs a coaching decision, and does the premise hold in what the tools actually return, the call record's counts or the literature?

**Review** (`review.md`, added by the principal): unsupported, refuted in part, so the status stays
`inconclusive`. The weak core holds: four dose-part labels that bear on a decision are defined nowhere the athlete's
Claude reads (`mid`, `no review`, `1 of 28d planned` and a week's `intensity:`), and a fifth, `onset`, only in
`session_context`'s result. The claim as written does not: the 35 counts verbatim strings, not meanings; "none is
defined anywhere the coach reads" fails for 6 of the 16 labels inside the census's own scope and for 4 more in reads
the coach makes (two of the examples below, calibration's direction and the reference of `typical` and `normal`, are
stated on the printed line itself); and a second reader upheld 5 of the 16. The frozen quiz could not decide as
built: one key contradicts the brief it quizzes (a16: difficulty 7 makes a session key, not hard), the keyed option
is the longest in 31 of 32 items, one control's label is missing from one of its two texts, and its power assumed
independent answers. The call-record premise rests mostly on the week of the old skill: in the week to 2026-12-07
`plan_brief` was missing before none of 6 `put_sessions` visits, and the contract and the overview before 1 of 6
each. Missed: Anthropic's guidance on writing tools for agents (2025-09-11) and a semantic-layer benchmark of
current Claude models (arXiv 2604.25149). Scores V1 O1 E1 S2 R1 F3.

**What was tested.** Of what traen's tools hand the athlete's Claude, the brief's training-dose part is the text a
plan write nearly always follows (the call reports: `plan_brief` missing before 3 of 18 `put_sessions` visits; the
contract before 7 of 18, the overview before 10 of 18), it comes first in the brief, and each session write answers
with the same lines. Its size has been held to a mark by trimming labels and keys (the history in the comment on
`DOSE_MARK_CHARS`). The question: does it carry labels whose meaning the coach can read nowhere, open to a reading
that changes a decision?

**What was found (empirical observation on traen's own text, synthetic fixtures; no inference).** Of 49 labels in
the dose part as traen renders its fixtures, 35 have their meaning stated nowhere the athlete's Claude reads (the
brief, the 32 definitions, the skills, the contract). 16 were judged open to a decision-moving second reading (for
example calibration's ratio with no stated direction, `stale very_stale` and `current aging` as two unlabelled
fields, `pace 0.79` with no unit, `d7`, `typical` and `normal` with no reference named, `onset` and `intensity:`
homonyms of contract terms); none is defined anywhere the coach reads. traen's text quiz (D204) quizzes only the
published text, never a tool's result, so it could not have caught this. Literature (established): stating what
columns and values mean raised models' accuracy 13-20 points on BIRD, and GPT-4 misread about a quarter of
abbreviated column names with nothing defining them (NameGuess); none of it tests a training brief or a current
Claude.

**What is open.** Whether a model actually misreads these labels is untested (the hardest assumption: strong
models infer a lot from context). A model-as-subject quiz with gold answers from code is preregistered and frozen
(`prereg.md`; 32 held-out items in the private folder), not run: it needs the owner's model-spend cap (a few USD
estimated). It decides H1 (two or more of the 16 labels misread) with good power and the key's benefit only if four
or more are. Status `inconclusive`: the premise holds on the text, the consequence is not measured.

Side observation (fixtures only): on the fixtures' busy day the never-cut rules fill 52-57 % of the brief, and the
label-heavy day's brief holds no goals or phase part at all; the fixture has the pre-D259 store's shape, and the live
store is not the lab's to read.
