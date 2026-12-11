"""declare_threshold contract tests (MCP review 2026-07 P0-5).

A bare float once stored "4:15/km" as 4.25 m/s (~3:55/km) with no warning, a
css candidate could be filed under running, and the sport vocabulary differed
from every read tool. The tool now speaks bike/run/swim, accepts human pace
strings, validates the sport<->anchor pairing and physiological plausibility,
and echoes a human-readable display.
"""

from __future__ import annotations

import json

import pytest

from tests.traen.activity_fixtures import add_activity
from tests.traen.candidate_fixtures import add_candidate
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.session import open_session
from traen.db.tenancy import athlete_context, provision_user, use_subject

SUBJECT = "github|alice"


@pytest.fixture(autouse=True)
def _names_its_surface():
    """A tool call names its calling surface. The athlete declares a threshold (the label is the deleted chat's)."""
    with use_tool_caller("chat"):
        yield


def test_declare_ftp_watts_roundtrip():
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        r = tools.declare_threshold("bike", "ftp", 272, declared_date="2026-07-05", note="race")
    assert r["value"] == 272.0 and r["unit"] == "W"
    assert r["display"] == "272 W"
    assert r["source_type"] == "manual_entry"


def test_declaration_queues_only_recent_same_sport_rows_for_retransform():
    """A declaration re-scores just the anchor's own sport within the recent
    window (RESCORE_WINDOW_DAYS) — not the entire multi-year, all-sport history,
    which used to make the next sync re-parse every FIT and time out."""
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select

    from traen.db.models import RawActivity
    from traen.db.session import open_session
    from traen.enums import SportType

    provision_user(SUBJECT)
    now = datetime.now(timezone.utc)

    def _seed(session, pid, sport, started):
        add_activity(session, started, sport=sport, minutes=60, key=pid, raw_data={"activityId": pid})

    with use_subject(SUBJECT), athlete_context(), open_session() as session:
        _seed(session, "recent-bike", SportType.BIKE, now - timedelta(days=10))
        _seed(session, "old-bike", SportType.BIKE, now - timedelta(days=400))
        _seed(session, "recent-run", SportType.RUN, now - timedelta(days=10))

    with use_subject(SUBJECT):
        tools.declare_threshold("bike", "ftp", 272)

    with use_subject(SUBJECT), athlete_context(), open_session() as session:
        flags = {
            r.provider_activity_id: r.processed
            for r in session.execute(select(RawActivity)).scalars()
        }
    # Only the recent ride is requeued; an old ride (outside the window) and a
    # recent run (different sport) keep their processed state.
    assert flags == {"recent-bike": False, "old-bike": True, "recent-run": True}


def test_declare_with_protocol_lands_as_a_usable_protocol_test():
    """The point of the `protocol` argument: a swim CSS test has no automatic FIT
    extraction, so without this the athlete's real test could never set zones."""
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        r = tools.declare_threshold("swim", "css", "1:35/100m", protocol="css_400_200")
        view = tools.thresholds_state("swim")

    assert r["source_type"] == "protocol_test"
    assert r["protocol_quality"] == "acceptable"
    assert r["test_protocol_id"] == "css_400_200"

    css = next(a for a in view["anchors"] if a["anchor_id"] == "css")
    assert css["status"] == "current"
    assert css["usable_zones"] == "true"


def test_a_self_reported_ftp_60_days_old_still_sets_zones():
    """F41a2: a self-reported FTP test (a declaration naming its protocol) dated 60 days back sits
    in FTP's aging band (42-98 days, ``threshold_state/config.py``): moderate confidence, still
    current, still sets zones. Only a fresh one was pinned."""
    import datetime as dt

    from traen.timezone import athlete_today

    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        declared = athlete_today() - dt.timedelta(days=60)
        r = tools.declare_threshold("bike", "ftp", 250, protocol="ftp_20min", declared_date=declared)
        view = tools.thresholds_state("bike")

    assert r["source_type"] == "protocol_test"
    ftp = next(a for a in view["anchors"] if a["anchor_id"] == "ftp")
    assert ftp["status"] == "current"
    assert ftp["usable_zones"] == "true"


