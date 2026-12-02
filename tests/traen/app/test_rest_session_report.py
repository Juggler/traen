"""The post-session record over REST (gap 9, commit 6).

The endpoint is the reachability gate: §8.4's gate 1 is "the record is reachable
on a device session", and before this commit no surface could write one at all.
"""

from __future__ import annotations

import datetime as dt

from tests.traen.activity_fixtures import add_activity
from tests.traen.plan_seed import seed_week
from traen.db.context import use_athlete
from traen.db.session import open_session
from traen.db.tenancy import provision_user


def _garmin(athlete_id, key="g-run-77", minutes=240) -> None:
    """A device-synced activity: the case that had no surface before."""
    with use_athlete(athlete_id), open_session() as s:
        add_activity(s, dt.datetime(2026, 7, 9, 7, 0, tzinfo=dt.timezone.utc), minutes=minutes, key=key,
                     raw_data={"activityId": key})


def test_a_record_can_be_written_to_a_DEVICE_synced_activity(client, monkeypatch):
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _garmin(aid)

    r = client.put("/api/activities/g-run-77/report", json={"session_rpe": 8, "notes": "hot"})
    assert r.status_code == 200
    report = r.json()["report"]
    assert report["session_rpe"] == 8 and report["notes"] == "hot"

    # ...and it reads back on its own route and on the activity detail.
    assert client.get("/api/activities/g-run-77/report").json()["report"]["session_rpe"] == 8
    detail = client.get("/api/activity/g-run-77").json()
    assert detail["session_report"]["session_rpe"] == 8
    assert detail["internal_load"]["session_rpe_load"] == 8 * 240


def test_the_internal_load_statement_says_what_it_is_not(client, monkeypatch):
    """gap 4's lesson: assert the STRING. A bare number beside load_score reads
    as comparable with it."""
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _garmin(aid)
    client.put("/api/activities/g-run-77/report", json={"session_rpe": 6})

    statement = client.get("/api/activity/g-run-77").json()["internal_load"]["statement"]
    assert "not comparable with load_score" in statement
    assert "arbitrary units" in statement


def test_a_partial_patch_leaves_the_other_fields_alone(client, monkeypatch):
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _garmin(aid)

    client.put("/api/activities/g-run-77/report", json={"session_rpe": 7, "feel": 4})
    report = client.put("/api/activities/g-run-77/report", json={"notes": "later thought"}).json()["report"]
    assert report["session_rpe"] == 7 and report["feel"] == 4 and report["notes"] == "later thought"


def test_an_empty_body_writes_NOTHING(client, monkeypatch):
    """A form autosaving on open must not mint a blank record — those land
    straight in the adoption counters this gap is measured by."""
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _garmin(aid)

    assert client.put("/api/activities/g-run-77/report", json={}).json()["report"] is None
    assert client.get("/api/activities/g-run-77/report").json()["report"] is None


def test_the_cards_BLANK_autosave_writes_NOTHING(client, monkeypatch):
    """`reportPayload` (web/src/lib/sessionReport.js) never sends `{}` — it
    serialises every field the card owns, blank ones as explicit nulls. That is
    the body a touched-then-cleared form autosaves, and it must be as inert as an
    empty one: no record, nothing to show."""
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _garmin(aid)

    blank = {"session_rpe": None, "feel": None, "notes": None}
    assert client.put("/api/activities/g-run-77/report", json=blank).json()["report"] is None
    assert client.get("/api/activities/g-run-77/report").json()["report"] is None


def test_an_explicit_null_clears_over_the_wire(client, monkeypatch):
    """The tri-state contract has to survive JSON: absent is untouched, null clears."""
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _garmin(aid)

    client.put("/api/activities/g-run-77/report", json={"session_rpe": 7, "feel": 4})
    report = client.put("/api/activities/g-run-77/report", json={"feel": None}).json()["report"]
    assert report["session_rpe"] == 7 and report["feel"] is None


def test_a_recorded_zero_intake_survives_the_wire(client, monkeypatch):
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _garmin(aid)

    report = client.put(
        "/api/activities/g-run-77/report", json={"carbs_g": 0, "gi_severity": 0}
    ).json()["report"]
    assert report["fuelling"]["carbs_g"] == 0
    assert report["fuelling"]["carbs_g_per_h"] == 0.0
    assert report["fuelling"]["gi_severity"] == 0


def test_the_fuelling_band_is_context_and_carries_no_verdict(client, monkeypatch):
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _garmin(aid)  # 240 min

    fuelling = client.put(
        "/api/activities/g-run-77/report", json={"carbs_g": 240}
    ).json()["report"]["fuelling"]
    assert fuelling["carbs_g_per_h"] == 60.0
    assert fuelling["band"] == "high"
    rendered = str(fuelling).lower()
    for word in ("enough", "target", "compliance", "under-fuelled", "should"):
        assert word not in rendered


