"""The shoe screens in a real browser (WP45 PR 2): Profile's Shoes card, a planned run's shoe on Today and the
session page, and a recorded run's on the activity page, against the built SPA and the real app.

Each write asserts the server's answer, not the optimistic screen (``reference_playwright_route_hold``), and each
screen is read again after a reload. The seed is the gallery athlete with its shoes (``gallery_seed``,
``shoes=True``): the job's pick on today's run in a shoe past the limit set, the athlete's pick on tomorrow's
tempo run, a test with none, and a self-report kept beside a watch run. Only the Shoes card's runs with no
shoe read the twelve weeks of self-reports behind it; the other tests seed without them (``history=False``).
Every screen is held at 390 px to the floor the rest of the dashboard meets: no horizontal scroll, every
visible control named.
"""

from __future__ import annotations

import re

from playwright.sync_api import expect
from sqlalchemy import select, update

from tests.traen.e2e import gallery_seed as seed
from tests.traen.e2e.conftest import SMOKE_EMAIL
from tests.traen.e2e.page_checks import FOCUS_RING, OVERFLOW, UNNAMED
from traen.db.coach_models import PlanSession
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.shoe_models import SessionShoe, Shoe
from traen.db.tenancy import provision_user
from traen.shoes.store import session_content_hash

TIMEOUT = 30_000
PHONE = {"width": 390, "height": 844}
WARNING = "Cushion pair has reached 800 km, the limit you set."


def _open(page_factory, base: str, route: str):
    page = page_factory(viewport=PHONE)
    page.goto(f"{base}/auth/callback")
    expect(page).to_have_url(re.compile(r"/(#.*)?$"), timeout=TIMEOUT)
    page.goto(f"{base}/{route}")
    return page


def _floor(page, where: str) -> None:
    page.wait_for_load_state("networkidle")
    overflow = page.evaluate(OVERFLOW)
    assert overflow <= 1, f"{where} scrolls horizontally at 390 px by {overflow}px"
    unnamed = page.evaluate(UNNAMED)
    assert not unnamed, f"controls on {where} with no accessible name:\n" + "\n".join(unnamed)


def _put(path_end: str):
    return lambda r: r.url.endswith(path_end) and r.request.method == "PUT"


def _choice(shoe) -> None:
    """Opens a run's choice behind its row's Change ("Pick a shoe" with none): the shoe's control and the
    kind's, closed until asked for (UI review 2026-12-02). By the keyboard, as the focus checks after it assume."""
    opener = shoe.locator("button[aria-expanded]")
    expect(opener).to_have_attribute("aria-expanded", "false", timeout=TIMEOUT)
    opener.press("Enter")
    expect(opener).to_have_attribute("aria-expanded", "true")


#: Where an element starts on the page, its scroll (the document's, or the shell's content's) taken out.
_PAGE_TOP = """(el) => el.getBoundingClientRect().top + window.scrollY
  + (document.querySelector('.content')?.scrollTop ?? 0)"""


def _job_pick(session_id: str, shoe: str) -> None:
    """A pick as the job (PR 3) leaves it: not the athlete's, with the row it read."""
    with use_athlete(provision_user(SMOKE_EMAIL)), open_session() as s:
        row = s.execute(select(PlanSession).where(PlanSession.id == session_id)).scalar_one()
        shoe_id = s.execute(select(Shoe.id).where(Shoe.name == shoe)).scalar_one()
        s.add(SessionShoe(session_id=session_id, shoe_id=shoe_id, chosen_by="job", rule_row="easy",
                          content_hash=session_content_hash(row)))


