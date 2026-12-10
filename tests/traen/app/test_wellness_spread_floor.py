"""The wellness spread floor (the toolkit evaluation's item 8, 2026-10-17).

A wellness band is the athlete's own: the median of the 28 days before, and their robust
spread, 1.4826 x MAD. A metric that sits on one value most days has a MAD near zero, and
against it an ordinary dip read as an extreme: the evaluation, reading traen through ``/mcp``,
saw Body Battery high 82 at z -23.6 on mornings at the 100 cap, and sleep efficiency 0.94 at
z -3.2. Every z, band and flag in ``wellness_view`` now divides by the larger of the robust
spread and the metric's floor (``SPREAD_FLOORS``), so every reader serves the same band:
``wellness`` (through the handler ``/mcp`` runs), ``session_context`` and the week's flags
(through their read functions). One night never flags (WORKLOG D234): a dip is the row's band.

The headroom gate's wellness veto (``execution_flags.wellness_evidence``: any channel
persistently adverse) reads the 7-day means and the HRV trend on those bands. Its channels'
floors sit below an ordinary athlete's own spread, so it reads every such athlete as before:
the probes below run a normal athlete, a ceiling-heavy Body Battery, a stable sleep efficiency
and a real adverse week with the floor and without it. The floor moves a reading only where a
resting HR's band had collapsed below one beat, and both such readings are pinned last.

On Copenhagen-zoned clocks at midday; the rows are the sync's own, eleven a day
(``tests/traen/wellness_fixtures.py``).
"""

from __future__ import annotations

import datetime as dt
import math
import random
from zoneinfo import ZoneInfo

import pytest
import time_machine

from tests.traen.adherence_fixtures import seed_done_reps
from tests.traen.mcp_calls import mcp_call
from tests.traen.wellness_fixtures import add_garmin_day
from traen.analytics import wellness_view as wv
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, RawActivity, WellnessMetric
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import SportType

SUBJECT = "wellness-floor@example.invalid"
COPENHAGEN = ZoneInfo("Europe/Copenhagen")
#: Wednesday of 2026-W42, midday on the athlete's clock.
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=COPENHAGEN)
TODAY = dt.date(2026, 10, 14)
WEEK = "2026-W42"
RUN_KEY = "6150517001"

#: A night's sleep efficiency near its 1.0 ceiling, a week's cycle: median 0.98, MAD 0.005.
EFFICIENCY = (0.98, 0.99, 0.97, 0.98, 0.985, 0.975, 0.98)
#: A week's cycle that sums to zero, so a 7-day mean sits on the band's median.
CYCLE = (0, 1, -1, 0, 2, -2, 0)


@pytest.fixture
def athlete():
    return provision_user(SUBJECT)


def _mcp(name: str, **args) -> dict:
    return mcp_call(SUBJECT, name, args, clock=CLOCK)


def _table(tsv: str) -> dict[str, dict[str, str]]:
    """The metrics TSV, one row per metric, keyed by the metric column."""
    header, *lines = tsv.splitlines()
    columns = header.split("\t")
    return {row["metric"]: row for row in (dict(zip(columns, line.split("\t"), strict=True)) for line in lines)}


def _awake(sleep_min: float, efficiency: float) -> float:
    """The minutes awake in Garmin's sleep window that make a night of ``sleep_min`` read
    ``efficiency`` (the extractor's sleep over the window)."""
    return sleep_min * (1.0 / efficiency - 1.0)


def _store(athlete, days: dict[int, dict[str, float]]) -> None:
    """One synced day per ``back`` (days before today), eleven rows each."""
    with use_athlete(athlete), open_session() as s:
        for back, values in sorted(days.items(), reverse=True):
            add_garmin_day(s, TODAY - dt.timedelta(days=back), **values)


# ── The evaluation's two readings, on a rested athlete's month ─────────────────────────


