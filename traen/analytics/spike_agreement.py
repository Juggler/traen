"""Which basis of the running spike agrees with the source's: the measurement that sets the flag's basis
(WORKLOG D229, E-S210; the sport-science pre-review's must 5 to 7).

Frandsen 2025 (E-S07) measured a run's recorded distance against the longest recorded distance of the 30 days
before it. A plan carries minutes, so the audit's flag compares on ``constants.LONG_RUN_SPIKE_BASIS``: the
planned minutes, or the planned run's estimated distance. This reads which of the two agrees with the
source's construct on the runs the athlete planned and then ran. For every run of the year an activity
matched to a stored session (``ActivityResult.planned_session_id``; of several recordings of one session the
longest by minutes), on the athlete's day ``d`` of the run, three readings of the spike, each against the
recorded runs of ``d - 30`` to ``d - 1`` read by the audit's own rule (``audit.baselines.compute_baselines``,
the window ending the day before):

- **(a) minutes**: the planned session's minutes against the window's longest run in minutes;
- **(b) estimated distance**: the planned session's estimate (``forecast.distance.estimate_distance``) on
  what was known on its day, the speed book as of ``d - 1`` and the thresholds of ``d``
  (``zones_view.scoring_horizon``), against the window's longest recorded distance;
- **(c) recorded distance**: the run's own recorded distance against that same longest: the source's.

Each fires above ``LONG_RUN_SPIKE_SMALL`` (1.10), compared unrounded (must 5), each on one basis both sides
(must 6). (a) and (b) are each set against (c): how many runs agree and the four cells, first reading then
recorded (``fire_fire``, ``fire_quiet``, ``quiet_fire``, ``quiet_quiet``); (a) against (c) is set again on
(b)'s runs alone, so the two bases are compared on the same runs. A run no reading can measure is counted
by why, a run with no estimate by the estimator's reason, each estimate by its method, and the runs whose
window held a recording with no distance (their reference may read short). Counts only: no athlete text,
no date, no id. The flag's basis moves to distance only when (b) agrees with (c) at least as often as (a)
does on the same runs (must 7).
"""

from __future__ import annotations

import datetime as dt
from collections import Counter

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from traen.analytics.activity_history import activities_on_days
from traen.analytics.audit.baselines import compute_baselines, recorded_km
from traen.analytics.audit.common import session_minutes
from traen.analytics.audit.constants import LONG_RUN_SPIKE_SMALL
from traen.analytics.forecast.distance import estimate_distance, load_speed_book
from traen.analytics.zones_view import resolver_inputs, scoring_horizon
from traen.db.models import ActivityResult
from traen.enums import SportType
from traen.plan.loader import sessions_by_id
from traen.timezone import athlete_day, athlete_zone

#: The days before a run its reference reads (E-S07's window), the day of the run left out.
WINDOW_DAYS = 30

_CFG = ConfigDict(extra="forbid")


class Agreement(BaseModel):
    """One reading set against the recorded distance's (c): the runs, how many agree, and the four cells,
    the reading first (``fire_quiet``: it fires and (c) does not)."""

    model_config = _CFG
    n: int = 0
    agree: int = 0
    fire_fire: int = 0
    fire_quiet: int = 0
    quiet_fire: int = 0
    quiet_quiet: int = 0

    def add(self, reading: bool, recorded: bool) -> Agreement:
        cell = f"{'fire' if reading else 'quiet'}_{'fire' if recorded else 'quiet'}"
        return self.model_copy(update={"n": self.n + 1, "agree": self.agree + (reading == recorded),
                                       cell: getattr(self, cell) + 1})


