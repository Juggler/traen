---
summary: "Every change to a session, newest first, with who made it, when and the reason given."
intent: active
built: done
depends_on: [revision-history]
---

# Changes to this session

Under the notes, a quiet row says how many changes the session has, the latest's day and who made it, and,
still folded, that change's reason in two lines. Opened, it lists the changes newest first: what each was
(created, changed, removed, or restored after a removal), who made it ("Your Claude", "Another assistant",
"Earlier in-app coach", "By hand", else "Other source"), the day and time on the athlete's calendar, and
the reason as plain text, its ids in words as on Plan's changes. A removal's reason drops the plan's
"(removed)"; empty, it shows none. The newest three show; earlier ones fold behind one control. No
changes, no row; a removed session opens as not in the plan.

## Works when

- AC-1: WHEN a session was written and then changed THEN its page lists both, newest first, each with
  who, the day and time in the athlete's zone, and the reason, the ids it cites in words.
  verified: tests/traen/pages/test_session_changes.py::test_the_page_lists_the_changes_newest_first_in_the_athletes_zone, tests/traen/pages/test_session_changes.py::test_a_reason_names_the_sessions_it_cites_in_words
- AC-2: WHEN a change was stored by a known author THEN it reads that author's label, and an author the
  screen cannot name reads "Other source".
  verified: tests/traen/pages/test_session_changes.py::test_each_stored_author_reads_its_label, tests/traen/pages/test_session_changes.py::test_a_session_with_one_revision_lists_one_change_and_an_unknown_author_reads_neutral
- AC-3: WHEN a session was removed and written again THEN it lists the removal without its "(removed)" and
  then the restore; a revert of a session still planned reads as a change.
  verified: tests/traen/pages/test_session_changes.py::test_a_session_removed_and_written_again_reads_removed_then_restored, tests/traen/pages/test_session_changes.py::test_a_session_changed_twice_then_reverted_lists_all_four
- AC-4: WHEN another athlete holds a session with the same id THEN none of their changes are listed.
  verified: tests/traen/pages/test_session_changes.py::test_another_athletes_revisions_of_the_same_id_never_appear
- AC-5: WHEN a new change is written, or the athlete's zone changes, after the page was stored THEN the
  next read shows it.
  verified: tests/traen/pages/test_session_changes.py::test_a_write_after_the_page_was_stored_rebuilds_it_with_the_new_change, tests/traen/pages/test_session_changes.py::test_the_stored_zone_is_read_and_a_new_zone_rebuilds_the_stored_page
- AC-6: WHEN a session was removed THEN its page answers that it is not in the plan.
  verified: tests/traen/pages/test_session_changes.py::test_a_removed_session_still_answers_404
