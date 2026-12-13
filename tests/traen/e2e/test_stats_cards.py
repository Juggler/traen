"""Stats, card by card, chip by chip and range by range (WP10, WP24; UX-011, UX-014, UX-016).

The owner reads Stats on a phone, one card at a time: every card, every chip and every range fits
390 x 844 with the page not scrolling, nothing cut off and no label on another, and the card takes the
screen down to the bottom navigation, with no tiles above it. A card has at most two rows of chips (a
sport, a measure) and a row of ranges; a chip the others rule out is drawn disabled where it always is,
so no row moves. A wide screen has the same 19 cards in a grid of two or more columns under four
chapters (three at the Small size from 1600 px, six at 3440), and a size control (Small, Medium, Large) that
sets the columns and the plots' height, kept by the browser; a card wide enough sets its chips beside its title
and figure, in at most two lines, so it is shorter (DESIGN.md, "Desktop"). Each measure is taken on the
gallery's synthetic athlete with `stats=True` (ten years, two of them week by week), so every card, chip
and range draws a plot: an empty card proves nothing, and each pass asserts the plot is there. The
audit's traps are the ones a screenshot misses: boxes of SVG text, a card's clipped overflow, a control
that measures under 44 px, and a plot squeezed to nothing by the text around it.

Around that sweep, what can only go wrong at the seams: a deep link on both screens, a link to a card
that no longer exists, an order saved against an older reel, a snapshot of the old shape or of a newer
schema, the index, a range the data does not reach, and a phone turned sideways and back.
"""

from __future__ import annotations

import datetime as dt
import json
import re

import pytest
from playwright.sync_api import expect

from tests.traen.e2e import gallery_seed as seed
from tests.traen.e2e.conftest import ROOT, SMOKE_EMAIL
from tests.traen.pages.dashboard.stats_card_rows import LABELS, RANGES
from tests.traen.pages.dashboard.stats_card_rows import ROWS as KEY_ROWS
from traen.db.tenancy import provision_user
from traen.schemas.dashboard import DashboardSnapshot

TIMEOUT = 30_000

#: The registry's cards, in reading order, with each one's title.
CARDS = re.findall(r'\{ id: "([^"]+)", cat: "[^"]+", title: "([^"]+)" \}',
                   (ROOT / "web" / "src" / "lib" / "views.js").read_text(encoding="utf-8"))
TITLES = dict(CARDS)
CHAPTERS = ["Training", "Progress", "Body", "Years"]

#: Each card's rows of chips by the row's name, as the screen names them (``stats_card_rows``).
ROWS = {card: {LABELS[row]: [LABELS[chip] for chip in chips] for row, chips in rows.items()}
        for card, rows in KEY_ROWS.items()}
_KM_RULES = {"Measure": ["Km"]}
#: The chips drawn disabled while every row is on its first chip, by row: no distance for All.
DISABLED = {"load.weekly": _KM_RULES, "vol.year_over_year": _KM_RULES, "vol.year_by_year": _KM_RULES,
            "vol.months_by_year": _KM_RULES}
#: Choices that rule chips out on another row, each with the chips it disables: a distance is never
#: All's or Strength's.
RULED_OUT = {
    "load.weekly": [({"Sport": "Run", "Measure": "Km"}, {"Sport": ["All", "Strength"]}),
                    ({"Sport": "Strength"}, {"Measure": ["Km"]})],
    "vol.year_over_year": [({"Sport": "Swim", "Measure": "Km"}, {"Sport": ["All"]})],
    "vol.year_by_year": [({"Sport": "Bike", "Measure": "Km"}, {"Sport": ["All", "Strength"]}),
                         ({"Sport": "Strength"}, {"Measure": ["Km"]})],
    "vol.months_by_year": [({"Sport": "Run", "Measure": "Km"}, {"Sport": ["All", "Strength"]})],
}

#: Below this a plot says nothing: at 390 x 844 Weekly volume's two rows of chips and its ranges leave
#: it about 280 px.
MIN_PLOT_PX = 180
#: At most this much between a phone's card and the bottom navigation: the track's own padding and a
#: little. The tiles' 68 px went to the card (WP24), and room left unused here would be lost to the plot.
NAV_GAP_PX = 24

PHONE = {"viewport": {"width": 390, "height": 844}, "has_touch": True, "is_mobile": True, "device_scale_factor": 2,
         "reduced_motion": "reduce", "service_workers": "block"}
WIDE = {"viewport": {"width": 1280, "height": 800}, "reduced_motion": "reduce", "service_workers": "block"}
#: The narrowest window where Small takes three columns (DESIGN.md, "Desktop").
LAPTOP = {"viewport": {"width": 1600, "height": 1000}, "reduced_motion": "reduce", "service_workers": "block"}
#: The owner's PC, where the three sizes give three, two and one columns (WP24, D50).
DESKTOP = {"viewport": {"width": 1920, "height": 1080}, "reduced_motion": "reduce", "service_workers": "block"}
#: The owner's ultrawide (12-13: use the full width): six, four and two columns.
ULTRAWIDE = {"viewport": {"width": 3440, "height": 1440}, "reduced_motion": "reduce", "service_workers": "block"}

#: One card's audit, in the browser: `card` is the card's root, and everything measured is in viewport px.
_AUDIT = """(card) => {
  const inner = card.querySelector('[data-reel-inner]');
  const box = inner.getBoundingClientRect();
  const main = document.querySelector('main.content');
  const visible = (el) => el.getClientRects().length > 0;
  const labels = [...card.querySelectorAll('svg text')].filter((t) => visible(t) && t.textContent.trim())
    .map((t) => ({ text: t.textContent.trim(), box: t.getBoundingClientRect() }));
  const meets = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5
    && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
  const overlaps = [];
  labels.forEach((a, i) => labels.slice(i + 1).forEach((b) => {
    if (meets(a.box, b.box)) overlaps.push(`${a.text} on ${b.text}`);
  }));
  const outside = (r) => r.left < box.left - 0.5 || r.right > box.right + 0.5
    || r.top < box.top - 0.5 || r.bottom > box.bottom + 0.5;
  const words = [...card.querySelectorAll(
    'h3, .num, .cap, .legend .item, [role="radio"], .takeaway, .note, .metric, .value',
  )].filter(visible).map((el) => ({ text: el.textContent.trim(), box: el.getBoundingClientRect() }));
  const clipped = [...labels, ...words].filter((w) => outside(w.box)).map((w) => w.text);
  const cut = [...card.querySelectorAll('h3, .metric')].filter((el) => el.scrollWidth > el.clientWidth + 1)
    .map((el) => el.textContent.trim());
  const plot = card.querySelector('[data-plot]');
  // A chart's marks that open a page ([data-mark]) are as wide as the chart gives a week: a finger's first
  // tap only pins the readout that names the mark, so a narrow bar is never opened by mistake.
  const small = [...document.querySelectorAll('button, a[href], [role="radio"], input, select, textarea')]
    .filter((el) => visible(el) && !el.closest('[inert]') && !el.disabled && !el.matches('[data-mark]'))
    .map((el) => ({ name: (el.getAttribute('aria-label') || el.textContent).trim().slice(0, 40),
                    r: el.getBoundingClientRect() }))
    .filter((c) => c.r.width < 44 - 0.5 || c.r.height < 44 - 0.5)
    .map((c) => `${Math.round(c.r.width)} x ${Math.round(c.r.height)} ${c.name}`);
  const lines = (el) => {
    if (!el) return 0;
    return Math.round(el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight));
  };
  const root = document.documentElement;
  const nav = document.querySelector('nav.bnav');
  const rows = [...card.querySelectorAll('.chips [data-row]')];
  return {
    navGap: nav && visible(nav) ? nav.getBoundingClientRect().top - box.bottom : null,
    pageScroll: Math.max(root.scrollHeight - innerHeight, main ? main.scrollHeight - main.clientHeight : 0),
    overflowX: Math.max(root.scrollWidth - innerWidth, main ? main.scrollWidth - main.clientWidth : 0),
    cardOverflow: Math.max(inner.scrollHeight - inner.clientHeight, inner.scrollWidth - inner.clientWidth),
    overlaps, clipped, cut, small,
    plot: plot ? plot.dataset.plot : null,
    range: plot ? plot.dataset.range ?? null : null,
    plotHeight: plot ? plot.getBoundingClientRect().height : 0,
    marks: plot ? plot.querySelectorAll(
      '.frame path:not([d=""]), .frame rect:not(.hit), .frame circle:not(.pt-hit), .cell, li',
    ).length : 0,
    nodata: !!card.querySelector('.nodata'),
    legend: card.querySelectorAll('.legend .item').length,
    chipRows: rows.filter((r) => r.dataset.row !== 'range').length,
    chipLines: new Set(rows.map((r) => Math.round(r.getBoundingClientRect().top))).size,
    titleLines: lines(card.querySelector('h3')),
    sentenceLines: lines(card.querySelector('.takeaway')),
  };
}"""


