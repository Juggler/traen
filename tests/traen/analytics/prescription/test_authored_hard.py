"""WORKLOG D255 (E-S247): hard work authored by RPE is hard.

An ``approximate`` (RPE-authored) session is structure-hard when its work bouts authored at RPE 7
or more (a range read at its midpoint) total 10 min or more. Warm-up, cool-down and recovery bouts
never count, and the rule reads the author's rating, not the RPE table's reading of it.
"""

from __future__ import annotations

import pytest

from tests.traen.analytics.prescription.builders import cooldown, rep, rest, seg, session, warmup
from traen.analytics.prescription.analysis import analyse_session


def _read(s):
    a = analyse_session(s, {"threshold_speed": 4.0, "ftp": 250.0, "css": 1.2}, {})
    assert a.resolution == "approximate"
    return a


@pytest.mark.parametrize(("name", "built", "hard"), [
    ("swim 4 x 5 min at RPE 7", session("swim", "aerobic_endurance", rep(4, seg(min_=5, rpe=7), rest(min_=1))),
     True),
    ("run 2 x 4 min at RPE 8", session("run", "easy", warmup(15), rep(2, seg(min_=4, rpe=8), rest(min_=2)),
                                       cooldown(10)), False),
    ("ride 20 min at RPE 6-7", session("bike", "endurance", warmup(), seg(min_=20, rpe=(6, 7)), cooldown()),
     False),
    ("run 60 min at RPE 7-8", session("run", "long", seg(min_=60, rpe=(7, 8))), True),
    ("ride, warm-up at RPE 7", session("bike", "endurance", seg(min_=15, rpe=7, intent="warmup"),
                                       seg(min_=45, rpe=3), cooldown()), False),
    ("swim 6 x 400 m at RPE 4-5", session("swim", "aerobic_endurance", rep(6, seg(m=400, rpe=(4, 5)), rest(sec=30))),
     False),
])
def test_work_authored_at_7_or_more_for_10_min_is_hard(name, built, hard):
    a = _read(built)
    assert a.structure_hard is hard, name
    assert (a.effective_intensity == "hard") is hard, name
    if not hard:
        assert a.effective_by == "label", name


@pytest.mark.parametrize(("seconds", "hard"), [(300, True), (295, False)])
def test_the_10_minute_bar_at_rpe_7(seconds, hard):
    """The boundary: 2 x 5 min at RPE 7 is 10 min, hard; 2 x 4:55 is 9:50, not."""
    a = _read(session("run", "easy", warmup(15), rep(2, seg(sec=seconds, rpe=7), rest(min_=2)), cooldown(10)))
    assert (a.structure_hard, a.effective_intensity) == ((True, "hard") if hard else (False, "easy"))


def test_a_hard_label_with_hard_authored_work_is_hard_by_both():
    a = _read(session("bike", "vo2max", warmup(), rep(5, seg(min_=3, rpe=9), rest(min_=3)), cooldown()))
    assert (a.effective_intensity, a.effective_by) == ("hard", "both")
    assert a.structure_hard_reason == "15 min of work authored at RPE 7 or more"
