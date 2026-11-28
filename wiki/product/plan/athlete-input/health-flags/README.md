---
summary: Words naming illness, pain or low energy availability are flagged, as pointers to read the item.
intent: active
built: done
---

# Health flags

The read of the athlete's input flags their own words: comments, check-in answers, and a session report's
notes, fuelling note and stomach note. A health flag marks an illness or fever, pain or an injury, or a red
flag such as palpitations, fainting or a tight chest. An energy flag marks a sign of low energy availability:
a missed period, weight loss, persistent hunger, dizziness, always being cold, bone stress. Both
read English and Danish. A word negated in its own clause ("no fever", "pain-free") raises nothing, and nor
does training talk ("the pain cave"). A health word scored zero ("pain 0/10") raises nothing; an energy sign
has no zero-score rule. A flag points at an item to read, never a finding; none comes from wellness data.

## Open questions

- Should the flags come first in the athlete's input read? The owner's yes or no is open.

## Works when

- AC-1: WHEN the athlete's words name a health or energy sign, in English or Danish, THEN that flag names the
  words, and the other flag does not fire.
  verified: tests/traen/app/test_checkin_tools.py::test_each_flag_reads_the_athletes_words_in_either_language
- AC-2: WHEN the words negate the sign, score it zero, or are training talk THEN no flag is raised.
  verified: tests/traen/app/test_checkin_tools.py::test_negations_and_training_talk_raise_no_flag
- AC-3: WHEN a session report's notes negate a word and its stomach note names pain THEN the stomach note is
  still flagged.
  verified: tests/traen/app/test_checkin_tools.py::test_a_session_reports_fields_are_read_apart
