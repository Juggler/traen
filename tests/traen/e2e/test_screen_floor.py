"""The UI floor on every redesigned screen (m003 TEST-005; UX-014, UX-016, SEC-001).

Each redesigned screen, seeded with the gallery's synthetic athlete, at 375 x 812 px:

- **no horizontal scroll**, measured on the document and on the scrolling `main.content`
  (the shell is `overflow: hidden`, so the document alone would be vacuous);
- **every visible control has an accessible name**;
- **the primary action is reached by keyboard**: tabbing from the top of the page arrives at
  it, its focus is visible, and Enter does what it says;
- **primary actions and navigation targets are at least 44 x 44 CSS px**;
- **every request is same-origin**.

A screen joins `SCREENS` in the PR that redesigns it, with its primary action's name and
what Enter on it must lead to: a URL; for an action that acts where it is, `PRESSED` (the
server accepts its write, the control reports itself pressed and keeps the focus, in sight,
through the re-render the write brings, and a reload still shows it pressed); or, for an action
that needs an entry first, `DESCRIBED` (it is never disabled for it, DESIGN.md "Disabled buttons":
Enter puts the focus in the field it needs, which shows what to write as its description).
Today is the first (TASK-010). Session follows (TASK-011): a planned run (its completion
toggle) and a planned swim (the swim report's Send, which says what it needs when pressed with the
field empty: the gallery's swim is two days ahead, which offers no report, so the test reads it as
today's, `_AS_TODAY`). A done run, Week (TASK-012) and Stats (TASK-013) are `READING` screens: a done
session's recording is on it, with nothing left to open (D305), and the others' one action, "Ask coach
about this week" and "about this chart", went with the in-app coach (the final-design cleanup, decision
D5). They meet the rest of the floor, with the content they show (`READY`) waited for in place of the
action.

Week also has a measure of its own (UX-009): with a nine-session week seeded, all seven days are
visible at 375 x 812 without scrolling, with room to spare, its rows and week steps are 44 px
targets, it shows no photo (DESIGN.md: only the session card and Today's cards; its slim one went in
redesign round 22), and its rows' lines line up: every first figure starts at one place, every end
word ends at one place, and no row drops its time or distance. The week's height must not depend on
the day the suite runs, so the measure is taken on the seed's fixed weeks (`fixed_weeks=True`): a
fresh week, nothing done yet, and a progressed week, every session past and in every state a row
takes, each with nine sessions (the board week's six and three more, so the six-session week fits if
these do); and the days' place on the states seed's commitment week, which no other week's days reach
(`test_gallery_seed.py` checks all seven weekdays). This week is measured too, as it stands on the day.

The activity page and the Profile's two pages meet the floor too, though no m003 task redesigned
them: the smoke flows that held them to it left with the features they drove, in the final-design
cleanup. A route that cleanup retired lands on a page that exists.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

import pytest
from playwright.sync_api import expect

from tests.traen.e2e import gallery_seed as seed
from tests.traen.e2e.conftest import ARTIFACTS, SMOKE_EMAIL
from tests.traen.e2e.page_checks import FOCUS_RING, TIMEOUT, assert_floor, sign_in

#: Enough presses to cross any one screen's controls; more means the action is not reachable.
MAX_TABS = 80

#: What Enter on a primary action that acts in place must lead to: its write accepted, the control pressed.
PRESSED = "pressed"
#: What Enter on a primary action that needs an entry first must lead to: the focus in that field, which
#: shows what to write as its description.
DESCRIBED = "described"
#: A screen with no primary action, read rather than acted on: it meets the rest of the floor.
READING = "reading"

#: What a `READING` screen is waited for by, in place of its action: the content it shows.
READY = {"session-done": "div.detail .chart", "week": "ol.days > li.day",
         "stats": "[data-reel-card][data-focal] .chart"}

#: (screen, route, the primary action's accessible name, the URL Enter on it leads to, or PRESSED or
#: DESCRIBED; or, for a screen read rather than acted on, None and READING).
SCREENS = [
    # Today's primary action is each session's card, named by its content: the seeded run's (its title, then its
    # duration; the recent activity of the same name, below, is named by its title and day).
    pytest.param("today", "#/today", re.compile(r"^Easy aerobic run \d+ min"), rf"#/session/{seed.TODAY_RUN}$",
                 id="today"),
    pytest.param("session", f"#/session/{seed.TODAY_RUN}", "Mark completed", PRESSED, id="session"),
    pytest.param("session-done", f"#/session/{seed.DONE_RUN}", None, READING, id="session-done"),
    pytest.param("session-swim", f"#/session/{seed.PLANNED_SWIM}", "Send", DESCRIBED, id="session-swim"),
    pytest.param("week", "#/calendar", None, READING, id="week"),
    pytest.param("stats", "#/stats/load.weekly", None, READING, id="stats"),
]


#: Screens whose session is read as if it were today's: a swim planned after today offers no report to send (the
#: server refuses one, BH-49), so the swim's Send is held to the floor as today's swim.
_AS_TODAY = {"session-swim": seed.PLANNED_SWIM}


def _read_as_today(page, session_id: str) -> None:
    """Serve the session's page read with the session dated on the page's own day (the screen judges a session's
    state by its date against that day)."""
    def handle(route):
        response = route.fetch()
        body = response.json()
        for found in _sessions_named(body, session_id):
            found.update(date=body["today"], status="today")
        route.fulfill(response=response, json=body)
    page.route(re.compile(rf"/api/plan/sessions/{session_id}(\?|$)"), handle)


def _sessions_named(node, session_id: str):
    """Every object in a payload whose id is the session's."""
    if isinstance(node, dict):
        if node.get("id") == session_id and "status" in node:
            yield node
        for value in node.values():
            yield from _sessions_named(value, session_id)
    elif isinstance(node, list):
        for value in node:
            yield from _sessions_named(value, session_id)


