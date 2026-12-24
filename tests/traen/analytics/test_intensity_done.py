"""Intensity done (coaching precision B1, WORKLOG D224, E-S205, E-S206): the time in zone of the days past per
sport, by domain through the one table, on each activity's one basis, a summary's heart rate apart, every
anchor that zoned it named and the minutes zoned on one no longer selected counted. The line says where it is
read that heart rate lags short reps. Made-up activities only."""

from __future__ import annotations

import datetime as dt

from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.audit.anchors import target_anchor_statuses
from traen.analytics.intensity_done import (
    SportIntensity,
    ZoningAnchor,
    intensity_done,
    name_anchors,
    primary_basis,
    tally,
)
from traen.analytics.threshold_state.vocabulary import anchor_name
from traen.coach.dose import DOMAINS, INTENSITY_DONE_HEAD, intensity_done_line
from traen.db.models import ActivityResult, AnchorId, AnchorSport
from traen.enums import LoadBasis, SportType
from traen.transformers.zones import compute_zone_distribution
from traen.zone_defaults import BIKE_HR_DEFAULTS, RUN_HR_DEFAULTS

DAY = dt.date(2026, 11, 20)


def _a(sport: SportType = SportType.RUN, *, minutes: int = 60, hr: dict | None = None, power: dict | None = None,
       basis: LoadBasis | None = None, tier: str = "full") -> ActivityResult:
    return ActivityResult(sport_type=sport, duration_minutes=minutes, zone_distribution=hr,
                          power_zone_distribution=power, load_basis=basis, data_tier=tier,
                          started_at=dt.datetime.combine(DAY, dt.time(7)))


def _one(*activities: ActivityResult):
    rows = tally(activities, day_of=lambda a: DAY)
    return {row.sport: row for row in rows}


def test_the_friel_hr_defaults_are_pinned():
    """E-S119: the zones the domains are read on, as fractions of LTHR."""
    assert [z["upper"] for z in RUN_HR_DEFAULTS] == [0.85, 0.90, 0.95, 1.00, 1.03, 1.06, None]
    assert [z["upper"] for z in BIKE_HR_DEFAULTS] == [0.81, 0.90, 0.94, 1.00, 1.03, 1.06, None]


def test_run_hr_zones_fold_into_their_domains_by_the_one_table():
    run = _one(_a(hr={"Z1": 10, "Z2": 20, "Z3": 5, "Z4": 5, "Z5a": 2}, basis=LoadBasis.PACE))["run"]
    assert run.domains == {"hr": {"low": 30, "mid": 10, "high": 2}}
    assert run.unzoned == 0 and run.average_hr_only == 0


def test_power_z4_is_mid_and_z5_is_high():
    bike = _one(_a(SportType.BIKE, power={"Z2": 40, "Z4": 12, "Z5": 3, "Z6": 1}, basis=LoadBasis.POWER))["bike"]
    assert bike.domains == {"power": {"low": 40, "mid": 12, "high": 4}}


def test_a_declared_zone_set_with_moved_bounds_keeps_its_domains():
    """The sync buckets on the athlete's own bounds; the domain is the zone's by name. 0.89 of LTHR is Z2 (low)
    on the defaults and Z3 (mid) on a set whose Z3 starts at 0.88."""
    moved = [dict(z) for z in RUN_HR_DEFAULTS]
    moved[1]["upper"] = moved[2]["lower"] = 0.88
    stream = [89] * 600  # ten minutes at 0.89 of an LTHR of 100
    on_defaults = _one(_a(hr=compute_zone_distribution(stream, 100, RUN_HR_DEFAULTS)))["run"]
    on_moved = _one(_a(hr=compute_zone_distribution(stream, 100, moved)))["run"]
    assert on_defaults.domains == {"hr": {"low": 10, "mid": 0, "high": 0}}
    assert on_moved.domains == {"hr": {"low": 0, "mid": 10, "high": 0}}


def test_a_summary_s_average_hr_minutes_are_counted_apart():
    run = _one(_a(hr={"Z1": 30}), _a(minutes=45, hr={"Z3": 45}, tier="partial"))["run"]
    assert run.domains == {"hr": {"low": 30, "mid": 0, "high": 0}}
    assert run.average_hr_only == 45


