"""The dashboard browser smoke: login -> Today -> calendar -> opening a session (#283).

Everything else in this suite proves a PIECE. `test_rest_dashboard.py` proves
`/api/snapshot` returns the right shape; `web/src/lib/*.test.js` proves the pure
`lib/` logic; `test_spa_serving.py` proves `index.html` is served. None of them
would have noticed the SPA failing to mount, a route that renders nothing, a
fetch the shell never fires, or a click that opens no session — the four ways the
dashboard is broken for an athlete while every unit test in the repo stays green.
This is the thin end-to-end that closes that gap, and it is deliberately thin:
one real browser, one real app, one real Postgres, three tests.

**What the synthetic auth proves, and what it does not.** The flow below hits the
app's own `/auth/callback`, which stamps the signed session cookie and refuses an
email with no provisioned `users` row — so the closed-circle check, the cookie,
`/me`, and every cookie-gated `/api` read are exercised for real, in a browser,
over HTTP. What is stubbed is the ONE call that reaches Google:
`web_login._google_userinfo`, the seam the app already carries for this. So this
smoke does NOT prove the Google client registration, the discovery document, the
redirect_uri, the authorization-code exchange, or the `state` round-trip. Those
need a real OAuth check against a real Google project, which cannot be
deterministic in CI and is not attempted here — `test_web_login.py` covers the pieces
of that boundary that are unit-testable.

**What it does not cover, on purpose.** Stats, sync, and
every write verb but one: the answer to a check-in the athlete's Claude scheduled
(on Today), covered by exactly one flow below. (The Profile's illness card, #140,
was the other until it went in the final-design cleanup.) Broader browser coverage
is incremental (#283 says so); this file is the floor, and its value is that it
runs on every gate rather than that it is exhaustive.
"""

from __future__ import annotations

import re

from playwright.sync_api import expect

from tests.traen.e2e.conftest import SMOKE_EMAIL, week_yaml_for
from tests.traen.plan_seed import seed_week
from traen.db.context import use_athlete
from traen.db.tenancy import provision_user
from traen.timezone import athlete_today

SESSION_ID = "s_5c0ffee001"
SESSION_TITLE = "Smoke Threshold Ride"
#: Every `expect` gets this rather than the 5 s default: the first paint waits on
#: a real snapshot computed from Postgres, and a CI runner under load is slower
#: than a laptop. Generous on the happy path costs nothing; the failure path
#: pays it once.
TIMEOUT = 20_000


def _seed_athlete_with_todays_session() -> None:
    """One provisioned athlete whose plan has a key session TODAY.

    The date comes from `athlete_today()` inside `use_athlete` — the same
    resolution `plan_view` uses to decide which sessions are "today". Reading the
    process clock instead would put the session on the wrong day for any athlete
    whose calendar differs from the runner's, which on a UTC CI box after ~22:00
    is every Copenhagen athlete: the test would go red at night, about nothing.
    """
    athlete = provision_user(SMOKE_EMAIL)
    with use_athlete(athlete):
        today = athlete_today()
        seed_week(week_yaml_for(today, title=SESSION_TITLE, session_id=SESSION_ID),
                  author="smoke", reason="browser smoke seed")


def _sign_in(page, base_url):
    """The app's own callback, in the browser, cookie and all."""
    page.goto(f"{base_url}/auth/callback")
    expect(page).to_have_url(re.compile(r"/(#.*)?$"), timeout=TIMEOUT)
    return page


