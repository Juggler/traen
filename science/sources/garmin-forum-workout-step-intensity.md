# What are the new WorkoutStep Intensity types? (Garmin FIT SDK forum)

- **Citation:** Garmin developer forum, FIT SDK discussion 244073. https://forums.garmin.com/developer/fit-sdk/f/discussion/244073/what-are-the-new-workoutstep-intensity-types
- **Type:** practitioner (vendor staff answer)
- **Population:** n/a
- **Access:** web page; **File:** none
- **Read:** 2026-11-23, sport-science-reviewer, thread read via fetch summary

## Key findings
The documented enum was active 0, rest 1, warmup 2, cooldown 3. Daily Suggested Workouts wrote 4 and 5; FIT staff named 4 recovery, 5 interval, 6 other and promised them in the next SDK. A related thread reports the device labels Warm Up, Go, Recover, Cool Down, Rest, Other.

## Limits
Forum, not the Profile.xlsx; says nothing on how a single or easy "active" step should be read; this is the workout_step enum, not the activity file's `split` message enum that `fit_parser.STEP_SPLIT_TYPES` reads.

## Used by
E-S122
