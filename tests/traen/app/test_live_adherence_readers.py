"""Every reader of a session's adherence takes it live, never off the copy the sync stored (survey A-3).

The sync compares an activity with the session it links at the time and stores that comparison on
the row (``ActivityResult.interval_adherence``). The session view recomputes it against the
session the week's matching gives the activity now, on that day's anchors
(``execution._session_report``); three readers served the stored copy instead: ``week_review``'s
headline, the ``execution_flags`` behind it and the ``thresholds`` retest reason, and
``activity_detail``. So when the athlete's Claude replaced a done ride's session with another on
the same day, the new session showed the removed one's score, its 8 % overshoot read as evidence
that FTP was set low, and the ride's detail compared it with a session that no longer exists.

Each case below seeds exactly that: three rides synced against 4 x 5 min sessions at 100 % of FTP,
each rep 8 % over (the stored comparison), whose sessions were then replaced by a steady
endurance ride on the same day (the link dangles; the week's matching infers the new one). Read
through the ``/mcp`` handler on a Copenhagen-zoned clock.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.adherence_fixtures import rep_analysis, seed_rep_sessions, stored_adherence
from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.mcp_calls import mcp_call, mcp_result
from tests.traen.plan_seed import seed_week
from tests.traen.session_analysis_fixtures import anchor_candidate
from traen.db.context import use_athlete
from traen.db.models import AnchorId, AnchorSport
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType

CPH = ZoneInfo("Europe/Copenhagen")
SUBJECT = "live-adherence@example.invalid"
CLOCK = dt.datetime(2026, 10, 17, 12, 0, tzinfo=CPH)
WEEK = "2026-W41"
#: Monday, Wednesday and Friday of 2026-W41.
DAYS = (dt.date(2026, 10, 5), dt.date(2026, 10, 7), dt.date(2026, 10, 9))
REPS = [0.08] * 4
FTP = {"ftp": 250.0}


def _tool(name: str, args: dict):
    return mcp_call(SUBJECT, name, args, clock=CLOCK)


def _ride(aid, day: dt.date, key: str, *, link: str) -> None:
    """A ride at 07:00 local, synced against ``link``: its recording 8 % over every rep, and the
    comparison the sync stored then."""
    with use_athlete(aid), open_session() as s:
        add_activity(s, dt.datetime.combine(day, dt.time(7, 0), tzinfo=CPH).astimezone(dt.UTC).replace(tzinfo=None),
                     sport=SportType.BIKE, minutes=42, key=key, load_score=50.0, planned_session_id=link,
                     workout_rpe=30, intensity_ratio=0.85, interval_analysis=rep_analysis(REPS, metrics=FTP),
                     interval_adherence=stored_adherence(REPS, metrics=FTP),
                     session_intent={"primary": "threshold", "structure": "short_intervals"})


@pytest.fixture
def aid():
    from traen.coach.athlete import set_athlete_timezone

    athlete = provision_user(SUBJECT)
    with use_athlete(athlete), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
        anchor_candidate(s, sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=FTP["ftp"], unit="W",
                         day=dt.date(2026, 9, 20))
    return athlete


@pytest.fixture
def replaced(aid):
    """The rides' rep sessions replaced by a steady ride on each day: every link dangles."""
    with use_subject(SUBJECT):
        seed_week(week_yaml(WEEK, [
            endurance_session(sport="bike", day=day, minutes=45, workout_type="endurance",
                              sid=f"s_steady{day}x", title=f"Steady {day}")
            for day in ("mon", "wed", "fri")
        ]))
    for i, day in enumerate(DAYS):
        _ride(aid, day, f"9100000{i}", link=f"s_gone{i}00000")
    return aid


def test_week_review_shows_no_removed_sessions_score_on_its_replacement(replaced):
    """Before: each steady session read the removed rep session's stored 50.0 / partial (four reps
    over target, half credit each), and the week a mean of 50.0. A steady ride has no reps to
    count: no score."""
    for detail in (False, True):
        planned = _tool("week_review", {"iso_week": WEEK, "detail": detail})["planned"]
        assert [s["session_id"] for s in planned["sessions"]] == ["s_steadymonx", "s_steadywedx", "s_steadyfrix"]
        for session in planned["sessions"]:
            assert session["status"] == "completed" and session["match_inferred"] is True
            assert "adherence_score" not in session and "adherence_verdict" not in session
        assert planned["mean_adherence_score"] is None