def test_login_to_today_to_calendar_to_a_session(page_factory, dashboard_url):
    """The whole flow, on a desktop viewport.

    Each step asserts something only a WORKING layer underneath can produce:

    - the hero carries the seeded title AND its 55 minutes, so the assertion
      fails if `/api/snapshot` 500s, returns an empty plan, or never fires — a
      broken fetch leaves the shell rendering `<Skeleton />` or the "Failed to
      load dashboard data" line, and neither contains the session;
    - the calendar route puts today's agenda row in the DOM (`#cal-today` is
      WeekAgenda's own anchor), so a route that falls through to Today, or a
      Calendar that throws, fails here;
    - the click writes `#/session/<id>` and renders the structured set table, so
      the session-opening interaction is proven by its RESULT rather than by the
      click not raising.
    """
    _seed_athlete_with_todays_session()
    page = page_factory(viewport={"width": 1280, "height": 900})
    _sign_in(page, dashboard_url)

    # ── Today: the shell mounted, the snapshot landed, today's session has its card
    hero = page.locator(f'button.tile[data-session="{SESSION_ID}"]')
    expect(hero).to_be_visible(timeout=TIMEOUT)
    expect(hero).to_contain_text(SESSION_TITLE, timeout=TIMEOUT)
    expect(hero).to_contain_text("55", timeout=TIMEOUT)  # the prescribed duration, off the snapshot
    expect(hero).to_contain_text("Key session", timeout=TIMEOUT)

    # ── Calendar: the route changes and the agenda renders the seeded week
    page.locator("nav.side").get_by_role("button", name="Calendar").click()
    expect(page).to_have_url(re.compile(r"#/calendar$"), timeout=TIMEOUT)
    expect(page.locator("#cal-today")).to_be_visible(timeout=TIMEOUT)
    expect(page.locator(".cal")).to_contain_text(SESSION_TITLE, timeout=TIMEOUT)

    # ── Opening a session: from its card on Today, the overlay route and its content
    page.locator("nav.side").get_by_role("button", name="Today").click()
    expect(page).to_have_url(re.compile(r"#/today$"), timeout=TIMEOUT)
    page.locator(f'button.tile[data-session="{SESSION_ID}"]').click()
    expect(page).to_have_url(re.compile(rf"#/session/{SESSION_ID}$"), timeout=TIMEOUT)
    detail = page.locator("div.detail")
    expect(detail).to_be_visible(timeout=TIMEOUT)
    expect(detail).to_contain_text(SESSION_TITLE, timeout=TIMEOUT)
    # The Structured Authoring Contract's payoff: the 3x8' set is RENDERED from
    # structured fields, so a session whose structure failed to reach the client
    # shows a title and nothing else. Asserted on a segment NAME rather than on
    # "Threshold", which the title also carries and would pass vacuously.
    structure = detail.locator(".structure")
    expect(structure).to_be_visible(timeout=TIMEOUT)
    expect(structure).to_contain_text("Warm-up", timeout=TIMEOUT)


def test_today_on_a_phone_is_operable_by_keyboard(page_factory, dashboard_url):
    """The UI/UX floor, on the one screen this smoke changes the risk profile of.

    Three of the adopted floor's checks, at the smallest supported viewport
    (375 px, `DESIGN.md`):

    - **responsive** — the mobile chrome is the one that renders (`BottomNav`,
      not `SideNav`), and the page does not scroll horizontally, which the floor
      calls a defect at every supported width;
    - **keyboard/focus** — the session's card takes focus and ENTER opens the session. That
      proves the control is in the tab order and keyboard-operable; it does not
      prove the tab ORDER is sensible, which needs a human;
    - **labelled** — every visible control on the screen has an accessible name,
      so an icon-only tab cannot ship unnamed.
    """
    _seed_athlete_with_todays_session()
    page = page_factory(viewport={"width": 375, "height": 812})
    _sign_in(page, dashboard_url)

    hero = page.locator(f'button.tile[data-session="{SESSION_ID}"]')
    expect(hero).to_be_visible(timeout=TIMEOUT)
    expect(page.locator("nav.bnav")).to_be_visible(timeout=TIMEOUT)
    expect(page.locator("nav.side")).to_be_hidden(timeout=TIMEOUT)

    # The shell itself is `overflow: hidden`, so measuring the document alone would
    # be vacuous — the scrolling box is `main.content`, and that is where a too-wide
    # card actually shows up.
    overflow = page.evaluate(
        """() => {
              const main = document.querySelector('main.content');
              return Math.max(
                document.documentElement.scrollWidth - window.innerWidth,
                main ? main.scrollWidth - main.clientWidth : 0,
              );
           }"""
    )
    assert overflow <= 1, f"Today scrolls horizontally at 375 px by {overflow}px — a defect at every supported width"

    # `getClientRects()`, not `offsetParent`: the bottom nav is position:fixed, so
    # an offsetParent test would silently exempt the one icon-led control on the
    # screen — exactly the thing floor item 2 is about.
    unnamed = page.evaluate(
        """() => [...document.querySelectorAll('button, a[href]')]
              .filter((el) => el.getClientRects().length > 0)
              .filter((el) => !(el.innerText || '').trim()
                           && !el.getAttribute('aria-label')
                           && !el.getAttribute('title'))
              .map((el) => el.outerHTML.slice(0, 120))"""
    )
    assert not unnamed, "controls on Today with no accessible name (UI/UX floor 2):\n" + "\n".join(unnamed)

    hero.focus()
    expect(hero, "the session's card did not take focus — it is not keyboard-reachable").to_be_focused()
    page.keyboard.press("Enter")
    expect(page).to_have_url(re.compile(rf"#/session/{SESSION_ID}$"), timeout=TIMEOUT)
    expect(page.locator("div.detail")).to_contain_text(SESSION_TITLE, timeout=TIMEOUT)


