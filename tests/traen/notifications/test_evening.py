"""The evening reminder: one push when a check-in Today asks is still unanswered, never one per
question, never a second the same day, only in the athlete's own evening, under the check-ins switch;
and ``traen notify remind``, the command the evening Job runs.

On the real clock, like the other push tests, with the athlete's zone pinned to a fixed offset that
makes now 20:xx on their clock (``evening``), or 04:xx where the test says so. The transport is
stubbed at the dispatcher's send seam; the check-ins, answers, switches, devices and log are the real
RLS-scoped rows.
"""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select
from typer.testing import CliRunner

from tests.traen.notifications.helpers import capture_sends, configure_push, device_keys
from traen.cli import app
from traen.db.context import use_athlete
from traen.db.notification_models import NotificationLog
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.interactions.store import create_check_in, record_check_in_answer
from traen.notifications import store
from traen.notifications.evening import remind_open_check_ins
from traen.timezone import athlete_today, use_athlete_zone

EMAIL = "evening@example.com"
OTHER = "someone-else@example.com"
PHONE = "https://web.push.apple.com/phone"
OTHER_PHONE = "https://web.push.apple.com/other-phone"


def _zone_at(hour: int) -> dt.timezone:
    """A fixed-offset zone whose clock reads ``hour``:xx now."""
    offset = hour - dt.datetime.now(dt.timezone.utc).hour
    return dt.timezone(dt.timedelta(hours=(offset + 12) % 24 - 12))


@pytest.fixture(autouse=True)
def evening():
    """Every athlete's clock reads 20:xx, over any scope inside the test."""
    with use_athlete_zone(_zone_at(20)):
        yield


def _athlete(subject: str = EMAIL, *endpoints: str) -> object:
    aid = provision_user(subject, email=subject)
    with use_athlete(aid), open_session() as s:
        for endpoint in endpoints or (PHONE,):
            store.upsert_subscription(s, endpoint=endpoint, **device_keys())
    return aid


def _check_in(aid, prompt: str, *, starts: int = 0, on_session=None) -> str:
    with use_athlete(aid), open_session() as s:
        today = athlete_today()
        question, _ = create_check_in(
            s, prompt=prompt, kind="scale_0_10", active_from=(today + dt.timedelta(days=starts)).isoformat(),
            active_to=(today + dt.timedelta(days=14)).isoformat(), why=None, source="mcp", today=today,
            on_session=on_session,
        )
        return question.id


def _answer(aid, question_id: str) -> None:
    with use_athlete(aid), open_session() as s:
        today = athlete_today()
        record_check_in_answer(s, question_id, "2", today.isoformat(), source="dashboard", today=today)


def _logs(aid) -> list[NotificationLog]:
    with use_athlete(aid), open_session() as s:
        return list(s.execute(select(NotificationLog).order_by(NotificationLog.created_at)).scalars())


def test_an_unanswered_check_in_is_pushed_once_and_opens_today(monkeypatch):
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    aid = _athlete()
    _check_in(aid, "Left knee pain 0-10?")
    with use_athlete(aid):
        out = remind_open_check_ins()
        today = athlete_today()
    assert (out.day, out.asked, out.open) == (today, 1, 1)
    assert out.push is not None and out.push.delivered == 1
    [payload] = cap.payloads
    note = payload["notification"]
    assert note["title"] == "Check-in still unanswered" and note["body"] == "Left knee pain 0-10?"
    assert note["navigate"].endswith("/#/today") and note["tag"] == "traen-check-in-reminder"
    [row] = _logs(aid)
    assert (row.kind, row.source_id) == ("check_in_reminder", today.isoformat())


def test_several_open_check_ins_are_one_push_and_an_answered_one_is_left_out(monkeypatch):
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    aid = _athlete()
    _check_in(aid, "Left knee pain 0-10?")
    _check_in(aid, "Sleep quality 0-10?")
    _answer(aid, _check_in(aid, "Legs today 0-10?"))
    with use_athlete(aid):
        out = remind_open_check_ins()
    assert (out.asked, out.open) == (3, 2)
    [payload] = cap.payloads
    assert payload["notification"]["title"] == "2 check-ins still unanswered"
    assert payload["notification"]["body"] == "Left knee pain 0-10? · Sleep quality 0-10?"


def test_nothing_is_pushed_when_every_check_in_is_answered_or_none_is_asked_today(monkeypatch):
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    aid = _athlete()
    _answer(aid, _check_in(aid, "Left knee pain 0-10?"))
    _check_in(aid, "Starts tomorrow 0-10?", starts=1)
    # A session check-in is asked on the days its session is on Today; no run is planned today.
    _check_in(aid, "Worst foot pain on today's run 0-10?", on_session=("run", None))
    with use_athlete(aid):
        out = remind_open_check_ins()
    assert (out.asked, out.open, out.push) == (1, 0, None)
    assert cap.sent == [] and _logs(aid) == []


