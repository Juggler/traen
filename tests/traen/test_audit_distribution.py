"""Planned time-in-zone distribution."""

from __future__ import annotations

import pytest

from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.distribution import build_distribution_section

_ISO = "2026-W28"
_PROFILE = {"threshold_speed": 4.0, "ftp": 250.0, "css": 1.3}


def _build(sessions, *, profile=_PROFILE):
    week = parse_week_text(week_yaml(_ISO, sessions))
    return build_distribution_section(week=week, profile=profile, zone_sets={})


def _run(day, sid, minutes, percent, workout_type="easy"):
    return endurance_session(
        sport="run", day=day, minutes=minutes, workout_type=workout_type, sid=sid, percent=percent,
    )


def test_a_week_rolls_up_to_the_three_domains():
    sessions = [
        _run("tue", "s_dist000001", 90, 70.0),   # Z1 (< 78% of threshold speed) -> low
        _run("thu", "s_dist000002", 60, 100.0, workout_type="hills"),  # Z4 -> mid
    ]
    section = _build(sessions)
    run = next(s for s in section.sports if s.sport == "run")
    assert run.low_minutes == pytest.approx(90.0)
    assert run.mid_minutes == pytest.approx(60.0)
    assert section.low_share == pytest.approx(0.6)
    assert section.mid_share == pytest.approx(0.4)
    assert section.high_share == pytest.approx(0.0)


_VO2_STRUCTURE = (
    "        - type: repeat\n"
    "          name: vo2 set\n"
    "          repeat: {count: 4}\n"
    "          children:\n"
    "            - type: segment\n"
    "              intent: work\n"
    "              name: 'on'\n"
    "              prescription: {mode: time, time_minutes: 3}\n"
    "              targets: {intensity: {percent: 115.0, of: ftp}}\n"
    "            - type: segment\n"
    "              intent: recovery\n"
    "              name: 'off'\n"
    "              prescription: {mode: time, time_minutes: 2}\n"
)


def test_repeat_expansion_and_recovery_bouts_count_as_low():
    sessions = [
        endurance_session(
            sport="bike", day="tue", minutes=20, workout_type="vo2max",
            sid="s_dist000003", structure_yaml=_VO2_STRUCTURE,
        )
    ]
    section = _build(sessions)
    bike = next(s for s in section.sports if s.sport == "bike")
    assert bike.high_minutes == pytest.approx(12.0)  # 4 x 3 min @ 115% FTP -> Z5
    assert bike.low_minutes == pytest.approx(8.0)    # 4 x 2 min recovery spins
    assert bike.unresolved_minutes == pytest.approx(0.0)


_SWIM_DISTANCE_STRUCTURE = (
    "        - type: segment\n"
    "          intent: work\n"
    "          name: main\n"
    "          prescription: {mode: distance, distance_meters: 1500}\n"
    "          targets: {intensity: {percent: 90.0, of: css}}\n"
)


def test_swim_distance_bout_derives_time_from_css():
    sessions = [
        endurance_session(
            sport="swim", day="wed", minutes=25, workout_type="aerobic_endurance",
            sid="s_dist000004", structure_yaml=_SWIM_DISTANCE_STRUCTURE,
        )
    ]
    section = _build(sessions)
    swim = next(s for s in section.sports if s.sport == "swim")
    # 1500 m at 0.9 x 1.3 m/s = 1282 s = 21.4 min -> Tempo (0.90-0.95 since D256, E-S249) -> mid
    assert swim.mid_minutes == pytest.approx(21.4, abs=0.1)
    # est 25 min - resolved 21.4 -> ~3.6 min unresolved
    assert swim.unresolved_minutes == pytest.approx(3.6, abs=0.1)


_SWIM_RECOVERY_ZONE_STRUCTURE = (
    "        - type: segment\n"
    "          intent: work\n"
    "          name: easy swim\n"
    "          prescription: {mode: distance, distance_meters: 1500}\n"
    "          targets: {intensity: {zone: recovery, of: css}}\n"
)


