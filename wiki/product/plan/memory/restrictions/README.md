---
summary: A rule that holds training back, agreed with the athlete, with who set it and what lifts it.
intent: active
built: done
---

# Restrictions

A restriction is a rule that holds training back until lifted. It states its limit, the sports it covers,
who set it, why, a review date, what lifts it, what it protects and what a missing report means; any of
them may say "not stated". It limits nothing outside the sports and limit it names; sports "not stated"
means neither all nor none, so Claude asks. It is written, changed or ended only once the athlete agrees.
A gate decides one step and lifts no rule by itself.

## Works when

- AC-1: WHEN a restriction is past its review date THEN it is raised before planning around it, to renew,
  narrow or lift it; unanswered, it stays in force and is raised again.
- AC-2: WHEN a rule is a clinician's limit on what or how much the athlete may train THEN it is loosened or ended
  only on the clinician's word or the condition they gave.
- AC-3: WHEN its missing report says "not stated" THEN Claude asks, and no default is applied.
- AC-4: WHEN who set it is not stated THEN Claude asks before loosening it.
- AC-5: WHEN a rule is no such limit, a clinician's cue included, THEN it ends on the athlete's word.
