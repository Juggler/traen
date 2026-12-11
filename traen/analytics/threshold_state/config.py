from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, get_args

from traen.analytics.threshold_state.models import AnchorId, AnchorSport, CandidateSourceType
from traen.plan.test_protocols import (
    BATTERY_MAX_SPAN_DAYS,
    BATTERY_MIN_TRIAL_SEPARATION_HOURS,
    BATTERY_TRIALS,
    BikeTestProtocolId,
    RunTestProtocolId,
    SwimTestProtocolId,
)

# Source-tier ranking — lower number = higher trust
SOURCE_TIER: dict[CandidateSourceType, int] = {
    CandidateSourceType.LAB_TEST: 1,
    CandidateSourceType.PROTOCOL_TEST: 2,
    CandidateSourceType.RACE_DERIVED: 3,
    CandidateSourceType.WORKOUT_DERIVED: 4,
    CandidateSourceType.SUBMAX_MODEL: 5,
    CandidateSourceType.VENDOR_ESTIMATE: 6,
    CandidateSourceType.MANUAL_ENTRY: 7,
}

# Per-anchor staleness bands in days: (fresh_max, aging_max, stale_max)
# stale_max=None means the anchor never progresses to very_stale.
# Sized to a realistic retest cadence (about one test per block), not to how fast
# fitness could move: a stale candidate drops out of the default selection, so
# aging_max is when an untested anchor stops setting zones. An engineering choice (E-S16).
# The LT1 rows share the upper anchors' bands (WORKLOG D252): LT1 power rose as much as LT2
# power in eleven weeks of training (E-S245, superseding E-S16's "LT1 moves slower").
STALENESS_BANDS: dict[AnchorId, tuple[int, int, int | None]] = {
    AnchorId.FTP: (42, 98, 168),
    AnchorId.CRITICAL_POWER: (42, 98, 168),
    AnchorId.W_PRIME: (42, 98, 168),
    AnchorId.LT1_POWER: (42, 98, 168),
    AnchorId.THRESHOLD_PACE: (42, 98, 168),
    AnchorId.CRITICAL_SPEED: (42, 98, 168),
    AnchorId.D_PRIME: (42, 98, 168),
    AnchorId.LT1_PACE: (42, 98, 168),
    AnchorId.CSS: (42, 98, 168),
    AnchorId.LT1_PACE_SWIM: (42, 98, 168),
    AnchorId.LTHR_CYCLING: (182, 365, None),
    AnchorId.LTHR_RUNNING: (182, 365, None),
    AnchorId.HR_MAX_CYCLING: (180, 365, None),
    AnchorId.HR_MAX_RUNNING: (180, 365, None),
}

#: The retest a due anchor is named with when its own protocol cannot measure it again (WORKLOG D252):
#: an anchor whose selected result names no protocol (a carried-over row) or one that does not
#: resolve it. Each is a protocol of
#: ``DECLARABLE_TEST_PROTOCOLS`` that resolves the anchor (held at import, below), so one test
#: that resolves two due anchors (``threshold_pace_30min``: threshold_pace and lthr_run) is one
#: action (``actions.merge_due_retests``).
RETEST_PROTOCOLS: dict[AnchorId, str] = {
    AnchorId.FTP: "ftp_20min",
    AnchorId.CRITICAL_POWER: "cp_multi_trial",
    AnchorId.W_PRIME: "cp_multi_trial",
    AnchorId.LTHR_CYCLING: "ftp_20min",
    AnchorId.HR_MAX_CYCLING: "hr_max_cycling_ramp",
    AnchorId.LT1_POWER: "lt1_power_talk",
    AnchorId.THRESHOLD_PACE: "threshold_pace_30min",
    AnchorId.CRITICAL_SPEED: "cs_multi_trial",
    AnchorId.D_PRIME: "cs_multi_trial",
    AnchorId.LTHR_RUNNING: "threshold_pace_30min",
    AnchorId.HR_MAX_RUNNING: "hr_max_running_hill",
    AnchorId.LT1_PACE: "lt1_pace_talk",
    AnchorId.CSS: "css_400_200",
    AnchorId.LT1_PACE_SWIM: "lt1_swim_step",
}

#: The days before a selected anchor with nothing newer leaves the 365-day candidate lookback
#: (``horizon.LOOKBACK_DAYS``) in which its retest says so (WORKLOG D252). A 2026-03-10 result
#: leaves on 2027-03-11, so its notice runs 2027-02-09 to 2027-03-10. An engineering choice (E-S248).
LOOKBACK_NOTICE_DAYS = 30

# Disagreement-severity thresholds — for power / speed / pace anchors (fractional); engineering choices (E-S16)
DISAGREEMENT_BANDS_PERCENT: dict[str, float] = {
    "mild": 0.02,
    "moderate": 0.05,  # > 0.05 => major
}

