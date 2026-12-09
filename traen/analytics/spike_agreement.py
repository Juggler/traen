"""Which basis of the running spike agrees with the source's: the measurement that sets the flag's basis
(WORKLOG D229, E-S210; the sport-science pre-review's must 5 to 7, its post-review's must 1 and should 8).

Frandsen 2025 (E-S07) measured a run's recorded distance against the longest recorded distance of the 30 days
before it. A plan carries minutes, so the audit's flag compares on ``constants.LONG_RUN_SPIKE_BASIS``: the
planned minutes, or the planned run's estimated distance. This reads which of the two agrees with the
source's construct on the runs the athlete planned and then ran. For every session of the year an activity
matched (``ActivityResult.planned_session_id``), on the athlete's day ``d`` of its run, three readings of the
spike, each against the recorded runs of ``d - 30`` to ``d - 1`` read by the audit's own rule
(``audit.baselines.compute_baselines``, the window ending the day before):

- **(a) minutes**: the planned session's minutes against the window's longest run in minutes;
- **(b) estimated distance**: the planned session's estimate (``forecast.distance.estimate_distance``) on
  what was known on its day, the speed book as of ``d - 1`` and the thresholds of ``d``
  (``zones_view.scoring_horizon``), against the window's longest recorded distance;
- **(c) recorded distance**: the run's own recorded distance against that same longest: the source's.

Each fires above ``LONG_RUN_SPIKE_SMALL`` (1.10), compared unrounded (must 5), each on one basis both sides
(must 6). On every run measured and again on the week's longest planned run alone (``ramp.longest_run``, the
run the flag by minutes names), :class:`Readings`: how many times (c) fired, and (a) and (b) each set
against (c), the runs that agree and the four cells, first reading then recorded (``fire_fire``,
``fire_quiet``, ``quiet_fire``, ``quiet_quiet``); (a) against (c) is set again on (b)'s runs alone, so the two
bases are compared on the same runs. **The switch rule** (:func:`switch_basis`, on every run measured):
distance only when (b) agrees with (c) at least as often as (a) does on (b)'s runs and misses no more of
(c)'s spikes (``quiet_fire``), on at least one run; the command reports the basis the rule picks and never
sets ``LONG_RUN_SPIKE_BASIS``, which changes with its own decision.

**Runs not measured**, counted: a session done as more than one recording (``split_runs``; the source merged
sessions under 15 min apart, traen merges none, so a split session has no one recorded distance); a session
first written after its run started (its plan was not known on the day); and, by why, a run no reading can
measure. A run with no estimate is counted by the estimator's reason, each estimate by its method, and the runs
whose window held a recording with no distance (their reference may read short). Counts only: no athlete text,
no date, no id.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.activity_history import activities_on_days
from traen.analytics.audit.baselines import compute_baselines, recorded_km
from traen.analytics.audit.common import session_minutes
from traen.analytics.audit.constants import LONG_RUN_SPIKE_SMALL, SpikeBasis
from traen.analytics.audit.ramp import longest_run
from traen.analytics.forecast.distance import estimate_distance, load_speed_book
from traen.analytics.zones_view import resolver_inputs, scoring_horizon
from traen.db.coach_models import PlanRevision
from traen.db.models import ActivityResult
from traen.enums import SportType
from traen.plan.loader import weeks_holding
from traen.timezone import athlete_day, athlete_zone, naive_utc

#: The days before a run its reference reads (E-S07's window), the day of the run left out.
WINDOW_DAYS = 30
#: What the measurement merges: nothing (the module docstring).
MERGES = ("none: Frandsen 2025 merged sessions under 15 min apart, traen merges none; a session done as more than "
          "one recording is counted in split_runs and not measured")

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


class Readings(BaseModel):
    """The three readings on one set of runs: how often (c) fired (``c_spikes``, of ``a_vs_c.n``), (a) and (b)
    each against (c), and (a) against (c) on (b)'s runs."""

    model_config = _CFG
    c_spikes: int = 0
    a_vs_c: Agreement = Field(default_factory=Agreement)
    b_vs_c: Agreement = Field(default_factory=Agreement)
    a_vs_c_on_b: Agreement = Field(default_factory=Agreement)


class SwitchRule(BaseModel):
    """The switch rule's comparison on every run measured (:func:`switch_basis`): (b)'s agreement and misses
    against (a)'s on (b)'s runs, and the basis it picks."""

    model_config = _CFG
    b_agree: int
    a_agree_on_b: int
    b_missed: int
    a_missed_on_b: int
    basis: SpikeBasis


class SpikeAgreement(BaseModel):
    """The measurement (the module docstring), for one athlete and year. ``runs``: the sessions of the year an
    activity matched; ``split_runs`` those done as more than one recording; ``skipped`` the others no reading
    measured, by why; ``all_runs`` and ``longest_runs`` the readings (:class:`Readings`) on every run measured
    and on the week's longest planned run alone; ``rule`` the switch rule on ``all_runs``; ``no_estimate`` the
    measured runs with no estimate by the estimator's reason; ``methods`` each estimate's rungs;
    ``windows_without_distance`` the measured runs whose window held a recording with no distance."""

    model_config = _CFG
    year: int
    threshold: float
    merges: str = MERGES
    runs: int = 0
    split_runs: int = 0
    skipped: dict[str, int] = Field(default_factory=dict)
    all_runs: Readings = Field(default_factory=Readings)
    longest_runs: Readings = Field(default_factory=Readings)
    rule: SwitchRule | None = None
    no_estimate: dict[str, int] = Field(default_factory=dict)
    methods: dict[str, int] = Field(default_factory=dict)
    windows_without_distance: int = 0