def test_a_replaced_sessions_overshoot_is_no_evidence_that_ftp_is_low(replaced):
    """Before: three rides 8 % over their (removed) targets at RPE 3 read as ``anchor_stale_low``
    and the ``thresholds`` read recommended an ``execution_exceeds_zones`` retest of FTP."""
    flags = _tool("week_review", {"iso_week": WEEK})["execution_flags"]["flags"]
    assert [f["flag"] for f in flags] == ["neutral"]
    view = _tool("thresholds", {"sport": "bike"})
    assert not [a for a in view.get("actions", []) if "execution_exceeds_zones" in a["rationale"]]


def test_activity_detail_compares_the_ride_with_the_session_it_completed(replaced):
    """Before: the detail served the removed session's comparison (applicable, every rep +8.0 %)."""
    adherence = _tool("activity_detail", {"activity_key": "91000000"})["interval_adherence"]
    assert adherence["applicable"] is False and adherence["reason"] == "continuous_prescription"
    assert adherence["bout_comparisons"] == []


def test_an_activity_no_session_matched_serves_and_brings_no_comparison(aid):
    """A ride whose session was removed and not replaced is unplanned: its stored comparison is
    no adherence of its, and no evidence."""
    with use_subject(SUBJECT):
        seed_week(week_yaml(WEEK, []))
    for i, day in enumerate(DAYS):
        _ride(aid, day, f"9200000{i}", link=f"s_gone{i}00000")
    assert "interval_adherence" not in _tool("activity_detail", {"activity_key": "92000000"})
    assert [f["flag"] for f in _tool("week_review", {"iso_week": WEEK})["execution_flags"]["flags"]] == ["neutral"]


def test_an_inferred_rep_session_shows_its_live_score(aid):
    """The other direction: rides planned after they synced (no link, nothing stored) are matched
    on read, and their adherence is computed: before, the review showed none for them, and the flags
    saw no overshoot."""
    with use_athlete(aid):
        seed_rep_sessions(DAYS, REPS)
    for i, day in enumerate(DAYS):
        with use_athlete(aid), open_session() as s:
            add_activity(s, dt.datetime.combine(day, dt.time(7, 0), tzinfo=CPH).astimezone(dt.UTC).replace(tzinfo=None),
                         sport=SportType.BIKE, minutes=42, key=f"9300000{i}", load_score=50.0, workout_rpe=30,
                         intensity_ratio=0.85, interval_analysis=rep_analysis(REPS, metrics=FTP),
                         session_intent={"primary": "threshold", "structure": "short_intervals"})
    review = _tool("week_review", {"iso_week": WEEK})
    assert [(s["adherence_score"], s["adherence_verdict"]) for s in review["planned"]["sessions"]] == [
        (50.0, "partial")
    ] * 3
    assert review["planned"]["mean_adherence_score"] == 50.0
    stale = next(f for f in review["execution_flags"]["flags"] if f["flag"] == "anchor_stale_low")
    assert {e["value"] for e in stale["evidence"]} == {8.0}
    detail = _tool("activity_detail", {"activity_key": "93000000"})["interval_adherence"]
    assert detail["applicable"] is True and detail["sets"][0]["mean_target_delta_pct"] == 8.0


def test_a_failed_recompute_never_falls_back_on_another_sessions_comparison(replaced, monkeypatch):
    """The stored copy is the fallback when the comparator raises, but only for the session the
    sync linked: here it is the removed session's, so the steady sessions read none."""
    import traen.analytics.execution as execution

    def broken(**_):
        raise ValueError("comparator down")

    monkeypatch.setattr(execution, "classify", broken)
    for detail in (False, True):
        planned = _tool("week_review", {"iso_week": WEEK, "detail": detail})["planned"]
        assert all("adherence_score" not in s for s in planned["sessions"])
    assert "interval_adherence" not in _tool("activity_detail", {"activity_key": "91000000"})


