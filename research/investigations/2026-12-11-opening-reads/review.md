# Review: 2026-12-11-opening-reads

Reviewer: the `research-reviewer` brief, run as a general-purpose agent on Opus (session
`research/sessions/2026-12-11-tools-and-memory.md`), 2026-12-12. No model-API spend, no model as a subject, and no
traen tool called. Reading order kept:

1. `research/README.md`.
2. The claim: this folder's `README.md` summary, read alone first, since the investigation holds no `finding.md`.
3. `prereg.md` and the ledger's line 15.
4. The code, every private output and the two call-report logs. The briefs, the census and the power simulation
   were re-run.
5. `log.md` last.

## Verdict

**unsupported** (refuted in part). The census's weak core holds. Four dose-part labels that bear on a decision
are defined nowhere the athlete's Claude can read:

- `mid`;
- `no review`;
- `1 of 28d planned`;
- a week's `intensity:`.

A fifth, `onset` (read as that night's sleep), is defined only in `session_context`'s result.

The claim as written does not hold, for three reasons:

- **The 35 counts verbatim strings, not meanings.**
- **"None is defined anywhere the coach reads" fails** for 6 of the 16 labels inside the census's own scope (the
  brief, the definitions, the contract). Four of those six are among the README's examples, and two of its example
  descriptions ("no stated direction" for calibration, "no reference named" for typical and normal) are
  contradicted by the printed line itself. It fails for 4 more labels in reads the coach makes.
- **The 16 is one judge's call.** A second reader upholds 5 of them.

The frozen quiz could not have decided as built:

- one keyed answer contradicts the brief it quizzes;
- the keyed option is the longest in 31 of 32 items, so a responder that never reads the brief scores 31 of 32 and
  returns "H1 refuted";
- one control's label is absent from one of its two texts;
- the prompt is not frozen, and the framing it would reuse asks for "not stated";
- its power holds only if the answers are independent.

## Scores

| Dimension | Score | Reason |
|---|---|---|
| Scientific validity | 1 | The counts reproduce. But the measure is verbatim strings presented as meanings. The "none defined" clause and two of the README's example descriptions are contradicted by traen's own text. The frozen quiz carries a key the brief contradicts and a length cue that decides it without reading. |
| Originality | 1 | Undefined, compressed labels in what an agent reads is a known concern: the athlete's model vendor's tool guidance, data dictionaries, abbreviation work. It is new here only in its object. The closest agent guidance and a current-Claude benchmark were missed. |
| Strength of evidence | 1 | An in-sample census of one fixture day's text, judged by one reader. The premise that a model misreads the labels is untested, and nothing is held out. |
| Practical significance | 2 | The credible misreadings sit in the text every session write answers with, so fixing them could change how a coach reads compliance and intensity. As shown, it refines labels, not a core assumption. |
| Robustness and generalisability | 1 | The headline count and the "none defined" clause change under reasonable perturbations: the matching rule, the scope, a second rater. Only the weak form holds. |
| Feasibility of further investigation | 3 | A test of a few US dollars exists once the quiz is amended (below). It needs the owner's cap. |

## Reproduction

**Briefs.** `code/render_brief.py` re-ran at `HEAD` (`e442110`) in a detached worktree on the reviewer's own test
database. The two quiz texts (`largest`, `labelled_largest`) came out identical to the researcher's, apart from the
build stamp. The other three cases differ only in random write and check-in ids. The worktree has been removed.

**Census.** `code/term_audit.py`, re-run on the researcher's corpus, prints:

- 49 labels, of which 7 have a verbatim hit and 7 are explained in the brief;
- 35 stated nowhere;
- 16 judged ambiguous, of which **13** have no verbatim hit (see "The census's measure").

That re-run rewrote the private `term_audit.json`. Its inputs were unchanged since the original was written (the
corpus files at 00:04:28Z, the script at 00:00:34Z), so the content is the same. A bytecode cache that the reviewer's
import created in `code/` was removed.

**Power.** `code/power_sim.py` reproduces the prereg's figures for H2: 0.65, 1.00, 0.17 and 0.02.

**Call counts.** The two job logs (the weeks to 12-01 and 12-07) give, for `put_sessions`:

- 3 of 18 visits missing `plan_brief`;
- 7 of 18 missing the contract;
- 10 of 18 missing the overview.

**Side observation.** On the fixtures' peak-day briefs the rules part fills 52.2 to 57.0 %. The label-heavy brief has
no goals part and no phase part.

