"""Attribution — gap 22 §2.7. (The realisation rate, §2.8, went with the week audit.)

The two rules worth breaking a build over are here: a linked planned session wins
outright (the only direction where a wrong answer DESTROYS an adherence record
rather than merely omitting one), and two matching commitments attribute to
neither.

The athlete-local day is exercised with an explicit non-UTC zone, because CI runs
UTC and structurally cannot see that class of defect — gap 9 shipped it once.
"""

from __future__ import annotations

import datetime as dt
import uuid as _uuid

import pytest

from traen.analytics.commitment_match import attribute_activities
from traen.db.models import ActivityResult
from traen.enums import SportType
from traen.plan.commitments import StandingCommitment

_MON = dt.date(2026, 8, 10)
_CPH = dt.timezone(dt.timedelta(hours=2))  # Europe/Copenhagen in August


def _commitment(**kw) -> StandingCommitment:
    base = {
        "id": "c_00000000aa",
        "label": "Bike commute",
        "sport": "bike",
        "active_from": dt.date(2026, 1, 1),
        "recurrence": {"days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2},
        "expected": {"duration_minutes": 30.0, "distance_km": 13.0, "estimated_load": 17.0},
        "load_basis": "device",
        "consumes_availability": False,
        "match_rule": {
            "duration_minutes_min": 20, "duration_minutes_max": 45,
            "distance_km_min": 10, "distance_km_max": 18,
        },
    }
    base.update(kw)
    return StandingCommitment.model_validate(base)


def _activity(**kw) -> ActivityResult:
    base = dict(
        id=_uuid.uuid4(),
        raw_activity_id=_uuid.uuid4(),
        sport_type=SportType.BIKE,
        started_at=dt.datetime(2026, 8, 10, 6, 30, tzinfo=dt.timezone.utc),  # 08:30 local
        duration_minutes=30,
        distance_km=13.0,
        generated_by="test",
        data_tier="full",
        planned_session_id=None,
    )
    base.update(kw)
    return ActivityResult(**base)


def _attribute(activities, commitments=None, zone=_CPH):
    return attribute_activities(activities, commitments or [_commitment()], zone=zone)


# ── the happy path, and its stated basis ────────────────────────────────────


def test_a_matching_activity_is_attributed_with_the_predicates_that_fired():
    a = _activity()
    got = _attribute([a])[a.raw_activity_id]
    assert got.commitment_id == "c_00000000aa"
    assert got.label == "Bike commute"
    assert set(got.matched_on) == {"sport", "weekday", "duration", "distance"}
    assert got.unattributed_reason is None


def test_the_basis_is_a_LIST_not_a_score():
    """A reader can check a list of predicates; nobody can check a 0.82."""
    from traen.analytics.commitment_match import Attribution

    assert "matched_on" in Attribution.model_fields
    assert not any(
        f in Attribution.model_fields for f in ("confidence", "score", "probability")
    )


def test_the_key_is_raw_activity_id_never_the_result_id():
    """`ActivityResult.id` is re-minted by every transform — the failure that
    stranded gap 1's evidence keys on 2026-07-31."""
    a = _activity()
    got = _attribute([a])
    assert set(got) == {a.raw_activity_id}
    assert a.id not in got


# ── rule 1: a prescribed session wins outright ─────────────────────────────


def test_an_activity_linked_to_a_planned_session_is_never_a_commitment():
    """An interval ride that happens to be commute-length is still the interval
    ride. This is the one direction where a wrong answer deletes a real adherence
    record rather than merely omitting a commute."""
    a = _activity(planned_session_id="s_intervals1")
    got = _attribute([a])[a.raw_activity_id]
    assert got.commitment_id is None
    assert got.unattributed_reason == "prescribed_session"


def test_rule_one_wins_even_when_the_match_rule_fits_perfectly():
    a = _activity(planned_session_id="s_linked", duration_minutes=30, distance_km=13.0)
    assert _attribute([a])[a.raw_activity_id].commitment_id is None


def test_a_dangling_link_does_not_shield_an_activity_from_attribution():
    """A link to a session since removed dangles, and so does a place-form link no
    session answered when links became session ids (2026-11). A dangling link is not a
    prescribed session — it is the ghost of one — so a caller that knows which ids
    resolve (the week reader does) gets the commute attributed, not shielded."""
    a = _activity(planned_session_id="s_ftptest001")
    got = attribute_activities(
        [a], [_commitment()], zone=_CPH,
        resolving_session_ids={"s_clubswim01"},
    )
    assert got[a.raw_activity_id].commitment_id == "c_00000000aa"


def test_a_resolving_link_still_wins_when_the_caller_supplies_the_set():
    a = _activity(planned_session_id="s_ftptest001")
    got = attribute_activities(
        [a], [_commitment()], zone=_CPH,
        resolving_session_ids={"s_ftptest001"},
    )
    assert got[a.raw_activity_id].commitment_id is None
    assert got[a.raw_activity_id].unattributed_reason == "prescribed_session"


# ── rule 2: two matching commitments attribute to neither ──────────────────


def test_two_matching_commitments_attribute_to_neither_and_say_so():
    twin = _commitment(id="c_00000000bb", label="Second bike thing")
    got = _attribute([a := _activity()], [_commitment(), twin])[a.raw_activity_id]
    assert got.commitment_id is None
    assert got.unattributed_reason == "ambiguous"
    assert got.candidates == ["c_00000000aa", "c_00000000bb"]


def test_ambiguous_is_a_DIFFERENT_fact_from_nothing_matching():
    """A caller that cannot tell them apart reports a modelling refusal as an
    absence — and then 'no commute happened' means two different things."""
    a = _activity(duration_minutes=180)
    assert _attribute([a])[a.raw_activity_id].unattributed_reason == "no_rule_matched"


# ── the predicates ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("field", "value", "attributed"),
    [
        ("duration_minutes", 30, True),
        ("duration_minutes", 20, True),    # inclusive lower bound
        ("duration_minutes", 45, True),    # inclusive upper bound
        ("duration_minutes", 19, False),
        ("duration_minutes", 46, False),
        ("distance_km", 13.0, True),
        ("distance_km", 9.9, False),
        ("distance_km", 18.1, False),
    ],
)
def test_the_window_bounds_are_inclusive(field, value, attributed):
    a = _activity(**{field: value})
    got = _attribute([a])[a.raw_activity_id]
    assert (got.commitment_id is not None) is attributed