# Disagreement-severity thresholds — for HR anchors (bpm); engineering choices (E-S16)
DISAGREEMENT_BANDS_BPM: dict[str, int] = {
    "mild": 3,
    "moderate": 5,  # > 5 => major
}

# Only explicit, completed protocols can emit automatic upper-anchor evidence.
# Ordinary workouts never become thresholds merely because they were steady.
PROTOCOL_LOOKBACK_DAYS = 90
MIN_PROTOCOL_RPE = 8
MIN_PROTOCOL_STREAM_COVERAGE = 0.90

#: A protocol result this far above the highest stored protocol or lab result for its anchor is a
#: possible high outlier: the extractor marks its candidate POSSIBLE_HIGH_OUTLIER (selection then
#: holds it provisional) and every reviewed path flags it to the reviewer. A real breakthrough
#: looks like this too: an engineering heuristic, no source sets the 10 % (E-S141).
HIGH_OUTLIER_RATIO = 1.10


# ── Reviewed LTHR windows ────────────────────────────────────────────────────
#
# LTHR is defined by a SPECIFIC window of a test, not by the session average, and
# the window differs per protocol — a single "average HR of the test" rule would
# be wrong for one of the two. It lives here rather than in a prompt for exactly
# that reason. Both rules take the TAIL of the main effort; ftp_20min's tail
# happens to be the whole thing.
#
#   ftp_20min            — average HR of the full 20-minute effort (Allen & Coggan)
#   threshold_pace_30min — average HR of the FINAL 20 minutes (Friel); already the
#                          derivation the retired zones-and-testing skill documented
#                          (``b5ff3d60:.claude/skills/zones-and-testing/``, its
#                          ``references/testing/protocols/threshold_pace.md``)
#
# These never feed automatic extraction. They are the windows a reviewed
# declaration is checked against — see analytics/threshold_state/lthr_review.py.
@dataclass(frozen=True)
class LthrWindowRule:
    sport: AnchorSport
    anchor_id: AnchorId
    # The main effort's length, matched against a "work" split.
    target_duration_seconds: int
    duration_tolerance_seconds: int
    # The averaging window, taken from the END of that effort.
    window_seconds: int


LTHR_WINDOW_RULES: dict[str, LthrWindowRule] = {
    "ftp_20min": LthrWindowRule(
        sport=AnchorSport.CYCLING,
        anchor_id=AnchorId.LTHR_CYCLING,
        target_duration_seconds=20 * 60,
        duration_tolerance_seconds=30,
        window_seconds=20 * 60,
    ),
    "threshold_pace_30min": LthrWindowRule(
        sport=AnchorSport.RUNNING,
        anchor_id=AnchorId.LTHR_RUNNING,
        target_duration_seconds=30 * 60,
        duration_tolerance_seconds=30,
        window_seconds=20 * 60,
    ),
}

