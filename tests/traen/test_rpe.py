"""The one RPE module (session stimulus W2a; decision D4; problem P6f).

A bout table (Coggan's CR10 per power level, applied to every sport through the W4a
labels) and a session table (Friel's RPE -> TSS per hour, IF capped at 1.0 from 60 min);
`_RPE_TO_IF` and its inverse copy are gone; the manual path reads the session table with
a stated discount.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from pathlib import Path

import pytest

from traen.analytics.audit.distribution import build_distribution_section
from traen.analytics.efficiency import session_efficiency
from traen.analytics.forecast.estimator import estimate_bout_tss
from traen.db.models import ActivityResult
from traen.enums import SportType
from traen.rpe import (
    BOUT_RPE_TABLE,
    MANUAL_RPE_DISCOUNT_POINTS,
    SESSION_RPE_TABLE,
    bout_level,
    bout_rpe_fraction,
    bout_rpe_range,
    expected_session_rpe,
    manual_session_if,
    rated_bout_fraction,
    rated_bout_load,
    session_if,
)
from traen.schemas.interval_adherence import PlannedBout
from traen.schemas.manual_activity import ManualActivityLog
from traen.transformers.manual import estimate_manual_load

ROOT = Path(__file__).resolve().parents[2]


# ── the tables, as cited ─────────────────────────────────────────────────────


def test_the_bout_table_is_coggans_cr10_per_level():
    printed = {row.level: (row.rpe_low, row.rpe_high) for row in BOUT_RPE_TABLE}
    assert printed == {1: (None, 2.0), 2: (2.0, 3.0), 3: (3.0, 4.0), 4: (4.0, 5.0), 5: (6.0, 7.0), 6: (7.0, None)}
    assert [row.zone for row in BOUT_RPE_TABLE] == ["Z1", "Z2", "Z3", "Z4", "Z5", "Z6"]
    assert [row.label for row in BOUT_RPE_TABLE] == [
        "endurance", "endurance", "tempo", "threshold", "vo2max", "vo2max",
    ]


def test_every_rating_reads_one_level_and_the_gap_reads_threshold():
    assert [bout_level(r).level for r in range(1, 11)] == [1, 2, 3, 4, 4, 4, 5, 6, 6, 6]
    assert bout_level(5.5).level == 4  # Coggan's 5-6 gap: laboratory LT2 at CR10 5-6.5
    assert bout_level(6.5).level == 5  # L5 begins above 6 (D255(b))
    assert bout_level(7.5).level == 6  # "> 7"
    assert bout_level(0) is None and bout_level(11) is None and bout_level(None) is None


@pytest.mark.parametrize(("rpe", "fraction"), [(5.5, 0.975), (6.0, 0.975), (6.5, 1.125)])
def test_a_5_minute_ride_at_rpe_6_reads_threshold_not_vo2max(rpe, fraction):
    """WORKLOG D255(b) (E-S247, narrowing E-S128): a bout rated 6 reads Coggan L4, 0.975 FTP, where it
    read L5, 1.125; 6.5 (an authored 6-7) still reads L5, and 5.5 is unchanged."""
    assert rated_bout_fraction(rpe, minutes=5, work=True) == pytest.approx(fraction)


def test_a_bout_rated_6_carries_about_three_quarters_of_its_old_load():
    """0.975**2 / 1.125**2: the planned load of a short bout rated 6 falls to about 0.75."""
    assert rated_bout_load(6, 5) / rated_bout_load(6.5, 5) == pytest.approx(0.75, abs=0.01)


def test_the_expected_bout_rpe_per_label():
    assert bout_rpe_range("endurance") == (None, 3.0)
    assert bout_rpe_range("tempo") == (3.0, 4.0)
    assert bout_rpe_range("threshold") == (4.0, 5.0)
    assert bout_rpe_range("vo2max") == (6.0, None)
    assert bout_rpe_range("sprint") is None  # Coggan rates L7 only as maximal


def test_the_session_table_is_friels_with_the_60_minute_cap():
    assert dict(SESSION_RPE_TABLE) == {1: 20, 2: 30, 3: 40, 4: 50, 5: 60, 6: 70, 7: 80, 8: 100, 9: 120, 10: 140}
    assert session_if(1) == pytest.approx(0.447, abs=0.001)
    assert session_if(10) == pytest.approx(1.183, abs=0.001)  # the doc's "implied IF 0.45 to 1.18"
    assert session_if(5) == pytest.approx(0.775, abs=0.001) and session_if(8) == pytest.approx(1.0)
    assert session_if(10, minutes=59) > 1.0
    assert session_if(10, minutes=60) == 1.0


# ── P6f: the bout table in each sport's served zone system ──────────────────


@pytest.mark.parametrize(
    ("key", "by_rpe"),
    [
        # Coggan's own levels: L4 is his Z4 (90-105 % FTP), no longer IF 0.70 at RPE 5.
        (("bike", "power"), [0.45, 0.65, 0.825, 0.975, 0.975, 0.975, 1.125, 1.275, 1.275, 1.275]),
        # Friel's run pace: threshold is Z4 + Z5a, vo2max Z5b then Z5c.
        (("run", "pace"), [0.73, 0.83, 0.91, 0.985, 0.985, 0.985, 1.07, 1.15, 1.15, 1.15]),
        # CSS's six zones (D256): tempo reads Tempo's middle (0.90-0.95), threshold Threshold's
        # (0.95-1.02, at CSS); Recovery borrows Endurance's width (0.85-0.90).
        (("swim", "pace"), [0.825, 0.875, 0.925, 0.985, 0.985, 0.985, 1.05, 1.05, 1.05, 1.05]),
    ],
)
def test_the_bout_table_through_the_w4a_labels(key, by_rpe):
    assert [bout_rpe_fraction(r, key) for r in range(1, 11)] == pytest.approx(by_rpe)


def test_an_athletes_zone_set_moves_the_fraction():
    zones = {("bike", "power"): [
        {"name": "Z1", "lower": 0.0, "upper": 0.60}, {"name": "Z2", "lower": 0.60, "upper": 0.80},
        {"name": "Z3", "lower": 0.80, "upper": 0.92}, {"name": "Z4", "lower": 0.92, "upper": 1.04},
        {"name": "Z5", "lower": 1.04, "upper": 1.20}, {"name": "Z6", "lower": 1.20, "upper": None},
    ]}
    assert bout_rpe_fraction(5, ("bike", "power"), zones) == pytest.approx(0.98)


def _rpe_bout(rpe: int | None, seconds: float = 3600.0) -> PlannedBout:
    return PlannedBout(
        order=0, set_id=None, intent="work", name="rpe bout", duration_seconds=seconds, distance_meters=None,
        intensity_zone=None, intensity_percent=None, intensity_of=None, rpe_min=rpe, rpe_max=rpe,
        cadence_min=None, cadence_max=None, recovery_seconds_after=None, recovery_style=None,
    )


def test_the_forecast_reads_the_bout_table_for_a_short_bout():
    """RPE 5 for 10 min on a bike is threshold work (97.5 % FTP), where the old table read
    IF 0.70."""
    tss, reason = estimate_bout_tss(_rpe_bout(5, 600.0), {}, {}, "bike")
    assert reason == "rpe_fallback"
    assert tss == pytest.approx(600 / 3600 * 0.975**2 * 100, abs=0.01)


def test_an_rpe_off_the_scale_reads_open():
    tss, reason = estimate_bout_tss(_rpe_bout(12), {}, {}, "run")
    assert reason == "open_fallback"


def test_the_audit_distribution_reads_the_one_rule():
    from tests.traen.audit_yaml import endurance_session, week_yaml
    from tests.traen.plan_rows import parse_week_text

    def zones_for(minutes: int) -> dict[str, float]:
        structure = (
            "        - type: segment\n"
            "          intent: work\n"
            "          name: main\n"
            f"          prescription: {{mode: time, time_minutes: {minutes}}}\n"
            "          targets: {rpe: {min: 5, max: 5}}\n"
        )
        week = parse_week_text(week_yaml("2026-W28", [endurance_session(
            sport="bike", day="mon", minutes=minutes, workout_type="endurance", sid="s_rpedist001",
            structure_yaml=structure,
        )]))
        section = build_distribution_section(week=week, profile={}, zone_sets={})
        bike = next(s for s in section.sports if s.sport == "bike")
        return {z.zone: z.minutes for z in bike.zones if z.minutes}

    # 15 min: the bout table, Coggan's L4 (Z4). 40 min: Friel's session table, IF 0.775 at
    # RPE 5, Coggan's Z3 — the one rule, as the forecast reads it.
    assert zones_for(15) == {"Z4": 15.0}
    assert zones_for(40) == {"Z3": 40.0}


# ── the efficiency block's expected RPE is the session table read the other way ──


def test_expected_session_rpe_inverts_friels_table():
    for rpe in range(1, 11):
        assert expected_session_rpe(math.sqrt(SESSION_RPE_TABLE[rpe] / 100.0)) == rpe
    assert expected_session_rpe(0.30) == 1.0 and expected_session_rpe(1.30) == 10.0
    grid = [expected_session_rpe(x / 100) for x in range(40, 125)]
    assert grid == sorted(grid)


def test_the_efficiency_block_reads_it():
    """A session at IF 1.0 is expected to cost RPE 8 (Friel), where the old inverse read 10."""
    # The watch's prompt, CR10 x 10: the rating a device row carries of its own.
    activity = ActivityResult(
        sport_type=SportType.BIKE, started_at=dt.datetime(2026, 7, 20, 7, 0, tzinfo=dt.UTC),
        duration_minutes=60, generated_by="test", intensity_ratio=1.0, workout_rpe=80,
        session_intent={"work_intensity_basis": "avg_power/ftp"},  # an output IF (E-S142)
    )
    block = session_efficiency(activity)
    assert block.rpe_expected == 8.0 and block.rpe_delta == 0.0


# ── D4: the manual path's stated discount ────────────────────────────────────


def _log(rpe: int, minutes: float = 60.0, sport: SportType = SportType.RUN) -> ManualActivityLog:
    return ManualActivityLog.model_validate({
        "sport": sport.value, "date": "2026-09-20", "start_time": "07:00", "duration_minutes": minutes,
        "title": "self-report", "rpe": rpe, "source": "chat",
    })


def test_the_manual_discount_is_three_points_on_friels_table():
    assert MANUAL_RPE_DISCOUNT_POINTS == 3
    assert manual_session_if(8, 60) == session_if(5, 60)
    assert manual_session_if(5, 60) == session_if(2, 60)


def test_the_three_rows_the_owner_signs_off():
    """RPE 2, 5 and 8 for 60 min: today (rpe/10) 4, 25, 64; Friel 30, 60, 100; proposed
    about 6, 30, 60."""
    proposed = {rpe: estimate_manual_load(_log(rpe))[0] for rpe in (2, 5, 8)}
    assert proposed == {2: pytest.approx(6.1, abs=0.1), 5: 30.0, 8: 60.0}
    assert {rpe: round(session_if(rpe, 60) ** 2 * 100) for rpe in (2, 5, 8)} == {2: 30, 5: 60, 8: 100}
    assert all(estimate_manual_load(_log(rpe))[1] == "rpe" for rpe in (2, 5, 8))


def test_the_discount_keeps_easy_self_reports_near_zero_and_stays_monotonic():
    loads = [estimate_manual_load(_log(rpe))[0] for rpe in range(1, 11)]
    assert loads == sorted(loads) and len(set(loads)) == 10
    assert loads[0] < 3 and loads[1] < 7  # "an easy 60 min yoga should barely move the load curve"
    assert loads[-1] < session_if(10, 60) ** 2 * 100  # every row stays below Friel's


#: 60 min at RPE 1-10 on the manual path (science pre-review R2 item 2): Friel's table read three
#: points lower, the same on every sport. Before the ruling a swim cubed it: 0.3, 1.5, 4.2, 8.9, 16.4,
#: 25.3, 35.4, 46.5, 58.6, 71.6.
_AN_HOUR_BY_RPE = {1: 2.1, 2: 6.1, 3: 12.0, 4: 20.0, 5: 30.0, 6: 40.0, 7: 50.0, 8: 60.0, 9: 70.0, 10: 80.0}


@pytest.mark.parametrize("sport", [SportType.BIKE, SportType.RUN])
def test_an_rpe_scores_friels_value_on_every_sport_it_scores(sport):
    """E-S108: Friel's table gives TSS per hour with no sport exponent (finish list D106). A swim's
    load reads no RPE (E-S107; ``test_swim_load.py``)."""
    scored = {rpe: estimate_manual_load(_log(rpe, sport=sport)) for rpe in _AN_HOUR_BY_RPE}
    assert {rpe: load for rpe, (load, _rung) in scored.items()} == _AN_HOUR_BY_RPE
    assert {rung for _load, rung in scored.values()} == {"rpe"}


def test_the_cap_is_kept():
    assert manual_session_if(10, 120) <= 1.0


# ── one module ───────────────────────────────────────────────────────────────


def test_no_second_rpe_table_remains():
    """`_RPE_TO_IF`, its inverse copy `_RPE_IF_POINTS` and the manual path's `rpe / 10`
    are gone: every RPE read goes through `traen.rpe`."""
    offenders = []
    for path in sorted((ROOT / "traen").rglob("*.py")):
        if path.name == "rpe.py":
            continue  # the module names what it replaced
        text = path.read_text(encoding="utf-8")
        for pattern in (r"_RPE_TO_IF\b", r"_RPE_IF_POINTS\b", r"\brpe\s*/\s*10\.0\b"):
            if re.search(pattern, text):
                offenders.append(f"{path.relative_to(ROOT)}: {pattern}")
    assert offenders == []