def _rested(back: int) -> dict[str, float]:
    """An ordinary day of a rested athlete, ``back`` days before today: Body Battery high at
    the cap, 100 and 99 in turn (median 99.5 and a MAD of half a point: the evaluation's
    band, against which 82 read z -23.6), and a night's efficiency on ``EFFICIENCY``."""
    sleep = 450.0 + (back % 7) * 5 - 15
    return {
        "overnight_hrv": 60.0 + back % 5 - 2,
        "resting_hr": 48.0 + back % 3 - 1,
        "sleep_min": sleep,
        "awake_min": _awake(sleep, EFFICIENCY[back % 7]),
        "sleep_score": 78.0 + back % 5,
        "stress": 28.0 + (back * 7) % 9,
        "bb_high": 100.0 if back % 2 == 0 else 99.0,
        "bb_low": 18.0 + (back * 5) % 11,
    }


def _rested_month_and_this_morning(athlete) -> None:
    """Forty ordinary days, then this morning: a Body Battery that charged to 82 and a night
    at 0.94 efficiency (about 28 minutes awake): an ordinary poorer night."""
    days = {back: _rested(back) for back in range(1, 40)}
    days[0] = {**_rested(0), "bb_high": 82.0, "awake_min": _awake(_rested(0)["sleep_min"], 0.94)}
    _store(athlete, days)


def test_every_metric_the_tool_serves_has_its_floor():
    """One table, every metric the ``metrics`` parameter takes, each floor positive and in
    the space its metric is scored in; every band reads it, HRV's in ln space."""
    from typing import get_args

    from traen.app.tools.reads import WellnessMetricName

    assert {m.value for m in wv.SPREAD_FLOORS} == set(get_args(WellnessMetricName)) == {m.value for m in WellnessMetric}
    for metric, floor in wv.SPREAD_FLOORS.items():
        assert floor > 0 and math.isfinite(floor), metric
        assert wv.BAND_CFG[metric.value].min_spread == floor, metric
    assert wv.BAND_CFG["overnight_hrv"].transform == "ln"
    assert wv.SPREAD_FLOORS[WellnessMetric.OVERNIGHT_HRV] < 0.15  # below every nightly ln-HRV SD reported
    # The week's flagged metrics are the same bands, so its flags and the tool cannot disagree.
    assert all(cfg is wv.BAND_CFG[name] for name, cfg in wv.METRIC_CFG.items())


def test_the_wellness_tool_reads_the_evaluations_ceiling_readings_as_plausible(athlete):
    _rested_month_and_this_morning(athlete)
    view = _mcp("wellness", metrics=["body_battery_high", "sleep_efficiency"])
    table = _table(view["metrics"])

    battery = table["body_battery_high"]
    assert (battery["latest"], battery["date"], battery["chronic_med"]) == ("82.0", TODAY.isoformat(), "99.5")
    assert float(battery["daily_z"]) == pytest.approx((82.0 - 99.5) / 10.0)  # it read -23.607
    assert battery["daily_band"] == "low_strong"
    efficiency = table["sleep_efficiency_ratio"]
    assert float(efficiency["latest"]) == pytest.approx(0.94, abs=1e-4)
    assert float(efficiency["chronic_med"]) == pytest.approx(0.98, abs=1e-4)
    assert float(efficiency["daily_z"]) == pytest.approx((0.94 - 0.98) / 0.03, abs=0.005)  # it read -5.4
    assert efficiency["daily_band"] == "low_mild"
    # This morning's Body Battery is a strong dip, not an extreme, in its row; one morning flags
    # nothing, and neither metric is a persistent channel (WORKLOG D234).
    assert view["flags"] == []


def test_the_weeks_flags_carry_no_single_morning(athlete):
    """The week summary's flags are multi-night readings alone: this morning's dip, which read
    as a daily-point extreme at z -23.6 before the floor and a strong one after it, is no flag."""
    from traen.analytics.week import get_week_summary

    _rested_month_and_this_morning(athlete)
    with time_machine.travel(CLOCK, tick=False), use_athlete(athlete), open_session() as s:
        flags = get_week_summary(s, WEEK).wellness_flags

    assert flags == []