def _sign_in(page, base: str) -> None:
    page.goto(f"{base}/auth/callback")
    expect(page).to_have_url(re.compile(r"/(#.*)?$"), timeout=TIMEOUT)


def _open(page_factory, base: str, route: str, context: dict):
    """A signed-in page on `route`, recording what it throws."""
    page = page_factory(**context)
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, base)
    page.goto("about:blank")
    page.goto(f"{base}/{route}")
    return page, errors


def _card(page, view: str):
    return page.locator(f'[data-view="{view}"]')


def _assert_draws(audit: dict, where: str) -> None:
    """The plot is there, with marks in it: an empty card would pass every other measure."""
    assert audit["plot"], f"{where} draws no plot"
    assert not audit["nodata"], f"{where} says it has nothing to draw"
    assert audit["marks"] > 0, f"{where}'s plot holds no marks"
    assert audit["plotHeight"] >= MIN_PLOT_PX, f"{where}'s plot is {audit['plotHeight']:.0f} px tall"


def _assert_reads(audit: dict, where: str) -> None:
    """What holds on every screen: no label on another, nothing cut off, the card's own few words."""
    assert not audit["overlaps"], f"{where}: labels overlap: {audit['overlaps']}"
    assert not audit["clipped"], f"{where}: words outside the card: {audit['clipped']}"
    assert not audit["cut"], f"{where}: words cut off: {audit['cut']}"
    assert audit["cardOverflow"] <= 1, f"{where}: the card clips {audit['cardOverflow']} px of its content"
    assert audit["overflowX"] <= 1, f"{where} scrolls sideways by {audit['overflowX']} px"
    assert audit["legend"] <= 3, f"{where}: {audit['legend']} legend entries"
    assert audit["chipRows"] <= 2, f"{where}: {audit['chipRows']} rows of chips"
    assert audit["titleLines"] == 1, f"{where}: its title takes {audit['titleLines']} lines"
    assert audit["sentenceLines"] <= 3, f"{where}: its sentence takes {audit['sentenceLines']} lines"


def _chips(group) -> list[str]:
    return [t.strip() for t in group.get_by_role("radio").all_inner_texts()]


def _group(card, view: str, row: str):
    """A row of the card's chips by its name ("Sport"), or its ranges ("range")."""
    return card.get_by_role("radiogroup", name=f"{TITLES[view]}: {row}", exact=True)


def _disabled(group) -> list[str]:
    return [t.strip() for t in group.locator('[role="radio"][aria-disabled="true"]').all_inner_texts()]


def _press(group, name: str) -> None:
    radio = group.get_by_role("radio", name=name, exact=True)
    radio.click()
    expect(radio).to_be_checked(timeout=TIMEOUT)


#: A tapped readout, and whether it stays inside its card. Null with no readout: the personal bests draw none.
_READOUT = """(card) => {
  const tip = card.querySelector('.tip');
  if (!tip) return null;
  const box = card.querySelector('[data-reel-inner]').getBoundingClientRect();
  const r = tip.getBoundingClientRect();
  return { inside: r.left >= box.left - 0.5 && r.right <= box.right + 0.5
                   && r.top >= box.top - 0.5 && r.bottom <= box.bottom + 0.5,
           text: tip.innerText };
}"""


#: The cards whose plot is a list of links: a finger on it opens a page, and there is no readout to tap.
LISTS = ("tbl.bests", "well.illness")


def _sweep(page, view: str, measure, *, tap: bool = False) -> None:
    """A card's rows and ranges as the gallery athlete has them, then each chip of each row pressed with
    the other rows on their first chip, each range with the chips on theirs, and each choice that rules
    chips out, with `measure` on what each shows; with `tap`, a finger on the plot's far edge too, where a
    readout would first run off the card. The card is left as it opened."""
    page.evaluate("() => document.fonts.ready.then(() => true)")  # the labels measured are the ones that stay
    card = _card(page, view)
    rows = ROWS.get(view, {})
    ranges, opens_on = RANGES.get(view, ([], None))
    names = [g.get_attribute("aria-label") for g in card.get_by_role("radiogroup").all()]
    expected = [f"{TITLES[view]}: {row}" for row in rows] + ([f"{TITLES[view]}: range"] if ranges else [])
    assert names == expected, f"{view}'s rows"
    for row, chips in rows.items():
        group = _group(card, view, row)
        assert _chips(group) == chips, f"{view}'s {row} chips"
        expect(group.get_by_role("radio", name=chips[0], exact=True)).to_be_checked()
        assert _disabled(group) == DISABLED.get(view, {}).get(row, []), f"{view}'s {row} chips disabled at first"
    if ranges:
        assert _chips(_group(card, view, "range")) == ranges, f"{view}'s ranges"
        expect(_group(card, view, "range").get_by_role("radio", name=opens_on, exact=True)).to_be_checked()

    def look(where: str) -> None:
        card.locator("[data-plot] .frame svg, [data-plot] .cells, [data-plot] .list").first.wait_for(
            state="visible", timeout=TIMEOUT)
        audit = card.evaluate(_AUDIT)
        measure(audit, where)
        if tap and view not in LISTS:
            box = card.locator("[data-plot]").bounding_box()
            page.touchscreen.tap(box["x"] + box["width"] * 0.9, box["y"] + box["height"] * 0.7)
            # The readout measures itself and settles just after the tap.
            for _ in range(20):
                readout = card.evaluate(_READOUT)
                if readout is None or readout["inside"]:
                    break
                page.wait_for_timeout(50)
            assert readout is None or readout["inside"], f"{where}: the readout runs off the card: {readout['text']}"

    def back_to_first() -> None:
        # The last row first: its first chip stands with any chip of the rows above it.
        for row, chips in reversed(rows.items()):
            _press(_group(card, view, row), chips[0])

    look(view)
    for row, chips in rows.items():
        for chip in chips[1:]:
            if chip in DISABLED.get(view, {}).get(row, []):
                continue
            _press(_group(card, view, row), chip)
            look(f"{view}, {chip}")
        _press(_group(card, view, row), chips[0])
    for key in ranges:
        if key != opens_on:
            _press(_group(card, view, "range"), key)
            look(f"{view}, {key}")
            assert card.evaluate(_AUDIT)["range"] == key, f"{view} at {key} draws another range"
    if ranges:
        _press(_group(card, view, "range"), opens_on)
    for picks, ruled in RULED_OUT.get(view, []):
        for row, chip in picks.items():
            _press(_group(card, view, row), chip)
        for row, chips in ruled.items():
            assert _disabled(_group(card, view, row)) == chips, f"{view} with {picks}: {row} disabled"
        look(f"{view}, {' and '.join(picks.values())}")
        back_to_first()


