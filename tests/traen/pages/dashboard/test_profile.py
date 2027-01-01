"""The Profile payload (``traen.pages.dashboard.profile``): the body as measured or as the athlete stated
it, who they are, their episodes from the plan store and the zone tables. The goals are ``test_goals``'s.
Since plan-store package 5 no season row is read (C2, flipped here). Made-up values only."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from tests.traen.analytics.threshold_state.evidence_fixtures import protocol_activity
from tests.traen.plan_items.measure_rows import seed_weights
from tests.traen.plan_items.seed import seed_item
from traen.db.models import WellnessMetric
from traen.db.session import get_engine, open_session, session_scope
from traen.pages.dashboard import profile as pf
from traen.pages.dashboard.wellness import BodyFigure, build_wellness_views
from traen.plan.items_read import DeclaredValue
from traen.zone_defaults import ZONE_RANKS


def _payload(session, as_of: date):
    """The Profile as the snapshot builds it: over the body cards' own read."""
    figures = build_wellness_views(session, as_of=as_of, illnesses=None).figures
    return pf.build_profile_payload(session, as_of=as_of, figures=figures)


def _fact(said_on: str, name: str | None = None, value=None, **extra) -> dict:
    content = {"kind": "fact", "status": "standing", "said_on": said_on, "said_by": "athlete",
               "quote": "made-up words", **extra}
    if name is not None:
        content["declares"] = {"name": name, "value": value}
    return content


def _episode(rests_on: str, site: str, status: str, onset: str) -> dict:
    return {"kind": "episode", "status": status, "episode_type": "injury", "site": site, "onset": onset,
            "next_check_on": "not stated", "rests_on": rests_on, "current_state": "made-up state",
            **({"closed_on": "not stated"} if status == "resolved" else {})}


def _declared_profile() -> None:
    """The athlete's declared values and two episodes, as the plan store holds them."""
    with session_scope(get_engine()) as s:
        for item_id, content in (
            ("i_descriptor01", _fact("2026-02-01", "descriptor", "Triathlete · 70.3 focus")),
            ("i_bornon000001", _fact("2026-02-01", "born_on", "1988-08-15")),
            ("i_height000001", _fact("not stated", "height_cm", 180)),
            ("i_weight000001", _fact("2026-06-01", "weight_kg", 72)),
            ("i_resthr000001", _fact("2026-06-01", "resting_hr", 48)),
            ("i_hrv000000001", _fact("2026-06-01", "hrv_ms", 60)),
            ("i_kneefact0001", _fact("2026-02-01")),
            ("i_anklefact001", _fact("2026-02-01")),
        ):
            seed_item(s, item_id, content)
        seed_item(s, "i_ankle0000001", _episode("i_anklefact001", "Right ankle / lateral ligament", "resolved",
                                                "2024-03"))
        seed_item(s, "i_knee00000001", _episode("i_kneefact0001", "Left knee / patellar tendon", "monitoring",
                                                "Sep 2025"))


def _empty_db(tmp_path):
    engine = get_engine()
    return engine


def test_formatting_helpers():
    # 1988-08-15 as of 2026-07-01 → hasn't had 2026 birthday yet → 37
    assert pf._age(date(1988, 8, 15), date(2026, 7, 1)) == 37
    # after the birthday → 38
    assert pf._age(date(1988, 8, 15), date(2026, 11, 1)) == 38
    # 3.92 m/s ≈ 4:15 /km ; 0.8230 m/s (81 s/100m via css) ≈ 1:21 /100 m
    assert pf._fmt_pace_per_km(3.92) == "4:15 /km"
    assert pf._fmt_pace_per_100m(100.0 / 81.0) == "1:21 /100 m"


def _rows(payload) -> list[tuple]:
    return [(r.label, r.value, r.unit, r.on, r.stated) for r in payload.body]


