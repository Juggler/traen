# Review: 2026-12-11-memory-handoff

Reviewer: a fresh `research-reviewer` (run as a general-purpose agent on Opus, 2026-12-12). Read in the order the
definition sets: research/README.md; the claim alone (`finding.md`, "Claim"); `prereg.md` and the ledger's lines;
`replay.py`, `confirm_sh.txt`, `confirm_analysis.py`, `analyse.py`, the private folder's confirmatory log and
JSON lines, the exploration outputs and two dry runs left in `/tmp`; traen's `brief.py`, `plan_items.py`,
`frozen.py`, `write.py`, the contract's "Plan items" and the `athlete-notes` skill; only then `log.md`, the rest of
`finding.md` and `README.md`. All data in this review are synthetic. No traen tool was called.

## Verdict

**survives-with-reservations.** The mechanism is real and the frozen result reproduces exactly. On fresh seeds,
with the stub sizes corrected, H1 still passes the frozen rule over the frozen window in five of six
configurations. The reservations: the configurations carry about 1,300 characters more than their labels say;
the rule delays the index cut rather than keeping durable facts in view (by year three, at one durable fact a
week, it adds nothing); up to two thirds of the gain rests on an unswept invented rate (ended fact windows);
the metric counts only the gain side; and the idea is known, from agent-memory work the finding does not cite.

## Scores

| Dimension | Score | Reason |
|---|---|---|
| Scientific validity | 3 | Sound and exactly reproducible; my stub-correction and fresh-seed attack failed to break H1. But the configuration labels misdescribe the stubs, and "keeps durable facts in view" says more than a delay of the cut. |
| Originality | 1 | Known idea: a current/history split of an LLM agent's memory under a budget (STAM, arXiv 2609.38490), expiry-first eviction against LRU (arXiv 2611.02361), validity intervals on facts (Zep). The researcher did not claim novelty but missed the closest work. New only in its application to traen's all-or-nothing index. |
| Strength of evidence | 2 | Held-out fresh seeds, and I replicated it on a second independent seed set. But it is one invented generator with fixed rates, no real store's counts, and a proxy outcome (an id printed). |
| Practical significance | 2 | It would change what traen's opening read prints, and it locates when an athlete's own statements fall to a count (after about one to two years of weekly week items). Whether any decision changes is untested, and D154 had already accepted that unlisted items need a second read. |
| Robustness and generalisability | 2 | Over the two-year window it holds across stub sizes (the corrected ones included), fact rates and seeds. It disappears over a longer horizon at high fact rates or with a heavier never-cut part. It depends on one generator's fixed window-fact rate. |
| Feasibility of further investigation | 4 | A cheap, decisive premise test exists: the orchestrator counts the owner's open items by kind and age on the read-only role (structure only), which places the real store on the grid. The decision test needs a model-API cap. |

## Attacks and what they found

**1. Time and leakage: clean.**
- The prereg was frozen at 00:11:01Z, and its sha256 still matches the ledger (`f96acb52…`). There was one
  confirmatory run (00:11:05Z to 00:30:56Z, no rerun), and its private log hashes to the ledger's `log_sha256`
  (`6b7399fb…`).
- `replay.py`, `confirm_analysis.py` and `confirm_sh.txt` were last modified at 00:10, before the freeze.
- The exploration outputs (`explore1`-`4`, `power`) and the two dry runs in `/tmp` (`mh-dry`, `mh-tiny`) hold
  seeds 1 to 3 only. Seeds 101 to 108 were first run in the confirmation.
- One procedural gap: the prereg says "code as in this folder at the commit of registration", but nothing was
  committed (the folder is still untracked). The mtimes and my exact reproduction (attack 9) cover it.
- The ledger's command names `confirm.sh`, which no longer exists. The principal recorded the rename to
  `confirm_sh.txt`, and the log names the worktree's commit (`e442110`).

**2. The plan: the frozen analysis ran as frozen. Its forking paths are moderate and mostly disclosed.**
- `confirm_analysis.py` does what the prereg says: per-day coverage over days holding an open durable fact;
  per-seed paired differences; a percentile bootstrap of 10,000 draws, seed 0; the above, below or undecided
  reading; and the at-least-four rule including both dose sizes.
