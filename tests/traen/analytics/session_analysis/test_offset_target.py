"""W3d: the session analysis resolves a swim offset step to its target speed.

``prescribed_target`` used to read only percent and zone, so an offset step (the
authoring contract's preferred swim target) was reported as carrying no target.
"""

from __future__ import annotations

import pytest

from traen.analytics.session_analysis.segments import prescribed_target
from traen.schemas.interval_adherence import PlannedBout


def _offset_bout(offset: str = "+5s/100m") -> PlannedBout:
    return PlannedBout(
        order=0, set_id=1, intent="work", name="100 @ CSS+5", duration_seconds=None, distance_meters=100.0,
        intensity_zone=None, intensity_percent=None, intensity_of="css", rpe_min=None, rpe_max=None,
        cadence_min=None, cadence_max=None, recovery_seconds_after=None, recovery_style=None,
        intensity_offset=offset,
    )


def test_an_offset_step_resolves_to_its_speed_against_css():
    target = prescribed_target(_offset_bout(), rep_index=1, profile={"css": 1.0}, zone_sets={})
    assert target.intensity_offset == "+5s/100m"
    assert target.resolution == "resolved"
    resolved = target.resolved
    assert resolved is not None
    assert (resolved.kind, resolved.channel, resolved.basis) == ("speed", "speed", "offset")
    assert resolved.value == pytest.approx(100 / 105, abs=1e-3)
    assert (resolved.anchor, resolved.anchor_value) == ("css", 1.0)


def test_an_offset_step_without_css_has_no_anchor_not_no_target():
    target = prescribed_target(_offset_bout(), rep_index=1, profile={}, zone_sets={})
    assert target.resolution == "no_anchor"
    assert target.resolved is None


def test_an_offset_on_a_power_anchor_is_no_target():
    """Phase 1 review P1-04: an offset is a pace band; off an FTP it names nothing to
    resolve, so the step carries no target, never 18.5 W."""
    from dataclasses import replace

    bout = replace(_offset_bout(), intensity_of="ftp")
    target = prescribed_target(bout, rep_index=1, profile={"ftp": 250.0}, zone_sets={})
    assert target.resolution == "no_target"
    assert target.resolved is None


def test_an_offset_swim_signs_its_targeting_mode():
    """Phase 1 review P1-03: the structure signature names the offset mode, so an offset
    swim neither matches an untargeted swim of the same shape nor stops matching itself
    when an RPE cue rides beside the offset."""
    from dataclasses import replace

    from traen.analytics.session_analysis.signature import signature_from_plan

    reps = [replace(_offset_bout(), order=i) for i in range(4)]
    signed = signature_from_plan("swim", "threshold_css", reps)
    assert signed.targeting == "offset:css"
    assert signed.string.endswith("|target=offset:css")
    with_cue = [replace(rep, rpe_min=6, rpe_max=7) for rep in reps]
    assert signature_from_plan("swim", "threshold_css", with_cue).string == signed.string
    untargeted = [replace(rep, intensity_offset=None) for rep in reps]
    assert signature_from_plan("swim", "threshold_css", untargeted).targeting == "none"