def test_declare_without_protocol_stays_manual_entry_and_unusable():
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        r = tools.declare_threshold("swim", "css", "1:35/100m")
        view = tools.thresholds_state("swim")

    assert r["source_type"] == "manual_entry"
    assert r["protocol_quality"] == "unknown"
    assert "test_protocol_id" not in r

    css = next(a for a in view["anchors"] if a["anchor_id"] == "css")
    assert css["usable_zones"] == "false"


def test_protocol_that_measures_something_else_is_rejected():
    provision_user(SUBJECT)
    with use_subject(SUBJECT), pytest.raises(ValueError, match="is a swim protocol, not bike"):
        tools.declare_threshold("bike", "ftp", 250, protocol="css_400_200")
    with use_subject(SUBJECT), pytest.raises(ValueError, match="does not measure critical_power"):
        tools.declare_threshold("bike", "critical_power", 250, protocol="ftp_20min")


def test_unknown_protocol_is_rejected_before_anything_is_written():
    from traen.db.models import ThresholdAnchorCandidate
    from traen.db.session import open_session
    from traen.db.tenancy import athlete_context

    provision_user(SUBJECT)
    with use_subject(SUBJECT), pytest.raises(ValueError, match="unknown test protocol"):
        tools.declare_threshold("swim", "css", "1:35/100m", protocol="css_test")

    with use_subject(SUBJECT), athlete_context(), open_session() as session:
        assert session.query(ThresholdAnchorCandidate).count() == 0


@pytest.mark.parametrize("text", ["272", "272.0", " 272 ", "272 W", "272W", "272 w"])
def test_a_power_written_as_text_is_that_number(text):
    """The value's schema is number | string, so a number can arrive as text. All text used to
    mean a pace, which refused FTP and LT1 power with an error about paces."""
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        r = tools.declare_threshold("bike", "ftp", text, declared_date="2026-07-05")
    assert r["value"] == 272.0 and r["unit"] == "W"
    assert r["display"] == "272 W"
    assert "conversion" not in r


@pytest.mark.parametrize(
    ("sport", "anchor", "text", "expected", "unit"),
    [
        ("bike", "lt1_power", "170 W", 170.0, "W"),
        ("bike", "critical_power", "280", 280.0, "W"),
        ("bike", "hr_max_bike", "190 bpm", 190.0, "bpm"),
        ("bike", "w_prime", "20 kJ", 20.0, "kJ"),
        ("run", "hr_max_run", "195", 195.0, "bpm"),
        ("run", "d_prime", "250 m", 250.0, "m"),
        ("run", "threshold_pace", "4.25 m/s", 4.25, "m/s"),
    ],
)
def test_each_anchor_reads_a_number_as_text_in_its_own_unit(sport, anchor, text, expected, unit):
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        r = tools.declare_threshold(sport, anchor, text, declared_date="2026-07-05")
    assert r["value"] == pytest.approx(expected) and r["unit"] == unit


def test_a_number_as_text_is_the_same_statement_as_the_number():
    """LT1 from a talk test, the declaration that was refused: it lands as a protocol test, and
    the plain number afterwards is a replay of it, not a second result."""
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        first = tools.declare_threshold(
            "bike", "lt1_power", "170 W", protocol="lt1_power_talk", declared_date="2026-07-05"
        )
        again = tools.declare_threshold(
            "bike", "lt1_power", 170, protocol="lt1_power_talk", declared_date="2026-07-05"
        )
    assert first["source_type"] == "protocol_test" and first["already_recorded"] is False
    assert again["already_recorded"] is True


def test_a_swim_number_as_text_converts_like_the_number():
    from traen.analytics.threshold_state.declare import normalize_declared_value
    from traen.db.models import AnchorId

    assert normalize_declared_value(AnchorId.CSS, "95") == normalize_declared_value(AnchorId.CSS, 95)


@pytest.mark.parametrize("text", ["272 kg", "272 bpm", "272 watts"])
def test_a_number_in_another_unit_is_refused_naming_the_anchors_unit(text):
    provision_user(SUBJECT)
    with use_subject(SUBJECT), pytest.raises(ValueError, match="ftp is in W"):
        tools.declare_threshold("bike", "ftp", text)


