"""Every read of a recording's efforts leaves a flagged recording out, and says so (WP34 PR 2, WORKLOG D63).

The readers the census found and the science reviewer's census rulings bind: the overview's bests, aerobic
efficiency, VO2max readings, yearly HR maxima, swim paces, test list and key sessions; ``benchmarks``; the
week's efficiency trend; the Stats efficiency, VO2max, Personal bests (the farthest session) and Best-efforts
cards; ``session_context``'s comparables; and ``activity_detail``, which says the flag and its reason. Each
fixture holds a flagged recording that would otherwise win, and an unflag puts every result back exactly.
Every key, date and value is invented. Direct ``ThresholdAnchorCandidate`` inserts are sanctioned test seeding.
"""

from __future__ import annotations

import datetime as dt
import re

import pytest
import time_machine
from sqlalchemy import select

from tests.traen import session_analysis_fixtures as fx
from tests.traen.activity_fixtures import add_activity
from tests.traen.analytics.test_efficiency import _act, _steady_bike
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.benchmarks import get_benchmarks
from traen.analytics.efficiency import weekly_efficiency_from_rows
from traen.analytics.flagged_recording import flagged_detail
from traen.app import tools
from traen.db.context import use_athlete
from traen.db.models import (
    ATHLETE_FLAGGED,
    ActivityFlag,
    ActivityResult,
    AnchorId,
    AnchorSport,
    PeakEffort,
    ProtocolQuality,
    RawActivity,
)
from traen.db.session import open_session
from traen.db.tenancy import provision_user, resolve_athlete_id, use_subject
from traen.enums import SportType
from traen.memo import analytics_memo
from traen.timezone import athlete_today

SUBJECT = "github|wp34-reads"
REASON = "no GPS: the wrist guessed the speed"
#: Strings a sentence about a flag must never carry (the science pre review's Q4, rule 1).
_NEVER = ("the transform flagged", "GPS spike", "the athlete flagged")


def _set_flag(key: str, on: bool) -> None:
    """The flag as ``traen flag`` leaves it: its row, and the code every transform writes."""
    with use_athlete(resolve_athlete_id(SUBJECT)), open_session() as s:
        row = s.execute(
            select(ActivityResult).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(RawActivity.provider_activity_id == key)
        ).scalar_one()
        if on:
            s.add(ActivityFlag(provider="garmin", provider_activity_id=key, reason=REASON))
            row.anomalies = [*(row.anomalies or []), ATHLETE_FLAGGED]
        else:
            live = s.execute(select(ActivityFlag).where(
                ActivityFlag.provider_activity_id == key, ActivityFlag.unflagged_at.is_(None),
            )).scalar_one()
            live.unflagged_at = dt.datetime.now(dt.UTC)
            row.anomalies = [c for c in row.anomalies if c != ATHLETE_FLAGGED] or None
        s.commit()


def _add(s, key: str, sport: SportType, at: dt.datetime, minutes: int, **fields) -> ActivityResult:
    return add_activity(s, at, sport=sport, minutes=minutes, key=key, generated_by="test", load_score=50.0, **fields)


@pytest.fixture
def still_clock():
    """The clock held at the test's start. The overview's header stamps the minute it was generated
    ("generated 2026-11-16 20:20 local."), so two renders a test compares whole could differ by a
    minute that ticked over between them (seen 2026-11-16: `20:20` against `20:21`)."""
    with time_machine.travel(dt.datetime.now(dt.timezone.utc), tick=False):
        yield


