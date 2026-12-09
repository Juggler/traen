"""Constants for the plan audit.

The running spike's thresholds were transcribed from the project's own load-management
skill (LM below), the doctrine the in-app coaching agents were held to. The skills were
deleted with those agents on 2026-10-29 (the final-design cleanup, decision D3), so the
constant's comment carries the sentence it was transcribed from — the reason survives the
source. Git keeps the skill itself
(``git show 7add7cbe:.claude/skills/load-management/SKILL.md``). The section builders'
other doctrine thresholds fed only flags the published audit never served, and left with
them (WP30 step 6).

Every flag is ADVISORY (severity info/warning): a review prompt for whoever writes the
plan, never an injury prediction and never a hard gate.
``tests/traen/test_audit_constants.py`` pins each number, so changing one is a doctrine
decision made on purpose: change its quoted reason with it.
"""

from __future__ import annotations

from typing import Literal

# ─── Ramp (planned week vs history) ──────────────────────────────────────────

# There is deliberately NO planned-week : 28-day-average ratio here. That is the
# acute:chronic workload ratio under another name, and it lacks causal support
# and is statistically flawed (Impellizzeri et al. 2020, 2021). The 28-day
# average stays in the ramp section as a number, never as a ratio or a flag.

# LM running-specific single-session spike rule, vs longest run in the prior
# 30 days: Frandsen's > 10 % and > 100 % edges (E-S07: the edges and their inclusivity are
# the source's: > 10 to <= 30 %, > 30 to <= 100 %, > 100 %). The source measured recorded
# distance; a plan carries duration, so the flag compares on the basis
# ``LONG_RUN_SPIKE_BASIS`` names: minutes (the repo's proxy; it under-reads a run faster than
# its reference), or the planned run's estimated distance (``forecast.distance``) against the
# recorded distance (E-S210), compared unrounded. Every message names its basis and prints the
# other beside it. Contextual review, not diagnostic cutoffs.
# One warning tier from > 10 % to <= 100 % (science pre-review R1 item 9): the small spike's
# injury-rate ratio is 1.64 (95 % CI 1.31-2.05) and the moderate's 1.52 (1.16-2.00), so the
# source shows no gradient between them; LM's "> 30% High" split is gone. Over 100 % stays
# its own tier (2.28x). LM's directive with it ("redesign by default or explicitly justify
# context") is unsourced and left the message (D176); each tier's message now says what the
# source measured instead. "In running, single-session long-run spikes predict injury
# better than weekly ACWR (Frandsen et al. 2025)": the evidence covers running only, so the
# rule covers running only. For a week after today the reference is projected: the
# authored planned runs after today count as if done (E-S137, D175). With no run in the
# last 30 days the source's reference is undefined: the longest planned run gets an info
# saying so, never a comparison against an older, longer run, which after a break reads a
# spike low (R1 item 9; a heuristic).
LONG_RUN_SPIKE_SMALL = 1.10
LONG_RUN_SPIKE_SEVERE = 2.00

#: The basis the running spike's flag compares on (WORKLOG D229): ``minutes`` until a measurement on
#: the athlete's planned-and-done runs (``traen db spike-agreement``) shows the estimated-distance spike
#: agrees with the recorded-distance spike (E-S07's construct) at least as often as the minutes spike
#: does (E-S210); then ``distance``. With no distance on either side the flag compares minutes and says
#: why. The session write's dose prints this basis first.
SpikeBasis = Literal["minutes", "distance"]
LONG_RUN_SPIKE_BASIS: SpikeBasis = "minutes"

# Below this 28-day weekly-average minutes for a sport, the week is a return
# from a break; the audit says so in a note. The spike rule still runs: a
# return is when a single long run is most likely to be a spike. AN UNSOURCED
# HEURISTIC: no source sets the 30 minutes. For a week after today the note reads
# the executed 28 days ending today, never a projected average (E-S137, D175).
MIN_BASELINE_WEEKLY_MINUTES = 30.0

# ─── Recovery shape ───────────────────────────────────────────────────────────

# VO2-type workout_type values per sport (prescription Literals): what the recovery
# section's `vo2_count_total` counts by label.
VO2_TYPES: dict[str, frozenset[str]] = {
    "run": frozenset({"vo2max"}),
    "bike": frozenset({"vo2max"}),
    "swim": frozenset({"vo2_aerobic_power"}),
}

# ─── Approximation ────────────────────────────────────────────────────────────

#: Above this share of a week's (or a session's) endurance minutes resolved by the RPE or
#: open fallback, or not resolvable at all, the distribution section's confidence is "low"
#: and the prescription analysis does not check the session's workout_type. AN UNSOURCED
#: HEURISTIC: no source sets the 15 %.
FALLBACK_BUDGET = 0.15

# ─── Zone-schema plumbing ─────────────────────────────────────────────────────

# The 3-zone rollup (low / mid / high per zone) lives in the one intensity table,
# traen/intensity_domains.py (session stimulus W4a), which the band reader reads
# too. Bike Z4 stays MID there, sweet spot included (issue #227): 90 % FTP is not
# above-threshold time.

# intensity_of -> (sport, metric) zone-schema key (matches to_resolver_dict keys).
METRIC_FOR_OF: dict[str, tuple[str, str]] = {
    "ftp": ("bike", "power"),
    "lthr_bike": ("bike", "heart_rate"),
    "lthr_run": ("run", "heart_rate"),
    "threshold_pace": ("run", "pace"),
    "css": ("swim", "pace"),
}

# Zone schema used to band an RPE/open-derived intensity fraction, per sport.
DEFAULT_REFERENCE_FOR_SPORT: dict[str, tuple[str, str]] = {
    "run": ("run", "pace"),
    "bike": ("bike", "power"),
    "swim": ("swim", "pace"),
}

# ─── Vocabularies the sections share ─────────────────────────────────────────

#: The endurance sports, the ones the anchor and distribution sections and the ramp's baselines read.
ENDURANCE_SPORTS = ("run", "bike", "swim")
#: Intents whose looseness is inherent, not an authoring gap (the distribution and the
#: prescription analysis read them alike).
LOOSE_INTENTS = ("recovery", "warmup", "cooldown", "technique")
