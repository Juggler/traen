"""The audit's prescription section and WORKOUT_TYPE_MISMATCH (session stimulus W1a, D2), read
through the published audit (``assemble_dated_audit``, what ``plan_audit`` serves)."""

from __future__ import annotations

import datetime as dt
import json
from typing import get_args

import pytest

from tests.traen.analytics.prescription.builders import (
    cooldown,
    rep,
    rest,
    seg,
    session_dict,
    warmup,
    week_text,
)
from tests.traen.audit_yaml import strength_session, week_yaml
from tests.traen.dated_audit import audited_week, dated_audit
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.models import FlagCode

pytestmark = pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)

_PROFILE = {"ftp": 250.0, "threshold_speed": 4.0, "css": 1.0}


def _week(*sessions: dict, extra: str = ""):
    """A week of ``sessions`` (builder dicts), plus ``extra`` sessions in the audit tests'
    YAML shape (strength)."""
    week = parse_week_text(week_text(*sessions))
    if not extra:
        return week
    more = parse_week_text(week_yaml("2026-W28", [extra])).sessions
    return week.model_copy(update={"sessions": [*week.sessions, *more]})


def _audit(week, profile: dict = _PROFILE):
    """The published audit of the drafted ``week``: its one week, numbers and flags."""
    return audited_week(dated_audit(week, evidence_date=dt.date(2026, 7, 1), profile=profile))


def _ten_session_week():
    """A realistic 10-session week: 8 run/bike/swim sessions and two strength sessions."""
    sessions = [
        session_dict("run", "easy", seg(min_=45, pct=82), sid="s_wk00000001", day="mon"),
        session_dict(
            "bike",
            "threshold",
            warmup(),
            rep(3, seg(min_=12, pct=100), rest(min_=4)),
            cooldown(),
            sid="s_wk00000002",
            day="tue",
        ),
        session_dict(
            "swim",
            "threshold_css",
            seg(m=300, pct=80, intent="warmup"),
            rep(8, seg(m=200, pct=98), rest(sec=20)),
            seg(m=200, pct=80, intent="cooldown"),
            sid="s_wk00000003",
            day="tue",
        ),
        session_dict(
            "run",
            "tempo",
            warmup(15),
            rep(6, seg(min_=3, pct=107), rest(min_=2)),
            cooldown(10),
            sid="s_wk00000004",
            day="thu",
            title="Tempo Thursday",
        ),
        session_dict("bike", "endurance", seg(min_=120, pct=65), sid="s_wk00000005", day="sat"),
        session_dict("run", "long", seg(min_=100, pct=82), sid="s_wk00000006", day="sun"),
        session_dict(  # the swim in Endurance, 0.85-0.90 of CSS (D256)
            "swim", "aerobic_endurance", rep(10, seg(m=200, pct=87), rest(sec=20)), sid="s_wk00000007", day="fri"
        ),
        session_dict(
            "bike",
            "vo2max",
            warmup(),
            rep(5, seg(min_=4, pct=115), rest(min_=4)),
            cooldown(),
            sid="s_wk00000008",
            day="wed",
        ),
    ]
    extra = strength_session(day="mon", minutes=40, workout_type="lower", sid="s_wk00000009") + strength_session(
        day="thu", minutes=30, workout_type="upper", sid="s_wk00000010"
    )
    return _week(*sessions, extra=extra)


def _production_week():
    """A 10-session week shaped like production today (neither athlete has a usable run pace
    or CSS): the run and swim distance sessions are unresolved and say why, and the key rows
    say why they are key."""
    sessions = [
        session_dict("run", "easy", seg(m=10000, zone="Z2"), sid="s_pw00000001", day="mon"),
        session_dict(
            "bike", "threshold", warmup(), rep(3, seg(min_=12, pct=100), rest(min_=4)), cooldown(),
            sid="s_pw00000002", day="tue",
        ),
        session_dict(
            "swim", "threshold_css", seg(m=300, pct=80, intent="warmup"), rep(8, seg(m=200, pct=98), rest(sec=20)),
            seg(m=200, pct=80, intent="cooldown"), sid="s_pw00000003", day="tue",
        ),
        session_dict(
            "run", "threshold", warmup(15), rep(5, seg(m=1000, zone="Z4"), rest(min_=1)), cooldown(10),
            sid="s_pw00000004", day="thu",
        ),
        session_dict("bike", "endurance", seg(min_=120, pct=65), sid="s_pw00000005", day="sat"),
        session_dict("run", "long", seg(m=18000, zone="Z2"), sid="s_pw00000006", day="sun"),
        session_dict(
            "swim", "aerobic_endurance", rep(10, seg(m=200, pct=90), rest(sec=20)), sid="s_pw00000007", day="fri"
        ),
        session_dict(
            "bike", "vo2max", warmup(), rep(5, seg(min_=4, pct=115), rest(min_=4)), cooldown(),
            sid="s_pw00000008", day="wed",
        ),
    ]
    extra = strength_session(day="mon", minutes=40, workout_type="lower", sid="s_pw00000009") + strength_session(
        day="thu", minutes=30, workout_type="upper", sid="s_pw00000010"
    )
    return _week(*sessions, extra=extra)


def _as_sent(value) -> int:
    """Characters of ``value`` as a tool result reaches the model: through the tool
    handler's own encoding (``traen.app.mcp.toolspec.served_json``: UTF-8, not escaped, since
    WORKLOG D203; default separators). A measure of any other string is not the payload
    the weekly reads (the phase 3 review, P3-02)."""
    import anyio

    from traen.app.mcp.toolspec import _make_handler

    def probe() -> dict:
        return value

    handler = _make_handler(probe, "probe", "payload@example.com", "test")
    return len(anyio.run(handler, {}).output)


