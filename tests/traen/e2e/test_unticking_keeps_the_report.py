"""Un-ticking a session keeps the athlete's report, in a real browser (OD-8, WORKLOG D19).

``tests/traen/test_session_report_detach.py`` proves the server and ``web/src/lib/strength.test.js``
the form's wire shape. Neither would notice the screen failing to show the words that came back, or
the two halves disagreeing, which is where the fix can break for an athlete: **the strength log saves
itself on every set**, so a form opened after the un-tick (empty, it never showed the report) answers
the re-tick with another save, and another. Every one of them must leave the words alone.

Each ``expect_response`` asserts what the server stored rather than what the optimistic overlay shows
(``web/src/lib/interactions.svelte.js``), and each screen is read again after a reload.
"""

from __future__ import annotations

import re

from playwright.sync_api import expect

from tests.traen.e2e.conftest import SMOKE_EMAIL, week_yaml_for
from tests.traen.plan_seed import seed_week
from traen.db.context import use_athlete
from traen.db.tenancy import provision_user
from traen.plan.dates import iso_week_of
from traen.timezone import athlete_today

#: See ``test_dashboard_smoke.py``: the first paint waits on a real snapshot computed from Postgres.
TIMEOUT = 20_000
RIDE_ID = "s_5c0ffee002"
STRENGTH_ID = "s_5c0ffee003"
WORDS = "legs heavy, and these are the words I want back"


def _strength_week(day) -> str:
    """One strength session on ``day``: two sets, so the log saves twice."""
    weekday = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[day.weekday()]
    return (
        f'iso_week: "{iso_week_of(day)}"\n'
        "sessions:\n"
        f"  - id: {STRENGTH_ID}\n"
        f"    day: {weekday}\n"
        "    sport: strength\n"
        "    title: Lower strength\n"
        "    purpose: maintain force capacity\n"
        "    export_to_garmin: false\n"
        "    prescription:\n"
        "      description: restrained lower-body dose\n"
        "      general_info:\n"
        "        title: Lower strength\n"
        "        purpose: maintain force capacity\n"
        "        workout_type: lower\n"
        "        estimated_duration_minutes: 12.0\n"
        "        equipment_needed: [barbell]\n"
        "        difficulty: 5\n"
        "      blocks:\n"
        "        - block_type: main\n"
        "          title: Main lift\n"
        "          format: {kind: straight_sets}\n"
        "          items:\n"
        "            - type: exercise\n"
        "              title: Back squat\n"
        "              program_exercise_id: back-squat\n"
        "              prescription_id: lower-a-squat\n"
        "              priority: must_do\n"
        "              dose: {mode: reps, sets: 2, reps: {min: 5, max: 6}, side: bilateral}\n"
        "              load_prescription: {mode: kg, min: 80, max: 85}\n"
        "              effort_target: {mode: rir, min: 2, max: 2}\n"
    )


def _seed(week_yaml_of) -> None:
    athlete = provision_user(SMOKE_EMAIL)
    with use_athlete(athlete):
        today = athlete_today()
        seed_week(week_yaml_of(today), author="smoke", reason="browser test seed")


def _open_session(page, base_url: str, session_id: str):
    page.goto(f"{base_url}/auth/callback")
    expect(page).to_have_url(re.compile(r"/(#.*)?$"), timeout=TIMEOUT)
    page.goto(f"{base_url}/#/session/{session_id}")
    detail = page.locator("div.detail")
    expect(detail).to_be_visible(timeout=TIMEOUT)
    return detail


def _completion(response) -> bool:
    return response.url.endswith("/completion") and response.request.method == "PUT"


def _report_save(response) -> bool:
    return response.url.endswith("/report") and response.request.method == "PUT"


def _press_toggle(page, detail, name: str) -> dict:
    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        detail.get_by_role("button", name=name, exact=True).click()
    assert answer.value.ok, answer.value.text()
    return answer.value.json()


