# Log: 2026-12-11-opening-reads

Append-only, newest last: what was tried, what it showed, what was dropped and why. Exploratory results are
labelled exploratory. Numbers that are an athlete's own values stay in the private folder (research/README.md,
"Data"); this log says where they are.

## 2026-12-11 — orientation (exploratory)

Read: research/README.md, the session file, findings.md, agenda.md, the coach-cognition lens; the brief module's
docstring and the history in the comment on `DOSE_MARK_CHARS`; `traen/coach/dose.py`'s docstring; the athlete-notes
skill; `traen/app/tools/overview.py`; `traen/app/mcp/budget.py`; WORKLOG D204, D206, D259, D260;
`scripts/eval/tool_text_quiz.py`'s docstring. The two weekly call reports (/tmp/census/run-1201.log,
run-1207.log): counts only.

What the call reports say (counts, public): week to 12-01, 289 calls in 38 visits, writing visits put_sessions 12,
put_plan_items 10; week to 12-07, 215 calls in 17 visits, writing visits 6 and 7. The read the skill asks for that is
most often missing before a write is `athlete_overview` (put_sessions 9/12 then 1/6; put_plan_items 8/10 then 4/7)
and `plan_audit` before put_sessions (10/12, 4/6; asked only before a dose-moving write, so an upper bound).
`plan_brief` is the read most often present (missing before put_sessions 3/12 then 0/6; before put_plan_items 4/10
then 1/7). `read_authoring_contract` missing before put_sessions 6/12 then 1/6, before put_plan_items 5/10 then
2/7. So of what the coach reads, the brief is the one text a write nearly always follows; the contract and the
overview are read in roughly half or fewer of the writing visits.

## Candidate questions (generated before choosing)

