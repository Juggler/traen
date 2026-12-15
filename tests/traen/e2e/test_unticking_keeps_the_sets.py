"""Un-ticking keeps the strength set log, in a real browser (WP9, WORKLOG D23).

``tests/traen/test_strength_log_kept.py`` proves the server, and
``web/src/lib/components/StrengthSetTable.browser.test.js`` the mounted form: each way a kept log comes back into it,
what each save then says, and "Log all sets" on every shape of log (whole, partial, none, one that no longer fits the
plan, a failed first save, a session already done). Neither would notice what only the real screen and server together
can: **the log saves itself whole, on every set**, so a form opened after the un-tick (blank, it never saw the sets)
would overwrite what came back on its next autosave. The form has to take the answer in, and what it then shows has to
be what the server stored.

Three ways a log comes back, end to end: a form's first save that states no set, "Log all sets", the screen's primary
action and the main path (WORKLOG D25), and a tick from Today. Each ``expect_response`` asserts what the server
answered rather than what the optimistic overlay shows (``web/src/lib/interactions.svelte.js``), the bulk action's test
reads what it stored, and each screen is read again after a reload.
"""

from __future__ import annotations

import re

from playwright.sync_api import expect
from sqlalchemy import select

from tests.traen.e2e.conftest import SMOKE_EMAIL
from tests.traen.plan_seed import seed_week
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, WithdrawnActivity
from traen.db.session import open_session
from traen.db.tenancy import provision_user
from traen.plan.dates import iso_week_of
from traen.timezone import athlete_today

#: See ``test_dashboard_smoke.py``: the first paint waits on a real snapshot computed from Postgres.
TIMEOUT = 20_000
STRENGTH_ID = "s_5c0ffee004"
TITLE = "Lower strength"
#: Exactly what the first save logs, set by set.
FIRST = {"actual_reps": 5, "actual_load": 82.5}
SECOND = {"actual_reps": 6, "actual_load": 80.0}
#: The plan's estimate, what a form that holds no duration shows and a tick with nothing kept lands on.
PLAN_MINUTES = 12


