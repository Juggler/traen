"""No load cliff at the RPE cut (session stimulus W2a continuation 2).

The phase-4 census found the first continuation's cut a cliff: an RPE-rated work bout of
19:59 read the bout table and one of 20:00 the session table, so at RPE 5 on a bike a
19:59 bout cost 31.7 and a 20:00 bout 20.0. Load FELL as the bout grew, at every RPE of 3
or more, and the reading jumped at the same second. The design session's construction:

    load(d) = max(session-table load(d), bout-table load(min(d, 20 min)))

with the intensity shown being the one that load implies. It is continuous at 20 min,
flat until the session table catches up, then the session table. Friel's 60-min cap is a
second cut of the same shape (a 59:59 bout at RPE 10 read 1.18, a 60:00 one 1.0), so it is
held the same way: flat until the capped table catches up.
"""

from __future__ import annotations

import pytest

from traen.analytics.audit.constants import DEFAULT_REFERENCE_FOR_SPORT
from traen.analytics.forecast.estimator import bout_if, estimate_bout_tss, rpe_reading
from traen.rpe import (
    SESSION_IF_CAP_MINUTES,
    SESSION_RATING_MINUTES,
    all_day_fraction,
    bout_rpe_fraction,
    rated_bout_fraction,
    session_if,
)
from traen.schemas.interval_adherence import PlannedBout

#: Every sport a bout's RPE is read for, and no sport (Coggan's own levels).
SPORTS = ("bike", "run", "swim", None)
#: Every minute from 1 to 180, and either side of both cuts to the second.
MINUTES = sorted({float(m) for m in range(1, 181)} | {
    SESSION_RATING_MINUTES - 1 / 60, SESSION_RATING_MINUTES, SESSION_RATING_MINUTES + 1 / 60,
    SESSION_IF_CAP_MINUTES - 1 / 60, SESSION_IF_CAP_MINUTES, SESSION_IF_CAP_MINUTES + 1 / 60,
})
PROFILE = {"ftp": 250.0, "threshold_speed": 4.0, "css": 1.25}


def _bout(rpe: int, minutes: float) -> PlannedBout:
    return PlannedBout(
        order=0, set_id=None, intent="work", name="rpe bout", duration_seconds=minutes * 60.0, distance_meters=None,
        intensity_zone=None, intensity_percent=None, intensity_of=None, rpe_min=rpe, rpe_max=rpe,
        cadence_min=None, cadence_max=None, recovery_seconds_after=None, recovery_style=None,
    )


@pytest.mark.parametrize("sport", SPORTS)
@pytest.mark.parametrize("rpe", range(1, 11))
def test_a_bouts_load_never_falls_as_it_lengthens(sport, rpe):
    """The property: for every RPE 1-10, every sport and every duration 1-180 min, a
    bout's forecast load never decreases as its duration grows."""
    loads = [estimate_bout_tss(_bout(rpe, m), PROFILE, {}, sport)[0] for m in MINUTES]
    falls = [(MINUTES[i], MINUTES[i + 1]) for i in range(len(loads) - 1) if loads[i + 1] < loads[i] - 1e-9]
    assert not falls, f"load falls between {falls[:3]} min"


@pytest.mark.parametrize("sport", SPORTS)
@pytest.mark.parametrize("rpe", range(1, 11))
@pytest.mark.parametrize("cut", [SESSION_RATING_MINUTES, SESSION_IF_CAP_MINUTES])
def test_the_reading_has_no_jump_at_a_cut(sport, rpe, cut):
    """One second either side of a cut reads (almost) the same intensity: the reading
    is continuous, so a second moves it by a few thousandths at most."""
    before = bout_if(_bout(rpe, cut - 1 / 60), PROFILE, {}, sport)[0]
    at = bout_if(_bout(rpe, cut), PROFILE, {}, sport)[0]
    assert at == pytest.approx(before, abs=2e-3)


