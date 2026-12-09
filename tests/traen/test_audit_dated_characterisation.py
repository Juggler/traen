"""The published plan audit, pinned whole (WP30 step 6's characterisation).

``plan_audit`` serves each week's computed numbers and four flags (``LONG_RUN_SPIKE``,
``WORKOUT_TYPE_MISMATCH``, ``HR_TARGET_UNSUITABLE``, ``STALE_ANCHOR_TARGETS``). Its section
builders once raised thirteen more flags that the dated audit dropped before serving; WP30
step 6 stopped building them. These weeks are shaped so that, on the commit before that
step, the builders raised every one of the thirteen as well as the four published ones, and
the audit's whole serialised output (every section, every number, every note and the
published flags with their severity and message) is compared byte for byte with a
committed snapshot. So the trim is proven to change nothing ``plan_audit`` serves, and the
thirteen are proven absent from the output before it and after.

Each case also asserts the number behind each dropped flag, so the snapshot cannot quietly
stop exercising it. One case runs through the handler ``/mcp`` runs, on the store.

Regenerate the snapshots only for a reviewed, intended output change:

    GOLDEN_UPDATE=1 uv run python -m pytest tests/traen/test_audit_dated_characterisation.py -q
"""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
import time_machine

from tests.traen.analytics.prescription.builders import cooldown, rep, rest, seg, session_dict, warmup, week_text
from tests.traen.audit_yaml import endurance_session, strength_session, week_yaml
from tests.traen.dated_audit import audited_week, dated_audit
from tests.traen.mcp_calls import mcp_result
from tests.traen.plan_rows import parse_week_text
from tests.traen.plan_seed import seed_week
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import SportType
from traen.plan.commitments import CommitmentOccurrence

pytestmark = pytest.mark.fail_closed  # reaches the server (fail-closed-tests; tests/traen/conftest.py)

SNAPSHOTS = Path(__file__).parent / "golden" / "snapshots" / "dated_audit"
UPDATE = os.environ.get("GOLDEN_UPDATE") == "1"

ISO, PREV_ISO = "2026-W28", "2026-W27"  # Mondays 2026-07-06 and 2026-06-29
MONDAY = dt.date(2026, 7, 6)
EVIDENCE = dt.date(2026, 7, 6)
PROFILE = {"ftp": 250.0, "threshold_speed": 4.0, "css": 1.0, "lthr_run": 170.0}


def _week(iso: str, *sessions: dict, strength: tuple[str, ...] = ()):
    """A week of builder ``sessions``, plus strength sessions in the audit tests' YAML."""
    week = parse_week_text(week_text(*sessions, iso_week=iso))
    if not strength:
        return week
    more = parse_week_text(week_yaml(iso, list(strength))).sessions
    return week.model_copy(update={"sessions": [*week.sessions, *more]})


def _s(sport: str, workout_type: str, day: str, sid: str, minutes: float, pct: float = 70.0, **kw) -> dict:
    """One single-step session of ``minutes`` at ``pct`` of the sport's anchor."""
    return session_dict(sport, workout_type, seg(min_=minutes, pct=pct), sid=sid, day=day, minutes=minutes, **kw)


def _runs(minutes: float, weeks: int = 4) -> list:
    """One executed run a week of ``minutes``, the last ``weeks`` weeks before the audit."""
    return [
        SimpleNamespace(
            sport_type=SportType("run"),
            started_at=dt.datetime.combine(MONDAY - dt.timedelta(days=5 + 7 * i), dt.time(8), tzinfo=dt.timezone.utc),
            duration_minutes=minutes, load_score=50.0, distance_meters=None, distance_km=None,
        )
        for i in range(weeks)
    ]


def _commute(day: dt.date, leg: int) -> CommitmentOccurrence:
    return CommitmentOccurrence(
        commitment_id="c_charcomm01", label="Bike commute", sport="bike", day=day, ordinal=leg,
        duration_minutes=31.0, estimated_load=12.0, load_basis="device", consumes_availability=False,
    )


# ── the cases ────────────────────────────────────────────────────────────────


def _ramp():
    """Run and bike volume up 30 % on the previous week (the week-over-week flag the ramp
    built), and a long run twice the longest of the last 30 days (the published spike, at
    2.00x: a warning, not the >100 % one). A leg-strength day sits beside them."""
    prev = _week(
        PREV_ISO,
        _s("run", "easy", "tue", "s_chrrp00001", 100), _s("run", "easy", "thu", "s_chrrp00002", 100),
        _s("bike", "endurance", "sat", "s_chrrp00003", 100),
    )
    week = _week(
        ISO,
        _s("run", "easy", "tue", "s_chrrw00001", 100), _s("run", "long", "sat", "s_chrrw00002", 160),
        _s("bike", "endurance", "sun", "s_chrrw00003", 130),
        strength=(strength_session(day="wed", minutes=40, workout_type="lower", sid="s_chrrw00004"),),
    )
    return dict(week=week, prev_week=prev, activities=_runs(80.0))