# ── Provisional LTHR from ordinary sessions (audit §2.5, 2026-09-03) ────────
#
# An athlete with no protocol test stays anchorless forever: every session
# `unclassified`, every load a per-hour constant. `candidates.derive_provisional_
# lthr_candidates` reads the athlete's hardest STEADY efforts out of ordinary
# sessions and emits a SUBMAX_MODEL / POOR / low-confidence LTHR per HR sport —
# admitted by `zones_view` for load and classification only, never for zones,
# exporters or session targets, and never emitted at all when the anchor has any
# stored candidate. Each constant below is either a literature number or an
# engineering bound, and says which.
#
# The per-session statistic is the best 20-minute rolling mean HR whose window
# is steady (CV <= LTHR_MAX_CV) and well covered (MIN_PROTOCOL_STREAM_COVERAGE).
# The factor on it is 1.0: heart rate is far more compressed across durations
# than power. Vobejda et al. (Ger J Exerc Sport Res, 2023) measured HR over
# min 10-30 at MLSS at 167 +/- 10 bpm against 173 +/- 10 at the highest power
# sustainable for 30 min (+3.5 %) and 169 +/- 11 at 45 min (n.s.) (E-S13: cited, not read at source); Quittmann et
# al. (Int J Sports Med, 2023) found a 5000-m time-trial mean HR of 179 +/- 10
# against 181 +/- 10 at OBLA (ratio 0.99; E-S12). So, if Vobejda's figures hold (not read, E-S13),
# even a true maximal 20-30-min effort sits only ~3 % above the 45-60-min/MLSS heart rate — inside one
# day-to-day typical error — and an ordinary-session window is rarely a true
# maximum, so no downward correction applies (a 0.95-style power factor would
# double-bias an estimate that can already only read low).
PROVISIONAL_LTHR_FACTOR = 1.0
PROVISIONAL_LTHR_WINDOW_SECONDS = 20 * 60
# Test-retest HR at LT2/VT2 carries a typical error of ~5 bpm (SEM 5.4 bpm,
# CV 3.2 %, Sheoran, J Sports Sci 2024; 5.3 bpm at OBLA, Sempere-Ruiz, Front
# Physiol 2024), and heat or dehydration move a fixed-workload HR by 6-16 bpm
# (Travers, Front Physiol 2021; E-S13: cited, not read at source). One session is therefore one noisy draw: the
# estimate is the MEDIAN of the three hardest sessions' bests (robust to one
# hot day or one optical artefact; SE ~ 5/sqrt(3) ~ 3 bpm), which needs at
# least three qualifying sessions to exist.
PROVISIONAL_LTHR_MIN_SESSIONS = 3
PROVISIONAL_LTHR_TOP_SESSIONS = 3
# Sensor preference, on the same count: when at least PROVISIONAL_LTHR_MIN_
# SESSIONS of the qualifying sessions came from a PAIRED sensor, the estimate is
# taken from those alone. Wrist cadence-lock is the one artefact this recipe is
# blind to — a locked trace is FLATTER than a real effort, so the steadiness
# bound admits it, and it lands in the plausible LTHR band rather than out at an
# implausible value the peak fraction would catch. Preferring the strap costs
# nothing when there is one and changes nothing when there is not.
PROVISIONAL_LTHR_PREFER_PAIRED_SENSOR = True
# A top-3 spread wider than the minimal detectable change of exercise HR
# (MDC95 +/- 4.4 % of HRmax ~ 8 bpm; Shushan, Sports Med Open 2023; E-S13: cited, not read at source) says the
# three hardest sessions do not agree on a number — flagged, never refused.
PROVISIONAL_LTHR_UNSTABLE_SPREAD_BPM = 8.0
# HR at MLSS/LT2 lands at ~83-94 % of HRmax across the studies above (E-S13: cited, not read at source); a best
# sustained HR below this fraction of the highest 60-s HR seen in the same
# sessions says the athlete has gone much harder than they ever sustained, so
# the estimate is a floor on LTHR rather than a reading of it. Flagged in the
# candidate's sentence, never refused: the load it produces is still better
# anchored than a per-hour constant, and the coach is told which it is.
PROVISIONAL_LTHR_LOW_FRACTION_OF_PEAK = 0.82
# Engineering bounds. The scan runs inside every threshold read for an athlete
# with no stored LTHR candidate, so it decodes only the hardest sessions by
# whole-session average HR rather than every stream of the window (a long ride
# with one hard block inside an easy day can be missed; accepted, and said in
# the candidate's evidence). Same 90-day window as the protocol scan.
#
# The pool is ordered by WHOLE-SESSION mean HR, which is a proxy for "hardest"
# that interval sessions win and steady sessions lose: a 4x4 with long floats
# outranks a steady tempo whose 20 minutes are the thing being measured. A
# single page of the pool therefore let twelve interval or HR-suspect sessions
# crowd out the three steady ones underneath and hand a hard-training athlete
# nothing at all. So the pool is PAGED: `SCAN_LIMIT` sessions at a time, in the
# same order, until `MIN_SESSIONS` of them qualify or `MAX_SCAN` sessions have
# been read. The first page is always scanned in full (the estimate is the
# median of the best three of a page, not of the first three that qualify), and
# a well-behaved athlete stops there — the deeper pages exist for the athlete
# whose hardest sessions are all intervals.
PROVISIONAL_LTHR_LOOKBACK_DAYS = PROTOCOL_LOOKBACK_DAYS
PROVISIONAL_LTHR_MIN_SESSION_MINUTES = 30
PROVISIONAL_LTHR_SCAN_LIMIT = 12
PROVISIONAL_LTHR_MAX_SCAN = 48
PROVISIONAL_LTHR_CITATION = "Vobejda 2023; Quittmann 2023"

# Anchors that may ONLY be declared from a reviewed activity, never typed in.
# Opening LTHR in DECLARABLE_TEST_PROTOCOLS would otherwise let a bare
# "my LTHR is 170" land as PROTOCOL_TEST/ACCEPTABLE and set HR zones — precisely
# what the owner rejected ("we only trust real data from strap"). The relaxation
# of the stacking rule was granted to the reviewed path; this keeps it there.
REVIEW_ONLY_ANCHORS: frozenset[AnchorId] = frozenset({AnchorId.LTHR_CYCLING, AnchorId.LTHR_RUNNING})

# Hard gate. Separates a steady time trial from an interval set — a question about
# the SHAPE of the effort, which code can answer, unlike heat or illness.
#
# Sized from the measured drift below rather than guessed: a linear 6 bpm rise
# across the window contributes about 6/sqrt(12) = 1.7 bpm of SD, i.e. ~1.0 % CV
# at a ~170 bpm mean; at the +2SD drift case (~14 bpm) it is ~2.4 %. 5 % therefore
# passes any genuinely steady effort with headroom for beat-to-beat noise, while
# an interval set swinging 120-180 bpm lands near 10 % and is refused.
LTHR_MAX_CV = 0.05