def test_profile_payload_without_threshold_data(tmp_path):
    _declared_profile()
    engine = _empty_db(tmp_path)
    with session_scope(engine) as session:
        payload = _payload(session, date(2026, 7, 1))

    # Nothing measured: the body is what the athlete stated, each on the day they said it.
    said = date(2026, 6, 1)
    assert _rows(payload) == [
        ("Weight", "72", "kg", said, True), ("Resting HR", "48", "bpm", said, True), ("HRV", "60", "ms", said, True)]
    assert all(row.usual is None for row in payload.body)
    assert payload.you == "37 years, 180 cm"
    assert (payload.today, payload.goals, payload.goals_unreadable) == (date(2026, 7, 1), [], 0)

    # No anchors in the DB: the zone grid still ships every surface, each carrying what would fill it.
    assert [(z.sport, z.metric) for z in payload.zones] == [
        ("swim", "pace"), ("swim", "heart_rate"),
        ("bike", "power"), ("bike", "heart_rate"),
        ("run", "pace"), ("run", "heart_rate"),
    ]
    assert all(z.unavailable and not z.zones for z in payload.zones)
    assert all((z.on, z.per_kg, z.max_hr) == (None, None, None) for z in payload.zones)
    assert "ftp_20min" in next(z for z in payload.zones if z.metric == "power").unavailable

    # The episodes: active/monitoring ahead of resolved; the onset as written.
    assert [(i.location, i.status, i.onset, i.kind, i.note) for i in payload.injuries] == [
        ("Left knee / patellar tendon", "monitoring", "Sep 2025", "injury", "made-up state"),
        ("Right ankle / lateral ligament", "resolved", "2024-03", "injury", "made-up state"),
    ]


# ── the body: measured or stated ─────────────────────────────────────────────

DAY = date(2026, 6, 28)
WEIGHT = WellnessMetric.WEIGHT


def _said(name: str, value, said_on: date | None) -> dict[str, DeclaredValue]:
    return {name: DeclaredValue(name=name, value=value, said_on=said_on, fact_id="i_madeupfact01")}


@pytest.mark.parametrize(("measured_on", "said_on", "shown"), [
    (DAY, DAY - timedelta(days=150), ("71.3", DAY, False)),
    (DAY, DAY, ("71.3", DAY, False)),                                        # a tie is the measurement's
    (DAY, DAY + timedelta(days=1), ("74", DAY + timedelta(days=1), True)),   # said since the last weigh-in
    (DAY - timedelta(days=700), None, ("71.3", DAY - timedelta(days=700), False)),  # a statement with no day
    (None, DAY, ("74", DAY, True)),
    (None, None, ("74", None, True)),
], ids=["measured-since", "the-same-day", "said-since", "said-undated", "never-measured", "never-measured-undated"])
def test_the_later_of_a_measured_and_a_stated_value_is_shown(measured_on, said_on, shown):
    """The Profile showed the weight the athlete once stated long after the scale had newer
    ones. One rule for every measure: the later day wins, so neither an old statement nor an old
    weigh-in outlives the other."""
    figures = {WEIGHT: BodyFigure(value=71.26, on=measured_on, measured_on=measured_on)} if measured_on else {}
    (row,) = pf.body_rows(figures, _said("weight_kg", 74, said_on))
    assert (row.label, row.unit) == ("Weight", "kg") and (row.value, row.on, row.stated) == shown


def test_a_statement_from_before_the_newest_night_never_stands_over_it():
    """After a gap the 7-night figure is an earlier night's (too few to the newest), and an HRV stated in the
    gap is later than that figure, yet older than what was measured since."""
    figure = BodyFigure(value=72.4, on=DAY - timedelta(days=5), measured_on=DAY, seven_day=True)
    for back, stated in ((3, False), (-1, True)):
        (row,) = pf.body_rows({WellnessMetric.OVERNIGHT_HRV: figure},
                              _said("hrv_ms", 90, DAY - timedelta(days=back)))
        assert row.stated is stated


def test_a_7_night_figure_carries_the_usual_it_is_read_against_and_a_lone_night_says_no_7_nights():
    rows = pf.body_rows({
        WellnessMetric.OVERNIGHT_HRV: BodyFigure(value=72.4, on=DAY, measured_on=DAY, seven_day=True, usual=66.6),
        WellnessMetric.RESTING_HR: BodyFigure(value=44.0, on=DAY, measured_on=DAY),
        # Sleep has a figure too: Stats', not the Profile's.
        WellnessMetric.SLEEP_DURATION: BodyFigure(value=7.4, on=DAY, measured_on=DAY, seven_day=True),
    }, {})
    assert [(r.label, r.value, r.unit, r.usual, r.stated) for r in rows] == [
        ("Resting HR", "44", "bpm", None, False), ("HRV, 7 nights", "72", "ms", "67 ms", False)]