_SMALL_TARGETS = """(primary) => {
  const targets = [...document.querySelectorAll('nav.bnav button, nav.bnav a')];
  if (primary) targets.push(primary);
  return targets.filter((el) => el.getClientRects().length > 0)
    .map((el) => ({ html: el.outerHTML.slice(0, 100), w: el.getBoundingClientRect().width,
                    h: el.getBoundingClientRect().height }))
    .filter((t) => t.w < 44 - 0.5 || t.h < 44 - 0.5);
}"""

#: The post-session record's answers: each one's box and the group it answers.
_REPORT_ANSWERS = """() => [...document.querySelectorAll('.report .sbtn')].map((b) => {
  const r = b.getBoundingClientRect();
  const group = b.closest('[role=group]').getAttribute('aria-label');
  return { w: r.width, h: r.height, top: Math.round(r.top), left: Math.round(r.left), group,
           pressed: b.getAttribute('aria-pressed') === 'true', weight: getComputedStyle(b).fontWeight };
})"""

#: How far the shown tab's box runs past its scrolling bar's padding box, which clips it.
_UNDERLINE_CLIPPED = """(nav) => {
  const tab = nav.querySelector('[aria-current]').getBoundingClientRect();
  const r = nav.getBoundingClientRect();
  return tab.bottom - (r.top + nav.clientTop + nav.clientHeight);
}"""

#: The reads a screen refreshes from once a write lands: the plan read, then the snapshot.
_READS_ROUTE = re.compile(r"/api/(today|snapshot)(\?|$)")

#: Scrolls the page until the control sits just above the bottom navigation, which is fixed over the foot of a
#: phone's screen: where an athlete who scrolled down to the control has it, and where a control that moves
#: down leaves their sight first.
_TO_THE_FOOT = """(el) => {
  const nav = document.querySelector('nav.bnav');
  const foot = nav && nav.getClientRects().length ? nav.getBoundingClientRect().top : innerHeight;
  window.scrollBy(0, el.getBoundingClientRect().bottom - foot + 1);
}"""

#: The control's box, and the bottom navigation's top edge (the viewport's foot where there is none).
_SIGHT = """(el) => {
  const nav = document.querySelector('nav.bnav');
  const r = el.getBoundingClientRect();
  return { top: r.top, bottom: r.bottom,
           foot: nav && nav.getClientRects().length ? nav.getBoundingClientRect().top : innerHeight };
}"""


def _foreign_hosts(requests: list[str], base: str) -> list[str]:
    """The hosts other than the app's own that the page made requests to."""
    origin = urlparse(base).netloc
    return sorted({urlparse(u).netloc for u in requests if u.startswith("http") and urlparse(u).netloc != origin})


def _completion_write(response) -> bool:
    return response.request.method == "PUT" and urlparse(response.url).path.endswith("/completion")


def _assert_in_sight(control, screen: str, when: str) -> None:
    """The control is inside the viewport and above the bottom navigation."""
    seen = control.evaluate(_SIGHT)
    assert seen["top"] >= 0 and seen["bottom"] <= seen["foot"] + 0.5, (
        f"{screen}: {when}, the focused toggle is out of sight at {seen['top']:.0f}-{seen['bottom']:.0f} px; "
        f"the bottom navigation starts at {seen['foot']:.0f} px")


def _enter_marks_it_completed(page, control, screen: str) -> None:
    """Enter on the completion toggle: the server accepts the write, the control reports itself pressed and
    keeps the focus, in sight, through the re-render the write brings, and a reload, which shows only what
    the server stored, still shows the session completed.

    The toggle flips before the server answers and flips back if the write is refused, so its pressed state
    proves nothing until the write's own response is in. (The gallery's session ids were once not hex, the
    API refused every completion with a 400, and this test passed whenever its poll caught the flip before
    the refusal undid it.) Both re-renders change the screen around the toggle: the flip puts the result above
    it, and the accepted write makes the screen refetch its snapshot, whose session now has an activity, so
    the athlete's record appears under it. A keyboard or screen-reader athlete keeps their place through both
    (UX-014, WCAG 2.4.3): the toggle keeps the focus and stays in sight. So the toggle starts just above the
    bottom navigation, where a move down takes it out of sight first, and the refetch is held while the
    toggle is read in its first place."""
    page.evaluate(_TO_THE_FOOT, control)
    held: list = []
    page.route(_READS_ROUTE, lambda route: held.append(route))
    try:
        with page.expect_response(_completion_write, timeout=TIMEOUT) as written:
            page.keyboard.press("Enter")
        write = written.value
        assert write.ok, f"{screen}: the server refused the completion: {write.status} {write.text()[:200]}"
        page.wait_for_function("(el) => el.getAttribute('aria-pressed') === 'true' && el === document.activeElement",
                               arg=control, timeout=TIMEOUT)
        _assert_in_sight(control, screen, "once pressed")
    finally:
        for route in held:  # before the unroute, which would let them go itself
            route.continue_()
        page.unroute(_READS_ROUTE)
    expect(page.get_by_role("heading", name="After the session", exact=True)).to_be_visible(timeout=TIMEOUT)
    moved = page.get_by_role("button", name="Completed", exact=True, pressed=True)
    expect(moved, f"{screen}: the toggle lost the focus when the record appeared").to_be_focused(
        timeout=TIMEOUT)
    _assert_in_sight(moved, screen, "with the record in")
    page.reload()
    expect(page.get_by_role("button", name="Completed", exact=True, pressed=True)).to_be_visible(timeout=TIMEOUT)


#: The button drawn at a point of the screen, if any: its name, whether it is pressed and its fill; and the
#: accent's fill, resolved the same way, to compare it with.
_UNDER = """([x, y]) => {
  const el = document.elementFromPoint(x, y)?.closest('button');
  const probe = document.createElement('span');
  probe.style.background = 'var(--accent)';
  document.body.append(probe);
  const accent = getComputedStyle(probe).backgroundColor;
  probe.remove();
  return { accent, button: el && { name: el.innerText.trim(), pressed: el.getAttribute('aria-pressed'),
                                   fill: getComputedStyle(el).backgroundColor } };
}"""