def test_the_signed_out_and_empty_states_are_the_documented_ones(page_factory, dashboard_url):
    """The two states that are NOT the happy path, and are what an athlete meets first.

    A signed-out visitor must get the sign-in screen rather than a data error —
    the whole reason `App.svelte` gates on `/me` before it fetches — and an
    athlete with no plan yet must get the empty state the copy promises, not a
    blank page or a spinner that never resolves. Both are cheap and both have
    been wrong before in SPAs of this shape.
    """
    signed_out = page_factory(viewport={"width": 1280, "height": 900})
    signed_out.goto(dashboard_url)
    expect(signed_out.get_by_role("link", name=re.compile("Sign in", re.I))).to_be_visible(timeout=TIMEOUT)
    expect(signed_out.locator("button.tile")).to_have_count(0)

    provision_user(SMOKE_EMAIL)  # provisioned, but no plan written
    empty = page_factory(viewport={"width": 1280, "height": 900})
    _sign_in(empty, dashboard_url)
    expect(empty.locator("p.empty")).to_contain_text("No training weeks are planned yet", timeout=TIMEOUT)


# ── a check-in from the athlete's Claude, answered on Today ─────────────────

CHECK_IN_PROMPT = "Left knee pain 0-10?"


def _seed_check_in(athlete) -> str:
    """A daily check-in the athlete's Claude scheduled (``create_check_in``, through the
    ``mcp`` surface), from the athlete's today; its id. The card reads it on the athlete's
    day, whatever zone the browser runs in."""
    import datetime as dt

    from traen.app import tools
    from traen.app.surface import use_tool_caller
    from traen.db.tenancy import use_subject

    with use_athlete(athlete):
        today = athlete_today()
    with use_subject(SMOKE_EMAIL), use_tool_caller("mcp"):
        check_in = tools.create_check_in(CHECK_IN_PROMPT, "scale_0_10",
                                         active_to=(today + dt.timedelta(days=6)).isoformat(),
                                         why="the knee swelled after the long run")
    return check_in["id"]


