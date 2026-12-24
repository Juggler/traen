"""The intensity card (``int.weekly``): minutes per week easy, moderate and hard, by time in zone.

Time in zone is ``zone_minutes``' computation (``accumulate_zone_minutes`` and ``intensity_share``,
banded on ``traen.analytics.intensity_bands``, the plan audit's one three-zone table), run week by
week on the activities the snapshot already holds. A week is the athlete's (BH-61): on UTC days a
session in the first local hours of a Monday counted in the week before.

Time the bands cannot read is counted as unread, never dropped: minutes in no band and sessions
with no zones on the basis shown. All pools runs and rides, and its sentence says so: swims carry no
zones, so their time and strength's are left out rather than named as unread on every week.

Heart rate lags in short hard intervals, and the HR basis under-reads them (Sylta et al. 2014). The
card says what it measured rather than correcting for it.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from pydantic import BaseModel, ConfigDict

from traen.analytics.intensity_bands import hr_band, power_band
from traen.db.models import ActivityResult
from traen.pages.dashboard._card import RECENT_WEEKS, chip_view
from traen.pages.dashboard._range import WEEKS, longest, offered, range_row, week_starts
from traen.pages.dashboard._text import duration_text, no_data
from traen.pages.dashboard.stats_context import StatsContext
from traen.pages.dashboard.zone_minutes import accumulate_zone_minutes, intensity_share
from traen.plan.dates import monday_of
from traen.schemas.dashboard import CardOption, IntensityWeeksPlot, ViewPayload
from traen.schemas.strap_hr import strap_hr_of

#: The range it opens on: its 26 weeks.
_DEFAULT_RANGE = "6m"
#: The sports with zones to read, each with its chip, and All's own.
_ZONED = ("run", "bike")
_CHIPS = (("all", "All"), ("run", "Run"), ("bike", "Bike"))
#: What a chip holds, as its sentence names it when there is none.
_NONE_RECORDED = {"all": "No runs or rides", "run": "No runs", "bike": "No rides"}


class _Tally(BaseModel):
    """Minutes in the three domains, and the minutes no band could read."""

    model_config = ConfigDict(extra="forbid")
    low: float = 0.0
    moderate: float = 0.0
    high: float = 0.0
    unread: float = 0.0

    def merged(self, other: _Tally) -> _Tally:
        return _Tally(low=self.low + other.low, moderate=self.moderate + other.moderate,
                      high=self.high + other.high, unread=self.unread + other.unread)

    @property
    def read(self) -> float:
        return self.low + self.moderate + self.high

    @property
    def total(self) -> float:
        return self.read + self.unread


def _time_in_zone(activities: list[ActivityResult]) -> _Tally:
    """One sport's activities over one period: power where it covers most of the time, HR
    otherwise, never blended. No zones at all on either basis (a strap left at home): the time is
    named as unread."""
    hr_minutes: dict[str, float] = {}
    power_minutes: dict[str, float] = {}
    hr_sessions = power_sessions = 0
    # Minutes; "missing": no zones on that basis, a run's minutes its strap did not measure well among them.
    duration = hr_missing = power_missing = 0.0
    for a in activities:
        minutes = float(a.duration_minutes or 0)
        duration += minutes
        if accumulate_zone_minutes(hr_minutes, a.zone_distribution) > 0:
            hr_sessions += 1
            if (strap := strap_hr_of(a.strap_hr)) is not None:
                hr_missing += strap.unmeasured_min
        else:
            hr_missing += minutes
        if accumulate_zone_minutes(power_minutes, a.power_zone_distribution) > 0:
            power_sessions += 1
        else:
            power_missing += minutes
    share = intensity_share(hr_minutes, basis="hr", sessions=hr_sessions, band_of=hr_band)
    missing = hr_missing
    power = intensity_share(power_minutes, basis="power", sessions=power_sessions, band_of=power_band)
    if power is not None and power.classified_minutes >= 0.5 * duration:
        share, missing = power, power_missing
    if share is None:
        return _Tally(unread=duration)
    return _Tally(
        low=share.easy * share.classified_minutes,
        moderate=share.moderate * share.classified_minutes,
        high=share.hard * share.classified_minutes,
        # Unread: minutes the bands cannot read, and sessions with no zones on this basis.
        unread=share.unclassified_minutes + missing,
    )


def whole_percents(fractions: list[float]) -> list[int]:
    """Whole percents that sum to 100 (largest remainder): rounding each share on its
    own reads 75/17/7 or 34/33/34 for a split that is all of the time."""
    raw = [100 * f for f in fractions]
    out = [int(r) for r in raw]
    by_remainder = sorted(range(len(raw)), key=lambda i: raw[i] - out[i], reverse=True)
    for i in by_remainder[: max(0, 100 - sum(out))]:
        out[i] += 1
    return out


def _option(key: str, plot: IntensityWeeksPlot, tallies: list[_Tally]) -> CardOption:
    """The number and the sentence read the last whole weeks: ``tallies`` holds them. They are the
    same at every range, which reaches only the bars further back."""
    chips = {"sport": key}
    recent = _Tally()
    for tally in tallies:
        recent = recent.merged(tally)
    if recent.total <= 0:
        return CardOption(key=key, chips=chips, plot=plot,
                          takeaway=f"{_NONE_RECORDED[key]} in the last {RECENT_WEEKS} whole weeks.")
    unread = f"{duration_text(recent.unread)} with no zone data"
    if recent.read <= 0:
        return CardOption(key=key, chips=chips, plot=plot,
                          takeaway=f"No zones in the last {RECENT_WEEKS} whole weeks, {unread}.")
    easy, moderate, hard = whole_percents([recent.low / recent.read, recent.moderate / recent.read,
                                           recent.high / recent.read])
    clauses = [f"{moderate}% moderate and {hard}% hard"]
    if recent.unread >= 0.5:
        clauses.append(unread)
    if key == "all":
        clauses.append("runs and rides only")
    return CardOption(
        key=key, chips=chips, value=str(easy), unit="%", caption=f"Easy, the last {RECENT_WEEKS} whole weeks",
        takeaway=", ".join(clauses) + ".", plot=plot,
    )


def build_intensity_view(acts: list[ActivityResult], ctx: StatsContext) -> ViewPayload:
    as_of = ctx.today
    this_monday = monday_of(as_of)
    days = [(a, ctx.day_of(a)) for a in acts if a.sport_type.value in _ZONED]
    starts = week_starts(this_monday)
    keys = offered(starts, _DEFAULT_RANGE, min((day for _a, day in days), default=None))
    span = WEEKS[longest(keys, _DEFAULT_RANGE)]
    mondays = [this_monday - dt.timedelta(weeks=span - 1 - i) for i in range(span)]
    wanted = set(mondays)
    recent_mondays = set(mondays[-1 - RECENT_WEEKS:-1])  # the whole weeks: not this one

    by_week: dict[tuple[str, dt.date], list[ActivityResult]] = defaultdict(list)
    for a, day in days:
        week = monday_of(day)
        if week in wanted:
            by_week[a.sport_type.value, week].append(a)

    sport_tallies = {
        sport: {week: _time_in_zone(by_week[sport, week]) for week in mondays} for sport in _ZONED
    }
    tallies = {
        "all": {week: sport_tallies["run"][week].merged(sport_tallies["bike"][week]) for week in mondays},
        **sport_tallies,
    }

    options: list[CardOption] = []
    for key, _label in _CHIPS:
        chip = tallies[key]
        if not any(tally.total > 0 for tally in chip.values()):
            continue  # a chip with no data at all is left out
        plot = IntensityWeeksPlot(
            today=as_of, start=mondays[0],
            low=[round(chip[week].low, 1) for week in mondays],
            moderate=[round(chip[week].moderate, 1) for week in mondays],
            high=[round(chip[week].high, 1) for week in mondays],
            unread=[round(chip[week].unread, 1) for week in mondays],
        )
        options.append(_option(key, plot, [chip[w] for w in sorted(recent_mondays)]))
    return chip_view(
        options, [("sport", "Sport", list(_CHIPS))], empty=no_data("zone"),
        ranges=range_row(starts, keys), default_range=_DEFAULT_RANGE if keys else None,
    )