@pytest.fixture
def stale_ftp():
    """Three rides linked to the 4 x 5 min sessions they completed, each rep 8 % over, on an FTP
    tested 126 days before the first ride: stale, so out of the default (targeting) set and in
    the stale-inclusive set the sync stored their adherence on."""
    from traen.coach.athlete import set_athlete_timezone

    athlete = provision_user(SUBJECT)
    with use_athlete(athlete), open_session() as s:
        set_athlete_timezone(s, "Europe/Copenhagen")
        anchor_candidate(s, sport=AnchorSport.CYCLING, anchor_id=AnchorId.FTP, value=FTP["ftp"], unit="W",
                         day=dt.date(2026, 6, 11))
    with use_athlete(athlete):
        ids = seed_rep_sessions(DAYS, REPS)
    for i, day in enumerate(DAYS):
        _ride(athlete, day, f"9400000{i}", link=ids[day])
    return athlete


def test_every_reader_scores_a_stale_anchor_as_the_sync_did(stale_ftp):
    """The sync stores adherence on the stale-inclusive set (``zones_view.build_threshold_dict``,
    ``include_stale=True``); the live reads took the default set, which drops a stale FTP, so the
    same rides read no target at all. Every reader now scores them on the sync's set: 50.0 /
    partial, every rep over, and the overshoot is evidence that FTP is set low. That includes
    ``session_structure``, the subject the analysis reads are built on."""
    from traen.analytics.zones_view import build_threshold_dict

    with use_athlete(stale_ftp), open_session() as s:
        assert build_threshold_dict(s, as_of=DAYS[0])["ftp"] is None
        assert build_threshold_dict(s, as_of=DAYS[0], include_stale=True)["ftp"] == FTP["ftp"]
    for detail in (False, True):
        review = _tool("week_review", {"iso_week": WEEK, "detail": detail})
        assert [(s["adherence_score"], s["adherence_verdict"]) for s in review["planned"]["sessions"]] == [
            (50.0, "partial")
        ] * 3
        assert review["planned"]["mean_adherence_score"] == 50.0
    flags = _tool("week_review", {"iso_week": WEEK})["execution_flags"]["flags"]
    stale = next(f for f in flags if f["flag"] == "anchor_stale_low")
    assert {e["value"] for e in stale["evidence"]} == {8.0}
    detail = _tool("activity_detail", {"activity_key": "94000000"})["interval_adherence"]
    assert detail["applicable"] is True and detail["adherence_score"] == 50.0
    assert detail["sets"][0]["mean_target_delta_pct"] == 8.0
    structure = _tool("session_structure", {"activity_key": "94000000"})
    assert (structure["alignment"]["adherence_score"], structure["alignment"]["verdict"]) == (50.0, "partial")
    assert [s["outcome"] for s in structure["segments"] if s["kind"] == "rep"] == ["over"] * 4


def test_a_self_report_serves_no_comparison_where_the_sync_stored_none(aid):
    """A self-report matched to a rep session has no recording to compare: the sync stored no
    comparison on it, and the detail serves none, never a live ``no_interval_analysis``."""
    with use_athlete(aid):
        ids = seed_rep_sessions(DAYS[:1], REPS)
    with use_athlete(aid), open_session() as s:
        add_activity(s, dt.datetime.combine(DAYS[0], dt.time(7, 0), tzinfo=CPH).astimezone(dt.UTC).replace(tzinfo=None),
                     sport=SportType.BIKE, minutes=42, key="man_aaaaaaaa", provider="manual",
                     generated_by="manual", data_tier="manual", planned_session_id=ids[DAYS[0]])
    assert "interval_adherence" not in _tool("activity_detail", {"activity_key": "man_aaaaaaaa"})


def test_a_steady_match_with_nothing_stored_serves_no_comparison(aid):
    """A ride synced before its steady session was planned: nothing stored, the week's matching
    infers the session on read, and a steady plan has no reps to compare, so none is served."""
    with use_subject(SUBJECT):
        seed_week(week_yaml(WEEK, [endurance_session(sport="bike", day="mon", minutes=45,
                                                     workout_type="endurance", sid="s_steadymonx", title="Steady")]))
    with use_athlete(aid), open_session() as s:
        add_activity(s, dt.datetime.combine(DAYS[0], dt.time(7, 0), tzinfo=CPH).astimezone(dt.UTC).replace(tzinfo=None),
                     sport=SportType.BIKE, minutes=42, key="96000000", load_score=50.0, intensity_ratio=0.7,
                     session_intent={"primary": "endurance", "structure": "continuous"})
    assert _tool("week_review", {"iso_week": WEEK})["planned"]["sessions"][0]["match_inferred"] is True
    assert "interval_adherence" not in _tool("activity_detail", {"activity_key": "96000000"})


