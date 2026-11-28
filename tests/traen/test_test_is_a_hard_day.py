"""A test is a hard day (the owner's review answer D4, 2026-10-03, on session stimulus phase 3).

A test (an FTP test, a CSS test, a threshold-pace test) is a maximal effort, and its
protocol wants the athlete rested, which is what hard-day spacing protects. So ``test`` is
in ``traen/plan/validation.py``'s hard sets for bike, run and swim: the audit's spacing
section and the quality count read it
as hard, and its effective intensity is hard by its type, whatever its structure reads.

Unchanged: key identity (a test was already key), and the key reasons stay truthful, so a
test reads "test" and never also "hard by structure"; the VO2max count (``VO2_TYPES``); the
compatibility table's "a test follows its protocol"; and ``plan_vocabulary``'s hard
workout types, which are the key-session intent (#227).
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.analytics.prescription.builders import cooldown, rep, rest, seg, session_dict, warmup, week_text
from tests.traen.dated_audit import audited_week, dated_audit
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.constants import VO2_TYPES
from traen.analytics.prescription.analysis import analyse_session
from traen.analytics.prescription.derive import derive_week, derived_intensity
from traen.plan.validation import (
    HARD_BY_SPORT,
    effective_intensity,
    is_hard_session,
    is_quality_session,
    session_intensity,
)
from traen.schemas.plan_vocabulary import WORKOUT_TYPE_TABLE, is_key_session, key_session_reasons

ISO = "2026-W28"
PREV = "2026-W27"


# ── the sessions ──────────────────────────────────────────────────────────────


def _test(sport: str, **kw) -> dict:
    """A test whose structure reads hard on its own: 20 min at the anchor (an FTP-style
    effort; a CSS-style swim), so the structure would make it hard even without D4."""
    return session_dict(sport, "test", warmup(), seg(min_=20, pct=100), cooldown(), **kw)


def _open_test(sport: str, **kw) -> dict:
    """A test whose effort the plan cannot read: one all-out step with no target, which is
    how a protocol-led test is often written. Before D4 its label said easy and its
    structure said nothing, so it was spaced as an easy day."""
    return session_dict(sport, "test", warmup(), seg(min_=20), cooldown(), **kw)


_HARD_NEIGHBOUR = {
    "bike": lambda **kw: session_dict("bike", "threshold", warmup(), rep(4, seg(min_=8, pct=100), rest(min_=4)),
                                      cooldown(), **kw),
    "run": lambda **kw: session_dict("run", "threshold", warmup(), rep(3, seg(min_=10, pct=100), rest(min_=3)),
                                     cooldown(), **kw),
    "swim": lambda **kw: session_dict("swim", "threshold_css", seg(m=400, pct=80, intent="warmup"),
                                      rep(5, seg(min_=6, pct=100), rest(sec=30)),
                                      seg(m=200, pct=80, intent="cooldown"), **kw),
}

SPORTS = ("bike", "run", "swim")


def _week(*sessions: dict, iso_week: str = ISO):
    return parse_week_text(week_text(*sessions, iso_week=iso_week))


def _published(week, prev_week=None):
    """The published audit (``plan_audit``) of ``week`` as a draft, ``prev_week`` on record."""
    return audited_week(dated_audit(week, evidence_date=dt.date(2026, 7, 1), prev_week=prev_week))


# ── the hard sets ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("sport", SPORTS)
def test_test_is_in_the_spacing_hard_set_and_the_vo2max_count_does_not_take_it(sport):
    assert "test" in HARD_BY_SPORT[sport]
    assert "test" not in VO2_TYPES[sport]
    assert WORKOUT_TYPE_TABLE[sport]["test"].compatible is None  # "a test follows its protocol"


@pytest.mark.parametrize("sport", SPORTS)
@pytest.mark.parametrize("build", [_test, _open_test])
def test_a_test_is_hard_by_its_type_whatever_its_structure_reads(sport, build):
    parsed = _week(build(sport, sid="s_d4test0001")).sessions[0]
    assert session_intensity(parsed) == "hard"
    assert is_hard_session(parsed) and is_quality_session(parsed)
    assert derived_intensity(parsed, {}, {}) == "hard"
    analysis = analyse_session(parsed, {}, {})
    assert analysis.effective_intensity == "hard"
    assert analysis.effective_by in ("label", "both")  # never "structure": the type makes it hard
    derived = derive_week(_week(build(sport, sid="s_d4test0001")), {}, {}).sessions[0]
    assert effective_intensity(derived) == "hard"


@pytest.mark.parametrize("sport", SPORTS)
@pytest.mark.parametrize("build", [_test, _open_test])
def test_the_published_audits_spacing_counts_a_test_as_a_hard_day(sport, build):
    """The same through ``plan_audit``: the test is one of the week's hard sessions, and a
    Sunday test is the hard session across the seam from a Monday hard one."""
    report = _published(_week(build(sport, sid="s_d4test0001", day="wed")))
    assert [h.session_id for h in report.spacing.hard_sessions] == ["s_d4test0001"]
    assert report.recovery.hard_count_by_sport == {sport: 1}

    prev = _week(build(sport, sid="s_d4test0002", day="sun", title="FTP test"), iso_week=PREV)
    report = _published(_week(_HARD_NEIGHBOUR[sport](sid="s_d4hard0002", day="mon")), prev_week=prev)
    hard = [(h.session_id, h.from_previous_week) for h in report.spacing.hard_sessions]
    assert hard == [("s_d4test0002", True), ("s_d4hard0002", False)]


# ── key identity and its reasons ──────────────────────────────────────────────


@pytest.mark.parametrize("sport", SPORTS)
@pytest.mark.parametrize("build", [_test, _open_test])
def test_a_tests_key_reason_reads_test_and_never_hard_by_structure(sport, build):
    derived = derive_week(_week(build(sport, sid="s_d4test0001", difficulty=5)), {}, {}).sessions[0]
    info = derived.prescription.general_info.model_dump()
    assert info["effective_intensity"] == "hard"
    assert is_key_session(sport, info)
    assert key_session_reasons(sport, info) == ["test"]
    # A genuine other reason still shows, in the rule's order.
    assert key_session_reasons(sport, {**info, "key_session": "FTP", "difficulty": 8}) == [
        "linked 'FTP'", "test", "difficulty 8",
    ]


@pytest.mark.parametrize("sport", SPORTS)
def test_the_audit_row_of_a_test_says_test_and_hard_by_its_label(sport):
    report = _published(_week(_test(sport, sid="s_d4test0001")))
    [row] = report.prescription.sessions
    assert row.key == "test"
    assert row.effective in ("hard by label", "hard by both")
    assert not (row.note or "").startswith("hard by structure")