**Published tools.** `ALL_TOOLS` holds 32. The D204 text quiz's layers are the definitions, the skill and the contract;
no tool result is quizzed (`scripts/eval/tool_text_quiz.py`). The WORKLOG records it at 69/69.

## The attacks, one by one

### Time and leakage

There are no held-out data in the usual sense.

- **Freeze.** The quiz items (`quiz/questions.json`, private) were written at 00:02:19Z. The prereg was frozen at
  00:03:32Z (ledger line 15), and the items' sha256 matches it. One ledger line, no confirmatory run: consistent
  with "frozen, unrun".
- **Order of judgement and count.** `term_audit.py` was last saved at 00:00:34Z, before the items. Its 16 ambiguous
  labels are exactly items a01 to a16. The corpus folder already existed from 23:58Z, so the file times cannot show
  that the labels were "judged label by label before any count was taken".
- **Edits after the freeze.** `render_brief.py`, `power_sim.py` and `corpus.py` were edited after the freeze
  (00:04:19 to 00:04:27Z), and the corpus and `term_audit.json` were regenerated at 00:04:28Z. Every output
  reproduces, so no result changed. Still, only the prereg is hashed, so the ledger cannot show what the scripts the
  prereg names were at the freeze.

### The plan

The confirmatory analysis is unrun. What is frozen leaves its main instrument open: `code/label_quiz.py` is to be
written later. Three forking paths remain:

- the prompt;
- the framing (below);
- how answers outside A to D score.

How the 16 controls were drawn from the 33 unambiguous labels is not stated. Easy controls make "undecided" less
likely.

### The census's measure

**"35 have their meaning stated nowhere" counts strings, not meanings.** `term_audit.py` counts a label as stated
when its printed string occurs verbatim anywhere in the corpus (`text.count(lab.term)`, `any(hits.values())`). That
fails in both directions:

- A label that carries the fixture's numbers can never occur verbatim, whatever the text says: `pace 0.79 vs 0.81`,
  `1 of 28d planned`, `recorded hr 6; planned pace 6`.
- `low` is hit by "below" and "follow".

`log.md` reads the 7 verbatim hits by hand and finds only `talk` used in the brief's sense. Applied to the count, that
reading makes it **41**. This review adds `unload`, the contract's week role, and `long`, its run workout type, both
in the brief's sense, which makes it **39**. Either way the README's 35 is not a count of meanings.

**"None is defined anywhere the coach reads" is false as stated.** The script itself prints 13 of the 16, not 16.
The log treats `onset` and `intensity:` as homonyms of contract terms, which is fair. The reviewer's re-census
(`review/recensus.py`) names evidence for each label, and every evidence string is checked present in the rendered
brief, the corpus, or the code that prints another read.

Six labels are settled inside the census's own scope:

- **`calibration`.** The line reads "recorded run load median 1.10 of planned". The direction the README's lead
  example says is unstated is printed in words.
- **`typical`, `normal`.** The line prints the reference first ("vs 59 (28) typical"), under the legend "7d mean (n)
  vs 28d before (n, ill out)". `wellness`'s definition says "against the athlete's baselines". "No reference named"
  does not hold.
- **`recorded hr 6; planned pace 6`.** "n 6" on the same line rules out the "different runs" reading.
- **`d7`.** The contract's session example carries `difficulty: 7 # 1-10`. The decision the audit says `d7` moves
  ("whether the strength day counts as hard for spacing") is answered by the same week's line `hard: none`.
- **`absorbed_28d`.** The table's column names state its content. The connotation of "absorbed" remains a separate
  point.

Four more are stated in reads the coach makes:

- **`stale very_stale`, `current aging`.** `athlete_overview`'s default thresholds section prints "staleness bands,
  days since the evidence (fresh / aging / stale, beyond = very stale)" and each anchor's use
  (`traen/analytics/overview/sections_context.py`). The `thresholds` definition names the status words.
- **`onset`.** `session_context` states "the night's habitual onset from the sleep windows of the 28 nights before".
- **`pace 0.79 vs 0.81`.** `week_review`'s definitions call it the "speed ratio (pace)".

Defined nowhere the coach reads: `low`, `mid`, `no review`, `1 of 28d planned`, `intensity:`. `commitment_min` is
named in `training_forecast`'s definition but never defined.

### The 16 and a second reader

The "ambiguous" judgement is the researcher's alone, and the README reports no second rater. As a second reader,
with a reason recorded for each label in `review/recensus.py`, I uphold **5**:

- **`mid`.** It holds threshold Z4 as well as tempo Z3 (`traen/intensity_domains.py`). Read as zone 3 alone, it
  miscounts threshold minutes.
