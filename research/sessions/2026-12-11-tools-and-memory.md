# Session 2026-12-11: the plugin's tools and the memory system

A directed session. The owner asked for ideas to improve traen's two main directions, the plugin's tools and the
"memory system" (how the athlete's history, plan, interactions and notes persist for the athlete's own Claude), and
no implementation; on his word ("yes, do that", 2026-12-11) the ideas come through the lab: researchers on different
lenses, each result reviewed adversarially. The principal is the project thread's session (claude.ai/code).

## Mode, question, budget, data

- **Mode:** directed.
- **Question, restated so it can come out either way:** which change to the plugin's tools (what they return, in
  which form, order and grain) or to its memory system (what persists about the athlete across conversations, and
  how it is kept, aged, corrected and handed to the next conversation) would most improve the coaching decisions
  the athlete's Claude makes, and does the evidence available show that the problem it addresses is real and large
  enough to matter? Or is the present design already as good as that evidence can show?
- **What counts as progress:** an idea whose premise is shown on evidence (measured on traen's own code run on
  synthetic data, on the owner's data, on the call record, or established in the literature with effect sizes),
  with a frozen test that could decide whether the change helps; or a negative: a plausible improvement whose
  premise fails, which saves building it; or a new testable question. An idea that rests on plausibility alone is
  not progress, however well argued.
- **Budget:** the README's defaults: three researchers, one round (a continuation of at most two only if the
  evidence asks for it), one review per candidate finding or relied-on negative result; about two hours of work
  per researcher and at most two confirmatory analyses each. No model-API spend and no model as an experimental
  subject (no API call, and no subagent asked to decide as the coach): the owner has set no cap.
- **Data:** checked by the principal before the briefs went out:
  - the owner's data through `query_training_data` (12-12 Copenhagen: 3,314 activities, 4,026 days, 3,807 wellness
    rows, 3,998 fitness rows, 309 planned sessions with status done, missed or planned, 38 threshold rows);
  - the call record's counts, public: the weekly confusion reports of `tool-text.yml` (GitHub Actions job logs
    142902345347, the 7 days to 2026-12-01: 289 calls in 38 visits; 146456655125, the 7 days to 2026-12-07: 215
    calls in 17 visits), which print counts only;
  - synthetic: traen's own code on its test fixtures, on a local PostgreSQL 16, one test database per agent
    (`traen_test_lab_cc`, `traen_test_lab_tr`, `traen_test_lab_ms`; `traen_test_lab_r1` to `r3` for reviewers),
    checked by running a brief test on one of them;
  - no public dataset is needed by these questions; the README's GoldenCheetah example stays available.
- **A deviation, as in the pilot:** the `researcher` and `research-reviewer` types did not load in this session
  (they were not among its agent types), so they run as `general-purpose` subagents on Opus whose prompt opens
  with the definition's body verbatim, at the definition's effort. Their frontmatter's refusals of the write tools
  do not apply by themselves, so each brief ends with the principal's note naming the refused tools again and
  asking for a list of the traen tools called.
- **The lab's own calls are on the record:** the `query_training_data` calls of this session (and the pilot's, on
  12-11) are rows in `tool_calls` and will count in the report for the week to 2026-12-14.
- **What the lab does not read here:** the plan store's text and the athlete's words (`plan_brief`, `plan_items`,
  `plan_week`, `plan_session`, `plan_history`, `list_interactions`, `week_review`). A `plan_brief` call would also
  move the "previous brief" mark that the athlete's own Claude reads in its next brief.

## Lenses

Chosen to be far apart in method and evidence, favouring lenses the lab has not used (coach-cognition and transfer
never; measurement once, on another topic):

| Investigation | Lens | Topic | Starts from |
|---|---|---|---|
| `2026-12-11-opening-reads` | coach-cognition | representation | what the tools return, as the model reads it; the call record |
| `2026-12-11-memory-handoff` | transfer | memory | the plan store and brief over months, against fields that keep one person's record for fresh practitioners |
| `2026-12-11-shown-numbers-noise` | measurement | noise | the numbers the reads show, against their noise on the owner's data |