def test_every_card_chip_and_range_fits_a_phone(page_factory, dashboard_url, shared_seed):
    """390 x 844, on a touch phone: all 19 cards in the registry's order, one at a time, stepped through
    with the next button. No card, chip or range scrolls the page or the card, or draws a label on another,
    and every control the phone can reach, a disabled chip included, is a 44 px target. Each card reaches
    down to the bottom navigation, and the grid's size control is not on the phone."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats/load.weekly", PHONE)

    def measure(audit: dict, where: str) -> None:
        _assert_draws(audit, where)
        _assert_reads(audit, where)
        assert audit["pageScroll"] <= 0, f"{where} scrolls the page by {audit['pageScroll']} px"
        assert not audit["small"], f"{where}: controls under 44 x 44 px: {audit['small']}"
        assert audit["navGap"] is not None and 0 <= audit["navGap"] <= NAV_GAP_PX, (
            f"{where} ends {audit['navGap']} px above the bottom navigation")

    expect(page.locator('[data-view="load.weekly"][data-focal]')).to_be_visible(timeout=TIMEOUT)
    expect(page.get_by_role("radiogroup", name="Chart size")).to_have_count(0)

    assert len(CARDS) == 19
    for i, (view, title) in enumerate(CARDS):
        card = page.locator(f'[data-view="{view}"][data-focal]')
        expect(card, f"card {i + 1} is {view}").to_be_visible(timeout=TIMEOUT)
        expect(card.locator("h3")).to_have_text(title)
        expect(page.locator(".pos")).to_have_text(f"{i + 1} of {len(CARDS)}")
        _sweep(page, view, measure, tap=True)
        if i + 1 < len(CARDS):
            page.get_by_role("button", name=f"Next chart, {CARDS[i + 1][1]}", exact=True).click()
    assert not errors, f"Stats threw: {errors}"


@pytest.mark.parametrize("context", [pytest.param(WIDE, id="1280"), pytest.param(LAPTOP, id="1600"),
                                     pytest.param(DESKTOP, id="1920")])
def test_every_card_chip_and_range_holds_in_a_wide_grid(page_factory, dashboard_url, shared_seed, context):
    """1280, 1600 and 1920 px: the same 19 cards in a grid of at least two columns, under their four chapters,
    no page scrolling sideways, and no label on another on any chip or range, whether a card sets its chips
    beside its title or under it."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats", context)
    expect(page.locator("[data-view]")).to_have_count(len(CARDS), timeout=TIMEOUT)
    expect(page.locator(".chapter-title")).to_have_text(CHAPTERS)
    in_order = page.locator("[data-view]").evaluate_all("(cards) => cards.map((c) => c.dataset.view)")
    assert in_order == [view for view, _title in CARDS]

    columns = page.locator("[data-view]").evaluate_all(
        "(cards) => new Set(cards.map((c) => Math.round(c.getBoundingClientRect().left))).size")
    assert columns >= 2, f"the grid has {columns} column"

    def measure(audit: dict, where: str) -> None:
        _assert_draws(audit, where)
        _assert_reads(audit, where)
        assert audit["chipLines"] <= 2, f"{where}: its chips and ranges take {audit['chipLines']} lines"

    for view, _title in CARDS:
        _sweep(page, view, measure)
    assert not errors, f"Stats threw: {errors}"


#: Each size's columns at each width, and the least height its plots draw at (Reel.svelte).
SIZES = {
    "1280": (WIDE, {"Small": (2, 260), "Medium": (2, 360), "Large": (1, 480)}),
    "1600": (LAPTOP, {"Small": (3, 260), "Medium": (2, 360), "Large": (1, 480)}),
    "1920": (DESKTOP, {"Small": (3, 260), "Medium": (2, 360), "Large": (1, 480)}),
    "3440": (ULTRAWIDE, {"Small": (6, 260), "Medium": (4, 360), "Large": (2, 480)}),
}

_GRID = """() => {
  const cards = [...document.querySelectorAll('[data-view]')];
  const labels = [...document.querySelectorAll('[data-plot] svg text')].map((t) => t.getBoundingClientRect().height);
  const plots = cards.map((c) => c.querySelector('[data-plot]')).filter(Boolean);
  return {
    columns: new Set(cards.map((c) => Math.round(c.getBoundingClientRect().left))).size,
    plots: plots.map((p) => p.getBoundingClientRect().height),
    label: Math.max(...labels),
  };
}"""

#: Every plot drawn at its box's new size: a chart measures its box and redraws a frame after it changed.
_SETTLED = """() => [...document.querySelectorAll('[data-plot] .frame')].every((f) => {
  const svg = f.querySelector(':scope > svg');
  return !svg || (Math.abs(Number(svg.getAttribute('width')) - f.clientWidth) <= 1
                  && Math.abs(Number(svg.getAttribute('height')) - f.clientHeight) <= 1);
})"""


def _each_card_draws_and_reads(page, where: str) -> None:
    """Every card of the grid on the chips it shows: the plot there with marks, and nothing overlapping or cut."""
    page.wait_for_function(_SETTLED, timeout=TIMEOUT)
    for view, _title in CARDS:
        card = _card(page, view)
        card.locator("[data-plot] .frame svg, [data-plot] .cells, [data-plot] .list").first.wait_for(
            state="visible", timeout=TIMEOUT)
        audit = card.evaluate(_AUDIT)
        _assert_draws(audit, f"{view} ({where})")
        _assert_reads(audit, f"{view} ({where})")
        assert audit["chipLines"] <= 2, f"{view} ({where}): its chips and ranges take {audit['chipLines']} lines"


