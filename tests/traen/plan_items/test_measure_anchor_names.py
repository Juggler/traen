"""An item's threshold measure speaks the tool boundary's anchor names (the toolkit evaluation's
"one anchor vocabulary", held for the published surface by ``test_toolkit_threshold_surface``).

``thresholds`` and ``declare_threshold`` say ``lthr_bike``; a measure copied from either must be
one the item write takes, and what the write, the brief and the Plan page print must say it too.
The pipeline's name is refused, as ``declare_threshold`` refuses it.
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from typing import get_args

import pytest

from traen.analytics import plan_measures as pm
from traen.analytics.threshold_state.vocabulary import ANCHOR_NAMES, AnchorName
from traen.db.models import AnchorId
from traen.pages.dashboard import item_measures
from traen.schemas.plan_items import ThresholdMeasure

DAY = dt.date(2026, 11, 25)
RENAMED = sorted(name for anchor, name in ANCHOR_NAMES.items() if name != anchor.value)


@pytest.mark.parametrize("name", get_args(AnchorName))
def test_a_threshold_measure_takes_every_published_name(name):
    assert ThresholdMeasure(measure="threshold", anchor=name).anchor == name


@pytest.mark.parametrize("anchor", [a for a, name in ANCHOR_NAMES.items() if name != a.value], ids=str)
def test_it_refuses_the_pipelines_name(anchor):
    with pytest.raises(ValueError):
        ThresholdMeasure(measure="threshold", anchor=anchor.value)


@pytest.mark.parametrize("name", RENAMED)
def test_the_printed_value_names_the_anchor_as_published(db_session, name):
    value = pm.print_threshold(db_session, ThresholdMeasure(measure="threshold", anchor=name), on=DAY)
    assert value.anchor == name and name in (value.missing or name)


def test_the_screens_label_and_reads_every_published_name(db_session, monkeypatch):
    assert set(item_measures.ANCHOR_LABELS) == set(get_args(AnchorName))
    selected = SimpleNamespace(value=1.0, display_value="165", display_unit="bpm", source_date=DAY)
    monkeypatch.setattr(
        "traen.analytics.threshold_state.status.anchor_statuses",
        lambda *args, **kwargs: {AnchorId.LTHR_CYCLING: SimpleNamespace(anchor=selected)},
    )
    assert item_measures.Thresholds(db_session, DAY).get("lthr_bike") == ("165 bpm", DAY)