def test_bottom_band_distance_bout_uses_if_floor():
    """The Recovery band's arithmetic midpoint (0.42 x CSS) would inflate a
    1500 m swim to ~48 min; the representative IF is floored at 0.65. That floor
    is now only for a stored label the plan write cannot read (this lowercase
    one, which the write falls back to the open IF for too); a label it reads is
    timed by the open-bottom rule (the next test)."""
    sessions = [
        endurance_session(
            sport="swim", day="wed", minutes=30, workout_type="aerobic_endurance",
            sid="s_dist000009", structure_yaml=_SWIM_RECOVERY_ZONE_STRUCTURE,
        )
    ]
    section = _build(sessions)
    swim = next(s for s in section.sports if s.sport == "swim")
    # 1500 m at 0.65 x 1.3 m/s = 1775 s = 29.6 min
    assert swim.low_minutes == pytest.approx(29.6, abs=0.1)


def _distance(sport: str, meters: int, zone: str, of: str) -> str:
    return (
        "        - type: segment\n"
        "          intent: work\n"
        "          name: easy\n"
        f"          prescription: {{mode: distance, distance_meters: {meters}}}\n"
        f"          targets: {{intensity: {{zone: {zone}, of: {of}}}}}\n"
    )


@pytest.mark.parametrize(("sport", "meters", "zone", "of", "fraction", "speed"), [
    ("swim", 1500, "Recovery", "css", 0.825, 1.3),  # the floor read 0.65; 0.80 before D256
    ("run", 8000, "Z1", "threshold_pace", 0.73, 4.0),  # the floor read 0.65: 51.3 min
    ("run", 8000, "Z1-high", "threshold_pace", 0.78 - 0.1 / 6, 4.0),
])
def test_a_zone_labelled_distance_bout_is_timed_as_the_plan_write_times_it(sport, meters, zone, of, fraction, speed):
    """BH-03 in the audit: the distribution timed a zone label at max(midpoint, 0.65) while the
    write timed it by the open-bottom rule, so a Z1 run or a Recovery swim counted 12-23 %
    more low minutes than the session held. Now both read ``intensity_fraction``, and the
    distribution's minutes are the stored ones."""
    from traen.analytics.forecast.estimator import minutes_to_store

    def session(minutes: float) -> str:
        return endurance_session(sport=sport, day="wed", minutes=minutes, workout_type="recovery",
                                 sid="s_dist000011", structure_yaml=_distance(sport, meters, zone, of))

    (planned,) = parse_week_text(week_yaml(_ISO, [session(40)])).sessions
    stored = minutes_to_store(planned, _PROFILE, {})  # what a write stores for it
    assert stored == pytest.approx(meters / (fraction * speed) / 60, abs=0.05)
    section = _build([session(stored)])
    (row,) = [s for s in section.sports if s.sport == sport]
    assert row.low_minutes == pytest.approx(stored, abs=0.05)
    assert row.unresolved_minutes == 0.0


_OVERLONG_RPE_STRUCTURE = (
    "        - type: segment\n"
    "          intent: work\n"
    "          name: fartlek\n"
    "          prescription: {mode: time, time_minutes: 40}\n"
    "          targets: {rpe: {min: 5, max: 5}}\n"
)


def test_approximation_note_is_clamped_to_planned_minutes():
    """A structure can resolve to more minutes than the session's estimate;
    the 'X of Y approximate' accounting must never exceed Y."""
    sessions = [
        endurance_session(
            sport="run", day="fri", minutes=30, workout_type="fartlek",
            sid="s_dist000010", structure_yaml=_OVERLONG_RPE_STRUCTURE,
        )
    ]
    section = _build(sessions)
    assert section.confidence == "low"
    (note,) = [n for n in section.notes if "approximate" in n]
    assert "30 of 30" in note


_ZONE_LABEL_STRUCTURE = (
    "        - type: segment\n"
    "          intent: work\n"
    "          name: steady\n"
    "          prescription: {mode: time, time_minutes: 60}\n"
    "          targets: {intensity: {zone: z2, of: ftp}}\n"
)