@pytest.fixture
def day(still_clock) -> dt.date:
    """Sixty days back: inside the key-session window, every activity in one month."""
    provision_user(SUBJECT)
    with use_athlete(resolve_athlete_id(SUBJECT)), open_session() as s:
        today = athlete_today()
        d = today - dt.timedelta(days=60)
        if d.day > 25:  # keep the whole fixture inside one calendar month
            d = d.replace(day=20)

        def at(hour: int) -> dt.datetime:
            return dt.datetime.combine(d, dt.time(hour, 0))

        add_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", today - dt.timedelta(days=5),
                      derivation_method="test fixture",
                      evidence_ref={"recorded_via": "test", "test_protocol_id": "ftp_20min"},
                      protocol_quality=ProtocolQuality.ACCEPTABLE)
        _add(s, "honestride", SportType.BIKE, at(6), 60, distance_km=30.0, avg_hr=140, max_hr=170, avg_power=200,
             weighted_power=210, peak_power_20min=240, peak_power_5min=270, vo2max=50.0, title="Ride")
        _add(s, "glitchride", SportType.BIKE, at(8), 60, distance_km=95.0, avg_hr=140, max_hr=215, avg_power=200,
             weighted_power=210, peak_power_20min=400, peak_power_5min=500, vo2max=70.0, title="Ride")
        _add(s, "ftptest", SportType.BIKE, at(9), 40, distance_km=20.0, avg_hr=160, max_hr=180, avg_power=280,
             weighted_power=285, peak_power_20min=300, peak_power_5min=320, peak_power_1min=400, title="FTP test")
        _add(s, "efhonest", SportType.BIKE, at(10), 45, distance_km=20.0, avg_hr=120, max_hr=150, avg_power=160,
             weighted_power=160, title="Easy")
        _add(s, "efglitch", SportType.BIKE, at(11), 45, distance_km=20.0, avg_hr=80, max_hr=100, avg_power=160,
             weighted_power=160, title="Easy")
        run = _add(s, "glitchlongrun", SportType.RUN, at(12), 80, distance_km=16.0, avg_hr=150, max_hr=175,
                   title="Long run")
        s.add(PeakEffort(activity_result_id=run.id, sport_type=SportType.RUN, effort_type="pace",
                         distance_meters=1000.0, value=150.0, recorded_at=at(12)))
        _add(s, "honestrun", SportType.RUN, at(14), 45, distance_km=9.0, avg_hr=145, max_hr=165, title="Run")
        _add(s, "glitchswim", SportType.SWIM, at(15), 22, distance_km=2.0, title="Swim")
        _add(s, "honestswim", SportType.SWIM, at(16), 40, distance_km=2.0, title="Swim")
        s.commit()
    return d


def _overview(*sections: str) -> str:
    with use_subject(SUBJECT):
        return tools.athlete_overview(sections=list(sections), max_chars=50_000)["text"]


def _row(text: str, first: str) -> list[str]:
    """The TSV row of ``text`` whose first cell is ``first``."""
    return next(line.split("\t") for line in text.splitlines() if line.startswith(first + "\t"))


def _cell(text: str, header_first: str, first: str, column: str) -> str:
    """One cell of the table whose header starts with ``header_first`` and names ``column``."""
    lines = text.splitlines()
    at = next(i for i, line in enumerate(lines)
              if line.startswith(header_first + "\t") and column in line.split("\t"))
    header = lines[at].split("\t")
    row = next(line.split("\t") for line in lines[at + 1:] if line.startswith(first + "\t"))
    return row[header.index(column)]


def test_the_monthly_bests_vo2max_and_efficiency_leave_a_flagged_recording_out(day):
    month = day.strftime("%Y-%m")
    before = _overview("monthly")
    assert (_cell(before, "month", month, "bike20"), _cell(before, "month", month, "bike5")) == ("400", "500")
    assert _cell(before, "month", month, "vo2_bike") == "70"
    assert _cell(before, "month", month, "ef_bo") == "1.67 (2)"
    assert "flagged as a glitch" not in before

    for key in ("glitchride", "efglitch"):
        _set_flag(key, True)
    flagged = _overview("monthly")
    assert (_cell(flagged, "month", month, "bike20"), _cell(flagged, "month", month, "bike5")) == ("300", "320")
    assert _cell(flagged, "month", month, "vo2_bike") == "50"
    assert _cell(flagged, "month", month, "ef_bo") == "1.33 (1)"
    assert "2 recordings flagged as a glitch (glitchride, efglitch) left out of bike20, bike5" in flagged
    assert "a later row may still carry the VO2max value the device moved" in flagged
    assert not any(word in flagged for word in _NEVER)
    # Its volume and load still count.
    assert _cell(flagged, "month", month, "bike_km") == _cell(before, "month", month, "bike_km")

    for key in ("glitchride", "efglitch"):
        _set_flag(key, False)
    assert _overview("monthly") == before