@pytest.mark.parametrize("width", list(SIZES))
def test_the_size_control_sets_the_columns_and_the_plots_and_the_browser_keeps_it(page_factory, dashboard_url,
                                                                                  shared_seed, width):
    """1280 x 800, the owner's PC at 1920 x 1080 (WP24) and his ultrawide at 3440 x 1440: Small, Medium and
    Large give their columns, the
    plots taller at each size with their labels the same size, and every card still drawing and reading.
    The choice survives a reload and leaves the chapters as they were; narrowed to a phone, the reel is the
    phone's, with no control."""
    context, sizes_at = SIZES[width]
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats", context)
    expect(page.locator("[data-view]")).to_have_count(len(CARDS), timeout=TIMEOUT)
    sizes = page.get_by_role("radiogroup", name="Chart size")
    expect(sizes).to_be_visible()
    assert _chips(sizes) == list(sizes_at)
    expect(sizes.get_by_role("radio", name="Small", exact=True)).to_be_checked()  # the grid as it always was
    page.evaluate("() => document.fonts.ready.then(() => true)")

    label_px, shortest = None, 0.0
    for name, (columns, plot_px) in sizes_at.items():
        sizes.get_by_role("radio", name=name, exact=True).click()
        expect(sizes.get_by_role("radio", name=name, exact=True)).to_be_checked()
        _each_card_draws_and_reads(page, f"{name} at {width}")
        grid = page.evaluate(_GRID)
        assert grid["columns"] == columns, f"{name} at {width} lays the cards out in {grid['columns']} columns"
        assert len(grid["plots"]) == len(CARDS) and min(grid["plots"]) >= plot_px - 0.5, (
            f"{name} at {width}: a plot is {min(grid['plots']):.0f} px tall, under {plot_px}")
        assert min(grid["plots"]) > shortest, f"{name}'s shortest plot is no taller than the size before's"
        shortest = min(grid["plots"])
        label_px = label_px or grid["label"]
        assert abs(grid["label"] - label_px) <= 1, f"{name}: the plots' labels changed size"

    page.reload()
    expect(page.locator("[data-view]")).to_have_count(len(CARDS), timeout=TIMEOUT)
    expect(sizes.get_by_role("radio", name="Large", exact=True)).to_be_checked()
    expect(page.locator(".chapter-title")).to_have_text(CHAPTERS)
    assert page.evaluate(_GRID)["columns"] == sizes_at["Large"][0], "the size chosen did not outlive the reload"

    page.set_viewport_size(PHONE["viewport"])
    focal = page.locator('[data-view="load.weekly"][data-focal]')
    expect(focal).to_be_in_viewport(timeout=TIMEOUT)
    expect(sizes).to_have_count(0)
    page.wait_for_function(_SETTLED, timeout=TIMEOUT)
    audit = focal.evaluate(_AUDIT)
    _assert_draws(audit, "load.weekly, narrowed")
    assert audit["pageScroll"] <= 0, f"narrowed, the reel scrolls the page by {audit['pageScroll']} px"
    assert audit["navGap"] is not None and 0 <= audit["navGap"] <= NAV_GAP_PX, (
        f"narrowed, the card ends {audit['navGap']} px above the bottom navigation")
    assert not errors, f"Stats threw: {errors}"


#: Where a card's chips stand against its title and figure, and how many lines they take.
_PLACE = """(card) => {
  const box = (el) => el.getBoundingClientRect();
  const head = box(card.querySelector('.head'));
  const title = card.querySelector('h3');
  const range = document.createRange();
  range.selectNodeContents(title);
  const rows = [...card.querySelectorAll('.chips [data-row]')].map(box);
  const chips = box(card.querySelector('.chips'));
  return {
    card: box(card).width, height: box(card).height,
    titleRight: range.getBoundingClientRect().right, headBottom: head.bottom, headTop: head.top,
    chipsLeft: chips.left, chipsTop: chips.top, chipsBottom: chips.bottom,
    lines: new Set(rows.map((r) => Math.round(r.top))).size,
    // Each row's place in its card: pressing a chip may scroll the page, never move a chip in its card.
    rows: rows.map((r) => [Math.round(r.left - box(card).left), Math.round(r.top - box(card).top)]),
  };
}"""


def test_a_wide_card_sets_its_chips_beside_its_title_and_a_phone_under_it(page_factory, dashboard_url, shared_seed):
    """The owner's PC at 1920 x 1080, Small: a card with room sets its chips beside its title and figure, at its
    right, in at most two lines and no lower than the title and figure, so the card is shorter by their lines;
    a chip pressed there leaves every chip where it stood. A phone's card keeps them under its figure."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats", DESKTOP)
    expect(page.locator("[data-view]")).to_have_count(len(CARDS), timeout=TIMEOUT)
    page.evaluate("() => document.fonts.ready.then(() => true)")
    for view in ("load.weekly", "load.trajectory", "int.weekly", "vol.year_over_year"):
        card = _card(page, view)
        place = card.evaluate(_PLACE)
        assert place["chipsLeft"] > place["titleRight"], f"{view}'s chips are not beside its title: {place}"
        assert place["chipsTop"] <= place["headTop"] + 0.5, f"{view}'s chips start below its title: {place}"
        # No lower than the title and figure: the card is shorter by the chips' lines and the gap above them.
        assert place["chipsBottom"] <= place["headBottom"] + 0.5, f"{view}'s chips run past its figure: {place}"
        assert place["lines"] <= 2, f"{view}'s chips take {place['lines']} lines"
        # A chip pressed: the number and the plot follow it, and no chip moves.
        rows = ROWS.get(view, {})
        for row, chips in rows.items():
            for chip in [*chips[1:], chips[0]]:
                if chip in DISABLED.get(view, {}).get(row, []):
                    continue
                _press(_group(card, view, row), chip)
                assert card.evaluate(_PLACE)["rows"] == place["rows"], f"{view}'s chips moved on {chip}"

    phone, phone_errors = _open(page_factory, dashboard_url, "#/stats/load.weekly", PHONE)
    focal = phone.locator('[data-view="load.weekly"][data-focal]')
    expect(focal).to_be_visible(timeout=TIMEOUT)
    place = focal.evaluate(_PLACE)
    assert place["chipsTop"] >= place["headBottom"] - 0.5, f"a phone's chips are beside its title: {place}"
    assert not errors and not phone_errors, f"Stats threw: {errors + phone_errors}"


def test_the_standard_order_again_keeps_the_size(page_factory, dashboard_url, shared_seed):
    """The size and the athlete's own order are kept apart: with Large chosen, a card moved in the index
    makes it their order, and "Reset to the standard order" gives the chapters back, Large kept through
    a reload."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats", DESKTOP)
    sizes = page.get_by_role("radiogroup", name="Chart size")
    sizes.get_by_role("radio", name="Large", exact=True).click(timeout=TIMEOUT)
    page.get_by_role("button", name="Index", exact=True).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Choose and order").click()
    dialog.get_by_role("button", name="Move CTL, ATL, TSB. Use the arrow keys or drag.").focus()
    page.keyboard.press("ArrowDown")
    dialog.get_by_role("button", name="Done", exact=True).click()
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0, timeout=TIMEOUT)
    expect(page.locator(".chapter-title")).to_have_text(["Your order"])
    expect(sizes.get_by_role("radio", name="Large", exact=True)).to_be_checked()

    page.get_by_role("button", name="Index", exact=True).click()
    dialog.get_by_role("button", name="Choose and order").click()
    dialog.get_by_role("button", name="Reset to the standard order").click()
    dialog.get_by_role("button", name="Done", exact=True).click()
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0, timeout=TIMEOUT)
    expect(page.locator(".chapter-title")).to_have_text(CHAPTERS)

    page.reload()
    expect(page.locator(".chapter-title")).to_have_text(CHAPTERS, timeout=TIMEOUT)
    expect(sizes.get_by_role("radio", name="Large", exact=True)).to_be_checked()
    assert page.evaluate(_GRID)["columns"] == 1
    assert not errors, f"Stats threw: {errors}"


