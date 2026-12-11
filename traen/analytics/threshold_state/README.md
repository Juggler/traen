# `threshold_state` service

`get_threshold_state` (`service.py`) is the one authoritative answer to the
question:

> *"What training anchors should I prescribe against right now?"*

Every threshold reader goes through it: the `thresholds` tool the athlete's
Claude calls (`traen tool thresholds` prints the same), the overview, the dashboard's profile and zones,
and the analytics that need an anchor.


---

## 1. Purpose

No reader (the athlete's Claude, the app) has to walk a raw activity timeline
to figure out "what FTP/threshold pace/CSS am I supposed to use for this
athlete today?" That is wasted attention and a source of inconsistent decisions.

`get_threshold_state` is the **single authoritative entry point** for the
current training anchors of an athlete in a given sport. It is read-only,
deterministic, and answers in three layers:

1. **Raw evidence** — every candidate threshold value the system has seen
   (lab tests, protocol tests, workout-derived, vendor estimates, manual
   entries), with provenance.
2. **Interpretation** — the *selected authoritative anchor* per metric,
   derived training zones, and action flags.
3. **Confidence** — `high / moderate / low / insufficient`, with explicit
   `limiting_factors[]` and per-anchor `usable_for_zone_setting` /
   `usable_for_session_targeting` booleans.

The interpretation layer is always derivable from the evidence layer the
tool itself returns, and the confidence layer is honest about sample size,
recency, and method disagreement.

### What it does NOT do

- Does **not** write to storage. Ingestion paths write candidates; this
  tool only reads.
- Does **not** infer thresholds from raw timelines from scratch — it
  consumes evidence that ingestion paths produce.
- Does **not** store zones: `traen/analytics/zones_view.py` computes them on
  read from the selected anchors (the old `TrainingZoneSet` row is gone).

---

## 2. Anchors covered (v1)

| Sport     | First-class anchors |
|-----------|---------------------|
| Cycling   | `ftp`, `critical_power`, `w_prime`, `lt1_power`, `lthr_cycling`, `hr_max_cycling` |
| Running   | `threshold_pace`, `critical_speed`, `d_prime`, `lt1_pace`, `lthr_running`, `hr_max_running` |
| Swimming  | `css`, `lt1_pace_swim` |

The LT1-family anchors (`lt1_power`, `lt1_pace`, `lt1_pace_swim`) enter by
declaration, each from a named protocol (`lt1_power_talk`, `lt1_power_dfa`,
`lt1_pace_talk`, `lt1_pace_dfa`, `lt1_swim_step`; `config.DECLARABLE_TEST_PROTOCOLS`), and have their
own staleness bands (§9).

### v1 candidate sources

`protocol_test`, `lab_test`, `workout_derived` (lazy lap-aware extraction
at tool-call time), `vendor_estimate`, `manual_entry`. Automated
race-derived CP/CS fits are deferred for v1; manual entry of race-derived
values is allowed.

`protocol_test` rows have two origins: the automatic extraction from a
completed, gated test session (`candidates.py`, only `ftp_20min` and
`threshold_pace_30min`), and an athlete declaration that names the canonical
protocol behind it (`declare.py`). The second is what lets a protocol with no
automatic extraction — a swim `css_400_200`, say — set zones at all; it is
recorded as self-reported (`evidence_ref.self_reported`) and rated
`acceptable`, never `high`, because only the protocol was verified and never
the conduct.

`submax_model` has one automatic producer (2026-09-03): the provisional LTHR
the pipeline reads out of ordinary sessions for an HR sport with no stored
LTHR candidate that holds it off (every source but a bare declaration and a
vendor estimate) — see "Provisional LTHR" in §4. It is never stored; it
is derived at read time like the protocol extraction.

---

## 3. Module layout

```
traen/analytics/threshold_state/
  __init__.py            # empty: the package marker
  actions.py             # action-flag rules
  bands.py               # physiologically plausible bands per anchor (pure, no session)
  battery_review.py      # reviewed multi-trial batteries: CP/W′ and CS/D′ fitted from the trial activities
  candidates.py          # load stored candidates, extract protocol tests, derive the provisional LTHR
  conditions.py          # the conditions block an activity-backed candidate carries (#138)
  config.py              # tunable bands: source tiers, staleness, disagreement, protocols
  css_review.py          # reviewed css_400_200: CSS recomputed from the two timed laps
  declare.py             # record_declared_candidate: the one write path for a declared anchor
  formatters.py          # display strings at the boundary (4:15/km, 1:16/100m); storage stays canonical
  horizon.py             # scoring_horizon: the horizon a read that scores an activity takes (E-S185)
  lthr_review.py         # reviewed LTHR: computed from stored samples and gated; the athlete's Claude judges the day
  maximality.py          # whether a declared test was performed near-maximally
  measurement.py         # measurement error and meaningful change (pure)
  measurement_models.py  # the payloads measurement.py returns
  models.py              # Pydantic payload types + StrEnums
  output_review.py       # reviewed protocol output: a power or pace anchor computed from stored samples and gated
  retest.py              # this athlete's own test error: the schedule and the matched-condition rule
  selector.py            # per-anchor ranking, status, confidence
  service.py             # top-level orchestrator (get_threshold_state)
  status.py              # one status per anchor (current/provisional/stale/unsupported), from two passes
  view.py                # the --json / MCP envelope over the result; presentation only, no selection
  vocabulary.py          # the plan's names at the tool boundary (lthr_bike, bike); the enums keep theirs
```

The pipeline speaks `AnchorId`/`AnchorSport` (`lthr_cycling`, `cycling`) internally and in
storage; everything it hands a reader — the tools, the overview, the CLI's threshold read —
goes through `vocabulary.py` and says `lthr_bike`, `bike`, as a session target
does, and names a resolver field (`zones_view`'s `threshold_speed`, `max_hr_run`) by its
anchor (`field_name`: `threshold_pace`, `hr_max_run`). And every
reader states an anchor's standing with `status.py`'s one status rather than its own reading of
the selection (the toolkit evaluation, 2026-10-17). The selection rules live
in this README; `wiki/data-pipeline.md`,
"Thresholds", summarises the stage and points here.

Each file has one job, communicating through the Pydantic types in
`models.py`. `config.py` holds the tunable bands, except the 120- and 365-day
windows (`service.py`).

### Backed by

- `traen/db/models.py` — append-only `ThresholdAnchorCandidate`
  SQLAlchemy model, athlete-scoped by row-level security
  (`AthleteScopedMixin`). No updates, no soft-deletes; re-ingesting the same
  test produces a new row.
- Ingestion paths insert candidates; this package reads them, and writes only through `declare.py`.
  Outside this package, threshold reads must always go through
  `get_threshold_state` / `select_authoritative` /
  `traen.analytics.zones_view.build_threshold_dict` — never query
  `ThresholdAnchorCandidate` directly.

---

## 4. How the authoritative value is chosen

For each anchor, the selector merges stored candidates with lazily extracted
**protocol-test candidates**. Automatic extraction requires a linked planned
session with an exact `test_protocol_id` plus protocol-specific duration,
continuity, maximal-effort, raw-stream coverage, and pacing gates. Only
`ftp_20min` and `threshold_pace_30min` are currently supported. Ordinary
threshold-labelled workouts and interval means never emit anchor candidates —
with one deliberate, low-trust exception, the provisional LTHR below.
The merged evidence is ranked by:

```
(SOURCE_TIER, staleness_band, -supporting_efforts_count, recency_days)
```

Source tiers (lower = higher trust):

```
lab_test  >  protocol_test  >  race_derived  >  workout_derived
          >  submax_model   >  vendor_estimate  >  manual_entry
```

### Hierarchy inversion

A fresh, qualified `race_derived` candidate can outrank a stale or very stale
`protocol_test`. A `workout_derived` observation cannot: it remains provisional,
low-confidence context and is never usable for zone setting or session
targeting. This prevents steady but non-identifying training efforts from
silently replacing a formal anchor.

### Provisional LTHR (audit §2.5, 2026-09-03)

An athlete with no protocol test used to stay anchorless forever: every
session `unclassified`, every load a per-hour constant, because
`derive_workout_candidates` deliberately derives nothing from ordinary
workouts. `candidates.derive_provisional_lthr_candidates` is the one exception,
and it is built to stay at the bottom of the hierarchy:

- **Recipe** (constants and their sources in `config.PROVISIONAL_LTHR_*`): the
  hardest sessions of the last 90 days by whole-session average HR (each ≥ 30
  min, with a stored HR stream and no HR-suspect anomaly) each yield their best
  STEADY 20-minute mean HR (CV ≤ `LTHR_MAX_CV`, coverage ≥
  `MIN_PROTOCOL_STREAM_COVERAGE`); the estimate is the median of the top three
  × 1.0, and needs ≥ 3 qualifying sessions. Factor 1.0 because a maximal
  ~5 km run's mean heart rate is not above the heart rate at OBLA (E-S12) (running data; applied to cycling by assumption), so
  no downward factor applies to a hard ~20-min HR. The recipe's other numbers
  are cited in `config.py` but have not been read at source (E-S13): that a
  maximal 20-30-min effort sits ~3 % above the MLSS/45-60-min heart rate, and
  that one session's HR at threshold carries ~5 bpm of typical error plus
  6-16 bpm of heat or dehydration, which is why the estimate is a median of
  three. A top-3 spread past ~8 bpm and a value below 82 % of the highest 60-s
  HR seen in the sessions scanned (both E-S13) are FLAGGED in the candidate's
  sentence, never refused.
- **The pool is paged, not capped.** It is ordered by whole-session mean HR —
  a proxy an interval session wins and a steady session loses — so a single
  `PROVISIONAL_LTHR_SCAN_LIMIT` page of it let twelve interval or HR-suspect
  sessions crowd out the three steady ones underneath and hand a hard-training
  athlete nothing. The scan reads a page at a time, in the same order, until
  `PROVISIONAL_LTHR_MIN_SESSIONS` qualify or `PROVISIONAL_LTHR_MAX_SCAN`
  sessions have been read; each page is finished before that test, so the value
  stays the median of the best three of a page rather than of the first three
  to qualify, and the common case is still one query.
- **Sensor preference.** When ≥ `PROVISIONAL_LTHR_MIN_SESSIONS` of the
  qualifying sessions carry a PAIRED sensor, the estimate is taken from those
  alone (`evidence_ref.sensor_basis` says which population was used). A wrist
  cadence-lock is FLATTER than a real effort, so the steadiness bound admits it
  and it lands inside the plausible LTHR band — the one artefact none of the
  other gates here can see.
- **Emission.** Only when the anchor has no stored candidate that holds it off
  in the pipeline's lookback (the service hands the deriver the anchors its
  stored read found, through `holds_off_provisional_lthr`). Every stored source
  holds it off but two: a bare declaration (`manual_entry`) and a vendor
  estimate, which the estimate outranks on `SOURCE_TIER` and which never score
  load, so neither may leave the sport costed per hour (WP42). A protocol, lab,
  race or workout row takes precedence by construction; `SOURCE_TIER` dominates
  it a second time for the trustworthy sources.
- **Selection.** `submax_model` is low-trust: `provisional` / LOW /
  `usable_for_zone_setting=False`; `ProtocolQuality.POOR`, not `unknown`,
  because there was no protocol. The candidate's own sentence (what it is, what
  it must never be used for, how to replace it) rides on `selection_reason`, so
  `thresholds()` and the CLI show it; the `data_gap` action flag (§7) still
  fires because the stored-row count is what it reads.
