"""The Strength screen in a real browser (WORKLOG D317): from its Stats card to an exercise, a max typed in moves the
estimate there and then, and taking it back undoes it; the set log's one question, the reps left after the last set at
the heaviest weight; and the log one set at a time (D319), through a reload, a lost network and Back.
Invented lifts only; ``tests/traen/app/test_rest_strength.py`` holds the numbers."""

from __future__ import annotations

import datetime as dt
import re

import pytest
from playwright.sync_api import expect

from tests.traen.activity_fixtures import add_activity, lifted_set
from tests.traen.e2e.conftest import SMOKE_EMAIL
from tests.traen.e2e.page_checks import TIMEOUT, sign_in
from tests.traen.plan_seed import seed_week
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.enums import SportType
from traen.plan.dates import iso_week_of
from traen.timezone import athlete_today

#: title, id, first load, gain a session, reps, reps left (None: not said), sets
LIFTS = (
    ("Back squat", "back-squat", 80, 1.25, 5, 2, 4), ("Romanian deadlift", "rdl", 70, 1.25, 8, 2, 3),
    ("Bench press", "bench-press", 60, 0.5, 5, 2, 4), ("Seated cable row", "cable-row", 50, 0.5, 8, 3, 3),
    ("Bulgarian split squat", "split-squat", 16, 0.5, 8, None, 3),
    ("Standing calf raise", "calf-raise", 40, 1, 12, None, 3),
)


def seed_lifts(weeks: int = 26) -> None:
    """A strength session a week for ``weeks`` weeks, the last three days ago; the hip thrust left off half way."""
    with use_athlete(provision_user(SMOKE_EMAIL)), open_session() as s:
        today = athlete_today()
        for n in range(weeks):
            day = today - dt.timedelta(days=3 + 7 * (weeks - 1 - n))
            sets: list[dict] = []
            for title, exercise, start, gain, reps, left, count in LIFTS:
                load = round((start + gain * n) / 2.5) * 2.5
                sets += [lifted_set(len(sets) + 1 + k, load, reps - (k == count - 1), title=title, exercise=exercise,
                                    left=left, side="each_side" if "split" in exercise else "bilateral")
                         for k in range(count)]
            if n < weeks // 2:
                sets.append(lifted_set(len(sets) + 1, 90, 8, title="Hip thrust", exercise="hip-thrust"))
            sets += [lifted_set(len(sets) + 1, None, 8, title="Pull-up", exercise="pull-up", left=None),
                     lifted_set(len(sets) + 2, None, 12, title="Dead bug", exercise="dead-bug", left=None)]
            add_activity(s, dt.datetime.combine(day, dt.time(16), dt.timezone.utc), sport=SportType.STRENGTH,
                         minutes=50, key=f"strength-{n}", provider="manual", generated_by="dashboard",
                         title="Strength", strength_sets=sets)


@pytest.mark.parametrize("width", [390, 1440])
def test_a_max_typed_in_moves_the_estimate_and_can_be_removed(page_factory, dashboard_url, width):
    seed_lifts()
    page = page_factory(viewport={"width": width, "height": 844})
    sign_in(page, dashboard_url, "#/stats/tbl.strength")
    page.get_by_role("link", name="All 9 exercises").click(timeout=TIMEOUT)
    lower = page.get_by_role("region", name="Lower body")
    expect(lower.get_by_role("link").first).to_contain_text("Back squat", timeout=TIMEOUT)
    expect(lower.get_by_role("link", name="Hip thrust")).to_be_hidden()
    lower.get_by_role("button", name="Not done in three months (1)").click()
    expect(lower.get_by_role("link", name="Hip thrust")).to_be_visible()

    lower.get_by_role("link", name="Back squat").click()
    lead = page.get_by_role("region", name="Back squat")
    expect(lead).to_contain_text("from the reps you said were left")
    before = lead.locator(".fig").first.inner_text()
    page.get_by_role("button", name="Test your 1 rep max").click()
    page.get_by_role("button", name="Save your max").click()
    page.get_by_role("button", name="Save max").click()
    expect(page.get_by_text("Write the weight you lifted.")).to_be_visible()
    page.get_by_label("Weight, kg").fill("150")
    page.get_by_role("button", name="Save max").click()
    expect(lead).to_contain_text("from the max you lifted", timeout=TIMEOUT)
    expect(lead).to_contain_text("Tested max")
    assert lead.locator(".fig").first.inner_text() != before
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "nothing scrolls sideways"

    page.get_by_role("button", name="Remove 150 kg × 1").click()
    expect(lead).to_contain_text("from the reps you said were left", timeout=TIMEOUT)
    assert lead.locator(".fig").first.inner_text() == before

    page.get_by_role("button", name="Back to Strength").click()
    expect(lower).to_be_visible()