# Advisory only — flagged for the reviewing agent, never a refusal. Cardiovascular
# drift is normal and contextual: a valid test in the heat drifts. Vobejda et al.
# (German Journal of Exercise and Sport Research, 2023) measured drift over exactly
# this window — HR increase from min 10 to 30 of a 30-min constant-power TT — at
# 6.1 +/- 3.5 bpm at MLSS (6.3 +/- 4.1 at the 30-min constant-power threshold). So
# ~6 bpm is EXPECTED, and a hard gate anywhere below ~13 bpm would reject a large
# share of valid tests. This bound is mean + ~2SD: above it, something about the
# day (heat, dehydration, a start that was too hard) is worth the agent's attention.
LTHR_DRIFT_FLAG_BPM = 13.0


# The pacing gate runs over the means of this many equal, contiguous blocks of
# the effort — quarters — never over raw samples. A CV over raw 1-5 s samples
# measures the power meter's granularity, the boundary bins and the finishing
# kick, not pacing: the 2026-08-19 ftp_20min was ridden to within 0.1 % between
# halves (305.0 / 305.2 W) and still read 8.5 % raw CV — one 125 W boundary bin
# and a 30 s end-kick to 460 W did it — so the extractor refused a textbook
# test. Quarter splits are the conventional evenness unit for a fixed-duration
# time trial: that ride lands at 1.5 % over its quarters, a surge-and-fade ride
# (330/310/295/285 W) at 5.6 %, so each rule's `max_cv` keeps its meaning and
# becomes a statement about pacing rather than about the meter. The reviewed
# declaration (`output_review.py`) reports the same quarter means, so the agent
# sees the pacing the gate judged.
PACING_BLOCKS = 4

# The interval-set detector. Quarter means cannot see a periodic on/off effort
# whose period divides the window — 4 × [4 min on, 1 min off] has four identical
# quarters — so a second CV is taken across ONE-MINUTE block means, with a bound
# only an interval set reaches: the 2026-08-19 test reads 3 % here with its
# finishing kick included, an outdoor steady effort a few percent more, while
# 4 min on / 1 min off at 340 / 150 W reads ~25 %. Minute blocks, not samples,
# so the meter's granularity still cannot fail a steady ride.
MAX_MINUTE_BLOCK_CV = 0.10

# Coasting in a test window (the bug hunt's BH-06 and its F1 decision, 2026-10-17).
# Since a 0 W bin counts as a reading, the pacing gates above judge every reading,
# coasting included: an outdoor test ridden with coasting is refused, never
# averaged into a lower FTP the athlete cannot hold on a flat road — a wrong FTP
# is worse than no FTP, and the protocol reference asked for even power, a trainer
# preferred. What changes is only what the refusal SAYS: a gate that the coasting
# alone carried past its bar says the test was ridden with coasting and names the
# share, instead of calling it "an interval set" or "surges".
#
# COASTING_MATERIAL_SHARE is the share of the window's readings at 0 below which
# no arrangement of the coasting can carry a gate past its bar on its own: put all
# of it in the second half and the fade moves by twice the share (5 % at 2.5 %);
# in one quarter the quarter CV by ~1.7 times it (4 % at ~2.3 %); in one minute the
# minute CV by about as much (10 % at ~2.3 %). In the WP7 review's probe, 20-min
# tests at 285 W through the real gap-fill and stream builder coasted 0.8 % of their
# bins on a flat out-and-back (every gate passed), 4.2 % on a rolling loop (minute
# CV 8.1 %, passed) and 7.5 % on a hilly one (minute CV 14.9 %, refused).
COASTING_MATERIAL_SHARE = 0.02
# A stretch at 0 shorter than the minute block the interval detector reads is a
# coast — a descent, a corner; one a minute or longer is an interval's recovery or
# a stop, and the gate's own message stands for it. The probe's descents coasted
# 10-30 s at a time; a 4 min on / 1 min off set with 0 W recoveries holds 60 s.
COAST_MAX_SECONDS = 60

#: The most of a test window's readings that may be 0 (W on a ride, m/s on a run) for it to be a
#: sustained effort at all (the bug hunt's F7, 2026-10-17). Past it the window is refused as "not a
#: sustained effort", before any pacing gate reads it — by the reviews (``output_review``), the
#: automatic extractor (``candidates.derive_workout_candidates``) and each CP battery trial.
#: Since BH-06 a 0 W bin is a reading, and a set of short intervals with 0 W recoveries passes
#: every pacing gate, each minute block holding one on and one off: 20 × [30 s at 400 W, 30 s at
#: 0 W] in one 20-min lap reviewed as an FTP of 190 W, 20 × [40 s at 380 W, 20 s at 0 W] as 240.7 W.
#: Before BH-06 only the coverage floor refused them, by accident (their zeros were dropped). The
#: WP7 review's probe courses coasted 0.8 %, 4.2 % and 7.5 % of their bins (flat, rolling, hilly),
#: all under the cap, while every on/off set whose 0 W recoveries take a sixth of each minute or
#: more is above it: 50/10 (16.7 %), 40/20 (33 %), 30/30 (50 %).
MAX_ZERO_SHARE = 0.10


