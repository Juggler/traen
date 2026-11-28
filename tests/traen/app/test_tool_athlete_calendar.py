"""Every day the agent tool adapters publish is the ATHLETE'S day (issue #206).

The core has had one calendar since audit §2.14 (`traen.timezone`), but the tool
wrappers computed host-local / UTC dates and handed them IN as explicit anchors,
which overrides the athlete-local default the core would have chosen. The proven
case is `sync_status`, reproduced verbatim below; the rest of this file is the
audit that issue asked for, one section per acceptance item.

**How every test here is written, and why.** The process zone is pinned to UTC
(`utc_process_zone`, autouse) so it can never accidentally agree with the zone
under test: a tool that still reads the host would answer UTC and fail. The clock
is frozen with `time_machine` at an instant where the athlete's calendar and the
UTC calendar disagree — that band is the only place the defect is visible, and a
UTC CI runner at an arbitrary hour cannot see it otherwise. Expectations go
through `athlete_today()` / `athlete_day()`, never `date.today()`: a day-keyed
assertion seeded from the host date passes for ~22 hours a day and is not a test
of the boundary (the rule PR #198 made structural for `sync_health`).

Zones are chosen for their offsets, not their populations: `Pacific/Kiritimati`
is +14 (the extreme positive), `Pacific/Midway` is −11 (the extreme negative),
and `Europe/Copenhagen` carries the DST transition.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
import time_machine

import traen.timezone as tzmod
from tests.traen.activity_fixtures import add_activity
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user, resolve_athlete_id, use_subject
from traen.enums import SportType
from traen.timezone import athlete_day, athlete_today, use_athlete_zone

KIRITIMATI = "Pacific/Kiritimati"  # UTC+14, the extreme positive offset
MIDWAY = "Pacific/Midway"  # UTC−11, the extreme negative offset
COPENHAGEN = "Europe/Copenhagen"  # +02:00 / +01:00 — the DST case

ALICE = "github|alice"
BOB = "github|bob"


@pytest.fixture(autouse=True)
def _names_its_surface():
    """A tool call names its calling surface. These carry the deleted coach chat's label."""
    with use_tool_caller("chat"):
        yield


@pytest.fixture(autouse=True)
def utc_process_zone(monkeypatch):
    """Pin the PROCESS zone to UTC for every test in this file.

    Without it a green run proves nothing on a UTC host: the athlete zone and the
    fallback would coincide and a tool still reading `local_zone()` would pass.
    With it, any answer on the UTC calendar is a failure by construction."""
    monkeypatch.setattr(tzmod, "local_zone", lambda: dt.timezone.utc)


def _at(instant: str):
    """Freeze the clock at an ISO UTC instant (`tick=False` — a day key must not
    move underneath an assertion)."""
    return time_machine.travel(dt.datetime.fromisoformat(instant).replace(tzinfo=dt.UTC), tick=False)


def _seed_activity(athlete_id, started_at: dt.datetime, *, key: str = "g-tz-1") -> None:
    """One synced ride at a UTC instant, so a date projection has something to
    project. `started_at` is stored naive-UTC, exactly as the sync writes it."""
    with use_athlete(athlete_id), open_session() as s:
        add_activity(s, started_at.replace(tzinfo=None), sport=SportType.BIKE, minutes=60, key=key,
                     distance_km=30.0, load_score=80.0)


# ── the issue's own reproduction ─────────────────────────────────────────────


def test_sync_status_reports_the_athletes_day_not_the_hosts():
    """The reproduction from issue #206, verbatim.

    At 2026-09-05 12:00 UTC a Pacific/Kiritimati athlete is already on 6
    September. `sync_status` passed `dt.date.today()` into `check_sync_health`,
    whose own default is `athlete_today()` — an explicit host anchor overriding a
    correct athlete-local default — so `checked_on` named the server's day and
    every staleness window inside it was measured from the wrong end."""
    provision_user(ALICE)
    with _at("2026-09-05T12:00"), use_subject(ALICE), use_athlete_zone(KIRITIMATI):
        assert athlete_today().isoformat() == "2026-09-06"
        assert tools.sync_status()["checked_on"] == "2026-09-06"


