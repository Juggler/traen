"""`benchmarks._classify_structure` reads work splits and nothing else (audit 2.12).

The title generator renders a repeat block as ``4x4 min`` — never ``4x4:00`` —
and always opens with the sport name, so the former title-regex fallback
(``re.match(r"\\d+x(\\d+):(\\d+)", summary)``) could not fire on any generated
title. The splits it would have stood in for are the same splits the title was
rendered from, so a row without them carries no interval structure anywhere.
"""

from __future__ import annotations

from traen.analytics.benchmarks import _classify_structure
from traen.db.models import ActivityResult, ActivitySplit
from traen.enums import SportType
from traen.transformers.base import SplitResult
from traen.transformers.title_generator import generate_title


def _four_by_four_min_run() -> list[SplitResult]:
    """10 min WU, 4 x 4 min with 2 min recoveries, 10 min CD — manual laps."""
    splits = [SplitResult(split_order=0, duration_seconds=600, split_type="warmup", lap_trigger="manual")]
    for rep in range(4):
        splits.append(
            SplitResult(
                split_order=len(splits), duration_seconds=240, avg_pace="4:00", split_type="work", lap_trigger="manual"
            )
        )
        if rep < 3:
            splits.append(
                SplitResult(split_order=len(splits), duration_seconds=120, split_type="recovery", lap_trigger="manual")
            )
    splits.append(
        SplitResult(split_order=len(splits), duration_seconds=600, split_type="cooldown", lap_trigger="manual")
    )
    return splits


def test_a_generated_title_carries_no_structure_the_splits_do_not():
    title = generate_title(
        sport_type=SportType.RUN,
        duration_minutes=40,
        splits=_four_by_four_min_run(),
        session_intent={"primary": "threshold", "structure": "long_intervals"},
    )
    assert title.startswith("Run:") and "4x4 min" in title, title

    # The title alone — the case the dead regex branch was written for.
    assert _classify_structure(ActivityResult(interval_summary=title, splits=[])) == "continuous"

    # The work splits the title was rendered from: 240 s medians are short intervals.
    persisted = [ActivitySplit(split_order=i, duration_seconds=240, split_type="work") for i in range(4)]
    assert _classify_structure(ActivityResult(interval_summary=title, splits=persisted)) == "interval_short"


def test_work_split_median_decides_short_versus_long():
    long_reps = [ActivitySplit(split_order=i, duration_seconds=480, split_type="work") for i in range(3)]
    assert _classify_structure(ActivityResult(splits=long_reps)) == "interval_long"

    # Untyped or non-work splits are not interval structure.
    untyped = [ActivitySplit(split_order=0, duration_seconds=1800, split_type=None)]
    assert _classify_structure(ActivityResult(splits=untyped)) == "continuous"
    recoveries = [ActivitySplit(split_order=0, duration_seconds=120, split_type="recovery")]
    assert _classify_structure(ActivityResult(splits=recoveries)) == "continuous"