def test_a_chip_the_others_rule_out_stays_put_and_does_nothing(page_factory, dashboard_url, shared_seed):
    """Weekly volume with Hours and Km on its second row: Km is ruled out for All, so it is drawn struck
    through where it always is, says why to a pointer, takes no press and is passed over by the arrow keys.
    Chosen with a sport that records a distance, it rules out All and Strength in turn; the row never moves."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats/load.weekly", PHONE)
    card = page.locator('[data-view="load.weekly"][data-focal]')
    sport, measure = _group(card, "load.weekly", "Sport"), _group(card, "load.weekly", "Measure")
    km = measure.get_by_role("radio", name="Km", exact=True)
    expect(km).to_have_attribute("aria-disabled", "true", timeout=TIMEOUT)
    expect(km).to_have_attribute("title", "Not with All")
    at = [(b["x"], b["width"]) for b in (r.bounding_box() for r in measure.get_by_role("radio").all())]

    km.click(force=True)
    expect(measure.get_by_role("radio", name="TSS", exact=True)).to_be_checked()
    _press(measure, "Hours")
    page.keyboard.press("ArrowRight")  # past Km, round to TSS
    expect(measure.get_by_role("radio", name="TSS", exact=True)).to_be_checked()
    expect(measure.get_by_role("radio", name="TSS", exact=True)).to_be_focused()

    _press(sport, "Swim")
    _press(measure, "Km")
    expect(card.locator(".fig .unit")).to_have_text("km")
    assert _disabled(sport) == ["All", "Strength"]
    assert [(b["x"], b["width"]) for b in (r.bounding_box() for r in measure.get_by_role("radio").all())] == at
    sport.get_by_role("radio", name="Strength", exact=True).click(force=True)
    expect(sport.get_by_role("radio", name="Swim", exact=True)).to_be_checked()
    assert not errors, f"Stats threw: {errors}"


def test_a_range_chooses_the_words_and_how_far_the_plot_reaches(page_factory, dashboard_url, shared_seed):
    """Best efforts on the phone: its range row reaches 2y, and each range has its own number, caption and
    legend, the plot drawn at that range. The range outlives a trip to the next card and back."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats/perf.best_efforts", PHONE)
    card = page.locator('[data-view="perf.best_efforts"][data-focal]')
    ranges = _group(card, "perf.best_efforts", "range")
    expect(card.locator(".cap")).to_contain_text("last 12 weeks", timeout=TIMEOUT)
    expect(card.locator(".legend .item").first).to_have_text("Last 12 weeks")
    _press(ranges, "1y")
    expect(card.locator(".cap")).to_contain_text("last 12 months")
    expect(card.locator(".legend .item").first).to_have_text("Last 12 months")
    expect(card.locator('[data-plot="best_curve"]')).to_have_attribute("data-range", "1y")

    page.get_by_role("button", name="Next chart, Efficiency", exact=True).click()
    expect(page.locator('[data-view="perf.efficiency"][data-focal]')).to_be_visible(timeout=TIMEOUT)
    page.get_by_role("button", name="Previous chart, Best efforts", exact=True).click()
    expect(_group(page.locator('[data-view="perf.best_efforts"][data-focal]'), "perf.best_efforts", "range")
           .get_by_role("radio", name="1y", exact=True)).to_be_checked(timeout=TIMEOUT)
    assert not errors, f"Stats threw: {errors}"


def test_a_note_and_a_legend_follow_what_the_chips_and_the_range_draw(page_factory, dashboard_url, shared_seed):
    """Year by year's note names the years whose TSS is mostly estimated, so it stands under TSS alone,
    never under Hours or Km. HRV at a year or two draws each week's mean, and its legend says so."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats/vol.year_by_year", PHONE)
    card = page.locator('[data-view="vol.year_by_year"][data-focal]')
    expect(card.locator("[data-plot] .frame svg")).to_be_visible(timeout=TIMEOUT)
    expect(card.locator(".note")).to_have_count(0)
    measure = _group(card, "vol.year_by_year", "Measure")
    _press(measure, "TSS")
    expect(card.locator(".note")).to_have_text(re.compile(r"^TSS in \d{4}–\d{4} is mostly estimated from duration"))
    _press(_group(card, "vol.year_by_year", "Sport"), "Swim")
    _press(measure, "Km")
    expect(card.locator(".note")).to_have_count(0)

    page.evaluate("() => { location.hash = '#/stats/well.hrv'; }")
    hrv = page.locator('[data-view="well.hrv"][data-focal]')
    expect(hrv.locator(".legend .item")).to_have_text(["Each night", "7-day", "Baseline"], timeout=TIMEOUT)
    _press(_group(hrv, "well.hrv", "range"), "2y")
    expect(hrv.locator(".legend .item")).to_have_text(["Weekly mean"])
    assert not errors, f"Stats threw: {errors}"


def test_each_past_tsb_bar_wears_its_band_and_the_drafted_days_are_a_dashed_line(
        page_factory, dashboard_url, shared_seed):
    """The load chart's TSB bars (2026-12-04, E-S195): a past day's bar in its band's colour, as the
    server names the band; the drafted days have no bar and no band, only a dashed line, so no grey
    reads as the near band; the key sets the bands on the number line with the server's edges, and
    a screen reader hears each band's range and words."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats/load.trajectory", PHONE)
    card = page.locator('[data-view="load.trajectory"][data-focal]')
    expect(card.locator("[data-plot] .frame svg rect.tsb").first).to_be_attached(timeout=TIMEOUT)
    fills = card.evaluate("""(card) => {
      const tone = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim().toLowerCase();
      const hex = (rgb) => '#' + rgb.match(/\\d+/g).slice(0, 3).map((n) => (+n).toString(16).padStart(2, '0')).join('');
      const bands = ['--tsb-far-below', '--tsb-below', '--tsb-near', '--tsb-above', '--tsb-far-above'].map(tone);
      const past = [...card.querySelectorAll('rect.tsb')].map((r) => hex(getComputedStyle(r).fill));
      const line = card.querySelector('path.tsb-planned');
      return { bands, past: [...new Set(past)], dashed: getComputedStyle(line).strokeDasharray,
               drawn: !!line.getAttribute('d') };
    }""")
    assert fills["past"] and set(fills["past"]) <= set(fills["bands"]), fills
    assert len(fills["past"]) >= 2, fills  # the seed's history crosses a band edge
    assert fills["drawn"] and fills["dashed"] not in ("", "none"), fills
    expect(card.locator(".bandkey .ticks span")).to_have_text(["\u221230", "\u221210", "+5", "+25"])
    expect(card.locator(".bandkey .ends span")).to_have_text(["Load above average", "Load below average"])
    expect(card.locator(".bandkey ul.sr li")).to_have_text([
        "Above +25: load far below average", "+5 to +25: load below average", "\u221210 to +5: load near average",
        "\u221230 to \u221210: load above average", "Below \u221230: load far above average"])
    assert not errors, f"Stats threw: {errors}"


@pytest.mark.parametrize(("context", "focal"), [pytest.param(PHONE, True, id="phone"),
                                                pytest.param(WIDE, False, id="wide")])
