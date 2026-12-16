"""Canonical protocol identifiers carried by structured test sessions.

**This is the registry.** A session's ``prescription.general_info.test_protocol_id``
is validated against these Literals, and every write (``put_sessions``) is fail-closed
on them — so a protocol id absent from here cannot be authored into a plan at all,
whatever any other table or document says about it. A stored session is validated
against them on load too, so an id leaves only when no stored session names it (the
two durability ids, retired in WP42 when none did).

That is not hypothetical. Gap 4 added six per-trial ids to
``capability/derive.PROTOCOL_ANCHOR``, documented them in the then-served
``zones-and-testing`` skill, and made ``curve.py``'s ``route_to_evidence`` instruct
the coach to prescribe them — while none of them was here. Every session naming one
was rejected at write time, so the multi-trial route the capability profile calls
"built" could not be prescribed. Gap 6 added them, because that route is its only
path to a measured (rather than literature-derived) measurement error.

``test_every_protocol_table_names_only_authorable_ids`` now fails the suite if
``DECLARABLE_TEST_PROTOCOLS``, ``PROTOCOL_EXTRACTION_RULES`` or the other
protocol tables it lists name an id that is not here (``PROTOCOL_ANCHOR`` left
with the capability ledger in WP30).

**Per-trial vs bare ids.** The multi-trial batteries carry one id PER TRIAL because
promotion is per-anchor: a shared id would promote the best 5-minute window of a
3-minute trial day — the trial plus cool-down — as a test result, and three trials
in one session land in three prior-work buckets that are never pooled. The bare
``cp_multi_trial`` / ``cs_multi_trial`` ids are retained for the single-session
hand determination, which is declare-only and produces no modelled curve — and,
since #148, they are also the ids a COMPLETE battery is reviewed and declared
under (``BATTERY_TRIALS`` says which per-trial ids compose each one).
"""

from typing import Literal

BikeTestProtocolId = Literal[
    "ftp_20min",
    "ftp_ramp",
    # Per-trial, one session per trial, 48 h apart, inside a 7-10 day window.
    # These are the extractable ones — the anchors match PeakEffort's windows.
    "cp_multi_trial_3min",
    "cp_multi_trial_5min",
    "cp_multi_trial_12min",
    # Declare-only: the single-session 12+7+3 variant and the 3-minute all-out.
    "cp_multi_trial",
    "cp_3min_allout",
    "lt1_power_talk",
    "lt1_power_dfa",
    "hr_max_cycling_ramp",
]

RunTestProtocolId = Literal[
    "threshold_pace_30min",
    "threshold_pace_20min",
    # Per-trial. 1000/1609/3000 m are the distances the transformer extracts;
    # 1200 m, 1500 m and 3600 m produce no anchor and therefore no observation.
    "cs_multi_trial_1000m",
    "cs_multi_trial_1609m",
    "cs_multi_trial_3000m",
    # Declare-only: a two-trial hand determination.
    "cs_multi_trial",
    "lt1_pace_talk",
    "lt1_pace_dfa",
    "hr_max_running_hill",
]

SwimTestProtocolId = Literal[
    "css_400_200",
    "lt1_swim_step",
]

# Protocols whose LATER stages are conditional on a stop criterion the protocol
# itself states. The athlete climbs the ladder until the criterion fires and then
# stops — so the stages above that point were never prescribed unconditionally,
# and an adherence comparator must not report them as missed reps (issue #263).
#
# Membership is a fact about the protocol, quoted from the retired
# `zones-and-testing` skill (`references/testing/protocols/`), not a judgement
# about how the session went:
#
#   lt1_power_talk / lt1_pace_talk — "Stop when athlete reaches the Equivocal stage."
#                                     (Which stage is LT1, and how to declare it:
#                                     ``threshold_state.config.TALK_TEST_RULE``, D254.)
#   lt1_power_dfa / lt1_pace_dfa   — "Continue until DFA alpha1 drops clearly and
#                                     consistently below 0.75."
#   ftp_ramp                       — "Continue to failure."
#   hr_max_cycling_ramp            — "Continue until the athlete cannot maintain
#                                     >=60 rpm despite maximal effort."
#   hr_max_running_hill            — "Rep 4 (optional). ... Only needed if HR was
#                                     still climbing at the end of Rep 3."
#
# `lt1_swim_step` is deliberately ABSENT: its 7x200 m ladder states no stop
# criterion, every rep is prescribed, and a swimmer who stopped at rep 4 really
# did leave three prescribed reps undone. That absence is what keeps this from
# being a blanket exemption for declared tests.
CRITERION_TERMINATED_TEST_PROTOCOLS: frozenset[str] = frozenset(
    {
        "lt1_power_talk",
        "lt1_power_dfa",
        "lt1_pace_talk",
        "lt1_pace_dfa",
        "ftp_ramp",
        "hr_max_cycling_ramp",
        "hr_max_running_hill",
    }
)


# The multi-trial batteries (#148): which per-trial ids compose which battery-
# level id, and the spacing the per-trial comments above state. A battery is
# REVIEWED (``threshold_state/output_review.review_battery``) from exactly this
# set of trial sessions — one activity per trial, each trial at least
# ``BATTERY_MIN_TRIAL_SEPARATION_HOURS`` after the previous one, the whole set
# inside ``BATTERY_MAX_SPAN_DAYS`` — and refused otherwise. The protocol reference
# (``b5ff3d60:.claude/skills/zones-and-testing/references/testing/protocols/{cp_wprime,cs_dprime}.md``)
# said the same: "minimum 48 h apart and all within a 7-10 day window". The
# 7-day lower end of that window is scheduling guidance (spread the trials);
# the 48 h floor is what separates them, and the 10-day ceiling is what keeps
# fitness from moving between them — those two are the facts a review can hold
# a set of dates to.
BATTERY_TRIALS: dict[str, tuple[str, ...]] = {
    "cp_multi_trial": ("cp_multi_trial_3min", "cp_multi_trial_5min", "cp_multi_trial_12min"),
    "cs_multi_trial": ("cs_multi_trial_1000m", "cs_multi_trial_1609m", "cs_multi_trial_3000m"),
}
BATTERY_MIN_TRIAL_SEPARATION_HOURS = 48
BATTERY_MAX_SPAN_DAYS = 10
