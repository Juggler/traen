from datetime import date

from traen.transformers.matching import match_session

# Session ids as the plan store holds them (traen.plan.match_source).
S1 = "s_test000001"
S2 = "s_test000002"
S3 = "s_test000003"

# ftp_20min's anchor effort (PROTOCOL_EXTRACTION_RULES.target_duration_seconds);
# passed explicitly — the matcher takes the table as input, it does not import it.
_FTP_TARGETS = {"ftp_20min": 1200}


def _make_full_session(
    sid,
    sport,
    dow,
    week_start,
    workout_type="easy",
    duration=45,
    purpose="Base",
    test_protocol_id=None,
):
    general_info = {"workout_type": workout_type}
    if test_protocol_id is not None:
        general_info["test_protocol_id"] = test_protocol_id
    return {
        "id": sid,
        "session_type": sport,
        "day_of_week": dow,
        "week_start": week_start,
        "title": f"Test {sport}",
        "purpose": purpose,
        "duration_minutes": duration,
        # snake_case dump shape, matching traen.plan.match_source (the live source).
        "generated_data": {"general_info": general_info},
    }


# --- match_session tests ---


def test_exact_match():
    sessions = [_make_full_session(S1, "run", 0, date(2026, 3, 30), "threshold", 60)]
    result = match_session("run", date(2026, 3, 30), sessions, duration_minutes=60)
    assert result.session_id == S1


def test_cross_sport_same_day_no_match():
    """A run activity must NOT match a same-day bike plan session (sport-strict)."""
    sessions = [_make_full_session(S1, "bike", 0, date(2026, 3, 30))]
    result = match_session("run", date(2026, 3, 30), sessions, duration_minutes=45)
    assert result.session_id is None


def test_cross_sport_shifted_day_no_match():
    """A run activity must NOT match a ±1-day swim plan session (sport-strict)."""
    sessions = [_make_full_session(S1, "swim", 0, date(2026, 3, 30))]
    result = match_session("run", date(2026, 3, 31), sessions, duration_minutes=45)
    assert result.session_id is None


def test_date_shifted_match():
    sessions = [_make_full_session(S1, "run", 0, date(2026, 3, 30))]
    result = match_session("run", date(2026, 3, 31), sessions, duration_minutes=45)
    assert result.session_id == S1


def test_no_match_returns_no_session():
    sessions = [_make_full_session(S1, "swim", 3, date(2026, 3, 30))]
    result = match_session("run", date(2026, 3, 30), sessions, duration_minutes=45)
    assert result.session_id is None


def test_exact_preferred_over_shifted():
    sessions = [
        _make_full_session(S1, "run", 0, date(2026, 3, 30)),
        _make_full_session(S2, "run", 1, date(2026, 3, 30)),
    ]
    result = match_session("run", date(2026, 3, 30), sessions, duration_minutes=45)
    assert result.session_id == S1


# --- date-shifted evidence gates (the 2026-08-19 incident class) ---


def test_date_shifted_requires_plausible_duration():
    """The incident's ratio: a 28-min ride must not claim an adjacent day's
    57-min session — a shifted claim is an inference and needs the activity to
    look like the session."""
    sessions = [_make_full_session(S1, "bike", 2, date(2026, 8, 17), "test", 57)]
    result = match_session(
        "bike", date(2026, 8, 20), sessions, duration_minutes=28
    )
    assert result.session_id is None


def test_date_shifted_with_plausible_duration_matches():
    sessions = [_make_full_session(S1, "bike", 2, date(2026, 8, 17), "endurance", 60)]
    result = match_session("bike", date(2026, 8, 18), sessions, duration_minutes=50)
    assert result.session_id == S1


def test_date_shifted_with_unknown_durations_still_matches():
    """No duration on either side → nothing to judge; date+sport behavior holds."""
    sessions = [_make_full_session(S1, "run", 0, date(2026, 3, 30), duration=None)]
    result = match_session("run", date(2026, 3, 31), sessions, duration_minutes=None)
    assert result.session_id == S1


def test_date_shifted_never_claims_a_future_test():
    """A test is anchored to its protocol day: a Tuesday ride must not claim
    Wednesday's test, or the test reads as executed before
    it was ridden (seen 2026-08-19). Duration plausibility does not save
    it — the gate is the calendar direction."""
    sessions = [
        _make_full_session(
            S1, "bike", 2, date(2026, 8, 17), "test", 57, test_protocol_id="ftp_20min"
        )
    ]
    result = match_session(
        "bike",
        date(2026, 8, 18),  # Tuesday, the day BEFORE the planned Wednesday test
        sessions,
        duration_minutes=55,
        lap_seconds=[300, 1200, 600],
        protocol_targets=_FTP_TARGETS,
    )
    assert result.session_id is None