@pytest.mark.parametrize("text", ["about 272", "", "272,5", "-272"])
def test_text_that_is_no_number_is_refused_without_talking_about_paces(text):
    provision_user(SUBJECT)
    with use_subject(SUBJECT), pytest.raises(ValueError) as refused:
        tools.declare_threshold("bike", "ftp", text)
    assert "ftp takes a number in W" in str(refused.value)
    assert "pace" not in str(refused.value)


def test_a_pace_anchor_still_explains_pace_strings():
    provision_user(SUBJECT)
    with use_subject(SUBJECT), pytest.raises(ValueError, match="pace strings are"):
        tools.declare_threshold("run", "threshold_pace", "fast")


def test_a_pace_string_on_a_power_anchor_is_still_refused():
    provision_user(SUBJECT)
    with use_subject(SUBJECT), pytest.raises(ValueError, match="'/km' pace given"):
        tools.declare_threshold("bike", "ftp", "4:15/km")


def test_an_implausible_number_as_text_is_refused_by_the_band():
    provision_user(SUBJECT)
    with use_subject(SUBJECT), pytest.raises(ValueError, match="outside the plausible"):
        tools.declare_threshold("bike", "ftp", "5000 W")


def _seed_lthr_test_activity(subject: str, *, hr_source="PAIRED_SENSOR", speed: float | None = None) -> str:
    """A 30-min run TT: warmup lap + one 30-min work lap, HR rising 164 -> 174 —
    and, when `speed` is given, a flat speed channel so the output review has a
    window to read as well."""
    import datetime as dt

    from traen.db.models import ActivitySplit, ActivityStream
    from traen.db.session import open_session
    from traen.db.tenancy import athlete_context
    from traen.enums import HrSource
    from traen.schemas.streams import StreamPayload, encode_stream

    start = dt.datetime(2026, 7, 28, 6, 0, tzinfo=dt.timezone.utc)
    with use_subject(subject), athlete_context(), open_session() as session:
        activity = add_activity(session, start, minutes=40, key="lthr-tt", workout_rpe=90,  # the watch's 9, x 10
                                hr_source=HrSource[hr_source])
        session.add_all([
            ActivitySplit(activity_result_id=activity.id, split_order=0, duration_seconds=600,
                          split_type="recovery", stream_offset_s=0),
            ActivitySplit(activity_result_id=activity.id, split_order=1, duration_seconds=1800,
                          split_type="work", stream_offset_s=600),
        ])
        n = 1800 // 5
        series = [120.0] * 120 + [round(164 + 10 * (i / (n - 1)), 1) for i in range(n)]
        channels = {"hr": series}
        if speed is not None:
            channels["speed"] = [2.5] * 120 + [speed] * n
        session.add(ActivityStream(
            activity_result_id=activity.id, step_s=5, start_ts=start,
            payload=encode_stream(StreamPayload(step_s=5, channels=channels)),
        ))
        session.flush()
        return str(activity.id)


def test_test_review_computes_the_final_20_minute_lthr_window():
    provision_user(SUBJECT)
    activity_id = _seed_lthr_test_activity(SUBJECT)

    with use_subject(SUBJECT):
        review = tools.test_review(activity_id, "threshold_pace_30min")["anchors"]["lthr_run"]

    assert review["usable"] is True
    assert review["window_seconds"] == 1200
    assert review["anchor_id"] == "lthr_run"
    assert review["hr_source"] == "paired_sensor"
    # Final 20 of a 164->174 ramp averages ~171, above the full-effort ~169.
    assert review["lthr_bpm"] == pytest.approx(171, abs=1)