def test_a_planned_runs_shoe_is_confirmed_changed_and_a_refusal_taken_back(page_factory, dashboard_url):
    seed.seed_gallery_athlete(SMOKE_EMAIL, shoes=True, history=False)
    page = _open(page_factory, dashboard_url, "#/today")
    # Today's card names the shoe in a line (D161); the shoe is confirmed or changed on the session page.
    card = page.locator(f'button.tile[data-session="{seed.TODAY_RUN}"]')
    expect(card).to_contain_text("Cushion pair", timeout=TIMEOUT)
    _floor(page, "Today")

    # The session page: one tap confirms the job's pick, which then is the athlete's, with no rule line.
    page.goto(f"{dashboard_url}/#/session/{seed.TODAY_RUN}")
    shoe = page.locator("div.detail").get_by_role("group", name="Shoe")
    expect(shoe).to_contain_text("Not confirmed", timeout=TIMEOUT)
    page.wait_for_load_state("networkidle")
    # Confirming changes the state in place: Change stays where it was and nothing under the row moves, through
    # the tap and the pages read again after it (a reviewer saw the controls vanish and the rows jump about
    # 90 px, UI review 2026-12-02).
    change = shoe.get_by_role("button", name="Change")
    below = page.get_by_role("region", name="Purpose")
    before = [change.evaluate(_PAGE_TOP), below.evaluate(_PAGE_TOP)]
    with page.expect_response(_put(f"/api/sessions/{seed.TODAY_RUN}/shoe"), timeout=TIMEOUT) as answer:
        shoe.get_by_role("button", name="Confirm").click()
    assert answer.value.ok, answer.value.text()
    assert answer.value.json()["chosen_by"] == "athlete"
    expect(shoe.get_by_role("status")).to_have_text("Confirmed")
    page.wait_for_load_state("networkidle")
    expect(shoe).to_contain_text("Easy run → max-cushion shoe")  # the line the athlete confirmed stays
    after = [change.evaluate(_PAGE_TOP), below.evaluate(_PAGE_TOP)]
    assert all(abs(a - b) < 1 for a, b in zip(before, after, strict=True)), (
        f"confirming moved Change and the next card from {before} to {after}")
    page.reload()
    expect(shoe).to_contain_text("Cushion pair · Max-cushion shoe", timeout=TIMEOUT)
    expect(shoe).not_to_contain_text("Not confirmed")
    expect(shoe).to_contain_text("Confirmed")
    expect(shoe).not_to_contain_text("Easy run →")
    expect(shoe.locator(".warn")).to_have_text(WARNING)
    _floor(page, "the session page")

    # A change by keyboard: the control, behind Change, is focusable, shows its focus, and takes the arrow keys.
    _choice(shoe)
    control = shoe.get_by_role("combobox", name="Shoe for this run")
    control.focus()
    assert page.evaluate(FOCUS_RING), "the shoe control shows no focus"
    with page.expect_response(_put(f"/api/sessions/{seed.TODAY_RUN}/shoe"), timeout=TIMEOUT) as answer:
        control.select_option(label="Daily trainer (daily shoe)")
    assert answer.value.ok and answer.value.json()["shoe_id"] == seed.shoe_ids(SMOKE_EMAIL)["Daily trainer"]
    page.reload()
    expect(shoe).to_contain_text("Daily trainer · Daily shoe", timeout=TIMEOUT)

    # A refused write: the shoe is retired elsewhere after the page was read, so the server refuses it and the
    # screen takes the change back, saying why.
    with use_athlete(provision_user(SMOKE_EMAIL)), open_session() as s:
        cushion = s.execute(select(Shoe).where(Shoe.name == "Cushion pair")).scalar_one()
        cushion.retired_at = cushion.created_at
    _choice(shoe)
    with page.expect_response(_put(f"/api/sessions/{seed.TODAY_RUN}/shoe"), timeout=TIMEOUT) as answer:
        control.select_option(label="Cushion pair (max-cushion shoe)")
    assert answer.value.status == 409
    expect(shoe.locator(".err")).to_have_text("That shoe is retired: bring it back before you plan a run in it.")
    expect(shoe).to_contain_text("Daily trainer · Daily shoe")