def test_a_ride_s_hr_and_power_are_never_summed():
    """One basis per activity: a ride with power counts its power minutes only; one without counts its HR."""
    bike = _one(
        _a(SportType.BIKE, hr={"Z1": 20, "Z2": 40}, power={"Z2": 50, "Z3": 10}, basis=LoadBasis.POWER),
        _a(SportType.BIKE, minutes=50, hr={"Z1": 10, "Z2": 40}, basis=LoadBasis.HR),
    )["bike"]
    assert bike.domains == {"power": {"low": 50, "mid": 10, "high": 0}, "hr": {"low": 50, "mid": 0, "high": 0}}


def test_the_primary_basis_is_the_query_tools_rule():
    ride = _a(SportType.BIKE, basis=LoadBasis.HR)
    assert primary_basis(ride, has_hr=True, has_power=True) == "hr"
    assert primary_basis(ride, has_hr=False, has_power=True) == "power"
    assert primary_basis(_a(SportType.BIKE, basis=LoadBasis.DURATION), has_hr=True, has_power=True) == "power"
    assert primary_basis(_a(basis=LoadBasis.PACE), has_hr=True, has_power=False) == "hr"


def test_unzoned_minutes_are_counted_and_strength_is_not_read():
    rows = _one(
        _a(minutes=40),                                       # a run with no strap
        _a(minutes=20, hr={"Z9": 20}),                        # a zone the table does not hold
        _a(SportType.SWIM, minutes=50),
        _a(SportType.STRENGTH, minutes=30, hr={"Z2": 30}),
    )
    assert rows["run"].unzoned == 60 and rows["run"].domains == {"hr": {"low": 0, "mid": 0, "high": 0}}
    assert rows["swim"].unzoned == 50 and rows["swim"].domains == {}
    assert "strength" not in rows


def test_the_minutes_a_strap_did_not_measure_are_unzoned():
    """A run whose strap measured 28 of 60 minutes: its zones hold those, and the rest is counted, not lost."""
    run = _a(hr={"Z2": 28})
    run.strap_hr = {"measured_s": 1680, "timer_s": 3600, "avg": 140, "max": 150, "speed_ratio": 1.0}
    row = _one(run)["run"]
    assert row.domains == {"hr": {"low": 28, "mid": 0, "high": 0}} and row.unzoned == 32


def test_an_ftp_change_inside_the_window_names_both_anchors(db_session):
    """Each ride is zoned on its own day's FTP (E-S185): both are named, newest first, with value, date and band;
    the run's April LTHR, past its 182 fresh days, reads aging (the transform admits it as fresh: not printed)."""
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 240.0, "W", dt.date(2026, 10, 20))
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 246.0, "W", dt.date(2026, 11, 25))
    add_candidate(db_session, AnchorSport.RUNNING, AnchorId.LTHR_RUNNING, 175.0, "bpm", dt.date(2026, 4, 15))
    db_session.flush()
    for key, day, power in (("r1", dt.date(2026, 11, 18), {"Z2": 60}), ("r2", dt.date(2026, 11, 30), {"Z5": 5})):
        add_activity(db_session, dt.datetime.combine(day, dt.time(7), tzinfo=dt.UTC), sport=SportType.BIKE,
                     minutes=65, key=key, load_basis=LoadBasis.POWER, power_zone_distribution=power)
    add_activity(db_session, dt.datetime(2026, 12, 1, 7, tzinfo=dt.UTC), minutes=40, key="run1",
                 load_basis=LoadBasis.HR, zone_distribution={"Z2": 38, "Z3": 2})
    rows = {r.sport: r for r in intensity_done(db_session, start=dt.date(2026, 11, 12), end=dt.date(2026, 12, 9))}
    assert [(a.name, a.value, a.source_date, a.band) for a in rows["bike"].anchors] == [
        ("ftp", 246.0, dt.date(2026, 11, 25), "fresh"), ("ftp", 240.0, dt.date(2026, 10, 20), "fresh")]
    assert [(a.name, a.value, a.band, a.status) for a in rows["run"].anchors] == [
        ("lthr_run", 175.0, "aging", "fresh")]
    line = intensity_done_line(list(rows.values()), today=dt.date(2026, 12, 9))
    assert line == (
        f"{INTENSITY_DONE_HEAD}run hr low 38 · mid 2 min (zoned on lthr_run "
        "175 bpm 2026-04-15 aging); bike power low 60 · high 5 min (zoned on ftp 246 W 2026-11-25 fresh, ftp 240 W "
        "2026-10-20 fresh)")
    # Beside the anchors line (WORKLOG D230): the anchor it names today by name alone, its value, date and
    # status said there once; the FTP that zoned the earlier ride as the transform held it.
    statuses = target_anchor_statuses(db_session, evidence_date=dt.date(2026, 12, 9))
    today = {anchor_name(anchor_id): standing for anchor_id, standing in statuses.items()}
    assert intensity_done_line(list(rows.values()), today=dt.date(2026, 12, 9), anchors=today) == (
        f"{INTENSITY_DONE_HEAD}run hr low 38 · mid 2 min (zoned on lthr_run); bike power low 60 · "
        "high 5 min (zoned on ftp, ftp 240 W 2026-10-20 fresh)")