def test_test_review_returns_every_anchor_the_protocol_resolves():
    """One call, one entry per anchor, each with its own gates: the speed
    channel reviews to a threshold pace while the HR channel reviews to an
    LTHR — and a wrist trace refuses the LTHR without touching the pace."""
    provision_user(SUBJECT)
    activity_id = _seed_lthr_test_activity(SUBJECT, hr_source="WRIST_OPTICAL", speed=4.0)

    with use_subject(SUBJECT):
        review = tools.test_review(activity_id, "threshold_pace_30min")

    assert review["protocol"] == "threshold_pace_30min"
    assert set(review["anchors"]) == {"threshold_pace", "lthr_run"}
    assert review["usable_anchors"] == ["threshold_pace"]
    pace = review["anchors"]["threshold_pace"]
    assert pace["usable"] is True
    assert pace["value"] == pytest.approx(4.0)
    assert pace["display"] == "4:10 min/km"
    assert len(pace["block_means"]) == 4
    lthr = review["anchors"]["lthr_run"]
    assert lthr["usable"] is False
    assert any("paired sensor" in r for r in lthr["refusals"])


def test_a_test_without_a_speed_stream_refuses_the_pace_and_says_so():
    provision_user(SUBJECT)
    activity_id = _seed_lthr_test_activity(SUBJECT)

    with use_subject(SUBJECT):
        review = tools.test_review(activity_id, "threshold_pace_30min")

    pace = review["anchors"]["threshold_pace"]
    assert pace["usable"] is False
    assert any("speed samples" in r for r in pace["refusals"])
    assert review["usable_anchors"] == ["lthr_run"]


def test_reviewed_threshold_pace_declaration_through_the_tool():
    """The output tier end to end: review, declare exactly the computed value
    (as the human pace string a coach would type), and the anchor is usable at
    high confidence and NOT self-reported."""
    provision_user(SUBJECT)
    activity_id = _seed_lthr_test_activity(SUBJECT, speed=4.0)

    with use_subject(SUBJECT):
        review = tools.test_review(activity_id, "threshold_pace_30min")
        assert set(review["usable_anchors"]) == {"threshold_pace", "lthr_run"}
        # The review names the activity by its durable key, the handle the declaration takes;
        # the analytics id, which the sync the declaration queues re-mints, is published nowhere.
        assert review["activity_key"] == "lthr-tt" and activity_id not in json.dumps(review)
        declared = tools.declare_threshold(
            "run", "threshold_pace", "4:10/km",
            protocol="threshold_pace_30min", activity_key=review["activity_key"],
        )
        view = tools.thresholds_state("run")

    assert declared["source_type"] == "protocol_test"
    assert declared["protocol_quality"] == "high"
    assert declared["reviewed_from_activity"] == "lthr-tt" and activity_id not in json.dumps(declared)
    pace = next(a for a in view["anchors"] if a["anchor_id"] == "threshold_pace")
    assert pace["usable_zones"] == "true"
    assert pace["confidence"] == "high"


def test_a_reviewed_pace_that_disagrees_with_the_file_is_refused_by_the_tool():
    provision_user(SUBJECT)
    activity_id = _seed_lthr_test_activity(SUBJECT, speed=4.0)
    with use_subject(SUBJECT), pytest.raises(ValueError, match="does not match"):
        tools.declare_threshold(
            "run", "threshold_pace", "3:55/km",
            protocol="threshold_pace_30min", activity_key=activity_id,
        )


def test_reviewed_lthr_declaration_sets_hr_zones():
    """End to end through the tools: review, declare, and the anchor is usable
    — which is what gives bike/run an HR load score at all."""
    provision_user(SUBJECT)
    activity_id = _seed_lthr_test_activity(SUBJECT)

    with use_subject(SUBJECT):
        review = tools.test_review(activity_id, "threshold_pace_30min")["anchors"]["lthr_run"]
        declared = tools.declare_threshold(
            "run", "lthr_run", review["lthr_bpm"],
            protocol="threshold_pace_30min", activity_key=activity_id,
        )
        view = tools.thresholds_state("run")

    assert declared["source_type"] == "protocol_test"
    assert declared["protocol_quality"] == "high"
    assert declared["reviewed_from_activity"] == "lthr-tt"  # the durable key, whichever handle was passed

    lthr = next(a for a in view["anchors"] if a["anchor_id"] == "lthr_run")
    assert lthr["usable_zones"] == "true"
    assert lthr["confidence"] == "high"