@dataclass(frozen=True)
class ProtocolExtractionRule:
    sport: AnchorSport
    anchor_id: AnchorId
    output_channel: Literal["power", "speed"]
    unit: Literal["W", "m/s"]
    target_duration_seconds: int
    duration_tolerance_seconds: int
    value_multiplier: float
    #: Ceiling on the CV over the effort's PACING_BLOCKS block means.
    max_cv: float
    max_positive_fade: float


# ── Athlete-declared protocol results ────────────────────────────────────────
#
# An athlete-declared value normally lands as MANUAL_ENTRY: low trust, and
# therefore unusable for zones or session targets. Naming the protocol that
# produced it supplies exactly what a bare declaration cannot — *which*
# physiological quantity was measured, and by *which* method. That, not the
# number, is what earns PROTOCOL_TEST. This table is the gate: sport, anchor and
# protocol must all agree, so a css_400_200 can never land on an FTP declaration.
#
# A protocol maps to the anchor it RESOLVES, plus a secondary only when the same
# fit produces it — W'/D' fall out of the CP/CS regression, so they ride along.
#
# LTHR is the deliberate exception, and it is narrower than it looks. The retired
# testing doctrine barred *automatic* dual-resolution ("not automatic LTHR"), and
# the owner relaxed the stacking rule (2026-07-31) for the REVIEWED path only:
# one session may resolve two anchors, never automatically and never against the
# same evidence. So ftp_20min and threshold_pace_30min list their LTHR anchor
# here, but a bare typed-in LTHR is still worthless — LTHR_WINDOW_RULES gates it
# on a recomputed window from a paired sensor (see lthr_review.py), which is what
# the relaxation was granted for.
# Note the automatic extractions in PROTOCOL_EXTRACTION_RULES below cover only
# two of these ids; for every other protocol a declaration is the sole way the
# result can enter the system at all — which is what the same doctrine meant by
# "Other protocols require explicit review and declaration".
DECLARABLE_TEST_PROTOCOLS: dict[str, tuple[AnchorSport, frozenset[AnchorId]]] = {
    # bike
    "ftp_20min": (AnchorSport.CYCLING, frozenset({AnchorId.FTP, AnchorId.LTHR_CYCLING})),
    "ftp_ramp": (AnchorSport.CYCLING, frozenset({AnchorId.FTP})),
    # The per-trial ids are deliberately ABSENT from this table, and the review
    # that forced it was right. Listing `cp_multi_trial_3min` against
    # {CRITICAL_POWER, W_PRIME} let ONE three-minute effort declare a fitted
    # critical power — but CP and W' are the slope and intercept of a regression
    # over several durations, and one point cannot identify a two-parameter model
    # at all. Karsten et al. derived CP from a complete multi-duration battery
    # plus a selected regression form.
    #
    # So the split is: the per-trial ids are PRESCRIBABLE (traen/plan/test_protocols.py)
    # and each is a single maximal effort, never a fitted anchor (they fed the
    # capability ledger until it went in WP30); the fitted CP/W' result is
    # declared against the battery-level `cp_multi_trial` id below, once the whole
    # battery is done. `cs_multi_trial` is the same story for CS and D'.
    "cp_multi_trial": (AnchorSport.CYCLING, frozenset({AnchorId.CRITICAL_POWER, AnchorId.W_PRIME})),
    "cp_3min_allout": (AnchorSport.CYCLING, frozenset({AnchorId.CRITICAL_POWER, AnchorId.W_PRIME})),
    "lt1_power_talk": (AnchorSport.CYCLING, frozenset({AnchorId.LT1_POWER})),
    "lt1_power_dfa": (AnchorSport.CYCLING, frozenset({AnchorId.LT1_POWER})),
    "hr_max_cycling_ramp": (AnchorSport.CYCLING, frozenset({AnchorId.HR_MAX_CYCLING})),
    # run
    "threshold_pace_30min": (
        AnchorSport.RUNNING,
        frozenset({AnchorId.THRESHOLD_PACE, AnchorId.LTHR_RUNNING}),
    ),
    "threshold_pace_20min": (AnchorSport.RUNNING, frozenset({AnchorId.THRESHOLD_PACE})),
    "cs_multi_trial": (AnchorSport.RUNNING, frozenset({AnchorId.CRITICAL_SPEED, AnchorId.D_PRIME})),
    "lt1_pace_talk": (AnchorSport.RUNNING, frozenset({AnchorId.LT1_PACE})),
    "lt1_pace_dfa": (AnchorSport.RUNNING, frozenset({AnchorId.LT1_PACE})),
    "hr_max_running_hill": (AnchorSport.RUNNING, frozenset({AnchorId.HR_MAX_RUNNING})),
    # swim
    "css_400_200": (AnchorSport.SWIMMING, frozenset({AnchorId.CSS})),
    "lt1_swim_step": (AnchorSport.SWIMMING, frozenset({AnchorId.LT1_PACE_SWIM})),
}