def test_the_profile_and_stats_show_one_figure():
    """One home per quantity: the row is the number the Stats card leads with, on the same day."""
    from traen.pages.dashboard import build_dashboard_snapshot

    today = date(2026, 6, 30)
    with open_session() as session:
        seed_weights(session, {date(2026, 6, 20): 71.24, DAY: 70.96})
        seed_item(session, "i_weight000001", _fact("2026-06-01", "weight_kg", 74))
    with open_session() as session:
        snap = build_dashboard_snapshot(session, as_of=today, generated_at=datetime(2026, 6, 30, 9, tzinfo=UTC))
    (row,) = snap.profile.body
    (card,) = snap.views["well.weight"].options
    assert (row.value, row.unit) == (card.value, card.unit) == ("71.0", "kg")
    assert row.on == DAY and card.caption == "Latest reading, Sun 28 Jun"


def test_two_episodes_at_one_site_are_two_rows_by_their_ids(tmp_path):
    """J1-2: the Profile keys its injury rows by the episode's id. Keyed by the free-text site, the
    same calf strained twice gave the list a duplicate key, and Profile did not render."""
    engine = _empty_db(tmp_path)
    with session_scope(engine) as s:
        seed_item(s, "i_calffact0001", _fact("2026-02-01"))
        seed_item(s, "i_calf00000001", _episode("i_calffact0001", "Left calf", "resolved", "2024-03"))
        seed_item(s, "i_calf00000002", _episode("i_calffact0001", "Left calf", "resolved", "2025-05"))
    with session_scope(engine) as session:
        payload = _payload(session, date(2026, 7, 1))
    assert [(i.id, i.location) for i in payload.injuries] == [
        ("i_calf00000001", "Left calf"), ("i_calf00000002", "Left calf"),
    ]


def test_a_test_done_today_sets_its_zones_today(tmp_path):
    """F34: the zone tables read thresholds at the instant that ends the athlete's day, as the
    tools do (``zones_view.normalise_as_of``), not at 00:00 UTC of it: an FTP test ridden this
    morning is on Zones today, not tomorrow."""
    from traen.enums import SportType
    from traen.timezone import use_athlete_zone

    engine = _empty_db(tmp_path)
    with use_athlete_zone("Europe/Copenhagen"), session_scope(engine) as session:
        # Wednesday 2026-04-01 (2026-W14's wed), 10:00 in Copenhagen (UTC+2), stored naive UTC.
        protocol_activity(
            session, sport=SportType.BIKE, protocol_id="ftp_20min", main_duration_seconds=1200,
            channel="power", main_value=300, started_at=datetime(2026, 4, 1, 8, 0),
        )
        session.flush()
        payload = _payload(session, date(2026, 4, 1))
    bike = _scale(payload.zones, "bike", "power")
    assert (bike.anchor_label, bike.on) == ("FTP 285 W", date(2026, 4, 1))


def test_the_sex_is_the_athletes_own_record(tmp_path):
    """The MCP pivot's D2: the Profile shows the value the HR load is weighted by —
    ``athletes.sex`` — and no word of it while none is recorded; sex is never a declared value."""
    from traen.db.context import DEFAULT_ATHLETE_ID
    from traen.db.identity import Athlete

    _declared_profile()
    engine = _empty_db(tmp_path)
    with session_scope(engine) as session:
        assert _payload(session, date(2026, 7, 1)).you == "37 years, 180 cm"
    with session_scope(engine) as session:
        session.get(Athlete, DEFAULT_ATHLETE_ID).sex = "Female"
    with session_scope(engine) as session:
        assert _payload(session, date(2026, 7, 1)).you == "Female, 37 years, 180 cm"


def test_build_profile_payload_with_nothing_declared_is_the_athletes_own(tmp_path):
    """Without a goal, a reading, a declared value or an episode the Profile is still there, each part
    empty, and its zones the pipeline's."""
    engine = _empty_db(tmp_path)
    with session_scope(engine) as session:
        payload = _payload(session, date(2026, 7, 1))
    assert (payload.goals, payload.body, payload.you, payload.injuries) == ([], [], None, [])
    assert len(payload.zones) == 6