## Briefs

Each brief below followed the researcher definition's body and ended with the principal's note (below).

### coach-cognition

```
You are the coach-cognition researcher of research session research/sessions/2026-12-11-tools-and-memory.md.
Your investigation folder: research/investigations/2026-12-11-opening-reads/ (created for you).
Question: within the session's directed question (the session file, "Mode, question, budget, data"), the tools as
the coach reads them. Which property of what the plugin's tools return to the athlete's Claude (the opening reads,
a write's answer, the definitions and skill text in every conversation) most plausibly misleads or under-informs a
coaching decision, and does its premise hold in what the tools actually return (rendered from the test fixtures),
in the call record's counts, or in the literature? It may come out either way. A model-as-subject test of a change
may be designed and frozen, not run.
Seed (other researchers start elsewhere):
- The call record's counts: the two weekly reports so far, GitHub Actions job logs 142902345347 (7 days to
  2026-12-01: 289 calls in 38 visits) and 146456655125 (7 days to 2026-12-07: 215 calls in 17 visits), from
  `gh api repos/Juggler/traen/actions/jobs/<id>/logs` (copies: /tmp/census/run-1201.log, /tmp/census/run-1207.log);
  what a visit, a skipped read and a repeat mean: scripts/perf/tool_call_census.py. Counts only, no arguments or
  results.
- What the coach reads first and what a write answers: plan_brief (traen/app/tools/plan_store.py;
  traen/coach/items/brief.py, whose docstring lists its ten parts, what is never cut and the cut order; the comment
  on DOSE_MARK_CHARS, the history of what each new fact cost), athlete_overview (traen/app/tools/overview.py,
  traen/analytics/overview/), list_interactions (traen/app/tools/interactions.py), put_sessions' answer
  (traen/coach/dose.py's docstring). The fixtures in tests/traen/plan_items/test_brief.py build a peak day and a
  label-heavy day.
- The text in every conversation: `python -m traen.app.mcp.budget` (32 definitions, 29,304 characters),
  plugins/traen/skills/athlete-notes/SKILL.md and assets/project-instructions.md, docs/mcp/authoring-contract.md
  (29,637 characters, served by read_authoring_contract).
- The owner's three ways of judging a plugin change and his rule on priming (AGENTS.md, "The MCP surface"); the
  agent-design evidence the design rests on (E-A44, E-A61, E-A100 to E-A107, E-A124 to E-A127: WORKLOG's decision
  rows, older ones in `git show 6627d08a6:wiki/agent-patterns.md`); the earlier evaluations of the tool text
  (WORKLOG "Next": tool-text clarity, D204; general data access, D206; scripts/eval/).
Data this session: <the data block below>; your test database is traen_test_lab_cc.
Other investigations this session (do not open them until your own prereg is frozen or you have stopped):
2026-12-11-memory-handoff, 2026-12-11-shown-numbers-noise.
Budget: about two hours of work; at most two confirmatory analyses; no model-API spend and no model as a subject
(no API call, and no subagent asked to decide as the coach): the owner has set no cap.
```

### transfer