#: The declarable protocols whose result is a model's reading, not a test (WORKLOG D253, E-S244): a
#: DFA-alpha1 LT1 agrees with a ventilatory threshold at group level only (individual limits of
#: agreement about -39 to +27 bpm, -118 to +83 W) and reads about 12 bpm low when fatigued. Its
#: declaration lands SUBMAX_MODEL, provisional, and never sets a zone or a lower boundary
#: (``declare.record_declared_candidate``); its anchor's retest is the talk test
#: (``actions.retest_protocol``, ``RETEST_PROTOCOLS``).
SUBMAX_MODEL_PROTOCOLS: frozenset[str] = frozenset({"lt1_power_dfa", "lt1_pace_dfa"})

#: The protocols a result may be declared under, as ``declare_threshold``'s schema enumerates
#: them: exactly the table above, the one ``validate_declared_protocol`` checks (the toolkit
#: evaluation's item 3). The schema refuses any other id before the tool runs; the pairing of
#: protocol, sport and anchor is still checked by that function, with the valid ones named.
DeclarableProtocol = Literal[
    "ftp_20min", "ftp_ramp", "cp_multi_trial", "cp_3min_allout", "lt1_power_talk", "lt1_power_dfa",
    "hr_max_cycling_ramp",
    "threshold_pace_30min", "threshold_pace_20min", "cs_multi_trial", "lt1_pace_talk", "lt1_pace_dfa",
    "hr_max_running_hill",
    "css_400_200", "lt1_swim_step",
]
# One list, held to the table at import: a protocol added to the table and not here (or the
# reverse) fails loudly instead of being refused by the schema or accepted with no gate.
assert set(get_args(DeclarableProtocol)) == set(DECLARABLE_TEST_PROTOCOLS)
# Every default retest resolves its anchor, and every anchor has one.
assert set(RETEST_PROTOCOLS) == set(STALENESS_BANDS)
assert all(anchor in DECLARABLE_TEST_PROTOCOLS[p][1] for anchor, p in RETEST_PROTOCOLS.items())
assert SUBMAX_MODEL_PROTOCOLS <= set(DECLARABLE_TEST_PROTOCOLS)
assert not SUBMAX_MODEL_PROTOCOLS & set(RETEST_PROTOCOLS.values())

# The canonical ids live with the plan schema (a session prescribes a protocol by
# one of these). Deriving the set from those Literals keeps the two in lockstep —
# a protocol that can be *authored* into a session must also be *declarable* as a
# result, or the athlete does the test and has nowhere to put the number.
CANONICAL_TEST_PROTOCOL_IDS: frozenset[str] = frozenset(
    get_args(BikeTestProtocolId) + get_args(RunTestProtocolId) + get_args(SwimTestProtocolId)
)


PROTOCOL_EXTRACTION_RULES: dict[str, ProtocolExtractionRule] = {
    "ftp_20min": ProtocolExtractionRule(
        sport=AnchorSport.CYCLING,
        anchor_id=AnchorId.FTP,
        output_channel="power",
        unit="W",
        target_duration_seconds=20 * 60,
        duration_tolerance_seconds=30,
        value_multiplier=0.95,
        max_cv=0.04,
        max_positive_fade=0.05,
    ),
    "threshold_pace_30min": ProtocolExtractionRule(
        sport=AnchorSport.RUNNING,
        anchor_id=AnchorId.THRESHOLD_PACE,
        output_channel="speed",
        unit="m/s",
        target_duration_seconds=30 * 60,
        duration_tolerance_seconds=30,
        value_multiplier=1.0,
        max_cv=0.03,
        max_positive_fade=0.05,
    ),
}


# ── Reviewed protocols beyond the two steady time trials (#148) ──────────────
#
# Three more protocols have a server-side recomputation, and one is refused by
# name. Every number below is a transcription of the protocol reference
# (``b5ff3d60:.claude/skills/zones-and-testing/references/testing/protocols/``),
# not a formula chosen here: where the reference is silent on a step the protocol is
# REFUSED with the missing rule named (``PROTOCOL_REVIEW_REFUSALS``) rather than
# reviewed by a rule the coach cannot read. The matching tolerances are the one
# exception, and they are engineering slack of the same kind as the 30 s on the
# 20-minute lap above — they decide which lap IS the effort, never its value.
#
# The reviews live in ``output_review.py``: ``review_css`` (one activity, two
# laps), ``review_battery`` (one activity per trial, a fit over the set).