def test_a_check_in_is_answered_by_keyboard_and_reads_back_after_reload(page_factory, dashboard_url):
    """The check-ins card on Today (the final-design cleanup: Claude asks, the dashboard
    takes the answer), held to the UI floor at 375 px:

    - the card says what it is and why it is asked;
    - a score is answered by keyboard; the result is said in the card's status line, and the
      card stays open over the answer, the pressed number keeping the focus (the phase 4
      review, P4-06; the UI review of 2026-12-02: a card folding under the thumb jumped);
    - the answer is the day's row on the answers table, and a reload (the next visit) shows
      the server's answer folded, not the click's memory; it opens and folds again by
      keyboard, the place kept each time.
    """
    from sqlalchemy import select

    from traen.db.interactions_models import Answer
    from traen.db.session import open_session

    _seed_athlete_with_todays_session()
    athlete = provision_user(SMOKE_EMAIL)
    question_id = _seed_check_in(athlete)
    page = page_factory(viewport={"width": 375, "height": 812})
    _sign_in(page, dashboard_url)

    card = page.locator(f'article[data-inbox-item="{question_id}"]')
    expect(card).to_contain_text(CHECK_IN_PROMPT, timeout=TIMEOUT)
    expect(card).to_contain_text("Check-in")
    expect(card).to_contain_text("the knee swelled after the long run")
    _floor_checks(page, "Today with a check-in")

    three = card.get_by_role("button", name="3", exact=True)
    three.focus()
    page.keyboard.press("Enter")
    expect(page.locator("[data-inbox-status]")).to_have_text("Answer saved.", timeout=TIMEOUT)
    expect(card).to_contain_text("Answered 3", timeout=TIMEOUT)
    expect(three).to_be_focused()
    expect(three).to_have_attribute("aria-pressed", "true")
    expect(card.locator("button.foldrow")).to_have_count(0)

    with use_athlete(athlete):
        today = athlete_today().isoformat()
    with use_athlete(athlete), open_session() as s:
        rows = s.execute(select(Answer.answer_date, Answer.value).where(Answer.question_id == question_id)).all()
    assert [tuple(r) for r in rows] == [(today, "3")]

    page.reload()
    fold = page.locator(f'article[data-inbox-item="{question_id}"] button.foldrow')
    expect(fold).to_contain_text("3", timeout=TIMEOUT)
    # Opened again and folded again by keyboard, the place is kept each time.
    fold.focus()
    page.keyboard.press("Enter")
    reopened = page.locator(f'article[data-inbox-item="{question_id}"]')
    expect(reopened).to_contain_text("Answered 3", timeout=TIMEOUT)
    expect(reopened.locator("button.headbtn")).to_be_focused(timeout=TIMEOUT)
    page.keyboard.press("Enter")
    expect(fold).to_be_focused(timeout=TIMEOUT)


# ── the floor every smoke screen meets ──────────────────────────────────────


def _floor_checks(page, screen: str) -> None:
    """The two floor checks every smoke screen makes: no horizontal scroll at
    375 px, and no visible control without an accessible name."""
    overflow = page.evaluate(
        """() => {
              const main = document.querySelector('main.content');
              return Math.max(
                document.documentElement.scrollWidth - window.innerWidth,
                main ? main.scrollWidth - main.clientWidth : 0,
              );
           }"""
    )
    assert overflow <= 1, f"{screen} scrolls horizontally at 375 px by {overflow}px"
    unnamed = page.evaluate(
        """() => [...document.querySelectorAll('button, a[href]')]
              .filter((el) => el.getClientRects().length > 0)
              .filter((el) => !(el.innerText || '').trim()
                           && !el.getAttribute('aria-label')
                           && !el.getAttribute('title'))
              .map((el) => el.outerHTML.slice(0, 120))"""
    )
    assert not unnamed, f"controls on {screen} with no accessible name (UI/UX floor 2):\n" + "\n".join(unnamed)


# ── the session view's expected line (session stimulus W2b) ─────────────────

EXPECTED_SESSION_ID = "s_5c0ffee0e1"
EXPECTED_TITLE = "Smoke Steady Ride"


def _seed_expected_session() -> None:
    """Today's ride with a power-authored work bout: its view carries an expected line
    (here the expected RPE, which needs no anchor: no sport and zone is enabled for an
    expected HR until the coverage census passes, and this athlete has no LTHR)."""
    from traen.plan.dates import iso_week_of

    athlete = provision_user(SMOKE_EMAIL)
    with use_athlete(athlete):
        today = athlete_today()
        weekday = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[today.weekday()]
        week = (
            f'iso_week: "{iso_week_of(today)}"\n'
            "sessions:\n"
            f"  - id: {EXPECTED_SESSION_ID}\n"
            f"    day: {weekday}\n"
            "    sport: bike\n"
            f'    title: "{EXPECTED_TITLE}"\n'
            "    purpose: aerobic development\n"
            "    prescription:\n"
            "      description: steady blocks\n"
            "      general_info:\n"
            f'        title: "{EXPECTED_TITLE}"\n'
            "        purpose: aerobic development\n"
            "        workout_type: endurance\n"
            "        estimated_duration_minutes: 50.0\n"
            "        difficulty: 4\n"
            "      session_structure:\n"
            "        - type: segment\n"
            "          name: Warm-up\n"
            "          intent: warmup\n"
            "          activity: easy_spin\n"
            "          prescription: {mode: time, time_minutes: 10.0}\n"
            "        - type: segment\n"
            "          name: Steady block\n"
            "          intent: work\n"
            "          activity: ride\n"
            "          prescription: {mode: time, time_minutes: 30.0}\n"
            "          targets:\n"
            "            intensity: {percent: 95.0, of: ftp}\n"
            "        - type: segment\n"
            "          name: Cool-down\n"
            "          intent: cooldown\n"
            "          activity: easy_spin\n"
            "          prescription: {mode: time, time_minutes: 10.0}\n"
        )
        seed_week(week, author="smoke", reason="browser smoke seed")


