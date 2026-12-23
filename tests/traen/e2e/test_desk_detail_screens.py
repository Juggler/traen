"""A session, an activity, the Plan and the activity list on a desktop (DESIGN.md, "Desktop").

From 1280 px wide each screen reads at its column in the shell (`web/src/lib/desk.js`: a session and an
activity 1280 px, the Plan the window's width up to 3600, the activity list 960), in a layout keyed on the
page's own width (a container query), measured on the gallery's synthetic athlete:

- a session and an activity: the card on the left and the sheet on the right, their tops level and 24 px
  apart, the card held in view (sticky) while the sheet scrolls past it; in a window too short for the
  card it scrolls with the page, so its foot (the intensity profile) is never out of reach
  (`holdInView.js`);
- the Calendar's side sheet keeps the session in one column at 1600 px: the layout keys on the page's
  width, not the window's;
- the Plan: two stacks, what is due, the season and its weeks, then what is in force, the open
  hypotheses and the changes; three from a 1500 px page (what is in force alone), four from 2100 (the
  weeks alone), their tops level, equally wide and 24 px apart;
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
from tests.traen.e2e.page_checks import OVERFLOW, TIMEOUT, sign_in

#: The space between a desktop's columns (DESIGN.md, "Desktop": 24 px between columns).
GAP_PX = 24
#: A session today whose sheet outruns a desktop window (its swim report, its structure), so it scrolls.
SWIM = f"#/session/{seed.BUSY_SWIM}"
#: A session with its recording, and a recording no session planned.
DONE = f"#/session/{seed.DONE_RUN}"
ACTIVITY = f"#/activity/{seed.UNPLANNED_RIDE_KEY}"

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


def _open(page_factory, base: str, route: str, viewport: dict, ready: str):
    page = page_factory(viewport=viewport)
    sign_in(page, base, route)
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


@pytest.mark.parametrize(("viewport", "plan_column"), [
    pytest.param({"width": 1280, "height": 800}, False, id="1280"),
    pytest.param({"width": 1440, "height": 900}, False, id="1440"),
    pytest.param({"width": 1920, "height": 1000}, True, id="1920"),
    pytest.param({"width": 3440, "height": 1440}, True, id="3440"),
])
def test_a_done_session_s_recording_stands_beside_its_card(page_factory, dashboard_url, shared_seed, viewport,
                                                           plan_column):
    """What happened takes the wide side, the athlete's record stands under the card, and the plan under that,
    or in a column of its own on a very wide window: nothing waits behind a click or under a held card."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, busy_day=True, plan_items=True)
    page = _open(page_factory, dashboard_url, DONE, viewport, "div.detail .main .chart")
    card, happened, record, plan, detail = page.evaluate(
        _BOXES, [".detail .held", ".detail .main", ".detail .own", ".detail .plan", "div.detail"])
    assert abs(detail["width"] - min(1760, page.evaluate(_ROOM))) <= 1, f"the session is not its column: {detail}"
    _side_by_side(card, happened)
    assert abs(record["left"] - card["left"]) <= 0.5 and record["top"] >= card["bottom"], f"{card} {record}"
    if plan_column:
        assert abs(plan["left"] - happened["right"] - GAP_PX) <= 0.5, f"{happened} {plan}"
        assert abs(plan["top"] - card["top"]) <= 0.5, f"{card} {plan}"
    else:
        assert abs(plan["left"] - card["left"]) <= 0.5 and plan["top"] >= record["bottom"], f"{record} {plan}"
    assert not card["sticky"], "the card is held over the record under it"
    assert page.evaluate(OVERFLOW) <= 1, "the session scrolls sideways"


@pytest.mark.parametrize("viewport", [pytest.param({"width": 1280, "height": 800}, id="1280"),
                                      pytest.param({"width": 1920, "height": 1000}, id="1920")])
def test_an_unplanned_activity_is_laid_out_as_a_done_session(page_factory, dashboard_url, shared_seed, viewport):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, busy_day=True, plan_items=True, unplanned=True)
    page = _open(page_factory, dashboard_url, ACTIVITY, viewport, "div.detail .main .chart")
    card, happened, record, detail = page.evaluate(
        _BOXES, [".detail .held", ".detail .main", ".detail .own", "div.detail"])
    assert abs(detail["width"] - min(1280, page.evaluate(_ROOM))) <= 1, f"the activity is not its column: {detail}"
    _side_by_side(card, happened)
    assert abs(record["left"] - card["left"]) <= 0.5 and record["top"] >= card["bottom"], f"{card} {record}"
    assert page.evaluate(OVERFLOW) <= 1, "the activity scrolls sideways"


@pytest.mark.parametrize("viewport", [pytest.param({"width": 1280, "height": 800}, id="1280"),
                                      pytest.param({"width": 1920, "height": 1000}, id="1920")])
