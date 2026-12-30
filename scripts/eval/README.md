# `scripts/eval/` — the opt-in, billable evaluation

The gate never runs these scripts: each but `evidence_citations.py` spends tokens, so each runs only when
someone asks it to, or, for the text quiz alone, when `tool-text.yml` runs it on `main`. None gates anything.

| Script | Question it answers |
|---|---|
| `swim_parse.py` | Does the schema-constrained swim parse hold on the labelled corpus? |
| `shoe_pick.py` | Does the shoe pick name the right kind of run, per kind, slice and language? |
| `tool_text_quiz.py` | Which passages of the text traen gives the athlete's Claude mislead a fresh model? |
| `data_quiz.py` | Given the read tools, does Claude find the right data with few calls, and answer right? |
| `data_quiz_hard.py` | On harder analysis questions, where does Claude fail, and is it the data, the tools or the model? |
| `evidence_citations.py` | Is each PMID in the coach's evidence the paper it is said to be, and which numbers are in no cited abstract? Free: it asks PubMed, no model. |

## The swim parse (`swim_parse.py`)

Runs the real model over the labelled corpus (`tests/traen/swim_parse/corpus/`, or
`--corpus <dir>` for real athlete text kept outside the repo) and scores each parse
load-weighted rather than exact-match. The configuration under test is the settings' own
(`SWIM_PARSE_MODEL`, `SWIM_PARSE_EFFORT`, `SWIM_PARSE_MAX_TOKENS` in the environment), so a
candidate is evaluated exactly as production would read it. Use it when the prompt, the
model, the effort or the output ceiling changes; the script's docstring carries the usage
and the scoring rules.

```
uv run python scripts/eval/swim_parse.py                      # the whole corpus, once
uv run python scripts/eval/swim_parse.py --repeat 5 --concurrency 6 --out runs.json
```

The athlete's own recorded reports are the second corpus: `traen swim recorded-cases <folder>` (through
`scripts/prod/traen_prod.py` for production) writes each with the parse the athlete accepted as its labels, to a
folder outside the repository, and `--corpus <folder>` scores a candidate on them: "read as recorded" counts the
runs whose parse reads the words as the accepted one did (the agreement form), and a miss the gate did not ask
about is a silent error.

## The shoe pick (`shoe_pick.py`)

