# Finding: expired items crowd the brief's index, and a borrowed "current vs history" rule keeps durable facts in view

## Claim

On synthetic two-year plan-store histories written through traen's own `put_items` and read through its own
`build_brief` (24,000 characters), past week items, ended phases and ended fact windows, which stay open and
listed by design, bring forward the index's all-or-nothing cut, after which a standing fact with no window is
only counted. Reading them as history, not as current items (the HL7 International Patient Summary's split of
the Problem List from the History of Past Problems), raised the share of open durable facts the brief prints by
+0.27 to +0.47 in five of six preregistered configurations (95 % intervals all above +0.22) and by +0.13
(+0.10 to +0.17, undecided against the 0.10 bar) in the lightest; joined with a graded recency cut it reached
0.92 to 1.00 everywhere, against traen's 0.35 to 0.87.

## Evidence level

Empirical observation about traen's code on synthetic data, preregistered and confirmed on fresh seeds. It is
not an observation about any athlete and not evidence that a coaching decision improves.

## Rests on

- Frozen prereg: `prereg.md` (sha256 f96acb52ecb98582…, ledger).
- Confirmatory run `primary` (ledger), once: `confirm_sh.txt` (the ledger names it `confirm.sh`; renamed after the run for the lab's text-only rule, content unchanged; run it with `bash`) → `replay.py` (6 configurations × seeds 101-108,
  104 weeks, every second Wednesday from week 8) → `confirm_analysis.py`. No refused write.

## Key numbers (all synthetic)

Durable-fact coverage, mean of 8 seeds (IPS - traen, 95 % bootstrap over seeds):

| config (dose stub, durable facts/week) | traen | IPS rule | recency | IPS + recency | IPS - traen |
|---|---|---|---|---|---|
| 3,900, 0.25 | 0.867 | 1.000 | 0.989 | 1.000 | +0.133 (+0.096 to +0.168) undecided |
| 3,900, 0.5 | 0.617 | 1.000 | 0.910 | 1.000 | +0.383 (+0.329 to +0.434) |
| 3,900, 1.0 | 0.431 | 0.813 | 0.824 | 0.975 | +0.381 (+0.325 to +0.451) |
| 6,500, 0.25 | 0.648 | 1.000 | 0.942 | 1.000 | +0.352 (+0.324 to +0.380) |
| 6,500, 0.5 | 0.485 | 0.959 | 0.831 | 0.997 | +0.474 (+0.453 to +0.496) |
| 6,500, 1.0 | 0.351 | 0.619 | 0.730 | 0.918 | +0.268 (+0.227 to +0.317) |

- traen's index first cut at a median week of 41 to 90; with the IPS rule 63 to 96, or not by week 103 (three
  configurations).
- The borrowed rule against the naive recency rule (H2): better in four configurations (+0.011 to +0.128),
  undecided in one, worse in the heaviest (-0.111, -0.157 to -0.064). The two together beat recency alone in
  all six (+0.011 to +0.188).
- Pinning durable facts through the cut (the IPS's always-present sections, `ips_durable`) reached 1.000 but
  cost cuts beyond the index (goals, phase, hypotheses) on up to 35 % of sampled days in the heaviest
  configuration: not free.
- Exploratory, not preregistered: once the index is cut, the brief fell from near 24,000 to 10,000-15,600
  characters; the cut leaves a third or more of the budget unused.

## Mechanism (code reading)

`OPEN_STATUSES` keeps a past week `set` and open ("openness cannot follow the clock without a write"), and a
past week cannot be changed (`FROZEN_PAST`); a phase and a windowed fact likewise stay open after their span.
`weeks_now_and_next` marks only this week's and next week's items shown, so every other open week item goes to
the index, about 45 characters per week of history. The first cut, "index to its counts", is all or nothing;
after it only rules in force and facts windowed over these two weeks keep a line (`_always_listed`).

## What would refute it

A real store whose expired items are few against its other index lines (a coach who writes no week items, or a
brief already cut by rules and check-ins on most days), or a reader (the athlete's Claude) that calls
`plan_items` by kind whenever the index is counted, would make the gap matter less. The replay's rates are
invented; production counts were not read (the session's data rules). The prediction it makes for the owner's
store: the first index cut arrives within about one to two years of week items, earlier with more facts.

## Limits

- Coverage is an id printed, not information used. Whether a durable fact in the index changes a decision is
  a model-as-subject question this session did not ask.
- Synthetic rates and a fixed-size stub for the dose and block parts; the never-cut part (rules, check-ins) is
  small in the generator (about two rules), smaller than the fixtures' 38-rule peak day, where every brief is
  cut anyway and the rule could matter less or more.
- "Durable fact" includes the facts episodes rest on; episodes print those ids, so all arms share that floor.
- One generator, one author's idea of how a coach keeps the store; reviews' lessons and closed hypotheses'
  outcomes, which the brief never prints (code reading), were not tested.

## Closest prior work

- HL7 FHIR International Patient Summary (hl7.org/fhir/uv/ips, structure page via a fetching tool's summary):
  the source of the rule; no evaluation of the split itself found.
- Problem-list accumulation: Brown et al. 2022 (doi:10.1093/ajhp/zxab381; abstract): 43.7 additions vs 8.7
  resolutions per 100 encounters; Wright et al. 2015 (doi:10.1016/j.ijmedinf.2015.06.011; abstract).
- I-PASS (Starmer et al. 2014, doi:10.1056/NEJMsa1405556; abstract): a structured handoff, errors -23 %,
  pre-post; the evidence that the handoff's structure matters, not for this rule.
- STALE (arXiv 2605.06527; abstract): memories invalidated without explicit negation; best model 55.2 %.
- Bounded agent-memory retention: Reddy 2026, "Selective Memory Retention for Long-Horizon LLM Agents"
  (arXiv 2606.29178; summary read): FIFO/LRU and scored retention within confidence intervals on clean
  streams, scored retention better under noisy writes. None tested validity-by-time-span against recency in a
  fixed-budget handoff text; the search was short (PubMed, two web searches), so novelty is not claimed.
