"""The plan audit — advisory, never a gate.

One assembler over a set of section builders (ramp, distribution, prescription, spacing,
recovery, anchors): ``dated.py``, THE audit since the MCP pivot (WP3b), served by
``plan_audit``. It audits the ISO weeks holding a date range, reads the stored
sessions with a draft laid over them (``traen.coach.draft``), needs no season plan, serves
the computed numbers and four flags (``models.FlagCode``: the running spike, a
workout_type its structure contradicts, heart rate on short reps or above threshold,
targets on a stale anchor), and runs ``plan_validate``'s session checks. It serves no copy
of the doctrine's thresholds (D4), and since WP30 step 6 the section builders raise no
other flag. (The week audit the in-app agents read — one ISO week against the season plan,
with stated acceptances — went in the 2026-10 cleanup.)

(The availability builder, which scored a week against the athlete's own declared hours and
so returned no flag, went with the season plan's budget in WP29 step 6c, issue #259.)
"""
