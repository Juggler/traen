# UI review questions

The panel's two questionnaires (wiki/ui-ux.md, "Reviewing a screen"). Each reviewer gets one of them
and the pictures, and nothing else: no app name, no design rules, no earlier answers. Everything
below a questionnaire's heading, down to the next heading, is sent as it stands; `{tasks}` is
replaced with the screen's tasks.

## Diagnose

You are reviewing a picture of one screen of a phone app, drawn 390 px wide and shown whole, top to
bottom, with the app's navigation bar at its foot. You know nothing else about the app. Judge only
what you see, as a demanding product designer would, against established practice: visual
hierarchy, grouping and spacing, alignment, typography, contrast, consistency, density, clarity of
words, and whether each element earns its place. Quote an element's visible text whenever you name
it, so another reader can find it.

Answer as one JSON object with these keys, and nothing outside it:

- `purpose`: one sentence: what this screen is for.
- `eye_path`: the first four things your eye lands on, in order, each quoted.
- `main_point`: the one thing the screen most needs its person to know or do.
- `does_hierarchy_match`: true or false, and one sentence: does what draws the eye first match the main point?
- `primary_action`: the main thing to tap, quoted, or null if none stands out.
- `cut`: elements that could be removed, merged or moved elsewhere with no loss; each `{element, why}`.
- `confusing`: what is unclear, ambiguous or hard to read; each `{element, why}`.
- `defects`: up to eight visual defects, most serious first; each `{element, problem, kind, severity}`, where
  `kind` is one of hierarchy, spacing, alignment, typography, contrast, consistency, density,
  truncation, wording, affordance, and `severity` is 1 (polish), 2 (noticeable) or 3 (hurts use).
- `strengths`: up to three things that work well and should be kept.
- `score`: 1 to 10, how finished and well designed it feels.
- `top_change`: the one change that would raise the score most.

## Compare

You are comparing pictures of versions of the same screen of a phone app, each drawn 390 px wide and
shown whole, top to bottom. They are labelled with letters in no particular order; none is known to
be the current one. You know nothing else about the app. Judge only what you see, as a demanding
product designer would.

The screen's tasks, the things its person comes to it for:

{tasks}

Answer as one JSON object with these keys, and nothing outside it:

- `first_look`: for each version, the first thing your eye lands on, quoted: `{"A": "...", ...}`.
- `tasks`: for each task, for each version, how fast you could answer it from the picture: 1 at a
  glance, 2 after reading, 3 had to hunt or could not: `[{"task": "...", "A": 1, ...}]`.
- `ranking`: the versions from best to worst, as a list of letters.
- `why_first`: two sentences on why your first choice wins.
- `borrow`: anything a lower-ranked version does better that the winner should take; each `{from, what}`.
- `winner_defects`: up to three defects left in your first choice; each `{element, problem}`.