def test_a_second_run_the_same_day_is_not_a_second_buzz(monkeypatch):
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    aid = _athlete()
    _check_in(aid, "Left knee pain 0-10?")
    with use_athlete(aid):
        assert remind_open_check_ins().push.delivered == 1
        again = remind_open_check_ins()
    assert (again.open, again.skipped, again.push) == (1, "already reminded", None)
    assert len(cap.sent) == 1 and len(_logs(aid)) == 1


def test_an_athlete_whose_clock_is_not_evening_is_not_woken(monkeypatch):
    """The Job fires on Copenhagen's clock; an athlete far east would be pushed at night about a day
    that has just begun (the review of D216)."""
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    aid = _athlete()
    with use_athlete_zone(_zone_at(4)):
        _check_in(aid, "Left knee pain 0-10?")
        with use_athlete(aid):
            out = remind_open_check_ins()
        result = CliRunner().invoke(app, ["notify", "remind", "--all"])
    assert (out.skipped, out.open, out.push) == ("not evening", 0, None) and out.local_time.startswith("04:")
    assert result.exit_code == 0 and "not evening there: not reminded" in result.output
    assert cap.sent == [] and _logs(aid) == []


def test_the_check_ins_switch_silences_the_reminder_too(monkeypatch):
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    aid = _athlete()
    _check_in(aid, "Left knee pain 0-10?")
    with use_athlete(aid), open_session() as s:
        store.set_preferences(s, {"question": False})
    with use_athlete(aid):
        assert remind_open_check_ins().push.skipped == "disabled"
    assert cap.sent == []


def test_a_dry_run_counts_and_sends_nothing(monkeypatch):
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    aid = _athlete()
    _check_in(aid, "Left knee pain 0-10?")
    with use_athlete(aid):
        out = remind_open_check_ins(dry_run=True)
    assert (out.open, out.push) == (1, None)
    assert cap.sent == [] and _logs(aid) == []


def test_the_command_reminds_only_the_athlete_with_an_open_check_in(monkeypatch):
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    open_one = _athlete(EMAIL, PHONE)
    answered = _athlete(OTHER, OTHER_PHONE)
    _check_in(open_one, "Left knee pain 0-10?")
    _answer(answered, _check_in(answered, "Left knee pain 0-10?"))
    result = CliRunner().invoke(app, ["notify", "remind", "--all"])
    assert result.exit_code == 0, result.output
    assert [sub.endpoint for sub, *_ in cap.sent] == [PHONE]
    assert "1 of 1 check-in(s) unanswered · delivered 1 of 1 device(s)" in result.output
    assert "evening: 2 athlete(s), 1 with an unanswered check-in, 1 reminded" in result.output
    assert _logs(answered) == []


def test_the_command_fails_when_push_is_not_configured_and_a_dry_run_still_counts(monkeypatch):
    cap = capture_sends(monkeypatch)
    aid = _athlete()
    _check_in(aid, "Left knee pain 0-10?")
    runner = CliRunner()
    result = runner.invoke(app, ["notify", "remind", "--all"])
    assert result.exit_code == 1 and "not configured" in result.output
    dry = runner.invoke(app, ["notify", "remind", "--athlete", EMAIL, "--dry-run"])
    assert dry.exit_code == 0, dry.output
    assert "1 of 1 check-in(s) unanswered · dry run: nothing sent" in dry.output
    assert cap.sent == []


def test_a_push_that_raised_inside_fails_the_run(monkeypatch):
    """``notify`` never raises: a crash in its read or record step comes back as a skip, which a green
    run would hide from the failed-run alert (the review of D216)."""
    configure_push(monkeypatch)
    capture_sends(monkeypatch)
    aid = _athlete()
    _check_in(aid, "Left knee pain 0-10?")

    def broken(*_a, **_k):
        raise RuntimeError("log insert failed")

    monkeypatch.setattr(store, "record_log", broken)
    result = CliRunner().invoke(app, ["notify", "remind", "--all"])
    assert result.exit_code == 2, result.output
    assert "[FAILED] the push error: RuntimeError" in result.output
    assert "1 failed" in result.output


def test_one_athletes_failing_read_never_stops_the_others(monkeypatch):
    configure_push(monkeypatch)
    cap = capture_sends(monkeypatch)
    _athlete(EMAIL, PHONE)
    other = _athlete(OTHER, OTHER_PHONE)
    _check_in(other, "Left knee pain 0-10?")
    from traen.notifications import evening

    real = evening.due_check_ins

    def due(s, day):  # the athlete with no check-in is the one whose read raises
        found = real(s, day)
        if not found:
            raise RuntimeError("boom")
        return found

    monkeypatch.setattr(evening, "due_check_ins", due)
    result = CliRunner().invoke(app, ["notify", "remind", "--all"])
    assert result.exit_code == 2, result.output
    assert "[FAILED] the read raised RuntimeError" in result.output
    assert [sub.endpoint for sub, *_ in cap.sent] == [OTHER_PHONE]