def _recovery():
    """An easy run every day (no rest day), three bike quality sessions (past the old
    per-sport cap of two) and three VO2max sessions across sports (past the old total cap)."""
    days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    return dict(week=_week(
        ISO,
        *(_s("run", "easy", d, f"s_chrrc000{i:02d}", 40) for i, d in enumerate(days)),
        _s("bike", "over_under", "tue", "s_chrrc00101", 60, pct=100.0),
        _s("bike", "vo2max", "thu", "s_chrrc00102", 60, pct=115.0),
        _s("bike", "vo2max", "sat", "s_chrrc00103", 60, pct=115.0),
        _s("swim", "vo2_aerobic_power", "fri", "s_chrrc00104", 45, pct=100.0),
    ))


def _monotony():
    """Six identical easy runs and a free Sunday: planned monotony 2.4, past the old 2.0."""
    days = ("mon", "tue", "wed", "thu", "fri", "sat")
    return dict(week=_week(ISO, *(_s("run", "easy", d, f"s_chrmo000{i:02d}", 45) for i, d in enumerate(days))))


def _spacing_density():
    """A hard run on the previous Sunday and a hard ride on Monday (the seam); leg strength
    the day before a hard run; hard runs on consecutive days; a hard run the day after a
    long run."""
    prev = _week(PREV_ISO, _s("run", "hills", "sun", "s_chrsp00001", 45, pct=100.0))
    week = _week(
        ISO,
        _s("bike", "over_under", "mon", "s_chrsw00001", 60, pct=100.0),
        _s("run", "hills", "thu", "s_chrsw00002", 45, pct=100.0),
        _s("run", "hills", "fri", "s_chrsw00003", 45, pct=100.0),
        _s("run", "long", "sat", "s_chrsw00004", 100),
        _s("run", "hills", "sun", "s_chrsw00005", 45, pct=100.0),
        strength=(strength_session(day="wed", minutes=45, workout_type="lower", sid="s_chrsw00006"),),
    )
    return dict(week=week, prev_week=prev)


def _spacing_adjacency():
    """Sweet spot the day before a threshold ride; a hard ride and a hard run on one day (a
    brick) and a hard run the day after; a six-day swim gap across the seam."""
    prev = _week(PREV_ISO, _s("swim", "aerobic_endurance", "fri", "s_chrsa00001", 45))
    week = _week(
        ISO,
        _s("bike", "sweet_spot", "mon", "s_chrsb00001", 60, pct=90.0),
        _s("bike", "threshold", "tue", "s_chrsb00002", 60, pct=100.0),
        _s("bike", "over_under", "wed", "s_chrsb00003", 60, pct=100.0),
        _s("run", "hills", "wed", "s_chrsb00004", 40, pct=100.0),
        _s("run", "hills", "thu", "s_chrsb00005", 40, pct=100.0),
        _s("swim", "aerobic_endurance", "thu", "s_chrsb00006", 45),
        _s("swim", "aerobic_endurance", "sat", "s_chrsb00007", 45),
    )
    return dict(week=week, prev_week=prev)


def _prescription():
    """A tempo-labelled session whose structure reads vo2max, heart rate on one-minute reps,
    rides on a stale FTP, and a long run 1.25x the longest of the last 30 days (info)."""
    week = _week(
        ISO,
        session_dict("run", "hills", warmup(10), rep(10, seg(min_=1, pct=95, of="lthr_run"), rest(min_=1)),
                     cooldown(10), sid="s_chrpr00001", day="tue", title="HR hills"),
        session_dict("run", "tempo", warmup(15), rep(6, seg(min_=3, pct=107), rest(min_=2)), cooldown(10),
                     sid="s_chrpr00002", day="thu", title="Tempo Thursday"),
        session_dict("bike", "endurance", seg(min_=90, pct=65), sid="s_chrpr00003", day="sat", title="Long ride"),
        session_dict("run", "long", seg(min_=75, pct=75), sid="s_chrpr00004", day="sun", title="Long run"),
    )
    return dict(week=week, activities=_runs(60.0), anchor_staleness={"ftp": "stale"})


def _commitments():
    """One authored ride a week beside a twice-daily bike commute in both weeks, and a run:
    the scope notes every section writes about the commitments."""
    prev = _week(PREV_ISO, _s("bike", "endurance", "wed", "s_chrcm00001", 65))
    week = _week(
        ISO,
        _s("bike", "endurance", "wed", "s_chrcm00002", 65),
        _s("run", "easy", "tue", "s_chrcm00003", 45),
    )
    occurrences = [
        _commute(MONDAY + dt.timedelta(days=offset), leg) for offset in range(-7, 5) if offset % 7 < 5 for leg in (1, 2)
    ]
    return dict(week=week, prev_week=prev, occurrences=occurrences, activities=_runs(60.0))


CASES = {
    "ramp": _ramp,
    "recovery": _recovery,
    "monotony": _monotony,
    "spacing_density": _spacing_density,
    "spacing_adjacency": _spacing_adjacency,
    "prescription": _prescription,
    "commitments": _commitments,
}


def audit_of(name: str):
    """The published audit of case ``name``."""
    return dated_audit(evidence_date=EVIDENCE, profile=PROFILE, **CASES[name]())


