# tests/traen/analytics/threshold_state/test_scenarios.py
import itertools
from datetime import date, datetime
from pathlib import Path

import pytest
import yaml

from traen.analytics.threshold_state.actions import build_action_flags
from traen.analytics.threshold_state.candidates import _format_display, _staleness_band_for
from traen.analytics.threshold_state.consistency import run_all as run_consistency
from traen.analytics.threshold_state.models import (
    AnchorCandidate,
    AnchorId,
    AnchorSport,
    CandidateSourceType,
    ConfidenceLevel,
    SelectionStatus,
    StalenessBand,
)
from traen.analytics.threshold_state.selector import score_confidence, select_authoritative
from traen.db.models import OutlierStatus, ProtocolQuality

FIXTURES = sorted(Path(__file__).parent.glob("fixtures/scenarios/*.yaml"))


#: A scenario's protocol test that names no protocol gets one of its own, distinct per row: a
#: protocol_test naming none is trusted as a manual entry (E-S170), and a protocol shared by two rows
#: would make them one administration or one protocol's repeat, which no scenario here describes.
_UNNAMED_PROTOCOLS = itertools.count(1)


def _evidence_ref(d: dict) -> dict | None:
    if "evidence_ref" in d or d["source_type"] != CandidateSourceType.PROTOCOL_TEST.value:
        return d.get("evidence_ref")
    return {"test_protocol_id": f"scenario_protocol_{next(_UNNAMED_PROTOCOLS)}"}


def _build_candidate(d: dict, as_of: datetime) -> AnchorCandidate:
    anchor_id = AnchorId(d["anchor_id"])
    value = float(d["value"])
    unit = d.get("unit", "")
    sd = date.fromisoformat(d["source_date"])
    recency = max(0, (as_of.date() - sd).days)
    dv, du = _format_display(anchor_id, value, unit)
    return AnchorCandidate(
        anchor_id=anchor_id,
        value=value,
        unit=unit,
        display_value=dv,
        display_unit=du,
        source_type=CandidateSourceType(d["source_type"]),
        source_date=sd,
        recency_days=recency,
        staleness_band=_staleness_band_for(anchor_id, recency),
        derivation_method=d.get("derivation_method"),
        evidence_ref=_evidence_ref(d),
        protocol_quality=ProtocolQuality(d.get("protocol_quality", "unknown")),
        outlier_status=OutlierStatus(d.get("outlier_status", "none")),
        supporting_efforts_count=d.get("supporting_efforts_count"),
        sport_specificity_ok=d.get("sport_specificity_ok", True),
    )


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_scenario(path: Path):
    fx = yaml.safe_load(path.read_text())
    as_of = datetime.fromisoformat(fx["as_of"].replace("Z", "+00:00"))
    sport = AnchorSport(fx["sport"])
    candidates = [_build_candidate(c, as_of) for c in fx["candidates"]]

    by_anchor: dict[AnchorId, list[AnchorCandidate]] = {}
    for c in candidates:
        by_anchor.setdefault(c.anchor_id, []).append(c)

    auths, confs = [], []
    for aid, cs in by_anchor.items():
        sel = select_authoritative(aid, cs, as_of)
        auths.append(sel)
        confs.append(score_confidence(aid, sel, cs, as_of))

    flags = run_consistency(
        anchors=auths,
        raw_candidates_by_anchor=by_anchor,
        any_candidates_in_120d=bool(candidates),
        sport_label=sport.value,
    )
    actions = build_action_flags(auths, confs, flags)

    # --- assertions ---
    expected = fx["expected"]
    if "authoritative" in expected:
        for aid_str, want in expected["authoritative"].items():
            aid = AnchorId(aid_str)
            sel = next(a for a in auths if a.anchor_id == aid)
            if "value" in want:
                assert sel.value == want["value"], f"{path.stem}: {aid} value"
            if "selection_status" in want:
                assert sel.selection_status == SelectionStatus(want["selection_status"])
            if "staleness_band" in want:
                assert sel.staleness_band == StalenessBand(want["staleness_band"])
            if "confidence_level" in want:
                conf = next(c for c in confs if c.anchor_id == aid)
                assert conf.confidence_level == ConfidenceLevel(want["confidence_level"])
            if "limiting_factors_contains" in want:
                conf = next(c for c in confs if c.anchor_id == aid)
                for needle in want["limiting_factors_contains"]:
                    assert needle in conf.limiting_factors

    if "consistency_flags" in expected:
        cf = expected["consistency_flags"]
        for must in cf.get("must_contain", []):
            assert any(f.flag_id == must["flag_id"] and f.severity.value == must["severity"] for f in flags), (
                f"{path.stem}: missing flag {must}"
            )

    if "action_flags" in expected:
        af = expected["action_flags"]
        for must in af.get("must_contain", []):
            assert any(
                f.action_type.value == must["action_type"]
                and (
                    must.get("about_anchor") is None
                    or (f.about_anchor and f.about_anchor.value == must["about_anchor"])
                )
                for f in actions
            ), f"{path.stem}: missing action {must}"
        for forbidden in af.get("must_not_contain", []):
            assert not any(f.action_type.value == forbidden["action_type"] for f in actions), (
                f"{path.stem}: forbidden action present"
            )
