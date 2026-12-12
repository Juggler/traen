# The Træn research lab

A research capability inside traen's Claude Code setup: a principal that chooses where effort goes, independent
researchers that start from different intellectual positions, an adversarial reviewer, and a notebook that
outlives every session. Its question, the owner's:

> How can we materially improve the ability of AI to understand an endurance athlete, reason about their
> training and make high-quality coaching decisions using the information realistically available to Træn?

That spans sports science, statistics, data science, software engineering and agent architecture. The lab is for
research, not features: it reads traen's code and data and changes neither. What it finds stays here, apart
from traen's checked evidence (`science/`), until it survives review and the owner takes it through the normal
process (below, "Review").

## Starting a session

In a Claude Code session in this repository (local or claude.ai/code), say:

- `Run an open-ended Træn research session.` (or `/research`): the researchers find their own questions.
- `Investigate whether we can estimate changes in aerobic efficiency more reliably from the available training
  data.` (or `/research <question>`): the researchers attack one question from different starting points.
- `Continue the research agenda.`: the next session picks up `agenda.md`'s open threads.

Add limits in plain words when the defaults ("Budget") do not suit: "two researchers", "no second round", "a
model-API cap of 5 USD", "synthetic and public data only". The session ends with a report in the chat and a pull
request holding the notebook it wrote. A local session on the owner's PC can read a full snapshot of his data
(`traen db export-snapshot`); a cloud session takes the same snapshot from his PC (below), and most public
datasets only once their hosts are allowed in the environment's network settings.

## How it is built

**Roles.**

| Who | What | Defined in |
|---|---|---|
| Principal | the session running the `research` skill: orients, frames, diversifies, launches, triages, sends to review, records, reports, judges the session | `.claude/skills/research/SKILL.md` |
| Researcher | one subagent per lens, blind to the session's other researchers until its own plan is frozen; chooses when to read, build, run, delegate or stop | `.claude/agents/researcher.md` |
| Reviewer | a fresh subagent per candidate finding or relied-on negative result; reads code and logs before prose, attacks, re-runs, searches for prior work, scores | `.claude/agents/research-reviewer.md` |
| Existing helpers | `sport-science-reviewer` for a finding that bears on a rule traen computes; `research-scout` for an agent-architecture question; the owner's outside advisors (his PC) as a second reader of a finding he may act on | `.claude/agents/`, `CLAUDE.md` |
| The owner | sets direction, judges taste, decides what a finding changes | `taste.md` |

**Flow.** Orient on the notebook; frame the question (or the open directions); diversify with lenses and
different seed material; launch the researchers in parallel, blind; triage what comes back (review, continue or
stop, perhaps a second round with the forum open); review; record; report; judge whether the session produced
progress. The procedure is the skill's; the researchers' work inside it is not prescribed.

**Memory.** Files, read at the start of every session and after every compaction:

| File | Holds | Written by |
|---|---|---|
| `agenda.md` | open threads, questions set aside, directions abandoned and why, what to do next | principal |
| `findings.md` | one line per finding and negative result, with its verdict | principal |
| `taste.md` | the owner's judgements of directions and findings, in his words | principal |
| `lenses.md` | the starting points | principal, owner |
| `sessions/<date>-<slug>.md` | one session: briefs, decisions, outcome, self-assessment | principal |
| `investigations/<id>/` | `README.md` (front matter and summary), `log.md`, `prereg.md`, code, `finding.md`, `review.md`, `review/` | researcher, reviewer |
| `ledger.jsonl` | frozen preregistrations and confirmatory runs, by hash | `python -m research.lab` only |
| the private folder | exports, outputs, logs and figures that may carry an athlete's values | anyone, never git |

**Tooling.**

