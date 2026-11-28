"""The floor every screen meets in the browser tests, as scripts for ``page.evaluate``: no sideways
scroll, no unnamed control, a visible focus ring."""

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
