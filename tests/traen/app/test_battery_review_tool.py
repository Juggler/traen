"""test_review / declare_threshold through the tools for the protocols #148
added: a battery is reviewed and declared from `activity_keys`, css_400_200
from one activity, and ftp_ramp comes back as a refusal that names the missing
rule rather than a tool error. The two steady time trials' tool tests live in
`test_declare_threshold_tool.py`.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from tests.traen.activity_fixtures import add_activity
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.db.tenancy import athlete_context, provision_user, use_subject
from traen.plan.session_read import CoachReadError

SUBJECT = "github|alice"
#: The battery's first trial: ten days before today, never a calendar date. The
#: declarations below are dated on its last trial, and `thresholds` counts that
#: date's age from TODAY — past critical power's 28-day FRESH band the anchor falls
#: to moderate confidence, past 56 days it leaves the read. The hardcoded
#: 2026-09-01 this replaced would have turned `main` red on 2026-10-06.
_DAY1 = (datetime.now(timezone.utc) - timedelta(days=10)).replace(hour=8, minute=0, second=0, microsecond=0)
_TRIALS = ((180, 380.0), (300, 350.0), (720, 310.0))


@pytest.fixture(autouse=True)
def _names_its_surface():
    """A tool call names its calling surface. The athlete's test is reviewed and declared (the deleted chat's label)."""
    with use_tool_caller("chat"):
        yield


def _seed_cp_battery(subject: str, *, days=(0, 3, 6)) -> list[str]:
    """Three bike sessions, one trial each: warm-up lap + one work lap at a flat power."""
    from traen.db.models import ActivitySplit, ActivityStream
    from traen.db.session import open_session
    from traen.enums import SportType
    from traen.schemas.streams import StreamPayload, encode_stream

    keys = []
    with use_subject(subject), athlete_context(), open_session() as session:
        for i, ((duration_s, watts), offset) in enumerate(zip(_TRIALS, days)):
            key = f"cp-trial-{i}"
            ride = add_activity(session, _DAY1 + timedelta(days=offset), sport=SportType.BIKE, minutes=30, key=key,
                                workout_rpe=90)  # the watch's 9, x 10
            session.add_all([
                ActivitySplit(activity_result_id=ride.id, split_order=0, duration_seconds=600,
                              split_type="warmup", stream_offset_s=0),
                ActivitySplit(activity_result_id=ride.id, split_order=1, duration_seconds=duration_s,
                              split_type="work", stream_offset_s=600),
            ])
            power = [120.0] * 120 + [watts] * (duration_s // 5)
            session.add(ActivityStream(
                activity_result_id=ride.id, step_s=5, start_ts=ride.started_at,
                payload=encode_stream(StreamPayload(step_s=5, channels={"power": power})),
            ))
            session.flush()
            keys.append(key)  # the durable key the reads publish
    return keys


def test_a_battery_is_reviewed_and_both_anchors_declared_from_activity_keys():
    provision_user(SUBJECT)
    keys = _seed_cp_battery(SUBJECT)

    with use_subject(SUBJECT):
        review = tools.test_review(None, "cp_multi_trial", activity_keys=list(reversed(keys)))
        assert review["protocol"] == "cp_multi_trial"
        assert review["usable_anchors"] == ["critical_power", "w_prime"]
        cp = review["anchors"]["critical_power"]
        assert cp["usable"] is True and cp["unit"] == "W" and cp["display"] == f"{round(cp['value'])} W"
        w_prime = review["anchors"]["w_prime"]
        assert w_prime["unit"] == "kJ" and 5 <= w_prime["value"] <= 50
        battery = review["battery"]
        assert len(battery["trials"]) == 3 and battery["fit"]["model"] == "W = W' + CP × t"
        assert "standard_error" not in battery["fit"]
        assert battery["spacing"] == {"separations_hours": [72.0, 72.0], "span_days": 6.0}
        # The trials by their durable keys, chronologically, whatever order they were passed in.
        assert review["activity_keys"] == keys
        assert [trial["activity_key"] for trial in battery["trials"]] == keys
        assert "activity_id" not in battery and "activity_ids" not in battery

        last_trial_day = (_DAY1 + timedelta(days=6)).date().isoformat()
        declared_cp = tools.declare_threshold(
            "bike", "critical_power", cp["value"], protocol="cp_multi_trial", activity_keys=keys,
            declared_date=last_trial_day,
        )
        declared_w = tools.declare_threshold(
            "bike", "w_prime", w_prime["value"], protocol="cp_multi_trial", activity_keys=keys,
            declared_date=last_trial_day,
        )
        view = tools.thresholds_state("bike")

    for declared in (declared_cp, declared_w):
        assert declared["source_type"] == "protocol_test"
        assert declared["protocol_quality"] == "high"
        assert declared["test_protocol_id"] == "cp_multi_trial"
        assert declared["reviewed_from_activities"] == sorted(keys)
        assert "reviewed_from_activity" not in declared
    critical_power = next(a for a in view["anchors"] if a["anchor_id"] == "critical_power")
    assert critical_power["usable_zones"] == "true" and critical_power["confidence"] == "high"


def test_a_shaded_battery_value_and_a_partial_battery_are_refused_by_the_tool():
    provision_user(SUBJECT)
    keys = _seed_cp_battery(SUBJECT)
    with use_subject(SUBJECT):
        cp = tools.test_review(None, "cp_multi_trial", activity_keys=keys)["anchors"]["critical_power"]["value"]
        with pytest.raises(ValueError, match="does not match"):
            tools.declare_threshold("bike", "critical_power", cp * 1.05, protocol="cp_multi_trial", activity_keys=keys)
        with pytest.raises(ValueError, match="partial battery"):
            tools.declare_threshold("bike", "critical_power", cp, protocol="cp_multi_trial", activity_keys=keys[:2])
        partial = tools.test_review(None, "cp_multi_trial", activity_keys=keys[:2])
        assert partial["usable_anchors"] == []
        assert "12 min (cp_multi_trial_12min)" in partial["anchors"]["critical_power"]["refusals"][0]


def test_the_tool_routes_batteries_and_single_activities_apart():
    provision_user(SUBJECT)
    keys = _seed_cp_battery(SUBJECT)
    with use_subject(SUBJECT):
        with pytest.raises(CoachReadError, match="pass activity_keys"):
            tools.test_review(keys[0], "cp_multi_trial")
        with pytest.raises(CoachReadError, match="pass activity_key, not activity_keys"):
            tools.test_review(None, "ftp_20min", activity_keys=keys)
        with pytest.raises(CoachReadError, match="takes activity_key"):
            tools.test_review(None, "ftp_20min")
        with pytest.raises(ValueError, match="pass activity_keys"):
            tools.declare_threshold("bike", "critical_power", 280, protocol="cp_multi_trial", activity_key=keys[0])


def test_ftp_ramp_reviews_to_a_refusal_naming_the_missing_rule_not_an_error():
    provision_user(SUBJECT)
    keys = _seed_cp_battery(SUBJECT)
    with use_subject(SUBJECT):
        review = tools.test_review(keys[0], "ftp_ramp")
    assert review["usable_anchors"] == []
    ftp = review["anchors"]["ftp"]
    assert ftp["usable"] is False and "value" not in ftp
    assert "0.75 × power of the last completed 1-min stage" in ftp["refusals"][0]
    assert "what completes a stage" in ftp["refusals"][0]


@pytest.mark.parametrize("protocol, anchor", [("lt1_power_talk", "lt1_power"), ("lt1_pace_talk", "lt1_pace")])
def test_a_talk_test_reviews_to_the_rule_for_declaring_it(protocol, anchor):
    """WORKLOG D254 (E-S243): the stage a talk test ends on is the athlete's speech, which no file
    records, so the review refuses it, and the refusal is how to run and declare one: the last
    comfortable stage as LT1 with its stage HR, the equivocal stage in the note."""
    from traen.analytics.threshold_state.config import TALK_TEST_RULE

    provision_user(SUBJECT)
    keys = _seed_cp_battery(SUBJECT)
    with use_subject(SUBJECT):
        review = tools.test_review(keys[0], protocol)
    assert review["usable_anchors"] == []
    (refusal,) = review["anchors"][anchor]["refusals"]
    assert refusal.endswith(TALK_TEST_RULE)
