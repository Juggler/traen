"""The Profile's My week in a real browser: the athlete says what they can do when, and the Calendar reads each planned
day against it, against the built SPA and the real app.

Each write asserts the server's answer, and the screen is read again after a reload, so nothing here rests on what the
card keeps of its own write. The seed is the gallery athlete's plan: an easy run of 45 minutes today and a swim in two
days, and no week of their own. On a phone, held to the floor every screen meets with a form open: no sideways scroll,
every control named and at least 44 px.
"""

from __future__ import annotations

import datetime as dt
import re

from playwright.sync_api import expect

from tests.traen.e2e import gallery_seed as seed
from tests.traen.e2e.conftest import SMOKE_EMAIL
from tests.traen.e2e.page_checks import TIMEOUT, assert_card_floor, assert_floor, sign_in, written
from traen.db.context import use_athlete
from traen.db.tenancy import provision_user
from traen.plan.revision import item_token
from traen.timezone import athlete_today


def _open(page_factory, base: str, **viewport):
    """The Profile on a phone; the page and its My week card."""
    page = page_factory(viewport={"width": 390, "height": 844} | viewport, has_touch=True, is_mobile=True)
    sign_in(page, base, "#/profile")
    week = page.get_by_role("region", name="My week")
    expect(week).to_be_visible(timeout=TIMEOUT)
    return page, week


def _today() -> dt.date:
    with use_athlete(provision_user(SMOKE_EMAIL)):
        return athlete_today()


def _on_the_calendar(page, base: str, day: dt.date):
    """What the Calendar says of a planned day beside what it holds."""
    page.goto(f"{base}/#/calendar/{(day - dt.timedelta(days=day.weekday())).isoformat()}")
    held = page.locator(f'li.day[data-day="{day.isoformat()}"]')
    expect(held).to_be_visible(timeout=TIMEOUT)
    return held.locator(".outside")


def test_the_athlete_says_their_week_and_the_calendar_reads_each_day_against_it(page_factory, dashboard_url):
    seed.seed_gallery_athlete(SMOKE_EMAIL, plan_items=True, history=False)
    today = _today()
    page, week = _open(page_factory, dashboard_url)
    week.get_by_role("button", name="Set your time per day").click()
    week.get_by_label("Monday").select_option("30")
    assert_card_floor(week, "the Profile with the time per day open")
    week.get_by_role("button", name="Use Mon's time Tue–Fri").click()
    for day in ("Saturday", "Sunday"):
        week.get_by_label(day).select_option("30")
    with written(page, "POST", "/api/schedule") as answer:
        week.get_by_role("button", name="Save").click()
    assert answer.value.status == 201, answer.value.text()

    week.get_by_role("button", name="Add a fixed session").click()
    form = week.get_by_role("form", name="Add a fixed session")
    assert_card_floor(week, "the Profile with a new fixed session's form")
    form.get_by_label("Name").fill("Rowing club")
    form.get_by_role("button", name=today.strftime("%A")).click()
    form.get_by_role("button", name="Other").click()
    form.get_by_label("How long, in minutes").fill("60")
    with written(page, "POST", "/api/schedule") as answer:
        form.get_by_role("button", name="Add").click()
    assert answer.value.status == 201, answer.value.text()

    swim_day = today + dt.timedelta(days=2)
    week.get_by_role("button", name="Add a trip or a closure").click()
    form = week.get_by_role("form", name="Add a trip or a closure")
    assert_card_floor(week, "the Profile with a new trip's form")
    form.get_by_label("Name").fill("Pool closed")
    form.get_by_label("First day").fill(swim_day.isoformat())
    form.get_by_label("Last day").fill(swim_day.isoformat())
    form.get_by_role("button", name="Swim").click()
    with written(page, "POST", "/api/schedule") as answer:
        form.get_by_role("button", name="Add").click()
    assert answer.value.status == 201, answer.value.text()

    page.reload()
    expect(week.get_by_role("button", name=re.compile("Rowing club, 1 h"))).to_be_visible(timeout=TIMEOUT)
    expect(week.get_by_role("button", name=re.compile("Pool closed"))).to_contain_text("No swimming")
    assert_card_floor(week, "the Profile with a week said")
    said = [(today, ["1:15 h over your 30 min, with Rowing club"]),
            (swim_day, ["16 min over your 30 min", "No swimming this day"])]
    for day, lines in said:
        expect(_on_the_calendar(page, dashboard_url, day)).to_have_text(lines, timeout=TIMEOUT)
        assert_floor(page, "the Calendar with a day over its time")
    # The four weeks of a wide screen say the same.
    wide = page_factory(viewport={"width": 1440, "height": 900})
    sign_in(wide, dashboard_url)
    for day, lines in said:
        expect(_on_the_calendar(wide, dashboard_url, day)).to_have_text(lines, timeout=TIMEOUT)
    assert_floor(wide, "the wide Calendar with a day over its time")


