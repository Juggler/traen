---
summary: The season's shape (goal races, phases, volume) that every week is planned inside.
intent: proposed
built: none
---

# Macroplan

A season has goal races, phases that lead to them, and a volume each phase aims for. Weeks and sessions are
planned inside that shape. The plan store keeps goals, phases and weeks as items, and the
[Plan screen](../../ui/plan-screen/README.md) shows them; the athlete's Claude reads and writes them
through plan_brief, plan_items and put_plan_items (WORKLOG D84, D121).

An older season plan's row is still stored, dormant: nothing reads or writes it since plan-store package 5
(WORKLOG D166, D169). Its profile values, sport-closing windows and injuries were carried over once into
facts and episodes, which the Profile and the commitment filter read. Key-session links, week notes, week
structure and readiness rules stay on the weeks; the Calendar shows a stored week note.

## Open questions

- Where does the macroplan live: in traen, in the athlete's notes, or both?
- Who changes it, and what must hold before a change is accepted?
- The dormant season row: drop it after a verified export (the owner's call, D4)?
- Does the macroplan get children (goal races, phases, availability) now, or only once these answers are in?

## Works when

None yet: the open questions come first.