- **Admission.** `zones_view._usable_anchor_values` admits it in the
  stale-inclusive pass only — the transform's `build_threshold_dict(include_
  stale=True)` — so the HR load and session classification run. The default pass the
  exporters, prescriptions and `get_current_training_zones` read never returns
  it: a provisional LTHR cannot become an HR zone or a session target.
  Wrist-optical HR is admissible precisely because of that; the sensor mix is
  written into `derivation_method` and `evidence_ref.hr_sources`. What DOES
  score against it is adherence: the transform hands the same dictionary to
  `adherence.classify`, so an `of: lthr_*` bout is judged against the
  estimate instead of not being judged at all. The candidate's sentence says
  both halves, because the athlete's Claude cannot infer either from "provisional".
- **What the load reads say.** Once the estimate fires, the sport is no longer
  anchorless and the anchorless line correctly stops — so a second line takes
  its place: `zones_view.load_anchor_state` reports `anchorless` and
  `provisional` per sport from the same two passes, and
  `load_basis.provisional_anchor_note` turns the second into "run load and
  classification rest on a PROVISIONAL LTHR …" beside the basis note in
  `training_load` / `week_review` / `benchmarks`.
- **Cost.** At most `PROVISIONAL_LTHR_MAX_SCAN` sessions read per
  (sport, as_of) and usually one page of `PROVISIONAL_LTHR_SCAN_LIMIT`; each
  session's HR, like each protocol test's reading, is read once per request
  however many dates read it (`candidates.prime_threshold_reads`), and the scan
  is skipped outright whenever a stored LTHR candidate exists.
- **Known limits.** A wrist cadence-lock artefact spanning 20 minutes is
  indistinguishable from a steady effort unless the athlete also owns a strap
  (the sensor preference above is the only defence; the top-3 median otherwise
  needs two of three sessions to agree); a long easy ride with one hard block
  can fall outside the scan; and the "no hard sustained effort" floor is
  stated, not measured — nothing in a training log can prove maximality.

### Selection status

- `authoritative` — best candidate is high-trust and within fresh/aging.
- `provisional` — best candidate is `vendor_estimate` / `manual_entry` /
  `submax_model` (the provisional LTHR above), **or** is `workout_derived`
  without test corroboration and aging+, **or** the selected candidate carries
  `possible_high_outlier`.
- `withheld` — only outlier-flagged candidates remain after filtering.
- `unsupported` — no candidates at all.

### Confidence

`high / moderate / low / insufficient`, scored from source tier,
staleness, evidence count, and disagreement *among trustworthy
candidates only*, against the candidate selection chose. Only what selection
could have chosen is compared (another sport's row or a suspected sensor
artifact moves nothing), a possible high outlier it did not choose disagrees
with nothing, and a recorded test and its reviewed declaration
(`retest.same_administration`: one protocol, under two days apart) are one
result, never a second source. The worst severity counts whatever the
candidates' order. A vendor estimate that disagrees by 8% with a protocol
test does not drop confidence to `low` — it gets demoted and adds
`"recent vendor disagreement"` to `limiting_factors[]`. Disagreement
*between two protocol tests*, however, genuinely drops confidence, and the
factor after `"major disagreement between trustworthy sources"` names the
result that disagrees and by how much; a fresh gold-standard anchor held `low` that
way raises `retest_recommended` naming both results.

Two administrations of one protocol are judged by that protocol's minimum detectable
change before any band (gap 6). Since WORKLOG D174 this holds for an LTHR too
(`ftp_20min` and `threshold_pace_30min` carry a 2.5 % placeholder error, E-S134/E-S135);
a cross-protocol or no-protocol HR pair keeps the 3/5 bpm bands. Since WORKLOG D251 (which
reverses D174's "stays major without a repeat") an EARLIER result beside a selected lab or
protocol test naming its protocol is a change, not a disagreement: beyond the band it scores
`moderate`, never `major`, and a measurement note says "<earlier> to <later> is a change of
<signed>", so the anchor stays usable at moderate (E-S246; thresholds move within weeks,
E-S140, E-S245). Only a result dated on or after the selected one, or under two days before
it, can make it `major`; a selected row naming no protocol keeps the bands. A pair inside a
placeholder bar is reported as differing within the detectable change at a typical error
assumed and not measured (the bar named in the anchor's unit), never as agreeing (E-S139).

`overall_confidence` is operationally weighted: it returns the confidence
of the anchor recommended for the `set_zones` use case, not the worst
anchor across the sport. An athlete with a usable FTP but no CP/W′/HRmax
is no longer reported as `insufficient` — `set_zones` is satisfied, so
that is what the rollup reflects.

`usable_for_zone_setting` / `usable_for_session_targeting` are derived:

```
usable = confidence_level in {moderate, high}
         AND selection_status in {authoritative, provisional}