#: C2's old season profile, as ``seed_macro`` stores it: a sex and name that differ from the
#: athlete's own records, and a max HR no threshold candidate holds.
_C2_PROFILE = (
    "athlete_profile:\n"
    "  name: Test Athlete\n"
    "  descriptor: Triathlete, made-up seed\n"
    "  sex: Male\n"
    "  dob: 1990-05-20\n"
    "  height_cm: 171\n"
    "  weight_kg: 75\n"
    "  resting_hr: 50\n"
    "  max_hr_run: 190\n"
    "  max_hr_bike: 182\n"
    "  hrv_ms: 52\n"
    "  injuries:\n"
    "    - {location: Right ankle, status: resolved, onset: '2024-03'}\n"
    "    - {location: Left knee, status: active, onset: '2026-02'}\n"
    "    - {location: Lower back, status: monitoring, onset: Nov 2025}\n"
)


def _ftp_test_on_april_first(session) -> None:
    """A measured FTP test (a 20-minute effort at 300 W, so 285 W) the morning of 2026-04-01."""
    from traen.enums import SportType

    protocol_activity(
        session, sport=SportType.BIKE, protocol_id="ftp_20min", main_duration_seconds=1200,
        channel="power", main_value=300, started_at=datetime(2026, 4, 1, 8, 0),
    )


def test_the_profile_is_the_plan_stores_facts_and_never_the_season_row():
    """C2 (D166, D167): with nothing measured the Profile is the plan store's facts, every body row with
    the day it was said; the sex is the athlete's own record; the injuries are the episodes, ordered
    active, monitoring, resolved; the maximum heart rate is the threshold pipeline's (none here), not a
    fact's nor the old row's; and the W/kg is the measured FTP over the declared weight, both dated. The
    old season row is on record beside them, and a later change to it changes nothing: it is not read."""
    import time_machine
    from sqlalchemy import select

    from tests.traen.plan_seed import seed_macro
    from traen.db.coach_models import PlanMacro
    from traen.db.context import DEFAULT_ATHLETE_ID
    from traen.db.identity import Athlete
    from traen.timezone import use_athlete_zone

    as_of = date(2026, 4, 1)
    seed_macro(_C2_PROFILE, ts="2026-03-01T09:00:00+00:00")
    with session_scope(get_engine()) as s:
        for item_id, content in (
            ("i_descriptor01", _fact("2026-03-01", "descriptor", "Triathlete, made-up seed")),
            ("i_bornon000001", _fact("2026-03-01", "born_on", "1990-05-20")),
            ("i_height000001", _fact("2026-03-01", "height_cm", 171)),
            ("i_weight000001", _fact("2026-03-01", "weight_kg", 75)),
            ("i_resthr000001", _fact("2026-03-01", "resting_hr", 50)),
            ("i_hrv000000001", _fact("2026-03-01", "hrv_ms", 52)),
            ("i_maxhrfact001", _fact("2026-03-01", quote="Max HR running: 190 bpm")),
            ("i_anklefact001", _fact("2026-03-01")),
            ("i_kneefact0001", _fact("2026-03-01")),
            ("i_backfact0001", _fact("2026-03-01")),
        ):
            seed_item(s, item_id, content)
        seed_item(s, "i_ankle0000001", _episode("i_anklefact001", "Right ankle", "resolved", "2024-03"))
        seed_item(s, "i_knee00000001", _episode("i_kneefact0001", "Left knee", "active", "2026-02"))
        seed_item(s, "i_back00000001", _episode("i_backfact0001", "Lower back", "monitoring", "Nov 2025"))
    with use_athlete_zone("Europe/Copenhagen"), time_machine.travel(datetime(2026, 4, 1, 12, 0, tzinfo=UTC),
                                                                     tick=False):
        with open_session() as session:
            _ftp_test_on_april_first(session)
            session.get(Athlete, DEFAULT_ATHLETE_ID).sex = "Female"
            row = session.execute(select(PlanMacro)).scalar_one()  # the old row moves on: unread
            row.athlete_profile = {**row.athlete_profile, "weight_kg": 99, "descriptor": "changed"}
        with open_session() as session:
            payload = _payload(session, as_of)

    said = date(2026, 3, 1)
    assert _rows(payload) == [
        ("Weight", "75", "kg", said, True), ("Resting HR", "50", "bpm", said, True), ("HRV", "52", "ms", said, True)]
    assert payload.you == "Female, 35 years, 171 cm"
    # The descriptor is Memory's: no field of the Profile holds it.
    assert "made-up seed" not in payload.model_dump_json()
    # The ratio over the declared weight says so, with the day it was said (E-S126); the table's day is the FTP's.
    bike = _scale(payload.zones, "bike", "power")
    assert (bike.anchor_label, bike.on) == ("FTP 285 W", as_of) and bike.zones
    assert bike.per_kg.model_dump() == {"text": "3.80 W/kg", "stated": True, "stated_on": said}
    assert all(z.max_hr is None for z in payload.zones)
    assert [(i.location, i.status, i.onset) for i in payload.injuries] == [
        ("Left knee", "active", "2026-02"), ("Lower back", "monitoring", "Nov 2025"),
        ("Right ankle", "resolved", "2024-03"),
    ]