def test_a_test_asks_for_its_shoe_and_an_athletes_pick_has_no_rule_line(page_factory, dashboard_url):
    seed.seed_gallery_athlete(SMOKE_EMAIL, shoes=True, history=False)
    page = _open(page_factory, dashboard_url, f"#/session/{seed.SHOE_TEST}")
    shoe = page.locator("div.detail").get_by_role("group", name="Shoe")
    expect(shoe.locator(".none")).to_have_text("Pick the shoe you test in.", timeout=TIMEOUT)
    page.goto(f"{dashboard_url}/#/session/{seed.SHOE_TEMPO}")
    expect(shoe).to_contain_text("Daily trainer · Daily shoe", timeout=TIMEOUT)
    expect(shoe).not_to_contain_text("Not confirmed")
    expect(shoe.locator(".sub")).to_have_count(0)
    page.goto(f"{dashboard_url}/#/session/{seed.PLANNED_RIDE}")
    expect(page.locator("div.detail h2").first).to_be_visible(timeout=TIMEOUT)
    expect(page.get_by_role("group", name="Shoe")).to_have_count(0)  # a ride takes no shoe


def test_the_activity_page_says_where_the_shoe_came_from_and_a_ride_has_none(page_factory, dashboard_url):
    seed.seed_gallery_athlete(SMOKE_EMAIL, shoes=True, history=False)
    _job_pick(seed.DONE_RUN, "Daily trainer")
    page = _open(page_factory, dashboard_url, f"#/activity/{seed.RUN_KEY}")
    shoe = page.get_by_role("group", name="Shoe")
    expect(shoe).to_contain_text("From the planned session, not confirmed", timeout=TIMEOUT)
    _floor(page, "the activity page")

    with page.expect_response(_put(f"/api/activities/{seed.RUN_KEY}/shoe"), timeout=TIMEOUT) as answer:
        shoe.get_by_role("button", name="Confirm").click()
    assert answer.value.ok, answer.value.text()
    page.reload()
    expect(shoe).to_contain_text("Your choice", timeout=TIMEOUT)

    # The max-cushion pair counts from today; this run is two days old, so it adds nothing to it. The choice is
    # behind the row's Change, as on the session page (round 18 of the redesign).
    expect(shoe.get_by_role("combobox")).to_be_hidden()
    _choice(shoe)
    with page.expect_response(_put(f"/api/activities/{seed.RUN_KEY}/shoe"), timeout=TIMEOUT) as answer:
        shoe.get_by_role("combobox").select_option(label="Cushion pair (max-cushion shoe)")
    assert answer.value.ok
    page.reload()
    expect(shoe).to_contain_text(
        "This run is dated before Cushion pair was added, so it adds nothing to its distance.", timeout=TIMEOUT)

    page.goto(f"{dashboard_url}/#/activity/{seed.RIDE_KEY}")
    expect(page.locator("h2.title")).to_be_visible(timeout=TIMEOUT)
    expect(page.get_by_role("group", name="Shoe")).to_have_count(0)