def test_explicit_zone_label_case_insensitive():
    sessions = [
        endurance_session(
            sport="bike", day="thu", minutes=60, workout_type="endurance",
            sid="s_dist000005", structure_yaml=_ZONE_LABEL_STRUCTURE,
        )
    ]
    section = _build(sessions)
    bike = next(s for s in section.sports if s.sport == "bike")
    assert bike.low_minutes == pytest.approx(60.0)
    assert any(z.zone == "Z2" and z.minutes == pytest.approx(60.0) for z in bike.zones)


@pytest.mark.parametrize("zone", ["Z4", "z4"])
def test_a_legacy_lowercase_hard_zone_counts_as_that_zone_not_as_easy(zone):
    """The store holds legacy lowercase zone names. Matched exactly, as the resolver matches
    them, ``z4`` fell to the open fallback and read as easy Z2: hard work counted as easy. The
    section keeps reading the name whatever its case, at full confidence (code review, item 21)."""
    sessions = [
        endurance_session(
            sport="bike", day="thu", minutes=60, workout_type="threshold",
            sid="s_dist000005", structure_yaml=_ZONE_LABEL_STRUCTURE.replace("zone: z2", f"zone: {zone}"),
        )
    ]
    section = _build(sessions)
    bike = next(s for s in section.sports if s.sport == "bike")
    assert any(z.zone == "Z4" and z.minutes == pytest.approx(60.0) for z in bike.zones)
    assert bike.low_minutes == pytest.approx(0.0)
    assert section.confidence == "ok"


def test_a_sub_zone_target_counts_in_its_zone_not_as_fallback():
    """Session stimulus W4a (phase 2 review, P2-05): a sub-zone target such as Z2-high,
    which the resolver reads as the zone's top third, counts in its zone and domain; it
    used to match no zone and fall to the RPE or open fallback."""
    structure = _ZONE_LABEL_STRUCTURE.replace("zone: z2, of: ftp", "zone: Z2-high, of: ftp")
    sessions = [
        endurance_session(
            sport="bike", day="thu", minutes=60, workout_type="endurance",
            sid="s_dist000015", structure_yaml=structure,
        )
    ]
    section = _build(sessions)
    bike = next(s for s in section.sports if s.sport == "bike")
    assert [(z.zone, z.minutes) for z in bike.zones] == [("Z2", pytest.approx(60.0))]
    assert bike.low_minutes == pytest.approx(60.0)
    assert section.confidence == "ok"  # resolved from the zone, not the fallback


_RPE_STRUCTURE = (
    "        - type: segment\n"
    "          intent: work\n"
    "          name: fartlek\n"
    "          prescription: {mode: time, time_minutes: 30}\n"
    "          targets: {rpe: {min: 5, max: 5}}\n"
)


def test_rpe_only_bout_degrades_confidence():
    sessions = [
        endurance_session(
            sport="run", day="fri", minutes=30, workout_type="fartlek",
            sid="s_dist000006", structure_yaml=_RPE_STRUCTURE,
        )
    ]
    section = _build(sessions)
    assert section.confidence == "low"  # 100% of minutes resolved via RPE fallback
    assert any("fallback" in n.lower() or "rpe" in n.lower() for n in section.notes)


_YOGA = (
    "  - id: s_dist000016\n"
    "    day: thu\n"
    "    sport: other\n"
    "    title: Easy yoga\n"
    "    purpose: mobility\n"
    "    prescription:\n"
    "      description: easy flow\n"
    "      duration_minutes: 30\n"
    "      effort: easy\n"
    "      activity_type: yoga\n"
)


def test_strength_and_other_minutes_are_excluded_not_zoned():
    """An ``other`` session has no ``general_info``: its flat ``duration_minutes`` is its
    planned minutes (``common.session_minutes``), and it counted 0 here."""
    sessions = [
        _run("tue", "s_dist000007", 150, 70.0),
        strength_session(day="wed", minutes=45, workout_type="lower", sid="s_dist000008"),
        _YOGA,
    ]
    section = _build(sessions)
    assert section.excluded_minutes == pytest.approx(75.0)


