# science

The sports science traen's rules rest on: the claims checked against sources, and a growing
library of the sources themselves. Models lag current research by months, so a rule in code
cites a claim here (`E-S07`), not a model's memory. Reference material, not a progress record.

## Layout

- **[`evidence.md`](evidence.md)**: the claims, one entry each (`E-S01`, …), with the exact
  claim, its strength, where code uses it and its status. Code comments and decisions cite these
  IDs.
- **[`sources/`](sources/)**: the library, one note per source (an article, a consensus
  statement, a method's own definition, a book chapter, a practitioner page). Named
  `<first-author>-<year>-<short-slug>.md`, for example `friel-2009-estimating-tss.md`.

## A source note

```
# <Title>

- **Citation:** <authors>, <year>. <title>. <venue>. DOI or link.
- **Type:** meta-analysis | systematic review | consensus | RCT | cohort | lab study | method definition | practitioner | book
- **Population:** <who was studied: level, sport, sex, n>; or "n/a"
- **Access:** open (licence) | paywalled | web page; **File:** <stem>.pdf beside this note, or "none"
- **Read:** <date>, <by whom>, <full text | abstract only | summary from a search>

## Key findings
<the numbers that matter, with units, in your own words; short quotes only>

## Limits
<population, design, what it does not show>

## Used by
<E-S IDs>
```

## Rules

- **A claim cites at least one source note**; a claim without one is marked `Strength: none`.
- **Read before you rely.** A note says how much of the source was actually read. A claim that
  rests on an abstract or a search snippet says so, and a review that leans on it re-reads it.
- **Store a PDF only when its licence allows** (open access under CC BY or similar, or the
  author's own preprint). For a paywalled source keep the note, the DOI and the link, never the
  file, and never copy its text beyond a short quote.
- **A new claim takes the number after the highest in `evidence.md`.** A number missing below it was
  held for work that never merged: leave it unused.
- **Never delete.** A newer source marks a claim `superseded by E-…`, so code that cites it can be
  found and updated. A note stays even when no claim uses it any more.
- **Who writes.** The `sport-science-reviewer` agent returns claims and source notes; the
  orchestrator adds them in the work package's PR. Anyone may add a source note on its own when it
  is relevant to a rule traen computes.
- This folder is not in the app image (`.dockerignore`).

## The coach's evidence: the `training-evidence` skill

`evidence.md` holds the claims traen's own rules rest on. What a science review concluded for the
coach, the athlete's Claude, ships in the plugin's `training-evidence` skill
(`plugins/traen/skills/training-evidence/`, WORKLOG D238): one file per theme under `references/`,
which Claude opens only when a question rests on it. The skill's body lists the themes by the decision they
serve. A theme is added when its review is done:

- **Write from the review, not from memory**, for this reader: a coach weighing load and recovery for
  an amateur endurance athlete. A heading per sub-question, then "Tested and not shown to work" (when
  the review found any), "Untested" and "Where the evidence stops"; first, an "In short" written from
  the graded body and never stronger than it, since what comes first draws the most attention
  (E-A44). The grades are the skill's body's; the mechanical rules (grade, citation, date line,
  wording, caps) are `plugin-skill`'s docstring.
- **Each finding** gives its numbers with their population on the same line (n, level, age, sex,
  device, morning or overnight), and a finding of another grade is a bullet of its own. One cohort
  reported in two papers is said once and graded as one study. Check the citations against PubMed
  with `scripts/eval/evidence_citations.py` (free): a wrong PMID sends Claude to another paper, and
  the numbers it finds in no cited abstract are the ones to read again.
- **One home per topic.** A finding stands in one theme and the others point to it
  (`references/<theme>.md`), so a correction is made once. Strength work for performance is in
  `strength`, against injury in `injury`; what a session costs late on is in `durability-multisport`.
- **Evidence, never instruction:** no rule, threshold verdict, red-flag list or referral (WORKLOG
  D119), and nothing about the owner or his data: the repository and the skill are public. No traen
  tool semantics either; those live in the docstrings.
- **Ship it:** the file, a line in the skill's theme index and its themes in the description (both
  sit in front of the athlete's Claude; the description keeps within its cap), the file in
  `PLUGIN_FILES` (`scripts/harness/served_text.py`), and the plugin's minor version raised in both
  manifests. The sport-science reviewer reads the file against its review before the PR is ready.
- Where a finding also backs a traen rule, its `E-S` entry here stays the rule's source, and the two
  must not disagree.