```

HR-max is always non-usable — it is a context anchor, not a prescription
anchor.

---

## 5. Zones

This package derives no zones. The served zones are
`traen/analytics/zones_view.py`'s (`get_current_training_zones`): the
`traen/zone_defaults.py` tables multiplied by the selected anchor's `value`,
for the anchors a session target may name (FTP, threshold pace, the two LTHRs,
CSS). The operational intensity boundaries (`resolve_thresholds`) are
`traen/transformers/threshold_resolver.py`'s; its fixed-fraction lower-boundary
proxies are engineering choices (E-S16). Zones,
session targets and load are all built from the selected `value`; the gap-6
comparison with the superseded result decides only the `hold_anchor` /
`promote_candidate` flag (§7, the `promote_candidate` entry).

---

## 6. Cross-anchor comparisons

None. Each anchor is selected on its own evidence (§4) and served beside the
others; nothing compares two anchors or converts one into the other. CP and FTP,
and CS and threshold pace, correlate without being interchangeable (§9), so a
reader sees their gap in the two values. Until 2026-11-29 four consistency
flags were computed here and only the 120-day data gap was read; that count now
raises the `data_gap` action flag (§7) directly.

---

## 7. Action flags

`actions.build_action_flags` emits nudges the athlete's Claude can act on:

- `hold_anchor` (low) — default for any authoritative anchor with
  confidence ≥ moderate and no major disagreement. Not served: the
  `thresholds` read leaves it out.
- `promote_candidate` (medium) — a fresh gold-standard result now selected
  over at least one other administration (`other_administrations`: never its own declaration,
  `retest.same_administration`, nor a row selection excludes), on an anchor the pipeline stands behind
  (`usable_for_zone_setting`, so never beside a `provisional` status); its
  rationale says the new value is already in use and how far it moved. Held
  instead (`hold_anchor`) when it repeats the
  same protocol and moves the anchor by less than the smallest worthwhile
  change, or by less than this athlete's measured, certified repeat error
  (`actions._held`).
- `reject_candidate` (medium) — candidate being demoted by
  `possible_high_outlier`.
- `retest_recommended` — an upper-boundary anchor decayed past staleness
  (medium for stale, high for very_stale); recent executions chronically
  beating the anchor's zones, at any age (high, `execution_exceeds_zones`);
  or a held repeat whose move would matter but is inside the test's error
  (medium, `actions._worthwhile_but_undetectable`).
- `coarse_use_only` (high) — `provisional` selection that is also stale.
- `data_gap` (high) — no stored candidate of the sport, of any anchor, in the
  last 120 days; about no anchor, it closes the sport's list.

---

## 8. Canonical units

Storage is canonical; display conversion lives only in the output
payload's `display_value` / `display_unit`:

| Anchor family | Unit |
|---|---|
| Power (`ftp`, `critical_power`, `lt1_power`) | `W` |
| `w_prime` | `kJ` |
| Speed (`threshold_pace`, `critical_speed`, `lt1_pace`, `css`, `lt1_pace_swim`) | `m/s` |
| `d_prime` | `m` |
| HR (`lthr_*`, `hr_max_*`) | `bpm` |

A single canonical speed unit across all pace-like anchors avoids the
unit-bug class and matches the existing standardize-run-speed work.

---

## 9. Scientific framework (why it is built this way)

The points that drive concrete behaviour, each citing its claim in
[`science/evidence.md`](../../../science/evidence.md). A claim marked
`Strength: none` has no source read: the statement is the working assumption
the code is built on, not a finding.

### There is no single "true" threshold

Endurance prescription is built around at least two physiologically
distinct boundaries (a framing with no source read, E-S14):

- **Lower (LT1 / VT1 / aerobic threshold)** — top of moderate, bottom
  of heavy. Best marker of "easy" work.
- **Upper (LT2-family / MLSS / CP-CS / FTP / threshold pace)** —
  boundary between heavy and severe domains.

A coaching system that collapses these into one number will make
avoidable mistakes. The tool therefore returns **multiple anchors per
sport with explicit roles**, not a single winner.

### LT2-family methods are not interchangeable

LT2 is a family name (OBLA, Dmax, IAT, lactate turnpoint, …), and
**MLSS** is taken to be a separate construct (E-S14).
The service is built on the assumption, with no source read (E-S14), that
these methods are not interchangeable: lactate methods are
protocol-sensitive (step duration, step size, sampling site, and decision
rule all move the estimate), so a "4 mmol threshold" is not universal, and
MLSS power in a 3-min/50-W cycling protocol is taken to be reached nearer
3 mmol·L⁻¹.

### CP/CS is the model-based upper anchor — but not a metaphysical truth

CP/CS is the asymptote of the power/speed-duration curve (the model's
definition), and the model fits trials of about 2-15 min only (E-S05). The
tool uses it as the upper anchor when good maximal field data inside that
window exist, a design stance, not a finding. However, in 17 recreational cyclists, CP from
1-, 5- and 20-min trials (E-S10), individual limits of agreement between CP
and four LT2 markers ranged roughly **±22 W to ±52 W**. Plenty large enough
to matter for prescription. Hence the
tool uses CP/CS for severe-domain reasoning and FTP/threshold pace for
operational threshold-power/pace prescription, and serves both rather
than converting one into the other.

### FTP is operational, not physiological

FTP is best understood as an operational coaching anchor, not a gold
standard. CP and FTP are strongly correlated in trained cyclists, yet
CP is on average ~7 W higher with limits of agreement from about
−19 to +33 W (E-S11). The tool keeps FTP first-class but always with declared
provenance, source tier, and confidence — never as the system's single
source of physiological truth.

### Threshold pace and CSS are practical operational anchors

For runners, "threshold pace" is a coaching construct taken to sit
slightly below CS, slightly above MLSS, or close to either depending on
the athlete (no source read, E-S14). The tool treats `threshold_pace` as the operational
running anchor and `critical_speed` as the model-based severe-domain
anchor — different jobs.

For swimming, **CSS** is the practical default. The service assumes, with no
source read (E-S14), that continuous swimming at CS can produce higher
lactate than MLSS and that short-distance models (200/400 only) can
overestimate the sustainable boundary. Therefore CSS is first-class, lab/MLSS results enter as
high-trust evidence, and **swim D′ is not a primary prescription
anchor** in v1.

### Heart-rate anchors are secondary

The service treats heart rate as a lagging, condition-sensitive *internal*
signal — useful as a control metric and a sanity check, but secondary for
pace/power sports when external metrics exist (a design stance, no source
read). The statements below have no source
read (E-S15); the code is built on them:

- **Age-predicted HRmax is unreliable.** Fox/Tanaka equations are taken
  to misestimate measured HRmax by several bpm. The tool derives no
  prescription from age-predicted HRmax — only directly observed values
  are accepted.
- **`%HRmax` is a poor primary anchor.** An unnamed 2025 study in
  runners is reported to show that at a fixed 80% HRmax intensity, 57% of
  athletes were in the moderate domain and 43% in the heavy domain.
- **LTHR is sport-scoped, not global.** Running LTHR and cycling LTHR
  are taken to differ by several bpm in the same athlete. The data model
  reflects this: `lthr_cycling` and `lthr_running` are separate anchors.

No threshold flag compares a recording's maximum with the stored HRmax (WP47):
HRmax anchors are protocol-only, and a reading above the stored HRmax is the
heart-rate detector's question, since a rhythm can produce one (E-S67).

### Vendor estimates are surfaced but demoted

Smartwatch LT-HR estimates (Garmin, Coros, etc.) are reported to carry a
mean absolute error of roughly **9–11 bpm**, with LT pace overestimated on
some devices (no source read, E-S15). The tool ingests them as candidates but
never lets them be authoritative by default — `vendor_estimate` sits
near the bottom of `SOURCE_TIER`.

### Thresholds decay — staleness is enforced

No universal "after X days your threshold is stale" rule is known. The
service assumes, with no source read (E-S15; Mujika & Padilla 2000 named,
not read), that endurance performance drops measurably after ~2 weeks of
training cessation and that lactate-threshold measures can deteriorate
over weeks. The tool therefore enforces explicit
staleness bands per anchor in `config.STALENESS_BANDS`:

| Anchor family | fresh | aging | stale | very_stale |
|---|---|---|---|---|
| FTP / CP / threshold_pace / CS / CSS / W′ / D′ | 0–42 d | 43–98 d | 99–168 d | >168 d |
| LT1 (power, pace, swim pace) | 0–56 d | 57–112 d | 113–182 d | >182 d |
| LTHR (cycling, running) | 0–182 d | 183–365 d | >365 d | — |
| Directly observed HRmax | 0–180 d | 181–365 d | — | — |

These are operational defaults, an engineering choice (E-S16), tunable in one place. They are sized to a
realistic retest cadence — about one test per block — rather than to how fast
fitness could move: a stale candidate drops out of the default selection, so
the end of `aging` is when an untested anchor stops setting zones. A drift of a
few percent inside that window is what the disagreement bands below are for.
The longer bands assume, with no source read (E-S16), that LT1 moves with the
aerobic base and slower than threshold, and that LTHR is stable within a person
even as power and pace move. Stored candidates load from a 365-day
window, so an LTHR or HRmax older than a year is not loaded at all — that
window, not a band, is where those two anchors end.

### Disagreement is exposed, not hidden

Because CP and LT2 markers can correlate strongly while still showing
wide individual limits of agreement (E-S10; CP and FTP likewise, E-S11), confidence scoring
labels the spread between the selected result and each other trustworthy candidate `mild` /
`moderate` / `major` (a percentage of the earlier of the two, as a promotion's change is, and a
detectable-change bar on that same result). A major one is named to a reader in
`limiting_factors` (the result and its gap) and in the `retest_recommended` rationale (both
results and the yardstick); `disagreeing_results` carries that sentence internally and is not
published:

| Anchor family | mild | moderate | major |
|---|---|---|---|
| Power / speed / pace | <2 % | 2–5 % | >5 % |
| Heart rate | <3 bpm | 3–5 bpm | >5 bpm |

These are engineering thresholds (E-S16), not biological claims — their job is
to tell the athlete's Claude whether to treat the anchor as settled, arguable, or
unstable.

---

## 10. Public entry point

```python
from traen.analytics.threshold_state.service import get_threshold_state
from traen.analytics.threshold_state.models import AnchorSport
from traen.analytics.zones_view import normalise_as_of

result = get_threshold_state(
    sports=[AnchorSport.CYCLING, AnchorSport.RUNNING],
    anchor_ids=None,
    anchor_families=None,
    as_of=normalise_as_of(None),  # the instant that ends the athlete's today
    include_candidates=True,
    max_candidates_per_anchor=10,
    include_stale_candidates=False,
    session=db_session,
)
```

The call is synchronous and runs inside one athlete's scope. Tenancy is
implicit: row-level security scopes every query to the athlete the session
was entered for (`use_athlete()`; in the app, the resolved subject), which is
why no parameter names an `athlete_id`. The clock is the athlete's:
`zones_view.normalise_as_of` turns a day, or none (the athlete's today,
`traen.timezone.athlete_today`), into the instant that ends it. The readers
are the ones listed at the top.
