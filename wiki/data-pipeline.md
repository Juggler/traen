# Data pipeline

How an athlete's training gets from Garmin into a tool result or a screen, and the rules each
stage must keep. Most detail lives in the module docstrings; this page states the decisions a
change must not break, names where each is enforced, and lists where the rest is stated in code.
Open owner decisions on the pipeline (the bug hunt's OD-3, OD-4, OD-6 and OD-11–OD-17, the
toolkit's OD-18, session-stimulus phase 6; OD-9, the sleep score as a channel, closed by WORKLOG
D234) are open work; their detail is in
`git show 2167f0f35:WORKLOG.md`, "Open items inherited from deleted docs", and the repairs R8 and
R9 wait on OD-6 and on OD-3 and OD-4 ("Repairs and censuses" below). This page records what has
been decided and what the code does today. Labels like session-stimulus D3 or bug hunt BH-126 name a deleted programme record;
the [wiki index](README.md) says where each one is in git.

```
Garmin Connect ──► traen/sync/ ──────────► raw_activities, wellness rows, FIT files
  (per-athlete       SyncService: list,          │
   encrypted login)  fetch detail and FIT        ▼
                                          traen/transformers/ (pure) ──► activity_results, streams
dashboard tick, log_activity,                    │
import-activities ──► RawActivity(provider="manual") ──► sync/manual.py ──► the same transform
                                                 ▼
                      traen/analytics/ (computed from the rows: load, wellness, thresholds,
                                        execution, forecast, audit, toolkit, overview)
                                                 ▼
                      /mcp tools (traen/app/tools/)  ·  the pages (traen/pages/), stored until
                                                        a write ──► REST for the SPA (rest.py)
```

## Sync and completeness

- **When it runs.** The Scaleway Job `mirror-sync` runs `cron/run.sh sync` at `20 */8 * * *`
  UTC: `traen sync --all`, then `traen doctor --all`; the Job fails when either does. An athlete
  also pulls on demand: the `sync_now` tool and the dashboard's sync control (`/api/sync?days=`),
  both capped at `MAX_REPULL_DAYS` = 14 days. `traen sync` holds the sync-run advisory lock
  (waiting up to 20 min). Every pull (`garmin/service.py::sync_current_athlete`, behind the tool,
  the dashboard and `traen sync`) holds the athlete's pull lock and refuses a second pull rather
  than start one beside it (`traen/db/locks.py`): the tool says so, the route answers 423, and the
  Job skips that athlete without failing. Every pull also holds the athlete's batch key, which
  refuses nothing and only holds the app's page rebuilder off until the pull ends
  (`athlete_batch`). Both are try-locks, so no two holders wait on each other.