def test_the_yearly_hr_maxima_and_the_test_list_leave_a_flagged_recording_out(day):
    before = _overview("thresholds")
    year = str(day.year)
    assert _cell(before, "sport", "bike", year) == "215/170"
    test_row = next(line for line in before.splitlines() if "FTP test" in line)
    assert "\t160\t180\t280\t285\t400\t320\t300\t" in test_row

    for key in ("glitchride", "ftptest"):
        _set_flag(key, True)
    flagged = _overview("thresholds")
    assert _cell(flagged, "sport", "bike", year) == "170/100"  # 215 and 180 were the glitches
    # Named by key, so the athlete's Claude can open each one in activity_detail (it cannot run `traen flags`).
    assert "2 recordings flagged as a glitch (glitchride, ftptest) left out of these maxima" in flagged
    test_row = next(line for line in flagged.splitlines() if "FTP test" in line)
    assert "FTP test [flagged as a glitch]" in test_row and test_row.endswith("\tftptest")
    assert "\t160\t" not in test_row and "\t300\t" not in test_row  # every measured cell blank
    assert "a title marked [flagged as a glitch] is a recording flagged as a glitch" in flagged
    assert "test_review refuses it with the reason" in flagged

    for key in ("glitchride", "ftptest"):
        _set_flag(key, False)
    assert _overview("thresholds") == before


def test_a_flagged_recording_is_never_key_on_an_effort_and_its_row_is_marked(day):
    before = _overview("key_sessions")
    rows = {line.split("\t")[3]: line.split("\t") for line in before.splitlines() if line.startswith(day.isoformat())}
    assert "Ride" in rows and "Long run" in rows and rows["Long run"][12] == "2:30"
    assert sum(1 for line in before.splitlines() if "\tRide\t" in line) == 2  # both rides key on their power

    for key in ("glitchride", "glitchlongrun"):
        _set_flag(key, True)
    flagged = _overview("key_sessions")
    assert sum(1 for line in flagged.splitlines() if "\tRide\t" in line) == 1  # the glitch ride is key no more
    long_run = next(line.split("\t") for line in flagged.splitlines() if "Long run [flagged as a glitch]" in line)
    header = next(line.split("\t") for line in flagged.splitlines() if line.startswith("date\t"))
    assert long_run[header.index("best1k")] == "" and long_run[header.index("min")] == "80"  # key on its length
    assert long_run[header.index("max_hr")] == "175"  # still printed, under the mark (ruling 6)
    assert "every measured cell of its row comes from it" in flagged
    assert "key on its length or title only; its p5, p20 and best1k are blank" in flagged

    for key in ("glitchride", "glitchlongrun"):
        _set_flag(key, False)
    assert _overview("key_sessions") == before


def test_a_flagged_swim_counts_in_volume_but_sets_no_pace(day):
    before = _overview("performance")
    assert re.search(rf"{day.year}\tunknown\t2\t4\t1:06\t", before)

    _set_flag("glitchride", True)  # no peak efforts stored: it was never on a curve, so it is not counted
    assert "curves above" not in _overview("performance")
    _set_flag("glitchride", False)
    _set_flag("glitchlongrun", True)  # its 1 km peak was on the run curve: this year's, the last 90 d and 28 d
    performance = _overview("performance")
    line = next(text for text in performance.splitlines() if "curves above" in text)
    assert line.startswith(
        "1 recording flagged as a glitch (glitchlongrun) left out of the bike and run curves above: its time"
    )
    assert line.count("glitchlongrun") == 1  # once, though three windows left it out
    _set_flag("glitchlongrun", False)

    _set_flag("glitchswim", True)
    flagged = _overview("performance")
    assert re.search(rf"{day.year}\tunknown\t2\t4\t2:00\t", flagged)
    assert "1 recording flagged as a glitch (glitchswim) counted in n and km but left out of best_avg" in flagged

    _set_flag("glitchswim", False)
    assert _overview("performance") == before


def test_a_flagged_swim_is_not_named_where_it_never_fed(day):
    """Science post review of #669, Must 2: the monthly legend's columns read rides and runs only."""
    _set_flag("glitchswim", True)
    assert "glitchswim" not in _overview("monthly")
    _set_flag("glitchride", True)
    monthly = _overview("monthly")
    assert "1 recording flagged as a glitch (glitchride) left out of bike20" in monthly and "glitchswim" not in monthly


