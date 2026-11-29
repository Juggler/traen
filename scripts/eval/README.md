# `scripts/eval/` — the opt-in, billable evaluation

Nothing in this directory runs in CI. The script here spends tokens, so it runs only when
someone asks it to.

| Script | Question it answers |
|---|---|
| `swim_parse.py` | Does the schema-constrained swim parse hold on the labelled corpus? |
| `shoe_pick.py` | Does the shoe pick name the right kind of run, per kind, slice and language? |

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
