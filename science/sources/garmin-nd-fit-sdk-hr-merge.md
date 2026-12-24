# Garmin's FIT SDK: merging stored strap heart rate into the record messages

- **Citation:** Garmin, undated (read 2026). `hr_mesg_utils.py`, fit-python-sdk.
- **Type:** method definition
- **Population:** n/a
- **Access:** open source (Garmin's FIT SDK licence); **File:** none
- **Read:** 2026-12-23, sport-science-reviewer, the source file

## Key findings
- Each `hr` message's 12-bit event times are unpacked and counted on; a `record`'s heart rate is the rounded mean of the
  `filtered_bpm` of the beats in its span, carried over gaps of up to 5 seconds.
- No beat is judged: the module checks no signal quality.

## Limits
How the vendor merges the beats, not how well the strap measured them.

## Used by
E-S285
