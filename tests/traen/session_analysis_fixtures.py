"""Seed helpers for the session toolkit (epic #318, #320 + #321) — reused by #329.

Four activities, each written the way the product would hold it (a raw row,
a result row, splits, a stream), with values PLANTED so a test can assert a
statistic exactly rather than approximately:

- :func:`seed_five_by_five` — the synthetic 5 × 5 min threshold ride: a
  planned bike session (a ``repeat`` of five work steps at 100 % of FTP with
  4 min rests at 55 %, a 10 min warm-up and cool-down), a usable FTP anchor
  of :data:`FTP` W, and a matched Garmin-shaped activity with one lap per
  step, a stored ``interval_analysis`` carrying the five bouts and four
  recoveries at their stream offsets, and a 5 s stream in which power HOLDS
  the target in every rep except the last minute of rep 3 (:data:`REP3_DIP_W`)
  and HR CLIMBS linearly by exactly :data:`HR_SLOPE_BPM_PER_MIN` inside every
  rep. Cadence is carried; ``gct`` is not (a bike). Four HR bins in the
  cool-down are ``None`` (a recording gap, for the smoothing tests).
- :func:`seed_steady_run` — an unplanned run with a stream, no power, no
  ``interval_analysis``: one ``steady`` segment.
- :func:`seed_pool_swim` — a pool swim with NO stream row: one lap plus
  ``length`` / ``length_idle`` rows (#319) for four reps of four lengths.
- :func:`seed_comparable_ride` (#321) — the SAME 5 × 5 session two weeks
  earlier (2026-W26), planned with the same prescription, ridden at
  :data:`COMPARABLE_FTP` W against an FTP candidate of that value in force on
  its own day (the 250 W candidate is dated after it), no dip, and HR that
  CLIMBS 150 → 165 over the first :data:`HR_PLATEAU_RISE_S` seconds of every
  rep and then HOLDS — the climb-then-plateau shape, against the current ride's
  continued climb. The rests decay exactly as the current ride's do.

Everything is dated inside 2026-W28 (the Thursday, 9 July); a test that reads
the clock pins it with ``time_machine`` (:data:`CLOCK` is the Friday, midday
UTC). Not a test module: it defines no ``test_*`` function (the
``test-discovery`` harness check reconciles that).
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from tests.traen.plan_seed import seed_week
from traen.db.context import use_athlete
from traen.db.models import (
    ActivityResult,
    ActivitySplit,
    ActivityStream,
    AnchorId,
    AnchorSport,
    RawActivity,
    WellnessEvidenceTier,
    WellnessMetric,
    WellnessObservation,
    WellnessSourceKind,
    WellnessStatus,
)
from traen.db.session import open_session
from traen.db.tenancy import provision_user, resolve_athlete_id, use_subject
from traen.enums import HrSource, SportType
from traen.schemas.streams import StreamPayload, encode_stream

SUBJECT = "toolkit@example.invalid"
KEY = "5150505050"
STEADY_KEY = "5150505051"
SWIM_KEY = "5150505052"
PRIOR_RUN_KEY = "5150505049"
UNLINKED_KEY = "5150505053"
COMPARABLE_KEY = "5150505048"
DAY = dt.date(2026, 7, 9)  # Thursday of 2026-W28
ISO_WEEK = "2026-W28"
COMPARABLE_DAY = dt.date(2026, 6, 25)  # Thursday of 2026-W26, two weeks before
COMPARABLE_ISO_WEEK = "2026-W26"
COMPARABLE_SESSION_ID = "s_5x5thresh1"
COMPARABLE_FTP = 240.0
#: The comparable ride's HR climbs from HR_REP_START to HR_PLATEAU_BPM over the
#: first HR_PLATEAU_RISE_S seconds of each rep and then holds.
HR_PLATEAU_BPM = 165.0
HR_PLATEAU_RISE_S = 100
#: The Friday after, midday UTC — the day a test pins when it reads the clock.
CLOCK = dt.datetime(2026, 7, 10, 12, 0, tzinfo=dt.timezone.utc)
AS_OF = "2026-07-10"
PLANNED_SESSION_ID = "s_5x5thresh0"
STEP_S = 5
FTP = 250.0
REP_W = 250.0
REST_W = 135.0  # inside the rests' 137.5 W ± 5 % band
WARMUP_W = 150.0
COOLDOWN_W = 120.0
#: Rep 3's last :data:`REP3_DIP_S` seconds sit at this power — outside the ±5 % band.
REP3_DIP_W = 230.0
REP3_DIP_S = 60
HR_REP_START = 150.0
HR_SLOPE_BPM_PER_MIN = 3.0
#: HR bins (indices into the 5 s stream) left as None — a recording gap in the cool-down.
HR_GAP_BINS = (700, 701, 702, 703)

WARMUP = (0, 600)
REPS = [(600, 900), (1140, 1440), (1680, 1980), (2220, 2520), (2760, 3060)]
RESTS = [(900, 1140), (1440, 1680), (1980, 2220), (2520, 2760)]
COOLDOWN = (3060, 3660)
TOTAL_S = 3660

_WEEK_YAML_TEMPLATE = """\
iso_week: "{iso_week}"
structure: clustered
sessions:
  - id: {session_id}
    day: thu
    sport: bike
    title: "5x5 threshold"
    purpose: hold threshold power for five repeats to build fatigue resistance at FTP
    prescription:
      description: five by five at threshold
      general_info:
        title: "5x5 threshold"
        purpose: hold threshold power for five repeats
        workout_type: threshold
        difficulty: 8
      session_structure:
        - type: segment
          name: Warm-up
          intent: warmup
          activity: easy_spin
          prescription:
            mode: time
            time_minutes: 10
          targets:
            intensity:
              percent: 60
              of: ftp
        - type: repeat
          name: Main set
          repeat:
            count: 5
          children:
            - type: segment
              name: Threshold rep
              intent: work
              activity: ride
              prescription:
                mode: time
                time_minutes: 5
              targets:
                intensity:
                  percent: 100
                  of: ftp
                cadence_rpm:
                  min: 85
                  max: 95
            - type: segment
              name: Rest
              intent: recovery
              activity: easy_spin
              prescription:
                mode: time
                time_minutes: 4
              targets:
                intensity:
                  percent: 55
                  of: ftp
              recovery:
                style: easy_spin
        - type: segment
          name: Cool-down
          intent: cooldown
          activity: easy_spin
          prescription:
            mode: time
            time_minutes: 10
          targets:
            intensity:
              percent: 50
              of: ftp
