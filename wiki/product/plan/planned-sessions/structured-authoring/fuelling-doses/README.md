---
summary: Carbohydrate, fluid and sodium per hour as numbers; prose keeps only the qualitative part.
intent: active
built: done
---

# Fuelling doses

A run, ride or swim may carry a fuelling plan beside its structure. It states carbohydrate in grams, fluid in
millilitres and sodium in milligrams, each per hour and never as a session total. Each dose is a range: a
point, at least, or up to. At least one dose is given, since notes alone assert nothing. It is the dose during
the session only: no meal before it, daily intake or recovery nutrition. Prose keeps the qualitative half:
when to start, which products, the timing. Each dose has a loose ceiling, a typo guard and not physiology: it
catches only a gross total. After the session the intake the athlete records is shown beside
the dose and never scored.

## Open questions

- A check for a run, ride or swim of 150 minutes or more with no fuelling declared exists and has no reader.
  Should it join the audit?

## Works when

- AC-1: WHEN a run, ride or swim states a quantified fuelling rate in a description THEN the write is
  refused, and the same dose as a fuelling plan passes.
  verified: tests/traen/plan/test_fuelling_prescription.py::test_hard_gate_refuses_the_dose_in_prose_and_passes_the_structured_form
- AC-2: WHEN a fuelling plan holds no dose THEN it is refused.
- AC-3: WHEN a strength or other session states a dose in prose THEN it is not refused, since it has no
  fuelling plan to move the dose to.
  verified: tests/traen/plan/test_fuelling_prescription.py::test_hard_gate_does_not_refuse_sports_with_no_structured_home
