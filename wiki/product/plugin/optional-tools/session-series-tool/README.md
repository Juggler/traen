---
summary: "Unpublished; stream channels over a window, resampled and optionally smoothed."
intent: proposed
built: partial
---

# session_series

Returns a recording's channels (heart rate, power, speed, cadence and others) over a window of segments
or a span in seconds: the time points, each channel's values with a gap left empty, and the segment
markers. Claude chooses the step, a multiple of 5 seconds, and an optional centred smoothing.

A request over 2,400 values is refused with the smallest step that fits; nothing is thinned or cut. A
channel the recording does not carry is listed as such, never sent as zeros.

## Open questions

- Publish it, as one of the four deeper session reads? It would let Claude read a session's shape point by
  point.

## Works when

- AC-1: WHEN a request would return more than 2,400 values THEN it is refused rather than thinned.
  verified: tests/traen/app/test_session_toolkit_tools.py::test_the_series_bound_reaches_the_caller_as_a_refusal