def test_a_done_session_with_only_its_totals_gives_the_wide_side_to_the_record(page_factory, dashboard_url, shared_seed,
                                                                               viewport):
    """A club swim of which the watch kept the totals: its one figure had the wide card to itself, and the
    questions, all there is to do on it, stood narrow beside it."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, busy_day=True, plan_items=True)

    def totals_only(route):
        response = route.fetch()
        view = response.json()
        view["recording"].update(streams=None, parts=[], laps=[], zones={}, peaks=[])
        view["execution"].update(sets=[], zones=[], adherence_verdict=None)
        route.fulfill(response=response, json=view)

    page = page_factory(viewport=viewport)
    page.route("**/api/plan/sessions/*", totals_only)
    sign_in(page, dashboard_url, DONE)
    expect(page.locator("div.detail .main textarea")).to_be_visible(timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")
    expect(page.locator("div.detail .chart")).to_have_count(0)
    card, wide, record, figures, plan = page.evaluate(
        _BOXES, [".detail .held", ".detail .main", ".detail .main > section", ".detail .more", ".detail .plan"])
    _side_by_side(card, wide)
    assert record["top"] == wide["top"] and figures["top"] >= record["bottom"], f"{record} {figures}"
    # The questions' height opens no gap between the card and the plan under it, or beside it when very wide.
    assert plan["top"] - card["bottom"] <= GAP_PX or abs(plan["top"] - card["top"]) <= 0.5, f"{card} {plan}"


def test_a_recording_of_a_planned_session_opens_the_session(page_factory, dashboard_url, shared_seed):
    """One screen holds a done session: the activity's own address leads there, with Back where the athlete came
    from and not to the address that leads away again, and the list's row opens it."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, busy_day=True, plan_items=True)
    page = _open(page_factory, dashboard_url, "#/activities", {"width": 390, "height": 844}, ".row.detail")
    page.evaluate(f"location.hash = '#/activity/{seed.RUN_KEY}'")
    expect(page).to_have_url(re.compile(rf"{DONE}$"), timeout=TIMEOUT)
    expect(page.locator("div.detail .chart")).to_be_visible(timeout=TIMEOUT)
    page.go_back()
    expect(page).to_have_url(re.compile(r"#/activities$"), timeout=TIMEOUT)
    page.locator(".row.detail").filter(has_text="Easy aerobic run").first.click()
    expect(page).to_have_url(re.compile(rf"{DONE}$"), timeout=TIMEOUT)
    expect(page.locator("div.detail .chart")).to_be_visible(timeout=TIMEOUT)


#: The Plan's cards by the column they stand in, left to right: each card's heading and box.
_PLAN_CARDS = """() => [...document.querySelectorAll('.page section.card')].map((c) => {
  const r = c.getBoundingClientRect();
  return { title: c.querySelector('h2').textContent.trim(), left: r.left, right: r.right, top: r.top };
})"""
_LEADS = ["Due and open", "Season", "Weeks of Base 2"]
_HOLDS = ["In force", "Open hypotheses", "Changes"]


@pytest.mark.parametrize(("viewport", "stacks"), [
    pytest.param({"width": 1440, "height": 900}, [_LEADS, _HOLDS], id="1440"),
    pytest.param({"width": 1920, "height": 1080}, [_LEADS, ["In force"], ["Open hypotheses", "Changes"]], id="1920"),
    pytest.param({"width": 2560, "height": 1080}, [["Due and open", "Season"], ["Weeks of Base 2"], ["In force"],
                                                   ["Open hypotheses", "Changes"]], id="2560"),
    pytest.param({"width": 3440, "height": 1440}, [["Due and open", "Season"], ["Weeks of Base 2"], ["In force"],
                                                   ["Open hypotheses", "Changes"]], id="3440"),
])
def test_the_plan_stands_in_stacks_across_the_width(page_factory, dashboard_url, shared_seed, viewport, stacks):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, busy_day=True, plan_items=True)
    page = _open(page_factory, dashboard_url, "#/plan", viewport, "#plan-changes-h")
    cards = page.evaluate(_PLAN_CARDS)
    lefts = sorted({round(c["left"]) for c in cards})
    columns = [[c["title"] for c in cards if round(c["left"]) == left] for left in lefts]
    assert columns == stacks, f"the Plan's stacks at {viewport['width']} px: {columns}"
    firsts = [next(c for c in cards if round(c["left"]) == left) for left in lefts]
    assert max(c["top"] for c in firsts) - min(c["top"] for c in firsts) <= 0.5, f"the stacks start apart: {firsts}"
    widths = [c["right"] - c["left"] for c in firsts]
    assert max(widths) - min(widths) <= 1, f"the stacks are not one width: {widths}"
    for a, b in zip(firsts, firsts[1:]):
        assert abs(b["left"] - a["right"] - GAP_PX) <= 0.5, f"the stacks are not {GAP_PX} px apart: {a} {b}"
    plan = page.evaluate(_BOXES, [".page"])[0]
    assert abs(plan["width"] - min(3600, page.evaluate(_ROOM))) <= 1, f"the Plan is not its column: {plan}"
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
    pytest.param(DONE, "div.detail .chart", "div.detail .held", "div.detail .cols > .sheet", "div.detail",
                 id="session-done"),
    pytest.param(ACTIVITY, "div.detail .chart", "div.detail .held", "div.detail .cols > .sheet", "div.detail",
                 id="activity"),
    pytest.param("#/plan", "#plan-changes-h", ".page .col:first-child", ".page .col + .col", ".page", id="plan"),
    pytest.param("#/activities", ".row.detail", "div.wrap .week", "div.wrap .week + .week", "div.wrap", id="list"),
])
@pytest.mark.parametrize("viewport", [pytest.param({"width": 1024, "height": 768}, id="1024"),
                                      pytest.param({"width": 390, "height": 844}, id="390")])
def test_below_a_desktop_each_screen_keeps_one_column(page_factory, dashboard_url, shared_seed, viewport, route,
                                                       ready, first, second, root):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, busy_day=True, plan_items=True, unplanned=True)
    page = _open(page_factory, dashboard_url, route, viewport, ready)
    a, b, page_box = page.evaluate(_BOXES, [first, second, root])
    assert page_box["width"] <= 640 + 0.5, f"{route} is wider than one column at {viewport['width']} px: {page_box}"
    assert abs(a["left"] - b["left"]) <= 0.5 and b["top"] >= a["bottom"], (
        f"{route} sets two columns side by side: {a} {b}")
    assert not a["sticky"], f"{route} holds a column in one column"
    assert page.evaluate(OVERFLOW) <= 1, f"{route} scrolls sideways at {viewport['width']} px"