def test_a_deep_link_lands_on_its_card(page_factory, dashboard_url, shared_seed, context, focal):
    """`#/stats/<id>` opens on that card, on a phone as the card in view and on a wide screen scrolled to it."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats/vol.months_by_year", context)
    card = page.locator('[data-view="vol.months_by_year"][data-focal]')
    expect(card).to_be_in_viewport(timeout=TIMEOUT)
    expect(page).to_have_url(re.compile(r"#/stats/vol\.months_by_year$"))
    if focal:
        expect(page.locator(".pos")).to_have_text(f"{len(CARDS)} of {len(CARDS)}")
    # A hash changed while the screen is open goes to its card too.
    page.evaluate("() => { location.hash = '#/stats/load.trajectory'; }")
    expect(page.locator('[data-view="load.trajectory"][data-focal]')).to_be_in_viewport(timeout=TIMEOUT)
    assert not errors, f"Stats threw: {errors}"


def test_a_chip_with_no_number_or_no_plot_keeps_the_chips_still(page_factory, dashboard_url, shared_seed):
    """The payload's other shapes, on one card: a chip with no number draws no figure, holding its place
    so the chips do not move under a finger, and a chip with no plot has its sentence in the plot's place."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page = page_factory(**PHONE)
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, dashboard_url)

    def thinned(route) -> None:
        snapshot = route.fetch().json()
        _ftp, pace, css = snapshot["views"]["perf.threshold_history"]["options"]
        pace.update(value=None, unit=None, caption=None)
        css.update(value=None, unit=None, caption=None, plot=None, takeaway="No threshold on this chip.")
        route.fulfill(status=200, content_type="application/json", body=json.dumps(snapshot))

    page.route("**/api/snapshot**", thinned)
    page.goto("about:blank")
    page.goto(f"{dashboard_url}/#/stats/perf.threshold_history")
    card = page.locator('[data-view="perf.threshold_history"][data-focal]')
    expect(card.locator(".nv")).to_be_visible(timeout=TIMEOUT)
    thresholds = _group(card, "perf.threshold_history", "Threshold")
    chips_at = thresholds.bounding_box()["y"]

    thresholds.get_by_role("radio", name="Threshold pace", exact=True).click()
    expect(card.locator(".nv")).to_have_count(0)
    expect(card.locator('[data-plot="threshold_steps"] .frame svg')).to_be_visible()
    assert thresholds.bounding_box()["y"] == chips_at

    thresholds.get_by_role("radio", name="CSS", exact=True).click()
    expect(card.locator(".nodata")).to_have_text("No threshold on this chip.")
    expect(card.locator("[data-plot]")).to_have_count(0)
    assert thresholds.bounding_box()["y"] == chips_at
    assert not errors, f"Stats threw: {errors}"


def test_a_chip_stays_chosen_after_opening_an_activity_and_coming_back(page_factory, dashboard_url, shared_seed):
    """Each row of the personal bests opens its activity; back on Stats, the chip is the one left."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats/tbl.bests", PHONE)
    card = page.locator('[data-view="tbl.bests"][data-focal]')
    card.get_by_role("radio", name="Run", exact=True).click()
    card.locator('[data-plot] a[href^="#/activity/"]').first.click()
    expect(page).to_have_url(re.compile(r"#/activity/"), timeout=TIMEOUT)
    expect(card).to_have_count(0, timeout=TIMEOUT)  # Stats has gone, so what comes back is a new card
    page.go_back()
    expect(card.get_by_role("radio", name="Run", exact=True)).to_be_checked(timeout=TIMEOUT)
    assert not errors, f"Stats threw: {errors}"


def _marks(card):
    """A chart's bars that open a page: links, one tab stop for the chart (stats/pointer.js)."""
    return card.locator("[data-plot] a[data-mark]")


def _week_back(card, weeks: int):
    """The bar `weeks` before the chart's tab stop (this week, or the last week drawn), and its link."""
    links = _marks(card)
    stop = links.evaluate_all("(els) => els.findIndex((e) => e.getAttribute('tabindex') === '0')")
    assert stop >= weeks, "the chart's tab stop has weeks before it"
    bar = links.nth(stop - weeks)
    return bar, bar.get_attribute("href")


def _week_title(href: str) -> str:
    """The Calendar's name for a week at least two weeks back: its ISO week number."""
    return f"Week {dt.date.fromisoformat(href.rsplit('/', 1)[1]).isocalendar().week}"


@pytest.mark.parametrize("view", ["load.weekly", "plan.completion", "int.weekly"])
def test_a_click_on_a_week_opens_it_on_the_calendar_and_back_returns(page_factory, dashboard_url, shared_seed, view):
    """On a wide screen a click on a week's bar opens that week on the Calendar at once, and Back is Stats
    again on that card."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, f"#/stats/{view}", WIDE)
    card = _card(page, view)
    expect(_marks(card).first).to_be_attached(timeout=TIMEOUT)
    bar, href = _week_back(card, 2)
    assert re.fullmatch(r"#/calendar/\d{4}-\d{2}-\d{2}", href), href
    bar.click()
    expect(page).to_have_url(re.compile(re.escape(href) + "$"), timeout=TIMEOUT)
    expect(page.locator("h2.wtitle")).to_have_text(_week_title(href), timeout=TIMEOUT)
    page.go_back()
    expect(page).to_have_url(re.compile(rf"#/stats/{re.escape(view)}$"), timeout=TIMEOUT)
    expect(_card(page, view)).to_be_visible(timeout=TIMEOUT)
    assert not errors, f"Stats threw: {errors}"


def test_a_finger_opens_a_week_on_its_second_tap(page_factory, dashboard_url, shared_seed):
    """On a phone the first tap on a bar only pins its readout, which says a second tap opens it; a tap on
    another bar moves the readout there; the second tap on the same bar opens its week."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats/load.weekly", PHONE)
    card = page.locator('[data-view="load.weekly"][data-focal]')
    expect(_marks(card).first).to_be_attached(timeout=TIMEOUT)

    def tap(bar) -> None:
        box = bar.bounding_box()
        page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)

    other, _ = _week_back(card, 3)
    bar, href = _week_back(card, 2)
    tap(other)
    expect(card.locator(".tip")).to_contain_text("Tap again", timeout=TIMEOUT)
    tap(bar)
    expect(card.locator(".tip")).to_contain_text("Tap again", timeout=TIMEOUT)
    expect(page).to_have_url(re.compile(r"#/stats/load\.weekly$"))
    tap(bar)
    expect(page).to_have_url(re.compile(re.escape(href) + "$"), timeout=TIMEOUT)
    expect(page.locator("h2.wtitle")).to_have_text(_week_title(href), timeout=TIMEOUT)
    assert not errors, f"Stats threw: {errors}"


