---
summary: "The session's shape by each step's duration and intensity; a step that cannot be resolved says so."
intent: active
built: done
---

# Intensity profile

Each step of a planned session is a segment as wide as it lasts and as tall as its intensity, so the
shape reads at a glance, on the Session screen (Today shows none since D161). The main effort is in ink,
the rest in grey, the threshold a dashed line behind.

It never invents a shape. A step with no target is hatched. A percent or zone target is drawn at its own
height before the athlete has the threshold ("98% FTP" at 0.98). One with no height of its own (an offset
such as "CSS +5 s/100 m" without a CSS, or a zone the table lacks) is dotted and drawn low. A step with no
duration (an open step, or a
distance with no pace to time it) takes a fixed share, outlined and labelled with its distance or "Open".
A key above names each of these once.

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