#: The contrast of the expected line's text against the background it actually sits on
#: (the first opaque ancestor), WCAG's relative-luminance formula.
_CONTRAST_JS = """(el) => {
  const rgb = (c) => (c.match(/[\\d.]+/g) || []).map(Number);
  const lum = ([r, g, b]) => {
    const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
  };
  let bg = null;
  for (let n = el; n; n = n.parentElement) {
    const c = rgb(getComputedStyle(n).backgroundColor);
    if (c.length >= 3 && (c.length < 4 || c[3] > 0.99)) { bg = c; break; }
  }
  bg = bg || [255, 255, 255];
  const fg = rgb(getComputedStyle(el).color);
  const [a, b] = [lum(fg), lum(bg)].sort((x, y) => y - x);
  return (a + 0.05) / (b + 0.05);
}"""


def test_the_session_view_shows_the_expected_line_operable_by_keyboard(page_factory, dashboard_url):
    """The expected line (W2b; the doc's W2 item 4 and its accessibility bar), on a phone,
    in light and dark: it is labelled "Expected" in words and announced as "Expected, not a
    target"; its text meets 4.5:1 on the background it sits on; its explanation opens from
    the keyboard, reached by Tab; and the page does not scroll sideways."""
    _seed_expected_session()
    for scheme in ("light", "dark"):
        page = page_factory(viewport={"width": 375, "height": 812}, color_scheme=scheme)
        _sign_in(page, dashboard_url)
        page.goto(f"{dashboard_url}/#/session/{EXPECTED_SESSION_ID}")
        detail = page.locator("div.detail")
        expect(detail).to_contain_text(EXPECTED_TITLE, timeout=TIMEOUT)

        line = detail.get_by_role("group", name=re.compile(r"^Expected, not a target: RPE 4 to 5"))
        expect(line).to_be_visible(timeout=TIMEOUT)
        expect(line).to_contain_text("Expected")
        expect(line).to_contain_text("RPE 4–5")
        # Beside the target, never in place of it: the step's target is still there (since m003
        # TASK-011 the structure table's target cell, relative here: this athlete has no FTP).
        expect(detail.locator(".structure .target", has_text="95% FTP")).to_be_visible()
        for part in (".cap", ".vals"):
            ratio = line.locator(part).evaluate(_CONTRAST_JS)
            assert ratio >= 4.5, f"the expected line's {part} is {ratio:.2f}:1 in {scheme} (floor 4.5:1)"
        _floor_checks(page, f"the session view ({scheme})")

        why = line.get_by_role("button", name="What is this?")
        expect(why).to_have_attribute("aria-expanded", "false")
        page.locator("body").focus()
        for _ in range(80):
            page.keyboard.press("Tab")
            if why.evaluate("(el) => el === document.activeElement"):
                break
        else:
            raise AssertionError(f"the expected line's button is not reachable by Tab ({scheme})")
        page.keyboard.press("Enter")
        expect(why).to_have_attribute("aria-expanded", "true", timeout=TIMEOUT)
        expect(line).to_contain_text("not a target: it is not sent to your watch", timeout=TIMEOUT)
        page.keyboard.press("Enter")
        expect(why).to_have_attribute("aria-expanded", "false", timeout=TIMEOUT)


OLD_SESSION_ID = "s_5c0ffee0a1"
OLD_SESSION_TITLE = "Smoke Archive Ride"