- **`no review`.** Beside a table of missed sessions, it reads as "no deviation" as easily as "no review written".
- **`1 of 28d planned`.**
- **a week's `intensity:`.** The week is half past, so planned and done minutes are both natural readings.
- **`onset`, for another reason.** The natural misreading is "fell asleep at 21:25 that night"; the line actually
  prints the habitual onset. Neither the audit nor the quiz names that reading. Illness onset is not a natural
  reading beside a clock time.

I judge 9 weak and 2 not ambiguous (`calibration`, `d7`).

Agreement over all 49 labels is 0.78, against 0.64 by chance: Cohen's κ 0.38. The second reader is the same model
family (E-A134), so this measures how soft the 16 is, not which count is right.

### The call-record premise

The counts are right, but the pooled count mixes two weeks run under different skill versions. The WORKLOG ("Tool-text clarity") records that
until 12-01 the owner's Claude ran the old 3.0.0 skill. This repository's history starts on 12-03, so what that skill
asked for cannot be read here. Under the current skill (the week to 12-07), each read was missing before only 1 of 6
`put_sessions` visits:

| Read | Week to 12-01 (old skill), missing | Week to 12-07 (current skill), missing |
|---|---|---|
| contract | 6 of 12 | 1 of 6 |
| overview | 9 of 12 | 1 of 6 |

Two statements rest mainly on the older week:

- the log's "read in roughly half or fewer of the writing visits";
- the prereg's reason to leave the contract out of the quiz ("read in only about half of the writing visits").

Six visits is a small sample, but it points the other way. Leaving the contract out also removes the only place
`difficulty` is shown.

### Baselines

The census compares with nothing. Inside traen, the reads beside the brief carry definitions:

- `week_review`'s `definitions` block (`traen/app/tools/reads.py`, `hr_at_pace.DEFINITION`);
- the efficiency and load views' blocks;
- `query_training_data`'s `data_dictionary`.

The brief's dose part is the outlier in traen's own practice. That comparison was available and would have made the
point more strongly than a raw count. For the quiz, chance (0.25) is the wrong naive baseline: a responder that never
reads the brief scores 31 of 32 (below).

### Could the frozen design decide?

**A keyed answer the brief contradicts (a16, `d7`).** The key says the d7 strength session counts as hard. The code
and the brief say otherwise:

- traen's spacing never counts a strength session as hard. `_HARD_BY_SPORT["strength"]` is empty in
  `traen/plan/validation.py`, and `StrengthGeneralInfo` has no effective intensity.
- Difficulty 7 or more makes a session *key*, not hard (`traen/schemas/plan_vocabulary.py`,
  `key_session_reasons`).
- The week the item quotes prints `hard: none` beside `strength lower 45 d7` (both `review/` scripts check this).

`term_audit.py`'s gold carries the same error ("7 or more is hard: plan_vocabulary"). A model that reads the brief
correctly is scored as misreading, which pushes toward H1. `review/h1_sim.py` gives the false-support rate with
every other item read right:

| Other items read right at | Answers | False support, key as frozen | False support, d7 answered as the brief prints |
|---|---|---|---|
| 0.95 | independent | 0.000 | 0.005 |
| 0.95 | within-model correlation 0.5 | 0.014 | 0.155 |
| 0.90 | independent | 0.013 | 0.151 |
| 0.90 | within-model correlation 0.5 | 0.130 | 0.408 |

**The key is the longest option in 31 of 32 items.** It is the longest in 16 of 16 ambiguous items and 15 of 16
controls, on average 2.11 and 2.39 times the distractors' length. A responder that never reads the brief and picks
the longest option scores 16/16 and 15/16. The frozen rule turns that into "H1 refuted: the labels are read as meant
without a key", so a refutation from this set would be unearned too. The literature on this:

- Lengthening the right option raised MMLU accuracy in each model reported, most for small ones (Zhao et al. 2025,
  arXiv 2502.12459: GPT-4o 85.2 to 89.7, a 1.5B model 60.3 to 89.0). The quiz's cheaper arm is a small model.
- Choices-only answering beats chance (Balepur et al., ACL 2024).
- Item-writing guidance asks for options of equal length (Haladyna, Downing and Rodriguez 2002, guideline 24).

A word-overlap responder, with ties broken at random, expects about 18 of 32 (chance is 8). The distractors also
leave out the natural misreadings (`onset` as that night's sleep, `mid`'s threshold minutes), so even a model that
does read the brief faces weak alternatives.

