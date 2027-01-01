"""The Profile's Goals card in a real browser: the athlete changes what is theirs in a goal, drops one and adds one,
against the built SPA and the real app.

Each write asserts the server's answer, and the screen is read again after a reload, so nothing here rests on what the
card keeps of its own write. The seed is the gallery athlete's plan: a half-distance triathlon (A), a 10 km road race
(B) before it, and two goals with no race. On a phone, held to the floor every screen meets with a form open: no
sideways scroll, every control named and at least 44 px.
"""

from __future__ import annotations

import datetime as dt
import re

from playwright.sync_api import expect
from sqlalchemy import select

from tests.traen.e2e import gallery_seed as seed
from tests.traen.e2e.conftest import SMOKE_EMAIL
from tests.traen.e2e.page_checks import TIMEOUT, assert_card_floor, sign_in, written
from traen.db.context import use_athlete
from traen.db.plan_item_models import PlanItem
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.plan.revision import item_token
from traen.timezone import athlete_today

RACE, RACE_ID = "10 km road race", "i_galgoal10k01"


def _open(page_factory, base: str):
    """The Profile on a phone; the page, its Goals card and the races listed before the A race."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, plan_items=True, history=False)
    page = page_factory(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    sign_in(page, base, "#/profile")
    goals = page.get_by_role("region", name="Goals")
    before = goals.get_by_role("list", name="Races before Half-distance triathlon")
    expect(_row(before, RACE)).to_be_visible(timeout=TIMEOUT)
    return page, goals, before


def _row(within, title: str):
    """A goal's row, the button that opens it."""
    return within.get_by_role("button", name=re.compile(f"^{re.escape(title)}"))


def _claude_moves(goal_id: str, day: str) -> None:
    """The athlete's Claude moves the goal's day, by its own write."""
    with use_athlete(provision_user(SMOKE_EMAIL)):
        with open_session() as s:
            goal = s.execute(select(PlanItem).where(PlanItem.id == goal_id)).scalar_one()
            content, token = {**goal.content, "id": goal_id, "on": day}, item_token(goal_id, goal.revision)
    seed.claude_writes(SMOKE_EMAIL, {name: value for name, value in content.items() if value is not None}, base=token)


def test_a_goal_is_changed_taken_back_dropped_and_brought_back(page_factory, dashboard_url):
    page, goals, before = _open(page_factory, dashboard_url)
    row = _row(before, RACE)
    row.click()
    assert_card_floor(goals, "the Profile with a goal open")
    goals.get_by_label("Minutes").fill("44")
    goals.get_by_role("group", name="Priority").get_by_role("button", name="C").click()
    with written(page, "PATCH", f"/api/goals/{RACE_ID}") as answer:
        goals.get_by_role("button", name="Save").click()
    assert answer.value.ok, answer.value.text()
    expect(row).to_be_focused()
    page.reload()
    expect(row).to_contain_text("C race", timeout=TIMEOUT)
    expect(row).to_contain_text("44:00")

    row.click()
    expect(goals.get_by_text(re.compile(r"^Changed .+, You$"))).to_be_visible()
    expect(goals.get_by_text("Priority was B")).to_be_visible()
    with written(page, "POST", f"/api/goals/{RACE_ID}/undo") as answer:
        goals.get_by_role("button", name="Undo").click()
    assert answer.value.ok, answer.value.text()
    page.reload()
    expect(row).to_contain_text("B race", timeout=TIMEOUT)
    expect(row).not_to_contain_text("44:00")

    row.click()
    with written(page, "PATCH", f"/api/goals/{RACE_ID}") as answer:
        goals.get_by_role("button", name="Drop goal").click()
    assert answer.value.ok, answer.value.text()
    page.reload()
    goals.get_by_role("button", name="Dropped goals (1)").click(timeout=TIMEOUT)
    expect(row).to_have_count(0)
    assert_card_floor(goals, "the Profile with the dropped goals open")
    with written(page, "PATCH", f"/api/goals/{RACE_ID}") as answer:
        goals.get_by_role("button", name=f"Bring back {RACE}").click()
    assert answer.value.ok, answer.value.text()
    page.reload()
    expect(row).to_contain_text("B race", timeout=TIMEOUT)


def test_a_race_is_added_and_what_was_typed_outlives_a_change_in_between(page_factory, dashboard_url):
    page, goals, before = _open(page_factory, dashboard_url)
    with use_athlete(provision_user(SMOKE_EMAIL)):
        today = athlete_today()
    day, later = ((today + dt.timedelta(days=n)).isoformat() for n in (60, 67))
    goals.get_by_role("button", name="Add a goal").click()
    form = goals.get_by_role("form", name="Add a goal")
    assert_card_floor(goals, "the Profile with a new goal's form")
    form.get_by_label("Name").fill("Harbour swim")
    form.get_by_role("button", name="Add goal").click()
    expect(form.get_by_role("alert")).to_have_text("Choose the day of the race.")
    expect(form.get_by_label("Day")).to_be_focused()
    form.get_by_label("Day").fill(day)
    form.get_by_role("button", name="B", exact=True).click()
    with written(page, "POST", "/api/goals") as answer:
        form.get_by_role("button", name="Add goal").click()
    assert answer.value.status == 201, answer.value.text()
    goal_id = next(g["id"] for g in answer.value.json()["goals"] if g["title"] == "Harbour swim")
    page.reload()
    row = _row(before, "Harbour swim")  # by its day it leads to the A race
    row.click(timeout=TIMEOUT)

    goals.get_by_label("Target, in your own words").fill("Enjoy the water.")
    _claude_moves(goal_id, later)
    with written(page, "PATCH", f"/api/goals/{goal_id}") as answer:
        goals.get_by_role("button", name="Save").click()
    assert (answer.value.status, answer.value.json()["code"]) == (409, "GOAL_CHANGED")
    expect(goals.get_by_role("alert")).to_contain_text("This goal changed while you had it open.")
    expect(goals.get_by_label("Day")).to_have_value(later, timeout=TIMEOUT)  # the page is read again under the form
    expect(goals.get_by_label("Target, in your own words")).to_have_value("Enjoy the water.")
    with written(page, "PATCH", f"/api/goals/{goal_id}") as answer:
        goals.get_by_role("button", name="Save").click()
    assert answer.value.ok, answer.value.text()
    page.reload()
    expect(row).to_contain_text("Enjoy the water.", timeout=TIMEOUT)
