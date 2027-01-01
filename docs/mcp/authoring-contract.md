# The Structured Authoring Contract

What a planned session must look like for `put_sessions` to accept it on the first
try. `plan_session` and `plan_week(full=true)` return sessions in exactly the format
`put_sessions` takes, so read → edit → write round-trips verbatim.

## The one rule

Every fixed quantitative fact — rep count, per-rep distance or time,
prescribed rest, prescribed intensity — lives in a **structured field**
(`repeat.count`, a work child's `prescription`, a `recovery` child,
`targets`), never only in a `description`. An interval pattern (`6x800m @
3:20/km`, `rest 20 s`, `90s jog recovery`) in the description or
`open_instruction` of an `intent: work` step is `STRUCTURE_IN_PROSE` — an
**error that blocks the put**. So is a rep scheme (`6x800m`), or a `+`-joined
set adding up to the step's distance, in a step with no `intent`, which is read
as work; and a rep scheme in the session's `description` when its structure is
empty or holds only warm-up, cool-down and rest steps. A timed easy cue in
those two (`15 min easy jog`, `walk 1 min`) stands. Descriptions hold short
qualitative cues only ("relaxed turnover", "cap the last rep if HR drifts"). Warm-up, technique, and recovery aggregations may
summarise drills in prose.

## Writing: `put_sessions`

One call writes any number of sessions in ONE transaction: all or none.

- `items`: each `{session_yaml, base_revision}` — one session in the format
  below, `day` its ISO date. `base_revision` is the token `plan_session` or
  `plan_week(full=true)` returned for it; to create one, leave `id` out and pass
  `"new"`.
- `remove`: each `{session_id, base_revision}`. Nothing is removed unless named;
  `plan_revert` restores a removed session, at the end of its week.
- `brief`: required, the `brief_token` from `plan_brief` ("Plan items" below).
- `reason`: kept with every revision the call writes. An item or session id in it
  must exist.

