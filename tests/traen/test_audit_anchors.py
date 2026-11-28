"""STALE_ANCHOR_TARGETS — planned targets leaning on an expired anchor.

The flag builder is pure (takes the staleness map); the map itself comes from
`target_anchor_statuses` and `stale_bands`, a thin read over the selection pipeline —
never over candidate rows directly (the harness threshold-pipeline guard).

Which clock it reads is the other half. "How old is the test behind this anchor?"
is a question about EVIDENCE, so it runs on the audit's evidence date — the
athlete's own today, resolved at the boundary inside their scope (#206/#226) —
and never on the audited week's Monday, which the weekly routinely puts a
fortnight ahead. It used to run on `dt.datetime.now()`: naive, host-local, and
not reachable by any caller.
"""

from __future__ import annotations

import datetime as dt
import json
from datetime import date, timedelta
from zoneinfo import ZoneInfo

import pytest
import time_machine

from tests.traen.analytics.prescription.builders import seg, session_dict
from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.candidate_fixtures import add_candidate
from tests.traen.plan_rows import parse_week_text
from tests.traen.plan_seed import seed_macro
from traen.analytics.audit.anchors import build_anchor_flags, stale_bands, target_anchor_statuses
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.context import use_athlete
from traen.db.models import (
    AnchorId,
    AnchorSport,
)
from traen.db.session import open_session
from traen.db.tenancy import provision_user, resolve_athlete_id, use_subject
from traen.plan.dates import week_monday

_ISO = "2026-W28"


def _week(sessions):
    return parse_week_text(week_yaml(_ISO, sessions))


def test_one_flag_per_sport_anchor_with_session_ids():
    week = _week([
        endurance_session(sport="bike", day="tue", minutes=60, workout_type="over_under",
                          sid="s_anc0000001", percent=100.0),
        endurance_session(sport="bike", day="thu", minutes=60, workout_type="endurance",
                          sid="s_anc0000002", percent=65.0),
        endurance_session(sport="run", day="sat", minutes=45, workout_type="easy",
                          sid="s_anc0000003", percent=70.0),  # threshold_pace — not stale
        strength_session(day="sun", minutes=30, workout_type="lower", sid="s_anc0000004"),
    ])
    flags = build_anchor_flags(week=week, anchor_staleness={"ftp": "very_stale"})
    (flag,) = flags  # both bike sessions collapse into ONE (bike, ftp) flag
    assert flag.code == "STALE_ANCHOR_TARGETS"
    assert flag.severity == "warning"
    assert "ftp" in flag.message and "very stale" in flag.message and "2 bike" in flag.message
    assert set(flag.session_ids) == {"s_anc0000001", "s_anc0000002"}


def test_silent_without_stale_anchors_or_matching_targets():
    week = _week([
        endurance_session(sport="bike", day="tue", minutes=60, workout_type="endurance",
                          sid="s_anc0000005", percent=65.0),
    ])
    assert build_anchor_flags(week=week, anchor_staleness={}) == []
    # A stale anchor nothing in the week targets stays silent too.
    assert build_anchor_flags(week=week, anchor_staleness={"css": "stale"}) == []


# One FTP test, dated once, on a fixed calendar — every case below says how old
# it is by choosing an EVIDENCE DATE rather than by moving the fixture. FTP's
# bands (`threshold_state.config.STALENESS_BANDS`) are fresh <= 42d, aging <= 98d,
# stale <= 168d, very_stale beyond; only stale/very_stale are reported.
FTP_TEST_DAY = date(2026, 6, 1)
FTP_FRESH_MAX, FTP_AGING_MAX = 42, 98


def _seed_ftp_candidate(source_date: date = FTP_TEST_DAY) -> None:
    with open_session() as s:
        add_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 250.0, "W", source_date, derivation_method="test seed")


def _bands(evidence_date: date) -> dict[str, str]:
    """The staleness map the dated audit hands its flag builder: the five prescribable
    anchors' statuses on ``evidence_date``, read through the pipeline, then the stale ones."""
    with open_session() as s:
        return stale_bands(target_anchor_statuses(s, evidence_date=evidence_date))


def test_the_staleness_map_reads_staleness_via_the_pipeline():
    _seed_ftp_candidate()
    assert _bands(FTP_TEST_DAY + timedelta(days=130)) == {"ftp": "stale"}


def test_a_fresh_anchor_reports_no_staleness():
    _seed_ftp_candidate()
    assert _bands(FTP_TEST_DAY + timedelta(days=FTP_FRESH_MAX)) == {}


def test_the_evidence_date_decides_the_band_for_one_unchanged_anchor():
    """The same stored test answers differently either side of the boundary, so
    the reported band is a function of the date passed in — not of whatever day
    the process happens to be having. It used to be `dt.datetime.now()`: naive,
    host-local, and unreachable by any caller (#206's class, in the audit)."""
    _seed_ftp_candidate()
    assert _bands(FTP_TEST_DAY + timedelta(days=FTP_AGING_MAX)) == {}
    assert _bands(FTP_TEST_DAY + timedelta(days=FTP_AGING_MAX + 1)) == {"ftp": "stale"}