def test_a_failed_recompute_serves_the_linked_sessions_stored_comparison(aid, monkeypatch):
    """The other side of the fallback: when the comparator raises for the very session the sync
    linked, every reader serves the copy the sync stored against it (four reps 8 % over: 50.0 /
    partial), and the overshoot still reads as evidence that FTP is set low."""
    import traen.analytics.execution as execution

    with use_athlete(aid):
        ids = seed_rep_sessions(DAYS, REPS)
    for i, day in enumerate(DAYS):
        _ride(aid, day, f"9500000{i}", link=ids[day])

    def broken(**_):
        raise ValueError("comparator down")

    monkeypatch.setattr(execution, "classify", broken)
    for detail in (False, True):
        planned = _tool("week_review", {"iso_week": WEEK, "detail": detail})["planned"]
        assert [(s["adherence_score"], s["adherence_verdict"]) for s in planned["sessions"]] == [
            (50.0, "partial")
        ] * 3
        assert planned["mean_adherence_score"] == 50.0
    flags = _tool("week_review", {"iso_week": WEEK})["execution_flags"]["flags"]
    stale = next(f for f in flags if f["flag"] == "anchor_stale_low")
    assert {e["value"] for e in stale["evidence"]} == {8.0}
    adherence = _tool("activity_detail", {"activity_key": "95000000"})["interval_adherence"]
    assert adherence["applicable"] is True and adherence["adherence_score"] == 50.0
    assert adherence["sets"][0]["mean_target_delta_pct"] == 8.0


#: Monday, Wednesday and Friday of 2026-W39, a past week inside the flags' 28-day window.
PAST_WEEK, PAST_DAYS = "2026-W39", (dt.date(2026, 9, 21), dt.date(2026, 9, 23), dt.date(2026, 9, 25))


@pytest.fixture
def two_weeks(aid):
    """Three linked rep rides 8 % over in the reviewed week and three more in a past week."""
    with use_athlete(aid):
        ids = seed_rep_sessions(DAYS + PAST_DAYS, REPS)
    for i, day in enumerate(DAYS + PAST_DAYS):
        _ride(aid, day, f"9700000{i}", link=ids[day])
    return aid


def test_week_review_builds_the_weeks_summary_report_once(two_weeks, monkeypatch):
    """The review and the flags behind it read one summary report of the reviewed week: before, the
    flags' ``matched_comparisons`` built a second, identical one."""
    import traen.analytics.execution as execution

    built: list[str] = []
    real = execution.build_week_execution_report

    def counting(db, iso_week, **kwargs):
        if kwargs.get("summary_only"):
            built.append(iso_week)
        return real(db, iso_week, **kwargs)

    monkeypatch.setattr(execution, "build_week_execution_report", counting)
    clock = dt.datetime(2026, 10, 9, 12, 0, tzinfo=CPH)  # inside the reviewed week: the flags end today
    assert not mcp_result(SUBJECT, "week_review", {"iso_week": WEEK}, clock=clock).is_error
    assert built.count(WEEK) == 1


def test_a_past_week_whose_report_fails_is_left_out_of_the_flags(two_weeks, monkeypatch):
    """One past week's report failing costs the flags that week, never the review: it is logged and
    its activities bring no evidence. The reviewed week's rides still read 8 % over."""
    from structlog.testing import capture_logs

    import traen.analytics.execution as execution

    real = execution.build_week_execution_report

    def failing(db, iso_week, **kwargs):
        if iso_week == PAST_WEEK:
            raise ValueError("week report down")
        return real(db, iso_week, **kwargs)

    monkeypatch.setattr(execution, "build_week_execution_report", failing)
    with capture_logs() as logs:
        review = _tool("week_review", {"iso_week": WEEK})
    stale = next(f for f in review["execution_flags"]["flags"] if f["flag"] == "anchor_stale_low")
    assert {e["date"] for e in stale["evidence"]} == {str(day) for day in DAYS}
    assert [entry["iso_week"] for entry in logs if entry.get("iso_week")] == [PAST_WEEK]
    monkeypatch.setattr(execution, "build_week_execution_report", real)
    stale = next(f for f in _tool("week_review", {"iso_week": WEEK})["execution_flags"]["flags"]
                 if f["flag"] == "anchor_stale_low")
    assert {e["date"] for e in stale["evidence"]} == {str(day) for day in DAYS + PAST_DAYS}