def test_no_run_ride_or_swim_says_so_after_the_domains():
    """The domains head the line either way: a week's ``planned_time_in_zone`` reads them too (WORKLOG D274)."""
    assert intensity_done_line([], today=DAY) == f"{DOMAINS}; no run, ride or swim in the 28 days to 2026-11-20"


def test_the_line_prints_summary_minutes_apart_and_a_stale_anchor_s_admission():
    run = SportIntensity(sport="run", domains={"hr": {"low": 30.2, "mid": 0.0, "high": 0.4}}, average_hr_only=45,
                         unzoned=12.6, anchors=[ZoningAnchor(name="lthr_run", value=171.0, unit="bpm",
                                                             source_date=dt.date(2025, 9, 1), band="stale",
                                                             status="stale_admitted")])
    swim = SportIntensity(sport="swim", unzoned=50)
    assert intensity_done_line([run, swim], today=DAY) == (
        f"{INTENSITY_DONE_HEAD}run hr low 30 min, 45 min by avg HR only, "
        "13 min unzoned (zoned on lthr_run 171 bpm 2025-09-01 stale stale_admitted); swim 50 min unzoned")


def test_a_sport_with_nothing_else_to_print_keeps_its_unzoned_count_under_half_a_minute():
    """The unzoned count is left out under half a minute (D235), but not where it is all the sport has: the row
    would be the sport's name alone (the code review's nit 5, 2026-12-10)."""
    assert intensity_done_line([SportIntensity(sport="swim", unzoned=0.3)], today=DAY) == (
        f"{INTENSITY_DONE_HEAD}swim 0 min unzoned")
    run = SportIntensity(sport="run", domains={"hr": {"low": 30.0}}, unzoned=0.3)
    assert intensity_done_line([run], today=DAY) == f"{INTENSITY_DONE_HEAD}run hr low 30 min"


def test_the_line_says_where_it_is_read_that_hr_lags_short_reps():
    """E-S206, the science post-review: HR lags short work (E-S63), so the line carries it, not a docstring; the
    domains before it, by zone (WORKLOG D274: ``mid`` read as Z3 alone would miss Z4's threshold minutes)."""
    assert INTENSITY_DONE_HEAD == ("low Z1-2, mid Z3-4 (swim Tempo-Threshold), high Z5+; one basis per activity; HR "
                                   "lags short reps, drifts up on long work: ")
    assert intensity_done_line([SportIntensity(sport="swim", unzoned=5)], today=DAY).startswith(INTENSITY_DONE_HEAD)