def test_the_construction_is_the_design_sessions():
    """``load(d) = max(session(d), bout(min(d, 20)))`` and the reading is the IF that load
    implies: at RPE 5 on a bike the bout table (0.975) holds the load flat from 20 min
    until Friel's 0.775 catches up at about 32 min, then the session table."""
    bout, friel = bout_rpe_fraction(5), session_if(5)
    for minutes in (5.0, 19.99, 20.0, 25.0, 31.0, 32.0, 45.0, 90.0):
        load = max(minutes * friel**2, min(minutes, SESSION_RATING_MINUTES) * bout**2)
        reading = rated_bout_fraction(5, minutes=minutes, work=True)
        assert reading == pytest.approx((load / minutes) ** 0.5, abs=1e-4)
    catch_up = SESSION_RATING_MINUTES * (bout / friel) ** 2
    assert catch_up == pytest.approx(31.7, abs=0.05)
    assert rated_bout_fraction(5, minutes=20.0, work=True) == pytest.approx(bout, abs=1e-4)
    assert rated_bout_fraction(5, minutes=45.0, work=True) == pytest.approx(friel, abs=1e-4)


def test_a_swims_reading_holds_its_load_then_the_all_day_floor_takes_over():
    """How an RPE reads as a fraction of CSS; the swim's own load is the flat rate and reads none of this.
    A swim's zone-table reading is a speed ratio, so up to 20 min the reading is the bout table cubed
    (E-S01): RPE 4 reads 0.985 of CSS (the middle of Threshold, 0.95-1.02). Friel's table gives
    TSS on every sport (his IF squared), which on a swim sits below the Endurance zone, so from about 26 min
    the all-day floor (Coggan's L2 in the swim zones, 0.875 of CSS, E-S130) holds the reading: a long RPE 4
    swim reads Endurance, never Threshold and never Recovery."""
    def reading(minutes: float) -> float:
        return rpe_reading(_bout(4, minutes), "swim", PROFILE, {})

    key = ("swim", "pace")
    assert reading(20.0) == pytest.approx(bout_rpe_fraction(4, key), abs=1e-6)
    assert all_day_fraction(key) == pytest.approx(0.875, abs=1e-6)
    for minutes in (30.0, 40.0, 90.0, 180.0):
        assert reading(minutes) == pytest.approx(all_day_fraction(key), abs=1e-6)
    assert 0.85 <= reading(90.0) < 0.95


def test_friels_cap_is_held_the_same_way():
    """RPE 10 at 60 min keeps 59:59's load (1.18 x 1.18 per hour), and the capped IF 1.0
    takes over once it catches up (about 84 min); from there the cap holds."""
    uncapped = session_if(10)
    assert rated_bout_fraction(10, minutes=60.0, work=True) == pytest.approx(uncapped, abs=1e-4)
    assert rated_bout_fraction(10, minutes=120.0, work=True) == pytest.approx(1.0)
    assert SESSION_IF_CAP_MINUTES * uncapped**2 == pytest.approx(84.0, abs=0.01)


def test_the_rule_stays_one_rule():
    """The forecast, the audit's distribution (``rpe_reading``) and the bout reading read
    the same number, and a non-work bout or one of unknown length keeps the bout table."""
    b = _bout(6, 27.0)
    assert bout_if(b, PROFILE, {}, "run")[0] == rpe_reading(b, "run", PROFILE, {})
    key = DEFAULT_REFERENCE_FOR_SPORT["run"]
    assert rpe_reading(b, "run", PROFILE, {}) == rated_bout_fraction(6, minutes=27.0, work=True, key=key)
    assert rated_bout_fraction(6, minutes=27.0, work=False, key=key) == bout_rpe_fraction(6, key)
    assert rated_bout_fraction(6, minutes=None, work=True, key=key) == bout_rpe_fraction(6, key)


@pytest.mark.parametrize(("seconds", "tss"), [
    (1199.0, 31.7),  # 19:59, the bout table (Coggan's L4, 0.975)
    (1200.0, 31.7),  # 20:00, still the bout table's load: no cliff (it read 20.0)
    (1800.0, 31.7),  # 30:00, flat until Friel catches up (it read 30.0)
    (3600.0, 60.0),  # 60:00, Friel's 60 per hour
])
def test_the_case_table_at_rpe_5_on_a_bike(seconds, tss):
    minutes = seconds / 60.0
    assert estimate_bout_tss(_bout(5, minutes), PROFILE, {}, "bike")[0] == pytest.approx(tss, abs=0.05)