def test_it_refuses_to_guess_which_day_it_is():
    """`evidence_date` has no default, for the reason the dated audit's assembler has
    none: a default is how a clock gets picked up by accident."""
    with open_session() as s, pytest.raises(TypeError, match="evidence_date"):
        target_anchor_statuses(s)


# ── the boundary: which clock the served audit runs anchor staleness on ──────
#
# One instant, three dates. 13:30 UTC on 14 September is 01:30 on the 15th in
# Auckland (+12), while UTC, a CI runner and this repo's pinned
# Europe/Copenhagen process zone all read the 14th — which is ALSO the Monday of
# 2026-W38, the audited week. So a single fixture discriminates the athlete's
# calendar (#206) from the host's AND from the audited week's horizon (#226).
LATE_UTC = dt.datetime(2026, 9, 14, 13, 30, tzinfo=dt.timezone.utc)
AUCKLAND = ZoneInfo("Pacific/Auckland")
ATHLETE_TODAY = date(2026, 9, 15)

_MACRO = """\
blocks:
  - name: "Build"
    start_date: 2026-08-31
    end_date: 2026-10-11
    focus: threshold_build
weekly_availability: {tue: 1.5, sun: 2.0}
"""


def _bike_draft(day: date, sid: str) -> dict:
    """A draft whose only session, on ``day``, hangs its intensity off `ftp`."""
    return {"items": [json.dumps(session_dict("bike", "over_under", seg(min_=60, pct=100.0), sid=sid,
                                              day=day.isoformat()))]}


def _flag_codes(report: dict) -> list[str]:
    return [f["code"] for week in report["weeks"] for f in week.get("flags", [])]


def _alice_with_an_ftp_test_dated(source_date: date):
    provision_user("github|alice")
    athlete_id = resolve_athlete_id("github|alice")
    with use_subject("github|alice"), use_tool_caller("chat"):  # the athlete states it in the chat
        tools.set_athlete_timezone("Pacific/Auckland")
        seed_macro(_MACRO, reason="seed macro for the anchor audit")
    with use_athlete(athlete_id):
        _seed_ftp_candidate(source_date)
    return athlete_id


def test_anchor_staleness_is_judged_on_the_athletes_calendar():
    """The FTP test is 57 days old on the athlete's day and 56 on the host's, so
    it is STALE for them and merely AGING for the server. Only the athlete's own
    stored zone produces the flag — which is what a naive `datetime.now()` could
    never answer, and what the audited week's Monday (the 14th) gets wrong too.
    """
    _alice_with_an_ftp_test_dated(ATHLETE_TODAY - timedelta(days=FTP_AGING_MAX + 1))
    # The three clocks this instant separates, asserted so a zone whose offset
    # changes cannot quietly turn the discriminating fixture into a passing one.
    assert LATE_UTC.astimezone(AUCKLAND).date() == ATHLETE_TODAY
    assert LATE_UTC.astimezone(ZoneInfo("Europe/Copenhagen")).date() == date(2026, 9, 14)
    assert week_monday("2026-W38") == date(2026, 9, 14)

    with time_machine.travel(LATE_UTC, tick=False), use_subject("github|alice"):
        report = tools.plan_audit(draft=_bike_draft(date(2026, 9, 15), "s_anc0038001"))

    assert [w["iso_week"] for w in report["weeks"]] == ["2026-W38"]
    assert report["evidence_date"] == ATHLETE_TODAY.isoformat()
    assert "STALE_ANCHOR_TARGETS" in _flag_codes(report)


def test_auditing_two_weeks_ahead_does_not_age_the_anchor_into_the_stale_band():
    """The horizon is not a clock. W40 starts on 28 September; an FTP test 92 days
    old on the athlete's today would be 105 days old — STALE — measured from that
    Monday. The weekly audits W+1 and W+2 before committing them, so reading the
    horizon here would tell the coach to retest on evidence that has not expired.
    """
    _alice_with_an_ftp_test_dated(ATHLETE_TODAY - timedelta(days=92))
    horizon = week_monday("2026-W40")
    assert (horizon - (ATHLETE_TODAY - timedelta(days=92))).days > FTP_AGING_MAX  # stale on the horizon

    with time_machine.travel(LATE_UTC, tick=False), use_subject("github|alice"):
        report = tools.plan_audit(draft=_bike_draft(date(2026, 9, 29), "s_anc0040001"))

    assert [w["iso_week"] for w in report["weeks"]] == ["2026-W40"]
    assert report["evidence_date"] == ATHLETE_TODAY.isoformat()
    assert "STALE_ANCHOR_TARGETS" not in _flag_codes(report)