def test_session_contexts_morning_reads_the_same_band(athlete):
    """The session's morning (the overnight HRV, resting HR and sleep duration) is the
    ``wellness`` tool's band on that night, floor and all."""
    from traen.analytics.session_analysis.toolkit_reads import session_context

    _rested_month_and_this_morning(athlete)
    with use_athlete(athlete), open_session() as s:
        raw = RawActivity(provider="garmin", provider_activity_id=RUN_KEY, generated_by="sync", processed=True,
                          raw_data={"activityId": RUN_KEY, "activityType": {"typeKey": "running"}})
        s.add(raw)
        s.flush()
        s.add(ActivityResult(raw_activity_id=raw.id, sport_type=SportType.RUN, duration_minutes=45,
                             started_at=dt.datetime(2026, 10, 14, 5, 0, tzinfo=dt.UTC),  # 07:00 today
                             load_score=50.0, generated_by="sync", data_tier="full"))
    with time_machine.travel(CLOCK, tick=False), use_athlete(athlete), open_session() as s:
        context = session_context(s, activity_key=RUN_KEY, as_of=TODAY.isoformat())

    morning = {m["metric"]: m for m in context["wellness"]["morning_of"]["metrics"]}
    assert set(morning) == {"overnight_hrv", "resting_hr", "sleep_duration"}
    (today,) = [day for day in _mcp("wellness", detail=True)["days"] if day["date"] == TODAY.isoformat()]
    for metric, read in morning.items():
        band = today["baselines"][metric]
        assert {key: read[key] for key in ("observed_value", "chronic_median", "z_chronic", "deviation_chronic")} == {
            key: band[key] for key in ("observed_value", "chronic_median", "z_chronic", "deviation_chronic")}, metric


# ── The headroom gate on realistic histories, with the floor and without it ────────────


def _noisy(seed: int, *, battery: float = 88.0, efficiency: float = 0.95, efficiency_sd: float = 0.02,
           days: int = 70) -> dict[int, dict[str, float]]:
    """``days`` ordinary days and today, keyed by ``back``: independent noise at the m007
    research's sizes (ln HRV 0.10, resting HR 1.8 bpm, sleep 45 min, sleep score 6, stress 5,
    Body Battery 9 and 7), rounded and capped as the watch stores them. ``battery`` is the
    morning charge's level before Garmin's 100 cap."""
    rng = random.Random(seed)
    out: dict[int, dict[str, float]] = {}
    for back in range(days, -1, -1):
        sleep = float(round(450 + rng.gauss(0, 45)))
        out[back] = {
            "overnight_hrv": float(round(60 * math.exp(rng.gauss(0, 0.10)))),
            "resting_hr": float(round(48 + rng.gauss(0, 1.8))),
            "sleep_min": sleep,
            "awake_min": _awake(sleep, min(1.0, efficiency + rng.gauss(0, efficiency_sd))),
            "sleep_score": float(min(100, round(82 + rng.gauss(0, 6)))),
            "stress": float(round(26 + rng.gauss(0, 5))),
            "bb_high": float(max(5, min(100, round(battery + rng.gauss(0, 9))))),
            "bb_low": float(max(5, min(100, round(26 + rng.gauss(0, 7))))),
        }
    return out


def _adverse_nights(days: dict[int, dict[str, float]], nights: int = 5, *, hrv: float = 0.75,
                    resting_hr: float = 5.0) -> dict[int, dict[str, float]]:
    """The last ``nights`` nights, today's included: HRV down by ``1 - hrv``, resting HR up."""
    out = {back: dict(values) for back, values in days.items()}
    for back in range(nights):
        out[back]["overnight_hrv"] = float(round(out[back]["overnight_hrv"] * hrv))
        out[back]["resting_hr"] += resting_hr
    return out


