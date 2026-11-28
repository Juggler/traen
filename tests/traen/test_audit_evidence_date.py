"""The dated audit's two clocks: the audited weeks' HORIZON and the EVIDENCE DATE.

Issue #226. The audited week is routinely a fortnight ahead of today, and the week
audit once handed that Monday to a builder that judged real elapsed time (a race's
missing result) as if it were the current date. The fix kept two clocks apart: the
horizon (the audited span) frames everything about the plan; the evidence date (the
athlete's own today, resolved at the boundary inside their scope) is what a stale
anchor is judged on. The week audit, and the race clock this file pinned first, went
in the 2026-10 cleanup; the published audit keeps the two clocks apart, and the
boundary is ``test_audit_anchors.py``'s.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tests.traen.dated_audit import dated_audit
from traen.analytics.audit.dated import assemble_dated_audit
from traen.coach.audit_read import build_dated_audit
from traen.plan.dates import week_monday
from traen.plan.overlay import PlanOverlay
from traen.plan.schema import WeekFile

# The issue's own date.
TODAY = dt.date(2026, 9, 5)


def test_the_published_assembler_refuses_to_guess_which_day_it_is():
    """``plan_audit``'s assembler and its DB-backed entry take ``evidence_date`` with no
    default: a default is how a clock gets picked up by accident."""
    plan = PlanOverlay(first=week_monday("2026-W37"), last=week_monday("2026-W38") + dt.timedelta(days=6),
                       sessions=[], drafted=[], removed={}, moved_from={})
    with pytest.raises(TypeError, match="evidence_date"):
        assemble_dated_audit(plan=plan, weeks=["2026-W38"], activities=[], profile={}, zone_sets={})
    with pytest.raises(TypeError, match="evidence_date"):
        build_dated_audit(None, start=None, end=None)


def test_the_published_report_states_which_day_the_evidence_was_judged_on():
    """The audited span and the evidence date are stated apart, so a reader of a W+2 audit
    sees that the two clocks differ."""
    report = dated_audit(WeekFile(iso_week="2026-W38", sessions=[]), evidence_date=TODAY)
    assert report.evidence_date == TODAY
    assert [w.iso_week for w in report.weeks] == ["2026-W38"]
    assert (report.start, report.end) == (dt.date(2026, 9, 14), dt.date(2026, 9, 20))
    assert report.start != report.evidence_date