class SpikeAgreement(BaseModel):
    """The measurement (the module docstring), for one athlete and year. ``runs``: the runs planned and
    done in the year; ``skipped``: those no reading measured, by why; ``a_vs_c`` the minutes against the
    recorded distance, ``b_vs_c`` the estimate against it, ``a_vs_c_on_b`` the minutes on the estimate's
    runs; ``no_estimate`` the measured runs with no estimate by the estimator's reason; ``methods`` each
    estimate's rungs; ``windows_without_distance`` the measured runs whose window held a recording with no
    distance."""

    model_config = _CFG
    year: int
    threshold: float
    runs: int = 0
    skipped: dict[str, int] = Field(default_factory=dict)
    a_vs_c: Agreement = Field(default_factory=Agreement)
    b_vs_c: Agreement = Field(default_factory=Agreement)
    a_vs_c_on_b: Agreement = Field(default_factory=Agreement)
    no_estimate: dict[str, int] = Field(default_factory=dict)
    methods: dict[str, int] = Field(default_factory=dict)
    windows_without_distance: int = 0


def fires(planned: float, reference: float) -> bool:
    """The spike's warning edge (``constants.LONG_RUN_SPIKE_SMALL``), unrounded: 1.10 is quiet, above fires."""
    return planned / reference > LONG_RUN_SPIKE_SMALL


def spike_agreement(session: Session, *, year: int) -> SpikeAgreement:
    """The measurement of ``year`` (the module docstring), read in the caller's athlete scope. Reads only."""
    zone = athlete_zone()
    first, last = dt.date(year, 1, 1), dt.date(year, 12, 31)
    history = [a for a in activities_on_days(session, first - dt.timedelta(days=WINDOW_DAYS), last)
               if a.sport_type is SportType.RUN]
    matched: dict[str, ActivityResult] = {}
    extra = 0
    for a in history:
        if not a.planned_session_id or athlete_day(a.started_at, zone) < first:
            continue
        held = matched.get(a.planned_session_id)
        if held is not None:
            extra += 1
            if float(a.duration_minutes or 0) <= float(held.duration_minutes or 0):
                continue
        matched[a.planned_session_id] = a
    planned = sessions_by_id(session, matched)

    out = SpikeAgreement(year=year, threshold=LONG_RUN_SPIKE_SMALL, runs=len(matched))
    skipped: Counter[str] = Counter({"extra recording of a session": extra} if extra else {})
    no_estimate: Counter[str] = Counter()
    methods: Counter[str] = Counter()
    for sid, run in sorted(matched.items(), key=lambda kv: kv[1].started_at):
        if sid not in planned:
            skipped["no stored session"] += 1
            continue
        plan = planned[sid][1]
        day = athlete_day(run.started_at, zone)
        base = compute_baselines(history, end_date=day - dt.timedelta(days=1), sports=["run"], zone=zone).get("run")
        km = recorded_km(run)
        if base is None or not base.longest_minutes_30d:
            skipped["no run in the 30 days before"] += 1
            continue
        if km is None:
            skipped["no recorded distance"] += 1
            continue
        if base.distance_30d.km is None:
            skipped["no recorded distance in the 30 days before"] += 1
            continue
        minutes = session_minutes(plan)
        if minutes <= 0:
            skipped["no planned minutes"] += 1
            continue
        reference = base.distance_30d
        recorded = fires(km, reference.km)
        by_minutes = fires(minutes, base.longest_minutes_30d)
        out.a_vs_c = out.a_vs_c.add(by_minutes, recorded)
        if reference.without_distance:
            out.windows_without_distance += 1
        profile, zone_sets = resolver_inputs(session, as_of=scoring_horizon(day))
        book = load_speed_book(session, as_of=day - dt.timedelta(days=1), profile=profile, zone_sets=zone_sets)
        estimate = estimate_distance(plan, book, profile, zone_sets)
        if estimate is None or estimate.metres is None:
            no_estimate[estimate.missing if estimate is not None and estimate.missing else "none"] += 1
            continue
        methods[estimate.method] += 1
        out.b_vs_c = out.b_vs_c.add(fires(estimate.metres / 1000.0, reference.km), recorded)
        out.a_vs_c_on_b = out.a_vs_c_on_b.add(by_minutes, recorded)
    out.skipped = dict(skipped.most_common())
    out.no_estimate = dict(no_estimate.most_common())
    out.methods = dict(methods.most_common())
    return out