def test_a_different_sport_never_matches():
    a = _activity(sport_type=SportType.RUN)
    assert _attribute([a])[a.raw_activity_id].commitment_id is None


def test_a_weekend_ride_never_matches_a_weekday_commitment():
    a = _activity(started_at=dt.datetime(2026, 8, 15, 8, 0, tzinfo=dt.timezone.utc))  # Saturday
    assert _attribute([a])[a.raw_activity_id].commitment_id is None


def test_a_skipped_day_never_matches():
    """The athlete declared they were away, so a ride that day was something
    else. Attribution reads the same skips the expander does, or the two halves
    of the realisation rate would disagree about which days counted."""
    c = _commitment(recurrence={
        "days": ["mon", "tue", "wed", "thu", "fri"], "times_per_day": 2,
        "skips": [{"start_date": _MON, "end_date": _MON, "reason": "holiday"}],
    })
    a = _activity()
    assert _attribute([a], [c])[a.raw_activity_id].commitment_id is None
    # The same activity against the same commitment WITHOUT the skip does match,
    # so the assertion above is about the skip and not about the fixture.
    assert _attribute([a], [_commitment()])[a.raw_activity_id].commitment_id is not None


def test_an_ended_commitment_stops_matching_after_its_last_day():
    ended = _commitment(active_to=dt.date(2026, 8, 9))
    a = _activity()
    assert _attribute([a], [ended])[a.raw_activity_id].commitment_id is None


def test_a_missing_distance_fails_a_declared_distance_predicate_rather_than_passing_it():
    a = _activity(distance_km=None)
    assert _attribute([a])[a.raw_activity_id].commitment_id is None


def test_an_ABSENT_constraint_never_narrows_a_match():
    """No declared time windows means the predicate does not participate — not
    that it matches nothing."""
    c = _commitment(match_rule={"duration_minutes_min": 20, "duration_minutes_max": 45})
    got = _attribute([a := _activity(distance_km=None)], [c])[a.raw_activity_id]
    assert got.commitment_id == "c_00000000aa"
    assert "distance" not in got.matched_on
    assert "time_of_day" not in got.matched_on


# ── the athlete-local day (gap 9's bug, in a new place) ────────────────────


def test_a_late_evening_activity_is_filed_on_the_ATHLETE_S_day_not_the_UTC_one():
    """22:30 UTC on Sunday 2026-08-09 is 00:30 local MONDAY in Copenhagen. A
    weekday commitment must see it as Monday. CI runs UTC and cannot catch this
    class of defect, which is why the zone is set explicitly."""
    a = _activity(
        started_at=dt.datetime(2026, 8, 9, 22, 30, tzinfo=dt.timezone.utc),
        duration_minutes=30, distance_km=13.0,
    )
    assert _attribute([a], zone=_CPH)[a.raw_activity_id].commitment_id == "c_00000000aa"
    # And with no zone the same instant is a SUNDAY, which matches nothing.
    assert _attribute([a], zone=None)[a.raw_activity_id].commitment_id is None