# W3d: a swim offset is the authoring contract's preferred swim target. The audit
# resolves it against CSS (speed fraction = CSS pace / (CSS pace + offset)), so it
# labels the bout and derives its minutes instead of falling back to IF 0.65.

_SWIM_OFFSET_STRUCTURE = (
    "        - type: segment\n"
    "          intent: work\n"
    "          name: main\n"
    "          prescription: {mode: distance, distance_meters: 2000}\n"
    "          targets: {intensity: {offset: '+5s/100m', of: css}}\n"
)


def _offset_swim(minutes=35):
    return [
        endurance_session(
            sport="swim", day="wed", minutes=minutes, workout_type="aerobic_endurance",
            sid="s_dist000010", structure_yaml=_SWIM_OFFSET_STRUCTURE,
        )
    ]


def test_an_offset_swim_is_labelled_and_timed_at_its_prescribed_speed():
    """CSS 1:40 (1.0 m/s) + 5 s is 1:45 per 100 m: 2 000 m take 35 min at
    100/105 = 0.952 of CSS, the default swim set's Threshold band (0.95-1.02)."""
    section = _build(_offset_swim(), profile={"css": 1.0})
    swim = next(s for s in section.sports if s.sport == "swim")
    assert [(z.zone, z.minutes) for z in swim.zones] == [("Threshold", 35.0)]
    assert swim.mid_minutes == pytest.approx(35.0)
    assert swim.unresolved_minutes == pytest.approx(0.0)
    assert section.confidence != "low"


def test_an_offset_0_90_to_0_95_of_css_reads_tempo_and_mid():
    """CSS 1.3 m/s is 76.9 s per 100 m; + 5 s is 0.939 of CSS: the Tempo zone since D256 (E-S249,
    E-S43: MLSS sits near 0.95 of CSS, and 5 % below CS is already the heavy domain), mid; it read
    Endurance, low."""
    section = _build(_offset_swim(minutes=27), profile={"css": 1.3})
    swim = next(s for s in section.sports if s.sport == "swim")
    assert [z.zone for z in swim.zones] == ["Tempo"]
    assert swim.low_minutes == 0.0
    assert swim.mid_minutes == pytest.approx(2000 / (1.3 * (100 / 1.3) / (100 / 1.3 + 5)) / 60, abs=0.1)


#: "8 x 200 on 3:25": the send-off is the clock of each rep, its swim and the rest the clock leaves.
_SEND_OFF_STRUCTURE = (
    "        - type: repeat\n"
    "          name: main set\n"
    "          repeat: {count: 8, send_off_seconds: 205}\n"
    "          children:\n"
    "            - type: segment\n"
    "              intent: work\n"
    "              name: '200'\n"
    "              prescription: {mode: distance, distance_meters: 200}\n"
    "              targets: {intensity: {zone: Threshold, of: css}}\n"
)


def _send_off_swim(minutes: float, structure: str = _SEND_OFF_STRUCTURE) -> str:
    return endurance_session(sport="swim", day="wed", minutes=minutes, workout_type="threshold_css",
                             sid="s_dist000017", structure_yaml=structure)


def test_a_send_off_set_counts_the_minutes_the_write_stored():
    """With a CSS the distribution times a send-off set as the write does (WORKLOG D178, E-S256):
    each rep's swim at its pace in its zone and the rest the clock leaves in the lowest band. It
    ignored the send-off, so the rest read as unresolved minutes."""
    from traen.analytics.forecast.estimator import minutes_to_store

    profile = {"css": 100 / 90}
    (planned,) = parse_week_text(week_yaml(_ISO, [_send_off_swim(40)])).sessions
    stored = minutes_to_store(planned, profile, {})
    assert stored == pytest.approx(8 * 205 / 60, abs=0.05)
    section = _build([_send_off_swim(stored)], profile=profile)
    (swim,) = section.sports
    assert swim.unresolved_minutes == 0.0 and swim.fallback_minutes == 0.0
    # 200 m at Threshold's 0.985 of CSS (1:30/100 m) is 182.7 s a rep; 22.3 s of rest to the send-off.
    assert swim.mid_minutes == pytest.approx(8 * 200 / (0.985 * 100 / 90) / 60, abs=0.1)
    assert swim.low_minutes == pytest.approx(stored - swim.mid_minutes, abs=0.1)
    assert section.confidence == "ok"