- **Two routes to Garmin** (D219, D233): an athlete's own Personal API key, which a pull reads
  through since 2026-12-10 (`traen/garmin/personal_api.py`, whose docstring says what it lacks), and
  the unofficial sign-in for an athlete with no key. A row fetched through the key keeps the stored
  fields its answer lacks and takes `deviceId` from its FIT (`traen/sync/fetch.py`'s docstring).
- **The freshener.** A Cloudflare Worker (`infra/garmin-token-freshener/`) refreshes each
  athlete's Garmin token at `0 */8 * * *` UTC through `/internal/garmin/*`, because only that
  egress can. A sync stays 20 minutes clear of a grant (`job-schedule-lockstep`).
- **Doctor alarms on a stale feed** (`traen/commands/doctor.py`): CRITICAL findings only fail
  it; an adherence finding never does. `users.routines_paused_at` now means **"feed alarm
  muted"** (WORKLOG D7): `traen users pause/resume` is the switch, for an athlete who no longer
  wears the watch, and the doctor marks such an athlete "(feed alarm muted — not failing)".
- `sync_health` judges lag on the athlete's calendar; `ok` counts sync findings only, adherence
  findings sit in their own list. `NORMAL_UPLOAD_LAG_DAYS` = 2 has never been re-measured.

Stated in code: `sync/service.py::SyncService.sync` (three windows; only the listing widens; a
failed fetch holds the window), `sync/fetch.py::_VOLATILE_LISTING_KEYS` (a denylist on purpose),
`::MAX_FIT_ATTEMPTS`, `::_fetch_extra` (`{}` = fetched and empty, NULL = never fetched),
`analytics/sync_health.py`.

## Transform

- Every transform deletes and re-inserts its result, so `ActivityResult.id` changes each time.
  Anything durable (an attribution, a session report, an evidence key, census output) names
  `raw_activity_id` or the Garmin key, never the result id. The transform locks the raw it
  rewrites: one result per raw (`one-result-per-raw`).
- A transform-rule change reaches stored rows only through `traen db retransform`. On rows older
  than a column, NULL in `load_basis`, `pause_masked` or `interpolated_seconds` means "not
  derived yet"; never backfill such a column from an older one.
- A FIT sample means what the session recorded: a pause is a gap in the stored stream
  (`StreamPayload.pause_masked`), and a clock jump is cut, never stretched (`FitData.clock_jump_s`).
- A FIT lap or length starts at its `start_time`; without one, where the one before it ended (its
  start plus its elapsed time), the first at the session's start; else unknown, never at its own
  timestamp, which is its end (29b's D-7, E-S157; `fit_parser.py::_chain_starts`).
- Split classification is sport-scoped: each sport is classified on its own zones, and "zone-free"
  is the floor when a sport has none. A sport outside bike, run and swim reads no sport's zones
  (heart rate differs between modes, E-S158): no zone minutes, and its laps are unclassified
  (29b's D-12; one selector, `zones.py::zone_set_for`).
  A low lap is a warm-up, cool-down or recovery only when some lap is work; otherwise each zoned
  lap is `unclassified` (29b's D-5, E-S155; `interval_detector.py::classify_splits`). The
  zone-free median rule is unchanged.
- **A summary-only run or ride is labelled from its average heart rate** against the sport's LTHR,
  read through the one intensity table, recovery only by the volume gate; without that zone it is
  `unclassified`, and so is a swim without a pace reading (29b's D-1, E-S153; the rule is
  `domain_classifier.py::classify_summary_average`, the branches `garmin.py::_summary_label`).
- **A label reads only a measured load.** The duration fallback is applied before the label on both
  paths, and the volume gate reads none in its place (29b's D-6, E-S156; `garmin.py::_load_unmeasured`).
- **A recorded session's label is the band reader's alone**, a steady effort's as well as a
  structured one's: the archetype k-NN that labelled steady sessions left in W4d (2026-11-29), when
  the labelled runs read 44/50 by the bands against 41/50 for the two together; runs only, so the
  ride and swim labels changed unmeasured (E-S191; `garmin.py::_session_label`; the sources a label names, a stored `knn` among them,
  `domain_classifier.py`'s docstring).
- **Decoupling is Friel's (EF1 − EF2) / EF1 on runs and rides**, EF = speed or power per heartbeat per
  half; a run's basis is `speed_hr`. A run written before stored the cost ratio EF1/EF2 − 1 (basis
  `hr_speed` or none), and every reader converts it exactly through one function, so the flag window
  reads one formula (29b, E-S160; `garmin.py::_aerobic_decoupling`, `efficiency.py::decoupling_pct`).
  It is stored only above a floor of paired work per half (E-S186;
  `domain_classifier.py::DECOUPLING_MIN_PAIRS_PER_HALF`), over the detector's work window less a
  trailing cool-down the detector left in, when HR falls with the output by a margin (D239, a heuristic, E-S227;
  `garmin.py::_decoupling_tail`). No label or flag decides on it since D239 (E-S224, E-S225): it is
  served beside the session.
- **The whole-session ratio stores its basis** (`session_intent.intensity_ratio_basis`, both paths). An
  expected RPE reads only an NP ratio (a run has none, E-S168), and the EF trend's aerobic window is the ratio's own basis;
  a row written before reads by its work basis until the retransform (29d, E-S161;
  `efficiency.py::intensity_ratio_basis`).
- The stored `duration_minutes` is rounded half up (29b's Should 10; `garmin.py`'s `normalize`).
- A set's band is the one most of its efforts were in, a tie going to the band seen first; a
  Python `set`'s order, which changes per process, never decides it
  (`interval_analytics.py::most_common_band`, a swim report's sets too; WORKLOG D43).
- **A recording the athlete flags as a glitch** (`traen flag` / `unflag`, WORKLOG D31) is marked
  `athlete_flagged` by every transform, one of `BLOCKING_ANOMALIES`: the readers that refuse a
  suspect file leave its efforts out, and its time, distance and load still count. The flag is keyed
  to the provider's activity, so a retransform and a resync keep it, and it is never deleted, only
  stamped unflagged (`db/models.py::ActivityFlag`, `activity-flag-kept`).

Stated in code: `transformers/fit_parser.py` (zeros, holes, the clock cut, step cadence,
`classify_hr_source`), `zones.py::zone_set_for`,
`domain_classifier.py::classify_session`, `bout_detector.py::detect_bouts`,
`threshold_resolver.py::resolve_thresholds`, `transformers/garmin.py` (type keys, anomalies,
NP and peak gaps), `analytics/zones_view.py::build_threshold_dict`, `db/base.py::NullableJSONB`.

## Streams and sensor validity

- A stored stream is decoded only through `analytics/streams.py::read_stream`
  (`stream-read-chokepoint`).
- Sensor problems are flagged, never suppressed (`analytics/validity/`). A multi-year HR trend
  carries `validity/hr.py::hr_source_mix`; a calendar "strap era" was rejected, because a year can
  mix wrist and strap exactly where it matters.

Stated in code: `schemas/streams.py`, `stream_builder.py::derive_grade`,
`transformers/base.py::lap_splits`, `schemas/validity.py`.

## Findings (heart rate)

Code notes what looks off in a recording's heart rate, and **a finding changes no figure** (WP47). The
correction layer that answered a finding, its evaluation job and the operator's correction commands were
removed on the owner's word (D197): every figure is the device's reading as transformed.

- **Findings** (`findings`): the detector (`hr_quality/detector.py`, pure, versioned, constants in
  `hr_quality/config.py`) runs on every transform over the device's own heart rate and writes each finding
  once: a start plateau, a sudden change at steady output, a low reading (`validity/dropout.py`'s rule).
  A start plateau's stretch reaches from its fall back to the first second that is high against the later
  same-output reference, across pauses (the restart after each skipped) and dips of up to 2 minutes; its
  numbers carry a cadence comparison (detector version 2, the rule in `detector._plateau`).
  Output is power, else grade-adjusted speed; no per-second grade-adjusted speed exists, so a run without
  running power gets silence, not "nothing found". `traen findings scan --dry-run` counts them over the
  archive and writes nothing (with the low reading at 1 s against 5 s bins, both ways). A finding is
  keyed by the provider's activity like a flag, so a retransform and a resync find it again and write it
  once.
- **Dropped from the schema** a release later (the two-release rule, `operations.md`): the `corrections`
  table and `activity_results.hr_layer`, by migration `8f11c162d9eb`.

## Load

- **Runs are scored pace-first**; the HR load is kept beside it as internal load and never
  enters CTL; a large gap between the two is reported (`load_basis.run_load_gap`)
  (session-stimulus D3). Trail-run load is hard on any instrument, and that is accepted.
- **The HR load** is Banister's TRIMP with the observed HRmax and the sex-specific exponent,
  normalised to one hour at LTHR = 100; without an observed HRmax the older variant stays, named
  per row (`hr_load_model`) (session-stimulus D6).
- **The sex weighting comes from `athletes.sex`** through exactly two chains: the transform
  (`SyncService._get_athlete_metrics`) and the forecast (`zones_view.anchor_snapshot` →
  `hr_load_inputs`, never serialised). A new HR-forecasting reader uses
  `zones_view.resolver_inputs` (or `day_inputs`, for many days), never a third read (`LOAD_WEIGHTING_SEX_CHAINS`).
- **An HR load needs HR on at least 80 % of the session's timer**, the longer of the FIT's non-pause seconds and the summary's `duration` (`MIN_HR_COVERAGE`, bug hunt BH-126; `garmin.session_timer_s`, E-S177).
  Below it the session takes its power or pace load, or the duration fallback, which names its
  basis. If a census shows many sessions just under 0.8, change the constant, not the rule.
- **Fallback loads** are one per-sport table, at the executed values (strength 30/h, other
  15/h; `traen/tss.py::DURATION_FALLBACK_TSS_PER_HOUR`, the Garmin transform's last rung), unsourced (E-S94). A planned
  strength or "other" session with no stated load reads the same table, at read time, never
  frozen into the plan; a planned run or ride with no structure takes a flat 30/h
  (`forecast/estimator.py::STRUCTURELESS_ENDURANCE_TSS_PER_HOUR`, unsourced). A tick does
  freeze its plan's estimate into the payload, so a retransform replays a strength tick's old
  rate: after a rate change, `traen db refreeze-strength` freezes each tick again at today's
  rule, reading a plan row's pre-829 default (40/h on its minutes, set before 829 by the session's
  revision history) as no stated load
  (`plan/prescriptions/strength.py::executed_strength_tss`).
- **Swim load is the full time times one rate** (`traen/swim_load.py`, 50/h: a heuristic, E-S107,
  WORKLOG D146, overturning D32), basis `duration` on every path. A recording takes the longer of
  `elapsedDuration` and the timer, unrounded, pauses uncapped, never the moving time; an elapsed
  time over 12 h is no swim's clock and the timer stands (`SWIM_CLOCK_SANITY_SECONDS`). Only the
  load and supersession read elapsed. A self-report takes its minutes, a parsed one its stated
  total, else the longer of the minutes already logged or planned and what its sets swam, rests
  included (the load alone). A tick rounds a swim's planned minutes, and books 60 over a lower
  partial sum (`no_duration`). What a payload states
  (a load, a plan estimate, an RPE) stays stored and is not read. A planned swim takes its
  stored minutes, never re-timed on a later CSS; only a session with none sums its bouts, and minutes
  that are only a partial sum say `no_duration`. A standing swim commitment on `device` projects
  the same rate on its minutes. The execution report reads a swim's planned load off the prediction
  record in force; only a record from before D146, on the older pace scale, is recomputed on the
  session's minutes.
- **A swim's load never enters its label.** In its place the volume gate reads a pace-weighted
  reading (hours x CSS fraction cubed x 100, never stored or shown as a load): executed, the
  summary's pace over the moving time, else the timer, and none without a CSS or a distance
  (`swim_report.summary_pace_reading`); planned, the bouts' paces
  (`forecast/estimator.swim_pace_weighted_reading`). So labels and classes are what they were before
  the load went flat. `SWIM_LOAD_EXPONENT` (3) survives as a reading only: these, an RPE as a
  fraction of CSS, and the report gate's materiality measure. A planned swim's flat rate alone puts
  it in no low-confidence note.
- **One intensity-domain table per sport** (`traen/intensity_domains.py::DOMAIN_TABLE`) and
  **one RPE module** (`traen/rpe.py`); every band reader goes through `intensity_bands.band_for`
  (session-stimulus D4).
- **No ratio against a baseline** is printed anywhere: no acute:chronic ratio and no change
  against the week or period before (WORKLOG D227; `audit-no-acwr`, which reads the audit, the dose
  and the code behind `training_load` and `training_forecast`).

Stated in code: `analytics/load.py` (`ema_alpha` = 1/τ; a period's end is a label, the maths runs
on `observed_through`), `transformers/garmin.py::_apply_run_load`,
`estimate_labels.py` (one wording for estimates), `audit/ramp.py::_spike_reference`,
`domain_classifier.py`.

## Matching activities to sessions

- Sync matches each activity on its own, so `planned_session_id` may be many-to-one. Claims are
  resolved on read (`analytics/week.py::_build_planned_summary`): the planned day first, then
  duration fit, then earliest; the same-day inference of an unlinked activity takes the last two.
  A tie on them goes to the log with more sets done, then the one logged first, then the
  provider's activity key, never to row order, which a retransform changes
  (`week.py::_claim_winner`, WORKLOG D43). Do not add a write-time steal-back to the matcher; a
  one-to-one column would need its own reassignment pass and a plan for retransform ordering.
- The DATE_SHIFTED duration gate (0.6–1.67 × planned minutes) is not a commute filter; never
  narrow it. Commutes are kept out first, by `SyncService._commitment_shaped`.
- The threshold extractors read the raw link; the matcher's test gates protect them
  (no day-early test claim; a day-late claim needs a lap of the anchor's length).
- A planned-session link is the session's own id (`plan_sessions.id`), in all three stores
  (`activity_results.planned_session_id`, the tick's `completion_claim` and the manual payload),
  and resolves through `plan/match_source.py::plan_sessions_for_links`. A session's place in its
  week is no part of it, so no plan edit moves a link. Until 2026-11 a link was that place;
  migration `c5d8e2a7f914` rewrote each to the session it named, and left one that named none.
- A flattened plan (`transformers/plan_flattener.py::flatten_plan`) holds a recovery segment
  twice: as its own bout and as the preceding work bout's `recovery_seconds_after`, a view kept
  for adherence. A planned duration sums the bouts only.
- **A matched session's status follows what its plan asked for** (WORKLOG WP16, D39; the status
  ladder in `analytics/execution.py`'s module docstring). It is decided once, on read, and every
  screen and tool takes it from the execution report; `week_review` without `detail` and the
  execution flags read only its first rung, `analytics/week.py::status_on` (completed, missed,
  today, planned). Strength is judged by its set log: partial when the sets done are under 85 % of
  those planned, a skipped set counting as not done (WORKLOG D40), and never by its minutes. A
  typed Garmin Connect entry (`volume_only`) or a self-report gets no minutes verdict. Minutes are
  judged on the plan's steps other than its warm-up and cool-down when it times each of them, else
  on the estimate less each warm-up and cool-down step's estimated minutes, timed or from its
  distance (an end that cannot be estimated takes nothing off; no verdict when that leaves nothing
  or there is no estimate): partial under 85 %. A planned distance, the sum of the structured steps
  and never a figure in the prose (WORKLOG D38) nor an estimate (D40), is met at 90 % covered
  however fast, and then minutes do not judge, but only when every step that covers ground states a
  distance (a rest step, or a standing, full-stop or wall rest, needs none; E-S146). A set with no
  rep paired reads modified, never partial; minutes read modified only when more than 25 % over the
  estimate and no distance is planned. Three or more reps done with no work bout detected read
  modified; with no interval analysis stored, only on a full run or ride the bout detector read as
  one continuous effort on FTP or threshold speed, against reps each with a stated target above low
  intensity, on a run a threshold-pace target (raw speed cannot see a hill rep, E-S163), and a
  recovery between each rep and the next (E-S143). Nothing stored holds a status, so a rule change
  reaches every past week on its next read.

## The manual path

The product invariant (manual activities share the device write path) is in
[`AGENTS.md`](../AGENTS.md), "Product invariants". Its rules:

- **Device data wins, on corroboration** (bug hunt OD-12, `sync/supersession.py`). A self-report
  the athlete tied to a planned session (a tick, a named session) is superseded only by a recording
  linked to the same session, and, when the report states no start time, whose duration falls in
  the matcher's band, 0.6–1.67 × the planned minutes. Any other untimed report needs its stated
  duration within ±35 %, and a matcher link on it only vetoes a recording linked to a different
  session. For a swim alone either the timer or the clock its load reads may agree, and the
  recording lasts to the later. A timed report must overlap the recording, and where it meets a
  swim's clock alone (it starts after the timer's end, so perhaps another swim inside a pause) its
  minutes must also be within ±35 % of the clock's. An `other` session also needs comparable
  titles. An untimed report two recordings could both be is retired by neither, those of one pull
  included: a pass judges it once it has transformed them all (`SyncService._judge_after_pass`).
  A false replacement (load silently lost, the recording borrowing the tick's words and
  link) is worse than a false keep (a double count, flagged as `MANUAL_OVERLAP_KEPT` in
  `sync_status` and `may_double_count` in `recent_activities`).
- Only a pass with plan matching (`SyncService(match_plan=True)`) can corroborate a tick; a
  transform pass without it keeps every overlapping tick.
- A superseded report's records move or merge to the recording, never deleted
  (`sync/session_reports.py::repoint_session_reports`).
- **Un-ticking keeps the words** (bug hunt OD-8, WORKLOG D19). Un-ticking a session, or deleting a
  self-report by key, deletes its raw and derived rows (the owner's "untoggle = delete"), so load
  and stats follow; its post-session record stays, detached: linked to no activity, naming the key
  it was on and its planned session, and read by nothing (`sync/manual.py::_delete_rows_for_raw`,
  `session-report-detached`). A tick that writes that session's completion brings the newest one
  back: a value the form sends wins its field, a blank does not clear. A recording of the session
  picks it up on its first transform, if the supersession rule above would take it for the session
  and nothing speaks for it yet (`session_reports.py::pick_up_detached_report`); a retransform moves no
  report. A report already attached is never overwritten. A record neither of those reaches stays
  kept and unread, with nothing to say so: a commute linked to the session refuses the tick, and a
  self-report of no session has nothing to return to.
- **Un-ticking keeps the sets** (WORKLOG D23). The same two deletes keep the raw's payload, verbatim,
  in `withdrawn_activities`, read by nothing but its finders (`db/models.py::WithdrawnActivity`,
  `withdrawn-activity-kept`). A tick that writes that session's completion brings back the newest log
  that still fits the plan, its sets and duration, through the capture route, so the load is what that
  route gives: a set the tick states wins, kept sets fill the rest, and its duration wins if it gave
  one. The answer's `restored_sets` names what came back, and an open form takes it in
  (`strength.js::adoptRestoredSets`) because the log saves whole. The form says a duration only once
  it holds one, so the plan's default never beats the kept one. "Log all sets" on a session with no
  completion saves what is stated first, takes the answer in, and confirms only what stays pending,
  so it never replaces a kept log (WORKLOG D25). A recording of the session carries the sets from its
  first transform, under the rule above and only if it holds none, and keeps them on a retransform
  (`session_reports.py::_take_kept_sets`). A log that no longer fits refuses nothing and stays waiting; one that
  came back stays as history, and so does one a tick stated whole. The payload's words come back only
  as the report above, and its swim report not at all (its words and parse survive in
  `swim_parse_jobs`).
- **One pace unit**: every stored pace is per km, swims included; the screens show a swim per
  100 m (`dashboard/activity_detail.py::shown_pace`, BH-13). A pool swim's pace is over the time it
  swam, its moving time when shorter than the timer (`garmin._swum_seconds`, E-S175).
- `traen import-activities` loads an athlete's pre-device log through this same path.

Stated in code: `sync/manual.py` (the claim in the INSERT; `refuse_a_day_ahead`; carried words),
`completion-claim`, `commands/import_activities.py`, `transformers/manual.py`.

## Athlete input

- **One resolver for the athlete's effort** (`analytics/efficiency.py::resolve_effort`,
  `rpe-resolution`), in the order of bug hunt OD-1: the athlete's post-session record
  (`SessionReport.session_rpe`), then `ActivityResult.rpe` on manual rows only, then the watch's
  `workout_rpe` ÷ 10. Tools publish `rpe` with `rpe_source`, and `watch_rpe` beside it when they
  differ. Never read `workout_rpe` or `ActivityResult.rpe` directly. The dashboard's record shows
  the watch's own answers and asks only what it left out (`efficiency.watch_effort`, D213). The device's other RPE fields
  (FIT 192/193, `perceivedWorkoutEffort`) stay unread (OD-2).
- **Patch semantics.** A field absent from a patch is untouched; an explicit null clears it.
  Test set-then-clear, never set-only. Count described fields, never rows (a blank report row is
  not a report).
- Soreness and pain stay off the post-session form: DOMS peaks 24–48 h later, so a save-time field
  would credit earlier sessions' soreness to this one. Pain belongs to a check-in.
- Stored threshold evidence keeps the old effort-source names ("RPE 9 (session_report)"); print
  them, never compare them.
- **Check-ins** are the athlete's dialogue with their Claude: `create_check_in`,
  `update_check_in`, `answer_check_in` and `list_interactions`; the dashboard renders them on Today
  from `/api/state` and pushes a new one to the phone (WORKLOG D5). Which days one is asked (daily, or
  a planned session's days) is one rule, `interactions/schedule.py`, for every reader
  (`checkin-schedule`).

Stated in code: `db/session_report_models.py` (keyed on `raw_activity_id`; not a completion
store), `interactions/session_report_write.py` (the one upsert) and `session_report.py` (the reads),
`schemas/session_report.py` (`is_blank` vs `is_empty`; 0 is an answer), `web/src/lib/sessionReport.js`
(`undefined` ≠ `null`).

## Wellness

- **Kept as observed** (`sync/wellness.py::_upsert_observation`). An observation replaces its row.
  A vendor gap (a 429, a 5xx, a timeout) never overwrites a stored row; with no row yet it is
  inserted, so the hole is visible. Any other hole replaces a hole, never a reading. A value Garmin
  later withdraws stays in the mirror.
- **Fetched until final.** A day is skipped only when all its rows are stored, none is a vendor
  gap and each was written after the day settled (`_final_days`). A day uploaded after the next
  day's last sync keeps its holes until an explicit `--days` re-pull.
- **The overnight readings and their channels** (WORKLOG D234): the state is read from overnight
  HRV, resting HR and sleep duration (`wellness_view.py::OVERNIGHT_METRICS`); Garmin's composites
  (sleep score, stress, Body Battery) are served when named and are never a channel. A channel is
  persistently adverse on HRV's 7-day trend (concern or alarm) or a 7-day mean beyond MILD in its
  adverse direction (`PERSISTENT_CHANNELS`), every 7-day mean scored against the 28 nights before
  its seven; one night never flags. Any one channel persistently adverse withholds headroom
  (`execution_flags.py::flags_from_rows`); no count of adverse channels is read (the two-channel
  adverse day, m007 F-1, is retired). Headroom's coverage counts a channel only where its reading
  could be scored (`execution_flags.py::WELLNESS_COVERAGE_CHANNELS`). The z-scores have a floor, one table under every z
  (`wellness_view.py::SPREAD_FLOORS`, toolkit TK-C). The thresholds and floors are measured, not
  argued: a change carries a before-and-after rate on the snapshot or seeded noise in its PR.
- A metric that can be negative (a skin-temperature deviation) must narrow the "≥ 0 is a reading"
  line in `wellness_view.wellness_reading`, `sync_health.watch_reading` and
  `sync/wellness._upsert_observation`, and join `NON_NEGATIVE_RANGES` in its test.
- **A recorded illness's days leave the 28-day references** (WORKLOG D221): which days, is
  `plan/items_read.py::illness_spans` alone (`illness-days`); what leaves and what stays, the
  `wellness_view.py` docstring. Each reader takes the days as an input.

Stated in code: `analytics/sync_health.py::WATCH_METRICS`, `wellness_view.py`
(`is_partial_day`, `PERSISTENT_CHANNELS`, `UnobservedReport`), `wellness_view.observed_resting_hr`
(the one resting-HR reader).

## Thresholds

Thresholds are read only through the selection pipeline (`traen/analytics/threshold_state/`,
`threshold-pipeline`); its README is the map.

- **One boundary vocabulary** at the tool edge (toolkit TK-A, `threshold_state/vocabulary.py`):
  `lthr_bike`, `lthr_run`, `hr_max_bike`, `hr_max_run`, `threshold_pace`; old names are refused.
  The database enum and stored plans keep the pipeline's names (`lthr_cycling`, …).
- **One status per anchor**: `current`, `provisional`, `stale`, `unsupported`
  (`threshold_state/status.py::classify`), stated alike in every tool.
- **Coasting in a test** (bug hunt OD-13): the pacing gates judge every reading; when coasting
  alone pushes a gate over, the refusal names the coasting share and says to retest on a trainer,
  a flat road or a steady climb. A window more than 10 % at 0 W (`MAX_ZERO_SHARE`) is refused as
  not a sustained effort. A wrong FTP is worse than none.
- Before moving a `max_cv` or `MAX_MINUTE_BLOCK_CV`, re-run the tests pinned on a real FTP
  test's shape (`tests/traen/analytics/threshold_state/test_output_review.py`); never merge
  the two bounds.
- `declare_threshold` queues its sport's last 180 athlete-days for re-scoring at the next sync
  (`declare.py::RESCORE_WINDOW_DAYS`; `sync_status` shows `RESCORE_QUEUED` until then); older rows
  need `traen db retransform --since`.
- **A page reads its threshold evidence once** (WP19): each protocol test and pool session is read
  once per request whatever the number of days, and a page primes every day it reads in one batch
  before reading them; outside a request memo every read runs at its own date.

Stated in code: `threshold_state/config.py`, `candidates.py` (`BLOCKING_ANOMALIES`; 0 is a
reading; `prime_threshold_reads`), `output_review.py`, `css_review.py`, `battery_review.py`, `declare.py`,
`retest.py` + `RetestConditions`, `service.ZONE_ANCHOR_PRIORITY`, `zones_view.normalise_as_of`,
`test-protocol-registry`.

## The athlete's calendar

- `traen/timezone.py` is the only converter, and `athlete-calendar` holds every stored instant's
  day and clock to it. Classify every clock read: a date key (a Date column, an ISO week) is
  `athlete_today()` resolved inside `use_athlete`; a window over a `UTCDateTime` column is
  `utc_bounds_for_local_days`; an instant stays an instant.
- `db/base.py::UTCDateTime` binds naive values as UTC, so the session zone does not matter. A
  raw-SQL (`text()`) write of a `timestamptz` bypasses it and must bind an aware UTC value.
- Threshold horizons: pass the day; only `zones_view.normalise_as_of` builds the instant, and a read
  that scores an activity takes `threshold_state/horizon.py::scoring_horizon` instead (E-S185). A
  hand-built `combine(day, time.max)` reads the local day as UTC and misses the per-request memo.

## Swim reports (a model call)

An athlete types a pool session as text; one bounded model call turns it into structured sets. Each
stage's rules are in its module's docstring; this section names the decisions and where each is stated.

- **Settings** (`traen/config.py`, whose comments say why each value and hold the measurement):
  `swim_parse_model` and `swim_parse_escalation_model` are `anthropic:claude-sonnet-5-5` (Haiku 5.5
  dropped stated send-offs), at one `swim_parse_effort` (`high`, adaptive thinking), checked for both
  refs when settings are built;
  `swim_parse_samples` = 3; `swim_parse_max_tokens` = 16 000, inside the bound a non-streaming
  Anthropic call can send. On Anthropic because it does not train on API prompts (WORKLOG D199); the
  parse was Muse Spark's contributor tier before, whose terms let Meta use the text.
- **A server job, not a request** (`interactions/swim_jobs.py`, whose docstring states the claim,
  the heartbeat, adoption, hand-back at shutdown and the bounded retries; `detached-model-calls`):
  the request starts a job and answers, so a closed tab loses nothing and a failed parse gives the
  words back.
- **Agreement** (`llm/swim_parse.py`, `parse_swim_report`): the modal agreement form wins, the
  classification is voted among the agreeing samples, a contested set becomes `SAMPLES_DISAGREED`
  for the athlete to pick, and one escalation call is made when no sample is usable. A new
  `SwimSet` field the model writes goes in the agreement form or in the voted classification;
  change the agreement rule only with a paired replay of recorded samples
  (`scripts/eval/swim_parse_replay.py`). `count_word` rides on the chosen sample until its replay
  places it (WP13); the fill's fields are written after the vote and take no part in it.
- **The fill** (`analytics/swim_fill.py`, which states its rules; in the job after the vote, and at
  `/confirm` after the athlete's answers): the parse records what a vague description leaves open
  and never invents a number; the fill completes the sets against the stated totals. Stated numbers
  never move; every filled one is named in its set's `estimated` (dotted on screen), and
  `fill_version` is frozen in the report, so a retransform reads the filled sets.
- **Provenance and CSS** (`schemas/swim_report.py`; `analytics/swim_css.py`, WORKLOG D33): each set
  records which numbers the athlete stated, and **only a stated work pace may ever anchor a
  threshold**. The report freezes the CSS it was checked and filled with, so a retransform replays
  it identically. Its load reads no CSS (`traen/swim_load.py`, D146).
- **The gate** (`analytics/swim_report_gate.py`: no model, no database, no cost) runs on every
  parsed report before anything is written; its docstring says what it checks and what it
  deliberately does not. Dead time and breaks past a quarter of the session ask whether a set was
  missed (`LARGE_DEAD_TIME`, D36).
- Every call is priced in `llm_cost_events` (`accounting.tracked_message`). The billable eval is
  `scripts/eval/swim_parse.py`; CI never runs it. Its second corpus is the athlete's recorded reports,
  labelled by the parse they accepted (`traen swim recorded-cases`, `interactions/swim_export.py`), kept
  outside the repository. `scripts/eval/swim_parse_replay.py` records a live
  run's samples once and replays them for free, as built or under a candidate rule: the paired
  replay.

## Shoe picks (the second model call)

The shoe a planned run of the coming days is to be run in (WP45, D108). **The model names the kind
of run, the code picks the shoe**: one bounded call names which row of the fixed table a planned run
is, and the code takes the shoe from the athlete's active shoes by that row's order of shoe types
(WP46) and the tie rule. A choice the athlete made is never overwritten, and a pick is never deleted.
The rules are in the modules' docstrings:

- `traen/shoes/pick_job.py`: the sweep (`detached-model-calls`; at boot and every 10 minutes, the
  coming 7 days' runs not yet done), the job and its retries, a test as the plan's word, the plan's
  kind when the model gives none, the athlete's kind, a changed prompt asking again, and the re-pick
  with no call when the shoes, the pins or the rules change.
- `traen/llm/shoe_pick.py`: the call (what is sent, the one-value answer, every way of not
  answering, `PROMPT_REVISION`).
- `traen/shoes/rules.py`: the kinds, the table of shoe types, the tie, the pins and the distance
  warning; `traen/shoes/store.py`: a recorded run's shoe, a shoe's distance, and the offer to pin a
  chosen shoe (`offer_for`); `traen/app/shoes_api.py` (`_repick_now`): the re-pick in the same
  request after a shoe or pin write.
- Settings: `shoe_pick_*` in `traen/config.py`, whose comments say why (the eval's arm, E-A77).
  Every call is priced in `llm_cost_events` under `shoe:pick`. The billable eval is
  `scripts/eval/shoe_pick.py` (`scripts/eval/README.md`); CI never runs it.

## The plan: store, writes and validation

The product invariants (the Structured Authoring Contract and the past/done guard) are in
`AGENTS.md`; the contract itself is `docs/mcp/authoring-contract.md`.

- **Two writes, one core** (`traen/coach/write/`). `put_sessions`, the published session
  write, validates just the submitted sessions (schema, authored intensity, the submission guards,
  `STRUCTURE_IN_PROSE`, revision tokens, past/done, duplicates) and returns no `warnings`.
  `plan_revert` (a revision's restore and the whole-write undo) validates what it restores by the
  same rules: the four submission guards, the duration and effective intensity derived again,
  `STRUCTURE_IN_PROSE`; no other week and no season row (plan-store package 5, D168). The
  whole-plan checks and their advisories are gone; `run_session_checks` is the stored weeks'
  advisory suite (the dated audit reads it per week).
- **One write, one id.** Every revision a write cuts carries that write's id (`plan_revisions.write_id`,
  null on rows from before 2026-11), and a session or plan-item id its reason names must exist: an unknown one
  refuses the write, the known ones are stored as `reason_links`, the reason word for word (`traen/coach/write/txn.py`).
- **Two trails, one history and one undo.** Plan items (`traen/coach/items/`) keep their own revisions.
  `plan_history` takes one of a session id, an item id or an ISO week (that week's week item), and
  `plan_revert` an id of either trail or a write id, resolved to the trail that holds it
  (`items.undo.is_item_write`). An item's restore and undo run the item rules alone.
- **Undo a whole write.** `plan_revert`'s `write_id` form on a session write (`undo_write`) inverts every session change
  of one write: a session back to its revision before the write's, a created one removed, a removed one
  back at its place in its week (the end when another session holds it now). It runs a revert's checks
  and guard and derives again, its reads outside the locks as `put_sessions`'; under the week locks it
  checks, in order: every session still as the write left it (changed and changed back is not a change)
  makes an ordinary undo; else a write already undone answers the undo in force; else it is refused. Then
  that its weeks did not move, and the past/done guard again, and it writes in one transaction. A removal is a `(removed)`
  revision holding the last state, not the suffix alone. Its rows carry `reverts_write_id`.
- **The season row is dormant** (`plan_macro`, D9, D169): no product code reads or writes it. A
  one-shot carry-over (D166) moved its profile values (as facts with `declares`), windows (facts
  with `window`) and injuries (a fact and an episode each) into the plan store and was removed
  after its one run; `season-row-dormant` fails any reference. The Profile, the commitment filter and
  the declared weight read the plan store (`traen.plan.items_read`).
- Every comparison of a submission with the stored session goes through
  `derived.baseline(stored, anchors)`: the change kind, the prediction carry-forward, the
  past/done touch and duplicate matching. Skipping it reads a new anchor as an authored change;
  a derived-only difference is no change.
- No code scores availability, and no code authors a `key_session` link, a week's structure or
  its readiness rules: `put_sessions` refuses a new or changed link and carries a stored one.
- Typed date fields must keep resolving to `date`: never change the YAML loader to read one as
  text. The YAML boundary refuses a duplicate key (`plan/file_io.py::PlanYamlLoader`).
- Never tighten `STRENGTH_DURATION_OVER_TOLERANCE_MINUTES` before raising the strength cost
  model's floors: the served strength example sits 1.5 min inside the band, and
  `authoring-contract-examples` fails when it crosses.
- A session-id path parameter is named `session_id` and calls `require_session_id` first.

Stated in code: `plan/validation.py` (the module docstring: submission guards vs the corpus
suite, the hard/quality/easy classes, the asymmetric strength band, the four target gates),
`plan/prescriptions/strength.py`,
`forecast/estimator.minutes_to_store` (derived minutes on every write), `prescription/derive.py`
(effective intensity is derived, never authored), `plan_vocabulary.is_key_session` /
`is_session_id`, `coach/draft.py`.

## Audit, forecast, prescription, prediction

- An audit finding is a flag only when somebody had to pick a number for it; one that only
  replays the athlete's own declaration is never an `AuditFlag`. `plan_audit` keeps the numbers
  and the advisory flags in `audit/models.py::FlagCode`; of the load-change checks only
  `LONG_RUN_SPIKE` is one (MCP pivot D4).
- A test is a hard day.
- **The prediction record is immutable**: a trigger refuses any UPDATE of
  `plan_revisions.prediction`; a later write cuts a new revision. A test that needs a record on
  imported content cuts one more revision (`tests/traen/prediction_fixtures.issue_predictions`).
- The week execution report's planned load is None while any session reads not predicted or
  untimed, or its estimate raised on a prescription it cannot read (`planned_load_unestimated`,
  counted in `sessions_load_unestimated`): a partial sum is not what was expected. An untimed bout takes the authored total's
  remainder, and an untimed recorded load is never compared.
- **A swim send-off times its repeat** (D178, E-S138): one round lasts `repeat.send_off_seconds`,
  shared over the untimed distance children by distance; with a usable CSS the swim keeps its
  pace time (capped at the share) and the remainder reads as a rest step. A distance step with
  neither counts 0 min; the stored minutes are never below the timed steps' sum, and
  `put_sessions` names the steps that count 0 min (`untimed_steps`).
- A field added to `PlannedBout` takes a default: stored `interval_adherence` lacks it until a
  retransform.
- Adherence is stored at sync, and every reader recomputes it (`execution._session_report`): the
  dashboard, `week_review` (its headline as its detail), the execution flags behind it and the
  `thresholds` retest reason, and `activity_detail` each compare the activity with the session the
  week's matching gives it now, on its day's stale-inclusive anchors, the set the sync stored it on
  (`build_threshold_dict(include_stale=True)`), as `session_structure` does, so a stale FTP or a
  provisional LTHR scores alike on each of them. The one exception is a dashboard week outside the
  plan window, judged on today's anchors (`own_day_anchors` off, P4-01). The stored copy names the
  session linked at sync, which the athlete's Claude may since have replaced, so it is read only
  when the recompute raises, and then only for that linked session. Reps are compared only where
  the plan prescribed reps; a declared graded ladder is judged on laps.
- **Two bouts can be two reps** (D163). Without step data, a session whose stream holds two work
  bouts (or two pressed work laps) is two reps, and gets its interval analysis, only on a power or
  speed stream, across a ridden or run recovery, and with both bouts at the upper anchor or above or both at tempo or
  above with a recovery of at least 10 % of the work (`bout_detector._two_bouts_are_reps`, which
  states the rule and its gaps). Otherwise it is one effort, `continuous`, as every two-bout
  session was before.
- **Three or more bouts below tempo are one effort** (D239). On a ride's power or a run's speed, a
  session whose bouts all sit below tempo, with few seconds at tempo or above and, on a run, a grade
  channel that shows no hill reps, read in its bouts and in the gaps between them apart, is one bout,
  `continuous`, so it gets a decoupling figure and a place in the EF trend
  (`bout_detector._one_aerobic_effort`, which states the bars, heuristics measured in the read-back,
  and the gaps). Heart-rate streams and swims keep their structure. A planned rep session so merged
  has no interval analysis; rule 6b reads its reps done as one effort, and the execution flags count
  it under target (`execution._reps_as_one_effort`).
- **A structured session reads the watch's own steps** (WP15). A run or ride whose FIT holds at
  least two `split` messages of the interval kinds (`fit_parser.watch_steps`; a free run's one
  whole-run `interval_active` is no structure) has those steps as its interval analysis's bouts:
  an active step is work whatever its length, the auto-laps inside a step are one, and every step
  is stored (`interval_analysis.watch_steps`). Loads and the session label stay as before;
  the title and the stored lap labels follow the steps (the next bullet). The comparator pairs the
  plan with the watch's steps by the rule `adherence.py`'s docstring states. Without step data,
  today's rules stand.
- **An easy lead-in is no rep** (survey finding M2). In a plan with a repeat, a low-intensity work
  step outside every repeat that leads (trails) the repeated work is the warm-up (cool-down) for
  the comparator, the segment map's `rep:N` and the structure signature; the low domain is read
  off the step's own zone, percent or RPE (`adherence.rep_plan`, which states the cases it leaves
  alone). A rep's duration is on target within the wider of 10 % and 2 s.
- **A run's or ride's title reads what the recording states** (survey finding H2). Its parts come
  from the watch's steps, else the laps the athlete pressed (the auto-laps before a press merge
  into its part, each part typed by the zone rule), else one steady part: auto-laps are never reps
  (`session_parts.py` states the order). On a stepped session the stored lap labels take their
  step's kind, set after the bout detector; without steps they stay the zone rule's, which the
  threshold-test match and benchmarks read. Swims and multisport files keep the lap path.
- **A title prints a duration as measured**: seconds under a minute, whole minutes within 2 s of
  one, `m:ss` under 10 min, whole minutes half up from 10 (29b's D-3; E-S131's ±1 s each end;
  `title_generator.py::_format_duration`).
- The audit's prescription section stays at most 2,500 characters for a ten-session week, as sent.

Stated in code: `audit/dated.py` (two clocks; three finding lists; a draft overlays the prior
week), `audit/anchors.stale_bands` (staleness on the evidence date), `audit/spacing.py`,
`audit/ramp.py`, `prescription/analysis.py`, `plan_vocabulary.WORKOUT_TYPE_TABLE`,
`intensity_resolver` (anchor-free percent and zone; the open-bottom rule, bug hunt OD-10),
`forecast/estimator._hr_anchored_tss`, `forecast/projection.anchor_day_inputs`,
`response/expected.py`, `analytics/prediction/`, `adherence.py`.

## Reads the tools serve

- The session toolkit's comparator runs live (`session_analysis/subject.py::load_subject`) on the
  current prescription; never align from the stored `interval_adherence`. Its results describe
  the numbers, never the athlete's state (`session-assessment-vocabulary`).
- `activity_detail` publishes traen's load only, beside Garmin's training effect (toolkit TK-B).
  `recent_activities` filters by `since`, `until`, `sport` and `title`.
- `athlete_overview` (also `traen tool athlete_overview`) is measured data only (`overview-measured-only`);
  its `load`, `ctl`, `atl` and `tsb` are the stored ones `training_load` gives, and its `fx_` columns
  are `overview/fixed_load.py`'s re-score on today's anchors, for the brief alone, never written back
  (D228; the rule in `overview/sections_training.py`).
- Screens and tools share one read memo per request (`traen/memo.py`, tenant-keyed). The six
  dashboard pages are also kept across requests, per athlete, until a write to what they read
  (`traen/pages/cache.py`, which states the rule; WP21), and the ones the athlete opens are
  rebuilt where the write lands: after each athlete's pull in `traen sync`, by the app's listener
  on the data-version notification, and at local midnight (`traen/pages/rebuild.py`; WP22). The
  tools are never cached.
- **A table a page reads moves the athlete's data version.** Every writer of such a table, raw
  SQL included, moves it through a database trigger. A new table with `athlete_id` counts as
  read and gets the trigger in its migration, unless it joins `UNREAD_TABLES` because no page
  reads it (`page-cache-reads`, `tests/traen/pages/test_page_cache_schema.py`).

Stated in code: `session_analysis/*.py` (segment id grammar, refuse never truncate, absence never
zero, own-day anchors), `schemas/segment_id.py`, `stat_vocabulary.py`, `activity_view.py`.

## Ledgers that stay

- **The capability ledger is gone**: #662 (WP30) removed its derivation and its readers, and
  `c07893e12031` (WP32) dropped its table, `capability_observations`, with the enum types only
  it used. Its rows come back only by running the removed code from git history
  (`git show eeb8e17da^:traen/analytics/capability/`).
- **`analytics/capability/evidence_key.py` must stay importable**: applied migration
  `a9c2e4f7b1d3` imports it on every fresh `coach upgrade`.
- Retired enum labels stay in Postgres, because an enum member cannot be dropped in place;
  `alembic check` does not compare enum members, so a new member needs its own `ALTER TYPE …
  ADD VALUE` migration.
- **Fuelling and environment** are pure planning bands: environment describes and never adjusts
  (`environment-purity`); fuelling rates are declared, never scored.
- **Standing commitments** (the commute) are operator configuration written with
  `traen commitments` (MCP pivot D1): expanded on read, never stored in a week, matched to
  activities on read by `raw_activity_id` (`commitment-authorship`).

## Repairs and censuses

Repairs change stored history, so each needs the owner's approval. Nothing deletes a row:
un-superseding is the owner's call case by case, and duplicates are recorded, never removed.

- **Retransform.** Run `traen db retransform (--since D | --all-history) [--sport S] (--athlete S |
  --all-athletes) --dry-run [--detail] [--reverse]` first: it runs in memory on a read-only engine
  at the live schema and prints JSON keyed by athlete (what it carries:
  `traen/sync/retransform_dry_run.py`). The owner approves; then run it without `--dry-run`,
  between `mirror-sync` slots. There is no per-activity selector:
  to re-score specific rows, mark their raws `processed = false` (as `commands/db.py` does by date)
  and retransform. A pass runs in start order, then by id (`traen.sync.service.in_start_order`,
  which the dry run runs too, or with `--reverse` backwards), so it is deterministic. A day's
  thresholds read only earlier days' activities, already rewritten (`scoring_horizon`, E-S185), so
  one pass needs no second phase and a second pass changes nothing.
- **Wellness re-fetch.** `traen sync --athlete S --days N` re-fetches every day, about five calls
  a day (400 days ≈ 2,000 calls, 10–35 min), under the sync lock. Never in a scheduled slot.
- **Censuses** (`scripts/perf/tool_call_census.py`) connect only through
  `scripts/census_db.py` (`census-read-only`): `TRAEN_CENSUS_DSN` as `claude_readonly`
  (`NOBYPASSRLS`), `TZ=Europe/Copenhagen`, read-only transactions, a failure printed as its type
  and SQLSTATE only. Census the source, not the store under suspicion. The load census is a
  command instead (`traen db load-census --athlete S`, what it reads: `traen/sync/load_census.py`),
  so it runs in-region on the deployed build, on `retransform --dry-run`'s read-only engine.
- **The bug hunt's repairs** (R1–R11, in the bug hunt's record: the [wiki index](README.md) says where; the
  open ones are listed in `WORKLOG.md`). R11, the rows below the HR floor, ran with the
  full-history retransform of 2026-11-30, and its census retired with it. R3 and R5 need no run: the owner found nothing to apply to R3,
  and each future session's next write stores its re-derived minutes for R5. R6's census SQL joined a table the cleanup drops, and the capability
  ledger it rebuilt is gone with its command (#662). R8 (Garmin-to-Garmin dedupe) waits on OD-6, and R9 (device
  strength sets and swim reports) on OD-3 and OD-4.
