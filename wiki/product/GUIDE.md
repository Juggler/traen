# Writing the product wiki

traen's functions as a tree of short pages: what each should do, how far it is built, what proves it.
A page states behaviour in plain present tense, never how the code does it.

- **A page is a folder holding `README.md`.** The folder name is its ID: lowercase words and hyphens,
  unique across the wiki, never changed once merged. Its sub-folders are its children; nothing else.
- **Front matter:** `summary` (one line), `intent` (`proposed`, `planned`, `active`, `deprecated`,
  `dropped`), `built` (`none`, `partial`, `done`) and optional `depends_on` (page IDs). Quote a value
  holding `: `. Then one `# ` title, the body, and optionally `## Open questions` (bullets) and
  `## Works when`, in that order.
- **Works when** holds criteria, `- AC-n: WHEN … THEN …`, each optionally followed by an indented
  `verified:` line naming pytest node IDs or harness check IDs. A page is *verified* when every
  criterion names refs and all resolve, *partly* when some criteria do, *unverified* when none do.
  A ref that does not resolve is a warning, never a failure; you write no status for it.
- **No code:** no file with a code extension appears outside a `verified:` line.
- **The caps** (summary, body, questions, criteria) are in `scripts/productmap/schema.py`. Link
  targets are not counted. A page over a cap is split into child pages.
- **A decision is a row of `wiki/decisions.md`**, cited in the body as `WORKLOG D<n>`. The product
  wiki keeps no decision or experiment pages of its own.

`python -m scripts.productmap check` lists every problem with its fix (the gate runs it as
`product-map`); `python -m scripts.productmap build` writes `_build/map.html`, which is not committed.
An example page, `data/load/swim-load/README.md`:

```markdown
---
summary: Scores every swim at one flat rate on its full time, rests and pauses included.
intent: active
built: done
depends_on: [self-reports]
---
# Swim load

A swim's load is its full time times one rate per hour.
## Works when
- AC-1: WHEN a swim's elapsed time is longer than its timer THEN the elapsed time scores.
  verified: tests/traen/test_swim_load.py::test_a_recorded_swim_scores_the_longer_of_elapsed_and_timer
```