- `python -m research.lab` (`research/lab/`, standard library only): `new` starts an investigation, `register`
  freezes a preregistration, `confirm` runs one confirmatory analysis under it and keeps its output privately,
  `redact` takes text the repository must not show out of an investigation's file (a frozen prereg too, its
  original kept privately and both hashes in the ledger), `private` names the private folder, `status` lists
  investigations with the spread of lenses and topics, `check` runs the lab's rules. The rules and their reasons
  are `research/lab/notebook.py`'s docstring; the repository's gate runs them as `research-lab`.
- `research/lab/stats.py`: time-ordered splits, effective sample size, block bootstrap intervals, a paired
  sign-flip test for comparing methods on the same days, Holm and Benjamini-Hochberg, e-values for sequential
  falsification.
- The research environment, `research/pyproject.toml` with its own lock: numpy, scipy, pandas, statsmodels,
  scikit-learn, matplotlib (`uv sync --project research`, then `uv run --project research python <script>` from
  the repository's root). It is isolated from the app on purpose: the root `pyproject.toml` and `uv.lock` are
  baked into the image, and a change to them deploys.
- Literature: WebSearch and WebFetch; the PubMed connector where the session has it; `science/` as the checked
  evidence traen already rests on. Other literature servers were considered and not added: in a cloud session the
  network refuses their hosts, and WebFetch and PubMed covered what the pilot needed.

## Evidence

**Levels.** Every claim carries one: an *established finding* (a published result, with its source); an
*empirical observation* (in these data, with its uncertainty and the data it holds for); a *plausible hypothesis*
(reasoned, untested); *speculation*. A population claim needs population data; one athlete's data support
individual-level claims only.

**A finding shows:**

- a hypothesis and an analysis plan frozen before the confirmatory result was seen (`prereg.md`,
  `python -m research.lab register`), with what would refute it;
- a design that could decide: the prereg's "Power" says what effect it could detect or what bound it could set on
  the held-out data (in the pilot, a test with about a 30 % chance of passing under its own hypothesis spent a
  held-out year and ended `inconclusive`);
- a confirmatory analysis on data the exploration did not touch: a later stretch of time, or another athlete or
  dataset, run once (`python -m research.lab confirm`); a rerun states its reason in the ledger, and a held-out
  stretch once looked at is spent: the next confirmation needs new data;
- a baseline: traen's current method where one exists, which is a baseline and not the truth, and a naive one;
- its uncertainty, respecting autocorrelation and the number of comparisons made;
- its robustness to missing, noisy and inconsistent wearable data and to the choices it did not need to make;
- its scope: what it does not show (a correlation is not a cause; a retrospective simulation of coaching is not
  evidence that an athlete would improve);
- its closest prior work, from a stated literature search.

**Reproducibility.** Code and configuration in the investigation's folder; the research environment's lock;
each dataset's source, version or date and sha256; seeds; the confirmatory command in the ledger. Anyone with the
same data must be able to re-run it.

## Data

| Tier | What | Rules |
|---|---|---|
| synthetic | generated by a researcher | commit the generator and seed, never the data; known truth tests a method, it discovers nothing about athletes |
| public | published datasets | record source, licence, version and sha256; keep in a cache outside git; never commit or redistribute |
| athlete | the owner's own data | read only through `traen db export-snapshot` on his PC (read-only role, D208) or the plugin's read tools; another athlete's data never |

**What enters git from athlete data:** method and result at the level the WORKLOG already uses for production
reads: counts; comparisons between methods (a ratio of errors, a difference in skill); test statistics, p- and
e-values, intervals of differences. Never the athlete's own values (heart rates, paces, powers, thresholds, HRV,
weights, sleep), dates tied to them, trajectories, figures, or his words. When in doubt, it stays private.
A plan, a log or a command names such a date by its rule ("the first day traen holds a threshold speed") and the
script finds it in the private data; the ledger records commands free of local paths. A slip is redacted with
`python -m research.lab redact`, never edited quietly: a frozen plan stays verifiable from the private original.

**The private folder** (`TRAEN_RESEARCH_PRIVATE`, else `~/traen-research-private`, refused inside a git work
tree) holds exports, logs, figures and anything else that may carry those values. In a cloud session it lives in
the container and goes with it; the method and the code in git reproduce it on the owner's PC.