def test_benchmarks_leave_a_flagged_ride_out_and_count_it():
    provision_user(SUBJECT)
    with use_athlete(resolve_athlete_id(SUBJECT)), open_session() as s:
        now = dt.datetime.combine(athlete_today(), dt.time(7, 0))
        for n, (key, power) in enumerate((("bench1", 240), ("bench2", 260), ("benchglitch", 400))):
            _add(s, key, SportType.BIKE, now - dt.timedelta(days=3 + n), 60, avg_power=power, weighted_power=power,
                 avg_hr=150, session_intent={"primary": "threshold", "structure": "continuous"})
        s.commit()

    def median() -> tuple[int | None, list[str]]:
        with use_athlete(resolve_athlete_id(SUBJECT)), open_session() as s:
            result = get_benchmarks(s, sport="bike")
        (row,) = result.rows
        return row.median_power_w, result.notes

    assert median() == (260, [])
    with use_athlete(resolve_athlete_id(SUBJECT)), open_session() as s:  # no intent: never a benchmark input
        _add(s, "benchnointent", SportType.BIKE, now - dt.timedelta(days=9), 60, avg_power=500, avg_hr=150)
        s.commit()
    _set_flag("benchnointent", True)
    assert median() == (260, [])
    _set_flag("benchglitch", True)
    power, notes = median()
    assert power == 250
    assert notes == ["1 recording flagged as a glitch left out of the bike benchmarks: its time, distance and "
                     "load still count; activity_detail on each says it is flagged (the operator's `traen flags` "
                     "lists the reasons)"]
    _set_flag("benchglitch", False)
    assert median() == (260, [])


def test_the_week_efficiency_trend_leaves_flagged_sessions_out():
    """Three honest rides at 200 W and three glitched at 300 W read "improving" against a 200 W baseline; with
    the glitches flagged the week is the baseline's, "stable", and the view counts them."""
    honest = [_steady_bike(weighted_power=200) for _ in range(3)]
    glitches = [_steady_bike(weighted_power=300) for _ in range(3)]
    baseline = [_steady_bike(weighted_power=200) for _ in range(4)]
    assert weekly_efficiency_from_rows(honest + glitches, baseline, []).by_sport["bike"].trend == "improving"

    for row in glitches:
        row.anomalies = [ATHLETE_FLAGGED]
    summary = weekly_efficiency_from_rows(honest + glitches, baseline, [])
    bike = summary.by_sport["bike"]
    assert (bike.trend, bike.n_week) == ("stable", 3)
    assert summary.agent_view()["flagged_left_out"].startswith("3 recordings flagged as a glitch left out of every")

    rpe = [_act(SportType.BIKE, rpe=4, data_tier="manual", intensity_ratio=0.75,
                session_intent={"work_intensity_basis": "avg_power/ftp"}) for _ in range(4)]
    rpe[0].anomalies = [ATHLETE_FLAGGED]
    assert weekly_efficiency_from_rows([], [], rpe).rpe_vs_output["bike"].n == 3

    # Counted only where it would have been an input: a flagged interval session never was (not steady).
    stray = _act(SportType.BIKE, weighted_power=300, avg_hr=150, anomalies=[ATHLETE_FLAGGED])
    assert weekly_efficiency_from_rows(honest + glitches + [stray], baseline, []).flagged_left_out == 3

    # A week whose only qualifying rides are flagged says why, rather than nothing.
    alone = weekly_efficiency_from_rows(glitches, [], [])
    assert alone is not None and alone.by_sport == {} and alone.rpe_vs_output == {}
    assert alone.agent_view()["flagged_left_out"].startswith("3 recordings flagged as a glitch left out of every")
    assert weekly_efficiency_from_rows([stray], [], []) is None  # nothing it would have read: silent, as before

    for row in glitches:
        row.anomalies = None
    assert "flagged_left_out" not in weekly_efficiency_from_rows(honest + glitches, baseline, []).agent_view()


def test_activity_detail_says_the_flag_and_its_reason_instead_of_the_code(day):
    with use_subject(SUBJECT):
        before = tools.activity_detail(activity_key="glitchride")
    assert "flagged" not in before
    _set_flag("glitchride", True)
    with use_subject(SUBJECT):
        flagged = tools.activity_detail(activity_key="glitchride")
    assert flagged["flagged"] == flagged_detail(REASON)
    assert REASON in flagged["flagged"] and ATHLETE_FLAGGED not in str(flagged.get("anomalies"))
    # Never "every threshold": one declared from it stays as declared (owner choice 3).
    assert "except a threshold declared from it, which stays as declared" in flagged["flagged"]
    _set_flag("glitchride", False)
    with use_subject(SUBJECT):
        assert tools.activity_detail(activity_key="glitchride") == before