**A control label absent from one text.** c16's label (`next A`) is not printed in `labelled_largest`, so half of
its answers come from a text that does not show it.

**A framing that asks for "not stated".** `label_quiz.py` "reuses the layers" of the text quiz, and every layer opens
with `FRAMING`: "Answer from this text alone; when the text does not say, answer 'not stated'". That answer has no
letter, so it scores as wrong. By the census's own reading, 11 of the 16 controls are stated nowhere either (4 are
explained in the brief and `talk` in a definition). A model that obeys the framing therefore answers "not stated"
across both groups, and the run drifts to "undecided". If it obeys only on unfamiliar words, the run drifts to
"supported". Either way the outcome follows instruction-following, not misreading.

**Power only for independent answers.** The prereg names this caveat; `review/h1_sim.py` sizes it. Each model's
answers to an item share a propensity (Beta-binomial), and both texts share it, since their dose parts differ only
in the goal line. The probability that H1 is supported:

| Truly misread items | Independent answers | Within-model correlation 0.5 | Within-model correlation 0.9 |
|---|---|---|---|
| 2 read right half the time | 0.957 | 0.448 | 0.129 |
| 4 read right half the time | 1.000 | 0.848 | 0.407 |

A model asked the same item again often gives the same answer, and the design cannot tell which correlation holds,
so "good power" is unearned. Under strong repetition, the "wrong once under each model" clause turns the item rule
into "both models misread".

**H2 is close to tautological.** The key states each label's meaning in the same words as the keyed option. A gain
then measures whether a model reads an answer placed in its context. The controls' change is the informative half.

### Alternative explanations

The census's mechanism holds. The `DOSE_MARK_CHARS` comment records each new fact paid for by shorter labels and
keys. The definitions live in `traen/coach/dose.py`'s docstring, which is never published.

The inventory is one fixture day's. A real day prints words the census never saw:

- band words such as `low_outside` and `high_mild`;
- `provisional`, `insufficient_data` and `stale_admitted`;
- "by RPE or open default" and `unresolved`.

The dose part's true count of undefined labels is therefore larger, and differs from the fixture's.

### Uncertainty

A census has no sampling error, but its classification has judge error: one reader, κ 0.38 with a second. The
README gives neither an interval nor a second rater. The quiz's uncertainty is covered above.

### Robustness

| Perturbation | What changes |
|---|---|
| Counting rule | The 35 moves to 39 or 41 |
| Scope of "the coach reads" | "None defined" fails for 6 of 16 inside the census's scope, 10 of 16 with the reads the coach makes |
| Second reader | The 16 falls to 5 |

The weak form survives every perturbation tried: several decision-bearing labels are defined nowhere the coach can
read.

### Scope

The data are synthetic fixtures, and the claim is about traen's text, correctly not about athletes. The literature
summary overreaches in three places:

- **BIRD.** The gains (ChatGPT +13.2 dev / +12.5 test, Claude-2 +14.4, GPT-4 +15.5 / +20.0) came from external
  knowledge evidence: formulas, domain knowledge, synonyms and value illustrations. That is more than "stating what
  columns and values mean".
- **NameGuess.** GPT-4's exact match was 69.3 % without table content and 73.4 % with it, against 43.4 % for humans.
  Exact match counts synonyms as wrong: Columbo finds the same method at 63 to 82 % with synonyms across five
  datasets. So "misread about a quarter with nothing defining them" mixes the two conditions and overstates
  misreading.
- **"None of it tests a current Claude."** A 2026 paired benchmark gave Claude Opus 4.7, Claude Sonnet 4.6 and GPT-5.4
  a 4 KB semantic-layer document: +17 to +23 points on 100 analytics questions (Rumiantsau and Fokeev).

### Novelty

**Queries** (WebSearch and WebFetch, 2026-12-12):

1. BIRD external knowledge evidence, GPT-4 execution accuracy (to verify the log).
2. NameGuess GPT-4 exact match and human performance (to verify the log).
3. Anthropic "Writing effective tools for agents", cryptic identifiers.
4. Choices-only multiple-choice answering ("Artifacts or Abduction").
5. LLM multiple-choice length bias, longest option.
6. LLM agent tool output field names and abbreviations, misinterpretation.
7. LLM clinical abbreviation disambiguation.
8. Knowledge graphs and LLM accuracy on enterprise SQL.
9. LLM interpretation of wearable fitness metrics, personal health LLM.
10. LLM column header semantics and abbreviated headers.
11. Haladyna 2002 item-writing guidelines.
12. Tool output format and LLM agent performance.
13. LLMLingua prompt compression.
14. Semantic layer and data dictionary effects on LLM accuracy.

