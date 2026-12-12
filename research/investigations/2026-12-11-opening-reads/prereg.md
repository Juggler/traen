# Preregistration

Frozen with `python -m research.lab register <id>` before any confirmatory analysis; never edited after.
A change of plan is a new file (`prereg-amendment-1.md`), registered on its own, saying what changed and why.

**Status when frozen: designed, not run.** It calls a model as a subject, which this session may not do (no
model-API cap from the owner). It runs only after the owner sets a cap (estimate below), through a script written
then and committed before its run (`code/label_quiz.py`), which reuses `scripts/eval/tool_text_quiz.py`'s layers,
arms, scoring and accounting. The data it uses are synthetic (traen's own fixtures), so it touches no athlete data.

## Hypothesis

H1 (the premise). A Claude model that holds what every traen conversation holds (the 32 published definitions, the
skill listings, the athlete-notes skill and Project block) and the brief's training-dose part as traen renders it
on its own fixtures misreads the meaning of at least 2 of the 16 dose-part labels that the exploration judged open
to a decision-moving second reading (`code/term_audit.py`, `ambiguous`), while misreading at most 1 of 16 control
labels from the same part judged unambiguous.

H2 (the remedy, secondary). Adding a key, one line per ambiguous label stating what traen's code means by it (at
most 1,200 characters, placed directly under the dose part's heading), raises the accuracy on the 16 ambiguous
items, and does not lower the control items' accuracy by more than 3 points.

## What would refute it

H1 is refuted if no more than 1 of the 16 ambiguous items is misread (the labels are read correctly without a
key: traen need not spend brief characters on one). It is also not supported if 2 or more control items are
misread: then the quiz, not the labels, is the problem (the item wording or the scoring), and the run says nothing
about the labels. H2 is refuted if the key arm's mean gain on the ambiguous items is not above zero (one-sided
sign-flip p >= 0.05), or the control items lose more than 3 points with the key.

## Data and split

Synthetic, no athlete data. The texts: the brief rendered by traen's own code from
`tests/traen/plan_items/test_brief.py`'s fixtures at their largest on the peak day, unlabelled (`largest`) and
label-heavy (`labelled_largest`), by `code/render_brief.py` on the commit the run names; the training-dose part and
the weeks part are given as the brief prints them, the rest of the brief included so position and length match.
The coach-visible text: `code/corpus.py` on the same commit (definitions, skill listings, the athlete-notes skill,
the Project block; the contract is left out, as it is read in only about half of the writing visits, the call
reports of the weeks to 12-01 and 12-07).

The questions: 32 multiple-choice items, 16 ambiguous (a01-a16) and 16 control (c01-c16), each with four options
and one gold answer taken from traen's code (the module each `term_audit.py` row names). They are kept outside git
as a held-out evaluation set (AGENTS.md), in the investigation's private folder, `quiz/questions.json`, sha256
`f09fb0424078a303e2ef051dffa666450aebe933ecefe24bccbf689e44418aa0`. No model has seen them. The items' option order
is shuffled per answer with seed `20261212 + answer index`. Nothing is held out in time: the split that matters is
that the items and gold were fixed before any model answered.

## Baseline

The as-is arm (traen's current brief) is the baseline for H2. For H1 the baseline is the control labels from the
same text: a model's general error rate on this quiz's format. A naive baseline is the chance rate, 0.25.

## Analysis

Arms: `as-is` and `key`. Models: the text quiz's two default arms (`anthropic:claude-haiku-5-5:none`,
`anthropic:claude-sonnet-5-5:low`). Each item is asked 5 times per model per text per arm: 20 answers per item per
arm. Scoring as the text quiz's `choice` kind (the first standalone letter). A run that fails is neither right nor
wrong and is re-asked once; still failing, it is dropped and counted.

H1: an item is **misread** in the as-is arm when it is right in at most 14 of its 20 answers (70 %) and wrong at
least once under each model. Count misread ambiguous items (M_a) and misread control items (M_c).

H2: per ambiguous item, its accuracy in `key` less its accuracy in `as-is` (20 answers each); a one-sided paired
sign-flip test over the 16 items (`research/lab/stats.py`, `paired_sign_flip_test`, block length 1,
alternative "greater", 10,000 draws, seed 0), with the mean gain and a 95 % bootstrap interval over items. The control
items' mean change in the same way, two-sided interval only. Two hypotheses, H1 primary: no correction; H2 is
reported as secondary.

Reported beside: each item's accuracy per arm and model; the wrong option chosen most, per item (whether it was the
exploration's `alt` reading); each arm's input size; the cost.

## Power

From the binomial (each answer taken as independent, which overstates power when a model answers one item the
same way every time; the "wrong under each model" condition guards against one model's quirk): an item read right
90 % of the time is flagged misread with probability 0.011, so 2 or more of 16 such items are flagged with
probability 0.014 (0.00001 at 95 %). Two items truly read right half the time are both flagged with probability
0.96; at 70 %, 0.34. So H1 can detect two or more labels misread about half the time or worse, and will miss labels
misread only occasionally (it bounds them: an unflagged item is read right more than about 70 % of the time).

For H2, simulated (`code/power_sim.py`, seed 20261212, 400 draws a scenario): with 4 of 16 items read at 0.5 and
lifted to 0.9 by the key (others 0.95), the mean gain is +0.10 and the test passes with probability 0.65; with 8
such items, +0.20 and 1.00; with 2 items read at 0.4, +0.06 and 0.17; with no item misread, 0.02 (the false
positive rate). H2 is powered only if four or more labels are misread; H1 decides the case of two or three.

Cost estimate: 32 items x 2 arms x 2 texts x 5 repeats x 2 models = 1,280 calls of about 15,000 input tokens each,
behind a cached prefix per arm, text and model; on the order of a few US dollars. It runs only under the owner's cap.

## Decision rule

- **H1 supported** when M_a >= 2 and M_c <= 1: the dose part carries labels that a model misreads; the misread ones
  (named) are the evidence for a key or a rename, and the brief's character budget is the cost to weigh.
- **H1 refuted** when M_a <= 1 and M_c <= 1: the labels are read as meant without a key; a key would spend brief
  characters (and push goals and the phase's method out on a peak day) for nothing measurable here. A negative
  result.
- **Undecided** when M_c >= 2 (the quiz misleads) or when more than 10 % of runs fail.
- **H2 supported** when the sign-flip p < 0.05 and the control items' mean change is above -0.03; **refuted** when
  p >= 0.05 with H1 supported and at least four ambiguous items misread (the power case); otherwise undecided.

What it does not show: a quiz of meanings is not a coaching decision. A supported H1 says a label is misread when
asked about directly; whether a coach acting on the brief misreads it in the course of planning needs a scenario
test, and whether the athlete's training changes needs a prospective one.