def test_the_ftp_ratio_is_over_the_measured_week_to_the_test_when_there_is_one(tmp_path):
    """Science pre-review: with a measured weight in the 7 days to the FTP's source day, the ratio is
    over that week's mean, dated to its end, whatever the declared weight says (E-S89)."""
    import datetime as dt

    import time_machine

    from traen.timezone import use_athlete_zone

    engine = _empty_db(tmp_path)
    with use_athlete_zone("Europe/Copenhagen"), time_machine.travel(datetime(2026, 4, 1, 12, 0, tzinfo=UTC),
                                                                     tick=False):
        with session_scope(engine) as session:
            _ftp_test_on_april_first(session)
            seed_item(session, "i_weight000001", _fact("2026-01-10", "weight_kg", 80))
            seed_weights(session, {dt.date(2026, 3, 29): 70.0, dt.date(2026, 3, 30): 70.0})
        with session_scope(engine) as session:
            payload = _payload(session, date(2026, 4, 1))
    bike = _scale(payload.zones, "bike", "power")
    # Two decimals, as a goal prints the same measure (F-11; it read "4.1" here). The week ends on
    # the FTP's own day, the table's: one date, said once (it read "2 readings to 2026-04-01 · FTP 2026-04-01").
    assert (bike.per_kg.model_dump(), bike.on) == (
        {"text": "4.07 W/kg", "stated": False, "stated_on": None}, date(2026, 4, 1))
    assert [z.per_kg for z in payload.zones if z is not bike] == [None] * 5
    assert _rows(payload) == [("Weight", "70.0", "kg", date(2026, 3, 30), False)]


def test_max_hr_is_the_selected_anchor_and_a_carried_max_hr_fact_alone_gives_none(tmp_path):
    """Science pre-review, Must 2: the maximum heart rate on a sport's heart-rate table is the pipeline's
    selected one, there with no LTHR to draw zones from too; a plain fact that says one fills nothing."""
    from traen.analytics.threshold_state.declare import record_declared_candidate
    from traen.analytics.threshold_state.models import AnchorId, AnchorSport

    engine = _empty_db(tmp_path)
    with session_scope(engine) as session:
        seed_item(session, "i_maxhrfact001", _fact("2026-02-01", quote="Max HR running: 189 bpm"))
    with session_scope(engine) as session:
        assert [z.max_hr for z in _payload(session, date(2026, 7, 1)).zones] == [None] * 6
    with session_scope(engine) as session:
        record_declared_candidate(session, AnchorSport.RUNNING, AnchorId.HR_MAX_RUNNING, 189.0, date(2026, 6, 1),
                                  protocol_id=None, via="test_fixture")
    with session_scope(engine) as session:
        payload = _payload(session, date(2026, 7, 1))
    assert {(z.sport, z.metric): z.max_hr for z in payload.zones if z.max_hr} == {("run", "heart_rate"): "189 bpm"}
    run = _scale(payload.zones, "run", "heart_rate")
    assert run.unavailable and not run.zones


def _anchors(**kw):
    """Synthetic authoritative anchors keyed the way _load_anchors returns them.

    Each value is (value, stale) — and prescribing defaults True — or the 4-tuple
    (value, stale, prescribing, limiting) when a test cares about trust.
    """
    from traen.analytics.threshold_state.models import AnchorId, AnchorSport

    ids = {
        "ftp": (AnchorSport.CYCLING, AnchorId.FTP),
        "lthr_bike": (AnchorSport.CYCLING, AnchorId.LTHR_CYCLING),
        "threshold_pace": (AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE),
        "lthr_run": (AnchorSport.RUNNING, AnchorId.LTHR_RUNNING),
        "css": (AnchorSport.SWIMMING, AnchorId.CSS),
    }
    out = {}
    for k, spec in kw.items():
        value, stale, *rest = spec
        prescribing = rest[0] if rest else True
        limiting = tuple(rest[1]) if len(rest) > 1 else ()
        out[ids[k]] = pf._Anchor(value=value, stale=stale, prescribing=prescribing, limiting=limiting)
    return out


