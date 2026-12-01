---
summary: Measures whether Claude understands traen's tool text and finds the right data with few calls.
intent: active
built: done
depends_on: [published-tools, skills]
---

# Tool-text clarity

Three measures, none of which gates anything (WORKLOG D204). The text quiz gives two fresh models only
the text traen publishes and about 20 questions with known answers; a question every model misses, with
the words it quoted, names a passage that misleads. The data quiz asks a Claude model five real
questions about the athlete's own training over the read tools and scores its answer against one built
from the stored data, with the calls it made beside an ideal path. The weekly call report reads the call
record for failed calls, retries, reads skipped before a write, repeats and unused tools. The
[hard tier](hard-tier/README.md) asks harder analysis questions and sorts what stops an answer.

## Open questions

- Does a question the quiz flags match confusion in real use? The weekly report is the check.

## Works when

- AC-1: WHEN the text moves under a question THEN the question is reported stale and not asked.
  verified: tests/traen/eval/test_tool_text_quiz.py::test_a_question_the_text_moved_under_is_stale
- AC-2: WHEN every arm misses a question THEN its passage ranks first as misleading.
  verified: tests/traen/eval/test_tool_text_quiz.py::test_the_passages_rank_misleading_first_then_needs_detail
- AC-3: WHEN a data task runs THEN the verdict is the answer and the call path stands beside it.
  verified: tests/traen/eval/test_data_quiz.py::test_the_verdict_is_the_answer_and_the_path_stands_beside_it
- AC-4: WHEN the expected answers are built THEN they come from the stored rows, not a tool.
  verified: tests/traen/eval/test_data_quiz.py::test_the_expected_answers_are_read_from_the_stored_rows
- AC-5: WHEN the weekly report prints THEN it holds counts only, never a call's time.
  verified: tests/traen/scripts/test_tool_call_census.py::test_the_markdown_report_prints_structure_and_counts_never_a_time