def test_day_late_test_with_protocol_lap_matches():
    """A test ridden the day after its planned day links when the ride carries
    a lap near the protocol's anchor effort."""
    sessions = [
        _make_full_session(
            S1, "bike", 2, date(2026, 8, 17), "test", 57, test_protocol_id="ftp_20min"
        )
    ]
    result = match_session(
        "bike",
        date(2026, 8, 20),  # Thursday, the day after
        sessions,
        duration_minutes=45,
        lap_seconds=[600, 1195, 300],
        protocol_targets=_FTP_TARGETS,
    )
    assert result.session_id == S1


def test_day_late_ride_without_protocol_lap_does_not_claim_the_test():
    sessions = [
        _make_full_session(
            S1, "bike", 2, date(2026, 8, 17), "test", 57, test_protocol_id="ftp_20min"
        )
    ]
    result = match_session(
        "bike",
        date(2026, 8, 20),
        sessions,
        duration_minutes=55,  # plausible duration alone is not enough
        lap_seconds=[600, 600, 600, 600, 600],
        protocol_targets=_FTP_TARGETS,
    )
    assert result.session_id is None


def test_day_late_test_without_lap_data_falls_back_to_duration():
    """A summary-only or manual row has no laps to judge; the duration gate is
    then the whole test-shape evidence (relaxed, not fail-closed — a link is a
    record hint, and the extractor has its own hard gates)."""
    sessions = [
        _make_full_session(
            S1, "bike", 2, date(2026, 8, 17), "test", 57, test_protocol_id="ftp_20min"
        )
    ]
    result = match_session(
        "bike",
        date(2026, 8, 20),
        sessions,
        duration_minutes=50,
        lap_seconds=None,
        protocol_targets=_FTP_TARGETS,
    )
    assert result.session_id == S1


def test_day_late_test_without_registered_protocol_uses_duration_gate():
    """A declare-only protocol has no anchor duration in the targets table —
    the shifted claim then rests on duration plausibility."""
    sessions = [
        _make_full_session(
            S1, "bike", 2, date(2026, 8, 17), "test", 60, test_protocol_id="ftp_ramp"
        )
    ]
    result = match_session(
        "bike",
        date(2026, 8, 20),
        sessions,
        duration_minutes=55,
        lap_seconds=[300, 300, 300],
        protocol_targets=_FTP_TARGETS,  # no ftp_ramp entry
    )
    assert result.session_id == S1


def test_exact_day_test_matches_even_when_bailed():
    """Same-day is trusted on the calendar: a bailed test on its planned day
    must still link — the adherence record of the failed attempt is the point.
    (The commitment filter, not a duration gate, keeps same-day commute legs
    out of the pool.)"""
    sessions = [
        _make_full_session(
            S1, "bike", 2, date(2026, 8, 17), "test", 57, test_protocol_id="ftp_20min"
        )
    ]
    result = match_session(
        "bike", date(2026, 8, 19), sessions, duration_minutes=20
    )
    assert result.session_id == S1


# --- duration-fit ranking among surviving candidates ---


def test_same_day_double_resolves_by_duration_fit():
    """Two same-sport sessions on one day: the closest planned duration wins,
    not plan-file order."""
    sessions = [
        _make_full_session(S1, "bike", 0, date(2026, 3, 30), "endurance", 240),
        _make_full_session(S2, "bike", 0, date(2026, 3, 30), "recovery", 30),
    ]
    result = match_session("bike", date(2026, 3, 30), sessions, duration_minutes=35)
    assert result.session_id == S2

    result = match_session("bike", date(2026, 3, 30), sessions, duration_minutes=200)
    assert result.session_id == S1


def test_same_day_double_without_durations_keeps_file_order():
    sessions = [
        _make_full_session(S1, "bike", 0, date(2026, 3, 30), duration=None),
        _make_full_session(S2, "bike", 0, date(2026, 3, 30), duration=None),
    ]
    result = match_session("bike", date(2026, 3, 30), sessions, duration_minutes=60)
    assert result.session_id == S1


def test_a_fractional_derived_duration_still_matches():
    """#511: a resolved structure stores its derived duration to a tenth of a minute. The match
    once carried it as an int, failed validation, and the sync then stored the activity unlinked."""
    sessions = [_make_full_session(S1, "swim", 0, date(2026, 3, 30), "aerobic_endurance", 35.6)]
    result = match_session("swim", date(2026, 3, 30), sessions, duration_minutes=36.0)
    assert result.session_id == S1