1. **Undefined shorthand in the dose part.** The comment on `DOSE_MARK_CHARS` records each new fact paid for by
   trims "each fact kept": terser labels (`60d`, `ill out`, `RPE/feel` without "session", the second week "without
   the definitions its first says", the feel scale's ends "by a comma"). Does the dose part, which the brief puts
   first and every session write answers with, carry labels whose meaning is stated nowhere the coach reads (the
   brief itself, the 32 definitions, the skills, the contract), and are some of them open to a reading that changes a
   decision? The existing text quiz (D204) asks only about the published text, never a tool's result, so its 69/69
   does not cover this. Checkable now on traen's own rendering of the fixtures; a model test can be frozen.
2. **Share and position (priming).** On the fixtures' peak day the never-cut "rules in force" part fills about half
   the brief while goals' detail and the phase's method are cut first. Consequential by the owner's own priming
   rule, but the fixture was shaped on the store before D259/D260 shrank rules and retired gates, and the lab may not
   read the live store (plan_brief is barred), so the premise cannot be checked where it matters. Set aside.
3. **Is the skipped `athlete_overview` redundant?** Skipped before most writes; if the brief's dose part holds what
   a write needs from it, the skip costs nothing and the skill's instruction costs tokens. Needs the overview
   rendered from fixtures with activities, and a judgement of "needed". Plausible second step; set aside for time.
4. **Repeated `plan_items` and `put_plan_items` in a visit** (up to 10 and 6): the brief's index cut to counts on a
   busy day would send the coach paging. The record holds no arguments, so cause cannot be seen. Set aside.
5. **Numbers shown without their noise** (e.g. `easy runs HR at pace +3 bpm, 21d (6) vs 56d before (6)`): the
   measurement researcher's question this session. Not mine.
6. **The write's answer against the rules in force**: put_sessions answers numbers; whether a write breaks a rule
   is left to the model to cross-read against rule text read earlier. Needs a model as subject to test. Set aside.

Chosen: 1. Consequence: the dose part is what the skill says to plan from ("Plan from the brief's training dose")
and what each session write answers; a misread label there misreads the plan's basis. Data can answer the premise
(traen's own renderer on fixtures, the published text). Falsifiable: the labels may be defined somewhere the coach
reads, or every undefined one may admit only one sensible reading. Not settled: D204's quiz never reads results.
Hardest assumption: that an undefined label is open to a decision-changing misreading at all; a strong model reads
`planned_min` correctly without a key. So the audit classifies each label by whether a second reading exists that
moves a decision, before any claim.

## 2026-12-12 — the brief as rendered (exploratory, synthetic)

`code/render_brief.py` renders the brief from `tests/traen/plan_items/test_brief.py`'s fixtures through traen's own
code (run in a detached worktree under /tmp, since the test conftest takes only items under tests/traen; nothing
merged), five cases, text and part sizes to the private folder (`briefs/`). Sizes, made-up text:

- plain peak day: 21,965 characters, no cut; the dose part 3,077 at character 105; rules in force and episodes
  12,515 (57 %); goals 18, the phase 164.
- at its largest (the fixtures' biggest dose): 22,937, every cut made (goals one line each, the phase without its
  method, the index to counts); the dose part 5,173 at character 287 (22.6 %), first after the head; rules and
  episodes 12,516 (54.6 %).
- label-heavy at its largest: 23,945 of 24,000; **no goals part and no phase part at all**; the head's goal and phase
  lines in the dose part are what remain of them; rules and episodes 12,504 (52.2 %).

So on the fixtures' busy day the never-cut rules fill about half the brief and the goals' detail is what goes.
The fixture's rule count is the pre-D259 store's shape (38 rules), and the live store cannot be read by the lab, so
this stays an observation about the fixture (candidate 2, set aside).

## The label audit (exploratory; judgement recorded label by label before counting)

`code/corpus.py` writes the coach-visible text (32 definitions with schemas, 29,994 characters; the two skills'
bodies and listings, 6,574; the Project block, 425; the contract, 29,552). `code/term_audit.py` lists 49 labels of
the dose part with what traen's code means by each (the module named), a second reading the words allow, the
decision that reading would move, and whether the brief itself says the meaning. Result:

- 49 labels; 7 occur verbatim anywhere in the coach-visible text, and of those only `talk` (declare_threshold's
  protocols) in the sense the brief uses; `low` occurs once ("low energy availability"), `intensity:` and `onset`
  only in the contract in another sense (a session's intensity target; an episode's onset), `long`, `unload` and
  `missed` as ordinary words. The brief states the meaning of 7 itself (the feel scale, the 7d/28d/3d legend, the
  time-in-zone basis note, the sports table's basis).
- 35 labels have their meaning stated nowhere the coach reads.
- 16 judged ambiguous (a natural second reading that moves a decision): absorbed_28d, commitment_min, low, mid,
  `stale very_stale`, `current aging`, calibration's direction, its basis counts, `no review`, typical, normal, onset,
  `pace 0.79`, `1 of 28d planned`, a week's `intensity:`, `d7`. None has its meaning stated in the coach-visible
  text; two (`onset`, `intensity:`) are homonyms of contract terms. All but the three in calibration and the easy
  runs' HR at pace also print in put_sessions' answer (the dose module's docstring: the brief and the answer print
  each number from one place).
- The thresholds definition names the anchor statuses (current, provisional, stale, unsupported) but not the
  staleness bands (fresh, aging, stale, very_stale) that the anchors line prints beside them.

Why this has not been caught: the D204 text quiz asks only about the published text (definitions, skill,
contract); a tool's result is never quizzed, so its 69/69 says nothing about these labels. The `DOSE_MARK_CHARS`
comment shows the mechanism: each new fact was paid for by trims "each fact kept", among them shorter labels and
keys ("the brief's second week without the definitions its first says", the feel scale's ends "by a comma").

The hardest assumption stands untested: that a model misreads these labels at all. Strong models infer much from
context, so the judgement above is a hypothesis about the model, not an observation of one.

## Literature (read through a fetching tool's summary; not line by line)

- BIRD (Li et al., NeurIPS 2023, arXiv 2305.03111), Table 2: execution accuracy without / with external-knowledge
  evidence about the database's values and columns, GPT-4 30.9 / 46.4 (dev), 34.9 / 54.9 (test); ChatGPT 24.1 / 37.2.
  Established: stating what columns and values mean raises a model's accuracy on questions over unfamiliar data, by
  13-20 points there. Closest prior work for "a key helps".
- Synthetic SQL column descriptions (arXiv 2408.04691, BIRD dev): descriptions raised every one of six models
  (GPT-4o 0.301 to 0.368); in an ablation with uninformative column names, gold descriptions added over 20 points.
- NameGuess (Zhang et al., EMNLP 2023): expanding abbreviated column names, GPT-4 73.4 % exact match with table
  content, 69.3 % without; 54.7 % on the hardest; humans 43.4 %. Established: even the best model misreads about a
  quarter of abbreviated headers when nothing defines them, and context helps only a few points.
- Not read, noted: clinical abbreviation disambiguation by LLMs (e.g. PLACID, arXiv 2603.23678; MeDAL evaluations),
  and the patient-safety practice of "do not use" abbreviation lists: medicine's answer to the same problem.
- Within traen: E-A44 and E-A106 (what comes first draws attention) make the dose part's labels the ones read first;
  query_training_data already ships a data_dictionary table for its columns (D206's paired quiz: criteria met 86 %
  with the tool against 51 % without, which bundles the tool with its dictionary).

None of these tests a training brief, labels of this kind (status words, ratios with an unstated direction) or a
current Claude model; the size of the effect here is unknown.

## Power and the frozen plan

`code/power_sim.py` (seed 20261212): the per-item rule (misread at <= 14 of 20) flags two items truly read at 50 %
with probability 0.96 and gives a false flag of 2 of 16 items read at 90 % with probability 0.014. The pooled
sign-flip for the key arm passes with probability 0.65 when 4 items are misread at 50 %, 0.17 when 2 at 40 %. So
H1 is the primary and H2 is powered only if four or more labels are misread.

The quiz items (32, gold from code) are held out in the private folder (`quiz/questions.json`, its sha256 in
prereg.md). prereg.md frozen (`python -m research.lab register`), designed and not run: it calls a model as a
subject, which waits for the owner's cap.

No confirmatory analysis was run. The label audit is a census of traen's own text, not an inference.