def test_the_offer_after_a_change_pins_the_kind_on_the_session_page(page_factory, dashboard_url):
    """WP46 PR 2: changing the job's pick on today's easy run offers "Use <shoe> for every Easy run"; one tap
    pins the row, which the card then shows as set by you. Ignored, nothing else changes."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, shoes=True, history=False)
    page = _open(page_factory, dashboard_url, f"#/session/{seed.TODAY_RUN}")
    shoe = page.locator("div.detail").get_by_role("group", name="Shoe")
    expect(shoe).to_contain_text("Not confirmed", timeout=TIMEOUT)
    _choice(shoe)
    control = shoe.get_by_role("combobox", name="Shoe for this run")
    with page.expect_response(_put(f"/api/sessions/{seed.TODAY_RUN}/shoe"), timeout=TIMEOUT) as answer:
        control.select_option(label="Daily trainer (daily shoe)")
    assert answer.value.ok and answer.value.json()["offer"]["kind"] == "easy"
    offer = shoe.get_by_role("button", name="Use Daily trainer for every Easy run")
    expect(offer).to_be_visible(timeout=TIMEOUT)
    _floor(page, "the session page with the offer")

    # Opened again: back to the table's own shoe offers nothing; the change again offers it once more.
    page.reload()
    expect(shoe).to_contain_text("Daily trainer · Daily shoe", timeout=TIMEOUT)
    _choice(shoe)
    with page.expect_response(_put(f"/api/sessions/{seed.TODAY_RUN}/shoe"), timeout=TIMEOUT):
        control.select_option(label="Cushion pair (max-cushion shoe)")
    expect(shoe.get_by_role("button", name=re.compile("^Use "))).to_have_count(0)  # the table's own shoe
    with page.expect_response(_put(f"/api/sessions/{seed.TODAY_RUN}/shoe"), timeout=TIMEOUT):
        control.select_option(label="Daily trainer (daily shoe)")
    offer = shoe.get_by_role("button", name="Use Daily trainer for every Easy run")
    offer.focus()
    assert page.evaluate(FOCUS_RING), "the offer shows no focus"
    with page.expect_response(_put("/api/shoes/kinds/easy"), timeout=TIMEOUT) as taken:
        page.keyboard.press("Enter")
    assert taken.value.ok
    easy = next(row for row in taken.value.json()["table"] if row["kind"] == "easy")
    assert (easy["shoe"]["name"], easy["set_by_you"]) == ("Daily trainer", True)
    expect(shoe).to_contain_text("Easy run → Daily trainer", timeout=TIMEOUT)
    _floor(page, "the session page after the offer was taken")

    page.goto(f"{dashboard_url}/#/profile")
    row = page.locator(".kinds .kind", has_text="Easy run").first
    expect(row).to_contain_text("Daily trainer", timeout=TIMEOUT)
    expect(row).to_contain_text("Set by you")


def test_the_kind_is_read_changed_and_given_back_to_traens_reading(page_factory, dashboard_url):
    """WP46 PR 3, part 2: "Read as: <label>" (or "Kind: <label>" where the model did not read it) with the
    shoe's control on the session page, behind the shoe row's Change (UI review 2026-12-02); "Change kind"
    lists the kinds (never Test) and "traen's reading"; a changed kind is the athlete's ("Set by you") and
    re-picks the job's shoe at once; traen's reading takes it off. A test shows its kind and has the control
    too."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, shoes=True, history=False)
    page = _open(page_factory, dashboard_url, f"#/session/{seed.TODAY_RUN}")
    shoe = page.locator("div.detail").get_by_role("group", name="Shoe")
    kind = page.locator("div.detail").get_by_role("group", name="Change kind")
    _choice(shoe)
    expect(kind).to_contain_text("Read as: Easy run", timeout=TIMEOUT)
    expect(kind).not_to_contain_text("Set by you")
    _floor(page, "the session page with the kind")
    control = kind.get_by_role("combobox")
    expect(control).to_be_visible(timeout=TIMEOUT)
    labels = [o.strip() for o in control.locator("option").all_text_contents()]
    assert labels[0] == "traen's reading" and "Test" not in labels and "General run" in labels
    control.focus()
    assert page.evaluate(FOCUS_RING), "the kind control shows no focus"
    with page.expect_response(_put(f"/api/sessions/{seed.TODAY_RUN}/kind"), timeout=TIMEOUT) as answer:
        control.select_option(label="Long run")
    assert answer.value.ok, answer.value.text()
    assert (answer.value.json()["kind"], answer.value.json()["kind_source"]) == ("long", "athlete")
    page.reload()
    _choice(shoe)
    expect(kind).to_contain_text("Kind: Long run", timeout=TIMEOUT)
    expect(kind).to_contain_text("Set by you")
    expect(shoe).to_contain_text("Daily trainer · Daily shoe")  # re-picked from the table at once
    expect(shoe).to_contain_text("Not confirmed")
    _floor(page, "the session page with the athlete's kind")

    with page.expect_response(_put(f"/api/sessions/{seed.TODAY_RUN}/kind"), timeout=TIMEOUT) as answer:
        control.select_option(label="traen's reading")
    assert answer.value.ok and answer.value.json()["kind"] == "easy"
    page.reload()
    _choice(shoe)
    expect(kind).to_contain_text("Read as: Easy run", timeout=TIMEOUT)
    expect(kind).not_to_contain_text("Set by you")
    expect(shoe).to_contain_text("Cushion pair · Max-cushion shoe")

    # A kind from the plan's workout type: the line keeps its sentence, and the kind shows with no mark.
    with use_athlete(provision_user(SMOKE_EMAIL)), open_session() as s:
        s.execute(update(SessionShoe).where(SessionShoe.session_id == seed.TODAY_RUN).values(kind_source="plan"))
    page.reload()
    _choice(shoe)
    expect(kind).to_contain_text("Kind: Easy run", timeout=TIMEOUT)
    expect(kind).not_to_contain_text("Set by you")
    expect(shoe.locator(".sub")).to_have_text(
        "Easy run → max-cushion shoe. Kind from the plan's workout type; the session's text was not read.")

    page.goto(f"{dashboard_url}/#/session/{seed.SHOE_TEST}")
    expect(shoe.locator(".none")).to_have_text("Pick the shoe you test in.", timeout=TIMEOUT)
    _choice(shoe)
    expect(kind).to_contain_text("Kind: Test", timeout=TIMEOUT)
    expect(kind.get_by_role("combobox")).to_be_visible()
    _floor(page, "a test with its kind")