Asks the real model which of the eleven kinds of run each labelled planned run is, and scores it by exact match,
with the fixed rule on the plan's workout type (`plain_rule_row`, what the job falls back on) scored on the same
runs. The default corpus is the tuning part (`tests/traen/shoe_pick/corpus/`, 840 made-up compact lines expanded
into planned runs); `--corpus-dir <folder>` reads any folder of such `.jsonl` files (the held-out part, kept
outside the repo and run once after the prompt is frozen); `--smoke` runs WP45's 30 hand-made cases; `--corpus
<file>` a JSON list of whole cases (real sessions, kept outside the repo). The configuration under test is the
settings' own (`SHOE_PICK_MODEL`, `SHOE_PICK_EFFORT`, `SHOE_PICK_MAX_TOKENS`; the default needs
`ANTHROPIC_API_KEY`). No ledger row is written: the usage, with its cache fields, and the cost are printed.

The report: overall; per kind (cases, runs, right, recall); a confusion table; per slice and per rule id;
English against Danish; with `--repeat 3`, the share of cases answered the same every time; the fixed rule's
score. `--json <file>` writes every case's answers and the report. It exits non-zero unless every kind reaches
90 % recall, the hybrid, negation, pair and boundary slices 80 % each, repeats agree in 95 % of the cases, and
Danish is at most 5 points below English (the script's docstring).

```
uv run python scripts/eval/shoe_pick.py --repeat 3 --concurrency 8 --json ../shoe-pick-tuning.json
uv run python scripts/eval/shoe_pick.py --corpus-dir <held-out folder> --repeat 3 --concurrency 8 --json <file>
```

`--sample K` keeps every K-th case of each corpus file (a deterministic, stratified part). The first printed line
names the arm under test (model, effort, thinking, `max_tokens`), and the usage line counts the thinking tokens.

**Measured on 2026-11-17** (WP46, #810 at `f01d6adfa`, prompt revision 5, three runs each; `wiki/agent-patterns.md`
E-A77). All cases are made up; none is athlete data.

| Arm | Corpus | Overall | Lowest kind | Repeats the same | Danish / English | Thresholds |
|---|---|---|---|---|---|---|
| A: Haiku 5.5, thinking off | tuning, 840 | 89.5 % | fast_intervals 64.1 % | — | — | not met |
| B: Haiku 5.5, adaptive thinking at `high`, `max_tokens` 4096 | tuning, 840 | 99.3 % | hills_mixed 94.4 % | 99.2 % | 99.3 / 99.3 | met |
| B | held-out, 262, run once | 99.2 % | general 95.2 % | 99.2 % | 99.2 / 99.2 | met |

Arm B costs about 0.00017 USD a call, and is the default since. The fixed rule scored 48.1 % on the held-out part.
The held-out part is kept outside the repository as the independent check, and is never tuned against.

## The tool-text quiz (`tool_text_quiz.py`)

Two fresh models (Haiku 5.5 with thinking off, Sonnet 5.5 at `low`) get only the text traen gives the
athlete's Claude, in three layers (the definitions and the skill's listing; then the skill and its Project
block; then the contract) and 23 questions with known answers (`tests/traen/tool_text_quiz/questions.json`),
three runs each. A question every arm misses, with the words its answer quoted, names a passage that misleads;
one only the cheaper arm misses needs more detail (agent-patterns E-A115). A question whose evidence is no
longer in the text is reported stale and not asked: update it with the text. The questions are a tuning set;
`--questions <file>` runs a held-out set kept outside the repository to confirm an edit (E-A113). Under 1 USD a
run. `.github/workflows/tool-text.yml` runs it on `main` whenever the published text changes and writes the
report as the job summary; the key comes from Secret Manager (`--from-secret`).

```
uv run python scripts/eval/tool_text_quiz.py --dry-run
uv run python scripts/eval/tool_text_quiz.py --from-secret --json <file outside the repo>
```

## The data quiz (`data_quiz.py`)

Five questions an athlete asks about their own training (`tests/traen/data_quiz/tasks.json`: zones against
the plan last week, the sessions that went off plan, hours per sport this month against last, the three
longest runs, the peak load week) go to Sonnet 5.5 in a tool loop over the published read tools on the
athlete's real data. **The verdict is the answer**, checked against an expected answer built with plain SQL
from the stored rows, never through the tools under test (E-A114); the calls made against each task's ideal
path, the wasted, missing and failed calls, the characters of tool output read, seconds, tokens and cost
stand beside it as a diagnostic. `plan_brief`, `plan_items`, `training_forecast` and `plan_audit` are left
out: they read the plan-item store the read-only role cannot read, so the run measures finding data with the
tools alone, without the skill's opening reads.

It reads athlete data, so it runs only from the owner's PC against production on the read-only role, never
in CI or a cloud session (it refuses to run with `ANTHROPIC_BASE_URL` set), and writes the transcripts and
expected answers to `--out`, which must lie outside every git work tree. Its calls leave no row in the call
record (caller `eval`). Under 1 USD for three runs of each task (2026-12-01).

```
python scripts/eval/data_quiz.py --dry-run --today 2026-12-01
python scripts/eval/data_quiz.py --from-secret --subject <email> --out <folder outside the repo> [--repeat 3]
```

## The hard tier (`data_quiz_hard.py`)

Six of twenty analysis questions an outside agent drafted for the owner (12-01), adapted to what traen stores
(`tests/traen/data_quiz/hard_tasks.json`): what changed in training exposure over four weeks against the eight
before, how an interval set held up, heart rate at matched power over twelve weeks of rides, a swim set rep by
rep, the nights after demanding sessions over six months, and a robustness check of the cycling answer asked in
the same conversation. Each question carries the owner's evidence instruction and its own call cap. Code checks
hold the answer's numbers against facts built with plain SQL where a stored value settles them (a check the data
cannot apply is left out, never passed); a judge (Sonnet 5.5, `high`, structured output) grades each task's rubric
and sorts every gap into the owner's diagnosis chain: absent in Garmin, not kept, kept but not shown, shown but
hard to retrieve, a calculation missing, selection or interpretation, or too few comparable sessions. The report
counts the gaps by cause, which says which tool gaps matter. Same place, guards and caller as the data quiz; no run
starts once `--budget` (6 USD) is spent, and the report gives the cost of one round (2.25 USD at the
defaults, 12-01). A swim without lengths, as one logged from a swim report, is read from its work laps.

```
python scripts/eval/data_quiz_hard.py --dry-run --today 2026-12-01
python scripts/eval/data_quiz_hard.py --from-secret --subject <email> --out <folder outside the repo>
```

## The weekly call report (`scripts/perf/tool_call_census.py --days 7 --markdown`)

Not an eval, but its third measure: from the call record on production, the plugin's failed calls by code,
whether a failure was retried and got through, the reads the tool text asks for that were skipped before a
plan write, a tool called three or more times in one sitting, and the published tools nobody called. The
record holds no arguments, so a call to the wrong tool does not show; the two quizzes cover that.
`tool-text.yml` runs it every Monday as a job summary, counts only.