def test_sync_status_reports_the_athletes_day_in_a_negative_offset():
    """The mirror case. At 2026-09-06 05:00 UTC a Pacific/Midway athlete is still
    on 5 September — the host date is a day AHEAD, not behind."""
    provision_user(ALICE)
    with _at("2026-09-06T05:00"), use_subject(ALICE), use_athlete_zone(MIDWAY):
        assert athlete_today().isoformat() == "2026-09-05"
        assert tools.sync_status()["checked_on"] == "2026-09-05"


def test_sync_status_matches_the_core_under_the_same_athlete_context():
    """Tool output against core output, in one context — the acceptance item that
    catches a tool re-deriving what the core already answers correctly."""
    from traen.analytics.sync_health import check_sync_health

    athlete = provision_user(ALICE)
    with _at("2026-09-05T12:00"), use_athlete_zone(KIRITIMATI):
        with use_subject(ALICE):
            tool = tools.sync_status()
        with use_athlete(athlete), open_session() as s:
            core = check_sync_health(s).agent_view()
        # Asserted INSIDE the frozen clock: `athlete_today()` evaluated after it
        # is the real host date, and this comparison would then be against the
        # very calendar the test exists to distrust.
        assert tool["checked_on"] == core["checked_on"] == athlete_today().isoformat()


# ── cross-midnight, both directions, and the DST transition ──────────────────


@pytest.mark.parametrize(
    ("instant", "zone", "expected"),
    [
        # +14: the athlete is on TOMORROW's date relative to UTC.
        ("2026-09-05T12:00", KIRITIMATI, "2026-09-06"),
        # −11: the athlete is on YESTERDAY's date relative to UTC.
        ("2026-09-06T05:00", MIDWAY, "2026-09-05"),
        # +02:00 (CEST) just after local midnight — the 22:00-to-00:00 UTC band
        # that has produced this defect four times (b5ff3d60:wiki/history/improvement-pipeline/CROSS_GAP_NOTES.md).
        ("2026-09-05T22:30", COPENHAGEN, "2026-09-06"),
    ],
)
def test_the_day_key_crosses_midnight_on_the_athletes_calendar(instant, zone, expected):
    from traen.analytics.week import current_iso_week

    provision_user(ALICE)
    with _at(instant), use_subject(ALICE), use_athlete_zone(zone):
        assert athlete_today().isoformat() == expected
        assert tools.sync_status()["checked_on"] == expected
        # Tool output against core output in the SAME context: `week_review`'s
        # default week is exactly the core's `current_iso_week()`, not a week the
        # adapter re-derived on its own calendar.
        assert tools.week_review()["week"] == current_iso_week()


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        # Copenhagen's DST ends 2026-10-25 at 01:00 UTC (03:00 CEST → 02:00 CET).
        # Before it, +02:00 puts 22:30 UTC just past local midnight…
        ("2026-10-24T22:30", "2026-10-25"),
        # …and 24 hours later, at +01:00, the SAME wall clock is still 25 October.
        # A fixed +02:00 would answer 2026-10-26 here; only converting with each
        # date's own offset gives 25 October twice.
        ("2026-10-25T22:30", "2026-10-25"),
    ],
)
def test_the_day_key_survives_a_dst_transition(instant, expected):
    """Stored zone, not the override: the whole path — the column, the provider
    `use_athlete` installs, the conversion — has to hold across the change."""
    provision_user(ALICE)
    with _at(instant), use_subject(ALICE):
        tools.set_athlete_timezone(COPENHAGEN)
        assert tools.sync_status()["checked_on"] == expected
        assert tools.week_review()["week"] == "2026-W43"
        with use_athlete(resolve_athlete_id(ALICE)):
            assert athlete_today().isoformat() == expected