def _strength_week(day) -> str:
    """One strength session on ``day``, short enough to sit in Today's Daily work: two sets."""
    weekday = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[day.weekday()]
    return (
        f'iso_week: "{iso_week_of(day)}"\n'
        "sessions:\n"
        f"  - id: {STRENGTH_ID}\n"
        f"    day: {weekday}\n"
        "    sport: strength\n"
        f"    title: {TITLE}\n"
        "    purpose: maintain force capacity\n"
        "    export_to_garmin: false\n"
        "    prescription:\n"
        "      description: restrained lower-body dose\n"
        "      general_info:\n"
        f"        title: {TITLE}\n"
        "        purpose: maintain force capacity\n"
        "        workout_type: lower\n"
        f"        estimated_duration_minutes: {PLAN_MINUTES}.0\n"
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


def _seed():
    athlete = provision_user(SMOKE_EMAIL)
    with use_athlete(athlete):
        today = athlete_today()
        seed_week(_strength_week(today), author="smoke", reason="browser test seed")
    return athlete


def _stored_activity(athlete) -> ActivityResult:
    """What the server stored, not what the screen says: the one activity there is."""
    with use_athlete(athlete), open_session() as s:
        activity = s.execute(select(ActivityResult)).scalar_one()
        s.expunge(activity)
        return activity


def _kept_row(athlete) -> WithdrawnActivity:
    with use_athlete(athlete), open_session() as s:
        row = s.execute(select(WithdrawnActivity)).scalar_one()
        s.expunge(row)
        return row


def _open_session(page, base_url: str):
    page.goto(f"{base_url}/auth/callback")
    expect(page).to_have_url(re.compile(r"/(#.*)?$"), timeout=TIMEOUT)
    page.goto(f"{base_url}/#/session/{STRENGTH_ID}")
    detail = page.locator("div.detail")
    expect(detail).to_be_visible(timeout=TIMEOUT)
    return detail


def _completion(response) -> bool:
    return response.url.endswith("/completion") and response.request.method == "PUT"


def _sets_of(response) -> list[dict]:
    return response.request.post_data_json["strength"]["sets"]


def _reps(detail, number: int):
    return detail.get_by_label(f"Set {number} actual reps")


def _load(detail, number: int):
    return detail.get_by_label(f"Set {number} actual load")


def _confirm(detail, number: int):
    return detail.get_by_role("button", name=f"Set {number} as prescribed")


def _exercise_open(detail) -> None:
    """A log with nothing pending opens flat: its sets are one press away."""
    head = detail.locator("button.exercisehead", has_text="Back squat")
    expect(head).to_be_visible(timeout=TIMEOUT)
    if head.get_attribute("aria-expanded") == "false":
        head.click()


def _log_exact(page, detail, number: int, set_: dict) -> dict:
    """Type one exact set, and wait for the save that stored it whole (the autosave may land between the fields)."""

    def stored(response) -> bool:
        return _completion(response) and any(
            sent["set_index"] == number and all(sent[name] == value for name, value in set_.items())
            for sent in _sets_of(response)
        )

    with page.expect_response(stored, timeout=TIMEOUT) as answer:
        _reps(detail, number).fill(str(set_["actual_reps"]))
        _load(detail, number).fill(str(set_["actual_load"]))
    assert answer.value.ok, answer.value.text()
    return answer.value.json()


def _type_duration(page, detail, minutes: int) -> None:
    def stored(response) -> bool:
        return _completion(response) and response.request.post_data_json["strength"].get("duration_minutes") == minutes

    with page.expect_response(stored, timeout=TIMEOUT) as answer:
        detail.get_by_label("Duration").fill(str(minutes))
    assert answer.value.ok, answer.value.text()


def _take_it_back(page, detail) -> dict:
    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        detail.get_by_role("button", name="Completed", exact=True).click()
    assert answer.value.ok, answer.value.text()
    return answer.value.json()["removed"]


def _blank(page, detail) -> None:
    """Opened again, the form is empty: nothing behind it, and it never saw the sets. It shows the plan's duration."""
    page.reload()
    expect(_reps(detail, 1)).to_have_value("", timeout=TIMEOUT)
    expect(_reps(detail, 2)).to_have_value("")
    expect(detail.locator(".counts")).to_contain_text("0 / 2 sets")
    expect(detail.get_by_label("Duration")).to_have_value(str(PLAN_MINUTES))


def _press_log_all(page, detail) -> tuple[dict, dict]:
    """The bulk action on a session with no completion: its two saves, each answered, as (what it sent, the answer)."""

    def carrying(count: int):
        return lambda response: _completion(response) and len(_sets_of(response)) == count

    with page.expect_response(carrying(0), timeout=TIMEOUT) as first, page.expect_response(
        carrying(2), timeout=TIMEOUT
    ) as second:
        detail.get_by_role("button", name="Log all sets").click()
    assert first.value.ok, first.value.text()
    assert second.value.ok, second.value.text()
    return first.value, second.value


def _shows_both(detail, second: dict = SECOND) -> None:
    expect(detail.locator(".counts")).to_contain_text("2 / 2 sets", timeout=TIMEOUT)
    _exercise_open(detail)
    expect(_reps(detail, 1)).to_have_value(str(FIRST["actual_reps"]), timeout=TIMEOUT)
    expect(_load(detail, 1)).to_have_value(f"{FIRST['actual_load']:g}")
    expect(_reps(detail, 2)).to_have_value(str(second["actual_reps"]))
    expect(_load(detail, 2)).to_have_value(f"{second['actual_load']:g}")


def _edit_second_and_read_it_back(page, detail) -> None:
    """The next autosave is a whole log, so it had better hold what came back: stored, and read again."""
    edited = {"actual_reps": 4, "actual_load": SECOND["actual_load"]}

    def saved(response) -> bool:
        return _completion(response) and [sent["actual_reps"] for sent in _sets_of(response)] == [
            FIRST["actual_reps"], edited["actual_reps"],
        ]

    with page.expect_response(saved, timeout=TIMEOUT) as answer:
        _reps(detail, 2).fill(str(edited["actual_reps"]))
    assert answer.value.ok, answer.value.text()
    assert answer.value.json()["activity"]["restored_sets"] is None  # the first answer brought them, not this one
    assert answer.value.json()["activity"]["strength_sets_count"] == 2
    page.reload()
    _shows_both(detail, edited)


def test_a_first_save_with_no_sets_brings_the_whole_log_back_into_the_open_form(page_factory, dashboard_url):
    """The form states no set, only a word. Everything comes back, the form shows it without a reload, and the next
    edit saves all of it."""
    _seed()
    page = page_factory(viewport={"width": 1280, "height": 900})
    detail = _open_session(page, dashboard_url)
    _log_exact(page, detail, 1, FIRST)
    _log_exact(page, detail, 2, SECOND)
    assert _take_it_back(page, detail)["kept_strength_sets"] == 2
    _blank(page, detail)

    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        detail.get_by_role("group", name="Effort, 1 to 10").get_by_role("button", name="7", exact=True).click()
    assert answer.value.ok, answer.value.text()
    assert _sets_of(answer.value) == []
    assert "duration_minutes" not in answer.value.request.post_data_json["strength"]
    assert [got["actual_reps"] for got in answer.value.json()["activity"]["restored_sets"]] == [
        FIRST["actual_reps"], SECOND["actual_reps"],
    ]

    _shows_both(detail)  # no reload
    _edit_second_and_read_it_back(page, detail)


def test_log_all_on_a_blank_form_brings_the_kept_log_back_and_confirms_only_the_rest(page_factory, dashboard_url):
    """The screen's primary action, pressed first, on a session taken back: the main path past 15 minutes, which has no
    other way to re-tick (WORKLOG D25). What the log held comes back, exact sets and duration, and only the set it did
    not hold is confirmed: on the screen, in what the server stores, and after a reload."""
    athlete = _seed()
    page = page_factory(viewport={"width": 1280, "height": 900})
    detail = _open_session(page, dashboard_url)
    _log_exact(page, detail, 1, FIRST)
    _type_duration(page, detail, 33)
    assert _take_it_back(page, detail)["kept_strength_sets"] == 1
    _blank(page, detail)

    first, second = _press_log_all(page, detail)

    assert first.request.post_data_json["strength"] == {"sets": []}  # states nothing, not even the plan's duration
    assert [got["actual_reps"] for got in first.json()["activity"]["restored_sets"]] == [FIRST["actual_reps"]]
    assert first.json()["activity"]["duration_minutes"] == 33
    assert [(one["status"], one["actual_reps"], one["actual_load"]) for one in _sets_of(second)] == [
        ("done", FIRST["actual_reps"], FIRST["actual_load"]), ("as_prescribed", None, None),
    ]
    assert second.request.post_data_json["strength"]["duration_minutes"] == 33

    def shows_what_was_stored() -> None:
        expect(detail.locator(".counts")).to_contain_text("2 / 2 sets", timeout=TIMEOUT)
        expect(detail.get_by_label("Duration")).to_have_value("33")
        _exercise_open(detail)
        expect(_reps(detail, 1)).to_have_value(str(FIRST["actual_reps"]), timeout=TIMEOUT)
        expect(_load(detail, 1)).to_have_value(f"{FIRST['actual_load']:g}")
        expect(_reps(detail, 2)).to_have_value("")
        expect(_confirm(detail, 2)).to_have_attribute("aria-pressed", "true")

    shows_what_was_stored()  # no reload
    stored = _stored_activity(athlete)
    assert stored.duration_minutes == 33
    assert [(one["status"], one["actual_reps"], one["actual_load"]) for one in stored.strength_sets] == [
        ("done", FIRST["actual_reps"], FIRST["actual_load"]), ("as_prescribed", None, None),
    ]
    assert _kept_row(athlete).restored_at is not None
    page.reload()
    shows_what_was_stored()


def test_a_re_tick_from_today_brings_the_log_back_into_the_form_it_opens(page_factory, dashboard_url):
    """Today's Daily work ticks a short session with no form in sight. The form it opens shows the log, and the duration
    the athlete logged, and its next edit saves all of it."""
    _seed()
    page = page_factory(viewport={"width": 1280, "height": 900})
    detail = _open_session(page, dashboard_url)
    _log_exact(page, detail, 1, FIRST)
    _log_exact(page, detail, 2, SECOND)
    _type_duration(page, detail, 33)
    _take_it_back(page, detail)
    _blank(page, detail)

    page.goto(f"{dashboard_url}/#/today")
    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        page.get_by_role("checkbox", name=f"Mark {TITLE} completed").click()
    assert answer.value.ok, answer.value.text()
    activity = answer.value.json()["activity"]
    assert len(activity["restored_sets"]) == 2 and activity["duration_minutes"] == 33

    page.locator("button.mtitle", has_text=TITLE).click()
    _shows_both(detail)
    expect(detail.get_by_label("Duration")).to_have_value("33")
    _edit_second_and_read_it_back(page, detail)
    expect(detail.get_by_label("Duration")).to_have_value("33")
