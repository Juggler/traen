"""Wellness extraction — one observation per metric, from the raw Garmin bundle."""
from datetime import date, datetime

from traen.db.models import WellnessMetric, WellnessStatus
from traen.sync.wellness import RawBundle, RawEndpointResult, extract_observations


def _bundle(endurance: RawEndpointResult) -> RawBundle:
    empty = RawEndpointResult(outcome="ok", payload={})
    return RawBundle(
        user_summary=empty, sleep_data=empty, hrv_data=empty,
        body_composition=empty, endurance_score=endurance,
    )


def test_every_metric_has_an_extractor():
    """The audit's finding in one line: `hrv_7day_avg` was an enum member, a
    tool option and an adverse-flag name with NO extractor behind it, so the
    sync wrote ten rows a day for eleven metrics and the eleventh never existed
    in production. The row set must be the enum, exactly."""
    obs = extract_observations(date(2026, 7, 1), _bundle(RawEndpointResult(outcome="ok", payload={})))
    assert [o.metric for o in obs] == list(WellnessMetric)


def _hrv_bundle(hrv: RawEndpointResult) -> RawBundle:
    empty = RawEndpointResult(outcome="ok", payload={})
    return RawBundle(
        user_summary=empty, sleep_data=empty, hrv_data=hrv,
        body_composition=empty, endurance_score=empty,
    )


def _hrv_7d(hrv: RawEndpointResult):
    return next(
        o for o in extract_observations(date(2026, 7, 1), _hrv_bundle(hrv))
        if o.metric == WellnessMetric.HRV_7DAY_AVG
    )


def test_hrv_7day_avg_is_extracted_from_the_weekly_average():
    ok = RawEndpointResult(outcome="ok", payload={
        "hrvSummary": {
            "calendarDate": "2026-07-01", "weeklyAvg": 48, "lastNightAvg": 51,
            "status": "BALANCED", "createTimeStamp": "2026-07-01T06:13:04.318",
        },
        "hrvReadings": [{"hrvValue": 50}] * 40,
    })
    obs = _hrv_7d(ok)
    assert obs.value == 48.0
    assert obs.status == WellnessStatus.OBSERVED
    assert obs.unit == "ms"
    assert obs.quality == {"confidence": "high", "hrv_status": "BALANCED"}
    assert obs.observed_at == datetime(2026, 7, 1, 6, 13, 4, 318000)
    assert obs.source_endpoint == "get_hrv_data"


def test_hrv_7day_avg_status_vocabulary_mirrors_the_overnight_extractor():
    # No summary at all: the same "worn, no signal" hole the nightly value records.
    no_summary = _hrv_7d(RawEndpointResult(outcome="ok", payload={}))
    assert no_summary.value is None
    assert no_summary.status == WellnessStatus.MISSING_WORN_NO_SIGNAL
    # A summary that exists but carries no weekly average: the source answered
    # and said no — the first nights of HRV status, before there is a week.
    no_week = _hrv_7d(RawEndpointResult(outcome="ok", payload={
        "hrvSummary": {"lastNightAvg": 51, "weeklyAvg": None, "status": "NONE"},
    }))
    assert no_week.value is None
    assert no_week.status == WellnessStatus.NOT_AVAILABLE_IN_SOURCE
    # On a capable device the same shape also means "fewer than a week of
    # nights yet", so the row says so rather than reading as a bare refusal.
    assert "weeklyAvg" in no_week.quality["notes"][0] and no_week.quality["hrv_status"] == "NONE"
    # The endpoint raised: a vendor gap, never a statement about the athlete.
    boom = _hrv_7d(RawEndpointResult(outcome="exception"))
    assert boom.status == WellnessStatus.MISSING_VENDOR_GAP


