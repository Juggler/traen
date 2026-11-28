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

Pure strings: no imports, so any layer may read it.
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