def test_what_the_athlete_types_about_themselves_moves_no_zone_and_no_mean():
    """E-S348: a typed weight is one dated reading, shown while nothing newer was measured, and age and height are
    read by no formula. Only a W/kg whose week has no weigh-in takes it, and says so (the test above)."""
    import time_machine

    from traen.analytics.weight_measures import print_body_weight
    from traen.schemas.plan_items import BodyWeightMeasure
    from traen.timezone import use_athlete_zone

    today = date(2026, 4, 1)

    def read():
        with open_session() as session:
            payload = _payload(session, today)
            mean = print_body_weight(session, BodyWeightMeasure(measure="body_weight"), on=today)
        return payload, (payload.zones, mean)

    with use_athlete_zone("Europe/Copenhagen"), time_machine.travel(datetime(2026, 4, 1, 12, 0, tzinfo=UTC),
                                                                     tick=False):
        with open_session() as session:
            _ftp_test_on_april_first(session)
            seed_weights(session, {date(2026, 3, 29): 70.0, date(2026, 3, 30): 70.0})
        before, measured = read()
        with open_session() as session:
            for name, value in (("weight_kg", 80), ("height_cm", 171), ("born_on", "1990-05-20")):
                seed_item(session, f"i_{name.replace('_', ''):0<12}"[:14], _fact("2026-04-01", name, value))
        after, measured_since = read()
    assert (_rows(before)[0][1:], _rows(after)[0][1:]) == (
        ("70.0", "kg", date(2026, 3, 30), False), ("80", "kg", today, True))
    assert (before.you, after.you) == (None, "35 years, 171 cm")
    assert measured_since == measured and _scale(after.zones, "bike", "power").per_kg.text == "4.07 W/kg"


def _scale(scales, sport, metric):
    return next(z for z in scales if z.sport == sport and z.metric == metric)


def _labels(scale):
    return [f.label for f in scale.flags]


def test_bike_power_zones_from_ftp():
    scales = pf._zone_scales(_anchors(ftp=(315.0, True)))
    bike = _scale(scales, "bike", "power")
    assert bike.anchor_label == "FTP 315 W"
    assert _labels(bike) == ["Stale"]  # genuinely old → the retest caveat
    z1 = next(z for z in bike.zones if z.name == "Z1")
    assert (z1.pct_range, z1.abs_range, z1.tone) == ("<55% FTP", "<173 W", 1)
    z2 = next(z for z in bike.zones if z.name == "Z2")
    assert z2.label == "Endurance"
    assert z2.pct_range == "55–75% FTP"
    assert z2.abs_range == "173–236 W"
    z6 = next(z for z in bike.zones if z.name == "Z6")
    assert (z6.pct_range, z6.abs_range, z6.tone) == ("≥120% FTP", "≥378 W", 6)


def test_hr_zones_from_lthr():
    scales = pf._zone_scales(_anchors(lthr_run=(172.0, False), lthr_bike=(168.0, False)))
    run = _scale(scales, "run", "heart_rate")
    assert run.anchor_label == "LTHR 172 bpm"
    assert run.flags == []
    # Friel 7-band: Z5a and Z5b are the same intensity domain, so the same tone.
    assert [z.name for z in run.zones] == ["Z1", "Z2", "Z3", "Z4", "Z5a", "Z5b", "Z5c"]
    assert [z.tone for z in run.zones] == [1, 2, 3, 4, 5, 5, 6]
    z2 = next(z for z in run.zones if z.name == "Z2")           # 85–90% of 172
    assert (z2.pct_range, z2.abs_range) == ("85–90% LTHR", "146–155 bpm")
    # The two sports read off different LTHRs and different Friel bands.
    bike = _scale(scales, "bike", "heart_rate")
    assert bike.anchor_label == "LTHR 168 bpm"
    assert next(z for z in bike.zones if z.name == "Z2").pct_range == "81–90% LTHR"