def test_the_anchor_horizon_ends_the_local_day_across_the_dst_change():
    """`_anchor_horizon` is the seam between an athlete-local DAY and the
    naive-UTC INSTANT the threshold pipeline filters on.

    Handing the pipeline a bare local date would stamp `time.max` on it and read
    the local day-number as a UTC one — for a negative offset that lands the
    horizon |offset| hours BEFORE the athlete's midnight, hiding an anchor
    derived from their own evening session. Each bound converts with its own
    date's offset, which is what makes the DST day 23 hours long here."""
    from traen.app.tools.reads import _anchor_horizon

    with use_athlete_zone(COPENHAGEN):
        # 25 October ends at 00:00 CET = 23:00 UTC (the day the clocks went back).
        assert _anchor_horizon(dt.date(2026, 10, 25)) == dt.datetime(2026, 10, 25, 22, 59, 59, 999999)
        # An ordinary CEST day ends at 00:00 CEST = 22:00 UTC.
        assert _anchor_horizon(dt.date(2026, 9, 5)) == dt.datetime(2026, 9, 5, 21, 59, 59, 999999)
    with use_athlete_zone(MIDWAY):
        # −11: the local day ends ELEVEN HOURS AFTER the UTC one. Stamping
        # `time.max` on the bare date would cut the athlete's evening off.
        assert _anchor_horizon(dt.date(2026, 9, 5)) == dt.datetime(2026, 9, 6, 10, 59, 59, 999999)


# ── the Sunday/Monday week selection ─────────────────────────────────────────


def test_week_review_selects_the_athletes_iso_week_over_a_monday_boundary():
    """At 2026-09-06 12:00 UTC it is Sunday of W36 for the server and Monday of
    W37 for a +14 athlete. `current_iso_week()` already anchors on
    `athlete_today()` — but `week_review` called it BEFORE entering the athlete
    scope, where that helper falls through to the process zone, so the athlete
    was handed the week they had just left.

    **The zone here comes from the STORE, never `use_athlete_zone`.** That
    override beats the scope and is installed for the whole block, so it also
    answers OUTSIDE `athlete_context()` — which is exactly the position under
    test. Only a stored zone, resolved by `use_athlete`, can tell the two apart."""
    provision_user(ALICE)
    with _at("2026-09-06T12:00"), use_subject(ALICE):
        tools.set_athlete_timezone(KIRITIMATI)
        assert tools.week_review()["week"] == "2026-W37"
        # …and "last" is the week that just closed on the athlete's Sunday.
        assert tools.week_review(iso_week="last")["week"] == "2026-W36"
        # The process zone, which resolves the helper OUTSIDE the scope, is a
        # whole week away from both answers: that gap is the defect.
        assert athlete_today().strftime("%A") == "Sunday"  # no scope, so UTC
        with use_athlete(resolve_athlete_id(ALICE)):
            assert athlete_today().strftime("%A") == "Monday"


def test_week_review_selects_the_athletes_iso_week_over_a_sunday_boundary():
    """The negative mirror: 2026-09-07 02:00 UTC is Monday of W37 for the server
    and still Sunday of W36 for a −11 athlete, whose week is not over. Stored
    zone again, for the reason above."""
    provision_user(ALICE)
    with _at("2026-09-07T02:00"), use_subject(ALICE):
        tools.set_athlete_timezone(MIDWAY)
        assert tools.week_review()["week"] == "2026-W36"
        assert tools.week_review(iso_week="last")["week"] == "2026-W35"
        assert athlete_today().strftime("%A") == "Monday"  # no scope, so UTC
        with use_athlete(resolve_athlete_id(ALICE)):
            assert athlete_today().strftime("%A") == "Sunday"


def test_an_explicit_week_is_never_reinterpreted():
    """The override half of the same acceptance item."""
    provision_user(ALICE)
    with _at("2026-09-06T12:00"), use_subject(ALICE):
        tools.set_athlete_timezone(KIRITIMATI)
        assert tools.week_review(iso_week="2026-W20")["week"] == "2026-W20"


# ── two athletes, two persisted zones, one process ───────────────────────────


def test_two_athletes_with_different_stored_zones_get_their_own_days():
    """No context leakage, and the zones come from the STORE, not an override.

    Both athletes are read in the same process at the same instant, then read
    again in the reverse order: a zone cached or leaked from the first scope
    would show up as the second athlete inheriting it (`use_athlete` installs the
    zone as a provider and resets it on exit, and this is what proves it)."""
    provision_user(ALICE)
    provision_user(BOB)
    # 10:30 UTC is the one hour of the day in which +14 has already rolled over
    # and −11 has not yet caught up: three different dates in one instant.
    with _at("2026-09-05T10:30"):
        with use_subject(ALICE):
            tools.set_athlete_timezone(KIRITIMATI)
        with use_subject(BOB):
            tools.set_athlete_timezone(MIDWAY)

        # Alice is on 6 September, Bob on 4 September — 2 days apart, and the
        # process (UTC) agrees with NEITHER.
        with use_subject(ALICE):
            assert tools.sync_status()["checked_on"] == "2026-09-06"
        with use_subject(BOB):
            assert tools.sync_status()["checked_on"] == "2026-09-04"
        # Reverse the order: the answers do not move.
        with use_subject(BOB):
            assert tools.sync_status()["checked_on"] == "2026-09-04"
        with use_subject(ALICE):
            assert tools.sync_status()["checked_on"] == "2026-09-06"
        # And nothing survived the scopes: outside them the process zone answers.
        assert athlete_today().isoformat() == "2026-09-05"


