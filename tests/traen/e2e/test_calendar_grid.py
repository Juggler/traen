"""The Calendar's wide-screen grid (the desktop calendar's design, draft 2, D1 to D6) in the browser.

From 1360 px the Calendar route is four weeks as rows (`web/src/lib/components/CalendarGrid.svelte`);
below it, the phone's one week, whose row opens its session on its own page. Measured on the gallery's
synthetic athlete with a nine-session week (`nine_sessions=True`) and the two fixed weeks, the
progressed one holding every state a tile takes:

- at 1360, 1440, 1920 and 3440 px wide the grid shows its four rows, the page never scrolls sideways,
  the grid stops at 1840 px, and every figure on a tile and in a week's column is whole: no item runs
  past the line it sits on (an item that does not fit goes whole to the next line), and the week's
  figures stay inside their column;
- a tile opens its session in the side sheet, over a scrim that covers the side navigation too,
  focus inside it; Escape closes it and gives the focus back to the tile;
- a tick in the sheet (Mark completed) leaves the tile saying Done, the server's write accepted;
- at 1280 and 390 px the Calendar is the one-column week, and a row opens its session's page.

The phone's own floor (the nine-session week's fit, the rows' lines) is `test_screen_floor.py`'s.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

import pytest
from playwright.sync_api import expect

from tests.traen.e2e import gallery_seed as seed
from tests.traen.e2e.conftest import SMOKE_EMAIL
from tests.traen.e2e.page_checks import OVERFLOW, UNNAMED

TIMEOUT = 30_000
#: The grid's own cap (CalendarGrid.svelte), so an ultrawide window keeps readable cells.
GRID_MAX_PX = 1840

WIDE = [
    pytest.param({"width": 1360, "height": 900}, id="1360"),
    pytest.param({"width": 1440, "height": 900}, id="1440"),
    pytest.param({"width": 1920, "height": 1080}, id="1920"),
    pytest.param({"width": 3440, "height": 1440}, id="3440"),
]
#: The weeks the grid is measured around: this week, and the progressed week, every state a tile takes.
FOCUS = [pytest.param("this", id="this-week"), pytest.param("progressed", id="progressed")]


def _sign_in(page, base: str) -> None:
    page.goto(f"{base}/auth/callback")
    expect(page).to_have_url(re.compile(r"/(#.*)?$"), timeout=TIMEOUT)


def _route(which: str) -> str:
    return "#/calendar" if which == "this" else f"#/calendar/{seed.fixed_monday(SMOKE_EMAIL, which)}"


def _open_grid(page, base: str, route: str = "#/calendar") -> None:
    _sign_in(page, base)
    page.goto(f"{base}/{route}")
    expect(page.locator("section.wrow")).to_have_count(4, timeout=TIMEOUT)
    expect(page.locator("section.wrow .tile").first).to_be_visible(timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")


#: Every figure that is not whole: a tile's item running past its line, a tile's state past the tile's
#: content, a week column's figure past the column's content. Each with where it is and what it says.
_CUT = """() => {
  const inner = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return { left: r.left + parseFloat(s.borderLeftWidth) + parseFloat(s.paddingLeft),
             right: r.right - parseFloat(s.borderRightWidth) - parseFloat(s.paddingRight) };
  };
  const cut = [];
  for (const tile of document.querySelectorAll('section.wrow .tile')) {
    const box = inner(tile);
    for (const line of tile.querySelectorAll('.line')) {
      const edge = line.getBoundingClientRect().right;
      for (const it of line.querySelectorAll('.it')) {
        if (it.getBoundingClientRect().right > edge + 0.5) cut.push(`tile item "${it.innerText}" past its line`);
      }
      if (edge > box.right + 0.5) cut.push(`a line of "${tile.innerText.slice(0, 30)}" past its tile`);
    }
    const st = tile.querySelector('.st');
    if (st && st.getBoundingClientRect().right > box.right + 0.5) cut.push(`state "${st.innerText}" past its tile`);
  }
  for (const col of document.querySelectorAll('section.wrow .wcol')) {
    const box = inner(col);
    for (const el of col.querySelectorAll('.fig, .lv > *, .line, .lw, .wphase, .wname')) {
      if (el.getBoundingClientRect().right > box.right + 0.5) cut.push(`week column "${el.innerText}" past its column`);
    }
  }
  return cut;
}"""

#: The grid's box and the window's.
_GRID_BOX = """() => {
  const r = document.querySelector('.cgrid').getBoundingClientRect();
  const main = document.querySelector('main.content').getBoundingClientRect();
  return { width: r.width, left: r.left - main.left, right: main.right - r.right };
}"""


@pytest.mark.parametrize("focus", FOCUS)
@pytest.mark.parametrize("viewport", WIDE)
def test_the_grid_fits_every_wide_screen_with_its_figures_whole(page_factory, dashboard_url, shared_seed, viewport,
                                                                 focus):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, nine_sessions=True, fixed_weeks=True)
    page = page_factory(viewport=viewport)
    _open_grid(page, dashboard_url, _route(focus))

    overflow = page.evaluate(OVERFLOW)
    assert overflow <= 1, f"the Calendar scrolls sideways by {overflow}px at {viewport['width']} px"
    box = page.evaluate(_GRID_BOX)
    assert box["width"] <= GRID_MAX_PX + 0.5, f"the grid is {box['width']:.0f}px wide, past its {GRID_MAX_PX}"
    assert abs(box["left"] - box["right"]) <= 2, f"the grid is not centred: {box}"
    cut = page.evaluate(_CUT)
    assert not cut, f"figures cut at {viewport['width']} px:\n" + "\n".join(cut)
    unnamed = page.evaluate(UNNAMED)
    assert not unnamed, "controls with no accessible name:\n" + "\n".join(unnamed)
    # The steps are 44 px targets.
    for step in page.locator("[data-step]").all():
        size = step.bounding_box()
        assert size["height"] >= 43.5 and size["width"] >= 43.5, f"a step is {size['width']}x{size['height']} px"
    if focus == "progressed":
        # Every state a tile takes, each with its word.
        words = {re.sub(r"^[,\s]+", "", w).strip() for w in page.locator("section.wrow .tile .st").all_inner_texts()}
        for word in ("Done", "Partial", "Modified", "Missed"):
            assert word in words, f"no tile says {word}: {sorted(words)}"


def test_a_tile_opens_the_side_sheet_and_escape_gives_the_focus_back(page_factory, dashboard_url, shared_seed):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, nine_sessions=True, fixed_weeks=True)
    page = page_factory(viewport={"width": 1440, "height": 900})
    _open_grid(page, dashboard_url)
    tile = page.locator(f'section.wrow [data-session="{seed.TODAY_RUN}"]')
    tile.focus()
    page.keyboard.press("Enter")

    sheet = page.get_by_role("dialog")
    expect(sheet).to_be_visible(timeout=TIMEOUT)
    expect(sheet).to_have_attribute("aria-modal", "true")
    expect(sheet.locator("div.detail")).to_be_visible(timeout=TIMEOUT)
    expect(page.get_by_role("button", name="Close", exact=True)).to_be_focused()
    expect(tile).to_have_attribute("aria-current", "true")
    # The sheet is 460 px at the window's right edge, the window's height, once it has slid in, and its
    # scrim covers the side navigation too: a point on the navigation is the scrim's.
    page.wait_for_function("() => document.getAnimations().every((a) => a.playState === 'finished')", timeout=TIMEOUT)
    frame = sheet.bounding_box()
    assert abs(frame["width"] - 460) <= 1 and abs(frame["x"] + frame["width"] - 1440) <= 1 and frame["height"] >= 899
    on_nav = page.evaluate("() => document.elementFromPoint(100, 300)?.matches('[data-scrim]')")
    assert on_nav, "the side navigation is not under the scrim"
    # The address stays the Calendar's: the sheet is no route.
    expect(page).to_have_url(re.compile(r"#/calendar$"))

    page.keyboard.press("Escape")
    expect(sheet).to_have_count(0, timeout=TIMEOUT)
    expect(tile).to_be_focused(timeout=TIMEOUT)
    expect(tile).not_to_have_attribute("aria-current", "true")


def _completion_write(response) -> bool:
    return response.request.method == "PUT" and urlparse(response.url).path.endswith("/completion")


def test_a_tick_in_the_sheet_leaves_the_tile_done(page_factory, dashboard_url, shared_seed):
    """The side sheet's Mark completed writes through the existing path; the tile says Done, and the grid's
    read after the refresh (the server's state, the write accepted) keeps it so."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, nine_sessions=True, fixed_weeks=True)
    page = page_factory(viewport={"width": 1440, "height": 900})
    _open_grid(page, dashboard_url)
    tile = page.locator(f'section.wrow [data-session="{seed.TODAY_RUN}"]')
    expect(tile.locator(".st")).to_have_count(0)
    tile.click()
    sheet = page.get_by_role("dialog")
    mark = sheet.get_by_role("button", name="Mark completed", exact=True)
    expect(mark).to_be_visible(timeout=TIMEOUT)
    # The write, then the grid's own read that the refresh after it makes.
    with page.expect_response(lambda r: urlparse(r.url).path == "/api/plan/grid", timeout=TIMEOUT) as reread:
        with page.expect_response(_completion_write, timeout=TIMEOUT) as written:
            mark.click()
        assert written.value.ok, f"the server refused the completion: {written.value.status}"
    assert reread.value.ok
    page.keyboard.press("Escape")
    expect(tile.locator(".st")).to_have_text(re.compile(r"^[,\s]*Done$"), timeout=TIMEOUT)
    page.reload()
    expect(page.locator(f'section.wrow [data-session="{seed.TODAY_RUN}"] .st')).to_have_text(
        re.compile(r"^[,\s]*Done$"), timeout=TIMEOUT)


@pytest.mark.parametrize("viewport", [
    pytest.param({"width": 1280, "height": 900}, id="1280"),
    pytest.param({"width": 390, "height": 844}, id="390"),
])
def test_below_1360_the_calendar_is_one_column_and_a_row_opens_its_page(page_factory, dashboard_url, shared_seed,
                                                                        viewport):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, nine_sessions=True, fixed_weeks=True)
    page = page_factory(viewport=viewport)
    _sign_in(page, dashboard_url)
    page.goto(f"{dashboard_url}/#/calendar")
    expect(page.locator("ol.days > li.day")).to_have_count(7, timeout=TIMEOUT)
    expect(page.locator("section.wrow")).to_have_count(0)
    overflow = page.evaluate(OVERFLOW)
    assert overflow <= 1, f"the Calendar scrolls sideways by {overflow}px at {viewport['width']} px"
    page.locator(f'ol.days [data-session="{seed.TODAY_RUN}"]').click()
    expect(page).to_have_url(re.compile(rf"#/session/{seed.TODAY_RUN}$"), timeout=TIMEOUT)
    expect(page.locator("div.detail")).to_be_visible(timeout=TIMEOUT)
    expect(page.get_by_role("dialog")).to_have_count(0)