def test_a_typed_in_lthr_is_refused_by_the_tool():
    """Owner decision: only strap-backed data. Naming the protocol is not enough
    for LTHR — the reviewed path is the only way in."""
    provision_user(SUBJECT)
    with use_subject(SUBJECT), pytest.raises(ValueError, match="only be declared from a reviewed activity"):
        tools.declare_threshold("run", "lthr_run", 170, protocol="threshold_pace_30min")


def test_declaring_a_value_the_samples_do_not_support_is_refused_by_the_tool():
    provision_user(SUBJECT)
    activity_id = _seed_lthr_test_activity(SUBJECT)
    with use_subject(SUBJECT), pytest.raises(ValueError, match="does not match"):
        tools.declare_threshold(
            "run", "lthr_run", 185,
            protocol="threshold_pace_30min", activity_key=activity_id,
        )


def test_declare_run_pace_as_string():
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        r = tools.declare_threshold("run", "threshold_pace", "4:15/km")
    assert r["value"] == pytest.approx(1000 / 255, abs=1e-3)
    assert r["display"] == "4:15 min/km"
    assert "parsed" in r["conversion"]


def test_declare_css_seconds_per_100m_number_is_converted():
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        r = tools.declare_threshold("swim", "css", 95)
    assert r["value"] == pytest.approx(100 / 95, abs=1e-3)
    assert "s/100m" in r["conversion"]


def test_min_per_km_trap_is_rejected_with_pace_hint():
    """4.25 meant as '4:15/km' is 4.25 m/s = 3:55/km... but 4.25 sits inside
    the plausible m/s band, so the schema-level defense is the string form +
    display echo. A clearly-out-of-band value must hard-fail with the hint."""
    provision_user(SUBJECT)
    with use_subject(SUBJECT), pytest.raises(ValueError, match="4:15/km"):
        tools.declare_threshold("run", "threshold_pace", 255)  # s/km, not m/s


def test_cross_sport_anchor_rejected():
    provision_user(SUBJECT)
    with use_subject(SUBJECT), pytest.raises(ValueError, match="does not belong"):
        tools.declare_threshold("run", "css", 1.3)


def test_old_sport_vocabulary_rejected_with_choices():
    provision_user(SUBJECT)
    with use_subject(SUBJECT), pytest.raises(ValueError, match="bike, run, or swim"):
        tools.declare_threshold("cycling", "ftp", 250)


def test_a_css_of_zero_is_refused_like_any_value_outside_the_band():
    """A CSS of 0 once raised ZeroDivisionError out of the tool; it is refused with the band."""
    provision_user(SUBJECT)
    with use_subject(SUBJECT), pytest.raises(ValueError, match="outside the band traen accepts for CSS"):
        tools.declare_threshold("swim", "css", 0)


def test_implausible_ftp_rejected():
    provision_user(SUBJECT)
    with use_subject(SUBJECT), pytest.raises(ValueError, match="outside the plausible"):
        tools.declare_threshold("bike", "ftp", 25)


def test_thresholds_read_surfaces_newer_unselected_declaration():
    """Regression (MCP review 2026-07): declaring FTP 272 then reading
    thresholds showed 268 with no trace of the newer manual candidate."""
    import datetime as dt

    from traen.db.context import use_athlete
    from traen.db.models import (
        AnchorId,
        AnchorSport,
    )
    from traen.db.tenancy import provision_user as _prov

    athlete = _prov(SUBJECT)
    with use_athlete(athlete), open_session() as s:
        add_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 268.0, "W", dt.date.today() - dt.timedelta(days=20),
                      derivation_method="20min test")

    with use_subject(SUBJECT):
        tools.declare_threshold("bike", "ftp", 272, note="race power")
        view = tools.thresholds_state("bike")

    ftp = next(a for a in view["anchors"] if a["anchor_id"] == "ftp")
    assert ftp["value"] == 268.0  # selection policy unchanged: protocol wins
    assert any("manual_entry" in n and "272" in n for n in ftp["newer_candidates"])
    # No-evidence anchors collapse into a name list instead of empty rows.
    assert "critical_power" in view["unsupported"]["bike"]
    assert all(a["value"] != "" for a in view["anchors"])


