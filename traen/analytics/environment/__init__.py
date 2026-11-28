"""The observed environment of a training effort (gap 13).

PURE. No session, no ORM, no clock, no plan write — enforced transitively by
``check_environment_purity``. Everything here is a function of values somebody
else read.

**This package ships no constant** — no physiological threshold, no engineering
placeholder, no reporting cutoff. It describes the conditions an effort was
performed in and never adjusts, corrects, weights or explains anything with
them. Not because the effect is small: this archive cannot identify it
(``resolve.py`` says why).
"""

from traen.analytics.environment.models import (
    ConditionsState,
    ObservedConditions,
    SeriesConditions,
)
from traen.analytics.environment.resolve import (
    NOT_OUTDOOR_TYPE_KEYS,
    conditions_from_rows,
    resolve_activity_conditions,
    summarise_series_conditions,
)

__all__ = [
    "NOT_OUTDOOR_TYPE_KEYS",
    "ConditionsState",
    "ObservedConditions",
    "SeriesConditions",
    "conditions_from_rows",
    "resolve_activity_conditions",
    "summarise_series_conditions",
]