A new `day` moves a session, across weeks too; a session new to a week goes after
the ones already in it. A session that moved since your read is REFUSED, naming
its current token: re-read, fold your change into what comes back, and write
again — never re-send your copy unchanged, never invent a token. A success returns
`dose` first (what changed, the 28-day state, each week's facts), then each
session's new `base_revision` (for the next write) and `status`:
`created`, `updated`, `unchanged`, `existing` or `removed`.

Also refused, with nothing written:

- a fault in a session (the rules below), named with its repair;
- a change to a session dated before today or already done: that is the record;
  what the athlete did goes through `log_activity` and `record_session_report`;
- a session with no `id` whose date, sport and title match a live one's: that
  session is the answer (`existing`) when the content is the same, and the write
  is refused when it differs. Send its id to change it; `allow_duplicate` adds a
  second.

The write derives a run, bike or swim session's `estimated_duration_minutes`
from its structure, and `general_info.effective_intensity`, which is never
authored (refused). A `general_info.key_session` link is carried as stored and
never set here.

## Checking a change first: the draft

`plan_audit(draft=…)` and `training_forecast(draft=…)` read the plan as a
`put_sessions` call would leave it, writing nothing. The draft is that call's
payload without its tokens: each item one session's YAML exactly as
`put_sessions` takes it, and the ids of stored sessions to leave out.

```json
{"items": ["id: s_a1b2c3d4e5\nday: '2026-10-22'\nsport: run\n..."], "remove": ["s_f6g7h8i9j0"]}
```

An item with a stored `id` replaces that session wherever it is; one without an
id is new, unless a live session holds its date, sport and title: with the same
content it is that session, counted once, and with other content the write
refuses it. The draft is refused only when it cannot be laid over the plan: an
item that does not parse, an id named twice, a removal that is not on record.
The audit's `submission_blockers` are what `put_sessions` would refuse in the
sessions themselves (the rules below, that duplicate, and a new item repeating
an earlier one's date, sport and title). Some refusals come only from the write,
among them the tokens, a `general_info.key_session` link the session did not
carry, and a change to a past or done session; the write's refusal text is the
authority.

## Session envelope (every sport)

```yaml
id: s_a1b2c3d4e5        # "s_" + 10 lowercase alphanumerics; omit to have one minted
day: '2026-10-20'        # the session's ISO date; a new date moves it
sport: run               # run | bike | swim | strength | other
title: "Threshold 3x10"
purpose: one-sentence coaching purpose
prescription: <sport-specific — below>
```

## Run / bike / swim prescriptions

```yaml
prescription:
  description: short qualitative framing of the session
  general_info:
    title: "Threshold 3x10"
    purpose: raise sustainable threshold pace
    workout_type: threshold      # vocabulary per sport, below
    estimated_duration_minutes: 60.0   # derived at write time; author it when steps cannot be timed
    difficulty: 7                # 1-10
  session_structure:             # a list of steps
    - type: segment              # segment | repeat | block
      name: Warmup
      intent: warmup             # warmup | work | recovery | cooldown | technique
      activity: jog              # vocabulary per sport, below
      prescription: {mode: time, time_minutes: 15.0}   # mode time | distance | open, with time_minutes | distance_meters | open_instruction (swim also time_seconds)
    - type: repeat
      name: 3x10min
      intent: work
      repeat: {count: 3}
      children:
        - type: segment
          name: Threshold rep
          intent: work
          activity: run
          prescription: {mode: time, time_minutes: 10.0}
          targets:
            intensity: {percent: 98.0, of: threshold_pace}
        - type: segment
          name: Float
          intent: recovery
          activity: jog
          prescription: {mode: time, time_minutes: 2.0}
          recovery: {style: jog}
    - type: segment
      name: Cooldown
      intent: cooldown
      activity: jog
      prescription: {mode: time, time_minutes: 8.0}
```

### Fuelling — a quantified dose is structure, not prose

A session-level `fuelling` block (run/bike/swim only), sibling of
`session_structure`. **A quantified fuelling dose in a `description` is
`FUELLING_IN_PROSE`**, which blocks the put. Prose keeps the qualitative half
("fuel from the first hour", product names, timing); the numbers live here:

```yaml
fuelling:
  carbs_g_per_h:  {min: 60, max: 60}    # a point is min == max
  fluid_ml_per_h: {min: 500, max: 750}  # a range; min-only = "at least",
  sodium_mg_per_h: {min: 300}           # max-only = "up to"
  notes: "start in hour 1; gels he has trained with"
```

Rates per hour, never session totals, and at least one dose. The during-session
dose only: no pre-session meals, daily intake or recovery nutrition.

### Intensity targets — exactly one of zone / percent / offset

The modes are alternatives: a repeated `intensity` is refused. Zone mode, for
easy and steady work:

```yaml
targets:
  intensity: {zone: Z2, of: ftp}
```

Percent mode, for precise intervals: `intensity: {percent: 106.0, of: ftp}`.
Offset mode, for swim pace bands: `intensity: {offset: "+5s/100m", of: css}`.

- `of` names the session's own sport's anchor: run `threshold_pace` |
  `lthr_run`; bike `ftp` | `lthr_bike`; swim `css`. Another sport's anchor is
  `TARGET_ANCHOR_WRONG_SPORT`, a zone that anchor's zone set does not hold is
  `TARGET_ZONE_UNKNOWN`, and an RPE outside 1–10 is `TARGET_RPE_OUT_OF_RANGE`:
  each refuses the put. `thresholds` lists the zone names each anchor holds.
- An `offset` is a pace band: its `of` is the sport's pace anchor (run
  `threshold_pace`, swim `css`). An offset of power or HR is
  `TARGET_OFFSET_NOT_PACE`, refused the same way; use `percent` or `zone` there.
- **`percent` is a WHOLE-NUMBER percent** — `106` means 106% of FTP, never
  the fraction `1.06`. Physiological bounds are enforced: bike 20–300,
  run 20–170, swim 20–150; a fraction-style value is rejected with a hint.
- Duration derivation: time steps count directly. A distance step is timed
  from its sport's speed anchor (threshold pace, CSS) and its intensity, and
  only while that anchor is usable for targeting in `thresholds`; a swim repeat
  with a send-off is timed by it instead. A step neither times counts 0 min, as
  does an open step: give the session `estimated_duration_minutes` (it stands
  whenever it is at least the timed steps' sum), or `put_sessions` lists the
  step under the session's `untimed_steps`.

### Swim sets on a send-off

A swim `repeat` takes `send_off_seconds`, the clock each rep starts on:
`repeat: {count: 8, send_off_seconds: 205}` is "8 × 200 on 3:25". One round lasts
exactly the send-off, with no anchor needed, so write no rest step inside it: the
rest is what the clock leaves (a timed child is taken out of the send-off).

### Swim drills and kit

Kit is a step's `equipment` (`pull_buoy`, `paddles`, `fins`, `kickboard`,
`snorkel`, `tempo_trainer`, `band`), or a `repeat`'s for every rep; a drill step
names its drill in `drill_info: {drill_name, focus_cue}`. The app shows these.
Rotating drills: a `block` of one `repeat` each.

### One measure per bout — chosen by rule

Each work bout carries ONE authored measure, picked by what the work is:

- **Reps of about 3 min or less, and any work above threshold:** power (bike),
  pace (run, swim) or RPE — never heart rate. Within a short rep HR lags the
  work and over-reads the recoveries, so HR time overstates what a 30/30 did.
- **Steady work at or below threshold:** power or pace. Holding HR constant
  quietly cuts the work rate as HR drifts up. Target HR only where power or
  pace is unreliable (trails, no power meter) or deliberately as a heat
  guardrail; the app then shows the matching power or pace as an estimate.
- **Swims:** CSS pace (`percent` or `offset` of `css`) or RPE, never HR.
- **No usable anchor** (none `current` in `thresholds`): RPE only, never a percent
  of an anchor the pipeline does not stand behind.

`plan_audit` flags HR on a short rep or above threshold as
`HR_TARGET_UNSUITABLE` (info). An RPE is `targets.rpe: {min, max}` on the 1–10
scale; beside an intensity target it is kept as your feel cue, not a second
target.

### Per-sport vocabularies

| sport | `workout_type` | `activity` (steps) | recovery `style` |
|---|---|---|---|
| run | easy, long, tempo, threshold, vo2max, speed, hills, fartlek, recovery, race_prep, test, mixed | run, jog, walk, rest, drill, strides, hill_rep, mobility | standing, walk, jog |
| bike | endurance, recovery, tempo, sweet_spot, threshold, vo2max, anaerobic, sprint, over_under, skills, race_prep, test, mixed | ride, easy_spin, recovery_spin, climb, sprint, coast, rest, drill | easy_spin, coast, full_stop |
| swim | aerobic_endurance, threshold_css, vo2_aerobic_power, sprint_speed, race_pace, recovery, drill, open_water, test, mixed | swim, kick, pull, drill, easy_swim, backstroke, scull, rest, build | — (use rest segments) |

A `test` names its protocol in `general_info.test_protocol_id`, and only a test
carries one (`TEST_PROTOCOL_MARKER` otherwise).

## Strength — a different shape

Strength sessions use `blocks` (not `session_structure`) and require
`equipment_needed`:

```yaml
prescription:
  description: heavy lower-body maintenance dose
  general_info:
    title: "Lower strength"
    purpose: durability
    workout_type: lower        # full_body | upper | lower | push | pull | hypertrophy | strength | power | endurance | mobility | rehab | mixed
    estimated_duration_minutes: 40.0
    difficulty: 5
    equipment_needed: [barbell, rack]
  blocks:
    - block_type: main            # warmup | main | accessory | finisher | cooldown
      title: Main lifts
      format: {kind: straight_sets}   # straight_sets | circuit | flow | superset | cooldown
      items:
        - type: exercise          # exercise | note
          title: Back squat
          priority: must_do       # must_do | nice_to_have — required on EVERY item
          program_exercise_id: back-squat       # stable across sessions; progression identity
          prescription_id: lower-a-back-squat  # stable for this program slot
          dose: {mode: reps, sets: 4, reps: {min: 5, max: 5}, rest_after_item_seconds: 150, side: bilateral}
          effort_target: {mode: rir, min: 2, max: 2}
          load_prescription: {mode: kg, min: 90, max: 90}   # one rep's load, paired implements combined
```

(`plan_session` on a stored strength session shows the optional fields.)

### `estimated_duration_minutes` is checked against the blocks you wrote

Strength minutes are not derived, so the number you type is the one the plan
uses. Cost it first:

- **work** — what the dose DECLARES: a timed set's `dose.seconds`, or reps × the
  seconds per rep of a `dose.tempo` (`5 × 1-0-1-0` is 10 s). A dose
  that declares neither is charged a **40 s default**; an `each_side` set costs
  twice.
- **20 s set-up per set**.
- **rest between sets** — `dose.rest_after_item_seconds`, `sets - 1` times (a
  `circuit`/`superset`/`flow` block rests `format.rest_between_rounds_seconds`
  per round gap instead); a **90 s default** where none is declared.
- **1 min between exercises**.

Eight exercises at four sets with 2 min rest is **87 minutes**.

The **declared minimum** is the declared work plus the prescribed rest.

| your number vs the computed total | verdict |
|---|---|
| more than **10 min short** of the DECLARED minimum | `STRENGTH_DURATION_UNDERESTIMATED` — refused: raise it, or cut sets, exercises or rest |
| more than 10 min short of the full total, the declared minimum fitting | `STRENGTH_DURATION_OPTIMISTIC` — **a warning, never a refusal**; do not cut prescribed work to satisfy an estimate |
| more than **30 min over** the full total | `STRENGTH_DURATION_OVERESTIMATED` — refused: lower it, or author the work that fills the window |

`plan_audit(draft=…)` returns a refusal, with the computed total, under
`submission_blockers`, and the warning under `warnings`. Declare
`dose.rest_after_item_seconds` on every multi-set exercise, and `dose.seconds` (or
`dose.reps` with a real `dose.tempo`) where the work is short.

**One rep max.** `query_training_data`'s `strength_exercises` estimates each
lift's one and three rep max; before a test it can read high for an endurance
athlete. Test only a lift with `testable` 1 trained in recent weeks, on a machine,
in a rack with safeties or with a spotter: 5 reps at 50 % of the one rep max, 3 at
70 %, 2 at 80 %, then at most six singles from 90 %, 3 to 5 min apart. The reps
left after each set the next: 5 % more with two or more, 2.5 % with one, done at
none or a miss (miss the first: 5 % off, once). Log every single with the
`actual_effort` they stated: rir 0, or a miss at the next step, makes it a max.

Recurring exercises carry both stable ids: `program_exercise_id` (the movement
across sessions, e.g. `back-squat`) and `prescription_id` (its program slot);
never match on titles. `dose.side` is required: `each_side` means reps per side,
`alternating` the total.

`priority`, `must_do` or `nice_to_have`, required on every item, a `type: note`
too, says what survives a session cut short: a strength session is done at 85 %
of its `must_do` sets.

## Strength sets: `log_activity`'s `strength_sets`

One object per set the athlete reports, only when `sport` is
`strength` (at most 300 sets).

| Field | Required | Meaning |
|---|---|---|
| `block_index` | yes | 0-based block in the session's `prescription.blocks` |
| `item_index` | yes | 0-based exercise in that block's `items` |
| `set_index` | yes | 1-based set number of that exercise |
| `title` | yes | the exercise as the plan names it, or as the athlete said it (≤ 120 characters) |
| `mode` | yes | `reps` or `time` (the item's `dose.mode`) |
| `status` | yes | `done`: exact actuals, a missed lift 0 reps; `as_prescribed`: the target was met, no numbers invented; `skipped`: no work |
| `load_unit` | yes | `kg`, `lb`, `bodyweight` or `assisted` (the item's `load_prescription.mode`) |
| `load_semantics` | yes | `external` with kg or lb; `bodyweight` or `added_to_bodyweight` with bodyweight; `assistance` with assisted |
| `side` | yes | `bilateral`, `each_side` (reps per side) or `alternating` (reps in total); the item's `dose.side` |
| `actual_reps` | a `done` reps set | exact reps, 0–1000 |
| `actual_seconds` | a `done` time set | exact seconds, over 0 and up to 3600 |
| `actual_load` | no | one rep's load in `load_unit`, paired implements combined, 0–2000; never with `bodyweight` semantics |
| `program_exercise_id`, `prescription_id` | no | the plan's stable ids, when it has them (progression trends rely on them) |
| `actual_effort` | no | `{"mode": "rpe" or "rir", "value": 0–10 in steps of 0.5}`, only as the athlete stated it |
| `notes` | no | the athlete's note on the set, ≤ 500 characters |

- Each `(block_index, item_index, set_index)` appears once.
- An `as_prescribed` or `skipped` set carries no actuals. An `as_prescribed` set, and a
  `done` set without `actual_load`, count at the planned value when the plan names one
  number, not a range.
- A reps set carries no `actual_seconds`, and a time set no `actual_reps`.
- When the session is a planned strength session, use the plan's coordinates (from
  `plan_session`), so the week review compares set by set. Otherwise number the blocks and
  exercises in the order the athlete gives them.

```json
[{"block_index": 0, "item_index": 0, "set_index": 1, "title": "Back squat", "mode": "reps",
  "status": "done", "actual_reps": 5, "actual_load": 82.5, "load_unit": "kg",
  "load_semantics": "external", "side": "bilateral"}]
```

## Plan items

Everything about the plan but its sessions is a plan item, one of thirteen kinds:
`week`, `goal`, `schedule`, `profile`, `phase`, `rule`, `fact`, `hypothesis`,
`episode`, `review`, `assessment`, `note`, `ask`. A step that waits on a check is
a line in a week's `intent` or a phase's `method`; a claim to test is a
hypothesis.

Examples are invented and teach format only; their values recommend nothing.

### Read before write

- `plan_brief` first: its `brief_token` is `put_plan_items`'s and `put_sessions`'s
  `brief`. A session write leaves it good.
- An item is replaced whole: change the YAML `plan_items` returned and send it
  with its `base_revision`, never a copy from recall.
- `put_plan_items` writes at most 50 items, all or none. A create has no `id` and
  `base_revision` "new"; a repeated create returns the item already there
  (`existing`). An id that another item of the same call would get is unknown
  until the call returns: a fact is written before the episode that rests on it,
  in two calls, and so is any other parent.
- There is no delete: close by `status` (`withdrawn` for one written in error).
  `confirm` names items kept as they are after their parent's dates changed, or
  after a second look at an assessment.
- `reason` is kept with every revision. It says what changes and why, naming the
  ids it rests on; for a session, what the change does to its purpose and dose. An
  item or session id in it must exist and is kept as a link.

### Drift

The brief lists drift one finding a line, kind first, ten at most.

- `gap`: an event in no phase, days between phases, or a coming week with no week
  item: write it.
- `written before its parent changed`: rewrite the item or name it in `confirm`.
- `measure moved`: a threshold or test review under it changed: rewrite or
  `confirm`.
- `loose end`: an open item linking a closed one, a fact whose replacement was
  withdrawn, a copy of another open item of its kind, or an open hypothesis or
  episode with no stated check day. And a rule the athlete set with no episode: if
  they are hurt or ill, name the episode; else write it as a `profile` or
  `schedule` item and close the rule as superseded, in one call.

### Silence and history

- A required text may say exactly `not stated`; so may `set_by`, `sports`,
  `review_on`, `check_on`, `next_check_on`, `waits_on`, `said_on` and
  `closed_on`. It fills a silence and never replaces something stated. An
  optional field with nothing to say is left out, never blank.
- Never substitute a day for an undated statement: it is neither recent nor
  lapsed, and supersedes nothing by date. A partial date stays in `context`. What
  is said in this conversation carries today's day. A day learned later makes a
  new fact.
- `after_the_fact: true`, on a create only, records history closed: a week or
  phase already past (which needs it), a hypothesis supported, refuted or
  inconclusive, a goal
  `done`, `did_not_finish` or `did_not_start` dated before today, a review dated
  before today. Such an item gets no measures stamp and never reopens. A live
  item cannot take the flag.
- A past week or ended phase changes in nothing, but a withdrawn past week
  recorded after the fact is corrected by an update of that item; a review only
  to `withdrawn`; a closed hypothesis not at all.

### Texts and their caps

A text is at most 600 characters, with these exceptions: `title`, `site` and
`when` 120; a phase's `method` 4,000 over all its entries; `what_happened` 3,000;
a note's `text` 4,000 (1,500 with `card`); a schedule's, a profile's or a
deviation's `note` and a lesson's `text` 300. A reason is at most 2,000. A
measured number is never restated in a text: name the measure. A session's sets
and rests go in the session. At most: sports 5, activity_keys 8,
facts 50, hypotheses 30, hours 168, target_time_s and official_time_s 2,592,000.
Days lie in 1900 to 2200.

### week

One per ISO week. `status`: set | withdrawn.

```yaml
kind: week
status: set
week: 2027-W10
role: hold              # step | hold | unload | taper | off
intent: Keep the usual days around the work calendar.
# optional hours: {min, max}, planned training hours over all sports
```

The roles are traen's own words for the direction of the week's planned load
against the week before's: `step` above; `hold` about the same, within 10 %;
`unload` below, to recover (a recovery week is `unload`); `taper` below, before an
event; `off` no planned training. The 10 % band describes `hold` and is no
progression limit. One role covers all sports: the intent says where they
differ. A race week or a test week is not a role.

### goal

What the athlete wants, in their words. `title`, `on`, `priority`, `target` and
`target_time_s` are theirs: they edit them, and drop a goal, on their Profile;
you change them only to record what they said. `goal_type` says how its success
is judged:

- `event`, the default: a day to be ready for, with `on` and `priority`.
- `performance`, a level to reach; `skill`, something to be able to do; `habit`, a
  regularity to keep; `maintenance`, a level to hold. These are ongoing: no
  `priority`, and a `review_on`, the day the goal is next judged, moved on at each
  review. A day named without an event ("by June") is said in `target`, with
  `review_on` on it.

`status`: planned | done | did_not_finish | did_not_start | dropped | withdrawn
(the two `did_not` are an event's).

```yaml
kind: goal
status: planned
title: Harbour 10 km
on: 2027-06-20
priority: B             # A | B | C
target: Finish it.
role: A day out with the club.
# optional: target_time_s, course, sources, measures (the target's basis),
# supports, activity_key (the race's activity), official_time_s (done only)
```

```yaml
kind: goal
status: planned
goal_type: skill
title: Row on both sides of the boat
review_on: 2027-05-10
target: A whole outing on the other side, without help.
role: Beside the running, which leads.
supports:               # what the coach develops for it, at most 6
  - capability: Balance on the new side
    why: The boat tips at each stroke.
# optional: sources, measures; once done: on (the day it was reached or last
# held), outcome (what showed it; required), rests_on (a fact, required for a
# skill: the athlete's own word)
```

Judging an ongoing goal, on its `review_on`, in a review about it:

- Give a first look time to show something: about eight weeks for a strength
  level, four whole weeks for a habit, four to six for a level kept. Until then say
  what has changed, not whether it is on track. What no measure shows, follow with
  a check-in.
- A level is reached the day it is done. A set ticked as planned carries the plan's
  numbers: ask before you close a goal on it. Until then one better or worse set
  may be the test's own error: "not shown yet", never "no progress".
- A skill is learned when the athlete says they can do it on a later day, without a
  drill or a cue, where they want to use it, and more than once.
- A habit is not judged on one short week, least of all one with illness or one the
  plan itself held short. A week with no session is taken up in that week's review:
  ask what happened and make the next session easy to do. Weeks kept are regular
  training, not proof that a habit has formed.
- A level kept has fallen when two later days, measured as at the start, both lie
  below it by clearly more than the test's own error (about one and a half times
  it). `exercise_best` starts from the best of 84 days, and ordinary days fall short
  of such a best: compare it with the best of about as many later days, or plan a
  fresh test. Where the brief says nothing is newer than the beginning, the level is
  neither held nor lost.

When goals compete and one must give way, the athlete's answer goes in `role`.

### schedule

The athlete's own week: what they can do when. They edit it on their Profile (My
week); you change it only to record what they said. `status`: standing | ended |
withdrawn. `schedule_type`:

- `time`: the most training each weekday holds, in minutes, strength and rehab
  included, travel and changing not. A limit, never a target. A day left out is
  not stated; 0 is no time at all, and a rest day they asked for is a `profile`
  limit. One stands at a time.
- `fixed`: a session tied to a weekday, such as a club night. Plan it as a
  session; until then its day counts it, but not in a stretch that says its own
  time.
- `dates`: a trip, a closure or another stretch of days, from `starts_on`, or with
  `when` in their words while no day is set. `minutes` is the most each of its
  days holds, or `usual`; without it a closure leaves the usual time, and a
  stretch that closes no sport leaves the time not stated. `sports_closed` takes
  a standing commitment of those sports off too.

A planned day 5 minutes or more over its time, or holding a closed sport, is said
to you and to them; nothing is refused. A sport that fits only some weekdays or
hours goes in `note`. A sport an injury or a clinician stops is a rule; a closure
beside it lifts nothing when it ends.

```yaml
kind: schedule
status: standing
schedule_type: time
day_minutes: {mon: 50, tue: 50, wed: 50, thu: 50, fri: 50, sat: 240, sun: 240}
# optional in all three: note
```

```yaml
kind: schedule
status: standing
schedule_type: fixed
title: Rowing club
weekday: tue
sport: other
minutes: 75
coached: true           # someone else sets the work
```

```yaml
kind: schedule
status: standing
schedule_type: dates
title: Cabin week
starts_on: 2027-04-05
ends_on: 2027-04-11     # left out: open-ended
minutes: 45
sports_closed: [swim]
```

### profile

What the athlete says of themselves that holds until they change it. They edit it
on their Profile; you write one only to record what they said. `status`: standing
| ended | withdrawn. `note`: why and until when, if they said. `profile_type`:

- `limit`: training they will not do, or not beyond; never a least amount. Plan
  inside it. Where it stands in a goal's way, say so and let them decide.
- `preference`: how they want things done, a test protocol included. Follow it;
  where the goal needs otherwise, say why and let them choose.
- `equipment`: what there is to train with, or what they lack. What is not listed
  is unknown, not missing: ask. Shoes have their own list in the app.

What they can do when is a `schedule` item. A limit they set for an old injury or
a lasting condition is theirs; a present one's or a clinician's is a `rule`.

```yaml
kind: profile
status: standing
profile_type: limit     # limit | preference | equipment
title: No treadmill runs
# optional: note
```

### phase

Whole weeks, `starts_on` a Monday and `ends_on` a Sunday, at most 732 days; set
phases share no day. `status`: set | withdrawn.

```yaml
kind: phase
status: set
title: Spring
starts_on: 2027-03-01
ends_on: 2027-03-28
purpose: Regular training around a busy work month.
rhythm: not stated
method:                 # keys: run | bike | swim | strength | other | all
  all: not stated
# optional: fuelling, planned_tests
```

### rule

A limit on training, or a way to plan it, that a present injury or illness or a
clinician sets; it applies again until lifted. Set by the athlete, it names its
`episode`; with none it is a `profile` item. `status`: in_force | lifted |
superseded | withdrawn. A `restriction` holds training back; a `plan` rule says
how training is planned. A restriction also states `protects` and
`missing_report`; a plan rule states neither.

```yaml
kind: rule
status: in_force
title: Downhill running
rule_class: restriction # restriction | plan
set_by: clinician       # athlete | clinician | not stated
sports: [run]           # a list of run, bike, swim, strength, other | all | not stated
review_on: 2027-06-30   # a date | standing | not stated
limit: No downhill running.
reason: Their physiotherapist asked for it.
lifts_when: The physiotherapist says so.
protects: The knee.
missing_report: not stated
# optional: phase, episode (item ids); a phase that is not current takes the
# rule out of the brief's in-full part
```

`missing_report` says what to assume when the athlete has not reported; where it is
"not stated", ask. A rule limits only the sports and the limit it names; where
`sports` is "not stated", do not assume all or none: ask; where `set_by` is "not
stated", ask before you loosen it. Past its `review_on` a rule still holds. A
clinician's cue or advice is not a limit on training.

### fact

What the athlete or a clinician said. `quote`, `said_on`, `said_by` and
`relayed` are sealed: a correction is a new fact, named in the old one's
`superseded_by`. So is a `schedule` or `profile` item that now says all it said,
unless an open episode or goal rests on the fact; such an item needs no fact
beside it. `status`: standing | superseded | withdrawn.

A profile value the athlete states goes in `declares`, one per fact; the latest
said counts: `descriptor` (text, 80), `born_on` (a past day), `height_cm`
(100-250), `weight_kg` (25-250), `resting_hr` (whole bpm, 31-119), `hrv_ms`
(1-300). A Garmin value of that day or later replaces it on the Profile. A
maximum HR goes in `declare_threshold`.

```yaml
kind: fact
status: standing
said_on: 2027-02-26     # the day it was said | not stated
said_by: athlete        # athlete | clinician
relayed: false          # true: a paraphrase, not word for word
quote: I weigh 68 kg now.
declares: {name: weight_kg, value: 68}
# optional: context
```

### hypothesis

Your reading, its `claim` sealed. A hypothesis's would_change names a measure, a
direction and a size beyond noise, or says the noise is unknown. `status`: open |
supported | refuted | inconclusive | withdrawn. Closed, it states `outcome`.

```yaml
kind: hypothesis
status: open
claim: Evening sessions are the ones that get missed.
check_on: 2027-03-29    # a date | not stated
measures:
  - {measure: done_of_planned, iso_week: 2027-W10}
evidence: not stated
would_change: done_of_planned going up with mornings only; the noise is unknown.
# optional: outcome, once closed
```

At its check date set it beside the measured data and the reports, and close it with
the evidence.

### episode

An injury or illness, resting on the fact holding the report; never from data
alone. `status`: active | monitoring | resolved | withdrawn. Resolved, it states
`closed_on`.

```yaml
kind: episode
status: active
episode_type: illness # injury | illness
site: not stated
onset: not stated # a date | the words used, at most 120
next_check_on: not stated # a date | not stated
rests_on: i_examplefact2
current_state: not stated
# optional: closed_on (last day with symptoms, included; "not stated" only when
# resolved, then a recurrence is a new episode)
```

### review

A look back over a week, phase or goal; its numbers are stamped by the write, an
ongoing goal's over the days since its last review. A correction is a new review.
`status`: written | withdrawn.

```yaml
kind: review
status: written
about: 2027-W08         # an ISO week | an item id
on: 2027-03-01
what_happened: Work travel took two of the days.
# optional: facts (ids); deviations: [{session, cause, note}], cause illness | injury |
# fatigue | life | choice | plan_changed; lessons: [{text, changed (an item id)}]
```

### assessment

Whether the key part of one completed session did what the session was for. The
write stamps it with the purpose and the facts (`key_part`) as they stand. One
per session; a second look updates it. `status`: written | withdrawn.

```yaml
kind: assessment
status: written
session: s_a1b2c3d4e5    # done; a missed one is not assessed
outcome: partly          # achieved | partly | not_achieved | cannot_tell
next: repeat             # progress | repeat | change | as_planned
why: Four of the five efforts held; traffic cut the last one short.
# optional: next_note (what to change next time)
```

Judge `key_part` against the session's purpose, not its status or score. A mean on
target does not prove the stimulus. A fade of a few percent, or a heart rate that
climbs at a held output, does not disprove it. A change of a few percent in running
speed can be the watch, more among trees or buildings, or the terrain. Reps on
longer rests than planned come easier. What was not recorded is unknown, not missed:
say so, ask where only the athlete knows, and answer `cannot_tell` when the judgement
would rest on it. One session says little about capability. A session that is not key
is assessed only when the answer would change the plan. When something came in after
an assessment, look at it again.

### note

`status`: open | closed | withdrawn.

```yaml
kind: note
status: open
title: Club key
text: The key to the boat house is with the club's secretary.
# optional: about (an item id), on (a date), card: true
```

`card: true` marks the coach's page: who this athlete is and how they are best
coached, in the coach's own words, at most 1,500 characters. traen shows it to the
coach in the app every day, and the athlete can read it. One is open at a time:
update it rather than write another.

### ask

A question that waits on someone; a standing request to report is a check-in.
`status`: open | answered | withdrawn. Answered, it states `answer`.

```yaml
kind: ask
status: open
question: Which pool days suit you in April?
waits_on: athlete       # athlete | clinician | other | not stated
# optional: due_on, hypotheses (the ids it tests), answer
```

### Measures: a closed list

A goal or hypothesis names at most 8, each `{measure, …}`; the write
stores what each stood at, and the brief prints then and now, and for an ongoing
goal where it began. "Nothing newer than the beginning" means no evidence since:
neither held nor changed.

- `threshold`: `anchor`, as `thresholds` names it: ftp, critical_power, w_prime,
  lthr_bike, hr_max_bike, lt1_power, threshold_pace, critical_speed, d_prime,
  lthr_run, hr_max_run, lt1_pace, css, lt1_pace_swim.
- `test_result`: `protocol` ftp_20min, threshold_pace_30min or css_400_200 with
  `activity_key`; cp_multi_trial or cs_multi_trial with `activity_keys`.
- `week_volume`: `iso_week`, `sport` (or all). `done_of_planned`: `iso_week`.
- `session_rpe`: `session` or `activity_key`. `race_time`: `goal` or
  `activity_key`.
- `efficiency_factor`: `sport` bike or run, `iso_week`.
- `checkin_answers`: `question` (q_…), `span_days` 1 to 90.
- `best_effort`: `sport` bike with `effort` 5s, 30s, 1min, 3min, 5min, 12min,
  20min or 60min; run with 400m, 800m, 1km, 1mile, 3km, 5km or 10km.
- `longest_session`: `sport`. `w_per_kg`: `anchor` ftp or critical_power.
- `weekly_sessions`: `sport` (or all), `at_least` 1 to 14, `per` day (a day with a
  session; the default) or session, `weeks` 4 to 26 (default 8). Each whole week
  reads kept, short, or unknown where a planned session with no trace could have
  kept it.
- `exercise_best`: `exercise` by `program_exercise_id` or name. The best
  logged sets of 84 days, by body weight, added load, help or hold. Reps at body
  weight also change with `body_weight`: a note for reading a change, not a
  reason to lose weight.
- `load_model`, `hrv_7d`, `resting_hr`, `body_weight`: no argument.

### Refusals

One fault refuses the whole call, named with its repair; nothing is written.

- `NO_BRIEF`: no token sent. `STALE_BRIEF`: not a current one.
- `STALE_ITEM`: the item moved, or the week, session or time each day has its item.
- `FORMAT`: a field or value outside the format, or YAML with an anchor, alias
  or merge key. `TEXT_CAP`: a text too long.
- `REQUIRED_TEXT`: a required text left out. `UNKNOWN_ID`: an id names nothing, or
  a rule's `episode` no injury or illness.
- `MEASURE_NOT_ON_LIST`: a measure off the list above.
- `PHASE_WEEKS`, `PHASE_OVERLAP`: a phase's days. `FROZEN_PAST`: the past.
- `SEALED`: a fact's words or day, a claim, an undated closing, an assessment's
  session.
- `VERDICT_NO_EVIDENCE`: a verdict without its text, any but `cannot_tell` on a
  session with no recording and no word from the athlete, or a skill done without
  the athlete's word.
- `VERDICT_REWRITTEN`: a verdict changed. `EPISODE_NO_FACT`: no fact under one.
- `WRONG_KIND`: a rule the athlete set with no episode, or a fact's `window`.
- `UNDO_CHAIN`: too many undos of undos.
- `BUSY`: another write is still running. Send the same call again.

Warned and still written: `RESTATES_THRESHOLD`, `INTERVAL_PATTERN`,
`DUPLICATE_TEXT`, `SCHEDULE_ELSEWHERE` in a limit or preference, and
`SETTER_NOT_STATED`: ask who set the rule, and keep it until you know.
