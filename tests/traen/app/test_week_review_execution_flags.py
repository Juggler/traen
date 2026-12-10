"""``week_review``'s 28-day ``execution_flags``, read as the athlete's Claude reads it.

Every call goes through the ``/mcp`` handler (``build_specs(subject, caller="mcp")``) with the
clock frozen at an instant zoned to the athlete's own calendar. A UTC-aware travel destination
sets the process zone to UTC for the block and hides every naive conversion, so none is used
(the bug hunt's fix-plan, rule 3).

- **The window ends today** (BH-22). The default call reviews the running week, whose Sunday
  is up to six days ahead: the flags were dated that Sunday, and every session of the week
  still to come counted as not completed, so an athlete who had done everything due read a
  completion rate of 0.88 on a Wednesday.
- **Wellness coverage is observed wellness** (BH-23). The sync writes eleven rows a day whether
  or not the watch was worn, and coverage counted rows: "wellness clean" passed with nothing
  observed. Coverage now needs two of the channels the headroom gate reads
  (``execution_flags.WELLNESS_COVERAGE_CHANNELS``, a heuristic: E-S183).
- **A beaten prescription reaches the flags** (BH-21): the comparator's fraction is read as the
  percent the gates speak, so the stale-anchor flag and the threshold retest it drives fire on
  each ride's comparison with the session it completed, recomputed as every session view reads it.
"""

from __future__ import annotations

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.adherence_fixtures import rep_analysis, rep_structure_yaml
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.mcp_calls import mcp_call
from tests.traen.plan_seed import seed_week
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.sync.wellness import RawBundle, RawEndpointResult, extract_observations

CPH = ZoneInfo("Europe/Copenhagen")
NYC = ZoneInfo("America/New_York")
SUBJECT = "execution-flags@example.invalid"

#: Four runs a week in 2026-W39..W42 (Monday 21 September .. Sunday 18 October).
WEEKS = {39: dt.date(2026, 9, 21), 40: dt.date(2026, 9, 28), 41: dt.date(2026, 10, 5), 42: dt.date(2026, 10, 12)}
DAYS = {"mon": 0, "wed": 2, "fri": 4, "sun": 6}


def _tool(name: str, args: dict, clock: dt.datetime):
    return mcp_call(SUBJECT, name, args, clock=clock)


def _athlete(zone: str) -> uuid.UUID:
    from traen.coach.athlete import set_athlete_timezone

    aid = provision_user(SUBJECT)
    with use_athlete(aid), open_session() as s:
        set_athlete_timezone(s, zone)
    return aid


def _activity(aid, local: dt.datetime, *, key: str, sport: SportType = SportType.RUN, link: str | None = None,
              **fields) -> None:
    """A synced activity at a local clock time, stored as the naive-UTC instant the column holds."""
    with use_athlete(aid), open_session() as s:
        add_activity(s, local.astimezone(dt.UTC).replace(tzinfo=None), sport=sport, minutes=45, key=key,
                     distance_km=9.0, load_score=50.0, planned_session_id=link, **fields)


def _planned_runs_all_due_done(aid, zone: ZoneInfo, *, through: dt.date) -> None:
    """The plan, and every one of its sessions dated up to ``through`` done at 07:00 local."""
    with use_subject(SUBJECT):
        for week in WEEKS:
            seed_week(week_yaml(f"2026-W{week}", [
                endurance_session(sport="run", day=day, minutes=45, workout_type="easy", sid=f"s_flag{week}{day}x",
                                  title=f"Run {day}")
                for day in DAYS
            ]))
    for week, monday in WEEKS.items():
        for day, offset in DAYS.items():
            date = monday + dt.timedelta(days=offset)
            if date <= through:
                _activity(aid, dt.datetime.combine(date, dt.time(7, 0), tzinfo=zone), key=f"g{week}{day}",
                          link=f"s_flag{week}{day}x")