def test_pace_zones_read_fastest_first():
    # 4:00 /km threshold, 1:26 /100 m CSS.
    scales = pf._zone_scales(_anchors(threshold_pace=(1000 / 240.0, False), css=(100 / 86.0, False)))

    run = _scale(scales, "run", "pace")
    assert run.anchor_label == "Threshold 4:00 /km"
    # Boundaries are fractions of SPEED: the open bottom band is "or slower",
    # the open top band "or faster", and a band's paces read fastest first.
    assert next(z for z in run.zones if z.name == "Z1").abs_range == "≥5:08 /km"
    assert next(z for z in run.zones if z.name == "Z2").abs_range == "4:33–5:08 /km"
    assert next(z for z in run.zones if z.name == "Z5c").abs_range == "≤3:36 /km"
    assert "threshold speed, not pace" in run.note

    swim = _scale(scales, "swim", "pace")
    assert swim.anchor_label == "CSS 1:26 /100 m"
    # The CSS band names are the prescription vocabulary, not Z-numbers.
    assert [z.name for z in swim.zones] == ["Recovery", "Endurance", "Tempo", "Threshold", "VO2max", "Sprint"]
    # Six zones since D256: Tempo 90-95 % of CSS speed below CSS, Threshold 95-102 % at it.
    tempo, threshold = (next(z for z in swim.zones if z.name == name) for name in ("Tempo", "Threshold"))
    assert (tempo.abs_range, tempo.label, tempo.tone) == ("1:31–1:36 /100 m", "Just below CSS", 3)
    assert (threshold.abs_range, threshold.label, threshold.tone) == ("1:24–1:31 /100 m", "At CSS", 4)


def _ends(written: str) -> tuple[float, float]:
    """A closed range's two numbers, an m:ss read as seconds:
    "4:33–5:08 /km" → (273, 308), "78–88% speed" → (78, 88)."""

    def number(part: str) -> float:
        minutes, _, seconds = part.rpartition(":")
        return int(minutes or 0) * 60 + float(seconds)

    first, last = written.split()[0].rstrip("%").split("–")
    return number(first), number(last)


def test_every_zone_range_reads_low_number_first():
    """The reading order the owner chose at gate 1a (2026-10-03): a range reads low to
    high, as a runner reads it. A pace band's faster end has the smaller m:ss, so it comes
    first, while its percentages, being of speed, still climb; watts and bpm already read
    from the lower number and are unchanged. Both pace notes say so.

    The anchors are the session targets' (FTP 250 W, threshold pace 4:00 /km, LTHR 168
    and 160 bpm, CSS 1:20 /100 m), so each table's second band (Z2, or the swim's
    Endurance) reads here as the same zone does on a session step."""
    scales = pf._zone_scales(
        _anchors(
            ftp=(250.0, False), lthr_bike=(160.0, False), threshold_pace=(1000 / 240.0, False),
            lthr_run=(168.0, False), css=(100 / 80.0, False),
        )
    )
    tables = [scale for scale in scales if scale.zones]
    assert len(tables) == 5  # every table but swim heart rate, which no anchor sets
    second = {(scale.sport, scale.metric): scale.zones[1] for scale in tables}
    assert {key: (zone.name, zone.pct_range, zone.abs_range) for key, zone in second.items()} == {
        ("swim", "pace"): ("Endurance", "85–90% CSS", "1:29–1:34 /100 m"),
        ("bike", "power"): ("Z2", "55–75% FTP", "138–188 W"),
        ("bike", "heart_rate"): ("Z2", "81–90% LTHR", "130–144 bpm"),
        ("run", "pace"): ("Z2", "78–88% speed", "4:33–5:08 /km"),
        ("run", "heart_rate"): ("Z2", "85–90% LTHR", "143–151 bpm"),
    }
    # The rule itself, on every closed band of every table: both its ranges start low.
    for scale in tables:
        closed = [zone for zone in scale.zones if "–" in zone.abs_range]
        assert closed, (scale.sport, scale.metric)
        for zone in closed:
            assert _ends(zone.abs_range)[0] < _ends(zone.abs_range)[1], (scale.sport, zone)
            assert _ends(zone.pct_range)[0] < _ends(zone.pct_range)[1], (scale.sport, zone)
    for scale in (_scale(scales, "run", "pace"), _scale(scales, "swim", "pace")):
        assert "fast → slow" in scale.note and "slow → fast" not in scale.note, scale.note