SESSION_ID = "s_5c0ffee005"


def seed_session_today() -> None:
    """Squats at one weight and one rep count, then dead bugs, which have no rep max."""
    def item(title: str, exercise: str, reps: int, load: str) -> str:
        return (f"            - type: exercise\n              title: {title}\n              priority: must_do\n"
                f"              program_exercise_id: {exercise}\n"
                f"              dose: {{mode: reps, sets: 2, reps: {{min: {reps}, max: {reps}}}, side: bilateral, "
                f"rest_after_item_seconds: 150}}\n"
                f"              load_prescription: {load}\n")

    with use_athlete(provision_user(SMOKE_EMAIL)):
        today = athlete_today()
        seed_week(
            f'iso_week: "{iso_week_of(today)}"\nsessions:\n  - id: {SESSION_ID}\n'
            f"    day: {('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')[today.weekday()]}\n"
            "    sport: strength\n    title: Lower strength\n    purpose: hold strength\n    prescription:\n"
            "      description: squats and trunk\n      general_info:\n        title: Lower strength\n"
            "        purpose: hold strength\n        workout_type: lower\n        estimated_duration_minutes: 12.0\n"
            "        equipment_needed: [barbell]\n        difficulty: 5\n      blocks:\n        - block_type: main\n"
            "          title: Main\n          format: {kind: straight_sets}\n          items:\n"
            + item("Back squat", "back-squat", 5, "{mode: kg, min: 100, max: 100}")
            + item("Dead bug", "dead-bug", 10, "{mode: bodyweight}"),
            author="smoke", reason="browser test seed")


def test_the_log_asks_the_reps_left_once_an_exercise(page_factory, dashboard_url):
    """After the last set at the heaviest weight the exercise stays open to ask; the answer is stored with that set and
    opens the next exercise. The exercise's trend leads to its page, and Back to the session."""
    seed_lifts(weeks=3)
    seed_session_today()
    page = page_factory(viewport={"width": 390, "height": 844})
    sign_in(page, dashboard_url, f"#/session/{SESSION_ID}")
    question = page.get_by_role("group", name="Set 2: how many more reps could you have done?")
    first = page.get_by_role("button", name="Set 1 as prescribed")
    expect(first).to_be_visible(timeout=TIMEOUT)
    first.click()
    expect(page.locator(".counts")).to_contain_text("1 of 4 sets")
    expect(question).to_be_hidden()
    page.get_by_role("button", name="Set 2 as prescribed").click()
    expect(question).to_be_visible()

    def stored(response) -> bool:
        return response.url.endswith("/completion") and response.request.method == "PUT" and [
            one["actual_effort"] for one in response.request.post_data_json["strength"]["sets"]
        ] == [None, {"mode": "rir", "value": 2}]

    with page.expect_response(stored, timeout=TIMEOUT) as answer:
        question.get_by_role("button", name="2", exact=True).click()
    assert answer.value.ok, answer.value.text()
    squat, dead_bug = (page.locator("button.exercisehead", has_text=name) for name in ("Back squat", "Dead bug"))
    expect(squat).to_have_attribute("aria-expanded", "false")
    expect(dead_bug).to_have_attribute("aria-expanded", "true")

    squat.click()
    expect(question.get_by_role("button", name="2", exact=True)).to_have_attribute("aria-pressed", "true")
    page.get_by_role("link", name="Rep max and history").click()
    expect(page.get_by_role("region", name="Back squat")).to_contain_text("from the reps you said were left",
                                                                           timeout=TIMEOUT)
    page.get_by_role("button", name="Back to Session").click()
    expect(squat).to_have_attribute("aria-expanded", "true", timeout=TIMEOUT)  # where the athlete was in the log

    # From the exercise to one of its sessions and Back: the exercise again, and it still leads to the session.
    page.get_by_role("link", name="Rep max and history").click()
    lead = page.get_by_role("region", name="Back squat")
    expect(lead).to_be_visible(timeout=TIMEOUT)
    page.get_by_role("region", name="4 sessions").get_by_role("link").first.click()
    page.get_by_role("button", name="Back to Exercise").click(timeout=TIMEOUT)
    expect(lead).to_be_visible(timeout=TIMEOUT)
    page.get_by_role("button", name="Back to Session").click()
    expect(squat).to_be_visible(timeout=TIMEOUT)