@dataclass(frozen=True)
class CssReviewRule:
    """``css.md``: two maximal efforts, the 400 m then the 200 m after 10-15 min
    of recovery; CSS = (400 - 200) / (T400 - T200). A 400 whose second half is
    more than 10 % slower than its first is "suspect pacing" — a flag, as the
    reference words it. Pool length is recorded with the result."""

    sport: AnchorSport
    anchor_id: AnchorId
    unit: Literal["m/s"]
    long_distance_m: float
    short_distance_m: float
    #: A pool lap's distance is an exact multiple of the pool length, so the
    #: tolerance only absorbs float rounding — a 25 yd pool (365.76 m for 16
    #: lengths) is not a 400 m effort and is refused, honestly.
    distance_tolerance_m: float
    #: Flag (never refuse) when the 400's second half is slower than its first
    #: by more than this — the reference's "pace fade > 10 %".
    max_first_to_second_half_fade: float
    #: The reference's recovery between the efforts, in seconds; a shorter gap
    #: is flagged ("residual fatigue ... will depress the 200 m").
    recovery_seconds: tuple[int, int]


CSS_REVIEW_RULES: dict[str, CssReviewRule] = {
    "css_400_200": CssReviewRule(
        sport=AnchorSport.SWIMMING,
        anchor_id=AnchorId.CSS,
        unit="m/s",
        long_distance_m=400.0,
        short_distance_m=200.0,
        distance_tolerance_m=1.0,
        max_first_to_second_half_fade=0.10,
        recovery_seconds=(10 * 60, 15 * 60),
    ),
}


@dataclass(frozen=True)
class TrialRule:
    """One trial of a battery: the per-trial protocol id and the lap that IS the
    trial — matched by duration (bike) or by distance (run)."""

    protocol_id: str
    target_duration_seconds: int | None = None
    duration_tolerance_seconds: int = 0
    target_distance_m: float | None = None
    distance_tolerance_m: float = 0.0

    @property
    def label(self) -> str:
        if self.target_duration_seconds is not None:
            return f"{self.target_duration_seconds // 60} min"
        return f"{self.target_distance_m:g} m"


@dataclass(frozen=True)
class BatteryReviewRule:
    """``cp_wprime.md`` / ``cs_dprime.md``: three maximal trials, one session
    each, >= 48 h apart inside a 7-10 day window; three or more trials are fitted
    by ordinary least squares — ``W = W' + CP·t`` (slope CP, intercept W') on
    the bike, ``d = CS·t + D'`` (slope CS, intercept D') on the run. Two trials
    are the reference's hand determination and produce no modelled curve, so a
    partial battery is refused here and stays on the self-reported rung."""

    sport: AnchorSport
    slope_anchor: AnchorId
    slope_unit: Literal["W", "m/s"]
    intercept_anchor: AnchorId
    intercept_unit: Literal["kJ", "m"]
    #: The channel the trial's own measurement is read from: mean power over the
    #: lap on the bike; on the run the trial IS the nominal distance over the
    #: lap's timer time, and the distance channel serves only the pacing flag.
    output_channel: Literal["power", "distance"]
    trials: tuple[TrialRule, ...]
    model: str
    min_trial_separation_hours: int
    max_span_days: int
    #: The model's validity window, exhaustion in about 2-15 min (E-S05):
    #: LITERATURE-DERIVED. The hyperbolic (critical-power) model "unrealistically
    #: represents efforts that are short (< 2 min) or long (> 15 min)", and its
    #: good fit between 2 and 15 min "should not be taken as proof that the
    #: power-duration relationship is hyperbolic" — Drake, Finke & Ferguson,
    #: *Modelling human endurance: power laws vs critical power*, Eur J Appl
    #: Physiol 2024;124:507-526 (doi:10.1007/s00421-023-05274-5).
    #: A trial outside it cannot enter the fit, which leaves a partial battery.
    trial_duration_bounds_s: tuple[int, int]
    #: The CS protocol reference: "a first-half split more than 3 % faster than the second
    #: half flags the trial as suspect" — a flag. The CP reference states no
    #: number, so the bike carries None and its pacing is provenance only.
    max_first_half_faster: float | None

    @property
    def anchor_ids(self) -> tuple[AnchorId, AnchorId]:
        return (self.slope_anchor, self.intercept_anchor)