# ── the MCP pivot (WP4): one row per statement, and what the write did ───────


def _candidates() -> list:
    from traen.db.models import ThresholdAnchorCandidate
    from traen.db.session import open_session
    from traen.db.tenancy import athlete_context

    with use_subject(SUBJECT), athlete_context(), open_session() as session:
        return [(row.anchor_id.value, row.value) for row in session.query(ThresholdAnchorCandidate)]


def test_a_replayed_declaration_is_recorded_once_and_says_so():
    """A retried call — the phone and the desktop both sending it — is one declaration."""
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        first = tools.declare_threshold("bike", "ftp", 272, protocol="ftp_20min", note="20-min test")
        again = tools.declare_threshold("bike", "ftp", 272, protocol="ftp_20min", note="the same test")

    assert (first["already_recorded"], again["already_recorded"]) == (False, True)
    assert again["source_date"] == first["source_date"] and again["value"] == first["value"]
    assert again["applies_to"].startswith("nothing new")
    assert _candidates() == [("ftp", 272.0)]


def test_applies_to_names_the_rescore_window_and_the_declared_day():
    """The write re-queues the sport's last 180 days of Garmin rows for the next sync; it
    used to tell the athlete that only the owner's retransform would re-score anything."""
    import datetime as dt

    from traen.analytics.threshold_state.declare import RESCORE_WINDOW_DAYS
    from traen.db.tenancy import athlete_context
    from traen.timezone import athlete_today

    provision_user(SUBJECT)
    day = (dt.datetime.now(dt.UTC) - dt.timedelta(days=5)).date().isoformat()
    with use_subject(SUBJECT):
        out = tools.declare_threshold("run", "threshold_pace", "4:15/km", protocol="threshold_pace_30min",
                                      declared_date=day)
        with athlete_context():
            since = (athlete_today() - dt.timedelta(days=RESCORE_WINDOW_DAYS)).isoformat()
    assert out["applies_to"] == (
        f"the next sync re-scores the run Garmin activities since {since}, each against the thresholds "
        f"of its own day: those on or after {day} use this value if it is selected. Manual logs and older "
        "activities keep their scores"
    )


def test_the_result_is_the_selection_after_the_write():
    """The CLI's read-back, in the tool: whether the value took effect, and if not, what did."""
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        tested = tools.declare_threshold("bike", "ftp", 268, protocol="ftp_20min")
        bare = tools.declare_threshold("bike", "ftp", 290)

    assert tested["selected"] is True
    assert (tested["selection"]["status"], tested["selection"]["usable_zones"]) == ("current", "true")
    # A bare number never displaces a protocol result, and the read-back says so.
    assert bare["selected"] is False
    assert bare["selection"]["value"] == 268.0 and bare["selection"]["source_type"] == "protocol_test"
    assert any("manual_entry" in note and "290" in note for note in bare["selection"]["newer_candidates"])
    assert "tests_settled" not in tested


def test_a_bare_number_alone_is_provisional_and_not_selected():
    """WP42, F43 (R1 item 5): with nothing else on file the targeting pass selects a bare number but
    does not stand behind it, so it is provisional: it sets no zones, session targets or load, and the
    answer says so rather than `selected: true`. A protocol result in force stays selected, unnoted."""
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        bare = tools.declare_threshold("bike", "ftp", 290)
        tested = tools.declare_threshold("run", "threshold_pace", "4:15/km", protocol="threshold_pace_30min")

    assert bare["selection"]["status"] == "provisional" and bare["selection"]["value"] == 290.0
    assert bare["selected"] is False
    assert bare["note"] == (
        "Recorded as provisional: the pipeline does not stand behind it, so it sets no zones, session "
        "targets or load; selection says why."
    )
    assert tested["selected"] is True and tested["selection"]["status"] == "current" and "note" not in tested


