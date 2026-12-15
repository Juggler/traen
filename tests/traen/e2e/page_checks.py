"""What the browser tests share: the sign-in, the one wait, and the floor every screen meets (no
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