def test_a_fresh_declared_anchor_is_never_called_stale():
    """The regression this split exists for.

    A CSS declared yesterday is FRESH — the band is 28 days — but `declare`
    records manual_entry, which the pipeline rates LOW confidence and refuses for
    zone setting. The dashboard used to OR those two facts into one boolean and
    render it as "Stale", telling the athlete to retest what they tested
    yesterday. Age and trust are now reported as what they each are.
    """
    scales = pf._zone_scales(
        _anchors(css=(100 / 86.0, False, False, ["best source is manual_entry"]))
    )
    swim = _scale(scales, "swim", "pace")

    assert "Stale" not in _labels(swim)          # it is one day old
    assert _labels(swim) == ["Reference only"]
    detail = swim.flags[0].detail
    assert "do not set session targets" in detail
    # The pipeline's jargon is said in words the athlete can act on.
    assert "self-reported rather than measured from a completed test" in detail
    assert "manual_entry" not in detail
    # The bands themselves still render — the anchor is real, just untrusted.
    assert len(swim.zones) == 6

    # Both facts can be true at once, and both are then reported.
    both = _scale(
        pf._zone_scales(_anchors(css=(100 / 86.0, True, False, ["evidence is very stale"]))),
        "swim", "pace",
    )
    assert _labels(both) == ["Stale", "Reference only"]


def test_every_band_has_a_label_and_a_tone():
    # zone_defaults owns the boundaries and the ranks, this module owns the copy: a band added
    # or renamed there would otherwise render blank with a silently wrong colour.
    for key, (bands, meta) in pf._BAND_SETS.items():
        assert {str(b["name"]) for b in bands} == set(meta), key
        assert all(label and 1 <= ZONE_RANKS[name] <= 6 for name, label in meta.items()), key
    # Every surface names a band set that exists, or names no anchor at all.
    for surface in pf._ZONE_SURFACES:
        assert (surface.band_set in pf._BAND_SETS) is (surface.anchor_id is not None)


def test_swim_hr_is_never_prescribed():
    # There is no swim HR anchor, so the surface ships permanently unavailable —
    # visible and explained rather than silently missing.
    scales = pf._zone_scales(_anchors(css=(100 / 86.0, False)))
    swim_hr = _scale(scales, "swim", "heart_rate")
    assert swim_hr.zones == []
    assert "not prescribed by heart rate" in swim_hr.unavailable


def test_a_failed_threshold_read_propagates_rather_than_reading_as_not_tested(monkeypatch):
    """Issue 829: a non-database error in the threshold read was swallowed into an empty anchor
    map, which reads as an athlete who never tested. The read's error now surfaces; an empty map is
    kept for a pipeline that selects no anchor."""
    from traen.analytics.threshold_state import service

    def _broken(**_kwargs):
        raise ValueError("pipeline bug")

    monkeypatch.setattr(service, "get_threshold_state", _broken)
    with pytest.raises(ValueError, match="pipeline bug"):
        pf._load_anchors(None, date(2026, 4, 1))


def test_a_failed_threshold_read_says_so_on_the_profile_and_a_database_failure_surfaces(monkeypatch):
    """The Profile, now built for every athlete, holds both rules: a failed threshold read is
    never a 500 on the snapshot (m003 ARCH-005) and never "not tested" (issue 829), so each
    anchored table says the thresholds could not be read; a database failure still raises."""
    from sqlalchemy.exc import OperationalError

    from traen.analytics.threshold_state import service
    from traen.db.session import get_engine

    def _broken(**_kwargs):
        raise ValueError("pipeline bug")

    monkeypatch.setattr(service, "get_threshold_state", _broken)
    with session_scope(get_engine()) as session:
        payload = _payload(session, date(2026, 4, 1))
    from traen.pages.dashboard._text import THRESHOLDS_UNREADABLE

    anchored = [z for z in payload.zones if (z.sport, z.metric) != ("swim", "heart_rate")]
    assert len(anchored) == 5 and all(z.unavailable == THRESHOLDS_UNREADABLE for z in anchored)
    assert "not prescribed by heart rate" in _scale(payload.zones, "swim", "heart_rate").unavailable

    def _db_down(**_kwargs):
        raise OperationalError("SELECT 1", {}, Exception("down"))

    monkeypatch.setattr(service, "get_threshold_state", _db_down)
    with session_scope(get_engine()) as session, pytest.raises(OperationalError):
        _payload(session, date(2026, 4, 1))