def test_a_session_is_logged_one_set_at_a_time(page_factory, dashboard_url):
    """Start leads to the first set and its rest; a reload in the rest, the phone's Back and a lost network each come
    back to it with nothing logged twice; finishing half way says what was done and no more."""
    seed_session_today()
    page = page_factory(viewport={"width": 390, "height": 844})
    sign_in(page, dashboard_url, f"#/session/{SESSION_ID}")

    def saved(count: int):
        return lambda response: response.url.endswith("/completion") and response.request.method == "PUT" and len(
            response.request.post_data_json["strength"]["sets"]) == count

    page.get_by_role("button", name="Start session").click(timeout=TIMEOUT)
    live = page.get_by_role("dialog", name="Lower strength")
    with page.expect_response(saved(1), timeout=TIMEOUT) as answer:
        live.get_by_role("button", name="Log 100 kg × 5").dblclick()  # one tap too many logs one set
    assert answer.value.ok, answer.value.text()
    rest = live.get_by_role("timer", name="Rest left")
    expect(rest).to_have_text("2:27", timeout=TIMEOUT)

    page.reload()
    expect(rest).to_be_visible(timeout=TIMEOUT)
    expect(live.get_by_role("region", name="Last set")).to_contain_text("100 kg × 5")

    page.go_back()
    expect(live).to_be_hidden(timeout=TIMEOUT)
    expect(page.get_by_text("Under way, 1 of 4 sets")).to_be_visible(timeout=TIMEOUT)
    expect(page.get_by_text("Back squat, set 2 of 2")).to_be_visible()
    page.get_by_role("button", name="Resume").click()

    page.context.set_offline(True)
    live.get_by_role("button", name="Skip rest").click(timeout=TIMEOUT)
    live.get_by_role("button", name="One rep less").click()
    live.get_by_role("button", name="Log 100 kg × 4").click()
    expect(live.get_by_role("status")).to_contain_text("Waiting to sync", timeout=TIMEOUT)
    with page.expect_response(saved(2), timeout=TIMEOUT) as answer:
        page.context.set_offline(False)
    assert [(one["status"], one["actual_reps"]) for one in answer.value.request.post_data_json["strength"]["sets"]] == [
        ("as_prescribed", None), ("done", 4)]

    live.get_by_role("button", name="All sets").click()
    page.get_by_role("dialog", name="All sets").get_by_role("button", name="Finish the session").click()
    live.get_by_role("button", name="Finish session").click()
    expect(live).to_be_hidden(timeout=TIMEOUT)
    expect(page.locator(".counts")).to_contain_text("2 of 4 sets")
    expect(page.get_by_role("region", name="How it went")).to_be_visible(timeout=TIMEOUT)


def test_the_one_set_view_put_away_leaves_the_screens_own_back(page_factory, dashboard_url):
    """A session opened from a link: the view opened and put away by its arrow, twice, then the session's Back is Today.
    The arrow left history a step off, so that Back went nowhere, or showed the session again."""
    seed_session_today()
    page = page_factory(viewport={"width": 390, "height": 844})
    sign_in(page, dashboard_url, f"#/session/{SESSION_ID}")
    live = page.get_by_role("dialog", name="Lower strength")
    for button in ("Start session", "Resume"):
        page.get_by_role("button", name=button).click(timeout=TIMEOUT)
        live.get_by_role("button", name="Back to the session").click(timeout=TIMEOUT)
        expect(live).to_be_hidden(timeout=TIMEOUT)
        expect(page).to_have_url(re.compile(f"#/session/{SESSION_ID}$"))
    page.get_by_role("button", name="Back to Today").click()
    expect(page.get_by_role("region", name="This week")).to_be_visible(timeout=TIMEOUT)


def test_back_from_an_exercise_a_card_opened_leads_to_the_list_and_out(page_factory, dashboard_url):
    """The Stats card opens an exercise past the list: Back shows the list, and Back again is Stats, not a loop."""
    seed_lifts(weeks=3)
    page = page_factory(viewport={"width": 390, "height": 844})
    sign_in(page, dashboard_url, "#/stats/tbl.strength")
    page.locator('[data-view="tbl.strength"]').get_by_role("link", name="Back squat").click(timeout=TIMEOUT)
    page.get_by_role("button", name="Back to Strength").click(timeout=TIMEOUT)
    expect(page.get_by_role("region", name="Lower body")).to_be_visible(timeout=TIMEOUT)
    page.get_by_role("button", name="Back to Stats").click()
    expect(page.get_by_role("link", name="All 9 exercises")).to_be_visible(timeout=TIMEOUT)
