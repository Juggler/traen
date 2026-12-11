"""A session, an activity, the Plan and the activity list on a desktop (DESIGN.md, "Desktop").

From 1280 px wide each screen reads at its column in the shell (`web/src/lib/desk.js`: a session and an
activity 1280 px, the Plan 1440, the activity list 960), in a layout keyed on the page's own width (a
container query), measured on the gallery's synthetic athlete:

- a session and an activity: the card on the left and the sheet on the right, their tops level and 24 px
  apart, the card held in view (sticky) while the sheet scrolls past it; in a window too short for the
  card it scrolls with the page, so its foot (the intensity profile) is never out of reach
  (`holdInView.js`);
- the Calendar's side sheet keeps the session in one column at 1600 px: the layout keys on the page's
  width, not the window's;
- the Plan: two stacks, what is due, the season and its weeks, then what is in force, the open
  hypotheses and the changes, their tops level;
- the activity list: its 960 px column;
- at 1024 px each keeps the one 640 px column, and on a phone nothing is held.

No width scrolls the page sideways. The phone's own floor is `test_screen_floor.py`'s.
"""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from tests.traen.e2e import gallery_seed as seed
from tests.traen.e2e.conftest import SMOKE_EMAIL
from tests.traen.e2e.page_checks import OVERFLOW

TIMEOUT = 30_000
#: The space between a desktop's columns (DESIGN.md, "Desktop": 24 px between columns).
GAP_PX = 24
#: A session today whose sheet outruns a desktop window (its swim report, its structure), so it scrolls.
SWIM = f"#/session/{seed.BUSY_SWIM}"
ACTIVITY = f"#/activity/{seed.RUN_KEY}"

#: Each selector's box, in viewport pixels, and whether it is held (sticky); null for one not drawn.
_BOXES = """(sels) => sels.map((s) => {
  const el = document.querySelector(s);
  if (!el || !el.getClientRects().length) return null;
  const r = el.getBoundingClientRect();
  return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width,
           sticky: getComputedStyle(el).position === 'sticky' };
})"""

#: The width the shell's content gives a screen: its scroller's inner width.
_ROOM = """() => { const c = document.querySelector('main.content'); const s = getComputedStyle(c);
  return c.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight); }"""

#: Scrolls the screen's scroller (the shell's content, or a screen's own) to its end; how far it went.
_SCROLL_TO_END = """() => {
  const el = [document.querySelector('main.content'), ...document.querySelectorAll('main.content *')]
    .find((e) => ['auto', 'scroll'].includes(getComputedStyle(e).overflowY) && e.scrollHeight > e.clientHeight + 1);
  if (!el) return 0;
  el.scrollTop = el.scrollHeight;
  return el.scrollTop;
}"""


def _sign_in(page, base: str) -> None:
    page.goto(f"{base}/auth/callback")
    expect(page).to_have_url(re.compile(r"/(#.*)?$"), timeout=TIMEOUT)


def _open(page_factory, base: str, route: str, viewport: dict, ready: str):
    page = page_factory(viewport=viewport)
    _sign_in(page, base)
    page.goto(f"{base}/{route}")
    expect(page.locator(ready).first).to_be_visible(timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")
    page.evaluate("document.fonts.ready")
    return page


def _side_by_side(card: dict, sheet: dict) -> None:
    """The card on the left, the sheet on the right, their tops level, a column's gap apart."""
    assert abs(card["top"] - sheet["top"]) <= 0.5, f"the columns start at different heights: {card} {sheet}"
    assert abs(sheet["left"] - card["right"] - GAP_PX) <= 0.5, f"the columns are not {GAP_PX} px apart: {card} {sheet}"
    assert card["width"] < sheet["width"], f"the card is wider than its sheet: {card} {sheet}"


def _held_while_the_sheet_scrolls(page, card_sel: str, sheet_sel: str) -> None:
    before = page.evaluate(_BOXES, [card_sel, sheet_sel])
    moved = page.evaluate(_SCROLL_TO_END)
    assert moved > 50, f"the screen did not scroll ({moved} px), so the hold was not measured"
    after = page.evaluate(_BOXES, [card_sel, sheet_sel])
    assert after[0]["sticky"], "the card is not held"
    assert abs(after[0]["top"] - before[0]["top"]) <= 0.5, f"the card moved with the sheet: {before[0]} {after[0]}"
    assert after[1]["top"] < before[1]["top"] - 50, f"the sheet did not scroll: {before[1]} {after[1]}"


#: Each 800 px tall, so the swim's sheet outruns the window and the hold is measured.
@pytest.mark.parametrize("viewport", [pytest.param({"width": 1280, "height": 800}, id="1280"),
                                      pytest.param({"width": 1600, "height": 800}, id="1600"),
                                      pytest.param({"width": 1920, "height": 800}, id="1920")])
def test_a_session_s_card_is_held_beside_its_sheet(page_factory, dashboard_url, shared_seed, viewport):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, busy_day=True, plan_items=True)
    page = _open(page_factory, dashboard_url, SWIM, viewport, "div.detail article.hero")
    card, sheet, detail = page.evaluate(_BOXES, ["div.detail .held", "div.detail .cols > .sheet", "div.detail"])
    assert abs(detail["width"] - min(1280, page.evaluate(_ROOM))) <= 1, f"the session is not its column: {detail}"
    _side_by_side(card, sheet)
    assert page.evaluate(OVERFLOW) <= 1, "the session scrolls sideways"
    _held_while_the_sheet_scrolls(page, "div.detail .held", "div.detail .cols > .sheet")


