from __future__ import annotations

from traen.analytics.threshold_state.config import (
    CP_VS_FTP_GAP,
    CS_VS_THRESHOLD_PACE_GAP,
)
from traen.analytics.threshold_state.measurement import construct_relation
from traen.analytics.threshold_state.models import (
    AnchorId,
    AuthoritativeAnchor,
    ConsistencyFlag,
    ConsistencyFlagSeverity,
)
from traen.analytics.threshold_state.status import SELECTED_STATUSES


def _by_id(anchors: list[AuthoritativeAnchor]) -> dict:
    return {a.anchor_id: a for a in anchors if a.selection_status in SELECTED_STATUSES and a.value is not None}


def _construct_severity(
    a: AnchorId, b: AnchorId, *, default: ConsistencyFlagSeverity
) -> ConsistencyFlagSeverity:
    """A DOCUMENTED method difference is information, not a consistency failure.

    Gap 6, tightened by the 2026-08-02 review. The zero-centred 4 %/7 % cutoffs
    ask "how far apart are these two numbers", which is the right question only if
    they are estimates of one quantity. For a pair `CONSTRUCT_PAIRS` knows about
    they are not: Karsten et al. put CP about 7 W above FTP with limits of
    agreement of -19 to +33 W, so at 250 W a 5-6 % gap sits INSIDE the published
    behaviour and was being reported as a moderate-to-major problem. Where the
    relationship is documented the flag drops to INFO and carries the numbers;
    where it is not, the old severity stands.
    """
    return ConsistencyFlagSeverity.INFO if construct_relation(a, b) else default


def _construct_suffix(a: AnchorId, b: AnchorId) -> str:
    """The published relationship between two anchors, appended to a gap flag.

    Gap 6. A CP/FTP gap is not an anomaly to be explained away — it is the
    documented behaviour of two different constructs, and a coach reading
    "CP and FTP differ by 5.2%" deserves to know the published bias and limits of
    agreement rather than being left to wonder which number is wrong. Gap 4
    deferred the CP-vs-FTP construct question to this gap; the answer is that they
    are not interchangeable, which is why nothing converts one into the other.
    """
    rel = construct_relation(a, b)
    if rel is None:
        return ""
    return f" — {rel.summary}. {rel.bias_note}; {rel.loa_note} ({rel.citation})"


def cp_vs_ftp_gap(anchors: list[AuthoritativeAnchor]) -> ConsistencyFlag | None:
    by = _by_id(anchors)
    cp, ftp = by.get(AnchorId.CRITICAL_POWER), by.get(AnchorId.FTP)
    if not (cp and ftp):
        return None
    rel = (cp.value - ftp.value) / ftp.value
    abs_rel = abs(rel)
    if abs_rel < CP_VS_FTP_GAP["moderate"]:
        return None
    severity = _construct_severity(
        AnchorId.CRITICAL_POWER,
        AnchorId.FTP,
        default=(
            ConsistencyFlagSeverity.MAJOR
            if abs_rel >= CP_VS_FTP_GAP["major"]
            else ConsistencyFlagSeverity.MODERATE
        ),
    )
    return ConsistencyFlag(
        flag_id="cp_vs_ftp_gap",
        severity=severity,
        about_anchors=[AnchorId.CRITICAL_POWER, AnchorId.FTP],
        description=(
            f"CP and FTP differ by {rel * 100:.1f}%"
            + _construct_suffix(AnchorId.CRITICAL_POWER, AnchorId.FTP)
        ),
    )


def cs_vs_threshold_pace_gap(anchors) -> ConsistencyFlag | None:
    by = _by_id(anchors)
    cs, tp = by.get(AnchorId.CRITICAL_SPEED), by.get(AnchorId.THRESHOLD_PACE)
    if not (cs and tp):
        return None
    rel = (cs.value - tp.value) / tp.value
    abs_rel = abs(rel)
    if abs_rel < CS_VS_THRESHOLD_PACE_GAP["moderate"]:
        return None
    severity = _construct_severity(
        AnchorId.CRITICAL_SPEED,
        AnchorId.THRESHOLD_PACE,
        default=(
            ConsistencyFlagSeverity.MAJOR
            if abs_rel >= CS_VS_THRESHOLD_PACE_GAP["major"]
            else ConsistencyFlagSeverity.MODERATE
        ),
    )
    return ConsistencyFlag(
        flag_id="cs_vs_threshold_pace_gap",
        severity=severity,
        about_anchors=[AnchorId.CRITICAL_SPEED, AnchorId.THRESHOLD_PACE],
        description=(
            f"CS and threshold pace differ by {rel * 100:.1f}%"
            + _construct_suffix(AnchorId.CRITICAL_SPEED, AnchorId.THRESHOLD_PACE)
        ),
    )


# No check compares a recording's maximum with the stored HRmax (WP47; the first science pre-review, section 7):
# the one that did was always passed an empty input. HRmax anchors are protocol-only, and a reading above the
# stored HRmax is the heart-rate detector's question (a rhythm can do it, E-S67), never a threshold flag.


def sport_specificity_violation(raw_candidates_by_anchor) -> list[ConsistencyFlag]:
    flags = []
    for anchor_id, cands in raw_candidates_by_anchor.items():
        if cands and all(not c.sport_specificity_ok for c in cands):
            flags.append(
                ConsistencyFlag(
                    flag_id="sport_specificity_violation",
                    severity=ConsistencyFlagSeverity.MAJOR,
                    about_anchors=[anchor_id],
                    description="all candidates come from a different sport",
                )
            )
    return flags


def sport_data_gap(any_candidates_in_120d, sport_label: str) -> ConsistencyFlag | None:
    if any_candidates_in_120d:
        return None
    return ConsistencyFlag(
        flag_id="sport_data_gap",
        severity=ConsistencyFlagSeverity.MAJOR,
        about_anchors=[],
        description=f"no candidates in last 120 days for {sport_label}",
    )


def run_all(
    anchors: list[AuthoritativeAnchor],
    raw_candidates_by_anchor: dict,
    any_candidates_in_120d: bool,
    sport_label: str,
) -> list[ConsistencyFlag]:
    out: list[ConsistencyFlag] = []
    for fn in (cp_vs_ftp_gap, cs_vs_threshold_pace_gap):
        f = fn(anchors)
        if f:
            out.append(f)
    out.extend(sport_specificity_violation(raw_candidates_by_anchor))
    f = sport_data_gap(any_candidates_in_120d, sport_label)
    if f:
        out.append(f)
    return out
