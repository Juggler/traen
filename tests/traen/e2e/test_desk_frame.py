"""The desktop's frame: the top bar keeps to the content's edges (DESIGN.md, "Desktop", "The frame").

The header band (`TopBar`: Back or the title, the freshness stamp, Sync, the hairline) is as wide as the
screen's content at every width. Two ways it parted, both measured with a desktop's scrollbar:

- a column wider than the room fills it, and the content's scroller keeps a scrollbar gutter on both
  edges; the bar ran that gutter wider on each side until its own box took the same gutters (12-11);
- a screen on the whole width (Stats, the Calendar's grid from 1360 px) scrolls with its scrollbar at the
  right, and the bar ran past it by that width (read back on the owner's PC, 12-11) until both boxes
  kept one gutter there (`AppShell`).

Headless Chromium hides scrollbars, which hid the second: this module's browser draws them, 15 px wide as
on the owner's Windows PC. And only the content scrolls: the window beside it never does.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

from tests.traen.e2e import gallery_seed as seed
from tests.traen.e2e.conftest import SMOKE_EMAIL
from tests.traen.e2e.page_checks import TIMEOUT, sign_in


@pytest.fixture(scope="module")
def chromium():
    """The conftest's browser, but with scrollbars drawn (Playwright passes `--hide-scrollbars` by default)."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(ignore_default_args=["--hide-scrollbars"])
        try:
            yield browser
        finally:
            browser.close()


#: The top bar's inner edges (inside its padding), the screen's root box and the scroller's scrollbar width.
_BAR_AND_ROOT = """(root) => { const bar = document.querySelector('.top'); const s = getComputedStyle(bar);
  const b = bar.getBoundingClientRect(); const r = document.querySelector(root).getBoundingClientRect();
  const c = document.querySelector('main.content');
  return { barLeft: b.left + parseFloat(s.paddingLeft), barRight: b.right - parseFloat(s.paddingRight),
           left: r.left, right: r.right, scrollbar: c.offsetWidth - c.clientWidth,
           scrolls: c.scrollHeight > c.clientHeight }; }"""


@pytest.mark.parametrize(("route", "ready", "root"), [
    pytest.param("#/today", "div.page", "div.page", id="today"),
    pytest.param("#/plan", "#plan-rules-h", "div.page", id="plan"),
    pytest.param("#/profile/memory", "#group-goals", "div.page", id="memory"),
    pytest.param(f"#/session/{seed.BUSY_SWIM}", "div.detail article.hero", "div.detail", id="session"),
    pytest.param(f"#/session/{seed.DONE_RUN}", "div.detail .chart", "div.detail", id="session-done"),
    pytest.param(f"#/activity/{seed.UNPLANNED_RIDE_KEY}", "div.detail .chart", "div.detail", id="activity"),
    pytest.param("#/calendar", "section.wrow .tile", "div.cgrid", id="calendar-grid"),
    pytest.param("#/stats", ".stats .reelcard", "div.stats", id="stats"),
])
@pytest.mark.parametrize("viewport", [pytest.param({"width": 1440, "height": 800}, id="1440"),
                                      pytest.param({"width": 1600, "height": 1000}, id="1600")])
def test_the_top_bar_keeps_to_the_content_s_edges(page_factory, dashboard_url, shared_seed, viewport, route,
                                                   ready, root):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, busy_day=True, plan_items=True, unplanned=True)
    page = page_factory(viewport=viewport)
    sign_in(page, dashboard_url, route)
    expect(page.locator(ready).first).to_be_visible(timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")
    box = page.evaluate(_BAR_AND_ROOT, root)
    assert box["scrollbar"] > 0, f"no scrollbar was drawn, so the edges were not measured with one: {box}"
    assert abs(box["barLeft"] - box["left"]) <= 0.5 and abs(box["barRight"] - box["right"]) <= 0.5, (
        f"the top bar and {route} part at {viewport['width']} px: {box}")
    # Only the content scrolls on a desktop: a screen-reader-only label (`.sr`, absolute) with no positioned
    # ancestor sat at its place in the content's scroll and stretched the window, which drew a second
    # scrollbar beside the content's (the Calendar's week column, read back 12-12).
    window_scroll = page.evaluate("document.documentElement.scrollHeight - innerHeight")
    assert window_scroll <= 0, f"the window scrolls {window_scroll} px beside the content at {route}"