def test_mid_week_the_flags_are_dated_today_and_count_only_what_was_due():
    """Wednesday 14 October, midday in Copenhagen: fourteen sessions due, fourteen done. The
    flags were dated next Sunday and counted Friday's and Sunday's runs as not completed: 0.88."""
    aid = _athlete("Europe/Copenhagen")
    _planned_runs_all_due_done(aid, CPH, through=dt.date(2026, 10, 14))
    flags = _tool("week_review", {}, dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH))["execution_flags"]
    assert flags["as_of"] == "2026-10-14"
    assert flags["completion_rate"] == 1.0


def test_on_sunday_evening_the_whole_week_is_due_and_done():
    aid = _athlete("Europe/Copenhagen")
    _planned_runs_all_due_done(aid, CPH, through=dt.date(2026, 10, 18))
    flags = _tool("week_review", {}, dt.datetime(2026, 10, 18, 20, 0, tzinfo=CPH))["execution_flags"]
    assert flags["as_of"] == "2026-10-18"
    assert flags["completion_rate"] == 1.0


def test_a_session_due_later_today_is_not_yet_a_miss_and_a_missed_one_is():
    """Wednesday's run not yet done at midday is not counted against the athlete; Monday's,
    never done, is: twelve of thirteen."""
    aid = _athlete("Europe/Copenhagen")
    _planned_runs_all_due_done(aid, CPH, through=dt.date(2026, 10, 11))
    flags = _tool("week_review", {}, dt.datetime(2026, 10, 14, 12, 0, tzinfo=CPH))["execution_flags"]
    assert flags["as_of"] == "2026-10-14"
    assert flags["completion_rate"] == round(12 / 13, 2)


def test_a_new_york_evening_is_dated_on_the_athletes_day_not_the_utc_one():
    """Wednesday 14 October at 21:00 in New York is Thursday 01:00 UTC: the flags are dated
    the athlete's Wednesday, and everything due by then was done."""
    aid = _athlete("America/New_York")
    _planned_runs_all_due_done(aid, NYC, through=dt.date(2026, 10, 14))
    flags = _tool("week_review", {}, dt.datetime(2026, 10, 14, 21, 0, tzinfo=NYC))["execution_flags"]
    assert flags["as_of"] == "2026-10-14"
    assert flags["completion_rate"] == 1.0


# ── wellness coverage ─────────────────────────────────────────────────────────


def _bundle(*, resting_hr: float | None = None, sleep_s: float | None = None, hrv_ms: float | None = None) -> RawBundle:
    """One day's five endpoint answers in Garmin's shape: a watch not worn says
    ``includesWellnessData: false`` and carries no reading."""
    worn = any(v is not None for v in (resting_hr, sleep_s, hrv_ms))
    summary: dict = {"includesWellnessData": worn}
    if resting_hr is not None:
        summary["restingHeartRate"] = resting_hr
    sleep = {"dailySleepDTO": {"sleepTimeSeconds": sleep_s}} if sleep_s is not None else {}
    hrv = {"hrvSummary": {"lastNightAvg": hrv_ms}} if hrv_ms is not None else {}
    return RawBundle(
        user_summary=RawEndpointResult("ok", summary), sleep_data=RawEndpointResult("ok", sleep),
        hrv_data=RawEndpointResult("ok", hrv), body_composition=RawEndpointResult("ok", {}),
        endurance_score=RawEndpointResult("ok", {}),
    )


def _wellness(aid, *, last: dt.date, worn_days: int = 28, worn_on: set[int] | None = None, **readings) -> None:
    """28 days of the sync's eleven rows a day, through the sync's own extractor; the watch was
    worn on the last ``worn_days`` of them, or on the days ``worn_on`` names (days before ``last``)."""
    with use_athlete(aid), open_session() as s:
        for back in range(28):
            worn = back in worn_on if worn_on is not None else back < worn_days
            bundle = _bundle(**readings) if worn else _bundle()
            for row in extract_observations(last - dt.timedelta(days=back), bundle):
                s.add(row)


def _coverage(clock: dt.datetime) -> bool:
    return _tool("week_review", {}, clock)["execution_flags"]["wellness_coverage"]