@pytest.mark.parametrize("anchoring", [pytest.param(True, id="anchoring"), pytest.param(False, id="no-anchoring")])
def test_marking_a_run_completed_lands_nothing_new_under_the_thumb(page_factory, dashboard_url, shared_seed, anchoring):
    """A tap on a run's "Mark completed" (UI review 2026-12-02: a reviewer saw a new orange button land under the
    thumb, the activity's data taking the primary place above the toggle). Tapped, the toggle stays where it was
    pressed, through the flip that puts the result above it and the refetch that brings its activity, in a
    browser that anchors its scroll and in one that does not (Safari; `overflow-anchor: none` stands in for it).
    What is under the thumb then is the toggle itself, pressed and calm, in the done tint, never the accent; the
    athlete's record comes under it."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL)
    page = page_factory(viewport={"width": 375, "height": 812}, has_touch=True)
    sign_in(page, dashboard_url, f"#/session/{seed.TODAY_RUN}")
    toggle = page.get_by_role("button", name="Mark completed", exact=True)
    expect(toggle).to_be_visible(timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")
    if not anchoring:
        page.add_style_tag(content="* { overflow-anchor: none !important; }")
    control = toggle.element_handle()
    control.evaluate("(el) => el.scrollIntoView({ block: 'center' })")
    pressed_at = control.bounding_box()
    thumb = [pressed_at["x"] + pressed_at["width"] / 2, pressed_at["y"] + pressed_at["height"] / 2]
    with page.expect_response(_completion_write, timeout=TIMEOUT) as written:
        page.touchscreen.tap(*thumb)
    assert written.value.ok, f"the server refused the completion: {written.value.status}"
    record = page.get_by_role("heading", name="After the session", exact=True)
    expect(record).to_be_visible(timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")

    moved = control.bounding_box()["y"] - pressed_at["y"]
    assert abs(moved) < 1, f"the toggle moved {moved:.0f} px from under the thumb once pressed"
    under = page.evaluate(_UNDER, thumb)
    assert under["button"], "no button under the thumb once the toggle was pressed"
    assert (under["button"]["name"], under["button"]["pressed"]) == ("Completed", "true"), under
    assert under["button"]["fill"] != under["accent"], f"an accent-filled button under the thumb: {under}"
    assert record.bounding_box()["y"] > pressed_at["y"] + pressed_at["height"], "the record is not under it"


def test_a_long_caption_keeps_the_session_s_figure_beside_the_photo(page_factory, dashboard_url, shared_seed):
    """The session card's key figure sits beside the photo's curve, its caption wrapping between its parts,
    even when the caption runs wider than the room there (the production read-back of 2026-12-02: a swim with
    no CSS known, "Distance · no current CSS test", dropped below the photo and left a blank
    band under the title). The gallery without thresholds gives its planned swim that caption."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, thresholds=False)
    page = page_factory(viewport={"width": 390, "height": 844}, has_touch=True)
    sign_in(page, dashboard_url, f"#/session/{seed.PLANNED_SWIM}")
    hero = page.locator("article.hero")
    figure = hero.locator(".fig").first
    expect(figure).to_contain_text("no current CSS test", timeout=TIMEOUT)
    photo = hero.locator(".photo")
    expect(photo).to_be_visible(timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")
    fig, pic = figure.bounding_box(), photo.bounding_box()
    assert fig["y"] < pic["y"] + pic["height"], (
        f"the figure starts {fig['y'] - pic['y'] - pic['height']:.0f} px below the photo, under a blank band")


def test_a_short_title_leaves_no_band_under_itself(page_factory, dashboard_url, shared_seed):
    """The session card's photo is as tall as the text beside it, down to a floor: at a fixed height a short
    title ("Sweet-spot intervals") left a 110 px band under itself before the figures (the design audit of
    2026-12-03). A long title still runs on under the curve, with the photo at its most."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL)
    page = page_factory(viewport={"width": 390, "height": 844}, has_touch=True)
    sign_in(page, dashboard_url, f"#/session/{seed.PLANNED_RIDE}")
    hero = page.locator("article.hero")
    expect(hero.locator(".fig").nth(1)).to_be_visible(timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")
    page.evaluate("document.fonts.ready")
    box = hero.evaluate("""el => {
      const r = (s) => el.querySelector(s).getBoundingClientRect();
      return { text: r('.details').bottom, photo: r('.photo').bottom, fig: r('.fig').top };
    }""")
    assert box["photo"] >= box["text"], f"the text runs below the photo: {box}"
    assert box["fig"] - box["text"] < 90, f"a band of {box['fig'] - box['text']:.0f} px under the title: {box}"


@pytest.mark.parametrize(("screen", "route", "primary", "leads_to"), SCREENS)
def test_a_redesigned_screen_meets_the_floor(page_factory, dashboard_url, shared_seed, screen, route, primary,
                                            leads_to):
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL)
    page = page_factory(viewport={"width": 375, "height": 812})
    requests: list[str] = []
    page.on("request", lambda req: requests.append(req.url))
    sign_in(page, dashboard_url)
    if screen in _AS_TODAY:
        _read_as_today(page, _AS_TODAY[screen])
    page.goto(f"{dashboard_url}/{route}")
    action = (page.get_by_role("button", name=primary, exact=isinstance(primary, str)) if primary else None)
    expect(action if primary else page.locator(READY[screen]).first).to_be_visible(timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")

    assert_floor(page, f"{screen} at 375 px")

    small = page.evaluate(_SMALL_TARGETS, action.element_handle() if action else None)
    assert not small, f"targets on {screen} under 44 x 44 px:\n" + "\n".join(
        f"{t['w']:.0f} x {t['h']:.0f}: {t['html']}" for t in small)

    if leads_to == READING:
        foreign = _foreign_hosts(requests, dashboard_url)
        assert not foreign, f"{screen} made requests to other hosts: {foreign}"
        return

    # From the top of the page, Tab reaches the primary action; its focus is visible.
    page.evaluate("() => { document.activeElement?.blur(); window.scrollTo(0, 0); }")
    page.locator("body").focus()
    for _ in range(MAX_TABS):
        page.keyboard.press("Tab")
        if action.evaluate("(el) => el === document.activeElement"):
            break
    else:
        pytest.fail(f"{MAX_TABS} presses of Tab never reached {screen}'s primary action, {primary!r}")
    assert page.evaluate(FOCUS_RING), f"{screen}'s primary action takes focus without a visible ring"
    # The element itself, not its name: a toggle's name changes when it is pressed ("Completed").
    control = action.element_handle()
    if leads_to == PRESSED:
        _enter_marks_it_completed(page, control, screen)
    else:
        page.keyboard.press("Enter")
    if leads_to == DESCRIBED:
        page.wait_for_function("""(el) => {
            const field = document.activeElement;
            return el.getAttribute('aria-disabled') !== 'true' && field?.matches('textarea, input')
              && (field.getAttribute('aria-describedby') || '').split(' ').some((id) => {
                   const r = document.getElementById(id);
                   return r && r.getClientRects().length > 0 && r.innerText.trim().length > 0; }); }""",
                               arg=control, timeout=TIMEOUT)
    elif leads_to != PRESSED:
        expect(page).to_have_url(re.compile(leads_to), timeout=TIMEOUT)

    foreign = _foreign_hosts(requests, dashboard_url)
    assert not foreign, f"{screen} made requests to other hosts: {foreign}"


def test_the_plan_tab_waits_for_a_plan(page_factory, dashboard_url, shared_seed):
    """No goal, phase, week, gate or rule: no Plan tab; its link still answers, and says so."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL)
    page = page_factory(viewport={"width": 390, "height": 844})
    sign_in(page, dashboard_url, "#/today")
    expect(page.locator("nav.bnav button").nth(4)).to_have_accessible_name("Profile", timeout=TIMEOUT)
    assert "Plan" not in page.locator("nav.bnav button").all_inner_texts()
    page.goto(f"{dashboard_url}/#/plan")
    expect(page.get_by_role("heading", name="No plan above the sessions yet")).to_be_visible(timeout=TIMEOUT)


def test_the_activity_page_meets_the_floor(page_factory, dashboard_url, shared_seed):
    """The page of an activity no session planned (`#/activity/<key>`) at 375 x 812, whose record asks its
    questions, since no watch answered them."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, unplanned=True)
    page = page_factory(viewport={"width": 375, "height": 812})
    requests: list[str] = []
    page.on("request", lambda req: requests.append(req.url))
    sign_in(page, dashboard_url, f"#/activity/{seed.UNPLANNED_RIDE_KEY}")
    expect(page.locator("div.detail .chart")).to_be_visible(timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")
    assert_floor(page, "the activity page at 375 px")
    small = page.evaluate(_SMALL_TARGETS, None)
    assert not small, "targets on the activity page under 44 x 44 px:\n" + "\n".join(
        f"{t['w']:.0f} x {t['h']:.0f}: {t['html']}" for t in small)
    answers = page.evaluate(_REPORT_ANSWERS)
    assert len(answers) == 15 and not any(a["pressed"] for a in answers), answers
    foreign = _foreign_hosts(requests, dashboard_url)
    assert not foreign, f"the activity page made requests to other hosts: {foreign}"


def test_a_session_s_answers_are_one_line_until_the_athlete_changes_them(page_factory, dashboard_url, shared_seed):
    """The run was rated on the watch: its record says so on one line and asks nothing again. "Change" brings the
    answers back on the check-in's scale (Scale), the watch's marked and focused."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL)
    page = page_factory(viewport={"width": 375, "height": 812})
    sign_in(page, dashboard_url, f"#/session/{seed.DONE_RUN}")
    record = page.locator(".report")
    expect(record.locator(".answered p")).to_have_text("Effort 3 of 10, feel 4 of 5, from your watch", timeout=TIMEOUT)
    assert page.evaluate(_REPORT_ANSWERS) == []
    record.get_by_role("button", name="Change", exact=True).click()
    # 44 px answers of one size, at most the scale's 64 px column, effort's ten on two rows of five in the same
    # columns as feel's five.
    answers = page.evaluate(_REPORT_ANSWERS)
    assert len(answers) == 15, answers
    assert all(a["w"] >= 44 - 0.5 and a["h"] >= 44 - 0.5 for a in answers), answers
    widths = [a["w"] for a in answers]
    assert max(widths) - min(widths) < 0.5 and max(widths) <= 64 + 0.5, answers
    effort, feel = answers[:10], answers[10:]
    assert len({a["top"] for a in effort}) == 2, answers
    assert [a["left"] for a in effort[:5]] == [a["left"] for a in effort[5:]] == [a["left"] for a in feel], answers
    # A chosen answer is bold as well as orange: the accent and the control edge are alike in greyscale.
    assert {a["weight"] for a in answers if a["pressed"]} == {"700"}, answers
    assert {a["weight"] for a in answers if not a["pressed"]} == {"600"}, answers
    for group, value in (("Effort", "3"), ("Feel", "4")):
        expect(page.get_by_role("group", name=re.compile(f"^{group}")).get_by_role("button", pressed=True)
               ).to_have_text(value)
    expect(page.get_by_role("group", name=re.compile("^Effort")).get_by_role("button", pressed=True)).to_be_focused()
    expect(record.locator(".name").first).to_have_text(re.compile(r"^Effort\s+1 to 10, from your watch$"))


#: The focused control's box against the bottom navigation's top edge; None for the navigation's own tabs, a
#: control that draws no box, or one taller than the room above the navigation (it cannot fit whole).
_FOCUSED_SIGHT = """() => {
  const el = document.activeElement;
  const nav = document.querySelector('nav.bnav');
  if (!el || el === document.body || !nav || !nav.getClientRects().length || nav.contains(el)) return null;
  if (!el.getClientRects().length) return null;
  const r = el.getBoundingClientRect();
  const foot = nav.getBoundingClientRect().top;
  if (r.height >= foot) return null;
  return { html: el.outerHTML.slice(0, 100), bottom: r.bottom, foot };
}"""


@pytest.mark.parametrize("route", [pytest.param("#/today", id="today"),
                                   pytest.param(f"#/session/{seed.TODAY_RUN}", id="session")])
def test_tabbing_keeps_every_focused_control_above_the_bottom_nav(page_factory, dashboard_url, shared_seed, route):
    """On a phone (375 x 812) the document scrolls and the bottom navigation is fixed over its foot, so a
    control the keyboard moves to must be scrolled clear of it, not focused underneath it (WCAG 2.4.11,
    focus not obscured): Tab from the top through the whole page, and every focused control's bottom edge is
    at or above the navigation's top."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL)
    page = page_factory(viewport={"width": 375, "height": 812})
    sign_in(page, dashboard_url, route)
    expect(page.locator("nav.bnav")).to_be_visible(timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")
    page.evaluate("() => { document.activeElement?.blur(); window.scrollTo(0, 0); }")
    page.locator("body").focus()
    hidden: list[str] = []
    for _ in range(MAX_TABS):
        page.keyboard.press("Tab")
        seen = page.evaluate(_FOCUSED_SIGHT)
        if seen and seen["bottom"] > seen["foot"] + 0.5:
            hidden.append(f"{seen['bottom']:.0f} > {seen['foot']:.0f}: {seen['html']}")
    assert not hidden, f"{route}: focused controls hidden under the bottom navigation:\n" + "\n".join(hidden)


#: The API routes the dashboard no longer serves (``tests/traen/app/test_spa_serving.py``
#: holds the server to it): a kept screen still calling one would fail quietly for the athlete.
_GONE_API = re.compile(r"/api/(inbox|coverage|decisions|messages|health-screens|logs|directives|routines|wiki"
                       r"|system-report|illness-episodes)(/|\?|$)")


@pytest.mark.parametrize("route", [pytest.param("#/profile", id="overview"),
                                   pytest.param("#/profile/zones", id="zones"),
                                   pytest.param("#/profile/settings", id="settings")])
def test_the_profile_meets_the_floor(page_factory, dashboard_url, shared_seed, route):
    """The Profile's pages at 375 x 812: its navigation offers exactly its four, no horizontal
    scroll, every visible control named, the navigation's targets 44 px, every request same-origin
    and none to a route the final-design cleanup removed. (The illness card's smoke flow held the
    Profile to the floor until the card left it, in that cleanup.)"""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL)
    page = page_factory(viewport={"width": 375, "height": 812})
    requests: list[str] = []
    page.on("request", lambda req: requests.append(req.url))
    sign_in(page, dashboard_url, route)
    nav = page.get_by_role("navigation", name="Profile sections")
    expect(nav).to_be_visible(timeout=TIMEOUT)
    expect(nav.get_by_role("button")).to_have_text(["Overview", "Memory", "Zones", "Settings"])
    assert nav.evaluate(_UNDERLINE_CLIPPED) <= 0.5, "the shown section's underline is cut by its bar"
    page.wait_for_load_state("networkidle")

    assert_floor(page, f"the Profile ({route}) at 375 px")
    small = page.evaluate(_SMALL_TARGETS, None)
    assert not small, f"targets on the Profile ({route}) under 44 x 44 px:\n" + "\n".join(
        f"{t['w']:.0f} x {t['h']:.0f}: {t['html']}" for t in small)
    foreign = _foreign_hosts(requests, dashboard_url)
    assert not foreign, f"the Profile ({route}) made requests to other hosts: {foreign}"
    gone = [url for url in requests if _GONE_API.search(urlparse(url).path)]
    assert not gone, f"the Profile ({route}) requested routes the dashboard no longer serves: {gone}"


def test_a_retired_route_lands_on_a_page_that_exists(page_factory, dashboard_url, shared_seed):
    """A bookmark to a page the final-design cleanup removed opens one that exists, its address
    rewritten: the Profile's coach log, wiki and admin page land on the Profile's overview, and the
    components page on Today."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL)
    page = page_factory(viewport={"width": 375, "height": 812})
    sign_in(page, dashboard_url)
    for sub in ("logs", "wiki", "admin"):
        # A bookmark opens a new document: from the app itself, a hash-only change is no load.
        page.goto("about:blank")
        page.goto(f"{dashboard_url}/#/profile/{sub}")
        overview = page.get_by_role("navigation", name="Profile sections").get_by_role("button", name="Overview")
        expect(overview).to_have_attribute("aria-current", "page", timeout=TIMEOUT)
        expect(page).to_have_url(re.compile(r"#/profile$"))
    page.goto("about:blank")
    page.goto(f"{dashboard_url}/#/design")
    expect(page).to_have_url(re.compile(r"#/today$"), timeout=TIMEOUT)
    expect(page.locator(f'button.tile[data-session="{seed.TODAY_RUN}"]')).to_be_visible(timeout=TIMEOUT)


# Every test above reads the plain gallery athlete; below, each other athlete's tests stand together, so
# `shared_seed` seeds each athlete once.


#: The Profile overview's cards, top to bottom, each with its box: two that overlap are a broken layout.
_CARD_OVERLAPS = """() => {
  const boxes = [...document.querySelectorAll(".page .card, .page .suggestcard")]
    .filter((el) => el.offsetParent !== null).map((el) => el.getBoundingClientRect());
  const hits = [];
  boxes.forEach((a, i) => boxes.slice(i + 1).forEach((b, k) => {
    if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1)
      hits.push([i, i + 1 + k]);
  }));
  return hits;
}"""


def test_the_profile_without_a_season_profile_is_the_athletes_own(page_factory, dashboard_url):
    """An athlete with nothing written yet sees their Profile, not "not set up": the Goals, My week and Shoes cards
    take one, the Injuries and illnesses card says whom to tell, and Body, with nothing to show, is not drawn; at
    390 x 844 within the floor (no horizontal scroll, no two cards overlapping, every control named and 44 px)."""
    from traen.db.tenancy import provision_user

    provision_user(SMOKE_EMAIL, name="Ada Okafor")
    page = page_factory(viewport={"width": 390, "height": 844})
    sign_in(page, dashboard_url, "#/profile")
    expect(page.get_by_role("button", name="Add a goal")).to_be_visible(timeout=TIMEOUT)
    expect(page.get_by_text("No goals yet. Add what you are training for, or tell your coach.")).to_be_visible()
    expect(page.get_by_text("not set up yet")).to_have_count(0)
    assert page.locator("main.content h2").all_inner_texts() == ["Goals", "My week", "Shoes", "Injuries and illnesses"]
    expect(page.get_by_text("None on record. Tell your coach when something hurts or you are ill.")).to_be_visible()
    page.wait_for_load_state("networkidle")

    assert_floor(page, "the bare Profile at 390 px")
    assert not page.evaluate(_CARD_OVERLAPS), "two of the bare Profile's cards overlap at 390 px"
    small = page.evaluate(_SMALL_TARGETS, None)
    assert not small, "targets on the bare Profile under 44 x 44 px:\n" + "\n".join(
        f"{t['w']:.0f} x {t['h']:.0f}: {t['html']}" for t in small)
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(ARTIFACTS / "profile-without-season-profile-390.png"), full_page=True)  # evidence


