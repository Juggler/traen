"""The empty-state sentence is ONE sentence, and the views actually say it.

Six dashboard builders had each written this line out privately. Five agreed;
``consistency.py`` had dropped the word "yet", so a window with no training
reported itself as one state in one panel and a different-sounding one in the
panel beside it. Nothing caught it, because no test in this suite asserted
an empty-state string — every assertion checked only that a takeaway was
non-empty, which the drifted copy passed.

So the wording is pinned here rather than left to the builders, and the pin is
on the shared helper AND on a real payload: a shared helper nobody calls would
drift back just as quietly.
"""
from __future__ import annotations

from datetime import date, datetime

from traen.db.session import open_session
from traen.pages.dashboard import build_dashboard_snapshot
from traen.pages.dashboard._text import no_data, no_plan

#: The cards that wait for data, and the metric each names when its window is empty.
_DATA_EMPTY = {
    "cons.heatmap": "training load",
    "int.weekly": "zone",
    "vol.year_over_year": "volume",
    "perf.threshold_history": "threshold",
    "perf.best_efforts": "peak effort",
    "perf.efficiency": "efficiency factor",
    "well.hrv": "HRV",
    "well.rhr": "resting HR",
    "well.sleep": "sleep",
    "well.weight": "weight",
}

#: The plan-reading card and the label it names when there is no plan behind it.
_PLAN_EMPTY = {"plan.completion": "plan completion"}


def test_the_shared_empty_state_wording():
    """The exact sentence, spelled out — this is athlete-facing copy."""
    assert no_data("streaks") == "No streaks data yet in this window."
    assert no_data("training load") == "No training load data yet in this window."


def _empty_snapshot():
    with open_session() as s:
        return build_dashboard_snapshot(
            s,
            as_of=date(2026, 6, 15),
            generated_at=datetime(2026, 6, 15, 12, 0),
        )


def test_the_cards_use_the_shared_wording_on_an_empty_window():
    """The regression for the drift: these said "data in this window"."""
    snap = _empty_snapshot()
    for view_id, metric in _DATA_EMPTY.items():
        (only,) = snap.views[view_id].options
        assert only.takeaway == no_data(metric), view_id
        assert only.plot is None, view_id


def test_a_missing_plan_keeps_its_own_sentence():
    """An empty plan-reading panel is a missing PLAN, not missing data.

    Pinned because it reads like a duplicate of ``no_data`` and is not: the two
    sentences answer different questions, and a later consolidation that flattened
    them would tell an athlete with no plan to wait for data that is never coming.
    """
    assert no_plan("plan completion") == (
        "No plan completion yet — build or update your plan to fill it."
    )
    snap = _empty_snapshot()
    for view_id, label in _PLAN_EMPTY.items():
        (only,) = snap.views[view_id].options
        assert only.takeaway == no_plan(label), view_id
