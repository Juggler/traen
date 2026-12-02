"""Un-ticking keeps the strength set log, in a real browser (WP9, WORKLOG D23).

``tests/traen/test_strength_log_kept.py`` proves the server and ``web/src/lib/strength.test.js`` the form's
helpers. Neither would notice what the browser can: **the log saves itself whole, on every set**, so a form
opened after the un-tick (blank, it never saw the sets) would overwrite what came back on its next autosave,
and its "log the rest as prescribed" would overwrite exact sets. The form has to take the answer in.

Four ways a log comes back: "Log all sets", the screen's primary action and the main path (WORKLOG D25), a form's
first save that states no set, a form's first save that states another set, and a tick from Today. An un-ticked
strength session offers no "Mark completed" on its own screen (``sessionActions``: its primary action is the log),
so a form is never mounted while a plain tick answers:
``web/src/lib/components/StrengthSetTable.browser.test.js`` mounts that case.

Each ``expect_response`` asserts what the server answered rather than what the optimistic overlay shows
(``web/src/lib/interactions.svelte.js``), the tests of the bulk action read what it stored, and each screen is read
again after a reload.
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
from traen.enums import LoadBasis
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


def _strength_week(day, *, exercise: tuple[str, str, str] = ("Back squat", "back-squat", "lower-a-squat")) -> str:
    """One strength session on ``day``, short enough to sit in Today's Daily work: two sets."""
    title, exercise_id, prescription_id = exercise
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
        f"              title: {title}\n"
        f"              program_exercise_id: {exercise_id}\n"
        f"              prescription_id: {prescription_id}\n"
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


def _watch_saves(page) -> list[dict]:
    """Every body the page sends to the completion route from here on, in order."""
    saves: list[dict] = []

    def note(request) -> None:
        if request.url.endswith("/completion") and request.method == "PUT":
            saves.append(request.post_data_json)

    page.on("request", note)
    return saves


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


def _settled(page) -> None:
    """Long enough for a second save to have gone out: the bulk action sends it the moment the first one answers, with
    no debounce. (Not ``networkidle``, which a page reaches once per load.)"""
    page.wait_for_timeout(1_000)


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


def test_a_blank_form_s_plan_default_does_not_beat_the_kept_duration(page_factory, dashboard_url):
    """The form shows the plan's minutes and has never held them, so its first save says nothing of them. The duration
    the athlete typed comes back, the form shows it without a reload, and it is what the server holds."""
    athlete = _seed()
    page = page_factory(viewport={"width": 1280, "height": 900})
    detail = _open_session(page, dashboard_url)
    _log_exact(page, detail, 1, FIRST)
    _type_duration(page, detail, 33)
    _take_it_back(page, detail)
    _blank(page, detail)

    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        _confirm(detail, 2).click()
    assert answer.value.ok, answer.value.text()
    assert "duration_minutes" not in answer.value.request.post_data_json["strength"]
    assert answer.value.json()["activity"]["duration_minutes"] == 33

    expect(detail.get_by_label("Duration")).to_have_value("33", timeout=TIMEOUT)  # no reload
    assert _stored_activity(athlete).duration_minutes == 33
    page.reload()
    expect(detail.get_by_label("Duration")).to_have_value("33", timeout=TIMEOUT)


def test_a_different_set_confirmed_in_the_blank_form_and_the_kept_set_fills_in(page_factory, dashboard_url):
    """The form states one set and the log saved the other. The answer names the one that came from the row, the form
    takes it in, and a reload shows both."""
    _seed()
    page = page_factory(viewport={"width": 1280, "height": 900})
    detail = _open_session(page, dashboard_url)
    _log_exact(page, detail, 1, FIRST)
    assert _take_it_back(page, detail)["kept_strength_sets"] == 1
    _blank(page, detail)

    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        _confirm(detail, 2).click()
    assert answer.value.ok, answer.value.text()
    assert [sent["set_index"] for sent in _sets_of(answer.value)] == [2]
    assert [got["set_index"] for got in answer.value.json()["activity"]["restored_sets"]] == [1]

    expect(_reps(detail, 1)).to_have_value(str(FIRST["actual_reps"]), timeout=TIMEOUT)  # no reload
    expect(_load(detail, 1)).to_have_value(f"{FIRST['actual_load']:g}")
    expect(detail.locator(".counts")).to_contain_text("2 / 2 sets")

    page.reload()
    expect(detail.locator(".counts")).to_contain_text("2 / 2 sets", timeout=TIMEOUT)
    _exercise_open(detail)
    expect(_reps(detail, 1)).to_have_value(str(FIRST["actual_reps"]), timeout=TIMEOUT)
    expect(_load(detail, 1)).to_have_value(f"{FIRST['actual_load']:g}")
    expect(_confirm(detail, 2)).to_have_attribute("aria-pressed", "true")

    # And the save after that one is whole too: the row the form took in goes out with it.
    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        _reps(detail, 2).fill("6")
        _load(detail, 2).fill("80")
    assert answer.value.ok, answer.value.text()
    assert [sent["set_index"] for sent in _sets_of(answer.value)] == [1, 2]