- The choices made after exploration but before the freeze: the outcome category (durable facts, one of
  thirteen), the IPS rule's extension to ended fact windows, the recency arm, the grid, and a bar of 0.10 set
  after effects of +0.2 to +0.5 had been seen.
- Two problems the finding does not state:
  - **The six configurations are three histories.** `dose_chars` never enters the generator, so `d3900_fX` and
    `d6500_fX` replay the same history for a given seed. "Five of six" is three history sets read at two stub
    sizes, not six independent tests.
  - **The power section mixed metrics.** Its exploration figures come from `analyse.py`'s pooled share
    (weighted towards later, more crowded days), not the frozen per-day mean. Its "+0.37 at d3900_f0.25" was
    also run before the generator fix: the same `power.jsonl` reads +0.23 per day (seeds 1-2: +0.14, +0.32). So
    the lightest configuration's undecided result was more foreseeable than the prereg said.

**3. Baselines: fair.**
- traen as is, the counts-only floor, and a recency cut whose K is found by bisection each day to fill the
  budget exactly. That recency cut is an oracle-strength naive rule, so beating it means something.
- The researcher's own exploration found that the all-or-nothing cut is half the mechanism, and reported it.

**4. Alternative explanations: three tested (attack 8); one stands.**
- **(a) The stub sizes are mislabelled.** `DOSE_MARK_CHARS`' comment gives about 3,900 (D200's plan) and 6,500
  (the peak day) for the dose part and the weeks back and ahead *together*. The replay passes 3,900 or 6,500 as
  the dose stub and adds a 1,300 block stub beside it, so parts 2 and 3 measured 5,200 and 7,800. Corrected, H1
  still passes (attack 8).
- **(b) The window-fact rate.** It is fixed at 0.4 a week and never swept. Ended fact windows give 0 to 0.67 of
  the rule's gain over the frozen window (`ips_weeks`, attack 8), so the claim's magnitude partly rests on an
  invented rate the grid held constant.
- **(c) The horizon and (d) a heavier never-cut part.** Both were tested: the rule delays the cliff and does not
  remove it (attack 8).
- **(e) A reader that calls `plan_items` whenever the index is counted.** This cannot be tested here, and the
  finding names it as a refuter. The direction of H1 is nearly guaranteed by construction: removing lines can
  only delay a length-triggered cut, apart from the history line's few dozen characters in a store's first
  weeks. So the substance is the timing and size, and those rest on the generator.

**5. Uncertainty: adequate for H1, conditional on the generator.**
- Student-t intervals over the 8 seeds agree with the frozen bootstrap: lower ends +0.210 to +0.445 for the five
  "above" configurations, and +0.086 to +0.180 for the lightest.
- One nit: the claim's "intervals all above +0.22" holds for the bootstrap, while the t-interval's lower end for
  d6500_f1.0 is +0.210.
- The intervals carry seed-to-seed generator noise only, not uncertainty about the rates of a real store.
- The design could decide. The bar sat far below the effects in five configurations, and the frozen rule allowed
  failure in the light one.

**6. Robustness:** attack 8.

**7. Scope: mostly stated with care.** The finding says it is synthetic, about an id printed and not a decision,
and that its rates are invented. Two overreaches:
- The title's "keeps durable facts in view": it keeps them in view longer. By year three, at one durable fact a
  week, the rule and traen both print the floor.
- The finding counts only what the rule adds. Before traen's cut, the rule also hides every expired line traen
  prints. In the confirmatory data, traen printed 0.13 to 0.77 of the past weeks, ended phases and ended
  windows over weeks 8-103, by configuration; the rule prints none of them. These are history by the borrowed rule's definition, but a past window's quote (a former
  injury window, say) is information, and the trade should be said.

**8. My own test: H1 survives the corrected stubs and fresh seeds; the rule is a delay.** Details below.

**9. Reproduction: exact.** The researcher's `replay.py`, copied unchanged into a fresh detached worktree at
`e442110` and run on my database for `d6500_f0.5`, seeds 101-102, gave brief sizes, cuts and per-category counts
identical to the confirmatory JSON lines in 96 of 96 sampled rows for each of the six arms. The recency arms
were identical too. `review/compare_repro.py` does the comparison.

**10. Data rules: no slips found.** The folder, its code and its two ledger lines carry no athlete values,
athlete dates or text. The calendar is made up (from 2027-01-04), the commands name no local paths, and the
investigation used no athlete data.

