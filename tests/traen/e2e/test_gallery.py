"""The screen gallery: every screen, every supported width, in each state (m003, ARCH-014).

The redesign's eyes. The builder looks at it and the owner approves from it. It is
captured from the real app serving the BUILT `web/dist`, over the browser smoke's own
fixtures: one chromium, the app in its own process, the stubbed sign-in. It is opt-in,
because it is evidence rather than a gate and takes minutes:

    python -m pytest tests/traen/e2e -m gallery -q

Output under `.gallery/<label>/`, gitignored. `GALLERY_LABEL` names the run; it defaults
to a UTC timestamp.

- `<state>/<screen>__<w>x<h>.png`: what the athlete sees first, at that width.
- `<state>/<screen>__<w>x<h>__full.png`: the whole screen, with its scroll box expanded.
- `requests/<state>__<screen>.json`: every request a FRESH 390 px phone made for that
  screen, with its type and bytes. These are the evidence for the byte budgets
  (ARCH-017) and for the same-origin rule (SEC-001).
- `<state>/<screen>__390x844.html`: that phone's screen as `scripts/ui_review/snapshot.js`
  takes it, for `render.py shoot` and a sketch (DESIGN.md, "Reviewing a screen"). The
  `busy-day` state is the UI review's athlete.
- `index.html`: the contact sheet. With `GALLERY_COMPARE=<a previous run's directory>`,
  each picture sits beside that run's.

The data is synthetic (SEC-005). `gallery_seed.py` writes it, and the serve harness
refuses any database that is not a test one.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse

import pytest
from playwright.sync_api import expect

from tests.traen.e2e import gallery_seed as seed
from tests.traen.e2e.conftest import ROOT, SMOKE_EMAIL
from tests.traen.e2e.page_checks import TIMEOUT, open_shoes, sign_in
from traen.db.tenancy import provision_user

pytestmark = pytest.mark.gallery

VIEWPORTS: tuple[tuple[int, int], ...] = ((375, 812), (390, 844), (430, 932), (768, 1024), (1280, 900))
#: The width the byte budgets are measured at (ARCH-017): each screen loads in a fresh context.
BUDGET_VIEWPORT = (390, 844)
#: After the network goes quiet, a moment for fonts, images and charts to paint.
SETTLE_MS = 800

OUT = ROOT / ".gallery" / (os.environ.get("GALLERY_LABEL") or dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ"))
COMPARE = Path(os.environ["GALLERY_COMPARE"]) if os.environ.get("GALLERY_COMPARE") else None
SNAPSHOT_JS = (ROOT / "scripts" / "ui_review" / "snapshot.js").read_text(encoding="utf-8")

STATS_VIEWS = (
    ("stats-weekly-load", "load.weekly"),
    ("stats-trajectory", "load.trajectory"),
    ("stats-completion", "plan.completion"),
    ("stats-intensity", "int.weekly"),
    ("stats-consistency", "cons.heatmap"),
    ("stats-thresholds", "perf.threshold_history"),
    ("stats-bests", "tbl.bests"),
    ("stats-hrv", "well.hrv"),
    ("stats-years", "vol.year_by_year"),
    ("stats-months", "vol.months_by_year"),
)
#: Every Stats view, by the registry's ids (web/src/lib/views.js), for the one-width pass, with its title.
STATS_TITLES = dict(re.findall(r'id: "([a-z_.]+)", cat: "[^"]+", title: "([^"]+)"',
                               (ROOT / "web" / "src" / "lib" / "views.js").read_text(encoding="utf-8")))
STATS_ALL = list(STATS_TITLES)
#: What a card shows once its chips and its range are pressed (WP24), at 390 px: each press a row's name
#: ("range" for the ranges) and the chip.
STATS_CHOICES = (
    ("weekly-volume-swim-km-1y", "load.weekly", (("Sport", "Swim"), ("Measure", "Km"), ("range", "1y"))),
    ("long-sessions-bike-km-2y", "vol.longest", (("Sport", "Bike"), ("Measure", "Km"), ("range", "2y"))),
    ("trajectory-2y", "load.trajectory", (("range", "2y"),)),
    ("best-efforts-1y", "perf.best_efforts", (("range", "1y"),)),
    ("hrv-2y", "well.hrv", (("range", "2y"),)),
    ("year-over-year-tss", "vol.year_over_year", (("Measure", "TSS"),)),
    ("year-by-year-tss", "vol.year_by_year", (("Measure", "TSS"),)),
    ("months-by-year-tss", "vol.months_by_year", (("Measure", "TSS"),)),
)
#: A phone held sideways: immersive mode needs a coarse pointer (web/src/lib/immersive.js).
LANDSCAPE = (844, 390)
#: The owner's PC, where the Stats grid's three sizes give three, two and one columns (WP24).
DESKTOP = (1920, 1080)
#: The Stats grid's sizes, as its control names them (web/src/lib/statsPrefs.js).
STATS_SIZES = ("Small", "Medium", "Large")


def full_screens() -> list[tuple[str, str]]:
    """Every route the athlete can reach, with the board week behind it. The Week
    screen is also shown on last week, so its done states are seen early in the week too (on a
    Sunday, when the board stores no last week, that route shows this week)."""
    return [
        ("today", "#/today"),
        ("week", "#/calendar"),
        ("week-last", f"#/calendar/{seed.week_monday(SMOKE_EMAIL, -1)}"),
        ("session-run-today", f"#/session/{seed.TODAY_RUN}"),
        ("session-run-done", f"#/session/{seed.DONE_RUN}"),
        ("session-ride", f"#/session/{seed.PLANNED_RIDE}"),
        ("session-ride-done", f"#/session/{seed.DONE_RIDE}"),
        ("session-swim", f"#/session/{seed.PLANNED_SWIM}"),
        ("session-swim-done", f"#/session/{seed.DONE_SWIM}"),
        ("session-mobility", f"#/session/{seed.MOBILITY}"),
        ("activity-ride", f"#/activity/{seed.UNPLANNED_RIDE_KEY}"),
        ("activities", "#/activities"),
        *[(name, f"#/stats/{view}") for name, view in STATS_VIEWS],
        ("profile", "#/profile"),
        ("profile-zones", "#/profile/zones"),
        ("profile-settings", "#/profile/settings"),
        ("profile-suggest", "#/profile/suggest"),
    ]


EMPTY_SCREENS = [
    ("today", "#/today"), ("week", "#/calendar"), ("stats-weekly-load", "#/stats/load.weekly"),
    ("activities", "#/activities"), ("profile", "#/profile"), ("plan", "#/plan"),
    ("memory", "#/profile/memory"),
]
ERROR_SCREENS = [("today", "#/today"), ("week", "#/calendar"), ("stats-weekly-load", "#/stats/load.weekly"),
                 ("session", f"#/session/{seed.TODAY_RUN}"), ("plan", "#/plan")]
#: The Session screen in the states the board week alone does not show (m003 TASK-011, UX-017).
SESSION_STATE_SCREENS = [
    ("session-run-today", f"#/session/{seed.TODAY_RUN}"),
    ("session-ride", f"#/session/{seed.PLANNED_RIDE}"),
    ("session-swim", f"#/session/{seed.PLANNED_SWIM}"),
]


def _settle(page) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=15_000)
    except Exception:  # noqa: BLE001 - a poll that never goes quiet still gets its picture
        pass
    page.wait_for_timeout(SETTLE_MS)


#: Expands every scrolling box so a full-page picture holds the whole screen. The shell
#: is `overflow: hidden` and its content scrolls inside it, so a plain full-page
#: screenshot would stop at the viewport. From 720 px the shell is also one viewport
#: tall, so an ancestor that clips a box is let grow with it, or the wide pictures stop there.
_EXPAND = """() => {
  const boxes = [...document.querySelectorAll('*')].filter((el) => {
    const s = getComputedStyle(el);
    return (s.overflowY === 'auto' || s.overflowY === 'scroll') && el.scrollHeight > el.clientHeight + 1;
  });
  const clips = new Set();
  for (const box of boxes) {
    for (let el = box.parentElement; el && el !== document.body; el = el.parentElement) {
      if (getComputedStyle(el).overflowY !== 'visible') clips.add(el);
    }
  }
  for (const el of [document.documentElement, document.body, ...clips, ...boxes]) {
    el.style.setProperty('height', 'auto', 'important');
    el.style.setProperty('max-height', 'none', 'important');
    el.style.setProperty('overflow', 'visible', 'important');
  }
  return boxes.length;
}"""


#: The app bundle's photo index, as the build inlines photos.json: `images:[{id:…`.
_PHOTO_INDEX = "images:[{id:"


def _without_photos(page, edits: list[int]) -> None:
    """Serve the app with an empty photo index, so `photoFor` finds none and every screen shows
    the composition it holds without a photo (UX-005, UX-017). `edits` counts the bundles edited,
    so a build that inlines the index differently fails the capture instead of passing silently."""
    def edit(route) -> None:
        response = route.fetch()
        body = response.text()
        if _PHOTO_INDEX in body:
            edits.append(1)
            body = body.replace(_PHOTO_INDEX, "images:[],withheld:[{id:", 1)
        route.fulfill(response=response, body=body)

    page.route("**/assets/index-*.js", edit)


#: Each screen owns its read. Loading and error captures include independent Calendar
#: and session details as well as Today and Stats; otherwise those screens still draw.
_READS = re.compile(r"/api/(today|snapshot|plan|plan/weeks|plan/grid|plan/sessions/[^/?]+)(\?|$)")


def _shoot(page, base: str, route: str, stem: Path, *, fail_snapshot: bool = False,
           hold_snapshot: bool = False, snapshot: bool = False) -> None:
    stem.parent.mkdir(parents=True, exist_ok=True)
    held: list = []
    if fail_snapshot:
        def fail_read(route) -> None:
            # A failed Today computation preserves the authenticated identity, so its
            # capture shows a data error rather than the sign-in/recovery screen.
            body = {"error": "This screen could not be loaded"}
            if urlparse(route.request.url).path == "/api/today":
                body["identity"] = {"email": SMOKE_EMAIL}
            route.fulfill(status=500, json=body)

        page.route(_READS, fail_read)
    if hold_snapshot:
        # Loading: no screen's read arrives while the pictures are taken.
        page.route(_READS, lambda r: held.append(r))
    page.goto("about:blank")
    page.goto(f"{base}/{route}")
    if hold_snapshot:
        page.wait_for_selector(".skel", timeout=TIMEOUT)
        page.wait_for_timeout(SETTLE_MS)
    else:
        _settle(page)
    if snapshot:
        stem.with_suffix(".html").write_text(page.evaluate(SNAPSHOT_JS), encoding="utf-8")
    page.screenshot(path=str(stem.with_suffix(".png")))
    page.evaluate(_EXPAND)
    page.wait_for_timeout(200)
    page.screenshot(path=str(stem.parent / f"{stem.name}__full.png"), full_page=True)
    for r in held:  # let the held reads go before their handler is removed
        r.abort()
    if fail_snapshot or hold_snapshot:
        page.unroute(_READS)


def _request_log(requests: list, base: str) -> dict:
    origin = urlparse(base).netloc
    rows = []
    unknown = 0
    for req in requests:
        try:
            size = req.sizes().get("responseBodySize", 0)
        except Exception:  # noqa: BLE001 - a request that never finished has no size
            size = 0
        response = req.response()
        if size < 0 and response is not None:
            # Chromium reports no size for a preloaded resource (the bundle, the preloaded
            # fonts); the local server does not compress, so Content-Length is the size.
            length = response.header_value("content-length")
            size = int(length) if length and length.isdigit() else -1
        if size < 0:
            unknown += 1
            size = 0
        rows.append({
            "url": req.url, "type": req.resource_type, "status": response.status if response else None,
            "bytes": size, "same_origin": urlparse(req.url).netloc in (origin, ""),
        })
    totals: dict[str, int] = {}
    for row in rows:
        totals[row["type"]] = totals.get(row["type"], 0) + row["bytes"]
    foreign = sorted({urlparse(r["url"]).netloc for r in rows if not r["same_origin"] and r["url"].startswith("http")})
    return {"bytes_by_type": totals, "foreign_hosts": foreign, "unknown_sizes": unknown, "requests": rows}


def _capture(chromium, base: str, state: str, screens: list[tuple[str, str]], *, signed_in: bool = True,
             fail_snapshot: bool = False, hold_snapshot: bool = False, photos: bool = True) -> None:
    edits: list[int] = []
    for width, height in VIEWPORTS:
        if (width, height) == BUDGET_VIEWPORT:
            continue
        context = chromium.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce",
                                       service_workers="block")
        try:
            page = context.new_page()
            if not photos:
                _without_photos(page, edits)
            if signed_in:
                sign_in(page, base)
            for name, route in screens:
                _shoot(page, base, route, OUT / state / f"{name}__{width}x{height}", fail_snapshot=fail_snapshot,
                       hold_snapshot=hold_snapshot)
        finally:
            context.close()
    # The budget width: a fresh context per screen, so each request log is a cold load.
    width, height = BUDGET_VIEWPORT
    for name, route in screens:
        context = chromium.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce",
                                       service_workers="block")
        try:
            page = context.new_page()
            if not photos:
                _without_photos(page, edits)
            if signed_in:
                sign_in(page, base)
            # A cold load for every screen: sign-in already fetched the bundle, and a cached
            # response reports no size. Chromium only, which the gallery is.
            context.new_cdp_session(page).send("Network.setCacheDisabled", {"cacheDisabled": True})
            seen: list = []
            # A lambda, not `seen.append`: Playwright tags its handlers with an attribute,
            # and a builtin method takes none.
            page.on("request", lambda req: seen.append(req))
            _shoot(page, base, route, OUT / state / f"{name}__{width}x{height}", fail_snapshot=fail_snapshot,
                   hold_snapshot=hold_snapshot, snapshot=True)
            log = _request_log(seen, base)
            (OUT / "requests").mkdir(parents=True, exist_ok=True)
            (OUT / "requests" / f"{state}__{name}.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
        finally:
            context.close()
    assert photos or edits, "the photo index was not found in the app bundle, so the no-photo state was not captured"
    _write_contact_sheet()


def _sizes(state_dir: Path) -> list[str]:
    """The widths a state was captured at, narrowest first: the gallery's own, or a state's own (the
    Stats states hold a phone held sideways and the owner's PC)."""
    found = {f.stem.split("__")[1] for f in state_dir.glob("*__*.png") if not f.stem.endswith("__full")}
    return sorted(found, key=lambda size: tuple(int(n) for n in size.split("x")))


def _write_contact_sheet() -> None:
    """`index.html`: per state, one row per screen and one column per width it was captured at."""
    parts = [
        "<!doctype html><meta charset=utf-8><title>traen screen gallery</title>",
        "<style>body{font:14px system-ui;margin:16px}table{border-collapse:collapse}td,th{border:1px solid #ccc;"
        "padding:4px;vertical-align:top}img{width:170px;display:block}.b{opacity:.85;outline:2px dashed #999}"
        "</style>",
        f"<h1>traen screen gallery — {html.escape(OUT.name)}</h1>",
    ]
    if COMPARE:
        parts.append(f"<p>Dashed pictures are the comparison run, {html.escape(str(COMPARE))}.</p>")
    for state_dir in sorted(p for p in OUT.iterdir() if p.is_dir() and p.name != "requests"):
        sizes = _sizes(state_dir)
        screens = sorted({f.name.split("__")[0] for f in state_dir.glob("*.png")})
        parts.append(f"<h2>{html.escape(state_dir.name)}</h2><table><tr><th>screen</th>"
                     + "".join(f"<th>{s}</th>" for s in sizes) + "</tr>")
        for screen in screens:
            cells = []
            for size in sizes:
                rel = f"{state_dir.name}/{screen}__{size}"
                cell = (f'<a href="{rel}__full.png"><img src="{rel}.png" alt="{screen} at {size}"></a>'
                        if (OUT / f"{rel}.png").exists() else "")
                if COMPARE and (COMPARE / f"{rel}.png").exists():
                    before = (COMPARE / f"{rel}.png").as_uri()
                    cell += f'<a href="{before}"><img class="b" src="{before}" alt="before"></a>'
                cells.append(f"<td>{cell}</td>")
            parts.append(f"<tr><th>{html.escape(screen)}</th>{''.join(cells)}</tr>")
        parts.append("</table>")
    logs = sorted((OUT / "requests").glob("*.json")) if (OUT / "requests").exists() else []
    if logs:
        parts.append("<h2>Requests at 390 px (bytes)</h2><table><tr><th>state / screen</th><th>image</th>"
                     "<th>font</th><th>script</th><th>stylesheet</th><th>fetch</th><th>foreign hosts</th></tr>")
        for log_path in logs:
            log = json.loads(log_path.read_text(encoding="utf-8"))
            t = log["bytes_by_type"]
            parts.append(f"<tr><th>{html.escape(log_path.stem)}</th>"
                         + "".join(f"<td>{t.get(k, 0):,}</td>" for k in ("image", "font", "script", "stylesheet",
                                                                         "fetch"))
                         + f"<td>{html.escape(', '.join(log['foreign_hosts']) or '—')}</td></tr>")
        parts.append("</table>")
    (OUT / "index.html").write_text("\n".join(parts), encoding="utf-8")


def test_gallery_full_and_error_states(chromium, dashboard_url):
    """The board-matching athlete on every screen; then the screens a failed snapshot reaches."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, stats=True, suggestion=True, unplanned=True)
    _capture(chromium, dashboard_url, "full", full_screens())
    _capture(chromium, dashboard_url, "error", ERROR_SCREENS, fail_snapshot=True)
    print(f"\nscreen gallery: {OUT / 'index.html'}")


#: The UI review's screens (DESIGN.md, "Reviewing a screen"), on its athlete's busy day.
BUSY_SCREENS = [
    ("today", "#/today"), ("week", "#/calendar"), ("plan", "#/plan"),
    ("session-run", f"#/session/{seed.TODAY_RUN}"), ("session-swim", f"#/session/{seed.BUSY_SWIM}"),
    ("session-ride", f"#/session/{seed.PLANNED_RIDE}"), ("session-strength-done", f"#/session/{seed.BUSY_STRENGTH}"),
    ("session-run-done", f"#/session/{seed.DONE_RUN}"), ("activities", "#/activities"),
    ("stats", "#/stats/load.weekly"), ("profile", "#/profile"),
]


def test_gallery_busy_day(chromium, dashboard_url):
    """The UI review's athlete: a training camp's day of three sessions, long notes, shoes and the plan,
    every value invented, so its snapshots may go to a reviewer of another vendor."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, busy_day=True, long_text=True, shoes=True, plan_items=True)
    _capture(chromium, dashboard_url, "busy-day", BUSY_SCREENS)


def test_gallery_empty_state(chromium, dashboard_url):
    """A provisioned athlete with nothing written yet."""
    provision_user(SMOKE_EMAIL)
    _capture(chromium, dashboard_url, "empty", EMPTY_SCREENS)


def test_gallery_plan_state(chromium, dashboard_url):
    """The Plan screen with every section (P3-SPEC PR B), Memory with every group, and Today and the Calendar
    beside them with the Plan tab shown."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, plan_items=True, memory=True)
    _capture(chromium, dashboard_url, "plan", [
        ("plan", "#/plan"), ("memory", "#/profile/memory"), ("memory-facts", "#/profile/memory/facts"),
        ("memory-note", "#/profile/memory/i_galmemnote01"), ("today", "#/today"), ("week", "#/calendar")])


def test_gallery_long_text_state(chromium, dashboard_url):
    """Long titles and notes, where text wraps and must not overlap."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, long_text=True)
    _capture(chromium, dashboard_url, "long-text", [
        ("today", "#/today"), ("week", "#/calendar"), ("session-run-today", f"#/session/{seed.TODAY_RUN}"),
    ])


def test_gallery_nine_session_week(chromium, dashboard_url):
    """Week with nine sessions: all seven days fit a 375 x 812 phone without scrolling (UX-009). This
    week as it stands today, then the seed's fixed weeks, whose progress does not depend on the day:
    fresh (nothing done yet) and progressed (every session past, in every state a row takes)."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, nine_sessions=True, fixed_weeks=True)
    _capture(chromium, dashboard_url, "nine-sessions", [
        ("week", "#/calendar"),
        ("week-fresh", f"#/calendar/{seed.fixed_monday(SMOKE_EMAIL, 'fresh')}"),
        ("week-progressed", f"#/calendar/{seed.fixed_monday(SMOKE_EMAIL, 'progressed')}"),
    ])


def test_gallery_empty_week(chromium, dashboard_url):
    """Week with nothing planned this week, and the way on to the next planned week (UX-017)."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, empty_week=True)
    _capture(chromium, dashboard_url, "empty-week", [("week", "#/calendar")])


def test_gallery_week_states(chromium, dashboard_url):
    """Week's row states the board week never shows (m003 TASK-012, UX-017): two weeks back a missed,
    a done, a modified, a key partly done and an unplanned row; in the commitment week two sessions
    and a standing commitment."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, week_states=True)
    past = seed.week_monday(SMOKE_EMAIL, -2)
    _capture(chromium, dashboard_url, "week-states", [
        ("week-past", f"#/calendar/{past}"),
        ("week-commitment", f"#/calendar/{seed.week_monday(SMOKE_EMAIL, seed.COMMITMENT_WEEKS)}"),
    ])


#: The widths the Calendar's grid is drawn at (from 1360 px; the owner's screen is 3440 x 1440).
GRID_VIEWPORTS: tuple[tuple[int, int], ...] = ((1360, 900), (1440, 900), (1920, 1080), (3440, 1440))


def test_gallery_calendar_grid(chromium, dashboard_url):
    """The Calendar from 1360 px, the grid of four weeks (the desktop calendar's design, draft 2): around
    this week, and around the week before last, whose rows hold every state a tile takes (missed, done,
    modified, partly done, unplanned); then, at 1440 px, the modified session open in the side sheet."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, week_states=True)
    states = seed.week_monday(SMOKE_EMAIL, -1)  # its rows: two weeks back to next week
    for width, height in GRID_VIEWPORTS:
        context = chromium.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce",
                                       service_workers="block")
        try:
            page = context.new_page()
            sign_in(page, dashboard_url)
            for name, route in (("grid", "#/calendar"), ("grid-states", f"#/calendar/{states}")):
                _shoot(page, dashboard_url, route, OUT / "calendar-grid" / f"{name}__{width}x{height}")
            if width == 1440:
                page.goto("about:blank")
                page.goto(f"{dashboard_url}/#/calendar/{states}")
                tile = page.locator(f'section.wrow [data-session="{seed.STATES_MODIFIED}"]')
                tile.click()
                expect(tile).to_have_attribute("aria-current", "true", timeout=TIMEOUT)
                expect(page.get_by_role("dialog").locator("div.detail")).to_be_visible(timeout=TIMEOUT)
                _settle(page)
                page.screenshot(path=str(OUT / "calendar-grid" / f"grid-sheet__{width}x{height}.png"))
        finally:
            context.close()
    _write_contact_sheet()


def test_gallery_session_states(chromium, dashboard_url):
    """The Session screen without the thresholds (relative targets), without a photo, and loading
    (m003 TASK-011, UX-017)."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, thresholds=False)
    _capture(chromium, dashboard_url, "no-threshold", SESSION_STATE_SCREENS)


def test_gallery_session_without_photos_and_loading(chromium, dashboard_url):
    """The Session and Week screens without a photo, and while their own detail reads are loading."""
    seed.seed_gallery_athlete(SMOKE_EMAIL)
    _capture(chromium, dashboard_url, "no-photo", [*SESSION_STATE_SCREENS[:2], ("week", "#/calendar")], photos=False)
    _capture(chromium, dashboard_url, "loading", [("session", f"#/session/{seed.TODAY_RUN}"), ("week", "#/calendar")],
             hold_snapshot=True)


def test_gallery_rest_day_state(chromium, dashboard_url):
    """Today with nothing planned for the day: the rest day, and the next session (UX-007)."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, rest_day=True)
    _capture(chromium, dashboard_url, "rest-day", [("today", "#/today")])


def test_gallery_signed_out(chromium, dashboard_url):
    """What a visitor without a session sees."""
    _capture(chromium, dashboard_url, "signed-out", [("login", "#/today")], signed_in=False)


def _stats_page(chromium, base: str, viewport: tuple[int, int], *, touch: bool = False):
    context = chromium.new_context(viewport={"width": viewport[0], "height": viewport[1]}, reduced_motion="reduce",
                                   service_workers="block", has_touch=touch, is_mobile=touch)
    page = context.new_page()
    sign_in(page, base)
    return context, page


def test_gallery_stats(chromium, dashboard_url):
    """Stats in the states the full set does not show (m003 TASK-013, WP24; UX-011, UX-017): every one
    of its cards at 390 px, and some after their chips and ranges are pressed; immersive mode, a phone
    held sideways at 844 x 390; the grid at 1920 x 1080 in each of its sizes, chosen with its control and
    kept through the reload each capture makes; and loading. Stats has no photo, so it has no no-photo
    state of its own."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, stats=True)
    context, page = _stats_page(chromium, dashboard_url, BUDGET_VIEWPORT)
    try:
        for view in STATS_ALL:
            # "load.weekly" would lose ".weekly__390x844" to with_suffix: the file names take a dash.
            _shoot(page, dashboard_url, f"#/stats/{view}", OUT / "stats-views" / f"{view.replace('.', '-')}__390x844")
    finally:
        context.close()

    width, height = BUDGET_VIEWPORT
    context, page = _stats_page(chromium, dashboard_url, BUDGET_VIEWPORT)
    try:
        for name, view, presses in STATS_CHOICES:
            page.goto("about:blank")
            page.goto(f"{dashboard_url}/#/stats/{view}")
            card = page.locator(f'[data-view="{view}"][data-focal]')
            for row, chip in presses:
                radio = card.get_by_role("radiogroup", name=f"{STATS_TITLES[view]}: {row}", exact=True).get_by_role(
                    "radio", name=chip, exact=True)
                radio.click(timeout=TIMEOUT)
                expect(radio).to_be_checked()
            _settle(page)
            shot = OUT / "stats-choices" / f"{name}__{width}x{height}.png"
            shot.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(shot))
    finally:
        context.close()

    width, height = LANDSCAPE
    context, page = _stats_page(chromium, dashboard_url, LANDSCAPE, touch=True)
    try:
        for name, view in STATS_VIEWS:
            _shoot(page, dashboard_url, f"#/stats/{view}", OUT / "stats-immersive" / f"{name}__{width}x{height}")
    finally:
        context.close()

    width, height = DESKTOP
    context, page = _stats_page(chromium, dashboard_url, DESKTOP)
    try:
        page.goto(f"{dashboard_url}/#/stats")
        sizes = page.get_by_role("radiogroup", name="Chart size")
        for size in STATS_SIZES:
            sizes.get_by_role("radio", name=size, exact=True).click(timeout=TIMEOUT)
            _shoot(page, dashboard_url, "#/stats", OUT / "stats-sizes" / f"stats-{size.lower()}__{width}x{height}")
            expect(sizes.get_by_role("radio", name=size, exact=True)).to_be_checked()
    finally:
        context.close()

    width, height = BUDGET_VIEWPORT
    context, page = _stats_page(chromium, dashboard_url, BUDGET_VIEWPORT)
    try:
        _shoot(page, dashboard_url, "#/stats/load.weekly", OUT / "loading" / f"stats__{width}x{height}",
               hold_snapshot=True)
    finally:
        context.close()
    _write_contact_sheet()


#: The shoe screens' widths (WP45 PR 2): the phone they are designed at and the widest the gallery takes.
SHOE_VIEWPORTS = ((390, 844), (1280, 900))


def _shoe_shots(chromium, base: str, name: str, route: str, act=None, before=None) -> None:
    """One shoe state at each of ``SHOE_VIEWPORTS``: what shows first, and the whole screen. ``act`` (the page)
    opens what the state shows, such as a form or a folded list, and brings it into view; ``before`` puts the
    data back where the state starts, before each width, when ``act`` writes."""
    for width, height in SHOE_VIEWPORTS:
        if before is not None:
            before()
        context = chromium.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce",
                                       service_workers="block")
        try:
            page = context.new_page()
            sign_in(page, base, route)
            _settle(page)
            if act is not None:
                act(page)
                _settle(page)
            stem = OUT / "shoes" / f"{name}__{width}x{height}"
            stem.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(stem.with_suffix(".png")))
            page.evaluate(_EXPAND)
            page.wait_for_timeout(200)
            page.screenshot(path=str(stem.parent / f"{stem.name}__full.png"), full_page=True)
        finally:
            context.close()


#: Scrolls an element to the top of the screen, clear of the sticky bars above it, on a phone (the document
#: scrolls) and a wide screen (the shell's main column does).
_TO_TOP = """(el) => {
  el.scrollIntoView({ block: 'start' });
  window.scrollBy(0, -96);
  document.querySelector('main.content')?.scrollBy(0, -96);
}"""


def _into_view(locate):
    """Bring what ``locate`` (the page) finds to the top of the screen before the picture."""
    def act(page) -> None:
        locate(page).first.evaluate(_TO_TOP)
    return act


def _shoe_choice(page):
    """A planned run's shoe row, its choice opened: since the UI review (D209) the shoe and kind controls sit
    behind its Change, so a state that uses them opens it first."""
    group = page.get_by_role("group", name="Shoe")
    change = group.locator("button[aria-controls]").first
    if change.get_attribute("aria-expanded") != "true":
        change.click()
    return group


def _press(name: str, then=None):
    """Press the button ``name``, then bring ``then`` (the page), or the button, into view."""
    def act(page) -> None:
        page.get_by_role("button", name=name).first.click(timeout=TIMEOUT)
        (then(page) if then else page.get_by_role("button", name=name)).first.scroll_into_view_if_needed()
    return act


def _in_the_shoes(act):
    """``act`` on the Profile once its shoes' row is open."""
    def opened(page) -> None:
        open_shoes(page)
        act(page)
    return opened


def test_gallery_shoes(chromium, dashboard_url):
    """The shoe screens (WP45 PR 2) at 390 px and 1280 px: the shoes in Profile's Equipment (the list with a shoe
    past its limit, the add form open, the retired shoes unfolded, the runs with no shoe); Today with a planned run's
    shoe; the session page with the job's pick not confirmed, then confirmed, the athlete's own pick and a test
    with none; and the activity page with each origin of its shoe and a run before the shoe's first day."""
    import uuid

    from sqlalchemy import select

    from traen.db.coach_models import PlanSession
    from traen.db.context import use_athlete
    from traen.db.session import open_session
    from traen.db.shoe_models import SessionShoe
    from traen.shoes.store import session_content_hash, set_activity_shoe, set_session_shoe

    seed.seed_gallery_athlete(SMOKE_EMAIL, shoes=True)
    shoes = {name: uuid.UUID(shoe_id) for name, shoe_id in seed.shoe_ids(SMOKE_EMAIL).items()}
    athlete = provision_user(SMOKE_EMAIL)

    def card(page):
        return page.get_by_role("region", name="Equipment")

    def shoe(page):
        return _shoe_choice(page)

    _shoe_shots(chromium, dashboard_url, "profile-shoes", "#/profile", _in_the_shoes(_into_view(card)))
    _shoe_shots(chromium, dashboard_url, "profile-shoes-add", "#/profile",
                _in_the_shoes(_press("Add a shoe", lambda page: page.get_by_role("form", name="Add a shoe"))))
    _shoe_shots(chromium, dashboard_url, "profile-shoes-retired", "#/profile",
                _in_the_shoes(_press("Retired shoes (1)")))
    _shoe_shots(chromium, dashboard_url, "profile-shoes-runs-with-no-shoe", "#/profile",
                _in_the_shoes(_press("Show the runs and put a shoe on each",
                                     lambda page: page.get_by_role("list", name="Runs with no shoe"))))
    _shoe_shots(chromium, dashboard_url, "today-shoe", "#/today")
    _shoe_shots(chromium, dashboard_url, "session-not-confirmed", f"#/session/{seed.TODAY_RUN}", _into_view(shoe))
    _shoe_shots(chromium, dashboard_url, "session-athletes-pick", f"#/session/{seed.SHOE_TEMPO}", _into_view(shoe))
    _shoe_shots(chromium, dashboard_url, "session-test", f"#/session/{seed.SHOE_TEST}", _into_view(shoe))
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, seed.TODAY_RUN, shoes["Cushion pair"])  # the athlete's one tap
    _shoe_shots(chromium, dashboard_url, "session-confirmed", f"#/session/{seed.TODAY_RUN}", _into_view(shoe))

    # The done run's shoe from each origin, then a choice dated before the shoe's first day.
    with use_athlete(athlete), open_session() as s:
        row = s.execute(select(PlanSession).where(PlanSession.id == seed.DONE_RUN)).scalar_one()
        s.add(SessionShoe(session_id=seed.DONE_RUN, shoe_id=shoes["Daily trainer"], chosen_by="job",
                          rule_row="easy", content_hash=session_content_hash(row)))
    route = f"#/session/{seed.DONE_RUN}"
    _shoe_shots(chromium, dashboard_url, "session-done-from-session-not-confirmed", route, _into_view(shoe))
    with use_athlete(athlete), open_session() as s:
        set_session_shoe(s, seed.DONE_RUN, shoes["Daily trainer"])
    _shoe_shots(chromium, dashboard_url, "session-done-from-session", route, _into_view(shoe))
    with use_athlete(athlete), open_session() as s:
        set_activity_shoe(s, seed.RUN_KEY, shoes["Daily trainer"])
    _shoe_shots(chromium, dashboard_url, "session-done-your-choice", route, _into_view(shoe))
    with use_athlete(athlete), open_session() as s:
        set_activity_shoe(s, seed.RUN_KEY, shoes["Cushion pair"])
    _shoe_shots(chromium, dashboard_url, "session-done-before-the-shoes-first-day", route, _into_view(shoe))
    _write_contact_sheet()


