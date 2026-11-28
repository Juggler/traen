# science

The sports science traen's rules rest on: the claims checked against sources, and a growing
library of the sources themselves. Models lag current research by months, so a rule in code
cites a claim here (`E-S07`), not a model's memory. Reference material, not a progress record:
the work itself is in `WORKLOG.md`.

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
- **Never delete.** A newer source marks a claim `superseded by E-…`, so code that cites it can be
  found and updated. A note stays even when no claim uses it any more.
- **Who writes.** The `sport-science-reviewer` agent returns claims and source notes; the
  orchestrator adds them in the work package's PR. Anyone may add a source note on its own when it
  is relevant to a rule traen computes.
- This folder is not in the app image (`.dockerignore`).
