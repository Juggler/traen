"""Today as the UI review of 2026-12-02 rebuilt it, in a real browser on a phone (wiki/ui-ux.md, "Reviewing a
screen"): what layout and navigation do, which the component tests cannot see.

- "See all" opens the activity list at its top, and Back returns to where Today was left: the app scrolls the
  document on a phone, and the list used to open at Today's offset (`web/src/lib/scrollMemory.js`). The
  session's own Back does the same (the code review of 12-02: it closed the session onto a new entry,
  and Today opened at its top).
- Sync stands in the same place on Today and on a session opened straight from a link, which has no freshness
  stamp: the stamp after it moved it about 95 px.
- The day's session cards are one height, the tallest's, and the check-in sits under them at the page's gap.
- The week's head holds its title, role and meter on one line on a 375 px phone.
- The 0 to 10 check-in is two rows of answers at least 44 x 44 px (owner, 2026-12-02); an answer keeps the
  card where it was tapped, and the next visit folds it over an answer that is not clipped.

The athlete is the gallery's on a busy day (`gallery_seed`, as the UI review's capture seeds it), every value
invented.
"""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from tests.traen.e2e import gallery_seed as seed
from tests.traen.e2e.conftest import SMOKE_EMAIL

TIMEOUT = 30_000
PHONE = {"width": 390, "height": 844}
#: The UI review's athlete: a busy day with a done strength session, a long run title and a shoe.
BUSY = {"busy_day": True, "long_text": True, "shoes": True, "plan_items": True}

_BOX = "(el) => { const r = el.getBoundingClientRect(); return {x: r.x, y: r.y, w: r.width, h: r.height}; }"


def _phone(page_factory, viewport=PHONE):
    return page_factory(viewport=viewport, has_touch=True, is_mobile=True, reduced_motion="reduce")


def _sign_in(page, base: str, route: str = "#/today") -> None:
    page.goto(f"{base}/auth/callback")
    expect(page).to_have_url(re.compile(r"/(#.*)?$"), timeout=TIMEOUT)
    page.goto(f"{base}/{route}")


def _today(page, base: str) -> None:
    _sign_in(page, base)
    expect(page.locator(f'button.tile[data-session="{seed.TODAY_RUN}"]')).to_be_visible(timeout=TIMEOUT)
    expect(page.locator(".list .row").first).to_be_visible(timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")


def test_see_all_opens_the_activity_list_at_its_top_and_back_returns_to_where_today_was(
        page_factory, dashboard_url, shared_seed):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, **BUSY)
    page = _phone(page_factory)
    _today(page, dashboard_url)
    see_all = page.get_by_role("button", name="See all")
    see_all.scroll_into_view_if_needed()
    left_at = page.evaluate("() => window.scrollY")
    assert left_at > 400, f"Today should be scrolled down to its recent activities, is at {left_at}"

    see_all.click()
    expect(page).to_have_url(re.compile(r"#/activities$"), timeout=TIMEOUT)
    expect(page.locator(".row.detail").first).to_be_visible(timeout=TIMEOUT)
    assert page.evaluate("() => window.scrollY") == 0, "the activity list opened part-way down"

    page.go_back()
    expect(page).to_have_url(re.compile(r"#/today$"), timeout=TIMEOUT)
    expect(see_all).to_be_visible(timeout=TIMEOUT)
    page.wait_for_function(f"() => Math.abs(window.scrollY - {left_at}) <= 2", timeout=TIMEOUT)



def test_a_sessions_own_back_returns_to_where_today_was_left(page_factory, dashboard_url, shared_seed):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, **BUSY)
    page = _phone(page_factory)
    _today(page, dashboard_url)
    page.evaluate("() => window.scrollTo(0, 300)")
    page.wait_for_function("() => window.scrollY === 300", timeout=TIMEOUT)

    page.locator(f'button.tile[data-session="{seed.BUSY_SWIM}"]').click()
    expect(page).to_have_url(re.compile(rf"#/session/{seed.BUSY_SWIM}$"), timeout=TIMEOUT)
    page.get_by_role("button", name="Back").first.click()
    expect(page).to_have_url(re.compile(r"#/today$"), timeout=TIMEOUT)
    page.wait_for_function("() => Math.abs(window.scrollY - 300) <= 2", timeout=TIMEOUT)