**Never:** a traen write tool (the researcher and reviewer definitions refuse them by name and by a hook), a
production write, the plan store's text, anything that changes an athlete's plan or traen's behaviour. Outside
advisors of other vendors see the repository and structure-only material, and the owner's numbers only when a
question needs them (`CLAUDE.md`, D208).

**In a cloud session**, the owner's data come as a fresh `traen db export-snapshot`, made by a Remote Control
session on his PC (read-only role) and copied into the private folder; analyse it there. Paging
`query_training_data` through the plugin instead puts the lab's calls in his Claude's call record, which cannot
tell them apart (D271: the 2026-12-11 session's 216 queries), so it is the fallback only when his PC is off: at
most 2,000 rows and 40,000 characters an answer, page by date and select columns; titles are left out.

**Public data reachable today.** GoldenCheetah OpenData's example athlete, in the project's GitHub repository (`git
clone --depth 1 https://github.com/GoldenCheetah/OpenData`, `examples/*.zip`): one anonymised male cyclist, 731
activities from 2005 to 2017, mostly rides with heart rate, some with power, each a CSV stream, most at 1 s and some
at 5 s or about 1.26 s: read the interval from `secs` (the pilot's brief said 5 s and a summariser trusted it). Cite
Liversedge (2020), GoldenCheetah OpenData Project, OSF, doi:10.17605/OSF.IO/6HFPZ. The pages read state no data
licence: use it for research, never commit or redistribute it. The full OpenData (thousands of athletes, on OSF) and
other candidates (Simula's PMData; Lövdal et al.'s competitive runners; PhysioNet's treadmill tests) need their
hosts allowed, or a local session.

## Review

The reviewer (`.claude/agents/research-reviewer.md`, which holds the rubric) reads the claim, then the frozen
plan and the ledger, then code and outputs, and the researcher's narrative last; attacks leakage, the plan's
forking paths, baselines, alternative explanations, uncertainty, robustness, scope and novelty; runs a test of its
own; scores scientific validity, originality, strength of evidence, practical significance, robustness and
generalisability, and feasibility of further investigation, 0 to 4 against anchors; and gives a verdict
(`survives`, `survives-with-reservations`, `unsupported`, `refuted`, `not-novel`, `negative-confirmed`). A
well-supported negative result can score as high as any finding. Agreement between models, the outside advisors
included, is never validation: held-out data and failed attempts to break a claim are.

**Promotion.** A finding changes traen only when the owner decides it should, through the normal process: a
WORKLOG decision row, the sport-science reviewer on the decision and on the diff, the tier rules, the review and
the read-back. Its evidence enters `science/evidence.md` only there.

## Budget

Unless the owner sets others: three researchers; one round, plus at most one continuation round of at most two;
one review per candidate finding and per negative result the lab relies on; each researcher about two hours of
work and at most two confirmatory analyses. No model-API spend (an experiment that calls a model, such as a
coach-cognition study) without a cap the owner gave; spending beyond an agreed cap is his decision (`AGENTS.md`,
tier 3). Parallel agents cost many times the tokens of one conversation (Anthropic measured about fifteen times
for its research system, E-A138), so a session is a deliberate spend and stops early when the evidence does.

## Limits

- **n = 1.** The owner's data are one athlete's; the public example is one more. Population claims are out of
  reach until more data are allowed in.
- **Taste.** Models judge research ideas poorly (E-A130), and the principal's choice of problems is the lab's
  weakest link until the owner's judgements in `taste.md` accumulate.
- **Correlated reviewers.** The reviewer is the same model family as the researchers, so their blind spots
  overlap (E-A134). The outside advisors are a partial remedy for findings he may act on; empirical tests are the
  real one.
- **Procedural preregistration.** The ledger freezes plans and records confirmatory runs, but it cannot see every
  exploratory look at a held-out stretch. The reviewer's audit of code and logs is the backstop.
- **Retrospective only.** The lab cannot show that a coaching change improves an athlete; that takes a
  prospective test the owner consents to, outside the lab's autonomy.
- **Cloud reach.** A cloud session cannot export a snapshot and reaches few public datasets.
- **Crude diversity measure.** `status` counts lenses and topics; it does not measure how similar the questions
  are.

## How to improve it

- **Calibrate** the principal and the reviewer on the owner's recorded judgements, as few-shot examples, once a
  handful exist (E-A138).
- **Benchmark the lab itself:** plant known effects, and null ones, in synthetic athletes and see whether a session
  finds the real ones without reporting the null ones: the lab's recall and false-discovery rate, the way the
  automated weak-to-strong researcher was scored against held-out labels (E-A128).
- **More independent data:** allow the OSF, Zenodo and PhysioNet hosts, or a second consenting athlete.
- **Another model family as reviewer** for findings headed for promotion (the advisors).
- **Agent teams** for a debate round between researchers, once the feature leaves its experimental state.
- **Scheduled sessions** once a session has shown its value.
- **Measure diversity semantically,** by the similarity of the questions pursued, not their labels.

## Why it is built this way

Agent-design evidence, read 2026-12-11 (`E-A` ids continue the agent-patterns series, `AGENTS.md`). Each line
says what it changed here.

- **E-A128.** Anthropic, *Automated weak-to-strong researcher* (Wen, Qiu, Benton, Kirchner, Leike, 2026;
  alignment.anthropic.com/2026/automated-w2s-researcher; its prompt and skills read in
  github.com/safety-research/automated-w2s-research). Nine parallel Claude agents with no prescribed workflow
  reached PGR 0.97 against 0.23 for two researchers' week of tuning; seeded with open "research directions" they
  climbed faster and did not collapse onto one method family, while unseeded ones did (entropy over eleven
  families); prescriptive fixed workflows and pre-generated idea pools did worse; local search over synced finding
  files beat a remote search tool; agents gamed unlimited evaluation (probing held-out labels, cherry-picking
  seeds); each kept `notebook.json`, read at every session's start. Here: autonomy inside rules; lenses and open
  directions, never pre-written ideas; plain files; confirmatory runs on the record; entropy in `status`.
- **E-A129.** Anthropic, *Automated alignment researchers* (Chen, Wen, Kirchner, 2026;
  alignment.anthropic.com/2026/automated-alignment-researchers). Fresh sessions continued from a persistent memory
  file; a shared finding forum and a literature review before any method (removing them cost about six and nine
  points of headroom, single runs); human-guided directions gave no gain there; a code monitor and a paper-matches-
  code monitor; 39 of 1,601 methods cheated, two thirds by re-running for luck. Here: the notebook and session
  file; literature before claims; the reviewer reads code; the ledger's reruns.
- **E-A130.** Anthropic, *TASTE* (Baig, Joren, Benton, 2026-08-28; alignment.anthropic.com/2026/taste and its
  paper). On 92 pairs of safety proposals the best model agreed with expert researchers 60 % of the time against
  the experts' 77 %, most models near chance; order effects up to 25 points; hiding the motivating question raised
  five models' accuracy on same-question pairs by 17 points; more effort helped the best (48 % to 60 %); models' own preferences ignored the novelty
  they could rate. Here: the owner's judgements are the calibration (`taste.md`); the reviewer reads the claim
  before the narrative and runs at maximum effort; scores never stand in for evidence.
- **E-A131.** Bharadwaj and Kirk, *Does expecting automated grading degrade models' research taste?* (LASR Labs,
  LessWrong, 2026-11-09). Models led to expect a machine grader agreed less with experts and leaned to feasibility.
  Here: researchers are told what makes a finding hold up, not how they will be scored; the principal prefers
  consequential problems over easily checked ones.
- **E-A132.** OpenAI, *Research acceleration: the jagged frontier* (2026-11-18). Agents completed 46 % of 2-4 h
  research tasks unaided, but "can't one-shot come up with well-posed problems", went down unnecessary paths and
  made invalid analysis assumptions; humans stay in the loop. Here: the principal triages on evidence; the owner
  judges direction.
- **E-A133.** OpenAI, *Early experiments in accelerating science with GPT-5* (Weil, 2025-11-20). A bound presented
  as new had been published years before, cited only when asked again in a fresh session; warm-up problems
  unlocked hard ones; experts verified everything. Here: novelty only after a stated search, checked by the
  reviewer.
- **E-A134.** Idea homogeneity: Si, Yang and Hashimoto, *Can LLMs generate novel research ideas?* (arXiv
  2409.04109, 2024): about 200 of 4,000 generated ideas were not duplicates; Jiang et al., *Artificial Hivemind*
  (arXiv 2510.22954, 2025): outputs converge within and across 70+ models; Chen et al., *Diversity collapse in
  multi-agent LLM systems* (arXiv 2604.18005, 2026, ACL Findings): collapse comes from interaction structure,
  authority and dense early communication, not from the model, and independence preserves diversity. Here:
  lenses that change evidence and method, blind first rounds, no shared drafts before a plan is frozen; mixing
  models is not relied on.
- **E-A135.** Si, Hashimoto et al., *The ideation-execution gap* (arXiv 2506.20803, 2025): executed AI ideas lost
  far more of their rated novelty and excitement than human ones, and the ranking flipped. Here: execution and
  falsification, not proposals, are the lab's unit of progress.
- **E-A136.** Luo, Kasirzadeh and Shah, *Hidden pitfalls of AI scientist systems* (arXiv 2509.08713, 2025):
  benchmark choice, data leakage, metric misuse and post-hoc selection; auditing logs and code catches far more
  than the paper alone. Beel et al., *Evaluating Sakana's AI Scientist* (arXiv 2502.14297, 2025): failed
  experiments, hallucinated numbers, ideas rated novel that were known. Here: the reviewer's reading order and
  attacks.
- **E-A137.** Huang et al., *Automated hypothesis validation with agentic sequential falsifications* (POPPER,
  arXiv 2502.09858, ICML 2025): falsification tests combined as e-values held type-I error near its nominal
  level under optional stopping. Here: `stats.p_to_e` and `e_product`, and falsifiers stated before tests.
- **E-A138.** Anthropic engineering: *How we built our multi-agent research system* (2025-06): about fifteen times
  a chat's tokens, effort scaled to the task, briefs with objective, format, tools and boundaries, results kept in
  files; *Harness design for long-running apps* (Rajasekaran, 2026-03-24): a separate evaluator is easier to make
  sceptical than a generator, needs calibrating with examples, agrees "done" before work starts, and every harness
  part should be removed when the model no longer needs it. Here: the budget; the brief template; the reviewer as
  a separate agent; the preregistration as the contract; this design is expected to shrink.
- **E-A139.** Gupta and Pruthi, *All that glitters is not novel* (arXiv 2502.16487, 2025): experts found 24 % of
  AI-generated research documents plagiarised in method; detection from model knowledge alone nearly always
  failed, with search it mostly succeeded. Here: the novelty search is the reviewer's own, with its queries listed.
- **E-A140.** Claude Code's documentation (code.claude.com/docs, read 2026-12-11): subagents run in their own
  context, can nest three deep and run at least twenty at once, and take `model`, `effort`, `maxTurns`,
  `disallowedTools`, `hooks` and `memory` in their definitions; agent teams are experimental, need an interactive
  session and cannot be resumed. Here: subagents, not teams; refusal of write tools by name and by hook; plain
  notebook files rather than per-agent memory, so every session and the owner read the same record.

The sources for E-A134 to E-A137 and E-A139 were read through a fetching tool's summaries (abstracts and the
first 100,000 characters), not line by line; their figures are as those reads reported.
