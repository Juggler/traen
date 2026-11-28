"""How a reader of a stored recording takes measured seconds only, or withholds (WP47 PR 1, item 4).

A recording with a standing heart-rate correction carries ``hr_layer`` (``HrLayerSummary``) and the
``hr_not_measured`` anomaly; one without carries neither, and every function here then answers what the reader
read before. The rules themselves are said once, in ``traen.hr_quality.layer``.
"""

from __future__ import annotations

from typing import Any

from traen.hr_quality.layer import HR_NOT_MEASURED, HrLayerSummary


def hr_not_measured(anomalies: object) -> bool:
    """Whether a recording's stored ``anomalies`` say some of its heart rate is not measured."""
    return isinstance(anomalies, list) and HR_NOT_MEASURED in anomalies


def layer_of(a: Any) -> HrLayerSummary | None:
    """The recording's stored layer, or None when no correction stands on it. Read through the anomaly first,
    so a row loaded without the column (a reader's ``load_only``) costs nothing unless it is corrected."""
    if not hr_not_measured(getattr(a, "anomalies", None)):
        return None
    layer = getattr(a, "hr_layer", None)
    return HrLayerSummary.model_validate(layer) if layer is not None else None


def measured_max_hr(a: Any) -> int | None:
    """The recording's maximum: the device's own, or under a correction the highest MEASURED second, a lower
    bound (a true peak may lie in the corrected stretch). The yearly maximum reads this."""
    layer = layer_of(a)
    return a.max_hr if layer is None else layer.measured_max_hr


def gap_hr_load(a: Any) -> float | None:
    """The heart-rate load the internal-external check reads: the stored one, or under a correction the load
    over measured seconds only (None under the 80 % floor: withheld). A load partly made from output, read
    against the output's own load, would be a tautology."""
    layer = layer_of(a)
    return a.hr_load_score if layer is None else layer.measured_hr_load


def measured_efficiency(a: Any) -> float | None | bool:
    """Under a correction: the efficiency factor from measured seconds (mean output over mean heart rate,
    from the same seconds), or None when too little is measured. ``False`` when no correction stands, so the
    caller reads its own figure."""
    layer = layer_of(a)
    if layer is None:
        return False
    if not layer.ef_eligible or not layer.ef_output or not layer.ef_hr:
        return None
    return layer.ef_output / layer.ef_hr


def hr_not_measured_refusal() -> str:
    """Why a threshold read refuses a recording whose heart rate is partly estimated or withheld."""
    return (
        "part of this recording's heart rate is not measured (a stretch is estimated or has no reading), "
        "so its heart rate is no threshold evidence"
    )