def test_gallery_shoe_kind(chromium, dashboard_url):
    """The kind of run on a planned run (WP46 PR 3, part 2) at 390 px and 1280 px: the kind the model read; the
    "Change kind" control opened (drawn as an open list, since a native drop-down is not in a screenshot); after
    the athlete set another kind ("Set by you", the shoe re-picked); a kind from the plan's workout type; and a
    test."""
    from sqlalchemy import update

    from traen.db.context import use_athlete
    from traen.db.session import open_session
    from traen.db.shoe_models import SessionShoe
    from traen.shoes.pick_job import set_session_kind

    seed.seed_gallery_athlete(SMOKE_EMAIL, shoes=True)
    athlete = provision_user(SMOKE_EMAIL)

    def kind(page):
        _shoe_choice(page)
        return page.locator("div.detail").get_by_role("group", name="Change kind")

    def set_kind(value):
        def act() -> None:
            with use_athlete(athlete), open_session() as s:
                set_session_kind(s, seed.TODAY_RUN, value)
        return act

    route = f"#/session/{seed.TODAY_RUN}"
    _shoe_shots(chromium, dashboard_url, "kind-read", route, _into_view(lambda page: page.locator(".kitrow")))

    def opened(page) -> None:
        control = kind(page).get_by_role("combobox")
        control.focus()
        control.evaluate("(el) => { el.size = el.options.length; el.style.height = 'auto'; el.style.flex = '1 1 100%';"
                         " el.style.borderRadius = '12px'; el.style.padding = '8px';"
                         " el.parentElement.style.flexWrap = 'wrap'; }")
        page.locator(".kitrow").first.evaluate(_TO_TOP)
    _shoe_shots(chromium, dashboard_url, "kind-control-open", route, opened)

    def changed(page) -> None:
        with page.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/kind")):
            kind(page).get_by_role("combobox").select_option(label="Long run")
        kind(page).get_by_text("Set by you").wait_for(timeout=TIMEOUT)
        page.locator(".kitrow").first.evaluate(_TO_TOP)
    _shoe_shots(chromium, dashboard_url, "kind-set-by-you", route, changed, before=set_kind(None))

    def from_the_plan() -> None:
        set_kind(None)()
        with use_athlete(athlete), open_session() as s:
            s.execute(update(SessionShoe).where(SessionShoe.session_id == seed.TODAY_RUN).values(kind_source="plan"))
    _shoe_shots(chromium, dashboard_url, "kind-from-the-plan", route,
                _into_view(lambda page: page.locator(".kitrow")), before=from_the_plan)
    _shoe_shots(chromium, dashboard_url, "kind-test", f"#/session/{seed.SHOE_TEST}",
                _into_view(lambda page: page.locator(".kitrow")))
    _write_contact_sheet()