def test_a_stored_zone_reaches_a_nested_read_without_an_override():
    """The same store-driven path through a tool that projects an activity date,
    proving the zone is resolved from `athletes.timezone` inside the scope."""
    athlete = provision_user(ALICE)
    started = dt.datetime(2026, 9, 5, 22, 30, tzinfo=dt.UTC)
    _seed_activity(athlete, started)
    with _at("2026-09-06T09:00"):
        with use_subject(ALICE):
            tools.set_athlete_timezone(KIRITIMATI)
            rows = tools.recent_activities()["activities"].splitlines()
        with use_athlete(athlete):
            expected = athlete_day(started).isoformat()
    assert expected == "2026-09-06"  # 12:30 on the 6th in Kiritimati
    assert any(expected in line for line in rows[1:])


# ── the recent-activity date projection ──────────────────────────────────────


def test_the_recent_activity_date_is_the_athletes_day_not_the_utc_instants():
    """`_row_dict` published `started_at.date()` — the UTC calendar — while
    `week_review`, the load days and the plan match all put the same session on
    the athlete's local day. One activity, two dates, two surfaces."""
    athlete = provision_user(ALICE)
    started = dt.datetime(2026, 9, 5, 22, 30, tzinfo=dt.UTC)  # 00:30 on the 6th in CPH
    _seed_activity(athlete, started)
    with _at("2026-09-06T09:00"), use_subject(ALICE), use_athlete_zone(COPENHAGEN):
        rows = tools.recent_activities()["activities"].splitlines()
        header, row = rows[0].split("\t"), rows[1].split("\t")
        assert row[header.index("date")] == "2026-09-06" == athlete_day(started).isoformat()
        # …and the same day through the detail read, which shares `_row_dict`.
        assert tools.activity_detail("g-tz-1")["date"] == "2026-09-06"
        # `sync_status` projects the newest activity the same way.
        assert tools.sync_status()["latest_activity"] == "2026-09-06"


# ── the daily message quota day key (the key issue #207 builds on) ───────────


def test_the_dashboard_state_fallback_uses_the_same_day_key():
    """The REST reader's fallback (`interactions_api._today`), for the request
    that arrives without the browser's own local date: a check-in asked only on the
    athlete's day is on the state, which the host's day would have missed."""
    from traen.app import interactions_api
    from traen.interactions import store

    athlete = provision_user(ALICE, email="alice@example.com")
    with _at("2026-09-05T12:00"), use_athlete_zone(KIRITIMATI):
        assert athlete_today().isoformat() == "2026-09-06"
        with use_athlete(athlete), open_session() as s:
            qid = store.create_question(s, "Left knee pain 0-10?", "scale_0_10", "2026-09-06", "2026-09-06",
                                        "daily").id
        state = interactions_api.state(date=None, athlete_id=athlete)
    assert [q["id"] for q in state["due_questions"]] == [qid]


# ── question windows: the status pivot and the ask window ────────────────────