def _headroom_sessions(athlete) -> None:
    """Four planned bike sessions in two ISO weeks, each beating its power targets at low RPE: the
    execution half of ``headroom_candidate`` holds, so the wellness gate alone decides it."""
    with use_athlete(athlete):
        seed_done_reps(
            [TODAY - dt.timedelta(days=back) for back in (3, 5, 10, 12)], [0.05] * 4, at=dt.time(6, 0),
            minutes=60, provider="test", workout_rpe=30, intensity_ratio=0.85,
            session_intent={"primary": "threshold", "structure": "intervals", "work_intensity_basis": "avg_power/ftp"},
        )


def _gate(athlete) -> tuple[dict[dt.date, list[str]], bool]:
    """The headroom gate's wellness reading on the 28 days ending today: each day a channel is
    persistently adverse, with those channels (``persistent_channel`` on the week summaries'
    flags), and whether the gate lets ``headroom_candidate`` through (``build_execution_flags``)."""
    from collections import defaultdict

    from traen.analytics.execution_flags import build_execution_flags, persistent_channel
    from traen.analytics.week import get_week_summary

    start = TODAY - dt.timedelta(days=27)
    weeks = sorted({f"{d.isocalendar()[0]}-W{d.isocalendar()[1]:02d}"
                    for d in (start + dt.timedelta(days=k) for k in range(28))})
    with time_machine.travel(CLOCK, tick=False), use_athlete(athlete), open_session() as s:
        flags = [f for week in weeks for f in get_week_summary(s, week).wellness_flags if start <= f.date <= TODAY]
        headroom = "headroom_candidate" in {f.flag for f in build_execution_flags(s, as_of=TODAY).flags}
    adverse: dict[dt.date, set[str]] = defaultdict(set)
    for flag in flags:
        if (channel := persistent_channel(flag)) is not None:
            adverse[flag.date].add(channel)
    return {day: sorted(channels) for day, channels in adverse.items()}, headroom


def _without_the_floor(monkeypatch) -> None:
    """Every band at its own robust spread, as before the floor (none of these histories has
    a channel whose MAD is zero, where the old reads refused to score)."""
    monkeypatch.setattr(wv, "SPREAD_FLOORS", {metric: 1e-9 for metric in WellnessMetric})


#: The days seed 7's HRV noise holds a concern streak by chance alone (the 7-day mean 0.5 SD
#: below its reference for 3 days or more), as an ordinary athlete's trend can: one channel,
#: which withholds headroom alone since WORKLOG D234 (E-S183 measures how often on real nights).
HRV_BY_CHANCE = (dt.date(2026, 9, 17), dt.date(2026, 9, 18), *(dt.date(2026, 10, d) for d in range(1, 12)))
#: Five nights of HRV 25 % down and resting HR 5 beats up: the resting HR's 7-day mean
#: persistently up from the third night on, beside the HRV trend.
ADVERSE_WEEK = tuple(TODAY - dt.timedelta(days=back) for back in (2, 1, 0))


@pytest.mark.parametrize(("history", "persistent"), [
    pytest.param(lambda: _noisy(7), dict.fromkeys(HRV_BY_CHANCE, ["hrv"]), id="normal-athlete"),
    pytest.param(lambda: _noisy(7, battery=100.0), dict.fromkeys(HRV_BY_CHANCE, ["hrv"]),
                 id="ceiling-heavy-body-battery"),
    pytest.param(lambda: _noisy(7, efficiency=0.985, efficiency_sd=0.006), dict.fromkeys(HRV_BY_CHANCE, ["hrv"]),
                 id="stable-sleep-efficiency"),
    pytest.param(lambda: _adverse_nights(_noisy(7)),
                 dict.fromkeys(HRV_BY_CHANCE, ["hrv"]) | dict.fromkeys(ADVERSE_WEEK, ["hrv", "resting_hr"]),
                 id="real-adverse-week"),
])
def test_the_floor_moves_no_gate_reading_on_an_ordinary_athlete(athlete, monkeypatch, history, persistent):
    """Each probe's persistent days, channel for channel, and the gate's verdict are the same
    with the floor and without it; Body Battery and sleep efficiency are never a channel."""
    _store(athlete, history())
    _headroom_sessions(athlete)

    floored = _gate(athlete)
    _without_the_floor(monkeypatch)
    assert _gate(athlete) == floored

    days, headroom = floored
    assert days == persistent
    assert headroom is False  # a channel persistently adverse in the window withholds it