def test_an_entry_the_coach_changed_meanwhile_is_changed_undone_removed_and_brought_back(page_factory, dashboard_url):
    seed.seed_gallery_athlete(SMOKE_EMAIL, plan_items=True, history=False)
    club = {"kind": "schedule", "status": "standing", "schedule_type": "fixed", "title": "Rowing club",
            "weekday": "tue", "sport": "other", "minutes": 60, "coached": True, "note": "not stated"}
    entry_id = seed.claude_writes(SMOKE_EMAIL, club)
    page, week = _open(page_factory, dashboard_url)
    row = week.get_by_role("button", name=re.compile("day Rowing club"))  # "Tuesday Rowing club, 1 h …"
    row.click()
    expect(week.get_by_text(re.compile(r"^Added .+, Your Claude$"))).to_be_visible()
    week.get_by_label("How long, in minutes").fill("75")
    seed.claude_writes(SMOKE_EMAIL, {**club, "id": entry_id, "weekday": "thu"}, base=item_token(entry_id, 1))
    path = f"/api/schedule/{entry_id}"
    with written(page, "PATCH", path) as answer:
        week.get_by_role("button", name="Save").click()
    assert (answer.value.status, answer.value.json()["code"]) == (409, "ENTRY_CHANGED")
    expect(week.get_by_role("alert")).to_contain_text("changed while you had it open")
    # The page is read again under the form, what was typed still in it.
    expect(week.get_by_role("button", name="Thursday", exact=True)).to_have_attribute(
        "aria-pressed", "true", timeout=TIMEOUT)
    expect(week.get_by_label("How long, in minutes")).to_have_value("75")
    with written(page, "PATCH", path) as answer:
        week.get_by_role("button", name="Save").click()
    assert answer.value.ok, answer.value.text()
    expect(row).to_be_focused()
    page.reload()
    expect(row).to_contain_text("Rowing club, 1:15 h", timeout=TIMEOUT)

    row.click()
    expect(week.get_by_text(re.compile(r"^Changed .+, You$"))).to_be_visible()
    with written(page, "POST", f"{path}/undo") as answer:
        week.get_by_role("button", name="Undo the last change of Rowing club").click()
    assert answer.value.ok, answer.value.text()
    expect(row).to_contain_text("Rowing club, 1 h")
    with written(page, "PATCH", path) as answer:
        week.get_by_role("button", name="Remove", exact=True).click()
    assert answer.value.ok, answer.value.text()
    page.reload()
    week.get_by_role("button", name="Removed (1)").click(timeout=TIMEOUT)
    expect(row).to_have_count(0)
    assert_card_floor(week, "the Profile with what was removed open")
    with written(page, "PATCH", path) as answer:
        week.get_by_role("button", name="Bring back Rowing club").click()
    assert answer.value.ok, answer.value.text()
    page.reload()
    expect(week.get_by_role("button", name=re.compile("^Thursday Rowing club, 1 h"))).to_be_visible(timeout=TIMEOUT)
