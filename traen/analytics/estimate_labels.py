"""What each load-model figure and training anchor IS — one wording, every surface.

The agent design's "Honest estimates" (card 14, gap G5). Four numbers read as more
than they are:

- **CTL, ATL and TSB** are exponentially weighted averages of the athlete's own
  daily load. They describe recent training. Fitness-fatigue models predict an
  individual's performance poorly (Marchal et al. 2025), so none of the three is
  a measure of fitness, fatigue or readiness, and none is a prediction.
- **FTP** is a training anchor. A 20-minute test is reliable but only loosely
  tracks physiological thresholds (Mackey & Horner 2021; Jones et al. 2019), so it
  is not a measured threshold. Critical power, where the data allow it, governs
  severe-domain reasoning (the threshold pipeline's use-case recommendations).
- **CSS** sits at or slightly above lactate steady state (Dekerle et al. 2005), so
  a CSS pace is threshold or just above, not a sustainable steady pace.

Every surface that prints one of these numbers to an agent or the athlete carries
its label from HERE (`training_load`, `training_forecast`, `thresholds`, the
dashboard), so the claim is made once and cannot drift between surfaces.
``tests/traen/test_honest_estimates.py`` holds each surface to it.

Pure strings and one pure function: no imports, so any layer may read it.
"""

from __future__ import annotations

CTL_LABEL = (
    "chronic training load: 42-day weighted average of daily load (PMC convention, "
    "alpha 1/42). A description of recent training, not a measure of fitness and not "
    "a prediction of performance"
)
ATL_LABEL = (
    "acute training load: 7-day weighted average of daily load (PMC convention, "
    "alpha 1/7). A description of the last days' training, not a measure of fatigue"
)
TSB_LABEL = (
    "training stress balance, CTL - ATL: how the last days compare with the longer "
    "average. A description, not a readiness measure and not a prediction of form"
)
FTP_LABEL = (
    "functional threshold power: a training anchor for power targets, not a measured "
    "threshold; it only loosely tracks physiological thresholds. Critical power, "
    "where the data allow it, governs severe-domain reasoning"
)
CSS_LABEL = (
    "critical swim speed: a training anchor that sits at or slightly above lactate "
    "steady state, so CSS pace is threshold or just above, not a steady aerobic pace"
)

#: The Stats chart's TSB bars are coloured by band, at Joe Friel's coaching edges in TSB points
#: (E-S195). The edges are a coach's experience, not validated thresholds (no study validates a TSB
#: band; E-S95), so each band is named by where the last days' load sits against the longer average,
#: never by risk, readiness or form, and only the history is banded: a drafted day carries no flag
#: (``traen.analytics.forecast.models``). Absolute points, not a share of CTL: a percentage band is an
#: acute:chronic ratio band (E-S196). The dashboard alone carries them; ``training_load`` and
#: ``training_forecast`` print no band. Ordered as the chart stacks them, top down: key, range, words.
TSB_BANDS: tuple[tuple[str, str, str], ...] = (
    ("far_below", "Above +25", "load far below average"),
    ("below", "+5 to +25", "load below average"),
    ("near", "\u221210 to +5", "load near average"),
    ("above", "\u221230 to \u221210", "load above average"),
    ("far_above", "Below \u221230", "load far above average"),
)
#: The four edges between the bands, lowest first, in TSB points.
TSB_EDGES: tuple[float, ...] = (-30.0, -10.0, 5.0, 25.0)
TSB_BANDS_NOTE = "TSB's colour edges are Joe Friel's coaching ranges, not tested thresholds"


def tsb_band(tsb: float | None) -> str | None:
    """The band of one day's TSB, on the value the chart prints (one decimal), or None without one.
    An edge belongs to the band nearer zero: -30.0 is above average, +25.0 below it."""
    if tsb is None:
        return None
    value = round(tsb, 1)
    far_above, above, below, far_below = TSB_EDGES
    if value < far_above:
        return "far_above"
    if value < above:
        return "above"
    if value <= below:
        return "near"
    if value <= far_below:
        return "below"
    return "far_below"


#: Keyed as the surfaces key them: the load model's lower-case metric names, and
#: the threshold pipeline's anchor ids (``AnchorId.FTP.value``, ``AnchorId.CSS.value``).
ESTIMATE_LABELS: dict[str, str] = {
    "ctl": CTL_LABEL,
    "atl": ATL_LABEL,
    "tsb": TSB_LABEL,
    "ftp": FTP_LABEL,
    "css": CSS_LABEL,
}

#: The three load-model figures, in the order every load surface prints them.
LOAD_MODEL_KEYS: tuple[str, ...] = ("ctl", "atl", "tsb")
#: The training anchors that carry a label wherever the threshold state is shown.
ANCHOR_LABEL_KEYS: tuple[str, ...] = ("ftp", "css")


def labels_for(keys) -> dict[str, str]:
    """The labels for ``keys`` that have one, in the order given."""
    return {key: ESTIMATE_LABELS[key] for key in keys if key in ESTIMATE_LABELS}
