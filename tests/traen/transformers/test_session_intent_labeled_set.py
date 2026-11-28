"""Regression test against the human-labelled run classification fixture.

50 real runs (one athlete: threshold pace 3.922 m/s, LTHR 173) were labelled by
physiology-aware analysts working from split/zone data only. The FIT streams are
not checked in — they live in the athlete's production archive — so each run is
REBUILT from its packet's splits: every split becomes ``duration_seconds`` samples
at ``distance / duration`` (the ``avg_pace`` string when the split has no
distance) carrying the split's average HR, and the laps are the splits with their
own trigger. Lap-quantised, so a stochastic run looks smoother than it was and a
manual-lap interval session looks exactly as it was: good enough to hold the
composite (``intent_knn.classify_session_knn``) to a floor, and it runs everywhere
with nothing but ``tests/traen/transformers/fixtures/run_classification/``.

Until 2026-09-02 this test read the streams from a SQLite ``local_dev.db`` that
exists on no box and in no CI job, so it skipped everywhere and guarded nothing.

``tests/traen/transformers/fixtures/run_classification/fixture.json`` IS the label set — the
one authoritative copy, and what ``MIN_PRIMARY_AGREEMENT`` below is measured
against. Its ``labels`` key holds each run's ``primary``/``secondary``/
``structure``/``confidence`` and the analyst's ``reasoning``; the two
``classifier_outputs`` keys beside it are the machine's answers before and
after the 2026-04-06 trivial-bout fix, kept as the record of what the floor
was bought with. A re-labelling edits ``labels`` here and nowhere else.

The same labels also existed as 50 per-run ``label_<id>.json`` files plus
``_classifier_labels.json`` and ``_manifest.json`` — the analysts' working shape,
read by nothing, deleted 2026-09-06 (#301) once every field in them was verified
present here. Ground truth in two shapes, one of them unread, is a drift hazard
with no upside.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from traen.enums import SportType
from traen.transformers import garmin
from traen.transformers.domain_classifier import classify_session
from traen.transformers.fit_parser import FitData, FitLap, FitRecord, FitSession
from traen.transformers.garmin import GarminTransformer

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURE_DIR = REPO_ROOT / "tests" / "traen" / "transformers" / "fixtures" / "run_classification"
FIXTURE_PATH = FIXTURE_DIR / "fixture.json"

# Minimum primary-label agreement against the labelled set, per instrument. The
# physiology-aware human labels are the ground truth; these are regression
# guards, not perfection targets, each ONE RUN below its measured rate.
#
# Measured 2026-09-29 (session stimulus W4a) on the rebuilt streams:
#
#   instrument                                   before W4a   with W4a
#   band reader alone (bands own every label)    33/50        44/50
#   composite (intent_knn.classify_session_knn)  40/50        41/50
#
# W4a gave the band reader each sport's one intensity table (traen/intensity_domains.py)
# in place of one generic ratio table, and dropped the HR-drift condition from the
# recovery rule. The served label is still the COMPOSITE: the k-NN owns the
# continuous runs, so the recovery fix mostly does not reach them (its misses are
# 5 recovery -> endurance, 4 of them k-NN verdicts). Whether the k-NN stays is W4d's
# ruling, on W4c's measurement of both instruments per sport; `bands_alone` below is
# how that measurement runs.
#
# Re-measured 2026-10-03 with the vo2max effort rule (domain_classifier.
# VO2MAX_MAX_EFFORT_MINUTES, the owner's A2 fix): band reader alone 44/50, composite
# 41/50, both unchanged. This set is the rule's out-of-sample check: the 8-min cut was
# taken from the physiology, never tuned here. One band-reader verdict moved:
# 33c812bcca0f (labelled vo2max: three back-to-back 1-km auto laps at 1.11-1.18 of
# threshold speed, one unbroken 11-min effort in the rebuilt stream) read mixed and
# now reads endurance; both miss.
#
# The rate of every ownership-gate variant measured
# before W4a is in intent_knn's module docstring; re-measure here whenever the gate,
# the band table or the reference set change.
MIN_PRIMARY_AGREEMENT = 0.80
MIN_BANDS_AGREEMENT = 0.86

# Activities the classifier MUST get right (load-bearing, hand-picked):
#   43c61847ebcb — 8 reps of ~45s at 105–128% of LT2 pace, the canonical
#                  short-rep VO2max session that exposed the trivial-bout
#                  gate bug. If this regresses, Bug A is back.
HARD_CASES = {
    "43c61847ebcb": "vo2max",
}

# The run zone sets the labellers reasoned with (Friel run HR / pace fractions,
# matching zone_defaults.py). Only the run sets: the transformer selects per sport.
_RUN_PACE_ZONES = [
    {"name": "Z1", "lower": 0.0, "upper": 0.78},
    {"name": "Z2", "lower": 0.78, "upper": 0.88},
    {"name": "Z3", "lower": 0.88, "upper": 0.94},
    {"name": "Z4", "lower": 0.94, "upper": 1.01},
    {"name": "Z5a", "lower": 1.01, "upper": 1.03},
    {"name": "Z5b", "lower": 1.03, "upper": 1.11},
    {"name": "Z5c", "lower": 1.11, "upper": None},
]
_RUN_HR_ZONES = [
    {"name": "Z1", "lower": 0.0, "upper": 0.85},
    {"name": "Z2", "lower": 0.85, "upper": 0.90},
    {"name": "Z3", "lower": 0.90, "upper": 0.95},
    {"name": "Z4", "lower": 0.95, "upper": 1.00},
    {"name": "Z5a", "lower": 1.00, "upper": 1.03},
    {"name": "Z5b", "lower": 1.03, "upper": 1.06},
    {"name": "Z5c", "lower": 1.06, "upper": None},
]

_T0 = datetime(2026, 1, 1, 8, 0, 0, tzinfo=UTC)


def load_labels() -> dict[str, dict]:
    """``{activity_result_id: label}`` from fixture.json — the human ground truth."""
    assert FIXTURE_PATH.exists(), f"labelled fixture missing: {FIXTURE_PATH}"
    labels = json.loads(FIXTURE_PATH.read_text())["labels"]
    assert labels, "fixture has no labels"
    return labels


def load_packet(activity_id: str) -> dict:
    """The split/zone packet the labellers saw for one activity."""
    path = FIXTURE_DIR / f"packet_{activity_id[:12]}.json"
    assert path.exists(), f"packet missing for {activity_id}: {path}"
    return json.loads(path.read_text())


def _pace_to_speed(pace: str | None) -> float | None:
    if not pace or ":" not in pace:
        return None
    minutes, seconds = pace.split(":")[:2]
    sec_per_km = int(minutes) * 60 + int(seconds)
    return 1000.0 / sec_per_km if sec_per_km > 0 else None


def rebuild_fit(packet: dict) -> FitData:
    """Second-by-second stream + laps rebuilt from the packet's splits (module docstring)."""
    records: list[FitRecord] = []
    laps: list[FitLap] = []
    offset = 0
    total_distance = 0.0
    for split in packet["splits"]:
        duration = int(split["duration_seconds"])
        distance = split.get("distance_meters")
        speed = (distance / duration) if (distance and duration > 0) else _pace_to_speed(split.get("avg_pace"))
        speed = speed or 0.0
        total_distance += distance or speed * duration
        for second in range(duration):
            records.append(
                FitRecord(
                    timestamp=_T0 + timedelta(seconds=offset + second),
                    hr=split.get("avg_hr"),
                    power=None,
                    speed=round(speed, 3),
                    cadence=split.get("avg_cadence"),
                    position=None,
                    altitude=None,
                )
            )
        laps.append(
            FitLap(
                start=_T0 + timedelta(seconds=offset),
                duration_s=duration,
                distance_m=distance,
                avg_hr=split.get("avg_hr"),
                max_hr=split.get("max_hr"),
                avg_power=None,
                avg_cadence=split.get("avg_cadence"),
                trigger=split.get("lap_trigger") or "unknown",
            )
        )
        offset += duration
    session = FitSession(sport="running", total_time_s=offset, total_distance_m=total_distance)
    return FitData(records=records, laps=laps, session=session)