def test_a_send_off_set_reads_as_the_same_set_with_explicit_rest_steps():
    """E-S138, D178: "8 x 200 on 3:25" whose swim takes 180 s is the same set as 8 x (200 m and
    25 s rest): the same minutes in every zone."""
    css = 200 / (0.985 * 180)  # Threshold's 0.985 of CSS swims 200 m in 180 s
    explicit = (
        "        - type: repeat\n"
        "          name: main set\n"
        "          repeat: {count: 8}\n"
        "          children:\n"
        "            - type: segment\n"
        "              intent: work\n"
        "              name: '200'\n"
        "              prescription: {mode: distance, distance_meters: 200}\n"
        "              targets: {intensity: {zone: Threshold, of: css}}\n"
        "            - type: segment\n"
        "              intent: recovery\n"
        "              name: rest\n"
        "              prescription: {mode: time, time_seconds: 25.0}\n"
    )
    minutes = 8 * 205 / 60
    send_off = _build([_send_off_swim(minutes)], profile={"css": css})
    rested = _build([_send_off_swim(minutes, explicit)], profile={"css": css})
    assert [(z.zone, z.minutes) for z in send_off.sports[0].zones] == [
        (z.zone, z.minutes) for z in rested.sports[0].zones]
    assert send_off.sports[0].low_minutes == pytest.approx(8 * 25 / 60, abs=0.05)


def test_a_send_off_set_without_css_stays_unresolved():
    """Without a pace anchor nothing splits a send-off's clock into swim and rest, so the set is
    untimed here, as the prescription analysis leaves it (E-S256, E-S257: the rest is 9-59 % of the
    clock by intensity); the stored minutes still count the clock whole (E-S138)."""
    from traen.analytics.forecast.estimator import minutes_to_store

    (planned,) = parse_week_text(week_yaml(_ISO, [_send_off_swim(40)])).sessions
    stored = minutes_to_store(planned, {}, {})
    assert stored == pytest.approx(8 * 205 / 60, abs=0.05)
    section = _build([_send_off_swim(stored)], profile={})
    (swim,) = section.sports
    assert swim.zones == []
    assert swim.unresolved_minutes == pytest.approx(stored, abs=0.1)
    assert section.confidence == "low"


def test_a_distance_on_another_sports_anchor_is_timed_on_the_sports_own_speed():
    """A legacy swim target on threshold_pace (new writes refuse it: TARGET_ANCHOR_WRONG_SPORT) is
    timed on the swim's CSS, never at running speed."""
    structure = (
        "        - type: segment\n"
        "          intent: work\n"
        "          name: main\n"
        "          prescription: {mode: distance, distance_meters: 1000}\n"
        "          targets: {intensity: {zone: Z2, of: threshold_pace}}\n"
    )
    session = endurance_session(sport="swim", day="wed", minutes=30, workout_type="aerobic_endurance",
                                sid="s_dist000018", structure_yaml=structure)
    section = _build([session], profile={"css": 1.0, "threshold_speed": 4.0})
    (swim,) = section.sports
    timed = sum(z.minutes for z in swim.zones)
    assert timed > 1000 / (1.08 * 1.0) / 60  # never faster than swim Sprint's bound on CSS


def test_an_offset_swim_without_css_is_unresolved_not_guessed():
    """Without CSS the offset has no fraction and the distance no speed: the
    session's minutes stay unresolved and the section says it is approximate."""
    section = _build(_offset_swim(), profile={"threshold_speed": 4.0})
    swim = next(s for s in section.sports if s.sport == "swim")
    assert swim.zones == []
    assert swim.unresolved_minutes == pytest.approx(35.0)
    assert section.confidence == "low"
