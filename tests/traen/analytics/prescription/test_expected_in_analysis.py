"""The prescription analysis carries the expected response per work set, and the audit row
shows it compactly (session stimulus W2b, the doc's W2 item 4: "the prescription analysis,
per bout, in compact form")."""

from __future__ import annotations

import datetime as dt

from tests.traen.analytics.prescription.builders import rep, rest, seg, session_dict, week_text
from tests.traen.dated_audit import audited_week, dated_audit
from tests.traen.plan_rows import parse_week_text
from traen.analytics.audit.prescription import work_text
from traen.analytics.prescription import analyse_session
from traen.analytics.response import expected as E

PROFILE = {"ftp": 250.0, "lthr_bike": 160.0, "threshold_speed": 4.0}


def _week():
    return parse_week_text(week_text(
        session_dict("bike", "endurance", rep(3, seg(min_=12, pct=70), rest(min_=4)), sid="s_expanal001"),
        session_dict("run", "easy", seg(min_=40, rpe=3), sid="s_expanal002", day="wed"),
    ))


def test_each_work_set_carries_its_expectation(monkeypatch):
    monkeypatch.setattr(E, "EXPECTED_HR_ENABLED", frozenset({("bike", "Z2")}))
    bike, run = _week().sessions
    (steady,) = analyse_session(bike, PROFILE, {}).work
    assert steady.count == 3 and steady.expected.hr.zone == "Z2" and steady.expected.rpe.high == 3.0
    (easy,) = analyse_session(run, PROFILE, {}).work
    assert easy.expected.output.metric == "pace" and easy.expected.hr is None


def test_the_row_shows_expected_hr_and_approximate_output_compactly(monkeypatch):
    monkeypatch.setattr(E, "EXPECTED_HR_ENABLED", frozenset({("bike", "Z2")}))
    bike, run = _week().sessions
    assert work_text(analyse_session(bike, PROFILE, {}).work) == "3x12min@0.70 ~HR110-134 r4min"
    assert work_text(analyse_session(run, PROFILE, {}).work).startswith("40min@RPE3 ~")
    assert work_text(analyse_session(run, PROFILE, {}).work).endswith("/km")


def test_with_nothing_enabled_and_no_hr_or_rpe_authoring_the_row_is_unchanged():
    """The default, and production's case for percent-authored power and pace: the row
    reads as it did before W2b (the payload budget is untouched)."""
    bike, _ = _week().sessions
    assert work_text(analyse_session(bike, PROFILE, {}).work) == "3x12min@0.70 r4min"


def test_the_audit_carries_it(monkeypatch):
    """The published audit's prescription rows (``plan_audit``)."""
    monkeypatch.setattr(E, "EXPECTED_HR_ENABLED", frozenset({("bike", "Z2")}))
    report = audited_week(dated_audit(_week(), evidence_date=dt.date(2026, 7, 1), profile=PROFILE))
    rows = {r.session_id: r for r in report.prescription.sessions}
    assert "~HR110-134" in rows["s_expanal001"].work
