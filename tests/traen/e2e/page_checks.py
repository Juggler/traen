"""What the browser tests share: the sign-in, the one wait, a write's answer, and the floor every screen meets (no
sideways scroll, no unnamed control, a visible focus ring), as scripts for ``page.evaluate``."""

import re

from playwright.sync_api import expect

#: Every wait gets this rather than Playwright's 5 s: the first paint waits on a real snapshot
#: computed from Postgres, and a CI runner under load is slower than a laptop.
TIMEOUT = 30_000


def sign_in(page, base: str, route: str | None = None) -> None:
    """The app's own callback, in the browser, cookie and all; then `route`, when one is given."""
    page.goto(f"{base}/auth/callback")
    expect(page).to_have_url(re.compile(r"/(#.*)?$"), timeout=TIMEOUT)
    if route is not None:
        page.goto(f"{base}/{route}")


def written(page, method: str, path: str):
    """The server's answer to a write to ``path``, for a ``with`` around the press that sends it."""
    return page.expect_response(lambda r: r.request.method == method and r.url.endswith(path), timeout=TIMEOUT)


def open_shoes(page):
    """The Profile's Equipment card, its shoes' row opened: their list, the runs with none and the table are in it."""
    card = page.get_by_role("region", name="Equipment")
    card.get_by_role("button", name=re.compile("^Shoes")).click(timeout=TIMEOUT)
    return card


#: How far the page, or its main column, scrolls sideways, in px.
OVERFLOW = """() => {
  const main = document.querySelector('main.content');
  return Math.max(document.documentElement.scrollWidth - window.innerWidth,
                  main ? main.scrollWidth - main.clientWidth : 0);
}"""


#: The visible controls a screen reader would announce with no name.
UNNAMED = """() => [...document.querySelectorAll('button, a[href], input, textarea, select, [role="checkbox"]')]
  .filter((el) => el.getClientRects().length > 0)
  .filter((el) => {
    const labelled = el.labels && [...el.labels].some((l) => (l.innerText || '').trim());
    return !(el.innerText || '').trim() && !el.getAttribute('aria-label') && !el.getAttribute('aria-labelledby')
      && !el.getAttribute('title') && !labelled && !el.getAttribute('placeholder');
  })
  .map((el) => el.outerHTML.slice(0, 120))"""


#: The focused element's ring: an outline or a box-shadow that is actually drawn.
FOCUS_RING = """() => {
  const s = getComputedStyle(document.activeElement);
  const outline = s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0;
  return outline || (s.boxShadow && s.boxShadow !== 'none');
}"""


def assert_floor(page, where: str) -> None:
    """No sideways scroll and no unnamed control on the page as it stands."""
    overflow = page.evaluate(OVERFLOW)
    assert overflow <= 1, f"{where} scrolls sideways by {overflow}px"
    unnamed = page.evaluate(UNNAMED)
    assert not unnamed, f"controls on {where} with no accessible name:\n" + "\n".join(unnamed)


#: A card's visible controls under 44 px; a field is as tall as a button.
_SMALL = """(card) => [...card.querySelectorAll(
    'button, a[href], input:not([type="checkbox"]), select, textarea, label:has(input[type="checkbox"])')]
  .filter((el) => el.getClientRects().length > 0)
  .map((el) => ({ html: el.outerHTML.slice(0, 100), w: el.getBoundingClientRect().width,
                  h: el.getBoundingClientRect().height }))
  .filter((t) => t.w < 44 - 0.5 || t.h < 44 - 0.5)"""


def assert_card_floor(card, where: str) -> None:
    """The page's floor with ``card``, one that opens in place to a form, as it stands: every control in it 44 px."""
    card.page.wait_for_load_state("networkidle")
    assert_floor(card.page, where)
    small = card.evaluate(_SMALL)
    assert not small, f"targets on {where} under 44 x 44 px:\n" + "\n".join(
        f"{t['w']:.0f} x {t['h']:.0f}: {t['html']}" for t in small)