```
You are the transfer researcher of research session research/sessions/2026-12-11-tools-and-memory.md.
Your investigation folder: research/investigations/2026-12-11-memory-handoff/ (created for you).
Question: within the session's directed question (the session file, "Mode, question, budget, data"), the memory
system over the months of an athlete's history. Which representation or lifecycle rule from a field that keeps a
longitudinal record of one person for a series of practitioners who each start fresh would hand the next
conversation more of what its decisions need than traen's plan store and brief do, and does a head-to-head test on
synthetic athlete histories replayed through traen's own store and brief code bear that out? It may come out
either way: traen's design may already hold what the borrowed method offers.
Seed (other researchers start elsewhere):
- The store: docs/mcp/authoring-contract.md, "Plan items" (ten kinds, statuses, sealing, silence, drift,
  measures); traen/schemas/plan_items.py; traen/coach/items/write.py and checks.py; traen/plan/items_read.py; the
  athlete-notes skill's items 3 to 7 (plugins/traen/skills/athlete-notes/SKILL.md).
- The handoff: traen/coach/items/brief.py (what it prints, never cuts and cuts first; a 24,000-character budget that
  the fixtures' peak day nearly fills, per the comment on DOSE_MARK_CHARS); the brief token and the athlete's input
  mark (traen/app/tools/plan_gate.py, traen/interactions/input_log.py).
- What the store's first weeks taught: WORKLOG D259 and D260 (the store audit: 14 of 34 imported rules were twins
  of gates, 22 of 27 lifted in one write, no gate passed since the import; E-A124 to E-A127, among them STALE,
  arXiv 2605.06527).
- A replay harness: the plan-item tests (tests/traen/plan_items/), whose fixtures write items through the store's
  own write and build briefs, on your own database.
- The abstract structure to start from: one person's record, kept over months by and for a series of
  practitioners who each start knowing nothing but the record. Find the borrowing field's best-established method
  yourself, with its evidence.
Data this session: <the data block below>; your test database is traen_test_lab_tr. You need no traen tool.
Other investigations this session (do not open them until your own prereg is frozen or you have stopped):
2026-12-11-opening-reads, 2026-12-11-shown-numbers-noise.
Budget: about two hours of work; at most two confirmatory analyses; no model-API spend and no model as a subject
(no API call, and no subagent asked to decide as the coach): the owner has set no cap.
```

### measurement

```
You are the measurement researcher of research session research/sessions/2026-12-11-tools-and-memory.md.
Your investigation folder: research/investigations/2026-12-11-shown-numbers-noise/ (created for you).
Question: within the session's directed question (the session file, "Mode, question, budget, data"), the numbers
the tools put in front of the coach. For the numbers the opening reads and the common reads show (the brief's
training dose and latest readings, training_load, wellness, the overview's weekly and daily rows), how large is
each one's usual movement from noise alone on this athlete's data, and how often does a movement of the size the
tools show exceed it? Which numbers then earn their place and position in what the coach reads first, and which
would mislead without a noise band? It may come out either way: the numbers may already stand above their noise,
or the tools may already carry the bands.
Seed (other researchers start elsewhere):
- research/agenda.md, thread 4, and findings.md: the pilot's unreviewed secondaries put the run HR-at-pace figure's
  noise near ±5 bpm and the run EF trend's band at 2.3 noise SDs; the decision-information negative bounds what
  the overnight readings add to a steady session's heart-rate cost. Do not redo those; start from the other numbers.
- What the reads show: traen/coach/dose.py (the state: done of planned over 28 days, time_in_zone_28d, anchors,
  calibration, latest; each week's figures and the differences vs_prev_week_min and vs_avg_28d_min),
  traen/analytics/latest_readings.py (HRV, resting HR and sleep against the athlete's own band, the 3-night means,
  RPE and feel), traen/analytics/load_calibration.py, traen/analytics/wellness_view.py; training_load and wellness
  (traen/app/tools/reads.py); the overview's weekly and daily sections (traen/analytics/overview/).
- The instruments' noise as traen's evidence states it: science/evidence.md E-S29, E-S98, E-S135, E-S144, E-S187.
- The owner's wellness, activities (load, rpe, feel), fitness and weekly_by_sport tables.
Data this session: <the data block below>; your test database, if you need one, is traen_test_lab_ms.
Other investigations this session (do not open them until your own prereg is frozen or you have stopped):
2026-12-11-opening-reads, 2026-12-11-memory-handoff.
Budget: about two hours of work; at most two confirmatory analyses; no model-API spend and no model as a subject.
```