def test_gallery_shoe_table(chromium, dashboard_url):
    """"Which shoe for which run" (WP46 PR 2) at 390 px and 1280 px: the card's table as seeded (a pinned row, a
    stand-in, a row whose pin ended when its shoe was retired); while another shoe is being set on a row; after
    a shoe is retired; the offer on the session page and on Today after the shoe was changed; and the row after
    the offer was taken."""
    import uuid

    from sqlalchemy import update

    from traen.db.context import use_athlete
    from traen.db.session import open_session
    from traen.db.shoe_models import Shoe
    from traen.shoes.store import set_pin, set_session_shoe

    seed.seed_gallery_athlete(SMOKE_EMAIL, shoes=True)
    shoes = {name: uuid.UUID(shoe_id) for name, shoe_id in seed.shoe_ids(SMOKE_EMAIL).items()}
    athlete = provision_user(SMOKE_EMAIL)

    def table(page):
        return page.get_by_role("list", name="Which shoe for which run")

    def shoe(page):
        return _shoe_choice(page)

    _shoe_shots(chromium, dashboard_url, "table", "#/profile",
                _in_the_shoes(_into_view(lambda page: page.locator(".ktable"))))

    def choosing(page) -> None:
        """The long run set to the cushion pair, its answer held: the row as the card shows it at once."""
        page.route("**/api/shoes/kinds/**", lambda route: None)  # never answered while the picture is taken
        row = table(page).locator(".kind", has_text="Long run").filter(has_not_text="quality").first
        # The row opens its choice (redesign round 16); the picture stopped there until this click.
        row.locator("button.khead").click()
        row.get_by_role("combobox").select_option(label="Cushion pair (max-cushion shoe)")
        row.evaluate(_TO_TOP)
    _shoe_shots(chromium, dashboard_url, "table-choosing", "#/profile", _in_the_shoes(choosing))

    def run_back_to_the_jobs_pick() -> None:
        with use_athlete(athlete), open_session() as s:
            set_session_shoe(s, seed.TODAY_RUN, shoes["Cushion pair"])  # kind kept: the change can offer again

    def change_the_shoe(locate):
        def act(page) -> None:
            group = locate(page)
            with page.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/shoe")):
                choice = group.get_by_role("combobox", name="Shoe for this run")
                choice.select_option(label="Daily trainer (daily shoe)")
            group.get_by_role("button", name="Use Daily trainer for every Easy run").wait_for(timeout=TIMEOUT)
            group.first.evaluate(_TO_TOP)
        return act

    _shoe_shots(chromium, dashboard_url, "offer-session", f"#/session/{seed.TODAY_RUN}", change_the_shoe(shoe),
                before=run_back_to_the_jobs_pick)

    def take_the_offer(page) -> None:
        change_the_shoe(shoe)(page)
        with page.expect_response(lambda r: r.request.method == "PUT" and "/api/shoes/kinds/" in r.url):
            shoe(page).get_by_role("button", name="Use Daily trainer for every Easy run").click()
        shoe(page).locator(".taken[role=status]").wait_for(timeout=TIMEOUT)

    def no_easy_pin() -> None:
        run_back_to_the_jobs_pick()
        with use_athlete(athlete), open_session() as s:
            set_pin(s, "easy", None)

    _shoe_shots(chromium, dashboard_url, "offer-taken-session", f"#/session/{seed.TODAY_RUN}", take_the_offer,
                before=no_easy_pin)
    _shoe_shots(chromium, dashboard_url, "offer-taken-table", "#/profile",
                _in_the_shoes(lambda page: table(page).locator(".kind", has_text="Easy run").first.evaluate(_TO_TOP)))

    def daily_back() -> None:
        with use_athlete(athlete), open_session() as s:
            s.execute(update(Shoe).where(Shoe.id == shoes["Daily trainer"]).values(retired_at=None))

    def retire(page) -> None:
        card = open_shoes(page)
        card.get_by_role("button", name="Edit Daily trainer").click()  # retiring waits in the edit
        with page.expect_response(lambda r: r.request.method == "PATCH"):
            card.get_by_role("button", name="Retire Daily trainer").click()
        table(page).get_by_text("Changed: Daily trainer retired").first.wait_for(timeout=TIMEOUT)
        table(page).evaluate(_TO_TOP)
    _shoe_shots(chromium, dashboard_url, "table-after-a-retirement", "#/profile", retire, before=daily_back)
    _write_contact_sheet()