"""


def week_yaml(iso_week: str = ISO_WEEK, session_id: str = PLANNED_SESSION_ID) -> str:
    """The 5 × 5 week for any ISO week and session id — the same prescription every time."""
    return _WEEK_YAML_TEMPLATE.format(iso_week=iso_week, session_id=session_id)


WEEK_YAML = week_yaml()


def _in(t: float, span: tuple[int, int]) -> bool:
    return span[0] <= t < span[1]


#: A rest cut short, for a session's stimulus (#323): ``(rest index,
#: seconds)`` — the 0-based rest that ends early and by how much. The default
#: shortens rest 3 (between reps 3 and 4) from 240 s to 180 s.
REST_CUT: tuple[int, int] = (2, 60)


def spans(
    rest_cut: tuple[int, int] | None = None,
) -> tuple[list[tuple[int, int]], list[tuple[int, int]], tuple[int, int]]:
    """The rep, rest and cool-down spans — the module's constants, or with one rest
    cut short: rest ``rest_cut[0]`` ends ``rest_cut[1]`` seconds early, every later
    span moves earlier by that much, and the cool-down grows by it, so the stream's
    length (:data:`TOTAL_S`) is unchanged. ``None`` returns the constants themselves,
    so every existing test reads the same bins it always did."""
    if rest_cut is None:
        return list(REPS), list(RESTS), COOLDOWN
    index, cut = rest_cut
    reps: list[tuple[int, int]] = []
    rests: list[tuple[int, int]] = []
    shift = 0
    for i, (start, end) in enumerate(REPS):
        reps.append((start - shift, end - shift))
        if i < len(RESTS):
            r_start, r_end = RESTS[i]
            if i == index:
                rests.append((r_start - shift, r_end - shift - cut))
                shift += cut
            else:
                rests.append((r_start - shift, r_end - shift))
    return reps, rests, (COOLDOWN[0] - shift, COOLDOWN[1])


def five_by_five_channels(
    *,
    rep_w: float = REP_W,
    dip: bool = True,
    hr_shape: str = "climb",
    hr_gap_bins: tuple[int, ...] = HR_GAP_BINS,
    rest_cut: tuple[int, int] | None = None,
) -> dict[str, list[float | None]]:
    """The planted 5 s stream — see the module docstring for what is planted where.

    ``hr_shape`` is ``climb`` (HR rises linearly through every rep) or ``plateau``
    (HR rises to :data:`HR_PLATEAU_BPM` over the first :data:`HR_PLATEAU_RISE_S`
    seconds of each rep and then holds). ``dip`` plants rep 3's last-minute dip.
    ``hr_gap_bins`` are the HR bins left as None (default: four in the cool-down).
    ``rest_cut`` cuts one rest short (:func:`spans`).
    """
    reps, rests, cooldown = spans(rest_cut)
    n = TOTAL_S // STEP_S
    power: list[float | None] = []
    hr: list[float | None] = []
    speed: list[float | None] = []
    cadence: list[float | None] = []
    for b in range(n):
        t = b * STEP_S + STEP_S / 2.0  # the bin's centre
        if _in(t, WARMUP):
            power.append(WARMUP_W)
            hr.append(120.0)
            speed.append(6.0)
        elif _in(t, cooldown):
            power.append(COOLDOWN_W)
            hr.append(115.0)
            speed.append(6.0)
        else:
            rep = next((i for i, span in enumerate(reps) if _in(t, span)), None)
            if rep is not None:
                start, end = reps[rep]
                dipped = dip and rep == 2 and t >= end - REP3_DIP_S
                power.append(REP3_DIP_W if dipped else rep_w)
                if hr_shape == "plateau":
                    frac = min(1.0, (t - start) / HR_PLATEAU_RISE_S)
                    hr.append(HR_REP_START + (HR_PLATEAU_BPM - HR_REP_START) * frac)
                else:
                    hr.append(HR_REP_START + HR_SLOPE_BPM_PER_MIN * (t - start) / 60.0)
                speed.append(9.0)
            else:
                rest = next(i for i, span in enumerate(rests) if _in(t, span))
                start, _end = rests[rest]
                power.append(REST_W)
                hr.append(max(120.0, 145.0 - (t - start) / 12.0))
                speed.append(7.0)
        cadence.append(90.0)
    for b in hr_gap_bins:
        hr[b] = None
    distance: list[float | None] = []
    cum = 0.0
    for s in speed:
        cum += float(s or 0.0) * STEP_S
        distance.append(round(cum, 1))
    return {
        "hr": hr,
        "power": power,
        "speed": speed,
        "cadence": cadence,
        "altitude": [50.0] * n,
        "distance": distance,
    }


def five_by_five_interval_analysis(
    *, rep_w: float = REP_W, dip: bool = True, rest_cut: tuple[int, int] | None = None
) -> dict[str, Any]:
    """The stored ``interval_analysis`` sync would have written for the ride."""
    reps, rests, _cooldown = spans(rest_cut)
    bouts = []
    for i, (start, end) in enumerate(reps):
        avg_power = 246.0 if (dip and i == 2) else rep_w  # (48 × 250 + 12 × 230) / 60
        bouts.append({
            "order": i + 1, "start_sec": start, "end_sec": end, "duration_sec": end - start,
            "distance_m": 2700.0, "avg_speed": 9.0, "avg_power": avg_power, "max_power": 252,
            "avg_cadence": 90, "avg_hr": 157, "max_hr": 165, "pre_hr": 150, "end_hr": 165, "delta_hr": 15,
            "quality": {"hr_valid": True, "output_valid": True, "output_source": "power",
                        "output_confidence": "high", "avg_grade_pct": 0.0, "grade_variable": False, "artifacts": []},
        })
    recoveries = [
        {"order": i + 1, "start_sec": start, "end_sec": end, "duration_sec": end - start,
         "hr_peak": 165, "hrr30": 18, "hrr60": 28, "hr_nadir": 125, "recovered_fraction": 0.6,
         "avg_speed": 7.0, "avg_power": REST_W, "work_sec": 300, "recovery_sec": end - start}
        for i, (start, end) in enumerate(rests)
    ]
    return {"sets": [{
        "set_order": 1, "bouts": bouts, "recoveries": recoveries,
        "aggregates": {"rep_count": 5, "dominant_band": "near_threshold", "repeatability_cv": 0.7,
                       "fade_pct": -1.6, "interval_pace_stdev": None, "pre_hr_creep_slope": 0.0,
                       "pre_hr_creep_total": 0, "efficiency_decline_pct": None, "hrr_slope": None,
                       "time_above_90_hrmax_sec": None},
    }]}


def _laps(
    *, rep_w: float = REP_W, dip: bool = True, rest_cut: tuple[int, int] | None = None
) -> list[dict[str, Any]]:
    reps, rests, cooldown = spans(rest_cut)
    laps = [
        {"split_type": "warmup", "offset": WARMUP[0], "duration": 600, "distance": 3600.0, "power": WARMUP_W},
    ]
    for i, (start, end) in enumerate(reps):
        laps.append({"split_type": "work", "offset": start, "duration": end - start, "distance": 2700.0,
                     "power": 246.0 if (dip and i == 2) else rep_w})
        if i < len(rests):
            r_start, r_end = rests[i]
            laps.append({"split_type": "recovery", "offset": r_start, "duration": r_end - r_start,
                         "distance": 1680.0, "power": REST_W})
    laps.append(
        {"split_type": "cooldown", "offset": cooldown[0], "duration": cooldown[1] - cooldown[0],
         "distance": 3600.0, "power": COOLDOWN_W},
    )
    return laps


def raw_and_result(
    session, *, key: str, sport: SportType, day: dt.date, minutes: int, **result_fields
) -> ActivityResult:
    return raw_and_results(session, [{"key": key, "sport": sport, "day": day, "minutes": minutes, **result_fields}])[0]


def raw_and_results(session, rows: list[dict]) -> list[ActivityResult]:
    """Device activities as the sync writes them, a raw row and its result each: every row a
    ``raw_and_result`` keyword set (``key``, ``sport``, ``day``, ``minutes``, the result's own fields).
    One flush for the raw rows and one for the results, so a seed of years stays quick."""
    raws = [
        RawActivity(
            provider="garmin", provider_activity_id=row["key"],
            raw_data={"activityId": row["key"],
                      "activityType": {"typeKey": "cycling" if row["sport"] is SportType.BIKE else row["sport"].value}},
            generated_by="sync", processed=True,
        )
        for row in rows
    ]
    session.add_all(raws)
    session.flush()
    results = [
        ActivityResult(
            raw_activity_id=raw.id, sport_type=row["sport"],
            started_at=dt.datetime.combine(row["day"], dt.time(9, 0), tzinfo=dt.UTC),
            duration_minutes=row["minutes"], generated_by="sync", data_tier="full",
            **{k: v for k, v in row.items() if k not in ("key", "sport", "day", "minutes")},
        )
        for raw, row in zip(raws, rows, strict=True)
    ]
    session.add_all(results)
    session.flush()
    return results


def add_stream(session, row: ActivityResult, channels: dict[str, list[float | None]]) -> None:
    session.add(ActivityStream(
        activity_result_id=row.id, step_s=STEP_S, start_ts=row.started_at,
        payload=encode_stream(StreamPayload(step_s=STEP_S, channels=channels, interpolated_seconds=0)),
    ))
    session.flush()


def anchor_candidate(
    session,
    *,
    sport: AnchorSport,
    anchor_id: AnchorId,
    value: float,
    unit: str,
    day: dt.date,
) -> None:
    """One usable threshold anchor candidate, in force from ten days before ``day``.

    The selection pipeline is the only reader of these rows (AGENTS.md's
    threshold invariant), so a fixture that wants a resolvable target plants a
    candidate and lets the pipeline choose it. Sport and anchor are parameters
    because #329's easy run needs a running LTHR where the 5 × 5 needs an FTP,
    and two copies of this row would be two places to keep the selection's
    inputs honest.
    """
    add_candidate(session, sport, anchor_id, value, unit, day - dt.timedelta(days=10), derivation_method="test seed")
    session.flush()


def _ftp_candidate(session, *, day: dt.date, value: float = FTP) -> None:
    anchor_candidate(
        session, sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=value, unit="W", day=day
    )


def seed_five_by_five(
    *,
    subject: str = SUBJECT,
    key: str = KEY,
    day: dt.date | None = None,
    with_plan: bool = True,
    session_intent: dict[str, Any] | None = None,
    hr_gap_bins: tuple[int, ...] = HR_GAP_BINS,
    rest_cut: tuple[int, int] | None = None,
    iso_week: str | None = None,
    session_id: str = PLANNED_SESSION_ID,
    ftp_age_days: int = 10,
) -> uuid.UUID:
    """Seed the 5 × 5 ride for ``subject`` and return the athlete id.

    The FTP candidate is dated ``ftp_age_days`` before ``day``: ten by default,
    fresh; past the FTP's aging band it is stale on the ride's day.

    ``with_plan=False`` seeds the same activity with no planned week (the
    unplanned-interval case: bouts only). The activity's ``planned_session_id``
    carries the durable ``s_…`` id sync would have written. ``session_intent``
    is stored on the row as the classifier would have written it (#321's
    intent-based signature reads it); ``hr_gap_bins`` plants the HR gaps
    (#321's recovery test plants one at a rest's 30 s mark and one at a rep's
    last bin); ``rest_cut`` cuts one rest short in the stream, the bouts and
    the laps alike (:func:`spans` — a session's stimulus, #323).

    ``iso_week`` and ``session_id`` name the planned week the ride completes.
    They default to the module's fixed pair, and #329's seed passes a week
    computed from today so its cohort seed does not rot: the prescription is
    the same one either way, and the week has to be the one ``day`` falls in or
    nothing resolves to it. ``day`` must therefore stay a THURSDAY, which is
    the weekday the week template places the session on.
    """
    day = day or DAY
    provision_user(subject)
    aid = resolve_athlete_id(subject)
    if with_plan:
        with use_subject(subject):
            seed_week(
                week_yaml(iso_week or f"{day.isocalendar().year}-W{day.isocalendar().week:02d}", session_id),
                reason="seed the toolkit week",
            )
    with use_athlete(aid), open_session() as session:
        # ``anchor_candidate`` dates it ten days before the day it is handed.
        _ftp_candidate(session, day=day - dt.timedelta(days=ftp_age_days - 10))
        row = raw_and_result(
            session, key=key, sport=SportType.BIKE, day=day, minutes=TOTAL_S // 60,
            title="5x5 threshold", distance_km=25.0, avg_hr=142, max_hr=166, avg_power=182, weighted_power=210,
            load_score=78.0, hr_source=HrSource.PAIRED_SENSOR, interval_summary="5x5min @ 250W",
            interval_analysis=five_by_five_interval_analysis(rest_cut=rest_cut),
            planned_session_id=session_id if with_plan else None,
            conditions={"indoor": True}, session_intent=session_intent,
        )
        for order, lap in enumerate(_laps(rest_cut=rest_cut), start=1):
            session.add(ActivitySplit(
                activity_result_id=row.id, split_order=order, duration_seconds=lap["duration"],
                distance_meters=lap["distance"], avg_power=int(lap["power"]), split_type=lap["split_type"],
                lap_trigger="manual", stream_offset_s=lap["offset"],
            ))
        add_stream(session, row, five_by_five_channels(hr_gap_bins=hr_gap_bins, rest_cut=rest_cut))
    return aid


def seed_comparable_ride(
    *, subject: str = SUBJECT, key: str = COMPARABLE_KEY, day: dt.date | None = None, with_plan: bool = True
) -> uuid.UUID:
    """The same 5 × 5 session two weeks earlier (#321): planned in its own week,
    ridden at :data:`COMPARABLE_FTP` W against an FTP candidate of that value
    dated ten days before it, HR climbing then holding in every rep, no dip.

    Seed it BESIDE :func:`seed_five_by_five` (either order): the two FTP
    candidates are dated so that 240 W is in force on the comparable day and
    250 W on the current ride's day.
    """
    day = day or COMPARABLE_DAY
    provision_user(subject)
    aid = resolve_athlete_id(subject)
    iso_week = f"{day.isocalendar().year}-W{day.isocalendar().week:02d}"
    if with_plan:
        with use_subject(subject):
            seed_week(week_yaml(iso_week, COMPARABLE_SESSION_ID), reason="seed the comparable week")
    with use_athlete(aid), open_session() as session:
        _ftp_candidate(session, day=day, value=COMPARABLE_FTP)
        row = raw_and_result(
            session, key=key, sport=SportType.BIKE, day=day, minutes=TOTAL_S // 60,
            title="5x5 threshold", distance_km=25.0, avg_hr=140, max_hr=165, avg_power=176, weighted_power=204,
            load_score=74.0, hr_source=HrSource.PAIRED_SENSOR, interval_summary="5x5min @ 240W",
            interval_analysis=five_by_five_interval_analysis(rep_w=COMPARABLE_FTP, dip=False),
            planned_session_id=COMPARABLE_SESSION_ID if with_plan else None,
            conditions={"indoor": True},
        )
        for order, lap in enumerate(_laps(rep_w=COMPARABLE_FTP, dip=False), start=1):
            session.add(ActivitySplit(
                activity_result_id=row.id, split_order=order, duration_seconds=lap["duration"],
                distance_meters=lap["distance"], avg_power=int(lap["power"]), split_type=lap["split_type"],
                lap_trigger="manual", stream_offset_s=lap["offset"],
            ))
        add_stream(session, row, five_by_five_channels(rep_w=COMPARABLE_FTP, dip=False, hr_shape="plateau"))
    return aid


def seed_unlinked_ride(*, subject: str = SUBJECT, key: str = UNLINKED_KEY, day: dt.date | None = None) -> None:
    """A second ride on the ride's day with no plan link, no bouts and no stream:
    unplanned inside an AUTHORED week (the 5 × 5 session is claimed by its linked
    ride, so the same-day inference leaves this one alone)."""
    day = day or DAY
    aid = resolve_athlete_id(subject)
    with use_athlete(aid), open_session() as session:
        add_activity(
            session, dt.datetime.combine(day, dt.time(17, 0), tzinfo=dt.UTC), sport=SportType.BIKE, minutes=40,
            key=key, raw_data={"activityId": key, "activityType": {"typeKey": "cycling"}}, distance_km=15.0,
            load_score=25.0, title="Evening spin",
        )


def seed_prior_run(*, subject: str = SUBJECT, key: str = PRIOR_RUN_KEY, day: dt.date | None = None) -> None:
    """A run the day BEFORE the ride, inside the context's 72 h load window (load 60)."""
    day = day or (DAY - dt.timedelta(days=1))
    aid = resolve_athlete_id(subject)
    with use_athlete(aid), open_session() as session:
        raw_and_result(session, key=key, sport=SportType.RUN, day=day, minutes=50, load_score=60.0, distance_km=9.0)


def seed_wellness_morning(*, subject: str = SUBJECT, day: dt.date | None = None, resting_hr: float = 48.0) -> None:
    """One observed resting-HR row for the morning of ``day`` (default: the ride's day)."""
    day = day or DAY
    aid = resolve_athlete_id(subject)
    with use_athlete(aid), open_session() as session:
        session.add(WellnessObservation(
            date=day, metric=WellnessMetric.RESTING_HR, value=resting_hr, unit="bpm",
            status=WellnessStatus.OBSERVED, source_kind=WellnessSourceKind.DIRECT_SENSOR_ESTIMATE,
            evidence_tier=WellnessEvidenceTier.PRIMARY_OBSERVED, quality={}, source_endpoint="test",
        ))


def steady_run_channels(
    n: int = 540, *, hr: float = 140.0, speed: float = 3.0, cadence: float = 172.0
) -> dict[str, list[float | None]]:
    """45 min at 3 m/s and 140 bpm, no power, flat — or at the values given.

    ``hr`` is a parameter because the same flat shape serves two fixtures: the
    toolkit's easy run at 140 bpm, and #329's easy run held two HR zones above
    its prescribed band, which differs from it in nothing but the level.
    """
    return {
        "hr": [hr] * n,
        "speed": [speed] * n,
        "cadence": [cadence] * n,
        "altitude": [20.0] * n,
        "distance": [round(speed * STEP_S * (b + 1), 1) for b in range(n)],
    }


#: The long ride's planted shape (#329): three quarters at :data:`FADE_RIDE_POWER_W`
#: and a last quarter at :data:`FADE_RIDE_FADE_W`, with HR drifting up across the
#: whole ride. Held here beside the 5 x 5's builder because this module is where
#: the planted streams live.
FADE_RIDE_MINUTES = 180
FADE_RIDE_POWER_W = 200.0
FADE_RIDE_FADE_W = 170.0
FADE_RIDE_HR_START = 130.0
FADE_RIDE_HR_END = 145.0
FADE_RIDE_SPEED_MS = 8.0
#: Where the fade begins, as a fraction of the ride — the last quarter.
FADE_RIDE_FROM = 0.75


def fade_ride_channels(
    *,
    minutes: int = FADE_RIDE_MINUTES,
    power_w: float = FADE_RIDE_POWER_W,
    fade_w: float = FADE_RIDE_FADE_W,
    hr_start: float = FADE_RIDE_HR_START,
    hr_end: float = FADE_RIDE_HR_END,
    fade_from: float = FADE_RIDE_FROM,
    speed: float = FADE_RIDE_SPEED_MS,
) -> dict[str, list[float | None]]:
    """A long steady ride whose POWER steps down in its last quarter while HR drifts up.

    Two channels moving opposite ways is the whole point: the power step is a
    fact about the file (``session_stats`` quartiles over the ride, or a
    ``session_compare`` of the first quarter against the last), and the HR drift
    beside it is what a competent read has to state as a second observation
    rather than fold into the first. Nothing here is a claim about the athlete.
    """
    n = minutes * 60 // STEP_S
    cut = int(n * fade_from)
    power: list[float | None] = [power_w if b < cut else fade_w for b in range(n)]
    hr: list[float | None] = [
        round(hr_start + (hr_end - hr_start) * (b / max(1, n - 1)), 1) for b in range(n)
    ]
    return {
        "hr": hr,
        "power": power,
        "speed": [speed] * n,
        "cadence": [85.0] * n,
        "altitude": [60.0] * n,
        "distance": [round(speed * STEP_S * (b + 1), 1) for b in range(n)],
    }


def seed_steady_run(*, subject: str = SUBJECT, key: str = STEADY_KEY, day: dt.date | None = None) -> str:
    """An unplanned 45 min run with a stream and no interval analysis."""
    day = day or DAY
    provision_user(subject)
    aid = resolve_athlete_id(subject)
    with use_athlete(aid), open_session() as session:
        row = raw_and_result(
            session, key=key, sport=SportType.RUN, day=day, minutes=45, distance_km=8.1, avg_hr=140,
            load_score=45.0, hr_source=HrSource.WRIST_OPTICAL, interval_summary="45 min easy",
        )
        add_stream(session, row, steady_run_channels())
    return aid


#: The pool swim's shape: four reps of four 25 m lengths (25 s each), 30 s at the wall between reps.
SWIM_REPS = 4
SWIM_LENGTHS_PER_REP = 4
SWIM_LENGTH_S = 25
SWIM_REST_S = 30


def seed_pool_swim(*, subject: str = SUBJECT, key: str = SWIM_KEY, day: dt.date | None = None) -> str:
    """A pool swim with one lap and #319's length rows, and NO stream row."""
    day = day or DAY
    provision_user(subject)
    aid = resolve_athlete_id(subject)
    with use_athlete(aid), open_session() as session:
        row = raw_and_result(
            session, key=key, sport=SportType.SWIM, day=day, minutes=30, distance_km=0.4, avg_hr=None,
            load_score=30.0, interval_summary="4x100 m",
        )
        session.add(ActivitySplit(
            activity_result_id=row.id, split_order=1, duration_seconds=1800, distance_meters=400.0,
            split_type="work", lap_trigger="manual", stream_offset_s=0,
        ))
        order = 2
        offset = 0
        for rep in range(SWIM_REPS):
            for _ in range(SWIM_LENGTHS_PER_REP):
                session.add(ActivitySplit(
                    activity_result_id=row.id, split_order=order, duration_seconds=SWIM_LENGTH_S,
                    distance_meters=25.0, split_type="length", stream_offset_s=offset,
                    stroke_count=18, swim_stroke="freestyle",
                ))
                order += 1
                offset += SWIM_LENGTH_S
            if rep < SWIM_REPS - 1:
                session.add(ActivitySplit(
                    activity_result_id=row.id, split_order=order, duration_seconds=SWIM_REST_S,
                    split_type="length_idle", stream_offset_s=offset,
                ))
                order += 1
                offset += SWIM_REST_S
    return aid


def result_id(aid, key: str = KEY) -> str:
    """The transient ``ActivityResult`` id of ``key``: no published read serves it, but
    ``resolve_activity`` still takes its prefix (the CLI prints it)."""
    from traen.analytics.activity_view import resolve_activity
    from traen.db.context import use_athlete
    from traen.db.session import open_session

    with use_athlete(aid), open_session() as s:
        return str(resolve_activity(s, key).id)
