---
summary: Several readings of the words must agree; a contested set goes to the athlete to pick.
intent: active
built: done
---

# Parse agreement

The model reads the athlete's words three times. The readings are compared on what the athlete wrote:
the structure, and the times, send-offs and rests they stated. The reading most of them share wins, and
a tie goes to the first, the same on every run. How a set is classified, such as work or technique, is a
majority vote and never becomes a question.

A set the readings split on, in a number the athlete wrote, goes to the athlete with each reading in
words to pick from, and the report waits as a draft until they answer. If every reading fails, one more
call is made rather than lose the words; a parse that still cannot be read gives the athlete their text
back to reword. The report records how far its readings agreed. A change to this rule is first replayed
on recorded readings.

## Works when

- AC-1: WHEN two of three readings agree THEN that reading wins and the report records it was not
  unanimous.
  verified: tests/traen/llm/test_swim_parse.py::test_disagreement_is_scored_and_the_modal_reading_wins
- AC-2: WHEN the readings split on a number the athlete wrote THEN that set goes to the athlete with both
  readings, and the report is not accepted on its own.
  verified: tests/traen/llm/test_swim_parse.py::test_disagreement_localises_to_the_contested_set_and_blocks_auto_accept
- AC-3: WHEN the readings differ only in how a set is classified THEN nothing is asked.
  verified: tests/traen/llm/test_swim_parse.py::test_classification_trivia_never_becomes_a_question
- AC-4: WHEN no reading has a majority THEN the first one stands.
  verified: tests/traen/llm/test_swim_parse.py::test_a_three_way_split_returns_the_first_sample
- AC-5: WHEN every reading fails THEN one more call is made rather than lose the athlete's words.
  verified: tests/traen/llm/test_swim_parse.py::test_all_samples_failing_escalates_rather_than_losing_the_log
