"""What the athlete says of themselves, in a real browser: their limits, preferences and equipment, their height and a
weight, their injuries beside them, and Memory without them, against the built SPA and the real app.

Each write asserts the server's answer, and the screen is read again after a reload, so nothing here rests on what a
card keeps of its own write. The seed is the gallery athlete's plan, with no entry of their own; for the injury, a calf
the coach watches. On a phone, held to the floor every screen meets with a form open: no sideways scroll, every control
named and at least 44 px.
"""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from tests.traen.e2e import gallery_seed as seed
from tests.traen.e2e.conftest import SMOKE_EMAIL
from tests.traen.e2e.page_checks import TIMEOUT, assert_card_floor, assert_floor, sign_in, written

ENTRIES, YOU = "/api/profile/entries", "/api/profile/you"


def _open(page_factory, base: str, *, width: int = 390, **seeded):
    """The Profile on a phone; the page and a way to its cards by their title."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, plan_items=True, history=False, **seeded)
    page = page_factory(viewport={"width": width, "height": 844}, has_touch=True, is_mobile=True)
    sign_in(page, base, "#/profile")
    expect(page.get_by_role("region", name="Limits and preferences")).to_be_visible(timeout=TIMEOUT)
    return page, lambda title: page.get_by_role("region", name=title)


@pytest.mark.parametrize("width", [pytest.param(390, id="phone"), pytest.param(320, id="narrowest")])
def test_the_athlete_says_what_binds_them_and_what_they_have(page_factory, dashboard_url, width):
    page, card = _open(page_factory, dashboard_url, width=width)
    limits, equipment = card("Limits and preferences"), card("Equipment")
    limits.get_by_role("button", name="Add a limit or a preference").click()
    form = limits.get_by_role("form", name="Add a limit or a preference")
    expect(form.get_by_role("button", name="A limit", exact=True)).to_be_focused()
    form.get_by_role("button", name="Add").click()
    expect(form.get_by_role("alert")).to_have_text("Choose a limit or a preference.")
    assert_card_floor(limits, f"the Profile with a new limit's form at {width} px")
    form.get_by_role("button", name="A limit", exact=True).click()
    form.get_by_label("In a few words").fill("No treadmill runs")
    form.get_by_label("Note").fill("It bores me. A trail or the track instead.")
    with written(page, "POST", ENTRIES) as answer:
        form.get_by_role("button", name="Add", exact=True).click()
    assert answer.value.status == 201, answer.value.text()

    equipment.get_by_role("button", name="Add equipment").click()
    form = equipment.get_by_role("form", name="Add equipment")
    assert_card_floor(equipment, f"the Profile with a new thing's form at {width} px")
    form.get_by_label("Name").fill("Rowing machine")
    with written(page, "POST", ENTRIES) as answer:
        form.get_by_role("button", name="Add", exact=True).click()
    assert answer.value.status == 201, answer.value.text()

    page.reload()
    row = limits.get_by_role("button", name=re.compile("^No treadmill runs"))
    expect(row).to_contain_text("Your limit", timeout=TIMEOUT)
    expect(equipment.get_by_role("button", name=re.compile("^Rowing machine"))).to_be_visible()
    # On second thoughts it is how they want it, no more: changed, taken back, taken out and brought back.
    row.click()
    limits.get_by_role("button", name="A preference", exact=True).click()
    with written(page, "PATCH", "") as answer:
        limits.get_by_role("button", name="Save").click()
    assert answer.value.ok, answer.value.text()
    expect(row).to_be_focused()
    expect(row).not_to_contain_text("Your limit")
    row.click()
    with written(page, "POST", "/undo") as answer:
        limits.get_by_role("button", name="Undo the last change of No treadmill runs").click()
    assert answer.value.ok, answer.value.text()
    with written(page, "PATCH", "") as answer:
        limits.get_by_role("button", name="Remove", exact=True).click()
    assert answer.value.ok, answer.value.text()
    page.reload()
    limits.get_by_role("button", name="Removed (1)").click(timeout=TIMEOUT)
    expect(equipment.get_by_role("button", name=re.compile("^Removed"))).to_have_count(0)
    assert_card_floor(limits, f"the Profile with what was removed open at {width} px")
    with written(page, "PATCH", "") as answer:
        limits.get_by_role("button", name="Bring back No treadmill runs").click()
    assert answer.value.ok, answer.value.text()
    page.reload()
    expect(row).to_contain_text("Your limit", timeout=TIMEOUT)


def test_a_height_and_a_weight_are_stated_on_the_body(page_factory, dashboard_url):
    page, card = _open(page_factory, dashboard_url)
    body = card("Body")
    edit = body.get_by_role("button", name="Edit your day of birth, height and weight")
    edit.click()
    expect(body.get_by_role("textbox", name="Day of birth")).to_be_focused()
    assert_card_floor(body, "the Profile with the athlete's own values open")
    body.get_by_role("textbox", name="Height, in cm").fill("1,80")
    body.get_by_role("button", name="Save").click()
    expect(body.get_by_role("alert")).to_have_text("Write your height in cm, such as 172.")
    body.get_by_role("textbox", name="Height, in cm").fill("180,5")
    body.get_by_role("textbox", name="Weight today, in kg").fill("71.8")
    with written(page, "PATCH", YOU) as answer:
        body.get_by_role("button", name="Save").click()
    assert answer.value.ok, answer.value.text()
    expect(edit).to_be_focused()
    page.reload()
    expect(body.locator(".who")).to_contain_text("180.5 cm", timeout=TIMEOUT)
    expect(body.locator(".stat", has_text="Weight")).to_contain_text("71.8 kg")


def test_an_injury_holds_its_rules_and_memory_lists_neither(page_factory, dashboard_url):
    """The rules a coach sets for an injured site were a card away from it, and goals, rules and injuries were listed in
    Memory too (the owner, 2026-12-30). A search of Memory still finds them, and an address still opens them."""
    page, card = _open(page_factory, dashboard_url, memory=True)
    calf = {"kind": "rule", "status": "in_force", "title": "R4 · No hills", "sports": ["run"],
            "limit": "Flat routes only until the calf is quiet for two weeks.", "reason": "It went tight on a descent.",
            "set_by": "clinician", "protects": "the calf", "rule_class": "restriction", "review_on": "not stated",
            "lifts_when": "Two quiet weeks.", "missing_report": "not stated", "episode": "i_galmeminjury"}
    seed.claude_writes(SMOKE_EMAIL, calf)
    page.reload()
    injuries = card("Injuries and illnesses")
    row = injuries.get_by_role("button", name=re.compile("calf", re.I)).first
    expect(row).to_contain_text("No hills", timeout=TIMEOUT)
    expect(row).not_to_contain_text("R4")
    row.click()
    expect(injuries.get_by_text("Flat routes only until the calf is quiet for two weeks.")).to_be_visible()
    assert_card_floor(injuries, "the Profile with an injury open")
    injuries.get_by_role("link", name="More about it in Memory").click()
    entry = page.locator("#entry-i_galmeminjury button").first
    expect(entry).to_have_attribute("aria-expanded", "true", timeout=TIMEOUT)
    page.goto(f"{dashboard_url}/#/profile/memory")
    expect(page.locator("#group-facts")).to_be_visible(timeout=TIMEOUT)
    assert not {"Goals", "Rules", "Injuries and illnesses"} & set(page.locator("main.content h2").all_inner_texts())
    page.get_by_role("searchbox").fill("flat routes")
    expect(page.locator("main.content h2")).to_have_text(["Rules"])
    assert_floor(page, "Memory with a rule found")
