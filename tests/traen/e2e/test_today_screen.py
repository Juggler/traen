"""Today as the UI review of 2026-12-02 rebuilt it, in a real browser on a phone (DESIGN.md, "Reviewing a
screen"): what layout and navigation do, which the component tests cannot see.

- "See all" opens the activity list at its top, and Back returns to where Today was left: the app scrolls the
  document on a phone, and the list used to open at Today's offset (`web/src/lib/scrollMemory.js`). The
  session's own Back does the same (the code review of 12-02: it closed the session onto a new entry,
  and Today opened at its top).
- Sync stands in the same place on Today and on a session opened straight from a link, which has no freshness
  stamp: the stamp after it moved it about 95 px. Its label after a sync with recordings to come fits the 34vw
  SyncButton gives it on a 360 px phone: "Synced (2 files missing)" ran past it into an ellipsis (a code review).
- The day's session cards are one height, the tallest's, and the check-in sits under them at the page's gap.
- The week's head holds its title, role and meter on one line on a 375 px phone.
- The 0 to 10 check-in is two rows of answers at least 44 x 44 px (owner, 2026-12-02); an answer keeps the
  card where it was tapped, and the next visit folds it over an answer that is not clipped.
- On a desktop (DESIGN.md, "Desktop") the cards stand in columns across the window's width, one more at each
  step (`todayLayout`, todayView.js): two from 1280 px (the day and Overnight; the week, Coming up and recent),
  three from 1600 (the day and Overnight; the week and recent; Coming up and the season), four from 2080
  (Stats' CTL, ATL and TSB and the weekly volume), five from 2560 (the intensity and the long sessions), six
  from 3040 (the plan's completion and the thresholds), each a stack 16 px apart, 24 px between columns,
  top-aligned and as tall as its own cards, no
  column narrower than 400 px; below 1280 px the phone's one 640 px column. That geometry is measured at the
  first step and the last; which card stands where at each step is `Today.browser.test.js`'s. Coming up's rows
  open their sessions.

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


def test_the_sync_label_with_recordings_to_come_fits_a_phone(page_factory, dashboard_url, shared_seed):
    """The sync's answer is routed in the browser, so no Garmin is reached: a degraded sync's counts, on the
    narrowest phone and with the longer, plural label (its wording is `web/src/lib/sync.test.js`'s)."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, **BUSY)
    page = _phone(page_factory, {"width": 360, "height": 844})
    _today(page, dashboard_url)
    stats = {"new_activities": 0, "transform_failed": 0, "fit_failures": 9}
    page.route("**/api/sync", lambda route: route.fulfill(json=stats))
    page.evaluate("document.fonts.ready")
    page.locator("button.sync").click()
    label = page.locator("button.sync .lbl")
    expect(label).to_have_text("9 recordings to come", timeout=TIMEOUT)
    widths = label.evaluate("(el) => ({ text: el.scrollWidth, shown: el.clientWidth })")
    assert widths["text"] <= widths["shown"], f"the label is cut at 360 px: {widths}"
    expect(page.locator("button.sync")).to_have_attribute("title", re.compile("the next sync asks Garmin again"))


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


def test_the_week_head_and_the_check_in_scale_fit_a_phone(page_factory, dashboard_url, shared_seed):
    """At 375 px, the narrowest phone the floor holds: a wider one only gives the head and the answers room."""
    width = 375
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


#: What each desktop column holds, top to bottom, by a selector for each card (DESIGN.md, "Desktop").
_DAY = ["ul.days", "article[data-inbox-item]", "#overnight-h"]
_WEEK = ["section.week", ":has(> .caprow)"]
_LOAD = ["[data-view='load.trajectory']", "[data-view='load.weekly']"]
_NEXT = ["#coming-h", "#season-h"]
_COLUMNS = {
    1280: [_DAY, ["section.week", "#coming-h", ":has(> .caprow)"]],
    1600: [_DAY, _WEEK, _NEXT],
    2080: [_DAY, _WEEK, _NEXT, _LOAD],
    2560: [_DAY, _WEEK, _NEXT, _LOAD, ["[data-view='int.weekly']", "[data-view='vol.longest']"]],
    3040: [_DAY, _WEEK, _NEXT, _LOAD, ["[data-view='int.weekly']", "[data-view='vol.longest']"],
           ["[data-view='plan.completion']", "[data-view='perf.threshold_history']"]],
}

_COLUMN_BOXES = """(cols) => cols.map((col) => {
  const box = (el) => { const r = el.getBoundingClientRect(); return {x: r.x, y: r.y, w: r.width, h: r.height}; };
  return {box: box(col), cards: [...col.children].filter((el) => el.offsetHeight > 0).map(box)};
})"""


def _desk(page_factory, width: int):
    return page_factory(viewport={"width": width, "height": 1000}, reduced_motion="reduce")


@pytest.mark.parametrize("width", [1280, 3440])
def test_a_desktop_stands_todays_cards_in_columns_of_stacks(page_factory, dashboard_url, shared_seed, width):
    """The first desktop step and the owner's ultrawide, the last: the geometry every step shares. Which card
    stands in which column at each step is `web/src/lib/components/Today.browser.test.js`'s."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, **BUSY)
    page = _desk(page_factory, width)
    _today(page, dashboard_url)
    expect(page.locator("#coming-h")).to_be_visible(timeout=TIMEOUT)
    columns = page.locator(".page > .col")
    want = _COLUMNS[max(step for step in _COLUMNS if step <= width)]
    expect(columns).to_have_count(len(want))
    for i, cards in enumerate(want):
        for card in cards:
            expect(columns.nth(i).locator(card).first).to_be_visible(timeout=TIMEOUT)
    # Each column's order is the phone's: the cards' tops rise down the column as listed.
    for i, cards in enumerate(want):
        tops = [columns.nth(i).locator(card).first.evaluate(_BOX)["y"] for card in cards]
        assert tops == sorted(tops), f"column {i + 1} at {width} px is out of the phone's order: {cards}, {tops}"

    boxes = page.locator(".page > .col").evaluate_all(_COLUMN_BOXES)
    tops = {round(c["box"]["y"], 1) for c in boxes}
    assert len(tops) == 1, f"the columns are not top-aligned at {width} px: {boxes}"
    for left, right in zip(boxes, boxes[1:]):
        gap = right["box"]["x"] - (left["box"]["x"] + left["box"]["w"])
        assert abs(gap - 24) < 0.5, f"{gap} px between columns at {width} px, not 24"
    assert min(c["box"]["w"] for c in boxes) >= 400, f"a column narrower than 400 px at {width} px: {boxes}"
    # The columns take the window's width (the owner, 12-13), up to Today's 3600 px.
    page_box = page.locator(".page").evaluate(_BOX)
    content = page.locator("main.content").evaluate("(el) => el.clientWidth - 52")
    assert page_box["w"] >= min(content, 3600) - 1, f"Today is {page_box['w']} px wide in {content} px at {width} px"
    for i, c in enumerate(boxes):
        cards = c["cards"]
        # A column is as tall as its own cards: never stretched to its neighbour's height.
        bottom = cards[-1]["y"] + cards[-1]["h"]
        assert abs(c["box"]["y"] + c["box"]["h"] - bottom) < 0.5, f"column {i + 1} is stretched at {width} px: {c}"
        # A stack of cards 16 px apart (the day's head sits 8 px over its cards, as on a phone).
        gaps = [b["y"] - (a["y"] + a["h"]) for a, b in zip(cards, cards[1:])]
        assert all(abs(g - 16) < 0.5 or (i == 0 and j == 0 and abs(g - 8) < 0.5) for j, g in enumerate(gaps)), \
            f"column {i + 1}'s cards are not 16 px apart at {width} px: {gaps}"
    overflow = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert overflow <= 0, f"Today scrolls sideways by {overflow} px at {width} px"

    # The check-in keeps its two rows of 44 px answers in a column (owner, 2026-12-02).
    answers = [b.evaluate(_BOX) for b in page.locator("article[data-inbox-item] .sbtn").all()]
    assert len(answers) == 11 and all(a["w"] >= 44 - 0.5 and a["h"] >= 44 - 0.5 for a in answers), answers
    assert len({round(a["y"]) for a in answers}) == 2, f"the 0 to 10 answers are not two rows at {width} px"


def test_below_1280_px_today_stays_the_phones_one_column(page_factory, dashboard_url, shared_seed):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, **BUSY)
    page = page_factory(viewport={"width": 1024, "height": 768}, reduced_motion="reduce")
    _today(page, dashboard_url)
    expect(page.locator(".page > .col")).to_have_count(1)
    assert abs(page.locator(".page").evaluate(_BOX)["w"] - 640) < 0.5
    expect(page.locator("#coming-h")).to_have_count(0)


def test_a_session_coming_up_opens_it(page_factory, dashboard_url, shared_seed):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, **BUSY)
    page = _desk(page_factory, 1600)
    _today(page, dashboard_url)
    row = page.locator("[aria-labelledby=coming-h] button.crow").first
    expect(row).to_be_visible(timeout=TIMEOUT)
    opened = row.get_attribute("data-session")
    row.click()
    expect(page).to_have_url(re.compile(rf"#/session/{opened}$"), timeout=TIMEOUT)