def test_activity_detail_names_a_threshold_declared_from_the_flagged_recording(day):
    """Science post review of #669, Must 1: the declaration stays, and the sentence says which."""
    with use_athlete(resolve_athlete_id(SUBJECT)), open_session() as s:
        add_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 380.0, "W", day, evidence_ref={
            "declared_via": "test_review", "activity_keys": ["glitchride"], "self_reported": False,
            "test_protocol_id": "ftp_20min"})
        s.commit()
    _set_flag("glitchride", True)
    with use_subject(SUBJECT):
        sentence = tools.activity_detail(activity_key="glitchride")["flagged"]
    assert f"ftp 380 W, declared on {day.isoformat()} from it, which stays as declared" in sentence


# ── session_context's comparables ────────────────────────────────────────────


@pytest.fixture
def two_rides():
    with time_machine.travel(fx.CLOCK, tick=False):
        aid = fx.seed_five_by_five()
        fx.seed_comparable_ride()
    return aid


def _flag_comparable(aid, on: bool) -> None:
    with use_athlete(aid), open_session() as s:
        row = s.execute(
            select(ActivityResult).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(RawActivity.provider_activity_id == fx.COMPARABLE_KEY)
        ).scalar_one()
        row.anomalies = [ATHLETE_FLAGGED] if on else None
        s.commit()


def _context(aid) -> dict:
    from traen.analytics.session_analysis.toolkit_reads import session_context

    with use_athlete(aid), analytics_memo(), open_session() as s:
        return session_context(s, activity_key=fx.KEY, as_of=fx.AS_OF)["comparables"]


def test_a_flagged_ride_is_no_comparable_and_is_counted(two_rides):
    before = _context(two_rides)
    assert before["matched"] == 1 and "flagged_left_out" not in before

    _flag_comparable(two_rides, True)
    flagged = _context(two_rides)
    assert (flagged["candidates"], flagged["matched"], flagged.get("sessions", [])) == (0, 0, [])
    assert flagged["flagged_left_out"].startswith(
        f"1 recording flagged as a glitch ({fx.COMPARABLE_KEY}) left out of the comparable sessions"
    )
    assert "activity_detail on each says it is flagged" in flagged["flagged_left_out"]

    _flag_comparable(two_rides, False)
    assert _context(two_rides) == before


def test_week_review_names_the_flagged_rides_its_efficiency_left_out():
    """The efficiency sentence ``week_review`` publishes names each flagged recording by key, as the overview's
    do, so the athlete's Claude can open it in activity_detail."""
    from tests.traen.analytics.test_efficiency import _STEADY_BIKE

    provision_user(SUBJECT)
    with use_athlete(resolve_athlete_id(SUBJECT)), open_session() as s:
        start = dt.datetime.combine(athlete_today(), dt.time(5, 0))
        for n, key in enumerate(("weekglitch1", "weekglitch2")):
            _add(s, key, SportType.BIKE, start + dt.timedelta(minutes=70 * n), 60, session_intent=_STEADY_BIKE,
                 intensity_ratio=0.68, weighted_power=300, avg_hr=140)
        s.commit()
    with use_subject(SUBJECT):
        assert "flagged_left_out" not in (tools.week_review()["efficiency"] or {})
    for key in ("weekglitch1", "weekglitch2"):
        _set_flag(key, True)
    with use_subject(SUBJECT):
        sentence = tools.week_review()["efficiency"]["flagged_left_out"]
    assert sentence.startswith(
        "2 recordings flagged as a glitch (weekglitch1, weekglitch2) left out of every efficiency figure"
    )


# ── the reads that show a flagged recording's own values say so (WP42, F32; R1 item 6's wordings) ──

#: The reviewer's sentence for a read of one recording, pinned here as the athlete's Claude reads it.
_SUBJECT_NOTE = (
    "[flagged as a glitch] read this recording's measured values as unknown; its time, distance and load still "
    "count; a threshold declared from it stays as declared; activity_detail says why."
)


def _flag_subject(aid, on: bool) -> None:
    with use_athlete(aid), open_session() as s:
        row = s.execute(
            select(ActivityResult).join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
            .where(RawActivity.provider_activity_id == fx.KEY)
        ).scalar_one()
        row.anomalies = [ATHLETE_FLAGGED] if on else None
        s.commit()


