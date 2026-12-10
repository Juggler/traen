# Predicting self-reported injury status among runners training for the New York City Marathon

- **Citation:** Fontana MA, Egbert JS, Toresdahl BG, 2026. PM R 18(Suppl 2):S132-S142. DOI 10.1002/pmrj.70127,
  PMID 41906622, PMC13193517.
- **Type:** cohort (prospective observational: 16 weekly surveys and GPS-watch logs, machine-learning models)
- **Population:** 643 adult amateur runners (53 % women, mean age 43) training for the 2022 New York City Marathon,
  of 894 consented
- **Access:** open (PMC13193517); **File:** none
- **Read:** 2026-12-10, sport-science-reviewer (post): Europe PMC abstract; PMC full text via a summariser (Table 1
  items, top features, ORs, late-survey rule); built first from the review's digest (`notes/subjective.md`, S30)

## Key findings
The weekly survey asked for "pain related to running in the past 7 days" (0 none to 3 severe) and fatigue in the past
7 days (1-5). 307 runners (48 %) had at least one injury that changed their training. Over all 9,002 runner-weeks the
model reached AUROC 87 % (AUPRC 52 %); over the weeks of runners not already injured, AUROC 67 % and AUPRC 8 %.
Prior-week pain was the top feature of both models (no pain to moderate pain: OR 2.3 and 2.5); fatigue was a feature
but in neither top six. The Discussion states, with no Results data shown, that many runners whose pain did not at once
change their training later developed an injury.
Surveys answered more than 6 days late counted as missing (1.6 % of those completed).

## Limits
Running only; injury self-reported; weekly granularity; little power for the move from uninjured to injured, where
prediction was poor; one cohort.

## Used by
E-S222
