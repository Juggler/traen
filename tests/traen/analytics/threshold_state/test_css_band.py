"""The CSS plausibility band: one band, read by the declaration and by the CSS test review (D70).

The floor is 2:02 per 100 m exactly (`100 / 122` m/s), the ceiling 2.2 m/s. It is a guard, not
physiology (E-S19): a unit or typo guard on a declared CSS, a lap-timing guard on one computed
from a css_400_200 test's two laps. Both refusals state the band as paces.
"""

from __future__ import annotations

from datetime import date

import pytest

from tests.traen.analytics.threshold_state.evidence_fixtures import css_swim
from traen.analytics.threshold_state.bands import PLAUSIBLE_BAND
from traen.analytics.threshold_state.declare import normalize_declared_value, record_declared_candidate
from traen.analytics.threshold_state.output_review import review_output
from traen.db.models import AnchorId, AnchorSport, CandidateSourceType, ProtocolQuality
from traen.transformers.threshold_resolver import _LOWER_PROXY_FRACTION_SWIM

FLOOR = 100 / 122
_HINT = " — CSS is m/s; pass '1:35/100m' or a s/100m number (>= 30) to declare a pace"


def test_the_css_band_is_two_minutes_two_to_two_point_two_metres_a_second():
    assert PLAUSIBLE_BAND[AnchorId.CSS] == (FLOOR, 2.2)


def test_the_css_floor_stays_at_or_below_the_lt1_swim_floor_over_its_proxy():
    """E-S16: the product's lower-boundary proxy is a fixed fraction of CSS
    (``threshold_resolver._LOWER_PROXY_FRACTION_SWIM``), so a CSS floor above LT1's floor over
    that fraction would make a declarable LT1 swim pace imply an undeclarable CSS."""
    assert PLAUSIBLE_BAND[AnchorId.CSS][0] <= PLAUSIBLE_BAND[AnchorId.LT1_PACE_SWIM][0] / _LOWER_PROXY_FRACTION_SWIM


# ── the declaration ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("value", ["2:02/100m", 122, FLOOR, 0.8199, 2.2, "0:46/100m", "1:35/100m"])
def test_a_css_on_or_inside_the_band_is_accepted(value):
    canonical, _ = normalize_declared_value(AnchorId.CSS, value)
    assert FLOOR <= canonical <= 2.2


@pytest.mark.parametrize("value, shown", [
    ("2:03/100m", "css = 0.813008 m/s (2:03 per 100 m)"),
    (123, "css = 0.813008 m/s (2:03 per 100 m)"),
    (0.8196, "css = 0.8196 m/s (2:02 per 100 m)"),  # just under 100 / 122 = 0.819672; 122.01 s shows as 2:02
    (2.2001, "css = 2.2001 m/s (0:45 per 100 m)"),
    # 0:45 per 100 m is 2.222 m/s, past the 2.2 ceiling (0:45.45): the band names 0:46, the fastest whole second.
    ("0:45/100m", "css = 2.22222 m/s (0:45 per 100 m)"),
], ids=["2:03-text", "123-s-per-100m", "0.8196", "2.2001", "0:45-text"])
def test_a_css_outside_the_band_is_refused_with_the_band_as_paces(value, shown):
    with pytest.raises(ValueError) as refused:
        normalize_declared_value(AnchorId.CSS, value)
    assert str(refused.value) == (
        f"{shown} is outside the band traen accepts for CSS (2:02 to 0:46 per 100 m){_HINT}"
    )


@pytest.mark.parametrize("value, shown", [
    (0, "css = 0 m/s"), (0.0, "css = 0 m/s"), ("0", "css = 0 m/s"), (-1, "css = -1 m/s"),
], ids=["0", "0.0", "0-text", "-1"])
def test_a_css_of_zero_or_less_is_refused_by_the_band_not_a_division(value, shown):
    """A speed of zero has no pace: the refusal once divided by it (ZeroDivisionError) instead."""
    with pytest.raises(ValueError) as refused:
        normalize_declared_value(AnchorId.CSS, value)
    assert str(refused.value) == f"{shown} is outside the band traen accepts for CSS (2:02 to 0:46 per 100 m){_HINT}"


