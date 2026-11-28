---
summary: Completes a vague description to meet the totals the athlete stated.
intent: active
built: done
---

# Swim fill

"Lots of 25s flat out, easy for the rest; 1800 m in an hour" leaves numbers open. The parse invents
none; fixed rules fill them. A count word takes few 4, some 8,
many 16. Parts with neither distance nor time share what is left of a stated distance in whole lengths,
weighted by that table, a part with no word as some; else the easiest word-counted set takes it, as the
total outranks the table.

A missing time comes from the effort word against CSS, never past a send-off; a max effort with no
stated rest rests twice its swim. Against a stated total time, the easy parts speed up together, at most
to the top of the easiest swim zone; time left over is breaks if breaks were mentioned, else dead time.
Stated numbers never move, every filled one is marked, a written-out swim is untouched.

## Open questions

- Should a count word take the planned session's count, where the plan has one, before the table?
- The effort table puts easy swimming at two-thirds of CSS speed, slower than some athletes swim easy.
  Should it be calibrated?
- Does a typed swim's total time mean the whole session, or the swimming in it?

## Works when

- AC-1: WHEN a count is left to "few", "some" or "many" THEN it becomes 4, 8 or 16, marked as estimated.
  verified: tests/traen/analytics/test_swim_fill.py::test_a_count_left_to_a_word_comes_from_one_table
- AC-2: WHEN a count word meets a stated total distance THEN the total decides the count.
  verified: tests/traen/analytics/test_swim_fill.py::test_a_lone_word_count_takes_what_the_stated_distance_leaves
- AC-3: WHEN a vague swim states a distance and a time THEN the filled sets meet both.
  verified: tests/traen/analytics/test_swim_fill.py::test_a_vague_swim_meets_both_stated_totals
- AC-4: WHEN the fill runs THEN no number the athlete stated moves.
  verified: tests/traen/analytics/test_swim_fill.py::test_the_stated_numbers_never_move
- AC-5: WHEN the fill runs THEN exactly the numbers it changed are marked as estimated.
  verified: tests/traen/analytics/test_swim_fill.py::test_what_changed_is_exactly_what_is_marked
- AC-6: WHEN a swim is written out in full THEN it is returned unchanged.
  verified: tests/traen/analytics/test_swim_fill.py::test_a_written_out_swim_is_returned_as_it_came
