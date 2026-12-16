"""Gap 6: the multi-trial protocol ids can be authored, and therefore prescribed.

Gap 4 shipped six per-trial ids in `capability/derive.PROTOCOL_ANCHOR`, documented
them in the served skill, and made `curve.py`'s `route_to_evidence` tell the coach
to prescribe them — while `traen/plan/test_protocols.py` still held only the bare
`cp_multi_trial` / `cs_multi_trial`. `plan_validate` is fail-closed, so every
session naming one was rejected: the route to a modelled power-duration curve, and
to gap 6's only path to a MEASURED measurement error, could not be written down.

These tests pin the fix at the layer that actually rejected it — the Pydantic
prescription schema — rather than at the constant.
"""

from __future__ import annotations

from typing import get_args

import pytest
from pydantic import ValidationError

from traen.analytics.threshold_state.config import (
    CANONICAL_TEST_PROTOCOL_IDS,
    DECLARABLE_TEST_PROTOCOLS,
)
from traen.plan.test_protocols import (
    BikeTestProtocolId,
    RunTestProtocolId,
)

BIKE_TRIALS = ("cp_multi_trial_3min", "cp_multi_trial_5min", "cp_multi_trial_12min")
RUN_TRIALS = ("cs_multi_trial_1000m", "cs_multi_trial_1609m", "cs_multi_trial_3000m")


@pytest.mark.parametrize("protocol_id", BIKE_TRIALS)
def test_a_bike_trial_survives_the_prescription_schema(protocol_id):
    from traen.plan.prescriptions.bike import BikeGeneralInfo

    info = BikeGeneralInfo(
        title="CP Trial - Power",
        purpose="One trial of the critical-power battery",
        workout_type="test",
        difficulty=9,
        test_protocol_id=protocol_id,
    )
    assert info.test_protocol_id == protocol_id


@pytest.mark.parametrize("protocol_id", RUN_TRIALS)
def test_a_run_trial_survives_the_prescription_schema(protocol_id):
    from traen.plan.prescriptions.run import RunGeneralInfo

    info = RunGeneralInfo(
        title="CS Trial - Run Zones",
        purpose="One trial of the critical-speed battery",
        workout_type="test",
        difficulty=9,
        test_protocol_id=protocol_id,
    )
    assert info.test_protocol_id == protocol_id


def test_an_unknown_protocol_is_still_refused():
    """The registry is a gate, not a rubber stamp — the fix must not open it."""
    from traen.plan.prescriptions.bike import BikeGeneralInfo

    with pytest.raises(ValidationError):
        BikeGeneralInfo(
            title="Bogus",
            purpose="Bogus",
            workout_type="test",
            difficulty=9,
            test_protocol_id="cp_multi_trial_7min",
        )


@pytest.mark.parametrize("protocol_id", BIKE_TRIALS + RUN_TRIALS)
def test_each_trial_has_a_destination_but_is_not_declarable(protocol_id):
    """A single trial is never a declared fitted result.

    Corrected by the 2026-08-02 review. Listing these against
    {critical_power, w_prime} let one three-minute effort declare a fitted
    two-parameter model, and one point cannot identify one. The fitted result is
    declared against the battery-level `cp_multi_trial` / `cs_multi_trial` id,
    whose review takes the trials (`threshold_state/battery_review.py`).
    """
    assert protocol_id in CANONICAL_TEST_PROTOCOL_IDS
    assert protocol_id not in DECLARABLE_TEST_PROTOCOLS


# ── the durability protocols, retired (WP42: nothing read their result since WP30, and no
# stored session named either) ──


@pytest.mark.parametrize(("sport", "protocol_id"), [
    ("bike", "durability_5min_after_150min"), ("run", "durability_1609m_after_150min_bike"),
])
def test_a_retired_durability_protocol_is_refused(sport, protocol_id):
    from traen.plan.prescriptions.bike import BikeGeneralInfo
    from traen.plan.prescriptions.run import RunGeneralInfo

    info = BikeGeneralInfo if sport == "bike" else RunGeneralInfo
    assert protocol_id not in CANONICAL_TEST_PROTOCOL_IDS
    with pytest.raises(ValidationError):
        info(title="Durability", purpose="Retired", workout_type="test", difficulty=9, test_protocol_id=protocol_id)


def test_the_bare_battery_ids_are_retained():
    """Kept deliberately for the single-session hand determination (declare-only).

    A stored plan session or candidate may already carry one, and the served skill
    still names them in its test-selection table.
    """
    assert "cp_multi_trial" in get_args(BikeTestProtocolId)
    assert "cs_multi_trial" in get_args(RunTestProtocolId)


def test_every_protocol_table_names_only_authorable_ids():
    """An id outside the registry's Literals describes a session plan validation refuses: dead code that
    reads as a working feature. The stopping-condition set matters most (issue #263): a renamed id there
    turns a graded ladder's unreached top rungs back into "you missed five stages"."""
    from traen.analytics.threshold_state.config import PROTOCOL_EXTRACTION_RULES
    from traen.analytics.threshold_state.measurement import PROTOCOL_TYPICAL_ERROR
    from traen.plan.test_protocols import BATTERY_TRIALS, CRITERION_TERMINATED_TEST_PROTOCOLS, SwimTestProtocolId

    canonical = {*get_args(BikeTestProtocolId), *get_args(RunTestProtocolId), *get_args(SwimTestProtocolId)}
    tables = {
        "DECLARABLE_TEST_PROTOCOLS": set(DECLARABLE_TEST_PROTOCOLS),
        "PROTOCOL_EXTRACTION_RULES": set(PROTOCOL_EXTRACTION_RULES),
        "PROTOCOL_TYPICAL_ERROR": {key[0] for key in PROTOCOL_TYPICAL_ERROR},
        "CRITERION_TERMINATED_TEST_PROTOCOLS": set(CRITERION_TERMINATED_TEST_PROTOCOLS),
        "BATTERY_TRIALS": {*BATTERY_TRIALS, *(t for trials in BATTERY_TRIALS.values() for t in trials)},
    }
    assert all(tables.values())
    assert {name: sorted(ids - canonical) for name, ids in tables.items() if ids - canonical} == {}
