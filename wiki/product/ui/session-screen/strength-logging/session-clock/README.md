---
summary: "A stopwatch the server keeps, so a reload or a wrong phone clock keeps the time."
intent: active
built: done
---

# Session clock

Start session starts a stopwatch for the strength session, offered until the session is done. The server
stamps the moment and does the counting, so a reload, a lost connection, another device or a phone whose
clock is wrong all show the same time. Pressing start twice keeps the first press. The save that finishes the session stops the clock
and freezes its total, and the duration it proposes is the clock's whole minutes, kept within what the log
accepts. A clock left running by mistake, say overnight, can be discarded after a confirmation.

## Works when

- AC-1: WHEN the athlete presses start a second time THEN the clock keeps its first start.
  verified: tests/traen/app/test_rest_interactions.py::test_session_timer_start_stop_and_restore
- AC-2: WHEN the page reloads during a session THEN the app's read returns the running clock with its
  first start.
  verified: tests/traen/app/test_rest_interactions.py::test_session_timer_start_stop_and_restore
- AC-3: WHEN the clock is stopped twice THEN the second stop returns the same frozen total.
  verified: tests/traen/app/test_rest_interactions.py::test_session_timer_start_stop_and_restore
- AC-4: WHEN the session is already done THEN no Start session is offered.
  verified: web-tests