def test_the_domains_said_are_the_one_tables_by_zone_number():
    """``DOMAINS`` says what the one table holds (WORKLOG D274, E-S255): in every served zone system, ordered low to
    high, the first two zones low, the third and fourth mid, the rest high (Friel's Z5a with them, a CSS set's zones
    by their place). A swim zone has a name and no number, so the legend names swim's mid zones, and each swim zone's
    domain is the one the legend gives it: below the first it names low, from the first to the last mid, above high
    (D274's science review)."""
    import re

    from traen.intensity_domains import DOMAIN_TABLE, domain_bands, zone_class
    from traen.zone_defaults import SWIM_PACE_DEFAULTS

    assert DOMAINS == "low Z1-2, mid Z3-4 (swim Tempo-Threshold), high Z5+"
    for key in DOMAIN_TABLE:
        domains = [band.domain for band in domain_bands(key)]
        assert domains == ["low", "low", "mid", "mid", *["high"] * (len(domains) - 4)], key
        named = [band.name for band in domain_bands(key)]
        if key != ("swim", "pace"):
            assert all(name.startswith(f"Z{n}") for n, name in zip((1, 2, 3, 4, 5), named, strict=False)), named
    first, last = re.search(r"mid [^,(]*\(swim (\w+)-(\w+)\)", DOMAINS).groups()
    names = [zone["name"] for zone in SWIM_PACE_DEFAULTS]
    said = {name: "low" if n < names.index(first) else "mid" if n <= names.index(last) else "high"
            for n, name in enumerate(names)}
    assert said == {name: zone_class(("swim", "pace"), name).domain for name in names}
    assert set(said.values()) == {"low", "mid", "high"}


def test_minutes_whose_day_no_longer_holds_their_anchor_are_counted_and_said():
    """Stored zones that predate a change of the selected anchor (or a declaration not yet retransformed): the
    day's set no longer holds the field, so no anchor is named for them, and they are counted, never dropped."""
    later = dt.date(2026, 11, 22)
    days = {DAY: _a(SportType.BIKE, power={"Z2": 40, "Z4": 5}, basis=LoadBasis.POWER),
            later: _a(SportType.BIKE, minutes=30, power={"Z2": 30}, basis=LoadBasis.POWER)}
    rows = tally(days.values(), day_of=lambda a: next(day for day, act in days.items() if act is a))
    anchor = type("Anchor", (), {"value": 250.0, "source_date": dt.date(2026, 11, 21), "staleness_band": "fresh",
                                 "status": "fresh"})()
    name_anchors(rows, {DAY: {}, later: {"ftp": anchor}})
    (bike,) = rows
    assert bike.anchor_gone == 45 and [a.value for a in bike.anchors] == [250.0]
    assert intensity_done_line(rows, today=later) == (
        f"{INTENSITY_DONE_HEAD}bike power low 70 · mid 5 min (zoned on ftp 250 W 2026-11-21 fresh, "
        "45 min on an anchor no longer selected)")
    alone = SportIntensity(sport="run", domains={"hr": {"low": 20.0, "mid": 0.0, "high": 0.0}}, anchor_gone=20)
    assert intensity_done_line([alone], today=DAY) == (
        f"{INTENSITY_DONE_HEAD}run hr low 20 min (20 min zoned on an anchor no longer selected)")


def test_a_ride_before_its_ftp_was_dated_counts_on_an_anchor_no_longer_selected(db_session):
    """From the store: the only FTP is dated after the ride, so the ride's day selects none."""
    add_candidate(db_session, AnchorSport.CYCLING, AnchorId.FTP, 246.0, "W", dt.date(2026, 11, 25))
    db_session.flush()
    add_activity(db_session, dt.datetime(2026, 11, 18, 7, tzinfo=dt.UTC), sport=SportType.BIKE, minutes=65,
                 key="early", load_basis=LoadBasis.POWER, power_zone_distribution={"Z2": 60, "Z3": 5})
    add_activity(db_session, dt.datetime(2026, 11, 30, 7, tzinfo=dt.UTC), sport=SportType.BIKE, minutes=40,
                 key="late", load_basis=LoadBasis.POWER, power_zone_distribution={"Z2": 40})
    (bike,) = intensity_done(db_session, start=dt.date(2026, 11, 12), end=dt.date(2026, 12, 9))
    assert bike.anchor_gone == 65 and [(a.name, a.value) for a in bike.anchors] == [("ftp", 246.0)]