def test_the_keys_move_along_the_weeks_and_enter_opens_one(page_factory, dashboard_url, shared_seed):
    """A chart's bars are one tab stop, this week's; the arrow keys move along the weeks, each showing its
    readout, and Enter opens the week."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats/load.weekly", WIDE)
    card = _card(page, "load.weekly")
    expect(_marks(card).first).to_be_attached(timeout=TIMEOUT)
    expect(_marks(card).and_(card.locator('[tabindex="0"]'))).to_have_count(1)
    bar, href = _week_back(card, 2)
    _week_back(card, 0)[0].focus()
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")
    expect(bar).to_be_focused()
    monday = dt.date.fromisoformat(href.rsplit("/", 1)[1])
    expect(card.locator(".tip")).to_contain_text(f"W{monday.isocalendar().week:02d}")
    page.keyboard.press("Enter")
    expect(page).to_have_url(re.compile(re.escape(href) + "$"), timeout=TIMEOUT)
    assert not errors, f"Stats threw: {errors}"


def test_a_long_session_bar_opens_its_session(page_factory, dashboard_url, shared_seed):
    """Long sessions' bars open the session each stands for: a past week's longest run as its activity, a
    week ahead's as its planned session; a week with no run opens nothing."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats/vol.longest", WIDE)
    card = _card(page, "vol.longest")
    expect(_marks(card).first).to_be_attached(timeout=TIMEOUT)
    hrefs = _marks(card).evaluate_all("(els) => els.map((e) => e.getAttribute('href'))")
    assert all(re.fullmatch(r"#/(activity|session)/[^/]+", h) for h in hrefs), hrefs
    assert not any(h.startswith("#/calendar/") for h in hrefs)
    bar, href = _week_back(card, 1)
    assert href.startswith("#/activity/"), href
    bar.click()
    expect(page).to_have_url(re.compile(re.escape(href) + "$"), timeout=TIMEOUT)
    assert not errors, f"Stats threw: {errors}"


def test_a_window_narrowed_after_a_reorder_opens_on_the_card_it_went_to(page_factory, dashboard_url, shared_seed):
    """On a wide screen, go to a card, move it in the index, narrow to the reel: that card, not the one
    that now stands where it stood."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats/load.trajectory", WIDE)
    expect(page.locator('[data-view="load.trajectory"]')).to_be_visible(timeout=TIMEOUT)
    page.get_by_role("button", name="Index", exact=True).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Choose and order").click()
    dialog.get_by_role("button", name="Move CTL, ATL, TSB. Use the arrow keys or drag.").focus()
    page.keyboard.press("ArrowDown")
    dialog.get_by_role("button", name="Done", exact=True).click()
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0, timeout=TIMEOUT)
    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator('[data-view="load.trajectory"][data-focal]')).to_be_in_viewport(timeout=TIMEOUT)
    expect(page).to_have_url(re.compile(r"#/stats/load\.trajectory$"))
    assert not errors, f"Stats threw: {errors}"


@pytest.mark.parametrize(("minutes", "labels"), [(60.0, 1), (0.0, 0)])
def test_the_running_week_is_named_so_far_only_once_it_has_any_time(page_factory, dashboard_url, shared_seed,
                                                                    minutes, labels):
    """An empty week, as on a Monday morning: no "So far" under it, where it would read as last week's."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page = page_factory(**PHONE)
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, dashboard_url)

    def this_week(route) -> None:
        snapshot = route.fetch().json()
        for chip in snapshot["views"]["int.weekly"]["options"]:
            for band, value in (("low", minutes), ("moderate", 0.0), ("high", 0.0), ("unread", 0.0)):
                chip["plot"][band][-1] = value
        route.fulfill(status=200, content_type="application/json", body=json.dumps(snapshot))

    page.route("**/api/snapshot**", this_week)
    page.goto("about:blank")
    page.goto(f"{dashboard_url}/#/stats/int.weekly")
    card = page.locator('[data-view="int.weekly"][data-focal]')
    expect(card.locator("[data-plot] .frame svg")).to_be_visible(timeout=TIMEOUT)
    expect(card.locator("[data-plot] text", has_text="So far")).to_have_count(labels)
    assert not errors, f"Stats threw: {errors}"


def test_the_index_lists_the_chapters_and_goes_to_a_card(page_factory, dashboard_url, shared_seed):
    """The index stays on both screens: every card under its chapter, and a row goes to its card."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats", WIDE)
    page.get_by_role("button", name="Index", exact=True).click()
    dialog = page.get_by_role("dialog", name="Stats index")
    expect(dialog).to_be_visible(timeout=TIMEOUT)
    expect(dialog.locator("h3")).to_have_text(CHAPTERS)
    expect(dialog.locator(".row")).to_have_count(len(CARDS))
    dialog.get_by_role("button", name="Year by year", exact=True).click()
    expect(page.locator('[data-view="vol.year_by_year"]')).to_be_in_viewport(timeout=TIMEOUT)
    expect(page).to_have_url(re.compile(r"#/stats/vol\.year_by_year$"))
    assert not errors, f"Stats threw: {errors}"


def test_a_phone_turned_sideways_hides_the_chips_and_keeps_the_choice(page_factory, dashboard_url, shared_seed):
    """Immersive: the plot fills the screen with no chips or ranges, the chosen chips' plot at the chosen
    range still in it, and turned back the same chips and range are chosen, with their number."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, stats=True)
    page, errors = _open(page_factory, dashboard_url, "#/stats/load.weekly", PHONE)
    card = page.locator('[data-view="load.weekly"][data-focal]')
    expect(card).to_be_visible(timeout=TIMEOUT)
    _press(_group(card, "load.weekly", "Sport"), "Bike")
    _press(_group(card, "load.weekly", "Measure"), "Hours")
    _press(_group(card, "load.weekly", "range"), "1y")
    number = card.locator(".nv").inner_text()
    sentence = card.locator(".takeaway").inner_text()

    page.set_viewport_size({"width": 844, "height": 390})
    turned = page.locator('[data-view="load.weekly"][data-focal]')
    expect(page.locator(".im-title")).to_have_text("Weekly volume", timeout=TIMEOUT)
    expect(turned.get_by_role("radio")).to_have_count(0)
    expect(page.get_by_role("radiogroup", name="Chart size")).to_have_count(0)  # the grid's, never immersive
    expect(turned.locator('[data-plot="week_bars"][data-range="1y"] .frame svg')).to_be_visible()
    box = turned.locator("[data-plot]").bounding_box()
    assert box["height"] >= 250, f"the immersive plot is {box['height']:.0f} px tall"
    assert box["width"] >= 700, f"the immersive plot is {box['width']:.0f} px wide"
    # A tap on the card around the plot shows the sentence the chips chose.
    turned.locator("[data-reel-inner]").click(position={"x": 4, "y": 4})
    expect(turned.locator(".im-detail")).to_have_text(sentence)

    page.set_viewport_size({"width": 390, "height": 844})
    back = page.locator('[data-view="load.weekly"][data-focal]')
    expect(_group(back, "load.weekly", "Sport").get_by_role("radio", name="Bike", exact=True)).to_be_checked(
        timeout=TIMEOUT)
    expect(_group(back, "load.weekly", "Measure").get_by_role("radio", name="Hours", exact=True)).to_be_checked()
    expect(_group(back, "load.weekly", "range").get_by_role("radio", name="1y", exact=True)).to_be_checked()
    expect(back.locator(".nv")).to_have_text(number)
    assert not errors, f"Stats threw: {errors}"


# The athlete without the Stats history from here on, then the empty one: the tests on each athlete
# stand together, so `shared_seed` seeds each once.


