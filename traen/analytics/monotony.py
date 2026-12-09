"""Foster's monotony and strain: the one rule every weekly read applies (E-S136).

Its own module, apart from the load model (``traen.analytics.load``), so the plan audit reads
it without importing the CTL and ATL curves, whose quotient is an acute:chronic ratio
(``audit-no-acwr``).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from statistics import mean, pstdev


def monotony_strain(daily_loads: Sequence[float]) -> tuple[float | None, float | None]:
    """Foster's monotony and strain over one week's daily loads, rest days as 0 (E-S136): the
    mean daily load ÷ its population SD, and the week's load × that monotony. Weekly
    descriptors with no validated risk threshold.

    THE one rule, executed and planned: the load rows (``load.get_load_history``), the
    overview's weeks (``overview.prepare.period_totals``) and the audit's planned week
    (``audit.recovery``) all read it. Both are unrounded, strain on the unrounded monotony
    (Foster rounds nothing in between; rounding the monotony to 0.1 first moved strain by up to
    0.05 ÷ monotony, either way: 5 % at 1.0, about 8 % at 0.6): a reader rounds only what it
    shows. (None, None) for fewer than two days or days
    that do not differ (SD 0)."""
    if len(daily_loads) < 2:
        return None, None
    sd = pstdev(daily_loads)
    if sd == 0:
        return None, None
    monotony = mean(daily_loads) / sd
    return monotony, sum(daily_loads) * monotony


def week_ended(week_end: dt.date, today: dt.date) -> bool:
    """Whether a week has monotony and strain: it ended before ``today``, the athlete's. The week
    holding today is still running, on its Sunday too, since the day is not over, and its days to
    come are neither rest nor training: none for it (WORKLOG D176). THE one rule:
    ``training_load``'s week rows (``load._week_day_loads``) and ``athlete_overview``'s weekly
    table (``overview.sections_training.weekly``) read it."""
    return week_end < today