def _bands_own_every_label(_feature_vec, _sport, *, bout_result, **inputs):
    """The band reader alone: the composite's own inputs, with the bands owning every label."""
    inputs.pop("k", None)
    return classify_session(bout_result, **inputs)


def compute_intent(packet: dict, *, bands_alone: bool = False) -> dict:
    """Run the real transformer over the rebuilt run and return its ``session_intent``.

    ``bands_alone`` swaps the served composite (``intent_knn.classify_session_knn``) for
    the band reader alone on exactly the same inputs — the instrument session stimulus
    W4a measures, and the one W4c compares the composite against.
    """
    if bands_alone:
        with mock.patch.object(garmin, "classify_session_knn", _bands_own_every_label):
            return compute_intent(packet)
    thresholds = packet["athlete_thresholds"]
    metrics = {
        "threshold_speed": thresholds["threshold_speed_mps"],
        "lthr_run": thresholds["lthr_run"],
        "resting_hr": thresholds["resting_hr"],
        "max_hr": thresholds.get("max_hr"),
    }
    zone_sets = [
        SimpleNamespace(
            sport="run",
            metric_type="pace",
            threshold_value=thresholds["threshold_speed_mps"],
            threshold_unit="m_per_sec",
            zones=_RUN_PACE_ZONES,
        ),
        SimpleNamespace(
            sport="run",
            metric_type="heart_rate",
            threshold_value=thresholds["lthr_run"],
            threshold_unit="bpm",
            zones=_RUN_HR_ZONES,
        ),
    ]
    fit = rebuild_fit(packet)
    summary = packet["summary"]
    duration_s = len(fit.records)
    normalized = {
        "activity_type": SportType.RUN,
        "duration_minutes": max(1, round(duration_s / 60)),
        "duration_seconds": float(duration_s),
        "avg_hr": summary.get("avg_hr"),
        "max_hr": summary.get("max_hr_seen"),
        "distance_km": summary.get("distance_km"),
        "avg_power": None,
        "avg_pace": summary.get("avg_pace_per_km"),
        "conditions": None,
    }
    computed = GarminTransformer().compute(normalized, metrics, fit, zone_sets=zone_sets)
    return computed["session_intent"] or {}