SATURDAY = dt.datetime(2026, 10, 17, 12, 0, tzinfo=CPH)


def test_a_watch_never_worn_is_no_wellness_coverage():
    aid = _athlete("Europe/Copenhagen")
    _wellness(aid, last=SATURDAY.date())
    with use_athlete(aid), open_session() as s:
        from sqlalchemy import func, select

        from traen.db.models import WellnessObservation

        stored = s.execute(select(func.count()).select_from(WellnessObservation)).scalar_one()
    assert stored == 308  # 28 days, eleven rows each, none observed
    assert _coverage(SATURDAY) is False


def test_one_channel_observed_is_still_no_coverage():
    """"Wellness clean" rests on two observed channels (``WELLNESS_COVERAGE_CHANNELS``): with
    one observed, the silence of the other two is no evidence that none is persistently adverse."""
    aid = _athlete("Europe/Copenhagen")
    _wellness(aid, last=SATURDAY.date(), resting_hr=48.0)
    assert _coverage(SATURDAY) is False


def test_two_observed_channels_are_coverage():
    aid = _athlete("Europe/Copenhagen")
    _wellness(aid, last=SATURDAY.date(), resting_hr=48.0, sleep_s=27_000.0)
    assert _coverage(SATURDAY) is True


def test_a_negative_stored_value_is_no_observed_night():
    """The coverage reads wellness as every wellness read does (``fetch_wellness_observations``):
    a value below zero stored as observed is no reading (BH-36). It counted as an observed night."""
    from sqlalchemy import update

    from traen.db.models import WellnessMetric, WellnessObservation

    aid = _athlete("Europe/Copenhagen")
    _wellness(aid, last=SATURDAY.date(), resting_hr=48.0, sleep_s=27_000.0)
    with use_athlete(aid), open_session() as s:
        s.execute(update(WellnessObservation).where(WellnessObservation.metric == WellnessMetric.RESTING_HR)
                  .values(value=-1.0))
    assert _coverage(SATURDAY) is False


def test_the_hrv_trend_is_a_channel_beside_resting_hr():
    aid = _athlete("Europe/Copenhagen")
    _wellness(aid, last=SATURDAY.date(), resting_hr=48.0, hrv_ms=62.0)
    assert _coverage(SATURDAY) is True


def test_two_channels_observed_on_one_night_each_are_no_coverage():
    """OD-16 (science pre-review R1 item 10): a channel reads as persistently off only on a
    7-day mean of five observed nights, so one night per channel cannot show a channel
    persistently adverse, and its silence is no evidence. It counted as coverage."""
    aid = _athlete("Europe/Copenhagen")
    _wellness(aid, last=SATURDAY.date(), worn_days=1, resting_hr=48.0, sleep_s=27_000.0)
    assert _coverage(SATURDAY) is False


@pytest.mark.parametrize(("worn", "covered"), [(4, False), (5, True)])
def test_each_channel_needs_its_seven_day_minimum_of_nights(worn, covered):
    """Five observed nights is the 7-day mean's floor (``ROLLING_7D_MIN_SAMPLES``) and the HRV
    trend's (``HRV_TREND_MIN_SAMPLES``): four is no coverage, five is."""
    aid = _athlete("Europe/Copenhagen")
    _wellness(aid, last=SATURDAY.date(), worn_days=worn, resting_hr=48.0, hrv_ms=62.0)
    assert _coverage(SATURDAY) is covered


@pytest.mark.parametrize(
    ("worn_on", "covered"),
    [({0, 6, 12, 18, 24}, False), ({0, 1, 2, 3, 4}, True)],
    ids=["six-days-apart", "consecutive"],
)
def test_the_five_nights_fall_inside_one_seven_day_span(worn_on, covered):
    """Science post-review, Must 2: a channel reads as persistently off only on a 7-day mean of
    five nights, so five nights six days apart can never show it persistently adverse; five in a
    row can."""
    aid = _athlete("Europe/Copenhagen")
    _wellness(aid, last=SATURDAY.date(), worn_on=worn_on, resting_hr=48.0, hrv_ms=62.0)
    assert _coverage(SATURDAY) is covered


