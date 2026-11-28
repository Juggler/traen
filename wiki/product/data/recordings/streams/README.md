---
summary: Second-by-second data, kept in 5-second steps; a pause stays a gap.
intent: active
built: done
---

# Streams

A recording's samples are kept as one stream per channel: heart rate, power, speed, cadence, altitude,
distance, running dynamics and gradient. They are stored in 5-second steps, each the mean of the seconds
the watch recorded.

A paused second is no reading, never a zero: a wholly paused step holds no heart rate, power, speed or
cadence, and distance holds still. A hole where the watch wrote nothing while its timer ran is empty but
for distance, which holds still and so ends short by the travel never recorded. A heart rate of 0 is
never a reading. Gradient is derived from altitude over about 100 m of travel, and never across a hole.

Every read of a stream says which channels it carries, which were derived and which the recording never
had, so "no power meter" never reads as "no power".

## Works when

- AC-1: WHEN the watch was paused THEN the paused seconds hold no heart rate, power, speed or cadence in
  the stream, never a zero.
  verified: tests/traen/transformers/test_stream_builder.py::test_a_pause_second_carries_no_reading_in_the_stream
- AC-2: WHEN a recording has no power meter THEN its stream says power is not carried and holds no power
  series.
  verified: tests/traen/transformers/test_stream_builder.py::test_coverage_names_a_channel_not_carried_and_never_serves_a_zero_series