# ── The two verdicts the floor moves: a resting HR banded below one beat ────────────────


def _steady(back: int, *, resting_hr: float) -> dict[str, float]:
    """An ordinary day whose every 7-day mean sits on its band's median (``CYCLE``), with the
    resting HR given."""
    step = CYCLE[back % 7]
    return {
        "overnight_hrv": 62.0 + 4 * step,
        "resting_hr": resting_hr,
        "sleep_min": 450.0 + 30 * step,
        "sleep_score": 82.0 + 3 * step,
        "stress": 26.0 + 3 * step,
        "bb_high": 88.0 + 3 * step,
        "bb_low": 26.0 + 3 * step,
    }


def test_a_real_adverse_week_trips_the_gate_on_a_resting_hr_that_never_moves(athlete):
    """A resting HR on the same whole beat most nights has a MAD of zero. The old band refused
    to score it (``insufficient_variability``), so the resting-HR channel was blind, and five
    nights of resting HR 3 beats up read as nothing. Against the floor's one-beat band the
    7-day mean is persistently up, beside the HRV trend (25 % down), and either withholds
    headroom."""
    days = {
        back: _steady(back, resting_hr=43.0 if back % 4 == 0 else 41.0 if back % 7 == 0 else 42.0)
        for back in range(5, 70)
    }
    days.update({back: {**_steady(back, resting_hr=45.0),
                        "overnight_hrv": float(round(_steady(back, resting_hr=45.0)["overnight_hrv"] * 0.75))}
                 for back in range(5)})
    _store(athlete, days)
    _headroom_sessions(athlete)

    adverse, headroom = _gate(athlete)
    assert adverse == {TODAY - dt.timedelta(days=1): ["hrv", "resting_hr"], TODAY: ["hrv", "resting_hr"]}
    assert headroom is False


def test_a_resting_hr_week_within_one_beat_is_no_channel(athlete):
    """A resting HR on 42 most nights and 43 on the rest. With a week at 43 and 44 in it,
    today's band has a median of 42.5 and a MAD of half a beat, 0.74 bpm, and the week (its
    mean 0.8 beats up) read as a persistent rise beside a week of HRV 10 % down. Within one
    beat it is no rise; against the floor's one-beat band it reads normal, and the HRV trend
    is the one channel persistently adverse (which withholds headroom alone, WORKLOG D234).

    Yesterday's band is the rounding's too: 42 on 15 of its 28 nights, a MAD of zero, the
    week 1.1 beats above its median and under a beat above the athlete's level. A floor of
    one beat (1.0) instead of a one-beat MAD reads that as a rise, a second channel (the
    TK-C review's options, ``b5ff3d60:wiki/history/improvement-pipeline/CROSS_GAP_NOTES.md``)."""
    week = (43.0, 44.0, 43.0, 43.0, 44.0, 43.0, 43.0)  # today, yesterday, ...
    days = {back: _steady(back, resting_hr=43.0 if back % 11 in (0, 3, 6, 9) else 42.0) for back in range(7, 70)}
    days.update({back: {**_steady(back, resting_hr=week[back]),
                        "overnight_hrv": float(round(_steady(back, resting_hr=0.0)["overnight_hrv"] * 0.9))}
                 for back in range(7)})
    _store(athlete, days)
    _headroom_sessions(athlete)

    adverse, headroom = _gate(athlete)
    assert adverse == dict.fromkeys((TODAY - dt.timedelta(days=back) for back in (2, 1, 0)), ["hrv"])
    assert headroom is False
