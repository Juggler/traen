"""The Coach cost card (``traen.app.coach_cost``): each month's spend building up day by day, on the cap's UTC
calendar, the newest month first. Invented amounts."""

from __future__ import annotations

import datetime as dt
import secrets
from decimal import Decimal

import pytest

from traen.app.coach_cost import MONTHS, build_cost_view
from traen.db.coach_chat_models import CoachThread
from traen.db.context import use_athlete
from traen.db.cost_models import LLMCostEvent
from traen.db.session import open_session
from traen.db.tenancy import provision_user

NOW = dt.datetime(2026, 12, 20, 19, 0, tzinfo=dt.timezone.utc)


@pytest.fixture
def athlete():
    return provision_user("coach-cost@example.com")


def spend(athlete, *rows: tuple[str, float | None, str]) -> None:
    """Ledger rows, each ``(UTC stamp, cost, consumer)``."""
    with use_athlete(athlete), open_session() as s:
        for stamp, usd, consumer in rows:
            s.add(LLMCostEvent(id="ce_" + secrets.token_hex(5), occurred_at=stamp, consumer=consumer,
                               model="claude-opus-5-5", cost_usd=usd, cost_source="computed" if usd else "unknown"))


def card(athlete, now: dt.datetime = NOW):
    with use_athlete(athlete), open_session() as s:
        return build_cost_view(s, now=now)


def test_with_nothing_spent_the_card_says_so_alone(athlete):
    spend(athlete, ("2026-12-19T08:00:00+00:00", 0.4, "swim:parse"))  # another model call is not the coach's
    view = card(athlete)
    (option,) = view.options
    assert (option.plot, option.value, view.rows) == (None, None, [])
    assert option.takeaway == "Nothing spent on the coach yet."


def test_each_month_runs_from_nothing_on_its_first_day_the_newest_first(athlete):
    spend(athlete,
          ("2026-11-03T10:00:00+00:00", 1.25, "coach:turn"), ("2026-11-03T10:01:00+00:00", 0.5, "coach:compact"),
          ("2026-11-30T23:30:00+00:00", 2.0, "coach:turn"),  # 00:30 on 1 December in Copenhagen: the cap's November
          ("2026-12-02T09:00:00+00:00", 0.75, "coach:turn"), ("2026-12-20T11:30:00+00:00", 4.37, "coach:turn"),
          ("2026-12-20T12:00:00+00:00", 3.0, "swim:parse"))
    view = card(athlete)
    assert [(c.key, c.label) for c in view.rows[0].chips] == [("2026-12", "Dec"), ("2026-11", "Nov")]
    december, november = view.options
    assert (december.value, december.caption) == ("$5.12", "So far in December")
    assert december.takeaway == "Spent on 2 days, the most $4.37 on Sun 20 Dec."
    assert december.plot.today == NOW.date() and len(december.plot.values) == 31
    assert december.plot.values[:3] == [0.0, 0.75, 0.75]
    assert december.plot.values[19] == 5.12 and december.plot.values[20:] == [None] * 11
    assert (november.value, november.caption, november.plot.today) == ("$3.75", "In November", None)
    assert november.plot.values[2] == 1.75 and november.plot.values[-1] == 3.75
    assert november.takeaway == "Spent on 2 days, the most $2.00 on Mon 30 Nov."


def test_the_running_month_names_the_threads_cap(athlete):
    spend(athlete, ("2026-12-20T11:30:00+00:00", 12.5, "coach:turn"))
    with use_athlete(athlete), open_session() as s:
        s.add(CoachThread(monthly_cap_usd=Decimal("60")))
    (option,) = card(athlete).options
    assert option.caption == "So far in December, of a $60.00 cap"


def test_a_call_with_no_price_is_left_out_and_counted_in_a_note(athlete):
    spend(athlete, ("2026-12-20T11:30:00+00:00", 1.0, "coach:turn"), ("2026-12-20T11:31:00+00:00", None, "coach:turn"))
    (option,) = card(athlete).options
    assert option.value == "$1.00"
    assert option.note == "Not counted: 1 model call with no price."


def test_the_chips_reach_back_five_months_and_a_month_with_nothing_says_so(athlete):
    spend(athlete, ("2026-05-10T10:00:00+00:00", 9.0, "coach:turn"), ("2026-12-20T11:30:00+00:00", 1.0, "coach:turn"))
    view = card(athlete, NOW.replace(day=1, hour=0))  # 1 December, before the day's spend
    assert MONTHS == 5
    assert [c.key for c in view.rows[0].chips] == ["2026-12", "2026-11", "2026-10", "2026-09", "2026-08"]
    december, november = view.options[:2]
    assert (december.value, december.plot, december.takeaway) == ("$0.00", None, "Nothing spent in December yet.")
    assert (november.plot, november.takeaway) == (None, "Nothing spent in November.")