def test_ending_an_ended_check_in_keeps_its_end_and_adds_no_missing_days():
    """A second end leaves an earlier end where it is. Moving it forward to the
    athlete's new yesterday re-opened the days between, and each read as a missed
    check-in on the dashboard — days the check-in had stopped asking. Since the MCP
    pivot the end is ``update_check_in(end=true)``, which keeps the rule."""
    from traen.interactions import store

    athlete = provision_user(ALICE)
    with use_subject(ALICE), use_athlete_zone(KIRITIMATI):
        with _at("2026-09-05T12:00"):  # the 6th in Kiritimati
            created = tools.create_check_in(
                prompt="Right achilles morning stiffness 0-10?", kind="scale_0_10",
                active_from="2026-09-01", active_to="2026-09-30",
            )
            with use_athlete(athlete), open_session() as s:
                for day in range(1, 6):  # answered every day, 1–5 September
                    store.record_check_in_answer(s, created["id"], "2", f"2026-09-0{day}", source="dashboard",
                                                 today=athlete_today())
            first = tools.update_check_in(created["id"], end=True)
        # An open check-in ends on the athlete's yesterday.
        assert first["active_to"] == "2026-09-05" and first["status"] == "ended"
        with _at("2026-09-09T12:00"):  # the 10th in Kiritimati: yesterday is the 9th
            second = tools.update_check_in(created["id"], end=True)
            [listed] = tools.list_interactions()["check_ins"]
            with use_athlete(athlete), open_session() as s:
                assert store.get_question(s, created["id"]).active_to == "2026-09-05"
    assert second["active_to"] == "2026-09-05"
    assert listed["id"] == created["id"] and listed["active_to"] == "2026-09-05"
    assert listed["missing_days"] == []  # not 6–9 September, which it never asked


# ── explicit caller anchors are preserved ────────────────────────────────────


def test_the_forecast_anchors_on_the_athletes_day(monkeypatch):
    """The tool projects from the athlete's today and takes no anchor of its own (the MCP
    pivot, WP3b); the core's historical anchor has no caller since WP29 step 6c."""
    from traen.analytics.forecast.models import ForecastResult, SeedState

    seen: list[dt.date] = []

    def _fake(session, *, anchor_date, draft):
        seen.append(anchor_date)
        return ForecastResult(seed=SeedState(anchor_date=anchor_date))

    monkeypatch.setattr("traen.coach.forecast_read.build_forecast", _fake)

    provision_user(ALICE)
    with _at("2026-09-05T12:00"), use_subject(ALICE), use_athlete_zone(KIRITIMATI):
        assert tools.training_forecast()["seed"]["anchor_date"] == "2026-09-06"
    assert seen == [dt.date(2026, 9, 6)]


def test_a_declared_threshold_dates_itself_on_the_athletes_day():
    """`declared_date` omitted means "today", and every staleness band is counted
    off it. An explicit one is the athlete's own recollection and stands."""
    provision_user(ALICE)
    with _at("2026-09-05T12:00"), use_subject(ALICE), use_athlete_zone(KIRITIMATI):
        out = tools.declare_threshold(sport="bike", anchor="ftp", value=290.0, note="race 20min")
        assert out["source_date"] == "2026-09-06"
        older = tools.declare_threshold(
            sport="run", anchor="lthr_run", value=180.0,
            declared_date="2026-08-21", note="field test",
        )
        assert older["source_date"] == "2026-08-21"


# ── UTC instants stay UTC instants ───────────────────────────────────────────


def test_audit_instants_are_not_moved_onto_the_athletes_calendar():
    """The other half of the rule: an instant timestamp and an athlete-local
    calendar key have different jobs, and moving the first is a regression.
    `last_sync_completed_at` is when the sync process finished: the same instant,
    now stated with its offset on the athlete's clock. It was the naive UTC clock
    face, which an ISO reader takes for local time (the 2026-10 bug hunt, BH-38)."""
    athlete = provision_user(ALICE)
    from traen.db.models import SyncRun

    completed = dt.datetime(2026, 9, 5, 23, 15)
    with use_athlete(athlete), open_session() as s:
        s.add(SyncRun(
            id=uuid.uuid4(), window_start=dt.date(2026, 9, 1), window_end=dt.date(2026, 9, 5),
            status="ok", completed_at=completed,
        ))
    with _at("2026-09-06T05:00"), use_subject(ALICE), use_athlete_zone(KIRITIMATI):
        payload = tools.sync_status()
    # The athlete's day has rolled twice past this instant; the instant has not.
    assert payload["checked_on"] == "2026-09-06"
    published = dt.datetime.fromisoformat(payload["last_sync_completed_at"])
    assert published.tzinfo is not None and published == completed.replace(tzinfo=dt.UTC)
    assert payload["last_sync_completed_at"] == "2026-09-06T13:15:00+14:00"