## My own test

**Code.**
- `review/rv_replay.py` runs as a pytest module in a detached worktree (`/tmp/rv-mh`, removed after) beside an
  unchanged copy of `replay.py`. It reuses the generator as is and replaces only what is measured on each
  sampled Wednesday.
- `review/rv_analysis.py` analyses the output. `review/per_seed.py` re-reads the confirmatory output with
  t-intervals and the expired categories.
- Outputs are in the private folder, under `review/` (`rv.jsonl`, sha256 `a06706c8ec79fb5d…`; `rv-analysis.txt`).

**Command** (repository root, own database):
1. `git worktree add --detach /tmp/rv-mh HEAD`
2. Copy `replay.py` to `tests/traen/lab_rv/mh_replay.py` and `review/rv_replay.py` to
   `tests/traen/lab_rv/test_rv.py`, with an empty `__init__.py`.
3. With `RV_SEEDS=301..308`, `RV_CONFIGS=d3900_f0.25,d3900_f0.5,d3900_f1.0`, `RV_WEEKS=156`, `RV_FIRST=8`,
   `RV_EVERY=2` and `RV_OUT` set, run `.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider
   tests/traen/lab_rv/test_rv.py` in the worktree.
4. Then run `uv run --project research python -I review/rv_analysis.py <rv.jsonl>`.

It ran 24 replays and 1,776 sampled days in 22 minutes, with no refused write.

**Design.**
- Fresh seeds 301-308, the three durable-fact rates, 156 weeks, sampled every second Wednesday from week 8.
- On each day, traen and the IPS arm are built at dose stubs of 2,600, 3,900, 5,200, 6,500 and 9,000, with the
  block stub at 1,300. 2,600 and 5,200 put parts 2 and 3 at the comment's 3,900 and 6,500. 3,900 and 6,500
  repeat the frozen configurations. 9,000 stands for a larger never-cut part (more rules in force, check-ins).
- An `ips_weeks` arm takes only past weeks and ended phases out of the index, which is the rule as first stated.
- An uncut build per arm measures the whole index.
- One difference from the frozen replays: a 156-week replay spreads the generator's three illnesses, one injury
  and goals over three years, so its weeks 8-103 are not the same histories a 104-week run would give.

**Results** (synthetic; durable-fact coverage, IPS minus traen, percentile bootstrap over 8 seeds as frozen):

| Durable facts a week | Stub 2,600 (corrected 3,900) | Stub 5,200 (corrected 6,500) | Stub 3,900 / 6,500 (as frozen) | Stub 9,000 |
|---|---|---|---|---|
| 0.25, weeks 8-103 | +0.090 (+0.044 to +0.145) undecided | +0.227 (+0.169 to +0.283) | +0.164 / +0.334 | +0.499 |
| 0.5, weeks 8-103 | +0.282 (+0.246 to +0.313) | +0.437 (+0.403 to +0.472) | +0.350 / +0.489 | +0.477 |
| 1.0, weeks 8-103 | +0.319 (+0.262 to +0.380) | +0.294 (+0.259 to +0.331) | +0.293 / +0.253 | +0.177 |
| 0.25, weeks 104-155 | +0.953 | +0.987 | +0.977 / +0.987 | +0.853 |
| 0.5, weeks 104-155 | +0.974 | +0.722 | +0.878 / +0.460 | +0.037 (below 0.10) |
| 1.0, weeks 104-155 | 0.000 (both at the 0.011 floor) | 0.000 | 0.000 / 0.000 | 0.000 |

What the table shows:
- **H1 survives the corrections.** The frozen decision rule on the corrected stubs gives H1 supported, above the
  bar in 5 of 6, and the lightest is undecided again. On these fresh seeds the frozen stubs give 6 of 6 above.
- **The rule delays the cut.** At one durable fact a week, the first index cut moves from week 58 to 84 (stub
  2,600) and from 44 to 72 (5,200), by median. In year three neither arm prints more than the floor. At 0.5 a
  week with the heavier never-cut part, the year-three gain is +0.04.
- **What drives the gain.** Past weeks and ended phases alone (`ips_weeks`) give 1.00 and 0.86 of the rule's gain
  at 0.25 facts a week, 0.87 and 0.50 at 0.5, and 0.33 and 0.40 at 1.0 (stubs 2,600 and 5,200). The rest comes
  from ended fact windows, whose rate is invented and fixed.