@pytest.mark.parametrize("value, shown", [
    (1e-310, "css = 1e-310 m/s"),  # subnormal: its pace, 100 / 1e-310, is infinite
    (1e-300, "css = 1e-300 m/s"),  # a pace of 300 digits
    (1e300, "css = 1e-298 m/s"),  # read as s/100m, then the same
    (0.02, "css = 0.02 m/s"),  # 1:23:20 per 100 m: past an hour, no pace worth printing
], ids=["subnormal", "tiny", "huge-s-per-100m", "past-an-hour"])
def test_a_css_whose_pace_is_past_an_hour_is_refused_by_the_band_without_one(value, shown):
    with pytest.raises(ValueError) as refused:
        normalize_declared_value(AnchorId.CSS, value)
    assert str(refused.value) == f"{shown} is outside the band traen accepts for CSS (2:02 to 0:46 per 100 m){_HINT}"


@pytest.mark.parametrize("anchor", [AnchorId.CSS, AnchorId.FTP])
@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")], ids=["inf", "-inf", "nan"])
def test_a_value_that_is_no_finite_number_is_refused_plainly(anchor, value):
    with pytest.raises(ValueError, match="is not a number traen can declare"):
        normalize_declared_value(anchor, value)


def test_the_other_swim_anchor_keeps_its_band_and_its_words():
    with pytest.raises(ValueError) as refused:
        normalize_declared_value(AnchorId.LT1_PACE_SWIM, 0.69)
    assert str(refused.value) == f"lt1_pace_swim = 0.69 m/s is outside the plausible 0.7-2 m/s band{_HINT}"


# ── the CSS test review (test_review and the reviewed declaration) ───────────

@pytest.mark.parametrize("t400, t200", [(443, 200), (444, 200), (259, 168)],
                         ids=["443/200=0.8230", "444/200=the floor exactly", "259/168=2.1978"])
def test_a_css_test_inside_the_band_is_usable(db_session, t400, t200):
    evidence = review_output(db_session, css_swim(db_session, t400=t400, t200=t200), "css_400_200")
    assert evidence.usable, evidence.refusals


@pytest.mark.parametrize("t400, t200, shown", [
    (445, 200, "2:03 min/100m (0.8163 m/s)"),
    (258, 168, "0:45 min/100m (2.2222 m/s)"),
], ids=["445/200=0.8163", "258/168=2.2222"])
def test_a_css_test_outside_the_band_is_refused_with_the_band_as_paces(db_session, t400, t200, shown):
    evidence = review_output(db_session, css_swim(db_session, t400=t400, t200=t200), "css_400_200")
    assert not evidence.usable
    assert (
        f"{shown} is outside the band traen accepts for CSS (2:02 to 0:46 per 100 m) — most likely a lap "
        "or timing problem (a rest inside the 400 m lap, a missed lap press); check both lap times"
    ) in evidence.refusals


# ── the reviewed declaration: the same floor through the write path ──────────

def test_a_reviewed_css_declaration_is_held_to_the_same_floor(db_session):
    """The reviewed tier (protocol css_400_200 and the test's activity) recomputes CSS from the
    laps (`verify_against_activity` -> `review_output`) and so meets the review's band: 445/200 s
    is refused with the review's words, 444/200 s, exactly on the floor, is declared."""
    under = css_swim(db_session, t400=445, t200=200)
    with pytest.raises(ValueError) as refused:
        record_declared_candidate(
            db_session, via="test_fixture", sport=AnchorSport.SWIMMING, anchor_id=AnchorId.CSS, value=200 / 245,
            source_date=date(2026, 9, 1), protocol_id="css_400_200", activity_id=str(under.id),
        )
    assert (
        "2:03 min/100m (0.8163 m/s) is outside the band traen accepts for CSS (2:02 to 0:46 per 100 m) — most "
        "likely a lap or timing problem (a rest inside the 400 m lap, a missed lap press); check both lap times"
    ) in str(refused.value)

    floor = css_swim(db_session, t400=444, t200=200)
    candidate, _ = record_declared_candidate(
        db_session, via="test_fixture", sport=AnchorSport.SWIMMING, anchor_id=AnchorId.CSS, value=200 / 244,
        source_date=date(2026, 9, 1), protocol_id="css_400_200", activity_id=str(floor.id),
    )
    assert (candidate.source_type, candidate.protocol_quality) == (
        CandidateSourceType.PROTOCOL_TEST, ProtocolQuality.HIGH)
    assert candidate.value == pytest.approx(100 / 122)