def fires(planned: float, reference: float) -> bool:
    """The spike's warning edge (``constants.LONG_RUN_SPIKE_SMALL``), unrounded: 1.10 is quiet, above fires."""
    return planned / reference > LONG_RUN_SPIKE_SMALL


def switch_basis(readings: Readings) -> SwitchRule:
    """The flag's switch rule (WORKLOG D229, E-S210): ``distance`` only when (b) was read on at least one run,
    agrees with (c) at least as often as (a) does on (b)'s runs, and misses no more of (c)'s spikes; else
    ``minutes``."""
    b, a = readings.b_vs_c, readings.a_vs_c_on_b
    basis: SpikeBasis = "distance" if b.n and b.agree >= a.agree and b.quiet_fire <= a.quiet_fire else "minutes"
    return SwitchRule(b_agree=b.agree, a_agree_on_b=a.agree, b_missed=b.quiet_fire, a_missed_on_b=a.quiet_fire,
                      basis=basis)


def _add(readings: Readings, by_minutes: bool, recorded: bool, by_estimate: bool | None) -> Readings:
    """``readings`` with one more run measured; ``by_estimate`` None for a run with no estimate."""
    update = {"c_spikes": readings.c_spikes + recorded, "a_vs_c": readings.a_vs_c.add(by_minutes, recorded)}
    if by_estimate is not None:
        update |= {"b_vs_c": readings.b_vs_c.add(by_estimate, recorded),
                   "a_vs_c_on_b": readings.a_vs_c_on_b.add(by_minutes, recorded)}
    return readings.model_copy(update=update)


def _first_written(session: Session, ids: Iterable[str]) -> dict[str, dt.datetime]:
    """Each session's first revision, a naive-UTC instant (``PlanRevision.ts``, text with its offset)."""
    out: dict[str, dt.datetime] = {}
    rows = session.execute(select(PlanRevision.entity_id, PlanRevision.ts).where(
        PlanRevision.entity_kind == "session", PlanRevision.entity_id.in_(list(ids))))
    for sid, ts in rows:
        at = naive_utc(dt.datetime.fromisoformat(ts))
        out[sid] = min(out.get(sid, at), at)
    return out


def spike_agreement(session: Session, *, year: int) -> SpikeAgreement:
    """The measurement of ``year`` (the module docstring), read in the caller's athlete scope. Reads only."""
    zone = athlete_zone()
    first, last = dt.date(year, 1, 1), dt.date(year, 12, 31)
    history = [a for a in activities_on_days(session, first - dt.timedelta(days=WINDOW_DAYS), last)
               if a.sport_type is SportType.RUN]
    recordings: dict[str, list[ActivityResult]] = {}
    for a in history:
        if a.planned_session_id and athlete_day(a.started_at, zone) >= first:
            recordings.setdefault(a.planned_session_id, []).append(a)
    weeks = weeks_holding(session, recordings)
    planned = {s.id: s for week in weeks for s in week.sessions if s.id in recordings}
    longest = {run[0].id for week in weeks if (run := longest_run(week)) is not None}
    written = _first_written(session, planned)

    out = SpikeAgreement(year=year, threshold=LONG_RUN_SPIKE_SMALL, runs=len(recordings))
    split = 0
    skipped: Counter[str] = Counter()
    no_estimate: Counter[str] = Counter()
    methods: Counter[str] = Counter()
    for sid, runs in sorted(recordings.items(), key=lambda kv: kv[1][0].started_at):
        if len(runs) > 1:
            split += 1
            continue
        (run,) = runs
        if sid not in planned:
            skipped["no stored session"] += 1
            continue
        if sid in written and written[sid] > naive_utc(run.started_at):
            skipped["first written after the run started"] += 1
            continue
        plan = planned[sid]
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
        if reference.without_distance:
            out.windows_without_distance += 1
        profile, zone_sets = resolver_inputs(session, as_of=scoring_horizon(day))
        book = load_speed_book(session, as_of=day - dt.timedelta(days=1), profile=profile, zone_sets=zone_sets)
        estimate = estimate_distance(plan, book, profile, zone_sets)
        by_estimate = None
        if estimate is None or estimate.metres is None:
            no_estimate[estimate.missing if estimate is not None and estimate.missing else "none"] += 1
        else:
            methods[estimate.method] += 1
            by_estimate = fires(estimate.metres / 1000.0, reference.km)
        out.all_runs = _add(out.all_runs, by_minutes, recorded, by_estimate)
        if sid in longest:
            out.longest_runs = _add(out.longest_runs, by_minutes, recorded, by_estimate)
    out.split_runs = split
    out.skipped = dict(skipped.most_common())
    out.rule = switch_basis(out.all_runs)
    out.no_estimate = dict(no_estimate.most_common())
    out.methods = dict(methods.most_common())
    return out
