"""The fuelling bands' edges (E-S04): duration alone places a session in one of four
ordinal bands, each upper bound exclusive.

Pinned at every edge so a move or an edit of `FUELLING_BANDS` cannot shift a boundary
unseen: the session report names the band on every report a published read returns, and
the plan gate `FUELLING_UNDECLARED` reads the same band (its own edge is pinned in
`tests/traen/plan/test_fuelling_prescription.py`).
"""

from __future__ import annotations

import pytest

from traen.schemas.fuelling import FUELLING_BANDS, FuellingBand, fuelling_band


@pytest.mark.parametrize(
    ("seconds", "band"),
    [
        (3599, FuellingBand.NOT_DETERMINING),
        (3600, FuellingBand.MODERATE),
        (8999, FuellingBand.MODERATE),
        (9000, FuellingBand.HIGH),
        (21599, FuellingBand.HIGH),
        (21600, FuellingBand.VERY_HIGH),
    ],
)
def test_each_band_edge_is_exclusive_above(seconds, band):
    assert fuelling_band(seconds)[0] is band


def test_the_bands_are_four_rows_ending_open_and_each_label_is_its_rows():
    assert [(bound, band) for bound, band, _label in FUELLING_BANDS] == [
        (3600, FuellingBand.NOT_DETERMINING),
        (9000, FuellingBand.MODERATE),
        (21600, FuellingBand.HIGH),
        (None, FuellingBand.VERY_HIGH),
    ]
    for seconds, (_bound, band, label) in zip((0, 3600, 9000, 21600), FUELLING_BANDS):
        assert fuelling_band(seconds) == (band, label)


#: Each band's reference text, verbatim: the session report's `band_reference` on every
#: report a published read returns. A rewording is a change to what the athlete's Claude
#: reads, so it has to fail here and be made on purpose (E-S04).
BAND_REFERENCES = {
    FuellingBand.NOT_DETERMINING: (
        "below the duration at which in-race carbohydrate intake is generally treated as "
        "performance-relevant; whether it matters here still depends on intensity and on "
        "pre-race availability"
    ),
    FuellingBand.MODERATE: (
        "guidance for this duration centres on a modest single-source intake (reference range "
        "~30-60 g/h); duration alone does not establish the rate"
    ),
    FuellingBand.HIGH: (
        "guidance moves to multiple transportable carbohydrates at higher rates (reference range "
        "~60-90 g/h) and to rehearsing intake at race duration; duration alone does not establish "
        "the rate"
    ),
    FuellingBand.VERY_HIGH: (
        "sustained high-rate intake over many hours (reference range ~90 g/h, with higher intakes "
        "explored but less settled); at this duration tolerance is itself a trained capacity, so the "
        "achievable rate is an athlete property this system has not measured"
    ),
}


@pytest.mark.parametrize(("seconds", "band"), [
    (0, FuellingBand.NOT_DETERMINING), (3600, FuellingBand.MODERATE),
    (9000, FuellingBand.HIGH), (21600, FuellingBand.VERY_HIGH),
])
def test_each_band_reference_is_pinned_verbatim(seconds, band):
    assert fuelling_band(seconds) == (band, BAND_REFERENCES[band])


def test_the_band_values_are_the_strings_the_session_report_carries():
    assert [band.value for band in FuellingBand] == [
        "not_fuelling_determined", "moderate", "high", "very_high",
    ]
