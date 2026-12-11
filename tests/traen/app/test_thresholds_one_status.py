"""``query_training_data``'s thresholds table and ``thresholds`` name one value and one status per anchor
(WORKLOG D248).

The threshold surface of ``tests/traen/threshold_fixtures.py`` (a stale FTP test, a provisional bare LTHR, the
rest current) plus a bare FTP the athlete said three days ago: the targeting pass selects that number and does
not stand behind it, while the best evidence on record is the stale test. ``thresholds`` names the test, stale,
and the bare number beside it; the snapshot used to name the bare number as the selection.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine

from tests.traen import threshold_fixtures as fx
from tests.traen.candidate_fixtures import add_candidate
from traen.db.context import use_athlete
from traen.db.models import AnchorId, AnchorSport, CandidateSourceType, ProtocolQuality
from traen.db.session import open_session

SUBJECT = "thresholds-one-status@example.invalid"


@pytest.fixture
def athlete():
    athlete = fx.seed(SUBJECT)
    with time_machine.travel(fx.CLOCK, tick=False), use_athlete(athlete), open_session() as s:
        add_candidate(
            s, AnchorSport.CYCLING, AnchorId.FTP, 270.0, "W", fx.TODAY - dt.timedelta(days=3),
            source_type=CandidateSourceType.MANUAL_ENTRY, protocol_quality=ProtocolQuality.UNKNOWN,
            derivation_method="test fixture", evidence_ref={"declared_via": "test_fixture"},
        )
        s.commit()
    return athlete


def test_the_snapshot_names_what_thresholds_names(athlete):
    named = {
        row["anchor_id"]: (row["value"], row["status"])
        for row in fx.mcp(SUBJECT, "thresholds")["anchors"]
    }
    out = fx.mcp(SUBJECT, "query_training_data",
                 sql="SELECT anchor, value, status FROM thresholds WHERE valid_to IS NULL ORDER BY anchor")
    today = {anchor: (value, status) for anchor, value, status in out["rows"]}
    assert today["ftp"] == (250.0, "stale")
    assert today["lthr_run"][1] == "provisional"
    assert set(today) == set(named)
    for anchor, (value, status) in today.items():
        assert status == named[anchor][1], anchor
        assert value == pytest.approx(named[anchor][0], abs=0.01), anchor


def test_the_dictionary_names_the_status_column(athlete):
    out = fx.mcp(SUBJECT, "query_training_data",
                 sql="SELECT column_name, allowed_values FROM data_dictionary WHERE table_name = 'thresholds' "
                     "AND column_name IN ('status', 'selection')")
    assert out["rows"] == [["status", "current, stale, provisional"]]