def test_a_set_touched_before_the_answer_stays_the_athletes(page_factory, dashboard_url):
    """The kept log holds both sets and the form states one of them: the capture wins that set, on the server and on
    the screen, and the other fills in."""
    _seed()
    page = page_factory(viewport={"width": 1280, "height": 900})
    detail = _open_session(page, dashboard_url)
    _log_exact(page, detail, 1, FIRST)
    _log_exact(page, detail, 2, SECOND)
    _take_it_back(page, detail)
    _blank(page, detail)

    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        _confirm(detail, 2).click()
    assert answer.value.ok, answer.value.text()
    assert [got["set_index"] for got in answer.value.json()["activity"]["restored_sets"]] == [1]

    expect(_reps(detail, 1)).to_have_value(str(FIRST["actual_reps"]), timeout=TIMEOUT)
    expect(_reps(detail, 2)).to_have_value("")
    expect(_confirm(detail, 2)).to_have_attribute("aria-pressed", "true")


def test_log_the_rest_as_prescribed_goes_around_what_came_back(page_factory, dashboard_url):
    """The bulk action on a form that took a set in: it confirms the set still pending, and leaves the exact one."""
    _seed()
    page = page_factory(viewport={"width": 1280, "height": 900})
    detail = _open_session(page, dashboard_url)
    _log_exact(page, detail, 1, FIRST)
    _take_it_back(page, detail)
    _blank(page, detail)

    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        detail.get_by_role("group", name="Effort, 1 to 10").get_by_role("button", name="7", exact=True).click()
    assert answer.value.ok, answer.value.text()
    expect(_reps(detail, 1)).to_have_value(str(FIRST["actual_reps"]), timeout=TIMEOUT)
    saves = _watch_saves(page)

    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        detail.get_by_role("button", name="Log remaining sets").click()
    assert answer.value.ok, answer.value.text()
    sent = _sets_of(answer.value)
    assert [(one["status"], one["actual_reps"]) for one in sent] == [
        ("done", FIRST["actual_reps"]), ("as_prescribed", None),
    ]
    _settled(page)
    assert len(saves) == 1  # the session is done by now: its one save, as it was

    page.reload()
    expect(detail.locator(".counts")).to_contain_text("2 / 2 sets", timeout=TIMEOUT)
    _exercise_open(detail)
    expect(_reps(detail, 1)).to_have_value(str(FIRST["actual_reps"]), timeout=TIMEOUT)
    expect(_load(detail, 1)).to_have_value(f"{FIRST['actual_load']:g}")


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


def test_log_all_with_the_whole_log_kept_has_nothing_left_to_confirm(page_factory, dashboard_url):
    """Every set came back, so one save was the whole of it."""
    athlete = _seed()
    page = page_factory(viewport={"width": 1280, "height": 900})
    detail = _open_session(page, dashboard_url)
    _log_exact(page, detail, 1, FIRST)
    _log_exact(page, detail, 2, SECOND)
    _take_it_back(page, detail)
    _blank(page, detail)
    saves = _watch_saves(page)

    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        detail.get_by_role("button", name="Log all sets").click()
    assert answer.value.ok, answer.value.text()
    assert len(answer.value.json()["activity"]["restored_sets"]) == 2

    _shows_both(detail)  # no reload
    _settled(page)
    assert len(saves) == 1
    stored = _stored_activity(athlete)
    assert [one["actual_reps"] for one in stored.strength_sets] == [FIRST["actual_reps"], SECOND["actual_reps"]]
    page.reload()
    _shows_both(detail)