def test_a_report_card_comes_back_with_its_words_on_a_re_tick(page_factory, dashboard_url):
    """The endurance screen: tick, write the card, un-tick, tick again."""
    _seed(lambda today: week_yaml_for(today, title="Smoke Threshold Ride", session_id=RIDE_ID))
    page = page_factory(viewport={"width": 1280, "height": 900})
    detail = _open_session(page, dashboard_url, RIDE_ID)
    card = detail.locator("section.report")

    _press_toggle(page, detail, "Mark completed")
    notes = card.locator("textarea")
    expect(notes).to_be_enabled(timeout=TIMEOUT)
    with page.expect_response(_report_save, timeout=TIMEOUT) as saved:
        notes.fill(WORDS)
    assert saved.value.ok, saved.value.text()

    removed = _press_toggle(page, detail, "Completed")["removed"]
    assert removed["detached_session_report"]["had_notes"] is True
    expect(card).to_have_count(0, timeout=TIMEOUT)  # no activity, so no report: the card leaves
    page.reload()
    expect(detail.get_by_role("button", name="Mark completed", exact=True)).to_be_visible(timeout=TIMEOUT)
    expect(card).to_have_count(0)
    expect(detail).not_to_contain_text(WORDS)

    answer = _press_toggle(page, detail, "Mark completed")
    assert answer["activity"]["report_reattached"] is True
    expect(card.locator("textarea")).to_have_value(WORDS, timeout=TIMEOUT)
    page.reload()
    expect(card.locator("textarea")).to_have_value(WORDS, timeout=TIMEOUT)


def test_the_strength_log_saves_set_after_set_and_the_words_stay(page_factory, dashboard_url):
    """The strength screen: the log is the tick, and it saves on every set."""
    _seed(_strength_week)
    page = page_factory(viewport={"width": 1280, "height": 900})
    detail = _open_session(page, dashboard_url, STRENGTH_ID)
    # Effort is picked from its answers (ReportFields): 7 pressed, or none.
    efforts = detail.get_by_role("group", name="Effort, 1 to 10")
    seven = efforts.get_by_role("button", name="7", exact=True)
    pressed = efforts.locator('[aria-pressed="true"]')
    notes = detail.get_by_label("Notes")

    def _log_set(number: int) -> dict:
        with page.expect_response(_completion, timeout=TIMEOUT) as answer:
            detail.get_by_role("button", name=f"Set {number} as prescribed").click()
        assert answer.value.ok, answer.value.text()
        return {"sent": answer.value.request.post_data_json["strength"], "answer": answer.value.json()}

    first = _log_set(1)
    assert "rpe" not in first["sent"] and "notes" not in first["sent"]  # a blank it never held says nothing
    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        seven.click()
    assert answer.value.ok
    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        notes.fill(WORDS)
    assert answer.value.ok
    assert answer.value.request.post_data_json["strength"]["rpe"] == 7

    assert _press_toggle(page, detail, "Completed")["removed"]["detached_session_report"]["session_rpe"] == 7

    # Opened again, the form is empty: nothing behind it, and it never saw the report.
    page.reload()
    expect(pressed).to_have_count(0, timeout=TIMEOUT)
    expect(notes).to_have_value("")

    again = _log_set(1)  # the first save of a new log: the re-tick
    assert again["answer"]["activity"]["report_reattached"] is True
    assert "rpe" not in again["sent"] and "notes" not in again["sent"]
    later = _log_set(2)  # and the next save, which used to send nulls and would have emptied it
    assert later["answer"]["activity"]["activity_key"] == again["answer"]["activity"]["activity_key"]
    assert "rpe" not in later["sent"] and "notes" not in later["sent"]

    page.reload()
    expect(seven).to_have_attribute("aria-pressed", "true", timeout=TIMEOUT)
    expect(notes).to_have_value(WORDS)

    # What it holds now it may clear: tapped again by the athlete, the answer goes out as the null that clears it.
    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        seven.click()
    assert answer.value.ok
    assert answer.value.request.post_data_json["strength"]["rpe"] is None
    page.reload()
    expect(notes).to_have_value(WORDS, timeout=TIMEOUT)
    expect(pressed).to_have_count(0)