def classify_labelled_set(*, bands_alone: bool = False) -> dict[str, tuple[str, dict]]:
    """``{activity_id: (human_primary, session_intent)}`` for every labelled run."""
    return {
        aid: (label["primary"], compute_intent(load_packet(aid), bands_alone=bands_alone))
        for aid, label in load_labels().items()
    }


@pytest.fixture(scope="module")
def classified() -> dict[str, tuple[str, dict]]:
    return classify_labelled_set()


@pytest.fixture(scope="module")
def classified_by_bands() -> dict[str, tuple[str, dict]]:
    return classify_labelled_set(bands_alone=True)


def _agreement(classified: dict[str, tuple[str, dict]]) -> tuple[int, list[str]]:
    agree = sum(1 for human, intent in classified.values() if intent.get("primary") == human)
    mismatches = [
        f"  {aid[:12]}  human={human:12s}  clf={intent.get('primary', '?'):12s}  "
        f"source={intent.get('label_source', '?')}"
        for aid, (human, intent) in classified.items()
        if intent.get("primary") != human
    ]
    return agree, mismatches


def test_band_reader_alone_agreement(classified_by_bands):
    """Session stimulus W4a: the band reader alone, on the one intensity table with the
    recovery rule's drift condition gone, holds its measured rate (at least 43/50, the
    doc's bar) — the floor sits one run below it."""
    total = len(classified_by_bands)
    agree, mismatches = _agreement(classified_by_bands)
    assert agree / total >= MIN_BANDS_AGREEMENT, (
        f"band reader alone {agree}/{total} = {agree / total:.0%} below {MIN_BANDS_AGREEMENT:.0%}\n"
        "mismatches:\n" + "\n".join(mismatches)
    )


def test_overall_primary_agreement(classified):
    """Aggregate guard: the served composite's primary-label agreement against the human set."""
    total = len(classified)
    agree, mismatches = _agreement(classified)
    rate = agree / total
    assert rate >= MIN_PRIMARY_AGREEMENT, (
        f"primary agreement {agree}/{total} = {rate:.0%} below threshold {MIN_PRIMARY_AGREEMENT:.0%}\n"
        "mismatches:\n" + "\n".join(mismatches)
    )


def test_both_instruments_are_reported(classified, classified_by_bands, record_property):
    """The composite's result is still reported beside the band reader's (W4a's criterion):
    both rates land in the test report, for W4c to compare on the new labelled sets."""
    composite, _ = _agreement(classified)
    bands, _ = _agreement(classified_by_bands)
    record_property("composite_agreement", f"{composite}/{len(classified)}")
    record_property("band_reader_agreement", f"{bands}/{len(classified_by_bands)}")
    print(f"labelled runs: composite {composite}/50, band reader alone {bands}/50")
    assert len(classified) == len(classified_by_bands) == 50


@pytest.mark.parametrize("instrument", ["composite", "bands"])
@pytest.mark.parametrize("short_id, expected_primary", list(HARD_CASES.items()))
def test_hard_case(classified, classified_by_bands, instrument, short_id, expected_primary):
    """Hand-picked load-bearing cases that must classify correctly, on both instruments."""
    labelled = classified if instrument == "composite" else classified_by_bands
    matches = [aid for aid in labelled if aid.startswith(short_id)]
    assert matches, f"hard case {short_id} not in labelled set"
    _human, intent = labelled[matches[0]]
    assert intent.get("primary") == expected_primary, (
        f"{short_id}: expected {expected_primary}, got {intent.get('primary')} "
        f"(label_source={intent.get('label_source')}, "
        f"intensity_band_summary={intent.get('intensity_band_summary')})"
    )


def test_no_unclassified_for_runs_with_data(classified):
    """Runs with split/stream data should never end up in 'unclassified'.

    The unclassified bucket should be reserved for activities with truly
    insufficient data, not used as a dumping ground for easy aerobic runs
    where no above-LT1 work was found.
    """
    unclassified = [
        f"  {aid[:12]} (human said {human})"
        for aid, (human, intent) in classified.items()
        if intent.get("primary") == "unclassified"
    ]
    assert not unclassified, "classifier emitted 'unclassified' for runs with full data:\n" + "\n".join(unclassified)
