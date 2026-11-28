---
summary: A value the athlete states enters as evidence; how far it counts depends on what backs it.
intent: active
built: done
depends_on: [threshold-estimation, threshold-tests]
---

# Declared thresholds

The athlete's Claude, through the plugin, or the operator records a value the athlete states. It enters as
one more piece of evidence, never as an override, in one of three tiers:

- **A bare number** ("my FTP is 250") is provisional and never sets zones or load.
- **A protocol result**, naming the test that was run, sets zones: the protocol is known, the conduct is the
  athlete's word.
- **A reviewed result** names the recording too; traen recomputes it and refuses a value that disagrees.

LTHR enters only reviewed, from a recording with a paired heart-rate sensor: a typed heart rate is refused. Values are taken in
the athlete's own form (4:15/km, 1:35/100m) and refused outside the anchor's plausible range; CSS is never
slower than 2:02/100m. A lab test still outranks a declared result.

## Works when

- AC-1: WHEN a value is declared without its protocol THEN it is provisional and sets no zones.
  verified: tests/traen/analytics/threshold_state/test_declare_protocol.py::test_bare_declaration_is_unchanged_and_still_unusable
- AC-2: WHEN an LTHR is typed in, even with its protocol named THEN it is refused and nothing is stored.
  verified: tests/traen/analytics/threshold_state/test_declare_protocol.py::test_a_typed_in_lthr_is_refused_even_with_the_protocol_named
- AC-3: WHEN a declaration is backdated past its freshness band THEN it reads stale and is not selected.
  verified: tests/traen/app/test_toolkit_threshold_surface.py::test_a_declaration_that_lands_stale_is_not_selected
