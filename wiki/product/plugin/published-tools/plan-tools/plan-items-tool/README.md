---
summary: "Plan items whole, by id or by kind, each exactly as put_plan_items takes it back."
intent: active
built: done
---

# plan_items

Returns plan items whole, named by their ids or by a kind, optionally of one status: each one's full
content as text and its revision token. An id that names no item of the athlete's is left out. Claude
edits the text and sends it back with its token. A long kind comes a hundred items a page, and the
answer names the next page. An edit starts here, also after a revert, which hands
out no token, so nothing is rewritten from recall.

## Works when

- AC-1: WHEN an answer is sent back unedited THEN nothing changes.
  verified: tests/traen/app/test_plan_item_tools.py::test_every_kind_read_and_written_back_as_it_came_is_unchanged
- AC-2: WHEN an id is another athlete's THEN it is not found.
  verified: tests/traen/app/test_plan_tool_trails.py::test_plan_items_of_another_athlete_are_not_found
- AC-3: WHEN a kind holds more than a page THEN the answer names the next, and every item is read once.
  verified: tests/traen/app/test_plan_read_bounds.py::test_a_kind_past_one_page_names_the_next