- **The cliff.** On traen's cut days over weeks 8-103, the brief left a median of 7,059 to 13,680 of its 24,000
  characters unused (29 to 57 %), by stub and rate. The finding's exploratory cliff holds: half the mechanism is
  that the index cut is all or nothing.
- **The index's own size.** Whole, it grows to about 7,700 to 13,200 characters at one year, 14,800 to 25,500 at
  two and 21,800 to 38,000 at three. With the rule it is 2,700 to 8,200, 4,800 to 15,900 and 6,600 to 23,200.
  The expired items are about 5,000 characters a year of history.

## Novelty search

**Queries:**
- WebSearch: "temporal knowledge graph agent memory fact validity interval invalidated facts excluded from
  context Zep Graphiti"
- WebSearch: "LLM agent memory eviction under fixed context budget recency vs relevance expired memories
  benchmark"
- WebSearch: "agent memory expired time-bounded facts TTL validity filtering current state versus history
  evaluation arXiv 2025 2026"
- WebSearch: "structured handoff OR patient summary active problems versus past medical history section separation
  evaluation information overload clinicians"
- WebSearch: "HL7 International Patient Summary History of Past Problems Problem List section active problems
  resolved conditions"
- WebSearch: "MemGPT generative agents memory retrieval recency importance relevance score context window summary
  eviction"
- PubMed: `problem list inactive resolved problems clutter electronic health record` (0 hits)
- PubMed: `problem list maintenance resolved problems inactivation` (0 hits)
- PubMed: `problem list accuracy inactive problems` (1 irrelevant hit)
- PubMed: `problem list[Title] AND (resolved OR inactive OR outdated)` (6 hits)

Pages read through WebFetch's summaries: arXiv 2501.13956, 2607.16848, 2611.02361, 2609.38490.

**Closest prior work:**
- **Haghifam et al., *Personalized State-Transition-Aware Memory for Clinical Agents* (STAM, arXiv 2609.38490,
  2026; summary read).** Current facts stay in ACTIVE, and superseded or resolved ones move to HISTORY. A
  per-query gate serves ACTIVE alone or both. Its baselines include full context truncated oldest-first, compared
  at matched context lengths. This is the borrowed split already applied to an LLM agent's memory and tested
  under a budget, and the finding does not cite it.
- **Guo and Guo, *Agent Memory as Rate-Limited Filtering* (arXiv 2611.02361; summary read).** It tests an eviction
  rule that drops expired and default-equivalent records first, else LRU, against LRU: never worse, at most
  +0.075. It also compares graded projections by recency and at random.
- **Rasmussen et al., *Zep* (arXiv 2501.13956, 2025).** Bi-temporal facts with `t_valid` and `t_invalid`. Its
  context template prints each retrieved fact with its valid date range; the paper, as summarised, states no
  exclusion of invalidated facts and tests none.
- **Simon et al. 2025, *Applied Clinical Informatics*, doi:10.1055/a-2735-0587 (PubMed abstract).** Short-term
  diagnoses persist on problem lists far beyond their course: acute pharyngitis a median of 343 days, across
  892,329 visits. The authors call for list design over clinician attestation. This is the clinical premise the
  finding borrows, stronger than its Brown 2022 citation.
- **In traen's own record:** D154 already accepted that the index cut leaves every unlisted open item to a second
  read (`git show 6627d08a6:wiki/decisions.md`). The finding adds that most of that index is expired items.

**Judgement.** A known idea, and new only as a diagnosis of traen's brief with a cheap remedy (engineering). The
finding claimed no novelty and stated a short search.

## What would change the verdict

- Toward `survives`:
  - The owner's real store's counts, read by the orchestrator: open week items, phases, windowed and unwindowed
    facts, by age. If they place the real brief near or past its index cut, the claim stands for real data.
  - A rewording that says "delays the cut" and states the trade (expired lines hidden, the window-fact rate
    unswept).
- Toward `unsupported`:
  - Real counts showing few expired items against the rest of the index.
  - A brief already cut by its never-cut part on most days.
  - A call record showing that the athlete's Claude reads `plan_items` by kind whenever the index is counted.