def test_the_shoes_card_table_pins_a_row_and_goes_back_to_the_order(page_factory, dashboard_url):
    """The seed: a pinned row (fast intervals in the daily trainer), a stand-in (tempo: no tempo shoe) and a row
    whose pin ended when its shoe was retired (race: the old racer)."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, shoes=True, history=False)
    page = _open(page_factory, dashboard_url, "#/profile")
    card = page.get_by_role("region", name="Shoes")
    table = card.get_by_role("list", name="Which shoe for which run")
    expect(table.locator(".kind")).to_have_count(11, timeout=TIMEOUT)  # ten kinds with an order, and test
    expect(card).to_contain_text("traen's order is a convention; your choice always wins.")
    expect(table.locator(".kind", has_text="Fast intervals off the track")).to_contain_text("Set by you")
    expect(table.locator(".kind", has_text="Tempo, threshold or fartlek")).to_contain_text(
        "Stand-in: you have no active tempo shoe")
    expect(table.locator(".kind", has_text="Race or race-pace run")).to_contain_text("Changed: Old racer retired")
    _floor(page, "Profile with the table")
    # A long kind beside a long shoe (read back on production, 12-03: each broke in two, side by side): the shoe
    # never breaks and stays on the kind's first line, at the right; the kind wraps under itself (round 25: the
    # shoe dropping to a line of its own read as a broken row). CI's fonts broke both on round 25's first build.
    race = table.locator(".kind", has_text="Race or race-pace run")
    race.locator(".kshoe").evaluate("el => { el.textContent = 'ASICS magic speed 4'; }")
    lines = race.evaluate("""row => {
      const line = (el) => Math.round(el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight));
      const [label, shoe] = [row.querySelector('.klabel'), row.querySelector('.kshoe')];
      const edge = row.querySelector('.kline').getBoundingClientRect().right;
      return { shoe: line(shoe), right: Math.round(edge - shoe.getBoundingClientRect().right),
               first: Math.round(shoe.getBoundingClientRect().top - label.getBoundingClientRect().top),
               whole: shoe.scrollWidth <= shoe.clientWidth };
    }""")
    assert lines == {"shoe": 1, "right": 0, "first": 0, "whole": True}, lines

    long_row = table.locator(".kind", has_text="Long run").filter(has_not_text="quality").first
    # A kind's row opens to its control (round 16 of the redesign): by keyboard, the focus lands on it.
    expect(table.locator("select")).to_have_count(0)
    long_row.locator("button.khead").focus()
    page.keyboard.press("Enter")
    control = long_row.get_by_role("combobox", name="Shoe for Long run")
    expect(control).to_be_focused()
    assert page.evaluate(FOCUS_RING), "the table's control shows no focus"
    with _write(page, "PUT", "/api/shoes/kinds/long") as answer:
        control.select_option(label="Cushion pair (max-cushion shoe)")
    assert answer.value.ok, answer.value.text()
    page.reload()
    expect(long_row).to_contain_text("Cushion pair", timeout=TIMEOUT)
    expect(long_row).to_contain_text("Set by you")
    long_row.locator("button.khead").click()
    with _write(page, "PUT", "/api/shoes/kinds/long") as answer:
        long_row.get_by_role("combobox").select_option(label="traen's order")
    assert answer.value.ok
    page.reload()
    expect(long_row).to_contain_text("Daily trainer", timeout=TIMEOUT)
    expect(long_row).not_to_contain_text("Set by you")

    # Retiring the daily trainer: the rows it held refill and are marked until the card is read again.
    shoe = card.locator(".shoe", has_text="Daily trainer").first
    shoe.get_by_role("button", name="Edit Daily trainer").click()  # retiring waits in the edit
    with _write(page, "PATCH", "") as answer:
        shoe.get_by_role("button", name="Retire Daily trainer").click()
    assert answer.value.ok
    expect(long_row).to_contain_text("Cushion pair", timeout=TIMEOUT)
    expect(long_row).to_contain_text("Changed: Daily trainer retired")
    fast = table.locator(".kind", has_text="Fast intervals off the track")
    expect(fast).not_to_contain_text("Set by you")
    page.reload()
    expect(fast).to_contain_text("Changed: Daily trainer retired", timeout=TIMEOUT)  # its pin ended so
    expect(long_row).not_to_contain_text("Changed")


def test_a_pin_set_on_the_card_shows_on_today_at_once(page_factory, dashboard_url):
    """The re-pick runs in the pin's own request: today's unconfirmed easy run shows the pinned shoe on Today,
    with no sweep in between (the test app runs no sweeper)."""
    seed.seed_gallery_athlete(SMOKE_EMAIL, shoes=True, history=False)
    page = _open(page_factory, dashboard_url, "#/profile")
    table = page.get_by_role("region", name="Shoes").get_by_role("list", name="Which shoe for which run")
    easy = table.locator(".kind", has_text="Easy run").first
    expect(easy).to_contain_text("Cushion pair", timeout=TIMEOUT)
    easy.locator("button.khead").click()
    with _write(page, "PUT", "/api/shoes/kinds/easy") as answer:
        easy.get_by_role("combobox").select_option(label="Daily trainer (daily shoe)")
    assert answer.value.ok, answer.value.text()
    page.goto(f"{dashboard_url}/#/session/{seed.TODAY_RUN}")
    shoe = page.locator("div.detail").get_by_role("group", name="Shoe")
    expect(shoe).to_contain_text("Daily trainer · Daily shoe", timeout=TIMEOUT)
    expect(shoe).to_contain_text("Easy run: set by you")
    expect(shoe).to_contain_text("Not confirmed")


def _write(page, method: str, path: str):
    return page.expect_response(lambda r: r.request.method == method and r.url.endswith(path), timeout=TIMEOUT)


def test_the_shoes_card_adds_retires_and_shoes_the_runs_with_none(page_factory, dashboard_url):
    seed.seed_gallery_athlete(SMOKE_EMAIL, shoes=True)
    page = _open(page_factory, dashboard_url, "#/profile")
    card = page.get_by_role("region", name="Shoes")
    names = card.get_by_role("list", name="Your shoes").locator(".name")
    expect(names).to_have_count(2, timeout=TIMEOUT)  # the seed adds them in one transaction: in id order
    assert sorted(names.all_inner_texts()) == ["Cushion pair", "Daily trainer"]
    cushion = card.locator(".shoe", has_text="Cushion pair").first
    expect(cushion.locator(".fig")).to_have_text("812")
    expect(cushion.locator(".warn")).to_have_text(WARNING)
    expect(card.get_by_role("button", name="Retired shoes (1)")).to_have_attribute("aria-expanded", "false")
    expect(card.get_by_role("list", name="Retired shoes")).to_be_hidden()
    expect(card).to_contain_text("1 run may be counted twice")
    expect(card.get_by_role("button", name=re.compile("delete|remove", re.I))).to_have_count(0)
    _floor(page, "Profile")

    # Add a shoe: warn-at starts empty, says traen suggests no number, and is sent as null.
    card.get_by_role("button", name="Add a shoe").click()
    form = card.get_by_role("form", name="Add a shoe")
    warn = form.get_by_label("Warn at")
    expect(warn).to_have_value("")
    expect(form).to_contain_text("traen suggests no number")
    form.get_by_role("textbox", name="Name").fill("Trail pair")
    form.get_by_role("combobox").select_option(label="Trail shoe")
    expect(form).to_contain_text("Off-road terrain.")
    _floor(page, "Profile with the add form open")
    with _write(page, "POST", "/api/shoes") as answer:
        form.get_by_role("button", name="Add shoe").click()
    assert answer.value.status == 201, answer.value.text()
    assert answer.value.json()["warn_at_km"] is None
    page.reload()
    trail = card.locator(".shoe", has_text="Trail pair").first
    expect(trail).to_contain_text("Trail shoe", timeout=TIMEOUT)

    # Retire it, from its edit: it moves to the folded list, and comes back.
    trail.get_by_role("button", name="Edit Trail pair").click()
    with _write(page, "PATCH", "") as answer:
        trail.get_by_role("button", name="Retire Trail pair").click()
    assert answer.value.ok and answer.value.json()["retired"] is True
    page.reload()
    fold = card.get_by_role("button", name="Retired shoes (2)")
    expect(fold).to_be_visible(timeout=TIMEOUT)
    fold.click()
    with _write(page, "PATCH", "") as answer:
        card.get_by_role("button", name="Bring Trail pair back").click()
    assert answer.value.ok and answer.value.json()["retired"] is False

    # The runs with no shoe, read when asked: put a shoe on the first, and it leaves the list.
    page.reload()
    line = card.locator(".nofoot .line").first
    expect(line).to_contain_text("km in runs with no shoe", timeout=TIMEOUT)
    before = int(re.search(r"\((\d+) runs?\)", line.inner_text()).group(1))
    with page.expect_response(lambda r: r.url.endswith("/api/shoes/unassigned"), timeout=TIMEOUT):
        card.get_by_role("button", name="Show the runs and put a shoe on each").click()
    runs = card.get_by_role("list", name="Runs with no shoe").locator(".run")
    expect(runs).to_have_count(before, timeout=TIMEOUT)
    _floor(page, "Profile with the runs with no shoe")
    with _write(page, "PUT", "/shoe") as answer:
        runs.first.get_by_role("combobox").select_option(label="Daily trainer (daily shoe)")
    assert answer.value.ok, answer.value.text()
    page.reload()
    expect(card.locator(".nofoot .line").first).to_contain_text(
        f"({before - 1} run{'' if before - 1 == 1 else 's'})", timeout=TIMEOUT)
