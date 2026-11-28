---
summary: "Skeletons while loading, designed empty states, and errors that offer a retry."
intent: active
built: partial
---

# Screen states

Every screen has designed states besides its full one. Loading shows a skeleton shaped like the screen,
never a spinner over a blank page; a spinner appears only in a working control or a pull to refresh.
Empty says what the screen will show and, where one exists, the action that fills it: "No plan yet" on
Today and the Calendar, a sentence in each Stats card's plot. A failed read on Today, Calendar,
Session, Stats or Profile says what failed and offers Try again; on Today
[the check-ins](../../today/check-in-answers/README.md) stay answerable beneath it. A failed activity
says only "not available"; the activity list shows no error. A shared button or step that cannot act stays focusable and says why. Long titles and
notes wrap without overlapping, and a screen with no fitting photo keeps its composition.

Lists: [UX-017](../../../../design-direction/evaluation/ux-requirements.md).

## Open questions

- Should an activity and the activity list say what failed and offer a retry, as the other screens do?

## Works when

- AC-1: WHEN an athlete with no plan yet signs in THEN Today says no training weeks are planned yet,
  never a blank page or endless loading.
  verified: tests/traen/e2e/test_dashboard_smoke.py::test_the_signed_out_and_empty_states_are_the_documented_ones
- AC-2: WHEN Today, the Calendar, a session, Stats or Profile fails to read THEN it says what failed and
  offers a retry, and the navigation stays.