def test_extract_endurance_score_observed_and_missing():
    ok = RawEndpointResult(outcome="ok", payload={
        "calendarDate": "2026-07-01", "overallScore": 6112, "classification": 3,
    })
    obs = extract_observations(date(2026, 7, 1), _bundle(ok))
    assert len(obs) == len(WellnessMetric) == 11
    es = next(o for o in obs if o.metric == WellnessMetric.ENDURANCE_SCORE)
    assert es.value == 6112.0
    assert es.status == WellnessStatus.OBSERVED
    assert es.quality["classification"] == 3
    assert es.source_endpoint == "get_endurance_score"

    empty = RawEndpointResult(outcome="ok", payload={})
    es2 = next(o for o in extract_observations(date(2026, 7, 1), _bundle(empty))
               if o.metric == WellnessMetric.ENDURANCE_SCORE)
    assert es2.value is None
    assert es2.status == WellnessStatus.NOT_AVAILABLE_IN_SOURCE


def _summary_bundle(summary: dict) -> RawBundle:
    empty = RawEndpointResult(outcome="ok", payload={})
    return RawBundle(
        user_summary=RawEndpointResult(outcome="ok", payload=summary),
        sleep_data=empty, hrv_data=empty, body_composition=empty, endurance_score=empty,
    )


def test_stress_not_measured_sentinel_is_a_hole_not_a_reading():
    # Garmin's user summary carries averageStressLevel = -1 (sometimes -2) on a
    # day the watch could not assess stress. Production held 52 such rows as
    # OBSERVED, sitting inside the stress baselines as real readings.
    for sentinel in (-1, -2):
        obs = extract_observations(
            date(2026, 7, 1), _summary_bundle({"averageStressLevel": sentinel, "restingHeartRate": 44})
        )
        stress = next(o for o in obs if o.metric == WellnessMetric.STRESS_SCORE)
        assert stress.value is None
        assert stress.status == WellnessStatus.MISSING_WORN_NO_SIGNAL
        assert "sentinel" in stress.quality["notes"][0]
        # The sibling field on the same payload is unaffected.
        rhr = next(o for o in obs if o.metric == WellnessMetric.RESTING_HR)
        assert rhr.value == 44.0
        assert rhr.status == WellnessStatus.OBSERVED

    # A real score — including a genuine 0 — is still observed.
    for real in (0, 27):
        obs = extract_observations(date(2026, 7, 1), _summary_bundle({"averageStressLevel": real}))
        stress = next(o for o in obs if o.metric == WellnessMetric.STRESS_SCORE)
        assert stress.value == float(real)
        assert stress.status == WellnessStatus.OBSERVED


def test_extract_endurance_score_endpoint_exception():
    boom = RawEndpointResult(outcome="exception")
    es = next(o for o in extract_observations(date(2026, 7, 1), _bundle(boom))
              if o.metric == WellnessMetric.ENDURANCE_SCORE)
    assert es.value is None
    assert es.status == WellnessStatus.MISSING_VENDOR_GAP


# ── a day off the wrist, and an HRV night with no readings list (bug hunt WP5) ──


def _drawer_day(sleep: dict | None, hrv: dict | None) -> dict[WellnessMetric, WellnessStatus]:
    """A watch left in a drawer: Garmin's user summary says the day has no wellness data, and the
    sleep and HRV endpoints answer with nothing in them (the census's not-worn shape)."""
    ok = lambda payload: RawEndpointResult(outcome="ok", payload=payload)  # noqa: E731
    bundle = RawBundle(
        user_summary=ok({"calendarDate": "2026-07-01", "includesWellnessData": False}),
        sleep_data=ok(sleep),
        hrv_data=ok(hrv),
        body_composition=ok({"dateWeightList": [], "totalAverage": {"weight": None}}),
        endurance_score=ok({}),
    )
    return {o.metric: o.status for o in extract_observations(date(2026, 7, 1), bundle)}


