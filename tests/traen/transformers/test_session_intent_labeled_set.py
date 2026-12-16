"""Regression test against the human-labelled run classification fixture.

50 runs of one athlete were labelled by physiology-aware analysts working from
split/zone data only. The packets hold invented values, not the recorded runs
(2026-12-16; the repository is public, ``AGENTS.md``): every split keeps its
duration and its speed's and heart rate's ratio to the athlete's thresholds (an
invented 3.80 m/s and LTHR 166), within noise that leaves every run's verdict
(primary, secondary, structure, label source) as the band reader gave it on the
recorded splits, so the labels still hold. Distances follow the speeds, so a 1-km
auto lap reads about 970 m; the reasoning keeps the laps' names. A packet holds
only what the rebuild below reads.

Each run is REBUILT from its packet's splits: every split becomes
``duration_seconds`` samples at ``distance / duration`` (the ``avg_pace`` string
when the split has no distance) carrying the split's average HR, and the laps are
the splits with their own trigger. Lap-quantised, so a stochastic run looks
smoother than it was and a manual-lap interval session looks exactly as it was:
good enough to hold the band reader (``domain_classifier.classify_session``, which
labels every stream-backed session) to a floor, and it runs everywhere with
nothing but ``tests/traen/transformers/fixtures/run_classification/``.

``tests/traen/transformers/fixtures/run_classification/fixture.json`` IS the label set — the
one authoritative copy, and what ``MIN_BANDS_AGREEMENT`` below is measured
against. Its ``labels`` key holds each run's ``primary``/``secondary``/
``structure``/``confidence`` and the analyst's ``reasoning``, its numbers those
of the invented packets. A re-labelling edits ``labels`` here and nowhere else.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from traen.enums import SportType
from traen.transformers.fit_parser import FitData, FitLap, FitRecord, FitSession
from traen.transformers.garmin import GarminTransformer

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURE_DIR = REPO_ROOT / "tests" / "traen" / "transformers" / "fixtures" / "run_classification"
FIXTURE_PATH = FIXTURE_DIR / "fixture.json"

# Minimum primary-label agreement against the labelled set. The physiology-aware
# human labels are the ground truth; this is a regression guard, not a perfection
# target, ONE RUN below the measured rate.
#
# Measured 2026-09-29 (session stimulus W4a) on the rebuilt streams: the band reader
# read 33/50 before W4a and 44/50 with it. W4a gave it each sport's one intensity table
# (traen/intensity_domains.py) in place of one generic ratio table, and dropped the
# HR-drift condition from the recovery rule. The label then served was a composite in
# which an archetype k-NN owned the steady runs: 40/50 before W4a, 41/50 with it. W4d
# (2026-11-29) removed the k-NN, so the band reader's rate is the served one.
#
# Re-measured 2026-10-03 with the vo2max effort rule (domain_classifier.
# VO2MAX_MAX_EFFORT_MINUTES, the owner's A2 fix): 44/50, unchanged. This set is the
# rule's out-of-sample check: the 8-min cut was taken from the physiology, never tuned
# here. One verdict moved: 33c812bcca0f (labelled vo2max: three back-to-back auto
# laps at 1.11-1.18 of threshold speed, one unbroken 11-min effort in the rebuilt
# stream) read mixed and now reads endurance; both miss.
#
# Re-measured 2026-12-16 on the invented packets (module docstring): 44/50, the same six
# misses, every run's verdict as on the recorded splits.
#
# The composite's ownership-gate variants measured before W4a are recorded at
# bout_detector.STRUCTURED_MIN_REST_FRACTION; re-measure here whenever the bout
# detector or the band table change.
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
                    cadence=None,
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
                avg_cadence=None,
                trigger=split.get("lap_trigger") or "unknown",
            )
        )
        offset += duration
    session = FitSession(sport="running", total_time_s=offset, total_distance_m=total_distance)
    return FitData(records=records, laps=laps, session=session)


def compute_intent(packet: dict) -> dict:
    """Run the real transformer over the rebuilt run and return its ``session_intent``."""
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


def classify_labelled_set() -> dict[str, tuple[str, dict]]:
    """``{activity_id: (human_primary, session_intent)}`` for every labelled run."""
    return {aid: (label["primary"], compute_intent(load_packet(aid))) for aid, label in load_labels().items()}


@pytest.fixture(scope="module")
def classified() -> dict[str, tuple[str, dict]]:
    return classify_labelled_set()


def _agreement(classified: dict[str, tuple[str, dict]]) -> tuple[int, list[str]]:
    agree = sum(1 for human, intent in classified.values() if intent.get("primary") == human)
    mismatches = [
        f"  {aid[:12]}  human={human:12s}  clf={intent.get('primary', '?'):12s}  "
        f"source={intent.get('label_source', '?')}"
        for aid, (human, intent) in classified.items()
        if intent.get("primary") != human
    ]
    return agree, mismatches


def test_band_reader_agreement(classified):
    """Session stimulus W4a: the band reader, on the one intensity table with the recovery
    rule's drift condition gone, holds its measured rate (at least 43/50, the doc's bar) —
    the floor sits one run below it. Every label is the band reader's (W4d)."""
    total = len(classified)
    assert total == 50
    agree, mismatches = _agreement(classified)
    assert agree / total >= MIN_BANDS_AGREEMENT, (
        f"band reader {agree}/{total} = {agree / total:.0%} below {MIN_BANDS_AGREEMENT:.0%}\n"
        "mismatches:\n" + "\n".join(mismatches)
    )


def test_every_label_is_the_band_readers(classified):
    """No labelled run's label comes from anything but the band reader or its volume gate."""
    sources = {intent.get("label_source") for _human, intent in classified.values()}
    assert sources <= {"bands", "volume_gate"}, sources


@pytest.mark.parametrize("short_id, expected_primary", list(HARD_CASES.items()))
def test_hard_case(classified, short_id, expected_primary):
    """Hand-picked load-bearing cases that must classify correctly."""
    matches = [aid for aid in classified if aid.startswith(short_id)]
    assert matches, f"hard case {short_id} not in labelled set"
    _human, intent = classified[matches[0]]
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


#: The invented athlete every packet carries (module docstring). A packet exported again from the
#: recorded runs would carry the recorded thresholds and the fields the analysts saw beside these.
_INVENTED_THRESHOLDS = {"threshold_speed_mps": 3.80, "lthr_run": 166, "max_hr": 184, "resting_hr": 40}
_PACKET_SUMMARY_FIELDS = {"duration_minutes", "distance_km", "avg_hr", "max_hr_seen", "avg_pace_per_km"}
_PACKET_SPLIT_FIELDS = {
    "split_order", "duration_seconds", "distance_meters", "avg_hr", "max_hr", "avg_pace", "lap_trigger",
}


def test_packets_hold_the_invented_runs():
    """The repository is public, so no recorded run ships with it: every packet is the invented
    athlete's and holds only what the rebuild reads."""
    for aid in load_labels():
        packet = load_packet(aid)
        assert packet["athlete_thresholds"] == _INVENTED_THRESHOLDS, aid
        assert set(packet["summary"]) == _PACKET_SUMMARY_FIELDS, aid
        assert all(set(split) == _PACKET_SPLIT_FIELDS for split in packet["splits"]), aid