BATTERY_REVIEW_RULES: dict[str, BatteryReviewRule] = {
    "cp_multi_trial": BatteryReviewRule(
        sport=AnchorSport.CYCLING,
        slope_anchor=AnchorId.CRITICAL_POWER,
        slope_unit="W",
        intercept_anchor=AnchorId.W_PRIME,
        intercept_unit="kJ",
        output_channel="power",
        trials=(
            TrialRule(BATTERY_TRIALS["cp_multi_trial"][0], target_duration_seconds=3 * 60,
                      duration_tolerance_seconds=10),
            TrialRule(BATTERY_TRIALS["cp_multi_trial"][1], target_duration_seconds=5 * 60,
                      duration_tolerance_seconds=15),
            TrialRule(BATTERY_TRIALS["cp_multi_trial"][2], target_duration_seconds=12 * 60,
                      duration_tolerance_seconds=30),
        ),
        model="W = W' + CP × t",
        min_trial_separation_hours=BATTERY_MIN_TRIAL_SEPARATION_HOURS,
        max_span_days=BATTERY_MAX_SPAN_DAYS,
        trial_duration_bounds_s=(2 * 60, 15 * 60),
        max_first_half_faster=None,
    ),
    "cs_multi_trial": BatteryReviewRule(
        sport=AnchorSport.RUNNING,
        slope_anchor=AnchorId.CRITICAL_SPEED,
        slope_unit="m/s",
        intercept_anchor=AnchorId.D_PRIME,
        intercept_unit="m",
        output_channel="distance",
        trials=(
            TrialRule(BATTERY_TRIALS["cs_multi_trial"][0], target_distance_m=1000.0, distance_tolerance_m=20.0),
            TrialRule(BATTERY_TRIALS["cs_multi_trial"][1], target_distance_m=1609.0, distance_tolerance_m=30.0),
            TrialRule(BATTERY_TRIALS["cs_multi_trial"][2], target_distance_m=3000.0, distance_tolerance_m=50.0),
        ),
        model="d = CS × t + D'",
        min_trial_separation_hours=BATTERY_MIN_TRIAL_SEPARATION_HOURS,
        max_span_days=BATTERY_MAX_SPAN_DAYS,
        trial_duration_bounds_s=(2 * 60, 15 * 60),
        max_first_half_faster=0.03,
    ),
}

# Protocols the reviewer REFUSES by name, with the rule the protocol reference
# does not state. This is the honest answer to "add a rule per protocol": a
# formula the coach can read is the output of the project's research-backed
# design process, and a derivation step invented here would not be. Each entry
# is served verbatim as the refusal (``review_output``), so the coach sees what
# is missing rather than a bare "unsupported".
# The ramp formula is a training-platform convention with no validation study known (E-S18).
#
# The talk tests (WORKLOG D254, E-S243) are refused for another reason: the stage that is LT1 is
# the athlete's speech, which no file records. Their refusal, after the test and before
# declare_threshold, and an LT1's due retest (``actions.merge_due_retests``), before the test, are
# where Claude reads how to run and declare one; this is the rule's one copy. A stage's HR is its
# mean, as ``thresholds`` shows it (``analytics.lt1_stage``); declare_threshold stores none, so it
# travels in the note. The
# equivocal stage sits at or above the first ventilatory threshold and the last comfortable one
# below it, nearer the equivocal stage the better trained the athlete (Vieira 2022, Foster 2008,
# Woltmann 2015, Rodriguez-Marroyo 2013), so LT1 is declared at the last comfortable stage, a
# floor, with the equivocal stage beside it in the note.
#: The talk tests, run in equal stages whose LT1 is one stage's output.
TALK_TEST_PROTOCOLS: frozenset[str] = frozenset({"lt1_power_talk", "lt1_pace_talk"})
TALK_TEST_RULE = (
    "lt1_power_talk / lt1_pace_talk: equal stages, a standard passage read at the end of each; stop "
    "at the equivocal stage, the first where speech is not comfortable. Declare the last comfortable "
    "stage's power or pace as LT1; in declare_threshold's note, its stage mean HR and the equivocal "
    "stage's power or pace and mean HR. LT1 lies between the two."
)
_TALK_TEST_REFUSAL = (
    "a talk test has no server-side review: the stage is the athlete's speech, which the file does "
    f"not record. {TALK_TEST_RULE}"
)
PROTOCOL_REVIEW_REFUSALS: dict[str, str] = {
    **dict.fromkeys(sorted(TALK_TEST_PROTOCOLS), _TALK_TEST_REFUSAL),
    "ftp_ramp": (
        "ftp_ramp has no server-side review: the ramp-test convention (a training-platform "
        "practice with no validation study known; one platform scores 0.75 × the best 1-min "
        "power) gives the formula — "
        "FTP = 0.75 × power of the last completed 1-min stage — but no rule for reading a "
        "stage off the file: what completes a stage (how much of its 60 s must be held, and "
        "how far below the target still counts), whether a stage's power is its target or its "
        "recorded mean, and how stages are delimited when the file carries no lap per stage. "
        "Until a sourced rule exists, declare on judgement — protocol alone, with the "
        "last completed stage and its power in the note"
    ),
}