def test_a_local_time_window_is_evaluated_in_the_local_zone():
    c = _commitment(match_rule={
        "duration_minutes_min": 20, "duration_minutes_max": 45,
        "local_time_windows": [{"start": "07:00", "end": "09:00"}],
    })
    a = _activity(started_at=dt.datetime(2026, 8, 10, 6, 30, tzinfo=dt.timezone.utc))
    got = _attribute([a], [c], zone=_CPH)[a.raw_activity_id]  # 08:30 local
    assert got.commitment_id == "c_00000000aa" and "time_of_day" in got.matched_on
    assert _attribute([a], [c], zone=None)[a.raw_activity_id].commitment_id is None  # 06:30 UTC


# ── the NAIVE-UTC path, which is the one the DB actually serves ────────────
#
# `UTCDateTime` strips tzinfo on read, and `astimezone` on a naive datetime
# assumes it is PROCESS-local — so with the deployment zone pinned to the
# athlete's, the conversion above was an identity and both predicates compared
# the UTC clock face against athlete-local declarations. That is the 2026-08-19
# FTP-test mispairing. Every test here feeds `started_at` NAIVE, as SQLAlchemy
# reads it back, beside its aware twin: stripping tzinfo must never change the
# attribution. The zone is explicit and non-UTC because CI runs UTC and
# structurally cannot see this class of defect (gap 9's rehab series, since removed, shipped it).


def _commute_with_windows() -> StandingCommitment:
    """The incident's commitment shape: c_4ad1f60ac3's declared local windows."""
    return _commitment(match_rule={
        "duration_minutes_min": 20, "duration_minutes_max": 45,
        "distance_km_min": 10, "distance_km_max": 18,
        "local_time_windows": [
            {"start": "06:00", "end": "09:30"}, {"start": "14:30", "end": "18:30"},
        ],
    })


def test_a_naive_utc_start_inside_the_local_window_is_commitment_shaped():
    """THE incident: the Tue 2026-08-18 05:52 UTC commute is 07:52 in
    Copenhagen — inside the declared 06:00–09:30 window. Read as its UTC clock
    face it sat outside, escaped the gap-22 filter, entered plan matching, and
    was DATE_SHIFTED onto Wednesday's planned FTP test."""
    c = _commute_with_windows()
    naive = _activity(started_at=dt.datetime(2026, 8, 18, 5, 52), duration_minutes=28)
    got = _attribute([naive], [c])[naive.raw_activity_id]
    assert got.commitment_id == "c_00000000aa"
    assert "time_of_day" in got.matched_on
    # The aware twin attributes identically — naive-UTC means UTC, not local.
    aware = _activity(
        started_at=dt.datetime(2026, 8, 18, 5, 52, tzinfo=dt.timezone.utc),
        duration_minutes=28,
    )
    assert _attribute([aware], [c])[aware.raw_activity_id].commitment_id == "c_00000000aa"


def test_a_naive_utc_start_outside_the_local_window_is_not_claimed():
    """The same defect ran in the other direction: a 17:11 UTC ride is 19:11
    local — genuinely OUTSIDE the declared 14:30–18:30 window — but its UTC
    clock face is inside, so it was falsely attributed as the commute. A false
    attribution corrupts the realisation rate AND hides a real ride from plan
    matching."""
    c = _commute_with_windows()
    a = _activity(started_at=dt.datetime(2026, 8, 18, 17, 11), duration_minutes=28)
    got = _attribute([a], [c])[a.raw_activity_id]
    assert got.commitment_id is None
    assert got.unattributed_reason == "no_rule_matched"


def test_a_near_midnight_naive_start_uses_the_LOCAL_weekday():
    """Sunday 22:30 UTC stored naive is Monday 00:30 in Copenhagen; the weekday
    predicate must see MONDAY through the naive path, exactly as the aware test
    above establishes for the aware one."""
    naive = _activity(started_at=dt.datetime(2026, 8, 9, 22, 30))
    assert _attribute([naive])[naive.raw_activity_id].commitment_id == "c_00000000aa"
    aware = _activity(started_at=dt.datetime(2026, 8, 9, 22, 30, tzinfo=dt.timezone.utc))
    assert _attribute([aware])[aware.raw_activity_id].commitment_id == "c_00000000aa"


# ── the filter every reader wants ─────────────────────────────────────────


def test_no_commitments_means_no_attribution_work_at_all():
    assert attribute_activities([_activity()], [], zone=_CPH) == {}
