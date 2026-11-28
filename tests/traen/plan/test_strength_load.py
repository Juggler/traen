from __future__ import annotations

import pytest
from pydantic import ValidationError

from traen.enums import SportType
from traen.plan.prescriptions.strength import (
    LEGACY_FROZEN_UNTIL,
    StrengthGeneralInfo,
    executed_strength_tss,
    is_legacy_frozen_tss,
    matches_legacy_default,
    resolve_strength_tss,
)
from traen.tss import DURATION_FALLBACK_TSS_PER_HOUR


def _gi(**kw) -> StrengthGeneralInfo:
    base = dict(
        title="S", purpose="p", workout_type="strength",
        estimated_duration_minutes=60.0, equipment_needed=[], difficulty=6,
    )
    base.update(kw)
    return StrengthGeneralInfo(**base)


def test_planned_rate_is_the_executed_rate():
    """E-S94: a planned strength session with no authored load scores what a recording
    of it with no heart-rate anchor scores, 30/h."""
    assert DURATION_FALLBACK_TSS_PER_HOUR[SportType.STRENGTH] == 30.0
    assert resolve_strength_tss(_gi(estimated_duration_minutes=60.0)) == DURATION_FALLBACK_TSS_PER_HOUR[
        SportType.STRENGTH
    ]


def test_field_defaults_none():
    assert _gi().estimated_tss is None


def test_field_rejects_negative():
    with pytest.raises(ValidationError):
        _gi(estimated_tss=-1.0)


def test_resolve_uses_authored_tss():
    assert resolve_strength_tss(_gi(estimated_tss=55.0)) == 55.0


def test_resolve_defaults_to_duration_times_30():
    # 1.5 h * 30 = 45.0
    assert resolve_strength_tss(_gi(estimated_duration_minutes=90.0)) == 45.0


def test_resolve_accepts_mapping():
    # 0.5 h * 30 = 15.0
    assert resolve_strength_tss({"estimated_duration_minutes": 30.0}) == 15.0


def test_resolve_mapping_authored_wins():
    assert resolve_strength_tss({"estimated_duration_minutes": 30.0, "estimated_tss": 77.0}) == 77.0


def test_a_tick_reads_the_legacy_default_as_unauthored():
    """Issue 829 follow-up: the pre-829 default (40/h on the minutes) on a plan row last written
    before 829 scores a tick at the live rate; the same number on a later row, or any other number,
    is authored and kept, and the plan side reads it as stored."""
    before, after = "2026-11-20T09:00:00+00:00", "2026-11-22T09:00:00+00:00"
    assert matches_legacy_default(13.3, 20.0) and not matches_legacy_default(13.3, 25.0)
    assert is_legacy_frozen_tss(13.3, 20.0, before) and is_legacy_frozen_tss(13.3, 20.0, None)
    assert not is_legacy_frozen_tss(13.3, 20.0, after) and not is_legacy_frozen_tss(None, 20.0, before)
    assert not is_legacy_frozen_tss(13.3, 20.0, LEGACY_FROZEN_UNTIL)
    assert executed_strength_tss(_gi(estimated_duration_minutes=20.0, estimated_tss=13.3), before) == 10.0
    assert executed_strength_tss({"estimated_duration_minutes": 25.0, "estimated_tss": 16.7}, before) == 12.5
    assert executed_strength_tss(_gi(estimated_duration_minutes=60.0, estimated_tss=40.0), after) == 40.0
    assert executed_strength_tss(_gi(estimated_duration_minutes=20.0, estimated_tss=15.0), before) == 15.0
    assert resolve_strength_tss(_gi(estimated_duration_minutes=20.0, estimated_tss=13.3)) == 13.3