def test_log_all_with_no_kept_log_ends_where_it_did(page_factory, dashboard_url):
    """A fresh session: one extra write, and the same result. Every set as prescribed, the plan's duration, its load."""
    athlete = _seed()
    page = page_factory(viewport={"width": 1280, "height": 900})
    detail = _open_session(page, dashboard_url)
    expect(detail.locator(".counts")).to_contain_text("0 / 2 sets", timeout=TIMEOUT)

    first, second = _press_log_all(page, detail)

    assert first.json()["activity"]["restored_sets"] is None
    assert "duration_minutes" not in second.request.post_data_json["strength"]
    expect(detail.locator(".counts")).to_contain_text("2 / 2 sets", timeout=TIMEOUT)
    stored = _stored_activity(athlete)
    assert [one["status"] for one in stored.strength_sets] == ["as_prescribed", "as_prescribed"]
    assert stored.duration_minutes == PLAN_MINUTES
    assert stored.load_basis == LoadBasis.PLANNED and stored.load_score is not None
    page.reload()
    expect(detail.locator(".counts")).to_contain_text("2 / 2 sets", timeout=TIMEOUT)
    expect(detail.get_by_label("Duration")).to_have_value(str(PLAN_MINUTES))


def test_log_all_on_a_log_that_no_longer_fits_confirms_everything_and_the_row_waits(page_factory, dashboard_url):
    """The plan swapped the exercise since. Nothing comes back, nothing is refused, every set of the plan as it is now
    is confirmed on the plan's duration, and the kept log stays where it was."""
    athlete = _seed()
    page = page_factory(viewport={"width": 1280, "height": 900})
    detail = _open_session(page, dashboard_url)
    _log_exact(page, detail, 1, FIRST)
    _type_duration(page, detail, 33)
    _take_it_back(page, detail)
    with use_athlete(athlete):
        today = athlete_today()
        seed_week(
            _strength_week(today, exercise=("Front squat", "front-squat", "lower-a-front")),
            reason="the plan changed",
        )
    _blank(page, detail)

    first, _second = _press_log_all(page, detail)

    assert first.json()["activity"]["restored_sets"] is None
    expect(detail.locator(".counts")).to_contain_text("2 / 2 sets", timeout=TIMEOUT)
    stored = _stored_activity(athlete)
    assert [(one["title"], one["status"]) for one in stored.strength_sets] == [
        ("Front squat", "as_prescribed"), ("Front squat", "as_prescribed"),
    ]
    assert stored.duration_minutes == PLAN_MINUTES
    assert _kept_row(athlete).restored_at is None


def test_log_all_marks_nothing_when_its_first_save_fails(page_factory, dashboard_url):
    """The error shows as any save error does, the rows stay pending and the button stays. Pressed again, it works."""
    athlete = _seed()
    page = page_factory(viewport={"width": 1280, "height": 900})
    detail = _open_session(page, dashboard_url)
    _log_exact(page, detail, 1, FIRST)
    _take_it_back(page, detail)
    _blank(page, detail)
    saves = _watch_saves(page)
    route = f"**/api/sessions/{STRENGTH_ID}/completion"
    page.route(route, lambda held: held.fulfill(status=500, content_type="application/json", body='{"detail": "no"}'))

    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        detail.get_by_role("button", name="Log all sets").click()
    assert answer.value.status == 500

    expect(detail.get_by_role("button", name="Couldn't save. Try again")).to_be_visible(timeout=TIMEOUT)
    expect(detail.locator(".counts")).to_contain_text("0 / 2 sets")
    expect(_reps(detail, 1)).to_have_value("")
    expect(_confirm(detail, 2)).to_have_attribute("aria-pressed", "false")
    assert len(saves) == 1
    page.unroute(route)

    _press_log_all(page, detail)

    stored = _stored_activity(athlete)
    assert [(one["status"], one["actual_reps"]) for one in stored.strength_sets] == [
        ("done", FIRST["actual_reps"]), ("as_prescribed", None),
    ]


def test_log_remaining_on_a_session_already_done_keeps_its_one_save(page_factory, dashboard_url):
    """Read as done from the server: no kept log waits behind a completion, so there is nothing to ask first."""
    athlete = _seed()
    page = page_factory(viewport={"width": 1280, "height": 900})
    detail = _open_session(page, dashboard_url)
    _log_exact(page, detail, 1, FIRST)
    page.reload()
    expect(detail.locator(".counts")).to_contain_text("1 / 2 sets", timeout=TIMEOUT)
    saves = _watch_saves(page)

    with page.expect_response(_completion, timeout=TIMEOUT) as answer:
        detail.get_by_role("button", name="Log remaining sets").click()
    assert answer.value.ok, answer.value.text()

    _settled(page)
    assert len(saves) == 1
    assert [one["status"] for one in saves[0]["strength"]["sets"]] == ["done", "as_prescribed"]
    assert [one["status"] for one in _stored_activity(athlete).strength_sets] == ["done", "as_prescribed"]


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
