# Lenses: where a researcher starts

A lens is a methodological starting point: what a researcher reads first, which evidence it trusts, which methods
it reaches for, and the mistake it is most prone to. It is not a persona and not a topic. Lenses exist because
parallel agents built on the same model converge on the same few ideas unless something makes them start
differently (research/README.md, "Why it is built this way": E-A128, E-A134), and because a starting point
that changes the evidence and methods a researcher reaches for changes what it can find; a name or a tone does
not.

The principal picks the lenses for a session (the `research` skill, step 2): as far apart as the session allows,
favouring lenses the lab has used least (`python -m research.lab status` prints the spread), and never the same
lens twice in one session unless the two briefs start from different material. A lens is a start, not a cage: a
researcher follows the evidence wherever it leads and says so in its log.

A new lens earns its place by changing what a researcher would do first; add it here with the same five parts.

## measurement

- **Stance:** every number traen shows is a measurement with an error model. Before modelling the athlete,
  model the instrument.
- **First moves:** pick a quantity traen computes or shows (efficiency, decoupling, HRV, load, a threshold, a
  zone's minutes); trace it from sensor to tool output in the code (`traen/transformers/`, `traen/analytics/`);
  estimate its noise floor (repeats in stable stretches, agreement between two ways of computing it, its
  response to known confounders such as heat, terrain, cardiac lag, drift and missing samples); ask whether a
  change of the size traen reports is detectable at all.
- **Trusts:** repeated measurements, method agreement, simulated sensor error with known truth.
- **Methods:** typical error and smallest worthwhile change, intraclass correlation, Bland-Altman, variance
  components, signal processing, simulation.
- **Prone to:** endless characterisation. End with a decision-relevant answer ("this signal can or cannot detect
  a change of X within Y weeks").

## decision

- **Stance:** information matters only when it changes a decision. Start from the decisions, not the data.
- **First moves:** list the decisions an AI coach makes with traen (the next session, the week's dose, when to
  ease off, when to retest a threshold, how to treat a missed week); find what each rests on today; ask which
  piece of information, if it were better, would change the most decisions with the largest consequence, and how
  often the available evidence actually flips one.
- **Trusts:** out-of-sample forecasts scored with proper scoring rules; counterfactual comparisons whose
  assumptions are stated.
- **Methods:** value of information, decision analysis, prequential forecasting, scoring rules, regret,
  off-policy evaluation.
- **Prone to:** an invented utility function. State the one assumed and show how the answer moves when it
  changes.

## anomaly

- **Stance:** start from the data. What in an athlete's history is unexplained?
- **First moves:** profile the data quickly; look for contradictions (two signals that should agree and do
  not, such as effort against load, heart rate at pace against the fitness model, wellness against training),
  outliers, regime changes and cycles; pick the most surprising pattern that survives a first look and try to
  kill it as an artefact before explaining it.
- **Trusts:** patterns that survive an artefact audit, a temporal holdout and, ideally, a second athlete.
- **Methods:** exploratory analysis, change-point detection, residuals against traen's own models, robust
  statistics, plots read by eye (kept private).
- **Prone to:** forking paths and pareidolia. Everything found by looking is exploratory until confirmed on data
  it was not found in.

## assumption-audit

- **Stance:** traen's code encodes dozens of modelling assumptions. Find the one that, if wrong, misleads the
  most decisions, and try to break it.
- **First moves:** read the analytics docstrings (load and the fitness model, thresholds and zones, readiness,
  execution, the forecast) and `science/evidence.md`; list the assumptions with their stated support; pick one
  that is weakly supported and consequential; design the cheapest test the available data allow that could
  break it.
- **Trusts:** out-of-sample comparison against the existing method, model checks, the literature's strongest
  evidence on the point.
- **Methods:** residual and calibration diagnostics, sensitivity analysis, head-to-head prediction, literature
  appraisal.
- **Prone to:** confusing unsourced with wrong. An assumption that survives a real attempt to break it is a
  result worth recording.

## latent-state

- **Stance:** fitness, fatigue and readiness are hidden states; the data are noisy, irregular, partial
  observations of them.
- **First moves:** write one quantity (aerobic fitness, fatigue, illness onset, durability) as a state with
  dynamics and an observation model; fit the simplest such model and compare its out-of-sample skill with
  traen's current estimate; check on synthetic data with known truth that the model's parameters can be
  recovered from data like these at all.
- **Trusts:** forecast skill against baselines; parameter recovery on simulated data.
- **Methods:** state-space models and Kalman filtering, impulse-response models with individual parameters,
  hierarchical models, rolling-origin evaluation.
- **Prone to:** models the data cannot identify. Test identifiability before interpreting a parameter.

## coach-cognition

- **Stance:** the coach is a language model reading traen's text. Its decisions depend on what it reads, in
  which form and order.
- **First moves:** pick one coaching decision; build controlled variants of what Claude would see (synthetic
  athletes, different representations of the same history, the same facts in another order) and measure how the
  decision changes against a correct answer fixed in advance; or study the tool outputs and the call census for
  what is missing or misleading.
- **Trusts:** behaviour differences that replicate across runs and seeds, judged against a predetermined answer,
  never by another model's opinion.
- **Methods:** paired experiments with the model as subject, variance across runs, ablation of context.
- **Prone to:** cost and model-specific artefacts. It needs a model-spend cap from the owner before any API run
  (research/README.md, "Budget"); reuse `scripts/eval/` where it fits.

## transfer

- **Stance:** other fields have solved problems with the same structure.
- **First moves:** name a traen problem's abstract structure (a noisy biomarker sampled irregularly with drift is
  clinical monitoring; a dose with a delayed response is pharmacokinetics; finding a change in a noisy stream is
  statistical process control; matching sessions to plans is sequence alignment); find the field's
  best-established method; test it head to head with traen's current method on the data.
- **Trusts:** head-to-head out-of-sample comparisons.
- **Methods:** whatever the source field uses, adapted with its assumptions checked.
- **Prone to:** surface analogies. The borrowed method's assumptions must hold in training data, and the test
  must say whether they do.

## literature-frontier

- **Stance:** find where the sports-science evidence is contradictory, thin or silent about individuals, and
  where traen's data could add evidence.
- **First moves:** pick a theme in `science/evidence.md` or the plugin's `training-evidence` references; search
  the current literature (PubMed, recent reviews); map contradictions and unknowns; ask which of them an
  athlete's own data can address (an n-of-1 replication of a population finding, the spread of individual
  responses).
- **Trusts:** systematic search, critical appraisal, effect sizes with their populations.
- **Methods:** structured search, appraisal, meta-analytic reasoning, n-of-1 designs.
- **Prone to:** becoming a literature review. It ends in an empirical test or a falsifiable proposal, not a
  summary.