def _check(name: str, text: str) -> None:
    snap = SNAPSHOTS / name
    if UPDATE:
        snap.parent.mkdir(parents=True, exist_ok=True)
        snap.write_text(text, encoding="utf-8", newline="\n")
        pytest.skip(f"updated snapshot {name}")
    assert snap.exists(), f"missing snapshot {name}: run GOLDEN_UPDATE=1 to create it"
    assert text == snap.read_text(encoding="utf-8"), f"the published audit drifted from {name}"


@pytest.mark.parametrize("name", list(CASES))
def test_the_published_audit_is_unchanged(name):
    """The tool's own serialisation (``model_dump(mode="json", exclude_none=True)``)."""
    dump = audit_of(name).model_dump(mode="json", exclude_none=True)
    _check(f"{name}.json", json.dumps(dump, indent=1, ensure_ascii=False) + "\n")


@pytest.mark.parametrize("name", list(CASES))
def test_only_the_four_published_codes_are_served(name):
    codes = {f.code for w in audit_of(name).weeks for f in w.flags}
    assert codes <= {"LONG_RUN_SPIKE", "WORKOUT_TYPE_MISMATCH", "HR_TARGET_UNSUITABLE", "STALE_ANCHOR_TARGETS"}


def test_each_case_still_holds_the_number_behind_its_dropped_flag():
    ramp = audited_week(audit_of("ramp"))
    assert {s.sport: (s.planned_minutes, s.prev_week_minutes) for s in ramp.ramp.sports} == {
        "run": (260.0, 200.0), "bike": (130.0, 100.0), "strength": (40.0, None)}

    recovery = audited_week(audit_of("recovery")).recovery
    assert recovery.rest_days == 0
    assert recovery.quality_count_by_sport == {"bike": 3, "swim": 1}
    assert recovery.vo2_count_total == 3

    assert audited_week(audit_of("monotony")).recovery.planned_monotony == 2.4

    density = audited_week(audit_of("spacing_density")).spacing
    assert [(h.date.isoformat(), h.sport) for h in density.hard_sessions] == [
        ("2026-07-05", "run"), ("2026-07-06", "bike"), ("2026-07-09", "run"), ("2026-07-10", "run"),
        ("2026-07-12", "run"),
    ]
    adjacency = audited_week(audit_of("spacing_adjacency")).spacing
    assert [(h.date.isoformat(), h.sport) for h in adjacency.hard_sessions] == [
        ("2026-07-07", "bike"), ("2026-07-08", "bike"), ("2026-07-08", "run"), ("2026-07-09", "run"),
    ]

    published = {(f.code, f.severity) for w in (audit_of("ramp"), audit_of("prescription")) for f in w.weeks[0].flags}
    assert published == {
        ("LONG_RUN_SPIKE", "warning"), ("WORKOUT_TYPE_MISMATCH", "warning"),
        ("HR_TARGET_UNSUITABLE", "info"), ("STALE_ANCHOR_TARGETS", "warning"),
    }


# ── through the handler /mcp runs, on the store ──────────────────────────────

SUBJECT = "github|audit-characterisation"
CLOCK = dt.datetime(2026, 10, 14, 12, 0, tzinfo=dt.timezone.utc)  # Wednesday of 2026-W42


def test_plan_audit_through_the_handler_is_unchanged():
    """A stored week of runs (two hard ones on consecutive days, a long run far past the
    last month's longest) and one executed hour ten days before, audited as the athlete's
    Claude calls it: the handler's output text, byte for byte."""
    aid = provision_user(SUBJECT)
    with time_machine.travel(CLOCK, tick=False), use_subject(SUBJECT):
        seed_week(week_yaml("2026-W43", [
            endurance_session(sport="run", day="tue", minutes=45, workout_type="easy", sid="s_chrdb00001",
                              title="Easy run"),
            endurance_session(sport="run", day="wed", minutes=50, workout_type="hills", sid="s_chrdb00002",
                              title="Hill reps", percent=105.0),
            endurance_session(sport="run", day="thu", minutes=50, workout_type="hills", sid="s_chrdb00003",
                              title="More hills", percent=105.0),
            endurance_session(sport="run", day="sat", minutes=150, workout_type="long", sid="s_chrdb00004",
                              title="Long run"),
        ]))
    with use_athlete(aid), open_session() as s:
        raw = RawActivity(provider="garmin", provider_activity_id="900077", raw_data={}, generated_by="sync",
                          processed=True)
        s.add(raw)
        s.flush()
        s.add(ActivityResult(
            raw_activity_id=raw.id, sport_type=SportType.RUN,
            started_at=dt.datetime.combine(CLOCK.date() - dt.timedelta(days=10), dt.time(7, 0), tzinfo=dt.timezone.utc),
            duration_minutes=60, distance_km=12.0, load_score=60.0, generated_by="sync", data_tier="full",
        ))
    result = mcp_result(SUBJECT, "plan_audit", {"start": "2026-10-19"}, clock=CLOCK)
    assert not result.is_error, result.output
    _check("handler_w43.txt", result.output + "\n")