# ── a beaten prescription reaches the flags and the thresholds read ───────────

#: Four planned rides of 4 x 5 min at 100 % of FTP: Monday and Wednesday of 2026-W41 and W42.
BEATEN_RIDE_DAYS = (5, 7, 12, 14)


def _rides_beating_their_targets(aid) -> None:
    """FTP 250 declared on 1 September; four planned rides of 4 x 5 min at 100 % of it, each done
    8 % over every rep (``rep_analysis``), rated 3 on the watch, and linked to its session."""
    _tool("declare_threshold", {"sport": "bike", "anchor": "ftp", "value": 250, "protocol": "ftp_20min"},
          dt.datetime(2026, 9, 1, 12, 0, tzinfo=CPH))
    reps = [0.08] * 4
    with use_subject(SUBJECT):
        for week, days in ((41, ("mon", "wed")), (42, ("mon", "wed"))):
            seed_week(week_yaml(f"2026-W{week}", [
                endurance_session(sport="bike", day=day, minutes=32, workout_type="endurance",
                                  sid=f"s_reps{week}{day}x", title=f"Reps {day}",
                                  structure_yaml=rep_structure_yaml(reps))
                for day in days
            ]))
    links = ("s_reps41monx", "s_reps41wedx", "s_reps42monx", "s_reps42wedx")
    for i, (day, link) in enumerate(zip(BEATEN_RIDE_DAYS, links, strict=True)):
        _activity(aid, dt.datetime(2026, 10, day, 7, 0, tzinfo=CPH), key=f"ride{i}", sport=SportType.BIKE, link=link,
                  workout_rpe=30, intensity_ratio=0.85, interval_analysis=rep_analysis(reps, metrics={"ftp": 250.0}),
                  session_intent={"primary": "threshold", "structure": "short_intervals",
                                  "work_intensity_basis": "avg_power/ftp"})


@pytest.mark.parametrize(("worn", "headroom"), [(1, False), (28, True)])
def test_headroom_needs_each_channel_on_its_seven_day_minimum(worn, headroom):
    """OD-16 at the flag: four rides 8 % over their FTP targets at RPE 3, resting HR and sleep
    observed. Worn one night, the window cannot show a channel persistently adverse, and headroom
    fired on it; worn every night, it still fires."""
    aid = _athlete("Europe/Copenhagen")
    clock = dt.datetime(2026, 10, 17, 12, 0, tzinfo=CPH)
    _rides_beating_their_targets(aid)
    _wellness(aid, last=clock.date(), worn_days=worn, resting_hr=48.0, sleep_s=27_000.0)

    flags = _tool("week_review", {}, clock)["execution_flags"]["flags"]
    assert any(f["flag"] == "headroom_candidate" and f["sport"] == "bike" for f in flags) is headroom


def test_rides_beating_their_ftp_targets_raise_the_stale_anchor_and_its_retest():
    """Four rides, each 8 % over a 100 %-of-FTP prescription, rated 3 on the watch: each ride's
    comparison with its session (the comparator's own) reads as 8.0 % evidence, ``anchor_stale_low``
    fires, and the thresholds read recommends the ``execution_exceeds_zones`` retest. As the
    comparator's fraction, 0.08 against a 3.0 gate, none of it could fire."""
    aid = _athlete("Europe/Copenhagen")
    clock = dt.datetime(2026, 10, 17, 12, 0, tzinfo=CPH)
    _rides_beating_their_targets(aid)

    flags = _tool("week_review", {}, clock)["execution_flags"]["flags"]
    stale = next(f for f in flags if f["flag"] == "anchor_stale_low")
    assert stale["sport"] == "bike"
    assert {e["value"] for e in stale["evidence"]} == {8.0}

    view = _tool("thresholds", {"sport": "bike"}, clock)
    retests = [a for a in view.get("actions", []) if "execution_exceeds_zones" in a["rationale"]]
    assert [(a["type"], a["anchor"]) for a in retests] == [("retest_recommended", "ftp")]
