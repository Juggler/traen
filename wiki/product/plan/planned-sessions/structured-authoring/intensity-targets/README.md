---
summary: A zone, percent or pace offset of the sport's own threshold; RPE when none is current.
intent: active
built: done
---

# Intensity targets

A work bout's intensity is exactly one of a zone, a percent or a pace offset, each of an anchor of the
session's own sport: threshold pace or run LTHR, FTP or bike LTHR, CSS. A zone suits steady work, a percent
intervals, an offset a swim pace band. The measure follows the work. Reps of about 3 min or
less, and any work above threshold, take power, pace or RPE, never heart rate; the audit notes it as
information, and nothing refuses it. Steady work at or below threshold takes power or pace; heart rate only
where those are unreliable or as a heat guardrail. A swim takes CSS pace or RPE. With no current anchor a bout
takes RPE only; nothing refuses a target on an anchor that is not current, and the audit warns only when it
is stale. An RPE beside a target is a feel cue, not a second target.

## Works when

- AC-1: WHEN a target names another sport's anchor, a zone its anchor's zone set lacks, or an RPE outside 1 to
  10 THEN the write is refused.
  verified: tests/traen/test_intensity_target_gates.py::test_each_gate_refuses_the_submission
- AC-2: WHEN an offset is of power or heart rate THEN the write is refused.
  verified: tests/traen/test_intensity_target_gates.py::test_an_offset_against_power_or_hr_is_refused
- AC-3: WHEN a percent lies outside its sport's bounds (bike 20 to 300, run 20 to 170, swim 20 to 150) THEN it
  is refused, with a hint when it reads like a fraction.
- AC-4: WHEN a target gives more than one mode THEN the session is refused where it is read.
