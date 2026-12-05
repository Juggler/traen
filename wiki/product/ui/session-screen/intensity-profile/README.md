---
summary: "The session's shape by each step's duration and intensity; a step that cannot be resolved says so."
intent: active
built: done
---

# Intensity profile

Each step of a planned session is a segment as wide as it lasts and as tall as its intensity, on the
Session screen. A step with a target wears its zone's colour, the rest grey, the threshold a dashed line behind. A session of one step without a target has none: it would only repeat the step.

It never invents a shape. A step with no target is lightly hatched. A percent or zone target is drawn at
its own height before the athlete has the threshold ("98% FTP" at 0.98). One with no height of its own (an
offset such as "CSS +5 s/100 m" without a CSS) is dotted and drawn low. A step with no duration takes a
fixed share, outlined and labelled with its distance or "Open". A key above names each once. Figures sit
under the marks, the main set's in the row above.

Lists: [FEAT-005](../../../../design-direction/evaluation/feature-inventory.md),
[UX-006](../../../../design-direction/evaluation/ux-requirements.md).

## Works when

- AC-1: WHEN a step's target is a percent of a threshold the athlete has not got THEN it is drawn at its
  own height ("98% FTP" at 0.98) and the target stays relative.
  verified: tests/traen/pages/dashboard/test_step_targets.py::test_no_thresholds_at_all_leaves_every_target_relative
- AC-2: WHEN a step's target has no height of its own, such as an offset from a CSS the athlete has not got
  THEN it is dotted and drawn low.
- AC-3: WHEN a step has no duration THEN it takes a fixed share, outlined, labelled by its distance or as
  open.
- AC-4: WHEN a session is one step without a target THEN the card draws no profile.
- AC-5: WHEN a step has a target THEN it wears the colour of the zone that target falls in, from the
  athlete's zone tables, else the defaults.
  verified: tests/traen/pages/dashboard/test_step_targets.py::test_sweet_spot_profile_follows_the_block