def test_every_run_bike_and_swim_session_carries_a_row():
    week = _ten_session_week()
    report = _audit(week)
    endurance = [s.id for s in week.sessions if s.sport in ("run", "bike", "swim")]
    assert [row.session_id for row in report.prescription.sessions] == endurance
    assert len(endurance) == 8 and len(week.sessions) == 10


def test_a_clean_mismatch_raises_the_flag_with_both_labels_and_the_arithmetic():
    report = _audit(_ten_session_week())
    [flag] = [f for f in report.flags if f.code == "WORKOUT_TYPE_MISMATCH"]
    assert flag.severity == "warning"
    assert flag.session_ids == ["s_wk00000004"]
    # The remedy is the plan_audit docstring's to state, once: the message is the finding.
    assert flag.message == (
        "'Tempo Thursday' (thu) is labelled tempo, but 18 of its 18 work minutes sit at 1.07 of threshold (vo2max)."
    )
    row = next(r for r in report.prescription.sessions if r.session_id == "s_wk00000004")
    assert (row.computed, row.check, row.effective) == ("vo2max", "mismatch", "hard by structure")
    assert row.work == "6x3min@1.07 r2min"


def test_the_flag_is_in_the_vocabulary():
    assert "WORKOUT_TYPE_MISMATCH" in get_args(FlagCode)


def test_no_flag_above_the_fallback_budget():
    week = _week(
        session_dict(
            "run", "tempo", warmup(15), rep(6, seg(min_=4, rpe=10), rest(min_=2)), cooldown(10), sid="s_wk00000011"
        ),
    )
    report = _audit(week)
    assert not [f for f in report.flags if f.code == "WORKOUT_TYPE_MISMATCH"]
    [row] = report.prescription.sessions
    assert (row.resolution, row.check) == ("approximate", "not_checked")
    # The row's check already says it was not checked; the note says why.
    assert "resolve from RPE or open fallback" in row.note and not row.note.startswith("not checked")


def test_without_anchors_a_distance_week_says_it_was_not_checked():
    week = _week(
        session_dict(
            "run", "threshold", warmup(), rep(5, seg(m=1000, zone="Z4"), rest(min_=1)), cooldown(), sid="s_wk00000012"
        ),
    )
    report = _audit(week, profile={})
    [row] = report.prescription.sessions
    assert (row.resolution, row.check, row.effective) == ("unresolved", "not_checked", "hard by label")
    assert "cannot be timed" in row.note
    # No class read from the warm-up and the rests alone (the phase 3 review, P3-04).
    assert row.computed is None
    assert not [f for f in report.flags if f.code == "WORKOUT_TYPE_MISMATCH"]


def _growth(report) -> tuple[int, list[int]]:
    """What the section adds to the report as the tool sends it: the section under its key,
    and the mismatch flags; and each row's size."""
    dump = report.model_dump(mode="json", exclude_none=True)
    flags = [f for f in dump["flags"] if f["code"] == "WORKOUT_TYPE_MISMATCH"]
    rows = [_as_sent(r) for r in dump["prescription"]["sessions"]]
    return _as_sent({"prescription": dump["prescription"]}) + (_as_sent(flags) if flags else 0), rows


@pytest.mark.parametrize(
    ("week", "profile"),
    [(_ten_session_week, _PROFILE), (_production_week, {})],
    ids=["test week, with a mismatch flag", "production-shaped week, runs and swims unresolved"],
)
def test_the_section_stays_small(week, profile):
    """The after-deploy criterion allows 2 500 characters for a 10-session week, about 250
    per session, measured as the tool sends the report."""
    week = week()
    report = _audit(week, profile=profile)
    growth, rows = _growth(report)
    assert len(week.sessions) == 10 and len(rows) == 8
    assert growth <= 2500, growth
    assert max(rows) <= 340, rows


def test_the_measure_is_the_tools_encoding():
    """The payload measure reads what the handler sends: UTF-8, so a "·" costs one character
    there, where it cost six while results were ASCII-escaped (WORKLOG D203). The row's
    separators stayed ASCII from that time."""
    sample = {"s": "a · b"}
    assert _as_sent(sample) == len(json.dumps(sample, default=str, ensure_ascii=False))
    assert _as_sent(sample) == len(json.dumps(sample)) - 5
    assert all("·" not in r.minutes for r in _audit(_ten_session_week()).prescription.sessions)


def test_a_session_rendered_on_mixed_anchors_says_so_in_its_row():
    """An HR-capped warm-up and cool-down around pace reps renders on pace; the row says
    "mixed anchors" so a reader knows the HR bouts were placed by their zone's label."""
    week = _week(
        session_dict(
            "run",
            "threshold",
            seg(min_=15, zone="Z2", of="lthr_run", intent="warmup"),
            rep(4, seg(min_=8, pct=97), rest(min_=2)),
            seg(min_=10, zone="Z1", of="lthr_run", intent="cooldown"),
            sid="s_wk00000013",
        ),
        session_dict("run", "easy", seg(min_=45, pct=82), sid="s_wk00000014", day="wed"),
    )
    mixed, single = _audit(week).prescription.sessions
    assert "mixed anchors" in mixed.note
    assert single.note is None or "mixed anchors" not in single.note