def test_a_range_the_data_does_not_reach_is_left_out(page_factory, dashboard_url, shared_seed):
    """The athlete without the Stats history: twelve weeks of training and five of nights. Weekly volume
    offers 3m and 6m only, and a body card whose nights reach only its first range has no range row."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL)
    page, errors = _open(page_factory, dashboard_url, "#/stats/load.weekly", PHONE)
    card = page.locator('[data-view="load.weekly"][data-focal]')
    expect(card).to_be_visible(timeout=TIMEOUT)
    assert _chips(_group(card, "load.weekly", "range")) == ["3m", "6m"]
    page.evaluate("() => { location.hash = '#/stats/well.hrv'; }")
    hrv = page.locator('[data-view="well.hrv"][data-focal]')
    expect(hrv.locator("[data-plot] .frame svg")).to_be_visible(timeout=TIMEOUT)
    expect(hrv.get_by_role("radiogroup")).to_have_count(0)
    assert not errors, f"Stats threw: {errors}"


@pytest.mark.parametrize("gone", ["season.map", "vol.weekly"])
def test_a_link_to_a_card_that_is_gone_lands_on_the_default(page_factory, dashboard_url, shared_seed, gone):
    """An old bookmark opens the first card and its address follows; it never throws. Weekly hours'
    (WP24) lands on Weekly volume, which holds its chips."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL)
    page, errors = _open(page_factory, dashboard_url, f"#/stats/{gone}", PHONE)
    expect(page.locator('[data-view="load.weekly"][data-focal]')).to_be_visible(timeout=TIMEOUT)
    expect(page).to_have_url(re.compile(r"#/stats/load\.weekly$"))
    assert not errors, f"Stats threw: {errors}"


def test_an_order_saved_against_an_older_reel_is_kept_as_far_as_it_goes(page_factory, dashboard_url, shared_seed):
    """A phone's stored order from the 40-card reel names cards that are gone: the screen starts on the
    standard order, every card there, and never throws. An order saved against the 17 cards (WP24's
    first part) keeps its order and its hidden cards: Weekly hours, merged into Weekly volume, drops out,
    and the Years cards join at its end."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL)
    page = page_factory(**PHONE)
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, dashboard_url)
    old = {"version": 1, "order": ["season.map", "well.hrv", "comp.adherence"], "hidden": ["vol.weekly"]}
    page.evaluate("(saved) => localStorage.setItem('traen.stats.preferences.v2', JSON.stringify(saved))", old)
    page.goto("about:blank")
    page.goto(f"{dashboard_url}/#/stats")
    expect(page.locator('[data-view="load.weekly"][data-focal]')).to_be_visible(timeout=TIMEOUT)
    expect(page.locator("[data-view]")).to_have_count(len(CARDS))

    saved = {"version": 1, "customized": True, "order": ["well.hrv", "vol.weekly", "load.weekly", "tbl.bests"],
             "hidden": ["vol.weekly", "tbl.bests"]}
    page.evaluate("(saved) => localStorage.setItem('traen.stats.preferences.v3', JSON.stringify(saved))", saved)
    page.goto("about:blank")
    page.goto(f"{dashboard_url}/#/stats")
    expect(page.locator("[data-view]")).to_have_count(len(CARDS) - 1, timeout=TIMEOUT)
    shown = page.locator("[data-view]").evaluate_all("(cards) => cards.map((c) => c.dataset.view)")
    assert shown[:2] == ["well.hrv", "load.weekly"]
    assert shown[-3:] == ["vol.year_over_year", "vol.year_by_year", "vol.months_by_year"]
    assert "tbl.bests" not in shown
    assert not errors, f"Stats threw: {errors}"


def test_a_snapshot_of_the_old_shape_reads_as_not_loaded(page_factory, dashboard_url, shared_seed):
    """A deploy in progress: the new screen, an old instance's payload. Stats holds its skeleton and
    throws nothing; the Profile, which reads none of the cards, still draws."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL)
    page = page_factory(**PHONE)
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, dashboard_url)
    old_view = {"takeaway": "An old view.", "coverage": "", "data": {"kind": "weekly_load", "weeks": []}}
    old = {
        "schema_version": 3, "generated_at": "2026-10-01T09:00:00Z", "profile": None,
        "headline": {"load": {"label": "Chronic load", "value": "49", "view": "season.load"},
                     "race": {"label": "A race"}},
        "views": {"season.map": old_view, "load.weekly": old_view},
    }
    page.route("**/api/snapshot**",
               lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(old)))
    page.goto("about:blank")
    page.goto(f"{dashboard_url}/#/stats")
    expect(page.locator(".skel")).to_be_visible(timeout=TIMEOUT)
    expect(page.locator("div.stats")).to_have_count(0)
    page.unroute("**/api/snapshot**")
    assert not errors, f"Stats threw on the old shape: {errors}"


def test_a_snapshot_of_a_newer_schema_reloads_the_page_once(page_factory, dashboard_url, shared_seed):
    """A tab that kept its bundle through a deploy (WP24): a snapshot of a newer schema than the bundle
    was built for reloads the page once, so the new bundle draws it, and only once, so a server ahead of
    the bundle a cache still serves never loops it. Here the server says the next schema on every read,
    and after its one reload the page draws the cards as it can."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL)
    page = page_factory(**PHONE)
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, dashboard_url)
    newer = DashboardSnapshot.model_fields["schema_version"].default + 1

    def ahead(route) -> None:
        snapshot = route.fetch().json()
        snapshot["schema_version"] = newer
        route.fulfill(status=200, content_type="application/json", body=json.dumps(snapshot))

    page.route("**/api/snapshot**", ahead)
    page.goto("about:blank")
    loads: list[str] = []
    page.on("load", lambda p: loads.append(p.url))
    page.goto(f"{dashboard_url}/#/stats")
    expect(page.locator('[data-view="load.weekly"][data-focal]')).to_be_visible(timeout=TIMEOUT)
    assert page.evaluate(f"() => sessionStorage.getItem('traen:schema-reload:{newer}')") == "1"
    page.wait_for_timeout(1500)  # time for a second reload to start, were there one
    assert len(loads) == 2, f"the page loaded {len(loads)} times: {loads}"
    expect(page.locator('[data-view="load.weekly"][data-focal]')).to_be_visible()
    page.unroute("**/api/snapshot**")
    assert not errors, f"Stats threw: {errors}"


def test_an_empty_athlete_has_the_cards_each_saying_why(page_factory, dashboard_url):
    """Nothing written yet: every card is there with its sentence in the plot's place and no figure,
    chips or ranges, and on a phone none of it scrolls the page."""
    provision_user(SMOKE_EMAIL)
    page, errors = _open(page_factory, dashboard_url, "#/stats", PHONE)
    expect(page.locator('[data-view="load.weekly"][data-focal] .nodata')).to_be_visible(timeout=TIMEOUT)
    expect(page.locator("[data-view]")).to_have_count(len(CARDS))
    expect(page.locator(".nodata")).to_have_count(len(CARDS))
    expect(page.locator("[data-view] .fig")).to_have_count(0)
    expect(page.locator('[data-view] [role="radio"]')).to_have_count(0)
    expect(page.locator("[data-plot]")).to_have_count(0)
    scrolled = page.evaluate("() => document.documentElement.scrollHeight - innerHeight")
    assert scrolled <= 0, f"an empty card scrolls the page by {scrolled} px"
    assert not errors, f"Stats threw: {errors}"