def test_past_sessions_and_calendar_weeks_load_independently_of_today(page_factory, dashboard_url):
    """Today never loads full weeks or sessions. Cold links request their own detail,
    including an old session and exactly the selected Calendar week, even if Today fails.
    """
    import datetime as dt

    from traen.plan.dates import iso_week_of

    _seed_athlete_with_todays_session()
    with use_athlete(provision_user(SMOKE_EMAIL)):
        old_day = athlete_today() - dt.timedelta(weeks=10)
        seed_week(week_yaml_for(old_day, title=OLD_SESSION_TITLE, session_id=OLD_SESSION_ID),
                  author="smoke", reason="browser smoke seed")
    old_monday = old_day - dt.timedelta(days=old_day.weekday())
    page = page_factory(viewport={"width": 1280, "height": 900})
    plan_reads = []
    page.on("request", lambda r: plan_reads.append(r.url) if "/api/plan/" in r.url else None)
    _sign_in(page, dashboard_url)

    expect(page.locator(f'button.tile[data-session="{SESSION_ID}"]')).to_contain_text(SESSION_TITLE, timeout=TIMEOUT)
    assert plan_reads == [], "Today fetched full plan detail before the athlete opened it"

    # The identity is still valid when Today's computation fails. Neither deep link
    # may depend on its summary or on the historical all-weeks read.
    page.route("**/api/today", lambda route: route.fulfill(status=500, json={
        "identity": {"email": SMOKE_EMAIL}, "error": "Today could not be loaded",
    }))
    page.goto("about:blank")
    plan_reads.clear()
    page.goto(f"{dashboard_url}/#/session/{OLD_SESSION_ID}")
    expect(page.locator("div.detail")).to_contain_text(OLD_SESSION_TITLE, timeout=TIMEOUT)
    assert plan_reads == [f"{dashboard_url}/api/plan/sessions/{OLD_SESSION_ID}"], plan_reads

    page.goto("about:blank")
    plan_reads.clear()
    page.goto(f"{dashboard_url}/#/calendar/{old_monday.isoformat()}")
    expect(page.locator(".cal")).to_contain_text(OLD_SESSION_TITLE, timeout=TIMEOUT)
    week_reads = [url for url in plan_reads if "/api/plan/weeks" in url]
    assert week_reads == [f"{dashboard_url}/api/plan/weeks?weeks={iso_week_of(old_day)}"], plan_reads
    assert all("/api/plan/history" not in url for url in plan_reads)
    assert iso_week_of(old_day) != iso_week_of(athlete_today())


def test_today_draws_before_the_snapshot_answers(page_factory, dashboard_url):
    """Today renders from `/api/today` alone: with `/api/snapshot` held, the hero is on
    screen, and the snapshot is not even asked for until Today's read has answered. Stats
    still draws once the snapshot lets go."""
    _seed_athlete_with_todays_session()
    page = page_factory(viewport={"width": 1280, "height": 900})
    order: list[str] = []
    identity_reads: list[str] = []
    page.on("request", lambda r: identity_reads.append(r.url) if r.url.endswith("/me") else None)
    page.on("request", lambda r: order.append(r.url.split("/api/")[1].split("?")[0]) if "/api/" in r.url
            and any(k in r.url for k in ("/api/today", "/api/snapshot")) else None)
    held = []
    released = []
    # A snapshot request that reaches the handler after the held ones were let go would hang: `unroute`
    # does not release a route its handler kept. Once released, a late one goes at once.
    page.route("**/api/snapshot**", lambda r: r.continue_() if released else held.append(r))
    try:
        _sign_in(page, dashboard_url)
        card = page.locator(f'button.tile[data-session="{SESSION_ID}"]')
        expect(card).to_contain_text(SESSION_TITLE, timeout=TIMEOUT)
        assert order[:1] == ["today"], f"the first read was not Today's: {order}"
        assert identity_reads == [], "Today still waited for a separate identity request"
    finally:
        released.append(True)
        for route in held:
            route.continue_()
        page.unroute("**/api/snapshot**")
    page.locator("nav.side").get_by_role("button", name="Stats").click()
    expect(page.locator("div.stats")).to_be_visible(timeout=TIMEOUT)
