# Activity File (FIT SDK)

- **Citation:** Garmin, n.d. Activity File. FIT SDK. https://developer.garmin.com/fit/articles/file-types/activity.html
- **Type:** method definition (file format)
- **Population:** n/a
- **Access:** web page; **File:** none
- **Read:** 2026-11-28, sport-science-reviewer, fetch summary with quotes

## Key findings

"Start Time, Total Elapsed Time, Total Timer Time, and Timestamp are required fields for all summary messages."
"Lap messages should be sequential and non-overlapping", and their elapsed time and distance sum to the session's.
Lengths are summary messages, several per lap. In summary-last files the summary is written at the end of its
interval.

## Limits

Defines neither elapsed nor timer time (the Suunto note does: elapsed includes pauses).

## Used by

E-S157