**Closest prior work:**

- **Anthropic, *Writing effective tools for AI agents* (engineering blog, 2025-09-11).** Return natural-language
  names, not cryptic identifiers; doing so "significantly improves Claude's precision in retrieval tasks by reducing
  hallucinations". It gives no effect size. This is the premise, from the athlete's model vendor, and the
  investigation does not cite it.
- **BIRD** (Li et al., NeurIPS 2023), **NameGuess** (Zhang et al., EMNLP 2023) and **Columbo** (Cai, Sheen and Doan,
  arXiv 2508.09403) on stating meanings and expanding abbreviations.
- **Sequeda, Allemang and Jacob** (arXiv 2311.07509): GPT-4 rose from 16 % to 54 % over a knowledge-graph
  representation.
- **Rumiantsau and Fokeev** (arXiv 2604.25149): the current-Claude semantic-layer benchmark above.
- **Kate et al.** (arXiv 2510.15955): JSON tool outputs stay hard for frontier models.
- **Liu, Melton and Zhang** (AMIA Summits 2024): clinical acronym sense disambiguation.
- **Counterweight: LLMLingua** (Jiang et al., arXiv 2310.05736). Up to 20x compression cost about 1.5 points on
  GSM8K, but 8.5 to 13 points on BBH at 5 to 7x. Terse text reads well for some tasks, not others.
- **PH-LLM** (Khasentino … McLean, *Nature Medicine* 2025) coaches from wearable aggregates but tests no label
  definitions.

The idea is known engineering applied to a new object. The twist specific to traen is real but small: a character
budget that trims keys, and a clarity quiz that never reads results.

### Data rules

- **No slips found.** `README.md`, `log.md`, `prereg.md` and `code/` carry no athlete value, no date tied to one and
  no athlete text. The values quoted (for example `+3 bpm`, `0.79`) are the test fixtures', invented under D189. The
  call record appears as counts. The ledger line is a hash.
- **The held-out set stays private.** This review prints item ids and properties of the set: lengths, presence, and
  the direction of one keyed answer, which `term_audit.py` already publishes. It prints none of the set's wording. The
  reviewer, a Claude model, has read the items; no subject model has.

## My own tests

Each script prints counts and label names only. Their outputs are in the private folder's `review/`.

**`review/recensus.py`** (`.venv/bin/python …/review/recensus.py`).

- It finds all 25 evidence strings present.
- Where each label's meaning is first stated or settled: the brief 4, every conversation 2, an opening read 2,
  another read 2, named only 1, nowhere 5.
- 6 are settled inside the census's own scope.
- Second reader: credible 5, weak 9, not ambiguous 2; κ 0.38.
- The census count is 35 by its script, 41 by the log's reading of the hits, 39 by this review's.

**`review/quiz_design.py`** (`.venv/bin/python …/review/quiz_design.py`).

- The held-out sha256 matches the prereg.
- The keyed option is strictly longest in 16 of 16 ambiguous items and 15 of 16 controls.
- The "longest" responder scores 16/16 and 15/16, and the frozen rule returns "refuted".
- The "overlap" responder expects 8.8/16 and 9.2/16.
- c16's label is absent from `labelled_largest`.
- a16's key says "hard" while the week prints `hard: none`.

**`review/h1_sim.py`** (`uv run --project research python …/review/h1_sim.py`, seed 20261212, 20,000 draws a
cell).

- It reproduces the prereg's rates under independent answers: an item read right at 0.90 is flagged 0.011, and two
  items at 0.50 give 0.96 and at 0.70 give 0.34.
- It gives the d7 and correlation figures quoted above.

## What would change the verdict

**The census.** It would reach `survives-with-reservations` if restated as "labels whose meaning no coach-visible
text states". That means counting meanings rather than strings, with the opening reads in scope, a second rater, and
the contradicted examples dropped. The weak form already stands.

**The frozen design.** It could decide after an amendment (`prereg-amendment-1.md`) that:

- re-keys or drops a16;
- equalises option lengths;
- adds each label's natural misreading as a distractor;
- replaces c16;
- freezes the prompt, the framing and how "not stated" scores;
- states how the controls were drawn;
- powers the design for repeated answers, with more models or with ρ estimated on the controls first.

Then the owner's cap. If, in such a run, both models misread two or more of `mid`, `no review`, `1 of 28d planned`,
`intensity:` and `onset` while the controls stay clean, the premise is earned.

Traen tools called by the reviewer: none.
