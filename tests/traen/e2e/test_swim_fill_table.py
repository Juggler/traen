"""A vague swim's filled set table, in a real browser (WP13).

``web/src/lib/components/SwimReportTable.test.js`` proves the markup and
``tests/traen/analytics/test_swim_fill.py`` the numbers. This proves the screen the
athlete reads: on the swim's Session screen the sentence naming the totals is
shown, every number the fill supplied is drawn dotted and announced as an
estimate, the athlete's own numbers are drawn plain, and the table fits a phone.

The report is seeded already filled and written, as the job writes it: no model
runs here. Synthetic text and numbers only.
"""

from __future__ import annotations

import re

from playwright.sync_api import expect

from tests.traen.e2e.conftest import SMOKE_EMAIL
from tests.traen.e2e.page_checks import TIMEOUT, sign_in
from tests.traen.plan_seed import seed_week
from traen.analytics.swim_fill import fill_report
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.plan.dates import iso_week_of
from traen.schemas.swim_report import SwimReport, SwimSet
from traen.sync.manual import materialize_completion
from traen.timezone import athlete_today

#: See ``test_dashboard_smoke.py``: the first paint waits on a real snapshot computed from Postgres.
SWIM_ID = "s_5c0ffee004"
TEXT = "lots of 25s flat out, roughly 18 sec each, easy swimming for the rest, a few breaks. 1800 m, 60 min total"


def _swim_week(day) -> str:
    """One planned swim on ``day``, shaped like the route tests' swim."""
    weekday = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[day.weekday()]
    return (
        f'iso_week: "{iso_week_of(day)}"\n'
        "sessions:\n"
        f"  - id: {SWIM_ID}\n"
        f"    day: {weekday}\n"
        "    sport: swim\n"
        '    title: "Sprint swim"\n'
        "    purpose: short max efforts\n"
        "    prescription:\n"
        "      description: short sprints and easy swimming\n"
        "      general_info:\n"
        '        title: "Sprint swim"\n'
        "        purpose: short max efforts\n"
        "        workout_type: aerobic_endurance\n"
        "        estimated_duration_minutes: 60.0\n"
        "        estimated_distance_meters: 1800.0\n"
        '        pool_length: "25m"\n'
        "        difficulty: 4\n"
        "      session_structure:\n"
        "        - type: segment\n"
        "          name: Warm-up\n"
        "          intent: warmup\n"
        "          activity: easy_swim\n"
        "          prescription: {mode: distance, distance_meters: 400.0}\n"
        "        - type: repeat\n"
        "          name: Sprints\n"
        "          intent: work\n"
        '          repeat: {count: 16, label: "16 x 25"}\n'
        "          children:\n"
        "            - type: segment\n"
        "              name: 25 sprint\n"
        "              activity: swim\n"
        "              intent: work\n"
        "              prescription: {mode: distance, distance_meters: 25.0}\n"
        "            - type: segment\n"
        "              name: Rest\n"
        "              activity: rest\n"
        "              intent: recovery\n"
        "              recovery: {style: wall_rest, guidance: 30 s}\n"
        "              prescription: {mode: time, time_seconds: 30.0}\n"
    )


def _filled() -> SwimReport:
    parse = SwimReport(
        text=TEXT, total_minutes=60, total_distance_m=1800, breaks=True, pool_length_m=25,
        css_seconds_per_100m=120.0,
        sets=[
            SwimSet(order=1, label="lots of 25s flat out, roughly 18 sec each", intent="work", reps=1,
                    count_word="many", rep_distance_m=25, rep_seconds=18, intensity=["sprint"],
                    intensity_scope="set", stated=["rep_distance_m", "rep_seconds", "intensity"]),
            SwimSet(order=2, label="easy swimming for the rest", intent="recovery", intensity=["easy"],
                    intensity_scope="set", stated=["intensity"]),
        ],
    )
    return fill_report(parse).model_copy(update={"confirmed": True})


def _seed() -> None:
    athlete = provision_user(SMOKE_EMAIL)
    with use_athlete(athlete):
        today = athlete_today()
        seed_week(_swim_week(today), author="smoke", reason="browser test seed")
        with open_session() as s:
            materialize_completion(s, SWIM_ID, swim_report=_filled())


def _border(locator) -> str:
    return locator.evaluate("e => getComputedStyle(e).borderBottomStyle")


def test_a_filled_swim_marks_every_estimate_on_the_session_screen(page_factory, dashboard_url):
    _seed()
    page = page_factory(viewport={"width": 390, "height": 844})  # the phone the pool is read on
    sign_in(page, dashboard_url, f"#/session/{SWIM_ID}")
    card = page.locator("div.detail section.card", has_text="How it went")
    expect(card).to_be_visible(timeout=TIMEOUT)

    filled_to = card.locator("p.filled")
    expect(filled_to).to_have_text(re.compile(r"^Filled in to match 1[,.]?800 m in 60 min$"))

    rows = card.locator(".row")
    expect(rows).to_have_count(2)
    sprints, easy = rows.nth(0), rows.nth(1)

    # Every number the fill supplied: dotted, and said as an estimate.
    for row, text in ((sprints, "16"), (sprints, "36 s rest"), (sprints, "then 4:13 break"),
                      (easy, "1400 m"), (easy, "41:59")):
        number = row.locator(".inferred", has_text=text)
        expect(number).to_have_count(1)
        assert _border(number) == "dotted", text
        assert number.text_content() == f"{text}, estimated"

    # The athlete's own numbers are drawn plain.
    stated = sprints.locator(".times > span", has_text="0:18")
    expect(stated).to_have_count(1)
    assert _border(stated) != "dotted"
    assert "estimated" not in stated.text_content()

    # What was swum comes first; writing it again waits under it, a tap away.
    again = page.locator('section[aria-label="Change what you swam"]')
    assert again.bounding_box()["y"] >= card.bounding_box()["y"] + card.bounding_box()["height"]
    box = again.locator("textarea[name=swim-report]")
    expect(box).to_be_hidden()
    again.get_by_role("button", name="Change what you swam").click()
    expect(box).to_be_visible()

    # The table fits the phone: no number pushed off screen, no page that scrolls sideways.
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