def test_a_day_off_the_wrist_reads_not_worn_for_sleep_and_hrv_too():
    """BH-56: resting HR, stress and Body Battery read `missing_device_not_worn` on such a day, but
    sleep and HRV read `missing_worn_no_signal` — "worn, no signal" — so half the published reason
    said the watch was worn and failed. Every empty sleep and HRV shape reads not worn now."""
    sleep_hrv = (
        WellnessMetric.OVERNIGHT_HRV, WellnessMetric.HRV_7DAY_AVG, WellnessMetric.SLEEP_DURATION,
        WellnessMetric.SLEEP_EFFICIENCY, WellnessMetric.SLEEP_SCORE,
    )
    for sleep, hrv in (
        ({"dailySleepDTO": {"sleepTimeSeconds": None}}, None),
        ({"dailySleepDTO": None}, {}),
        ({}, {"hrvSummary": None}),
        (None, {"hrvSummary": {"lastNightAvg": None, "weeklyAvg": None}}),
    ):
        statuses = _drawer_day(sleep, hrv)
        assert statuses[WellnessMetric.RESTING_HR] == WellnessStatus.MISSING_DEVICE_NOT_WORN
        for metric in sleep_hrv:
            if metric == WellnessMetric.HRV_7DAY_AVG and hrv and isinstance(hrv.get("hrvSummary"), dict):
                # A summary that exists without its weekly average is the source saying "no".
                assert statuses[metric] == WellnessStatus.NOT_AVAILABLE_IN_SOURCE
                continue
            assert statuses[metric] == WellnessStatus.MISSING_DEVICE_NOT_WORN, (metric, sleep, hrv)


def test_a_worn_day_with_no_sleep_record_still_reads_worn_no_signal():
    """The relabel needs the summary's own word: a day the summary counts as worn (or a summary
    that raised, so nothing is known) keeps the honest "worn, no signal" hole."""
    ok = lambda payload: RawEndpointResult(outcome="ok", payload=payload)  # noqa: E731
    for summary in (
        ok({"includesWellnessData": True, "restingHeartRate": 46}),
        RawEndpointResult(outcome="exception"),
    ):
        bundle = RawBundle(user_summary=summary, sleep_data=ok({}), hrv_data=ok({}),
                           body_composition=ok({}), endurance_score=ok({}))
        statuses = {o.metric: o.status for o in extract_observations(date(2026, 7, 1), bundle)}
        assert statuses[WellnessMetric.SLEEP_DURATION] == WellnessStatus.MISSING_WORN_NO_SIGNAL
        assert statuses[WellnessMetric.OVERNIGHT_HRV] == WellnessStatus.MISSING_WORN_NO_SIGNAL


def _overnight(hrv_payload: dict):
    bundle = _hrv_bundle(RawEndpointResult(outcome="ok", payload=hrv_payload))
    return next(o for o in extract_observations(date(2025, 11, 3), bundle) if o.metric == WellnessMetric.OVERNIGHT_HRV)


def test_an_hrv_night_without_its_readings_list_has_an_unknown_count_not_a_short_record():
    """BH-88: the backfilled nights carry `hrvSummary` and no `hrvReadings` key. The count read 0 and
    every such night was labelled "short overnight record (<30 readings)". Absent means unknown."""
    summary = {"calendarDate": "2025-11-03", "lastNightAvg": 58, "weeklyAvg": 55, "status": "BALANCED",
               "createTimeStamp": "2025-11-03T05:12:40.0"}
    night = _overnight({"hrvSummary": summary})
    assert (night.status, night.value) == (WellnessStatus.OBSERVED, 58.0)
    assert night.quality["hrv_reading_count"] is None
    assert night.quality["confidence"] == "unknown"
    assert not any("short" in note for note in night.quality.get("notes", []))

    # A readings list that is there and short is still a short record; a full one is high confidence.
    short = _overnight({"hrvSummary": summary, "hrvReadings": [{"hrvValue": 58}] * 12})
    assert short.quality["hrv_reading_count"] == 12 and short.quality["confidence"] == "low"
    assert "short overnight record" in short.quality["notes"][0]
    full = _overnight({"hrvSummary": summary, "hrvReadings": [{"hrvValue": 58}] * 96})
    assert full.quality == {"hrv_reading_count": 96, "hrv_status": "BALANCED", "confidence": "high"}
