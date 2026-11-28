"""Column-pruning helper for whole-history ActivityResult reads.

Verbatim per-activity JSON blobs that no whole-history consumer reads — only
the single-activity detail path (which runs its own SELECT) needs them.
Deferring keeps the full-history snapshot/load reads to the scalar columns; an
unexpected access still lazy-loads (the session is open), so a future consumer
degrades to one extra query instead of breaking.
"""

from __future__ import annotations

from sqlalchemy.orm import defer

from traen.db.models import ActivityResult

HEAVY_ACTIVITY_COLUMNS = (
    ActivityResult.interval_analysis,
    ActivityResult.weather,
    ActivityResult.conditions,
    ActivityResult.garmin_hr_zones,
    ActivityResult.garmin_power_zones,
    ActivityResult.split_summaries,
)


def defer_heavy_activity_columns() -> list:
    """Query options deferring the blob columns above."""
    return [defer(col) for col in HEAVY_ACTIVITY_COLUMNS]