def test_sync_stands_in_one_place_on_today_and_on_a_session_opened_from_a_link(
        page_factory, dashboard_url, shared_seed):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, **BUSY)
    today = _phone(page_factory)
    _today(today, dashboard_url)
    expect(today.locator("header.top .meta")).to_contain_text("Updated", timeout=TIMEOUT)
    on_today = today.locator("button.sync").evaluate(_BOX)

    session = _phone(page_factory)
    _sign_in(session, dashboard_url, f"#/session/{seed.TODAY_RUN}")
    expect(session.locator("h1")).to_have_text("Session", timeout=TIMEOUT)
    session.wait_for_load_state("networkidle")
    on_session = session.locator("button.sync").evaluate(_BOX)
    assert abs(on_today["x"] - on_session["x"]) < 0.5 and abs(on_today["y"] - on_session["y"]) < 0.5, \
        f"Sync moved between Today {on_today} and a session opened from a link {on_session}"


def test_the_days_cards_are_one_height_and_the_check_in_sits_at_the_pages_gap(page_factory, dashboard_url, shared_seed):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, **BUSY)
    page = _phone(page_factory)
    _today(page, dashboard_url)
    tiles = [t.evaluate(_BOX) for t in page.locator("button.tile").all()]
    assert len(tiles) == 3
    assert max(t["h"] for t in tiles) - min(t["h"] for t in tiles) < 0.5, f"the day's cards differ in height: {tiles}"
    check_in = page.locator("article[data-inbox-item]").first.evaluate(_BOX)
    gap = check_in["y"] - (tiles[-1]["y"] + tiles[-1]["h"])
    assert abs(gap - 16) < 0.5, f"the check-in sits {gap} px under the day's cards, not the page's 16"


@pytest.mark.parametrize("width", [375, 390, 430])
def test_the_week_head_and_the_check_in_scale_fit_a_phone(page_factory, dashboard_url, shared_seed, width):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, **BUSY)
    page = _phone(page_factory, {"width": width, "height": 844})
    _today(page, dashboard_url)
    title, chip, count = (page.locator(s).first.evaluate(_BOX) for s in ("#week-h", ".role-tag", ".wcount"))
    middles = [b["y"] + b["h"] / 2 for b in (title, chip, count)]
    assert max(middles) - min(middles) < 2, f"the week head is not one line at {width} px: {title, chip, count}"

    answers = [b.evaluate(_BOX) for b in page.locator("article[data-inbox-item] .sbtn").all()]
    assert len(answers) == 11
    small = [(i, a) for i, a in enumerate(answers) if a["w"] < 44 - 0.5 or a["h"] < 44 - 0.5]
    assert not small, f"answers under 44 x 44 px at {width} px: {small}"
    rows = [{round(a["y"]) for a in answers[:6]}, {round(a["y"]) for a in answers[6:]}]
    assert len(rows[0]) == 1 and len(rows[1]) == 1 and min(rows[1]) > max(rows[0]), \
        f"0 to 5 and 6 to 10 are not two rows at {width} px: {answers}"


def test_an_answer_keeps_the_check_in_where_it_was_tapped_and_the_next_visit_folds_it(
        page_factory, dashboard_url, shared_seed):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, **BUSY)
    page = _phone(page_factory)
    _today(page, dashboard_url)
    card = page.locator("article[data-inbox-item]").first
    seven = card.get_by_role("button", name="7", exact=True)
    seven.scroll_into_view_if_needed()
    before = {"card": card.evaluate(_BOX), "seven": seven.evaluate(_BOX),
              "week": page.locator("section.week").evaluate(_BOX)}

    seven.tap()
    expect(page.locator("[data-inbox-status]")).to_have_text("Answer saved.", timeout=TIMEOUT)
    expect(card).to_contain_text("Answered 7")
    after = {"card": card.evaluate(_BOX), "seven": seven.evaluate(_BOX),
             "week": page.locator("section.week").evaluate(_BOX)}
    for part in ("card", "seven"):
        assert abs(after[part]["y"] - before[part]["y"]) < 0.5, f"the {part} moved on an answer: {before}, {after}"
    grew = after["week"]["y"] - before["week"]["y"]
    assert 0 <= grew <= 48, f"the card under the check-in moved {grew} px"

    page.reload()
    fold = page.locator("article[data-inbox-item] button.foldrow").first
    expect(fold).to_contain_text("7", timeout=TIMEOUT)
    clipped = fold.locator(".foldanswer").evaluate("(el) => el.scrollWidth - el.clientWidth")
    assert clipped <= 0, f"the folded answer is clipped by {clipped} px beside a long question"