def test_a_card_taller_than_the_window_scrolls_with_the_page(page_factory, dashboard_url, shared_seed):
    """At 1280 x 600 the swim's card is taller than the window shows: held, its intensity profile stayed
    under the window's edge until the page's end, so it scrolls with the sheet instead."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, busy_day=True, plan_items=True)
    page = _open(page_factory, dashboard_url, SWIM, {"width": 1280, "height": 600}, "div.detail article.hero")
    card, sheet = page.evaluate(_BOXES, ["div.detail .held", "div.detail .cols > .sheet"])
    _side_by_side(card, sheet)
    assert not card["sticky"], "a card taller than the window is held"
    moved = page.evaluate(_SCROLL_TO_END)
    after = page.evaluate(_BOXES, ["div.detail .held"])[0]
    assert abs(after["top"] - (card["top"] - moved)) <= 0.5, f"the card did not scroll with the page: {card} {after}"


def test_the_calendar_s_side_sheet_keeps_the_session_in_one_column(page_factory, dashboard_url, shared_seed):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, busy_day=True, plan_items=True)
    page = _open(page_factory, dashboard_url, "#/calendar", {"width": 1600, "height": 1000}, "section.wrow .tile")
    page.locator(f'section.wrow [data-session="{seed.TODAY_RUN}"]').click()
    sheet = page.get_by_role("dialog")
    expect(sheet.locator("div.detail article.hero")).to_be_visible(timeout=TIMEOUT)
    page.wait_for_function("() => document.getAnimations().every((a) => a.playState === 'finished')", timeout=TIMEOUT)
    card, rest = page.evaluate(_BOXES, ["[role=dialog] div.detail .held", "[role=dialog] div.detail .cols > .sheet"])
    assert abs(card["left"] - rest["left"]) <= 0.5 and rest["top"] >= card["bottom"], (
        f"two columns in 460 px: {card} {rest}")
    assert not card["sticky"], "the side sheet holds the session's card"


@pytest.mark.parametrize("viewport", [pytest.param({"width": 1280, "height": 800}, id="1280"),
                                      pytest.param({"width": 1600, "height": 1000}, id="1600")])
def test_an_activity_s_card_is_held_beside_its_sheet(page_factory, dashboard_url, shared_seed, viewport):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, busy_day=True, plan_items=True)
    page = _open(page_factory, dashboard_url, ACTIVITY, viewport, "nav.tabs")
    card, sheet, wrap = page.evaluate(_BOXES, ["div.wrap .held", "div.wrap .cols > .sheet", "div.wrap"])
    assert abs(wrap["width"] - min(1280, page.evaluate(_ROOM))) <= 1, f"the activity is not its column: {wrap}"
    _side_by_side(card, sheet)
    assert card["sticky"], "the activity's card is not held"
    assert page.evaluate(OVERFLOW) <= 1, "the activity scrolls sideways"


@pytest.mark.parametrize("viewport", [pytest.param({"width": 1440, "height": 900}, id="1440"),
                                      pytest.param({"width": 1920, "height": 1080}, id="1920")])
def test_the_plan_is_two_stacks(page_factory, dashboard_url, shared_seed, viewport):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, busy_day=True, plan_items=True)
    page = _open(page_factory, dashboard_url, "#/plan", viewport, "#plan-changes-h")
    stacks = page.locator(".page .col")
    expect(stacks).to_have_count(2)
    assert stacks.nth(0).locator("h2").all_inner_texts() == ["Due and open", "Season", "Weeks of Base 2"]
    assert stacks.nth(1).locator("h2").all_inner_texts() == ["In force", "Open hypotheses", "Changes"]
    lead, held, plan = page.evaluate(_BOXES, [".page .col:first-child", ".page .col + .col", ".page"])
    assert abs(plan["width"] - min(1440, page.evaluate(_ROOM))) <= 1, f"the Plan is not its column: {plan}"
    assert abs(lead["top"] - held["top"]) <= 0.5, f"the stacks start at different heights: {lead} {held}"
    assert abs(held["left"] - lead["right"] - GAP_PX) <= 0.5 and abs(lead["width"] - held["width"]) <= 1, (lead, held)
    assert page.evaluate(OVERFLOW) <= 1, "the Plan scrolls sideways"


def test_the_activity_list_reads_at_960(page_factory, dashboard_url, shared_seed):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, busy_day=True, plan_items=True)
    page = _open(page_factory, dashboard_url, "#/activities", {"width": 1600, "height": 1000}, ".row.detail")
    wrap = page.evaluate(_BOXES, ["div.wrap"])[0]
    assert abs(wrap["width"] - 960) <= 1, f"the activity list is not 960 px: {wrap}"
    assert page.evaluate(OVERFLOW) <= 1, "the activity list scrolls sideways"


@pytest.mark.parametrize(("route", "ready", "first", "second", "root"), [
    pytest.param(SWIM, "div.detail article.hero", "div.detail .held", "div.detail .cols > .sheet", "div.detail",
                 id="session"),
    pytest.param(ACTIVITY, "nav.tabs", "div.wrap .held", "div.wrap .cols > .sheet", "div.wrap", id="activity"),
    pytest.param("#/plan", "#plan-changes-h", ".page .col:first-child", ".page .col + .col", ".page", id="plan"),
    pytest.param("#/activities", ".row.detail", "div.wrap .week", "div.wrap .week + .week", "div.wrap", id="list"),
])
@pytest.mark.parametrize("viewport", [pytest.param({"width": 1024, "height": 768}, id="1024"),
                                      pytest.param({"width": 390, "height": 844}, id="390")])
def test_below_a_desktop_each_screen_keeps_one_column(page_factory, dashboard_url, shared_seed, viewport, route,
                                                       ready, first, second, root):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, busy_day=True, plan_items=True)
    page = _open(page_factory, dashboard_url, route, viewport, ready)
    a, b, page_box = page.evaluate(_BOXES, [first, second, root])
    assert page_box["width"] <= 640 + 0.5, f"{route} is wider than one column at {viewport['width']} px: {page_box}"
    assert abs(a["left"] - b["left"]) <= 0.5 and b["top"] >= a["bottom"], (
        f"{route} sets two columns side by side: {a} {b}")
    assert not a["sticky"], f"{route} holds a column in one column"
    assert page.evaluate(OVERFLOW) <= 1, f"{route} scrolls sideways at {viewport['width']} px"


#: The top bar's inner edges (inside its padding) and the screen's root box, in viewport pixels.
_BAR_AND_ROOT = """(root) => { const bar = document.querySelector('.top'); const s = getComputedStyle(bar);
  const b = bar.getBoundingClientRect(); const r = document.querySelector(root).getBoundingClientRect();
  return { barLeft: b.left + parseFloat(s.paddingLeft), barRight: b.right - parseFloat(s.paddingRight),
           left: r.left, right: r.right }; }"""


@pytest.mark.parametrize(("route", "ready", "root"), [
    pytest.param("#/today", "div.page", "div.page", id="today"),
    pytest.param("#/plan", "#plan-changes-h", "div.page", id="plan"),
    pytest.param(SWIM, "div.detail article.hero", "div.detail", id="session"),
    pytest.param(ACTIVITY, "nav.tabs", "div.wrap", id="activity"),
])
@pytest.mark.parametrize("viewport", [pytest.param({"width": 1280, "height": 800}, id="1280"),
                                      pytest.param({"width": 1600, "height": 1000}, id="1600")])
def test_the_top_bar_keeps_to_the_content_s_edges(page_factory, dashboard_url, shared_seed, viewport, route,
                                                   ready, root):
    """A column wider than the room fills it; the content's scroller keeps a scrollbar gutter on both edges,
    and the bar ran that gutter wider on each side until its own box took the same gutters (AppShell)."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, busy_day=True, plan_items=True)
    page = _open(page_factory, dashboard_url, route, viewport, ready)
    box = page.evaluate(_BAR_AND_ROOT, root)
    assert abs(box["barLeft"] - box["left"]) <= 0.5 and abs(box["barRight"] - box["right"]) <= 0.5, (
        f"the top bar and {route} part at {viewport['width']} px: {box}")