def test_bad_input_is_refused_at_the_boundary(client, monkeypatch):
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _garmin(aid)

    assert client.put("/api/activities/g-run-77/report", json={"session_rpe": 11}).status_code == 422
    assert client.put("/api/activities/g-run-77/report", json={"feel": 0}).status_code == 422
    assert client.put("/api/activities/g-run-77/report", json={"nope": 1}).status_code == 422


def test_an_unknown_activity_is_a_404(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    r = client.put("/api/activities/g-nope/report", json={"session_rpe": 5})
    assert r.status_code == 404


def test_a_malformed_key_is_refused_before_the_lookup(client, monkeypatch):
    provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    # A key the route matches but the pattern rejects — the path-traversal shape
    # never reaches the handler at all (the router 405s first), so the guard is
    # tested on a character class it can actually see.
    assert client.put("/api/activities/bad key!/report", json={"session_rpe": 5}).status_code == 400


# ── the watch's answers: shown, never asked again ───────────────────────────
#
# The owner rates every run on his watch (effort and feel, 2026-12-02); the record's card asked
# the same two questions again. The read hands the card the watch's answers on the record's
# scales, and the card asks only what the watch left out.


def _watch_run(athlete_id, key="g-run-88", *, garmin=True, **fields) -> None:
    """A recording whose row holds what its transform derives: the watch's answers in the raw's
    detail and on the row (a feel the detail lacks would read as one carried from a self-report)."""
    summary = {"directWorkoutRpe": fields.get("workout_rpe"), "directWorkoutFeel": fields.get("feel")}
    with use_athlete(athlete_id), open_session() as s:
        add_activity(s, dt.datetime(2026, 7, 9, 7, 0, tzinfo=dt.timezone.utc), minutes=45, key=key,
                     provider="garmin" if garmin else "manual", data_tier="full" if garmin else "manual",
                     raw_data={"activityId": key},
                     raw_fields={"detail_data": {"summaryDTO": summary}} if garmin else None, **fields)


def test_the_watchs_effort_and_feel_come_with_the_record_on_its_scales(client, monkeypatch):
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _watch_run(aid, workout_rpe=70, feel=75)  # CR10 x 10 and the 0-100 feel grid

    body = client.get("/api/activities/g-run-88/report").json()
    assert body == {"report": None, "watch": {"session_rpe": 7, "feel": 4}}
    # The coach reads the same answers, from the watch, until the athlete gives their own.
    detail = client.get("/api/activity/g-run-88").json()
    assert detail["internal_load"]["session_rpe"] == 7.0 and detail["internal_load"]["rpe_source"] == "watch"


def test_the_athletes_own_answer_wins_and_the_watchs_stays_beside_it(client, monkeypatch):
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _watch_run(aid, workout_rpe=70, feel=75)

    client.put("/api/activities/g-run-88/report", json={"session_rpe": 5, "feel": None, "notes": "windy"})
    body = client.get("/api/activities/g-run-88/report").json()
    assert body["report"]["session_rpe"] == 5 and body["report"]["feel"] is None
    assert body["watch"] == {"session_rpe": 7, "feel": 4}
    detail = client.get("/api/activity/g-run-88").json()
    assert detail["internal_load"]["session_rpe"] == 5.0 and detail["internal_load"]["rpe_source"] == "athlete"


def test_a_watch_that_gave_one_answer_hands_over_that_one(client, monkeypatch):
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _watch_run(aid, workout_rpe=30)

    assert client.get("/api/activities/g-run-88/report").json()["watch"] == {"session_rpe": 3, "feel": None}


def test_no_watch_answers_means_the_card_asks(client, monkeypatch):
    """A ride the watch was not asked about, and a self-report, whose columns are the athlete's own
    log rather than a watch's: no watch block, so the card asks both questions."""
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _watch_run(aid)
    _watch_run(aid, key="man_log1", garmin=False, rpe=6, feel=75)

    assert client.get("/api/activities/g-run-88/report").json()["watch"] is None
    assert client.get("/api/activities/man_log1/report").json()["watch"] is None


def test_the_watchs_effort_is_offered_only_where_the_coach_reads_it(client, monkeypatch):
    """The card marks the watch's effort only where `resolve_effort` reads it too: not over a rating
    carried from a superseded self-report while no record exists (rung 2, the coach reads the carried
    8), and not for a value off the watch's whole-number grid, which no answer matches."""
    aid = provision_user("dev@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "dev@example.com")
    _watch_run(aid, workout_rpe=50, rpe=8)
    _watch_run(aid, key="g-run-89", workout_rpe=35)

    assert client.get("/api/activities/g-run-88/report").json()["watch"] is None
    assert client.get("/api/activity/g-run-88").json()["internal_load"]["rpe_source"] == "athlete_log"
    assert client.get("/api/activities/g-run-89/report").json()["watch"] is None


# ── the strength tail writes the SAME record ────────────────────────────────
#
# The strength form sends every word it has held: clearing RPE means the
# next save carries `rpe: null`. Filtering the nulls out made `materialize_completion`
# clear the manual activity while the record kept the old value, so dose and
# execution went on reading a number the athlete had deleted from the only screen
# that shows it. Set-then-clear is the shape that catches it; set-only cannot.

STRENGTH_WEEK_YAML = """\
iso_week: "2026-W28"
sessions:
  - id: s_1123abcd45
    day: tue
    sport: strength
    title: "Lower strength"
    purpose: maintain force capacity
    export_to_garmin: false
    prescription:
      description: restrained lower-body dose
      general_info:
        title: "Lower strength"
        purpose: maintain force capacity
        workout_type: lower
        # One working set is all this fixture needs for the set-capture path, so
        # the duration matches THAT and not a full session: a strength write is
        # refused when its authored minutes and its blocks disagree by more than
        # the tolerance band (STRENGTH_DURATION_OVERESTIMATED).
        estimated_duration_minutes: 10.0
        equipment_needed: [barbell]
        difficulty: 5
      blocks:
        - block_type: main
          title: Main lift
          format: {kind: straight_sets}
          items:
            - type: exercise
              title: Back squat
              program_exercise_id: back-squat
              prescription_id: lower-a-squat
              priority: must_do
              dose: {mode: reps, sets: 1, reps: {min: 5, max: 6}, side: bilateral}
              load_prescription: {mode: kg, min: 80, max: 85}
              effort_target: {mode: rir, min: 2, max: 2}
"""


def _seed_strength_week(athlete_id) -> None:

    with use_athlete(athlete_id):
        seed_week(STRENGTH_WEEK_YAML, author="test", reason="seed")


def _complete_strength(client, **subjective):
    return client.put(
        "/api/sessions/s_1123abcd45/completion",
        json={"completed": True, "strength": {"duration_minutes": 42, **subjective}},
    )


def test_the_strength_tail_writes_a_record_and_a_CLEAR_clears_it(client, monkeypatch):
    aid = provision_user("strength@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "strength@example.com")
    _seed_strength_week(aid)

    key = _complete_strength(client, rpe=6, feel=4, notes="squats felt sharp").json()["activity"][
        "activity_key"
    ]
    report = client.get(f"/api/activities/{key}/report").json()["report"]
    assert (report["session_rpe"], report["feel"], report["notes"]) == (6, 4, "squats felt sharp")

    # The athlete clears all three and saves again. The form sends nulls.
    same_key = _complete_strength(client, rpe=None, feel=None, notes=None).json()["activity"][
        "activity_key"
    ]
    assert same_key == key, "the completion must not mint a second activity"

    report = client.get(f"/api/activities/{key}/report").json()["report"]
    assert report["session_rpe"] is None
    assert report["feel"] is None
    assert report["notes"] is None
    # And the activity the record projects onto agrees — one fact, not two.
    detail = client.get(f"/api/activity/{key}").json()
    assert detail["session_report"]["session_rpe"] is None
    assert detail.get("internal_load") is None or detail["internal_load"]["session_rpe_load"] is None


def test_completing_with_a_BLANK_tail_mints_NO_record(client, monkeypatch):
    """The producer behind production's phantom rows. The completed-click sent
    all three keys always (a cleared field must arrive as a null — the test
    above), so a session marked done WITHOUT a rating reached the record verb as
    three explicit nulls, passed the empty-patch guard, and created a record with
    nothing in it. Marking a session done is not an account of it. Its shape now,
    a blank left out: ``tests/traen/test_session_report_detach.py``."""
    aid = provision_user("strength@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "strength@example.com")
    _seed_strength_week(aid)

    key = _complete_strength(client, rpe=None, feel=None, notes=None).json()["activity"][
        "activity_key"
    ]
    assert client.get(f"/api/activities/{key}/report").json()["report"] is None

    # The athlete rates it later, from the same toggle: the record appears then.
    same_key = _complete_strength(client, rpe=6, feel=None, notes=None).json()["activity"][
        "activity_key"
    ]
    assert same_key == key
    report = client.get(f"/api/activities/{key}/report").json()["report"]
    assert (report["session_rpe"], report["feel"], report["notes"]) == (6, None, None)


def test_clearing_only_the_notes_keeps_the_strength_effort(client, monkeypatch):
    """The other half: a clear is per-field, so it must not take the rest with it."""
    aid = provision_user("strength@example.com")
    monkeypatch.setenv("DEV_SUBJECT", "strength@example.com")
    _seed_strength_week(aid)

    key = _complete_strength(client, rpe=7, feel=3, notes="knee twinge").json()["activity"][
        "activity_key"
    ]
    _complete_strength(client, rpe=7, feel=3, notes=None)

    report = client.get(f"/api/activities/{key}/report").json()["report"]
    assert (report["session_rpe"], report["feel"], report["notes"]) == (7, 3, None)
