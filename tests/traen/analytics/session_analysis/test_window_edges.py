"""A point read at a window's edge reads the window's own edge bin (round 2 item 18, T5; E-S144).

A segment's samples are the stored bins whose centre lies inside it (``windows.bins_in``). An
instant reads the one of those bins containing it, else the window's edge bin: never a bin of the
whole series, which can belong to the next rep. So ``value_at`` at the segment's length reads its
last bin, an instant before its first own bin reads that bin, and HRR60 at a 60 s rest's end (or
up to 2 s past it: a prescribed 60 s rest recorded as 59 s) reads the rest's last bin, with
``at_s`` the bin's true centre. Before, each of these read ``outside_window`` or ``no_samples``.

Built in memory on 5 s bins: rep 1 at ``[0, 100)``, the rest from 100 s, rep 2 after it. HR in
bin ``b`` is ``200 - b`` (rep 1 ends on 181 at bin 19), except bin 32, ``[160, 165)``, which holds
250: a value only the next rep's first bin carries, so a read of it is visible.
"""

from __future__ import annotations

import datetime as dt

from traen.analytics.session_analysis.recovery import HRR_AFTER_S, build_recovery
from traen.analytics.session_analysis.stats import compute_stat
from traen.analytics.session_analysis.subject import SessionSubject
from traen.analytics.session_analysis.windows import samples_in
from traen.analytics.streams import StreamRead
from traen.db.models import ActivityResult, RawActivity
from traen.enums import SportType
from traen.schemas.session_analysis import Alignment, Segment, SessionStructure
from traen.schemas.stat_vocabulary import StatSpec
from traen.schemas.streams import StreamPayload, stream_coverage

STEP = 5
BINS = 60
TOTAL = STEP * BINS
HR = [250.0 if b == 32 else float(200 - b) for b in range(BINS)]
PAYLOAD = StreamPayload(step_s=STEP, channels={"hr": HR})
COVERAGE = stream_coverage(PAYLOAD, hr_source=None)


def _segment(segment_id: str, kind: str, start_s: int, end_s: int) -> Segment:
    return Segment(id=segment_id, kind=kind, index=int(segment_id.split(":")[1]), start_s=start_s, end_s=end_s,
                   duration_s=end_s - start_s, source="bout" if kind == "rep" else "recovery")


def _structure(rest_start: int, rest_end: int) -> SessionStructure:
    return SessionStructure(
        activity_key="edge-ride", date="2026-10-14", sport="bike", total_s=TOTAL,
        alignment=Alignment(basis="bouts_only", applicable=False, anchors_as_of="2026-10-14"),
        segments=[_segment("rep:1", "rep", 0, rest_start), _segment("rest:1", "rest", rest_start, rest_end),
                  _segment("rep:2", "rep", rest_end, TOTAL)],
        coverage=COVERAGE,
    )


def _subject() -> SessionSubject:
    return SessionSubject(
        activity=ActivityResult(sport_type=SportType.BIKE, duration_minutes=TOTAL // 60),
        raw=RawActivity(provider="garmin", provider_activity_id="edge-ride"), activity_key="edge-ride",
        day=dt.date(2026, 10, 14), iso_week="2026-W42", stream=StreamRead(payload=PAYLOAD, coverage=COVERAGE),
        coverage=COVERAGE, laps=[], lengths=[], summary=None, entry=None, planned=None, session_revision=None,
        general_info={}, all_planned=[], adherence=None, adherence_failed=None, profile={}, zone_sets={},
    )


def _hrr(rest_start: int, rest_end: int) -> dict:
    recovery = build_recovery(_subject(), _structure(rest_start, rest_end), rest_segment="rest:1")
    assert recovery.rep_end.value == 181.0
    return {d.after_s: (d.status, d.at_s, d.value, d.drop) for d in recovery.hrr}


def _value_at(start_s: int, end_s: int, t_s: int):
    return compute_stat(StatSpec(stat="value_at", t_s=t_s), samples_in(PAYLOAD, "hr", start_s, end_s), segment=None,
                        channel="hr", start_s=start_s, end_s=end_s, step_s=STEP, carried=True)


def test_hrr60_at_a_60_s_rests_end_reads_its_last_bin():
    """Rest ``[100, 160)``: 60 s in is its end, inside it; the last bin is ``[155, 160)``."""
    assert _hrr(100, 160)[60] == ("ok", 57.5, 169.0, 12.0)


def test_an_instant_past_the_rests_last_bin_never_reads_the_next_reps():
    """Rest ``[100, 162)``: 160 s lies in bin 32, whose centre (162.5) is rep 2's. The read takes the
    rest's last bin (169), never the 250 bin 32 holds."""
    hrr = _hrr(100, 162)
    assert hrr[60] == ("ok", 57.5, 169.0, 12.0)
    assert all(value != 250.0 for _status, _at, value, _drop in hrr.values())


def test_a_120_s_rest_yields_hrr120():
    hrr = _hrr(100, 220)
    assert hrr[120] == ("ok", 117.5, 157.0, 24.0)
    assert [hrr[a][0] for a in HRR_AFTER_S] == ["ok", "ok", "ok"]


def test_a_prescribed_60_s_rest_recorded_as_59_s_yields_hrr60():
    """Rest ``[100, 159)``: 60 s in is 1 s past its end, inside the 2 s grace; at_s is the bin's
    true centre, not 60."""
    assert _hrr(100, 159)[60] == ("ok", 57.5, 169.0, 12.0)


def test_an_instant_more_than_2_s_past_a_rests_end_is_outside_it():
    assert _hrr(100, 157)[60] == ("outside_window", None, None, None)


def test_value_at_zero_on_an_off_grid_segment_reads_its_first_own_bin():
    """Segment ``[103, 163)``: bin 20's centre (102.5) is outside it, so its first bin is ``[105, 110)``
    (bin 21, 179)."""
    read = _value_at(103, 163, 0)
    assert (read.status, read.value, read.n) == ("ok", 179.0, 1)


def test_value_at_the_segments_length_reads_its_last_bin_and_past_it_is_outside():
    """Segment ``[100, 162)``: t_s 62 is its end and reads its last bin, 169, never bin 32's 250;
    t_s 63 lies past it."""
    at_end = _value_at(100, 162, 62)
    assert (at_end.status, at_end.value) == ("ok", 169.0)
    assert _value_at(100, 162, 63).status == "outside_window"
