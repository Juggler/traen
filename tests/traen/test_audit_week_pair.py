"""Auditing a PAIR of drafts against their own shared boundary (issue #266).

THE SCENARIO IS THE ISSUE'S OWN, dated so it can be checked by eye. 2026-W37 is
Mon 7 - Sun 13 September; 2026-W38 is Mon 14 - Sun 20.

* the STORED W37 has one bike session, Wednesday 9 September;
* the PROPOSED W37 keeps it and adds Saturday 12 September;
* the PROPOSED W38 has bike work on Wednesday 16 September.

The weekly authors both weeks jointly and audits both BEFORE committing either.
`plan_audit` could replace only one week in its view, so W38's draft audit
loaded the STORED W37 and reported `SPORT_GAP_LONG` — seven days, 9 to 16
September — about a boundary that would not exist once the pair was saved: the
proposed pair's gaps are three days and four. The run that met this discounted
the warning as one that would disappear, and happened to be right; the same
workflow cannot distinguish that case from the opposite one.

Both directions are one fact: a phantom finding against the week about to be
replaced (the bike gap), and a genuine conflict the pair CREATES, invisible against
the stored week (a hard run added to Sunday 13 September, one day before W38's Monday
hard run). The published audit takes one draft of any span, so the pair is one draft;
this pins the second direction in the numbers it serves. (The week audit's
``prev_week_yaml`` tests, which pinned both against the doctrine's flags, went with
it in the 2026-10 cleanup.) The draft is a preview: it reads, it writes nothing, and
committing the pair is still two writes that can succeed and fail independently.
"""

from __future__ import annotations

import datetime as dt

import pytest
import time_machine
import yaml

from tests.traen.audit_yaml import endurance_session, week_yaml
from tests.traen.plan_rows import parse_week_text, week_token_for
from tests.traen.plan_seed import seed_macro, seed_week
from traen.app import tools
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.plan.dates import session_date

W37 = "2026-W37"
W38 = "2026-W38"
SEP_16 = dt.date(2026, 9, 16)

#: Deliberately roomy: this module is about boundaries between weeks, not budgets.
MACRO_YAML = """\
athlete_profile:
  name: "Test Athlete"
goal_races: []
blocks:
  - name: "Base"
    start_date: "2026-09-07"
    end_date: "2026-09-20"
    focus: aerobic_base
weekly_availability:
  mon: 4.0
  tue: 4.0
  wed: 4.0
  thu: 4.0
  fri: 4.0
  sat: 4.0
  sun: 4.0
"""


def _bike(day: str, sid: str, minutes: float = 60.0) -> str:
    return endurance_session(
        sport="bike", day=day, minutes=minutes, workout_type="endurance", sid=sid,
    )


def _hard_run(day: str, sid: str) -> str:
    return endurance_session(
        sport="run", day=day, minutes=45, workout_type="hills", sid=sid, percent=100.0,
    )


# The three weeks of the scenario.
STORED_W37 = week_yaml(W37, [_bike("wed", "s_pair000001")])
PROPOSED_W37 = week_yaml(W37, [
    _bike("wed", "s_pair000001"),
    _bike("sat", "s_pair000002"),
    _hard_run("sun", "s_pair000003"),
])
PROPOSED_W38 = week_yaml(W38, [
    _hard_run("mon", "s_pair000004"),
    _bike("wed", "s_pair000005"),
])


SUBJECT = "github|week-pair-tests"


@pytest.fixture(autouse=True)
def _boundary():
    """ONE autouse boundary fixture for the module: the caller's subject, and a
    pinned clock.

    The subject, because the MCP tools resolve the CALLER's — that is the
    surface the coach audits and writes on — mapped to the suite's default
    athlete so every other helper here reads the same tenant.

    The clock, because `plan_audit` resolves `evidence_date` from the real today
    at the tool boundary (#226/#206) and this module's weeks are dated by hand.
    Midday UTC, never midnight: CI runs UTC at an arbitrary hour and this box is
    +2, so a boundary instant is the difference between a deterministic module
    and one that goes red after 22:00Z.
    """
    provision_user(SUBJECT, athlete_id=DEFAULT_ATHLETE_ID)
    with time_machine.travel(dt.datetime(2026, 9, 6, 12, 0, tzinfo=dt.timezone.utc), tick=False):
        with use_subject(SUBJECT):
            yield


@pytest.fixture()
def seeded():
    """The macro, plus the stored W37 the pair is about to replace."""
    seed_macro(MACRO_YAML, reason="seed")
    seed_week(STORED_W37, base_revision="new", reason="last Sunday's skeleton")


# ── the published audit: one draft holds the pair ────────────────────────────


def _items(*week_yaml_texts: str) -> list[str]:
    """Whole draft weeks as ``put_sessions`` items: each session with its ISO date."""
    items = []
    for text in week_yaml_texts:
        week = parse_week_text(text)
        for session in week.sessions:
            raw = session.model_dump(mode="json", exclude_none=True)
            raw["day"] = session_date(week.iso_week, session.day).isoformat()
            items.append(yaml.safe_dump(raw, sort_keys=False))
    return items


def test_the_published_audit_reads_the_seam_against_the_drafted_neighbour(seeded):
    """``plan_audit`` lays one draft of any span over the stored plan, so the pair is one
    draft, and W38's neighbour is the drafted W37 wherever the draft holds it. The hard run
    the pair adds on Sunday 13 September is across the seam from W38's Monday hard run;
    audited against the stored W37, the seam holds no run at all — the REVERSE case above,
    in the numbers the published audit serves (the hard sessions, not the doctrine's flag),
    and the week-over-week comparison reads the same neighbour. Once both weeks are written,
    the stored pair reads the same seam."""

    def _w38(report: dict) -> dict:
        return next(w for w in report["weeks"] if w["iso_week"] == W38)

    def _seam(report: dict) -> list[tuple]:
        return [(h["date"], h["sport"], h["from_previous_week"]) for h in _w38(report)["spacing"]["hard_sessions"]]

    def _prev_bike_minutes(report: dict) -> float:
        return next(s for s in _w38(report)["ramp"]["sports"] if s["sport"] == "bike")["prev_week_minutes"]

    against_stored = tools.plan_audit(start=SEP_16.isoformat(), draft={"items": _items(PROPOSED_W38)})
    assert _seam(against_stored) == [("2026-09-14", "run", False)]
    assert _prev_bike_minutes(against_stored) == 60.0  # the stored W37's one ride

    against_pair = tools.plan_audit(start=SEP_16.isoformat(), draft={"items": _items(PROPOSED_W37, PROPOSED_W38)})
    assert [w["iso_week"] for w in against_pair["weeks"]] == [W38]
    assert _seam(against_pair) == [("2026-09-13", "run", True), ("2026-09-14", "run", False)]
    assert _prev_bike_minutes(against_pair) == 120.0  # the drafted W37's two rides

    # After both writes, the same call with no draft reads the stored pair: the same seam.
    with use_athlete(DEFAULT_ATHLETE_ID), open_session() as s:
        token = week_token_for(s, W37)
    seed_week(PROPOSED_W37, base_revision=token, reason="commit W+1")
    seed_week(PROPOSED_W38, base_revision="new", reason="commit W+2")
    stored_pair = tools.plan_audit(start=SEP_16.isoformat())
    assert _seam(stored_pair) == [("2026-09-13", "run", True), ("2026-09-14", "run", False)]
    assert _prev_bike_minutes(stored_pair) == 120.0