#: Every control on the screen, measured: the Plan's are its rows and its way to Today, Memory's its rows and
#: links, none of them a primary action, so each is held to 44 px.
_ALL_SMALL_TARGETS = """() => [...document.querySelectorAll(
    'main.content button, main.content a[href], nav.bnav button')]
  .filter((el) => el.getClientRects().length > 0)
  .map((el) => ({ html: el.outerHTML.slice(0, 100), w: el.getBoundingClientRect().width,
                  h: el.getBoundingClientRect().height }))
  .filter((t) => t.w < 44 - 0.5 || t.h < 44 - 0.5)"""


def test_the_plan_screen_meets_the_floor(page_factory, dashboard_url, shared_seed):
    """The Plan screen (P3-SPEC PR B) on a 375 px phone, the narrowest the floor holds: its tab between
    Calendar and Stats once there is a plan, no horizontal scroll, every control named and at least 44 px,
    its sections in order, a week that opens in the Calendar by keyboard, and only same-origin requests."""
    width = 375
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, plan_items=True)
    page = page_factory(viewport={"width": width, "height": 812})
    requests: list[str] = []
    page.on("request", lambda req: requests.append(req.url))
    sign_in(page, dashboard_url, "#/today")
    tabs = page.locator("nav.bnav button")
    expect(tabs.nth(3)).to_have_accessible_name("Plan", timeout=TIMEOUT)
    assert tabs.all_inner_texts() == ["Today", "Coach", "Calendar", "Plan", "Stats", "Profile"]
    tabs.nth(3).click()
    expect(page).to_have_url(re.compile(r"#/plan$"), timeout=TIMEOUT)
    expect(page.get_by_role("heading", name="Rules")).to_be_visible(timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")
    expect(page.get_by_text("1 check-in waits on you")).to_be_visible()

    headings = page.locator("main.content h2").all_inner_texts()
    assert headings == ["Due and open", "Season", "Weeks of Base 2", "Rules"], headings
    assert_floor(page, f"the Plan screen at {width} px")
    small = page.evaluate(_ALL_SMALL_TARGETS)
    assert not small, "targets on the Plan screen under 44 x 44 px:\n" + "\n".join(
        f"{t['w']:.0f} x {t['h']:.0f}: {t['html']}" for t in small)

    # A due hypothesis's line opens its entry in Memory, in view and focused, and Back is the Plan again (a
    # smooth scroll drew no frame on production's hidden pane and left the item 4,000 px below, 2026-12-03).
    page.locator("li.due a", has_text="Check:").first.click()
    expect(page).to_have_url(re.compile(r"#/profile/memory/i_galhyp"), timeout=TIMEOUT)
    page.wait_for_function("() => document.activeElement?.closest('li.entry')", timeout=TIMEOUT)
    landed = page.evaluate("""() => { const el = document.activeElement;
      return { item: el.closest('li.entry').id, open: el.getAttribute('aria-expanded'),
               top: el.getBoundingClientRect().top, h: innerHeight }; }""")
    assert landed["item"].startswith("entry-i_galhyp") and landed["open"] == "true", landed
    assert 0 <= landed["top"] < landed["h"], landed
    # Read within the Plan: its tab stays on, and Back leads here, not to Memory's overview under Profile (the phone
    # review of 2026-12-27).
    expect(page.locator('nav [aria-current="page"]:visible')).to_have_text("Plan")
    page.get_by_role("button", name="Back to Plan").click()
    expect(page.get_by_role("heading", name="Rules")).to_be_visible(timeout=TIMEOUT)

    # This week's row, by keyboard: focus shows, and Enter opens the Calendar on it.
    week = page.get_by_role("button", name=re.compile(r"^This week, .+: Hold\. Open it in the Calendar$"))
    page.evaluate("() => { document.activeElement?.blur(); window.scrollTo(0, 0); }")
    page.locator("body").focus()
    for _ in range(MAX_TABS):
        page.keyboard.press("Tab")
        if week.evaluate("(el) => el === document.activeElement"):
            break
    else:
        pytest.fail(f"{MAX_TABS} presses of Tab never reached this week's row")
    assert page.evaluate(FOCUS_RING), "a week row takes focus without a visible ring"
    page.keyboard.press("Enter")
    monday = seed.week_monday(SMOKE_EMAIL, 0)
    expect(page).to_have_url(re.compile(rf"#/calendar/{monday}$"), timeout=TIMEOUT)
    foreign = _foreign_hosts(requests, dashboard_url)
    assert not foreign, f"the Plan screen made requests to other hosts: {foreign}"


def _memory_meets_the_floor(page, where: str) -> None:
    assert_floor(page, f"Memory ({where}) at 375 px")
    small = page.evaluate(_ALL_SMALL_TARGETS)
    assert not small, f"targets in Memory ({where}) under 44 x 44 px:\n" + "\n".join(
        f"{t['w']:.0f} x {t['h']:.0f}: {t['html']}" for t in small)


def test_memory_meets_the_floor_and_keeps_its_place(page_factory, dashboard_url, shared_seed):
    """Memory on a 375 px phone, every group filled: no horizontal scroll, every control named and at least
    44 px, on the overview, on each group's page with every row open, and in a search; and Back from a group's
    page is the overview where it was left."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, plan_items=True, memory=True)
    page = page_factory(viewport={"width": 375, "height": 812})
    requests: list[str] = []
    page.on("request", lambda req: requests.append(req.url))
    sign_in(page, dashboard_url, "#/profile/memory")
    expect(page.locator("#group-goals")).to_be_visible(timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")
    groups = page.locator("main.content section h2").all_inner_texts()
    assert groups == ["Goals", "Rules", "Injuries and illnesses", "What you told your coach", "Notes", "Reviews",
                      "Tests and questions", "Phases and weeks", "Check-ins", "Coach chat", "Older items", "Changes"]
    _memory_meets_the_floor(page, "overview")

    search = page.get_by_role("searchbox")
    search.fill("thursday")
    expect(page.get_by_role("status").filter(has_text="match")).to_be_visible(timeout=TIMEOUT)
    expect(page.locator("mark").first).to_have_text("Thursday")
    _memory_meets_the_floor(page, "a search")
    search.fill("")
    expect(page.locator("#group-goals")).to_be_visible(timeout=TIMEOUT)

    for more in [a.get_attribute("href") for a in page.locator("a.more").all()]:
        link = page.locator(f'a.more[href="{more}"]')
        link.scroll_into_view_if_needed()
        left = page.evaluate("() => window.scrollY")
        link.click()
        expect(page.locator(".gtitle")).to_be_visible(timeout=TIMEOUT)
        assert page.evaluate("() => window.scrollY") == 0, f"{more} opens part-way down"
        # Every fold and row open, all but the changes' fifty: the first three of those.
        for fold in page.locator('button.fold[aria-expanded="false"]').all():
            fold.click()
        page.evaluate("""() => [...document.querySelectorAll('button.head[aria-expanded="false"]')]
          .filter((b, i) => i < 3 || !b.closest('.chg')).forEach((b) => b.click())""")
        _memory_meets_the_floor(page, more)
        page.get_by_role("button", name="Back to Memory").click()
        expect(page.locator("#group-goals")).to_be_visible(timeout=TIMEOUT)
        page.wait_for_function("(y) => Math.abs(window.scrollY - y) <= 1", arg=left, timeout=TIMEOUT)

    foreign = _foreign_hosts(requests, dashboard_url)
    assert not foreign, f"Memory made requests to other hosts: {foreign}"


@pytest.mark.parametrize("width", [pytest.param(375, id="phone"), pytest.param(1280, id="desktop")])
def test_a_goal_on_the_profile_opens_its_entry_and_back_returns(page_factory, dashboard_url, shared_seed, width):
    """The Profile's cards filled, on a phone and in a desktop's two columns: within the floor, no two cards
    overlapping, the goals, the week and the body before the shoes and the injuries. An opened goal's link opens its
    entry in Memory, open and focused, and Back is the Profile it was opened from, not Memory's overview."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, plan_items=True, memory=True)
    page = page_factory(viewport={"width": width, "height": 812})
    sign_in(page, dashboard_url, "#/profile")
    goals = page.get_by_role("region", name="Goals")
    race = goals.get_by_role("button", name=re.compile("^Half-distance triathlon"))
    expect(race).to_be_visible(timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")
    assert page.locator("main.content h2").all_inner_texts() == [
        "Goals", "My week", "Body", "Shoes", "Injuries and illnesses"]
    assert_floor(page, f"the filled Profile at {width} px")
    assert not page.evaluate(_CARD_OVERLAPS), f"two of the Profile's cards overlap at {width} px"
    small = page.evaluate(_ALL_SMALL_TARGETS)
    assert not small, f"targets on the Profile at {width} px under 44 x 44 px:\n" + "\n".join(
        f"{t['w']:.0f} x {t['h']:.0f}: {t['html']}" for t in small)

    race.click()
    goals.get_by_role("link", name="More about this goal in Memory").click()
    expect(page).to_have_url(re.compile(r"#/profile/memory/i_galgoal"), timeout=TIMEOUT)
    page.wait_for_function("() => document.activeElement?.closest('li.entry')", timeout=TIMEOUT)
    assert page.evaluate("() => document.activeElement.getAttribute('aria-expanded')") == "true"
    page.get_by_role("button", name="Back to Profile").click()
    expect(page).to_have_url(re.compile(r"#/profile$"), timeout=TIMEOUT)
    expect(goals).to_be_visible(timeout=TIMEOUT)


#: Each day of the shown week, and the bottom navigation's top edge, in viewport pixels.
_DAYS = """() => ({
  days: [...document.querySelectorAll('ol.days > li.day')].map((el) => {
    const r = el.getBoundingClientRect();
    return { day: el.dataset.day, top: r.top, bottom: r.bottom };
  }),
  navTop: document.querySelector('nav.bnav').getBoundingClientRect().top,
  scrolled: Math.max(window.scrollY, document.querySelector('main.content')?.scrollTop ?? 0),
})"""

#: What the nine-session week keeps under its last day, at least: half the room the design leaves
#: (24 px on the box this was built on), so a font that renders a little taller still fits and a
#: change that spends the room fails here first.
SPARE_PX = 12

#: The weeks Week's nine sessions are measured on: the seed's two fixed weeks, whose progress does not
#: depend on the day the suite runs, and this week as it stands.
WEEKS = [pytest.param("fresh", id="fresh"), pytest.param("progressed", id="progressed"),
         pytest.param("this", id="this-week")]


def _week_route(which: str) -> str:
    """A fixed week's route, or this week's (``"this"``)."""
    return "#/calendar" if which == "this" else f"#/calendar/{seed.fixed_monday(SMOKE_EMAIL, which)}"


_WEEK_TARGETS = """() => [...document.querySelectorAll('ol.days button, .step')]
  .filter((el) => el.getClientRects().length > 0)
  .map((el) => ({ html: el.outerHTML.slice(0, 100), w: el.getBoundingClientRect().width,
                  h: el.getBoundingClientRect().height }))
  .filter((t) => t.w < 44 - 0.5 || t.h < 44 - 0.5)"""


#: A picture anywhere in the week: photos stand only on the session card and Today's cards (DESIGN.md);
#: the week's slim one went in redesign round 22.
_WEEK_PICTURES = """() => [...document.querySelectorAll('main img, main picture, main .frame')]
  .filter((el) => el.getClientRects().length > 0).map((el) => el.outerHTML.slice(0, 80))"""

#: Each row's line under its title, measured (redesign round 22): where its first figure starts, where
#: the word at its end (a state, "Unplanned", "Standing") ends, and the time or distance it dropped. The
#: design critic of 2026-12-03 found the time at three places down one week, pushed along by "Done" and
#: "Done · Unplanned", and three rows' distance gone.
_ROW_LINES = """() => [...document.querySelectorAll('ol.days .figs')].filter((el) => el.getClientRects().length > 0)
  .map((figs) => {
    const box = figs.getBoundingClientRect();
    const items = [...figs.children];
    const end = figs.parentElement.querySelector(':scope > .st, :scope > .kind');
    return {
      row: figs.closest('.main').querySelector('.ttl').textContent.trim().slice(0, 40),
      left: items.length ? items[0].getBoundingClientRect().left : null,
      end: end ? end.getBoundingClientRect().right : null,
      dropped: items.filter((el) => el.matches('.amt, .dist') && el.getBoundingClientRect().top >= box.bottom - 1)
        .map((el) => el.textContent.trim()),
    };
  })"""


def _row_lines_line_up(page) -> None:
    """Every row's first figure starts at one place and every end word ends at one place, and no row
    drops its time or distance (redesign round 22)."""
    rows = page.evaluate(_ROW_LINES)
    assert rows, "the week shows no row with figures"
    lefts = [r["left"] for r in rows if r["left"] is not None]
    assert max(lefts) - min(lefts) <= 0.5, "the rows' first figures start at different places:\n" + "\n".join(
        f"{r['left']:.1f}: {r['row']}" for r in rows if r["left"] is not None)
    ends = [r["end"] for r in rows if r["end"] is not None]
    assert not ends or max(ends) - min(ends) <= 0.5, "the rows' end words end at different places:\n" + "\n".join(
        f"{r['end']:.1f}: {r['row']}" for r in rows if r["end"] is not None)
    dropped = [r for r in rows if r["dropped"]]
    assert not dropped, "rows dropped their time or distance: " + "; ".join(
        f"{r['row']}: {r['dropped']}" for r in dropped)


def test_the_commitment_week_s_days_are_whole_on_a_phone(page_factory, dashboard_url, shared_seed):
    """UX-009: the seven days all sit above the bottom navigation at 375 x 812 on first view in the states
    seed's commitment week (two sessions and a standing commitment's row), and its rows line up. The board's
    week, fresh and progressed, is held by the nine-session test below, which holds the same rows and more.
    (This test also held the week's action above the navigation until "Ask coach about this week" went with
    the in-app coach.)"""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, week_states=True)
    page = page_factory(viewport={"width": 375, "height": 812})
    sign_in(page, dashboard_url, f"#/calendar/{seed.week_monday(SMOKE_EMAIL, seed.COMMITMENT_WEEKS)}")
    expect(page.locator("ol.days > li.day")).to_have_count(7, timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")
    measured = page.evaluate(_DAYS)
    hidden = [d for d in measured["days"] if d["bottom"] > measured["navTop"] + 0.5]
    assert not hidden, (f"days end under the bottom navigation (top {measured['navTop']:.0f}px): "
                        + ", ".join(f"{d['day']} {d['bottom']:.0f}" for d in hidden))
    _row_lines_line_up(page)


@pytest.mark.parametrize("week", WEEKS)
def test_a_nine_session_week_fits_a_phone(page_factory, dashboard_url, shared_seed, week):
    """UX-009: a week of nine sessions shows all seven days at 375 x 812, without scrolling and with
    `SPARE_PX` to spare above the navigation: fresh, progressed, and this week as it stands."""
    shared_seed(seed.seed_gallery_athlete, SMOKE_EMAIL, nine_sessions=True, fixed_weeks=True)
    page = page_factory(viewport={"width": 375, "height": 812})
    sign_in(page, dashboard_url, _week_route(week))
    expect(page.locator("ol.days [data-session]")).to_have_count(seed.NINE, timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")

    measured = page.evaluate(_DAYS)
    assert measured["scrolled"] == 0, f"the week opened scrolled by {measured['scrolled']}px"
    days = measured["days"]
    assert len(days) == 7, f"the week shows {len(days)} days"
    hidden = [d for d in days if d["top"] < 0 or d["bottom"] > measured["navTop"] + 0.5]
    assert not hidden, (f"days not wholly visible above the bottom navigation (top {measured['navTop']:.0f}px): "
                        + ", ".join(f"{d['day']} {d['top']:.0f}-{d['bottom']:.0f}" for d in hidden))
    spare = measured["navTop"] - days[-1]["bottom"]
    assert spare >= SPARE_PX, (f"the week's last day ends {spare:.0f}px above the navigation; it needs "
                               f"{SPARE_PX}px to spare, so a font that renders a little taller still fits")

    small = page.evaluate(_WEEK_TARGETS)
    assert not small, "week rows or steps under 44 x 44 px:\n" + "\n".join(
        f"{t['w']:.0f} x {t['h']:.0f}: {t['html']}" for t in small)

    pictures = page.evaluate(_WEEK_PICTURES)
    assert not pictures, f"the week shows a photo (DESIGN.md: only the session card and Today's cards): {pictures}"
    _row_lines_line_up(page)