### Data (in every brief)

```
- Athlete tier: the owner's own data, read only, through mcp__traen__query_training_data (load it with ToolSearch,
  "select:mcp__traen__query_training_data"): one SQLite SELECT over a snapshot of his data. Tables: days, activities,
  laps, swim_lengths, zones, wellness, fitness, planned_sessions, thresholds, peak_efforts, shoes, strength_sets,
  weekly_by_sport, data_dictionary (query it for each column's unit and meaning). At most 2,000 rows (max_rows) and
  about 40,000 characters an answer: select only the columns you need and page by date. Leave titles out. Checked on
  12-12 (Copenhagen): 3,314 activities, 4,026 days, 3,807 wellness rows, 3,998 fitness rows, 309 planned sessions
  (status done, missed or planned), 38 threshold rows. Read tools that return measured data only (training_load,
  wellness, training_forecast, athlete_overview, thresholds) may be called to see exactly what a tool prints. Save
  everything fetched under your private folder (python -m research.lab private <id>) and analyse it there. Never call
  plan_brief (a call moves the "previous brief" mark the athlete's own Claude reads next), plan_items, plan_week,
  plan_session, plan_history, list_interactions or week_review: they carry the plan store's text or the athlete's
  words, which the lab does not read.
- The call record's counts, public: the two weekly confusion reports (job logs above; local copies in /tmp/census/).
- Synthetic: a local PostgreSQL 16 runs traen's test databases. traen's own code runs on synthetic data through the
  test fixtures on your own database: TRAEN_TEST_DATABASE_URL=postgresql+psycopg://traen:traen@localhost:5432/<yours>
  (the suite resets it; never use another agent's). Checked: with that variable set, `.venv/bin/python -m pytest -q -s
  -p no:randomly tests/traen/plan_items/test_brief.py::test_the_dose_and_the_weeks_back_and_ahead_fit_their_mark_at_their_largest`
  passes and prints part of the peak-day brief. Commit generators and seeds, never generated data.
- Environment: .venv holds traen and pytest (.venv/bin/python -m research.lab ...); the research environment is
  `uv run --project research python <script>` (numpy, scipy, pandas, statsmodels, scikit-learn, matplotlib), with
  research/lab/stats.py. Write repository-relative paths only: the checkout sits under a home-folder path the lab's
  check refuses.
- Literature: WebSearch, WebFetch and the PubMed tools (mcp__PubMed__*, through ToolSearch). In the pilot, curl to
  arxiv.org, OSF and NCBI was refused by the container's proxy while WebFetch and PubMed worked.
```

### The principal's note (at the end of every brief)

```
This session runs you as a general-purpose agent, so the researcher definition's tool refusals do not apply by
themselves; they bind you anyway.
- The repository is the current directory's checkout (git rev-parse --show-toplevel), on branch
  claude/project-thread-cu3wr2. Never switch branches, commit, stash, reset or check out. Write only in your
  investigation folder and your private folder; a prototype that must change traen's code goes in a detached
  worktree under /tmp (git worktree add --detach /tmp/<name> HEAD) and is never merged.
- Never call these traen tools: put_sessions, put_plan_items, plan_revert, log_activity, declare_threshold,
  record_session_report, create_check_in, update_check_in, answer_check_in, sync_now, delete_logged_activity,
  set_athlete_timezone; nor plan_brief, plan_items, plan_week, plan_session, plan_history, list_interactions or
  week_review (the data block says why). Deferred tools load with ToolSearch ("select:<name>").
- No model as an experimental subject. You may delegate a bounded literature sweep to one subagent, briefed with
  these rules.
- End your return with one line: every traen tool you called, with how many times.
```

## Decisions