def test_a_protocol_result_far_from_an_earlier_one_is_a_change_and_selected():
    """WORKLOG D251 (reversing the WP42 post-review's reading): two FTP tests far apart (268 W, then
    340 W ten days later) used to be a major disagreement that held the newer one provisional. The
    earlier result is a change: the newer is selected, current and usable at moderate, and its
    measurement note names the change."""
    import datetime as dt

    provision_user(SUBJECT)
    earlier = (dt.datetime.now(dt.UTC) - dt.timedelta(days=10)).date().isoformat()
    with use_subject(SUBJECT):
        tools.declare_threshold("bike", "ftp", 268, protocol="ftp_20min", declared_date=earlier)
        changed = tools.declare_threshold("bike", "ftp", 340, protocol="ftp_20min")
        served = tools.thresholds_state("bike")

    assert changed["selection"]["status"] == "current" and changed["selection"]["value"] == 340.0
    assert changed["selected"] is True and "note" not in changed
    (ftp,) = [a for a in served["anchors"] if a["anchor_id"] == "ftp"]
    assert ftp["confidence"] == "moderate"
    assert any(n.endswith("is a change of +26.9%") for n in ftp["measurement_notes"])


def test_a_same_day_correction_is_what_every_read_serves():
    """WP4 review, F1 and F2: after "250", "no, 260", the tool's read-back and the thresholds
    read (inside its request memo) must name the same selection — they used to say 260 and
    serve 250. "Sorry, 250 after all" is then a correction, not a replay, and stands too."""
    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        tools.declare_threshold("bike", "ftp", 250, protocol="ftp_20min")
        corrected = tools.declare_threshold("bike", "ftp", 260, protocol="ftp_20min")
        served = tools.thresholds_state("bike")
        back = tools.declare_threshold("bike", "ftp", 250, protocol="ftp_20min")
        served_back = tools.thresholds_state("bike")

    def ftp(view):
        return next(a["value"] for a in view["anchors"] if a["anchor_id"] == "ftp")

    def zone_anchor(view):
        return next(z["anchor"] for z in view["zones"] if z["of"] == "ftp")

    assert (corrected["selected"], corrected["selection"]["value"]) == (True, 260.0)
    assert (ftp(served), zone_anchor(served)) == (260.0, "260 W")
    assert (back["already_recorded"], back["selected"]) == (False, True)
    assert not back["applies_to"].startswith("nothing new")
    assert (ftp(served_back), zone_anchor(served_back)) == (250.0, "250 W")


def test_a_dfa_alpha1_lt1_is_a_provisional_model_reading_that_sets_no_lower_boundary():
    """WORKLOG D253 (E-S244): a declared lt1_power_dfa is a model's reading, not a protocol test. It
    lands submax_model, provisional and unusable, its sentence on the anchor; with nothing else
    declared for LT1 the ride's lower boundary stays 0.75 of FTP. A talk test then sets it."""
    from traen.analytics.zones_view import resolver_inputs
    from traen.transformers.threshold_resolver import resolve_thresholds

    def lower() -> tuple[float, str]:
        with use_subject(SUBJECT), athlete_context(), open_session() as s:
            profile, _ = resolver_inputs(s)
        resolved = resolve_thresholds("bike", profile)
        return resolved.lower_boundary, resolved.lower_basis

    provision_user(SUBJECT)
    with use_subject(SUBJECT):
        tools.declare_threshold("bike", "ftp", 260, protocol="ftp_20min")
        dfa = tools.declare_threshold("bike", "lt1_power", 180, protocol="lt1_power_dfa")

    assert (dfa["source_type"], dfa["protocol_quality"]) == ("submax_model", "poor")
    assert dfa["selected"] is False
    assert (dfa["selection"]["status"], dfa["selection"]["usable_zones"]) == ("provisional", "false")
    assert "DFA-alpha1 agrees with the first ventilatory threshold across a group" in json.dumps(dfa["selection"])
    assert lower() == (pytest.approx(195.0), "fixed_fraction_proxy")

    with use_subject(SUBJECT):
        talk = tools.declare_threshold("bike", "lt1_power", 185, protocol="lt1_power_talk")
    assert talk["source_type"] == "protocol_test" and talk["selected"] is True
    assert lower() == (185.0, "individual_first_threshold_anchor")