def _subject_reads(aid) -> dict:
    from traen.analytics.session_analysis import toolkit_reads

    with use_athlete(aid), analytics_memo(), open_session() as s:
        return {
            "context": toolkit_reads.session_context(s, activity_key=fx.KEY, as_of=fx.AS_OF)["activity"],
            "structure": toolkit_reads.session_structure(s, activity_key=fx.KEY),
            "stats": toolkit_reads.session_stats(s, activity_key=fx.KEY, segments=["rep:3"], channels=["power"],
                                                 stats=["mean"]),
        }


@pytest.mark.parametrize("read", ["context", "structure", "stats"])
def test_a_read_of_one_flagged_recording_marks_it(two_rides, read):
    """`session_context`, `session_structure` and `session_stats` show the recording's own values, so a flagged
    one says to read them as unknown (`flagged`), and an unflagged one carries no such field."""
    assert "flagged" not in _subject_reads(two_rides)[read]
    _flag_subject(two_rides, True)
    assert _subject_reads(two_rides)[read]["flagged"] == _SUBJECT_NOTE
    _flag_subject(two_rides, False)
    assert "flagged" not in _subject_reads(two_rides)[read]


def _sections(text: str) -> str:
    """The brief from its first section on: its header prints the minute it was read, which a second read
    one minute later would not match."""
    return text[text.index("\n## "):]


@pytest.fixture
def recent() -> dt.date:
    """Two days back, inside the overview's daily and every-session window: two flagged-to-be recordings on
    one day beside an honest one, and an honest day after."""
    provision_user(SUBJECT)
    with use_athlete(resolve_athlete_id(SUBJECT)), open_session() as s:
        d = athlete_today() - dt.timedelta(days=2)
        _add(s, "recentglitchride", SportType.BIKE, dt.datetime.combine(d, dt.time(7, 0)), 60, distance_km=30.0,
             avg_hr=140, avg_power=200, title="Ride")
        _add(s, "recentglitchrun", SportType.RUN, dt.datetime.combine(d, dt.time(12, 0)), 40, distance_km=8.0,
             avg_hr=150, title="Run")
        _add(s, "recenthonestrun", SportType.RUN, dt.datetime.combine(d, dt.time(18, 0)), 30, distance_km=6.0,
             avg_hr=140, title="Shakeout")
        _add(s, "nextdayrun", SportType.RUN, dt.datetime.combine(d + dt.timedelta(days=1), dt.time(7, 0)), 45,
             distance_km=9.0, avg_hr=145, title="Run")
        s.commit()
    return d


def test_overview_daily_marks_a_day_with_a_flagged_recording(recent):
    before = _overview("daily")
    assert _row(before, recent.isoformat())[2] == "B1 R2" and "[flagged as a glitch]" not in before
    for key in ("recentglitchride", "recentglitchrun"):
        _set_flag(key, True)
    flagged = _overview("daily")
    day, next_day = _row(flagged, recent.isoformat()), _row(flagged, (recent + dt.timedelta(days=1)).isoformat())
    assert day[2] == "B1 R2 [flagged as a glitch]" and next_day[2] == "R1"
    # The day's minutes and load still count the flagged recordings (D31).
    assert day[3:5] == _row(before, recent.isoformat())[3:5]
    assert (
        "a day marked [flagged as a glitch] holds a recording flagged as a glitch (recentglitchride, "
        "recentglitchrun): its time, distance and load still count in the day; activity_detail says why."
    ) in flagged
    assert "every measured cell of its row" not in flagged
    for key in ("recentglitchride", "recentglitchrun"):
        _set_flag(key, False)
    assert _sections(_overview("daily")) == _sections(before)


def test_overview_activities_mark_a_flagged_recording(recent):
    before = _overview("activities")
    assert "[flagged as a glitch]" not in before
    for key in ("recentglitchride", "recentglitchrun"):
        _set_flag(key, True)
    flagged = _overview("activities")
    titles = [line.split("\t")[4] for line in flagged.splitlines() if line.startswith(recent.isoformat() + "\t")]
    assert titles == ["Ride [flagged as a glitch]", "Run [flagged as a glitch]", "Shakeout"]
    assert (
        "a row marked [flagged as a glitch] includes a recording flagged as a glitch (recentglitchride, "
        "recentglitchrun): read its measured cells as unknown; its time, distance and load still count; "
        "activity_detail says why."
    ) in flagged
    for key in ("recentglitchride", "recentglitchrun"):
        _set_flag(key, False)
    assert _sections(_overview("activities")) == _sections(before)