1. **Triage after round 1** (all three returned; each folder read, not only its report). All three go to review:
   - `memory-handoff`: a candidate finding (synthetic, preregistered, one confirmatory run on fresh seeds) about
     traen's own brief code. Review.
   - `shown-numbers-noise`: primaries undecided, the control supported, and noise-alone rates the lab would rely
     on (the HRV band word crossed by noise on about 0.30 of days). Review; and, because it bears on a rule traen
     computes (the HRV band in `traen/analytics/wellness_view.py`, readiness constants in the sport-science
     reviewer's scope), the `sport-science-reviewer` on the idea it suggests, before anything is proposed.
   - `opening-reads`: no confirmatory run; a census of traen's own text (35 of 49 dose-part labels defined nowhere
     the coach reads, 16 judged open to a decision-moving reading) and a frozen model-as-subject quiz not run (no
     cap). The census is what an idea would rest on, and its "ambiguous" judgement is the researcher's own, so it
     is attacked like a finding.
   No continuation round before the reviews: each question ended where its data or the spend cap stops it.
2. **A slip, redacted.** `shown-numbers-noise/log.md` named how many recorded illness days the held-out year held
   and where in the window they fell (a health event tied to dates); redacted with `python -m research.lab
   redact` (ledger line), the original kept privately. Kept, as the principal's judgement: the held-out window's
   calendar bounds and the private file name `ill_2026.txt` in the ledger's command (the script reads traen's
   illness days to leave them out, as traen does, whether or not there are any); rates of flagged days and
   standardised noise ratios (method-level results, as E-S183 already publishes such rates).
3. **Housekeeping.** Bytecode caches removed from `shown-numbers-noise/code/`. `memory-handoff` ran its
   confirmation as `confirm.sh` and renamed it `confirm_sh.txt` afterwards, since the lab's check admits no `.sh`
   (content unchanged; its finding says so); the ledger's command names the old file. The `opening-reads`
   quiz items (synthetic, from fixture briefs; sha256 f09fb042… as frozen) and its rendered briefs were copied
   from the container's private folder to the project's files (`research-lab-private/2026-12-11-opening-reads/`),
   where they outlast this container, since the frozen test cannot run without them.

4. **Reviews**, launched together after triage. One `research-reviewer` per investigation, each briefed with only
   its investigation id and this file, run as a general-purpose agent on Opus with the definition's body verbatim, at
   its effort (max), and the principal's note. In parallel, since `shown-numbers-noise` bears on a rule traen
   computes (the HRV band in `traen/analytics/wellness_view.py`), the `sport-science-reviewer` (its own type)
   pre-reviewed the idea that investigation suggests, as four options: (a) print the band's noise beside the word;
   (b) set the band on the noise of the quantity compared; (c) drop the 3-night means or band them; (d) leave it. Its
   report is kept in full as `shown-numbers-noise/science-review.md`; its evidence entries stay proposals, since
   nothing enters `science/` without the owner's decision.
5. **Privacy after the reviews.** The measurement reviewer listed two more slips of decision 2's kind (whether
   recorded illness days fell in an analysed window), in `shown-numbers-noise/log.md` and in the docstring of its
   `code/traen_rules.py`; both redacted with ledger lines, the originals private. Kept, as the principal's judgement:
   the start of the HRV series in `code/explore.py` (a data-coverage boundary, kept as the pilot kept sensor periods;
   the reviewer called it borderline); the dates in the `opening-reads` scripts (the test fixtures' own, invented
   under D189) and the `memory-handoff` replay's calendar (invented). Every new or changed file under `research/` was
   then read again for an athlete's values, dates tied to them and text: the numbers left are rates, ratios,
   intervals and standardised spreads.
6. **No continuation round.** Each review ended on a test this session cannot run: the owner's store counted on
   production's read-only role (`memory-handoff`), nights not yet recorded (`shown-numbers-noise`), a model-spend cap
   (`opening-reads`). A second round on the same data would have produced prose, not evidence.

## Outcome

| Investigation | Status | Verdict | Scores (V O E S R F) |
|---|---|---|---|
| `2026-12-11-memory-handoff` | finding | survives-with-reservations | 3 1 2 2 2 4 |
| `2026-12-11-shown-numbers-noise` | inconclusive | unsupported; the noise-alone rate and the resting-HR control survive; the idea's sport-science pre review: REVISE | 2 1 2 2 2 3 |
| `2026-12-11-opening-reads` | inconclusive | unsupported, refuted in part; a weak core of five labels stands | 1 1 1 2 1 3 |

The claims as reviewed are in `research/findings.md`; the threads they open (5 to 7), the candidate changes handed
to the owner, the questions set aside and the directions abandoned in `research/agenda.md`.

- **Cost.** Researchers about 40 minutes each (folders made at 23:52Z, preregs frozen 00:03 to 00:11Z, the last
  confirmation done at 00:31Z), reviewers about 20 to 35 minutes; about 0.67 million subagent tokens for the researchers
  and 1.04 million for the four reviews, 1.7 million in all; no model-API spend. Two confirmatory runs, none rerun;
  the third investigation froze a test it could not run.
- **No write.** Every agent listed its traen calls: the measurement researcher `query_training_data` 8 times,
  `wellness` and `training_load` once each; its reviewer `query_training_data` 3 times; the other agents none; the
  principal `query_training_data` twice (table counts, the data dictionary). No write tool, and no read of the plan
  store's text.
- **Mechanics.** Both confirmatory runs used data or seeds first touched after their freeze (held-out files written
  25 s after it; fresh seeds first run in the confirmation), and both logs reproduced exactly. One gap: the ledger
  hashes only the prereg, so the scripts a prereg names are not pinned at its freeze (`opening-reads` edited three a
  minute after its freeze, outputs unchanged; `memory-handoff`'s "the code at the commit of registration" had no
  commit). The reviews changed two of the three conclusions as written and narrowed the third.

## Did the session produce progress?

Some, smaller than the question, and mostly in what it rules out.

- **A claim that survived adversarial review on held-out data:** one, about traen's code rather than an athlete. On
  synthetic histories through traen's own store and brief, the brief's index fails all at once: expired items (past
  weeks, ended phases, ended fact windows) stay listed and bring the cut forward, after which the athlete's standing
  facts are only counted while 29-57 % of the brief's budget sits unused on cut days. Treating expired items as
  history delays the cut; it does not cure it. The idea is known in agent-memory research (STAM, arXiv 2609.38490,
  and the others the review names; their titles checked by the principal), so what is new is only where it bites in
  traen, and whether it bites now depends on the owner's store, which no one here has counted.
- **Negative results that close a question:** widening the HRV band (option b) is closed: its premise misreads the
  trials, and it would miss real drops and move gates. A ratio of word rates is closed as a measure of how much of a
  word is noise, and a count of label strings as a measure of undefined meaning.
- **New, testable questions not on the agenda:** threads 5 to 7 (the store's counts; the HRV word's false-word share
  on new nights; an amended label quiz). On the way, the sport-science pre review found a rule written into a tool
  result ("HRV alone never changes training") that contradicts traen's own evidence, the 0.5 cited to an entry that
  does not cover it (E-S84), a skill figure that holds only for a known band (19 %), and sleep's mean compared with a
  median: small, real, and for the owner, not the lab.
- **What did not happen:** no idea was shown to change a coaching decision; each would need a model as subject, and
  the owner has set no cap. All three researchers' claims overreached ("keeps durable facts in view", "about half
  noise", "none defined anywhere"). Without the reviews the lab would have recorded three findings; it has one,
  narrower than written.
- **About the lab:** the coach-cognition lens gave the weakest result, a census judged by one reader and a quiz whose
  design would have decided itself (the keyed option the longest in 31 of 32 items). Without a cap, a lens whose
  real test is a model as subject should aim at a premise it can test on code and records, as the transfer lens did.
  And `register` should pin the scripts a prereg names, not only the prereg.
