"""Pydantic models for the training-dashboard snapshot.

Contract between ``GET /api/snapshot`` and the Svelte Stats
screen. The snapshot is a map of view id -> :class:`ViewPayload`: one card, with a list of
options. A card's chips choose along at most two rows (:class:`ChipRow`: a sport, a measure, a
threshold), and an option is one choice on every row: it carries everything that changes with it,
the big number, the sentence under it and the one plot. A view with no rows has one option and
draws no chips; a view with nothing yet is one option with no plot, whose sentence says why.

A card with a range row (3m, 6m, 1y, 2y: :class:`RangeChip`) carries each option's plot once, at
its longest range, and the client draws the part that starts where the chosen range does. The
number and sentence of every range are written here (``CardOption.by_range``), never on the client
(D27). A range the data does not reach is left out, and a row of fewer than two is not drawn.

Each plot carries the numbers a chart needs, not the chart: the SVG kit decides geometry. Long
series are columns from a start (``WeekBarsPlot``, ``TrendPlot``, ``LoadSeries``) rather than an
object per point, so ten years of history stay a few hundred kilobytes. The horizon rule is in the
data, not the renderer: a week has numbers only where they exist (done for past and current weeks,
planned for drafted ones), so no chart can extrapolate. No chart reads the season plan: its
blocks, races, targets and exit criteria are on none (``confined-names``); the plan above the
sessions is the Plan screen's payload (``PlanScreenPayload``), read from the plan store.

Bump `schema_version` on any breaking change.
"""
from __future__ import annotations

import calendar as _calendar
import datetime as _dt
from collections.abc import Callable, Sequence
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from traen.enums import SportName, SportWord
from traen.schemas.activity_detail import ActivityDetailPayload
from traen.schemas.fuelling import FuellingPlan
from traen.schemas.key_part import KeyPartFacts
from traen.schemas.own_week import DayOutside
from traen.schemas.plan_items import GoalType, ProfileType, ScheduleType
from traen.schemas.plan_vocabulary import KEY_SESSION_RULE
from traen.schemas.shoes import PlannedShoe, ShoesCard
from traen.schemas.strength import StrengthExecutionSummary, StrengthSetComparison, StrengthSetStart


class PlotKind(StrEnum):
    WEEK_BARS = "week_bars"
    LOAD_TRAJECTORY = "load_trajectory"
    INTENSITY_WEEKS = "intensity_weeks"
    HEATMAP = "heatmap"
    YEAR_OVER_YEAR = "year_over_year"
    THRESHOLD_STEPS = "threshold_steps"
    BEST_CURVE = "best_curve"
    TREND = "trend"
    BESTS = "bests"
    YEAR_BARS = "year_bars"
    MONTH_GRID = "month_grid"
    ILLNESSES = "illnesses"
    MONTH_RUNNING = "month_running"
    AI_CURVE = "ai_curve"
    AI_ZONES = "ai_zones"


#: A card's ranges, shortest first: the range row's chips, labelled as their keys.
RangeKey = Literal["3m", "6m", "1y", "2y"]

WeekState = Literal["past", "current", "drafted"]


class WeekBar(BaseModel):
    """One week on a done-and-planned axis, as :meth:`WeekBarsPlot.bars` reads it back (not on the
    wire). ``planned`` is the week's WHOLE expected value, drawn as an outline behind ``done``."""

    model_config = ConfigDict(extra="forbid")
    start: date
    state: WeekState
    done: float | None = None
    planned: float | None = None


class WeekSession(BaseModel):
    """The one session a long-sessions bar stands for, which a tap on the bar opens: a planned
    session by its id (the session page) or a done activity by its key (the activity page)."""

    model_config = ConfigDict(extra="forbid")
    session_id: str | None = None
    activity_key: str | None = None

    @model_validator(mode="after")
    def _one(self) -> Self:
        if (self.session_id is None) == (self.activity_key is None):
            raise ValueError("a week's session is a planned session or a done activity, one of the two")
        return self


class WeekBarsPlot(BaseModel):
    """Weeks from ``start`` (a Monday), one value each in ``done`` and ``planned``: the week at
    ``current`` holds today, the ones before it are past and the ones after it drafted. The load,
    hours, distance and long-session cards leave ``planned`` None on a past week, so the past is
    solid only; ``done`` is None on a drafted week, which has not happened. A distance has no
    planned value at all: a plan states one for only some sessions.

    A tap on a bar opens what it stands for: the session in ``sessions`` where the plot has them
    (Long sessions; None for a week with none), else its week on the Calendar."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal[PlotKind.WEEK_BARS] = PlotKind.WEEK_BARS
    unit: str  # "TSS" · "h" · "km" · "sessions" · "min"
    today: date
    start: date
    current: int
    done: list[float | None] = Field(default_factory=list)
    planned: list[float | None] = Field(default_factory=list)
    sessions: list[WeekSession | None] | None = None

    def bars(self, since: int = 0) -> list[WeekBar]:
        """The weeks as rows from the ``since``-th on, for a builder's sentence: the plot's own
        values, so built as they are (``model_construct``), not validated again."""
        def state(i: int) -> WeekState:
            return "past" if i < self.current else "current" if i == self.current else "drafted"

        first = max(0, since)
        return [
            WeekBar.model_construct(start=self.start + _dt.timedelta(weeks=i), state=state(i), done=d, planned=p)
            for i, (d, p) in enumerate(zip(self.done, self.planned, strict=True))
            if i >= first
        ]


class LoadDay(BaseModel):
    """One day of CTL, ATL and TSB, as :meth:`LoadSeries.of` takes it (not on the wire)."""

    model_config = ConfigDict(extra="forbid")
    date: date
    ctl: float | None = None
    atl: float | None = None
    tsb: float | None = None


class LoadSeries(BaseModel):
    """CTL, ATL and TSB by the day from ``start``; empty with no ``start``. ``band`` is each day's TSB
    band (``estimate_labels.tsb_band``, which the page hands in: the schemas import no analytics), on
    the history only: a drafted day's is never sent."""

    model_config = ConfigDict(extra="forbid")
    start: date | None = None
    ctl: list[float | None] = Field(default_factory=list)
    atl: list[float | None] = Field(default_factory=list)
    tsb: list[float | None] = Field(default_factory=list)
    band: list[str | None] = Field(default_factory=list)

    @classmethod
    def of(cls, days: Sequence[Any], *, band_of: Callable[[float | None], str | None] | None = None) -> LoadSeries:
        """The columns of consecutive days, each with its ``date``, ``ctl``, ``atl`` and ``tsb``: a
        :class:`LoadDay`, or a load curve's own point, read as it is. ``band_of`` names each day's TSB
        band, for the history."""
        if not days:
            return cls()
        return cls(start=days[0].date, ctl=[d.ctl for d in days], atl=[d.atl for d in days],
                   tsb=[d.tsb for d in days], band=[band_of(d.tsb) for d in days] if band_of else [])


class TsbBandView(BaseModel):
    """One band of the load chart's TSB bars (``estimate_labels.TSB_BANDS``): its key, its range in
    TSB points, and where the last days' load sits against the longer average."""

    model_config = ConfigDict(extra="forbid")
    key: str
    range: str
    words: str


class LoadTrajectoryPlot(BaseModel):
    """CTL, ATL and TSB by the day. ``past`` runs from ``start`` to today, the card's longest range.
    ``ahead`` is the forecast's own day loop from today to the last drafted Sunday, opening on today's
    own state: where ``past`` ends, or that plus a session still due today. Empty when nothing is
    drafted. Schema 5 sent both as lists of days, named ``history`` and ``projection``: names schema 5
    never used leave its client (an open tab that kept its bundle through a deploy) nothing to read and
    an empty plot to draw, where it would throw on a series it took for days (WP24)."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal[PlotKind.LOAD_TRAJECTORY] = PlotKind.LOAD_TRAJECTORY
    start: date
    end: date
    today: date
    past: LoadSeries = Field(default_factory=LoadSeries)
    ahead: LoadSeries = Field(default_factory=LoadSeries)
    #: What CTL/ATL/TSB ARE (``traen.analytics.estimate_labels``, G5 card 14).
    labels: dict[str, str] = Field(default_factory=dict)
    #: The TSB bars' bands, top down, as ``past.band`` names them (E-S195).
    bands: list[TsbBandView] = Field(default_factory=list)
    #: The edges between those bands, lowest first, in TSB points: the key's ticks.
    edges: list[float] = Field(default_factory=list)


class IntensityWeeksPlot(BaseModel):
    """Weeks from ``start`` (a Monday) through the current one, the last: minutes in each domain."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal[PlotKind.INTENSITY_WEEKS] = PlotKind.INTENSITY_WEEKS
    unit: Literal["min"] = "min"
    today: date
    start: date
    low: list[float] = Field(default_factory=list)
    moderate: list[float] = Field(default_factory=list)
    high: list[float] = Field(default_factory=list)
    #: The minutes with no zone data (``DESIGN.md``'s chart rule 10: unread time is named, never dropped).
    unread: list[float] = Field(default_factory=list)


#: What a day on the consistency calendar was, by the rule in ``traen.pages.dashboard.consistency``.
DayKind = Literal["training", "ill", "missed", "planned", "rest"]


class HeatmapCell(BaseModel):
    """One calendar day in a consistency heatmap."""

    model_config = ConfigDict(extra="forbid")
    date: str  # ISO date string e.g. "2026-06-15"
    value: float | None = None  # summed load_score that day; None when no activity started on it
    #: The day's kind; None when nothing was done and no plan reaches the day, or its week's plan
    #: could not be summed up (not planned).
    kind: DayKind | None = None
    #: The day's planned sessions no activity completed: missed before today, still to do today.
    undone: int = 0


class HeatmapPlot(BaseModel):
    """GitHub-contributions-style calendar heatmap payload."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal[PlotKind.HEATMAP] = PlotKind.HEATMAP
    cells: list[HeatmapCell] = Field(default_factory=list)
    unit: str | None = None   # e.g. "load"
    vmax: float | None = None  # max value for renderer color scaling; None → renderer self-scales


class YearLine(BaseModel):
    """One calendar year's value at the end of each 7-day slot of the year (slot 0 is 1–7 January):
    a running total of hours, kilometres or TSS, or the CTL on the slot's last day. The current year
    stops at today (None after); a CTL is None where the history holds none yet. Schema 6 named the
    values ``cumulative``."""

    model_config = ConfigDict(extra="forbid")
    year: int
    current: bool = False
    values: list[float | None] = Field(default_factory=list)


class YearOverYearPlot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal[PlotKind.YEAR_OVER_YEAR] = PlotKind.YEAR_OVER_YEAR
    unit: Literal["h", "km", "TSS", "CTL"] = "h"
    today: date
    slot_today: int
    years: list[YearLine] = Field(default_factory=list)
    #: The current year continued through the drafted weeks on the same slots, from today's value: by
    #: their planned hours or load (sessions and commitments), or by the forecast's CTL; None where
    #: nothing is drafted. A distance has none: a plan states one for only some sessions.
    drafted: list[float | None] = Field(default_factory=list)


class YearBar(BaseModel):
    """One calendar year's total. ``estimated`` is the part of a load measured by nothing: the flat
    per-hour fallback (``load_basis`` duration, as ``load_basis_mix`` splits it), drawn apart; it is
    0 for hours and distance. The current year is ``partial`` (so far), and ``planned`` is what its
    drafted weeks add after today, outlined."""

    model_config = ConfigDict(extra="forbid")
    year: int
    done: float
    estimated: float = 0.0
    partial: bool = False
    planned: float | None = None


class YearBarsPlot(BaseModel):
    """A bar per calendar year, from the first year with an activity to this one."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal[PlotKind.YEAR_BARS] = PlotKind.YEAR_BARS
    unit: Literal["h", "km", "TSS"]
    today: date
    years: list[YearBar] = Field(default_factory=list)


class MonthRow(BaseModel):
    """One calendar year's twelve months, January first: a month that has not begun is None. For a
    load, ``estimated`` is each month's part on a flat per-hour rate (see :class:`YearBar`)."""

    model_config = ConfigDict(extra="forbid")
    year: int
    months: list[float | None] = Field(default_factory=list)
    estimated: list[float | None] | None = None


class MonthGridPlot(BaseModel):
    """Years by months, each cell the month's total, shaded by it. The month holding today is
    partial (``today``), and the months after it are empty."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal[PlotKind.MONTH_GRID] = PlotKind.MONTH_GRID
    unit: Literal["h", "km", "TSS"]
    today: date
    rows: list[MonthRow] = Field(default_factory=list)


class ThresholdStep(BaseModel):
    """What the selection pipeline selected from this day until the next step. The
    pipeline is replayed on the days its evidence changed, and today — never
    hand-computed (the thresholds-only-via-the-pipeline invariant)."""

    model_config = ConfigDict(extra="forbid")
    date: date
    value: float | None = None  # None: no usable anchor that day
    status: str  # authoritative · provisional · withheld · unsupported
    source_type: str | None = None
    source_date: date | None = None


class ThresholdStepsPlot(BaseModel):
    """One threshold's step line. Values are in ``unit``: watts, or a speed in m/s the chart writes
    as a pace, per kilometre for a run and per 100 m for a swim."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal[PlotKind.THRESHOLD_STEPS] = PlotKind.THRESHOLD_STEPS
    start: date
    end: date
    today: date
    sport: SportWord
    unit: Literal["W", "m/s"]
    steps: list[ThresholdStep] = Field(default_factory=list)


class EffortPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    anchor: str  # "20min" · "5km"
    x: float  # seconds (bike) or metres (run): the curve's log axis
    value: float  # W, or m/s for a run
    date: date
    activity_key: str | None = None  # the provider id the activity page opens by


class EffortCurve(BaseModel):
    """One period's best efforts: a range's (``3m``…``2y``, the card's range row), or all time."""

    model_config = ConfigDict(extra="forbid")
    period: Literal["3m", "6m", "1y", "2y", "all"]
    label: str
    start: date | None = None
    end: date | None = None
    points: list[EffortPoint] = Field(default_factory=list)


class EstimatePoint(BaseModel):
    """What the athlete could hold all out now, an estimate with the range a result should land in."""

    model_config = ConfigDict(extra="forbid")
    anchor: str
    x: float
    value: float
    low: float
    high: float


class BestCurvePlot(BaseModel):
    """A sport's best efforts: one curve per range the card offers, and all time. The chart draws
    the chosen range's curve against all time, and the estimate of now (D310, D312)."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal[PlotKind.BEST_CURVE] = PlotKind.BEST_CURVE
    sport: Literal["bike", "run"]
    unit: Literal["W", "m/s"]
    curves: list[EffortCurve] = Field(default_factory=list)
    estimate: list[EstimatePoint] = Field(default_factory=list)


class EstimatedLine(BaseModel):
    """One point of the curve over the plot's ``days``: the middle of that week's AI estimates, the
    lowest and the highest. ``shown``: drawn when the card opens; the legend turns each on and off."""

    model_config = ConfigDict(extra="forbid")
    anchor: str  # "20min" · "5km"
    shown: bool
    medians: list[float]
    lows: list[float]
    highs: list[float]


class AllOutDot(BaseModel):
    """What the athlete rode or ran all out, at its own size and value. ``anchor`` is the line it can be
    read against, None when its size lies between two (E-S307)."""

    model_config = ConfigDict(extra="forbid")
    date: date
    size: str  # "20 min" · "half marathon"
    value: float
    anchor: str | None = None


class AiCurvePlot(BaseModel):
    """The AI agents' weekly estimates of one sport's curve (WORKLOG D318): a line per point, and the
    all-out efforts beside them. ``days`` holds a day a week, of its newest estimate."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal[PlotKind.AI_CURVE] = PlotKind.AI_CURVE
    sport: Literal["bike", "run"]
    unit: Literal["W", "m/s"]
    start: date
    end: date
    days: list[date]
    agents: list[int]
    lines: list[EstimatedLine]
    efforts: list[AllOutDot] = Field(default_factory=list)


class AiZonesPlot(BaseModel):
    """The AI agents' weekly estimates of one sport's five zones: ``limits`` holds the four between them,
    easiest first, each at the middle of a week's estimates over ``weeks`` (Mondays). ``tested`` is the
    threshold the pipeline selected from a test or a race, None where it rested on neither."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal[PlotKind.AI_ZONES] = PlotKind.AI_ZONES
    sport: Literal["bike", "run"]
    unit: Literal["W", "m/s"]
    start: date
    end: date
    weeks: list[date]
    limits: list[list[float]] = Field(min_length=4, max_length=4)
    tested: list[ThresholdStep] = Field(default_factory=list)


class WeekSeries(BaseModel):
    """A measure's weekly means from ``start`` (a Monday), None for a week with no reading."""

    model_config = ConfigDict(extra="forbid")
    start: date
    values: list[float | None] = Field(default_factory=list)


class IllnessBand(BaseModel):
    """A run of ill days, ``first`` to ``last``, both included (which days are ill:
    ``traen.plan.items_read.illness_spans``): what a body chart draws as a band behind its readings.
    Dates alone, never what the illness was."""

    model_config = ConfigDict(extra="forbid")
    first: date
    last: date


class TrendPlot(BaseModel):
    """One measure over time, on the axis ``start`` to ``end``.

    ``sparse`` says how to draw it. False: ``values`` holds one reading per ``step`` from ``start``
    (a day, or a week by its Monday), None where there is none, and the line breaks at a None;
    ``averages`` and ``baselines`` ride the same steps. True: ``days`` and ``values`` are the readings
    alone, each a day offset from ``start``, drawn as dots with no line between them (``DESIGN.md``'s
    chart rule 8). ``weeks`` is the same measure's weekly means further back than ``start``: a range
    that starts before ``start`` draws them, a week a point.
    """

    model_config = ConfigDict(extra="forbid")
    kind: Literal[PlotKind.TREND] = PlotKind.TREND
    unit: str | None = None  # "ms" · "bpm" · "h" · "kg" · "W per bpm" · "ml/kg/min"
    start: date
    end: date
    step: Literal["day", "week"] = "day"
    sparse: bool = False
    values: list[float | None] = Field(default_factory=list)
    days: list[int] | None = None
    #: Named apart from schema 5's ``average`` and ``baseline`` (lists of dated points), as
    #: :class:`LoadTrajectoryPlot`'s series are, so a schema-5 client draws no line rather than throwing.
    averages: list[float | None] | None = None
    baselines: list[float | None] | None = None
    #: A weekly trend whose last step is the week still running, with a reading, beside a whole week
    #: with one: that week's Monday, the newest. The running week is partial (chart rule 8), so a
    #: range that holds a whole week with a reading leaves it out, as its number and sentence do: it is
    #: drawn only at a range that starts after this day. None: drawn wherever it has a value.
    newest_whole_week: date | None = None
    weeks: WeekSeries | None = None
    #: The recorded illnesses that fall on the plot's axis, its weekly means' included, oldest first:
    #: HRV, resting heart rate and sleep draw each as a band behind the readings (WORKLOG D221). Spans
    #: of days, not steps, so a band holds at a range that draws each week's mean.
    illnesses: list[IllnessBand] = Field(default_factory=list)

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.sparse != (self.days is not None):
            raise ValueError("a sparse trend carries its readings' days, a dense one none")
        if self.days is not None and len(self.days) != len(self.values):
            raise ValueError("a sparse trend has a day for every reading")
        for series in (self.averages, self.baselines):
            if series is not None and len(series) != len(self.values):
                raise ValueError("an average or a baseline rides the same steps as the readings")
        return self


class BestRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    metric: str  # "20 min power" · "5 km" · "Longest ride"
    value: str | None  # as the screen prints it: "310 W" · "20:00 · 4:00 /km"; None for an exercise without a rep max
    date: date
    activity_key: str | None = None  # the provider id the activity page opens by
    # On the Strength card: the key the Strength screen opens the exercise by, and what was lifted on ``date``, its last
    # day, at that day's heaviest weight ("80 kg × 5, 5, 4").
    exercise: str | None = None
    last: str | None = None


class BestsPlot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal[PlotKind.BESTS] = PlotKind.BESTS
    rows: list[BestRow] = Field(default_factory=list)
    #: How many exercises the Strength screen lists: the Strength card's last row opens it.
    exercises: int | None = None


class IllnessYear(BaseModel):
    """One year of the Illness card: the illnesses whose first day falls in it and the days ill that
    fall in it (the counting rule: ``traen.plan.items_read.illness_spans``)."""

    model_config = ConfigDict(extra="forbid")
    year: int
    illnesses: int
    days: int


class IllnessRow(BaseModel):
    """One recorded illness on the Illness card. ``first_day`` is None for an onset given in words
    ("date not stated"); ``last_day`` is None while it is open (``ongoing``) and on one closed with no
    day. ``days`` is the days it counts (``traen.plan.items_read.illness_spans``), None where it counts
    none. ``site`` is what it was, in the athlete's words as recorded."""

    model_config = ConfigDict(extra="forbid")
    id: str
    first_day: date | None = None
    last_day: date | None = None
    ongoing: bool = False
    days: int | None = None
    site: str


class IllnessesPlot(BaseModel):
    """The Illness card's list (WORKLOG D221): each year with an illness or a day ill, newest first,
    and every recorded illness, newest first, an onset in words last. The client groups the rows
    under their first day's year and opens a row's Calendar week."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal[PlotKind.ILLNESSES] = PlotKind.ILLNESSES
    years: list[IllnessYear] = Field(default_factory=list)
    rows: list[IllnessRow] = Field(default_factory=list)


class MonthRunningPlot(BaseModel):
    """One calendar month's running total, day by day, from nothing on its first day (the Coach cost
    card, ``traen.app.coach_cost``): ``values[d - 1]`` is the total at the end of day ``d``. The month
    still running stops at ``today`` (None after it); an ended month has no ``today``."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal[PlotKind.MONTH_RUNNING] = PlotKind.MONTH_RUNNING
    unit: Literal["USD"] = "USD"
    month: date  # its first day
    today: date | None = None
    values: list[float | None] = Field(default_factory=list)

    @model_validator(mode="after")
    def _a_value_a_day(self) -> Self:
        if self.month.day != 1:
            raise ValueError("a month starts on its first day")
        if len(self.values) != _calendar.monthrange(self.month.year, self.month.month)[1]:
            raise ValueError("a month has a value for each of its days")
        if self.today is not None and (self.today.year, self.today.month) != (self.month.year, self.month.month):
            raise ValueError("today is in the month it stops")
        return self


Plot = Annotated[
    WeekBarsPlot | LoadTrajectoryPlot | IntensityWeeksPlot | HeatmapPlot | YearOverYearPlot
    | ThresholdStepsPlot | BestCurvePlot | TrendPlot | BestsPlot | YearBarsPlot | MonthGridPlot | IllnessesPlot
    | MonthRunningPlot | AiCurvePlot | AiZonesPlot,
    Field(discriminator="kind"),
]


class Chip(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    label: str


class ChipRow(BaseModel):
    """One way a card's chips choose: a sport, a measure, a threshold. Each option names its chip on
    every row; a chip whose combination with the others has no option is drawn disabled, so the row
    never moves."""

    model_config = ConfigDict(extra="forbid")
    key: str  # "sport" · "measure" · "threshold" · "metric"
    label: str  # the row as a screen reader names it: "Sport"
    chips: list[Chip] = Field(min_length=2)


class RangeChip(BaseModel):
    """One range a card offers: how far back its plot reaches, from ``start`` (a day, or a week's
    Monday) to its end."""

    model_config = ConfigDict(extra="forbid")
    key: RangeKey
    start: date


class OptionText(BaseModel):
    """What an option says at one range: its number, the caption under it and its sentence."""

    model_config = ConfigDict(extra="forbid")
    value: str | None = None
    unit: str | None = None
    caption: str | None = None
    takeaway: str


class CardOption(BaseModel):
    """One choice on each of a card's rows, and all that follows it. ``value``, ``unit``,
    ``caption`` and ``takeaway`` are what it says at the card's default range (or its only one);
    ``by_range`` what it says at each other range where that differs."""

    model_config = ConfigDict(extra="forbid")
    key: str
    #: The option's chip on each of the view's rows, by the row's key.
    chips: dict[str, str] = Field(default_factory=dict)
    value: str | None = None  # the big number as the screen prints it: "438", "8:06", "5:10"
    unit: str | None = None  # "TSS", "h", "W", "/km"
    caption: str | None = None  # under the number: "This week so far, of 480 planned"
    #: One factual sentence with a number, at most about 90 characters (two lines on a phone).
    #: It never repeats the card's title (``DESIGN.md``'s chart rule 1).
    takeaway: str
    plot: Plot | None = None  # None: the takeaway says why, in the plot's place
    by_range: dict[str, OptionText] = Field(default_factory=dict)
    #: A note under the sentence for this option alone, at every range: a Years card's TSS names the
    #: years whose load is mostly estimated. A note for the whole card is the view's.
    note: str | None = None


class ViewPayload(BaseModel):
    """One card: its chip rows, its range row (with the range it opens on), and its options, the
    one it opens on first."""

    model_config = ConfigDict(extra="forbid")
    rows: list[ChipRow] = Field(default_factory=list, max_length=2)
    ranges: list[RangeChip] = Field(default_factory=list)
    default_range: RangeKey | None = None
    options: list[CardOption] = Field(min_length=1)
    #: CTL's "describe training, not fitness" (``DESIGN.md``'s chart rule 4), on the two CTL cards, and
    #: that no session is set by the AI's zones, on theirs. A note that holds for one option alone is the
    #: option's (``CardOption.note``).
    note: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        keys = [row.key for row in self.rows]
        for option in self.options:
            if sorted(option.chips) != sorted(keys):
                raise ValueError(f"option {option.key} names a chip on rows {sorted(option.chips)}, not {keys}")
            for row in self.rows:
                if option.chips[row.key] not in {chip.key for chip in row.chips}:
                    raise ValueError(f"option {option.key}'s {row.key} is no chip of its row")
            if not self.ranges and option.by_range:
                raise ValueError(f"option {option.key} speaks for ranges its view does not offer")
        if self.ranges:
            if len(self.ranges) < 2:
                raise ValueError("a range row holds at least two ranges")
            if self.default_range not in {r.key for r in self.ranges}:
                raise ValueError("a view opens on one of its ranges")
        elif self.default_range is not None:
            raise ValueError("a view with no range row has no default range")
        if len({option.key for option in self.options}) != len(self.options):
            raise ValueError("an option's key is its own")
        return self


class DashboardSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    #: 4: one card shape, the options a view's chips choose between. 5: no headline tiles (WP24).
    #: 6: chip rows and ranges, and series as columns (WP24). 7: a year line's ``values`` (was
    #: ``cumulative``), which CTL year over year shares. 8: the Profile's goals and body rows, and each
    #: zone table's day (its name header and threshold rows went).
    schema_version: int = 8
    generated_at: datetime
    views: dict[str, ViewPayload] = Field(default_factory=dict)
    profile: "ProfilePayload | None" = None
    #: Profile's shoes (WP45), beside the profile: they show with no athlete profile too.
    shoes: ShoesCard | None = None


# ─── Plan / session view (Session View feature) ──────────────────────────────

class DeltaView(BaseModel):
    """One planned → actual metric row, pre-formatted for direct rendering. ``planned`` and
    ``actual`` are the labels' numbers in the metric's unit (minutes, km, load), for a screen that
    writes them its own way (the dashboard's "1:02 h", a swim's metres): it reads these and never
    parses a label back into a number. A swim with a planned distance has its distance labels in
    metres (``plan_view.delta_views``)."""

    model_config = ConfigDict(extra="forbid")
    metric: Literal["duration", "distance", "load"]
    label: str                        # "Duration"
    planned_label: str | None = None  # "55 min" (None when unplanned side)
    actual_label: str | None = None   # "58 min"
    planned: float | None = None      # 55.0, beside planned_label
    actual: float | None = None       # 58.0, beside actual_label
    delta_label: str | None = None    # "+3 min" / "−5 min" (None when 0 or uncomputable)
    delta_pct: float | None = None


class ScoreComponentView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Literal["duration", "intensity", "structure"]
    value: float                      # 0–100
    weight: float                     # renormalised weight actually applied


class SetCompareView(BaseModel):
    """One planned set with its executed outcome sequence (the dots row)."""

    model_config = ConfigDict(extra="forbid")
    label: str | None = None          # e.g. "3 × 4min hard"
    planned_count: int = 0
    actual_count: int = 0
    outcomes: list[str] = Field(default_factory=list)  # on_target|under|over|missed|extra|not_reached, ordered
    #: The recorded set each outcome's rep was done in (``ActualBout.actual_set_order``), one per outcome;
    #: None for a rep that was not done, or whose set is not known. A swim's own set table puts an outcome
    #: beside its set by it.
    done_in: list[int | None] = Field(default_factory=list)


class ZoneCompareView(BaseModel):
    """One zone's planned and done minutes, in one zone system (``execution.ZoneComparison``):
    a session read in two systems lists a power "Z2" and a heart-rate "Z2" apart."""

    model_config = ConfigDict(extra="forbid")
    sport: str | None = None  # bike | run | swim
    metric: str | None = None  # power | heart_rate | pace
    zone: str
    planned_min: float | None = None
    actual_min: float | None = None


class ExecutionView(BaseModel):
    """Completed-vs-planned execution data for one session — the snapshot
    projection of SessionExecutionReport (bout table omitted; sets + outcome
    dots carry the structure comparison)."""

    model_config = ConfigDict(extra="forbid")
    executed: bool = False
    provenance: str = "none"          # garmin_matched | manual_logged
    no_device_data: bool = False      # manually logged: no device recording to compare
    score: float | None = None        # composite ComponentScores 0–100
    components: list[ScoreComponentView] = Field(default_factory=list)
    adherence_score: float | None = None
    adherence_verdict: str | None = None  # as_prescribed|mostly|partial|off_plan
    deltas: list[DeltaView] = Field(default_factory=list)
    sets: list[SetCompareView] = Field(default_factory=list)
    zones: list[ZoneCompareView] = Field(default_factory=list)
    strength: StrengthExecutionSummary | None = None
    judged_sets: tuple[int, int] | None = None  # as CompletionSummary's


class StrengthProgressPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date: date
    top_load: float
    top_reps: int
    volume_load: float | None = None


class StrengthProgressionView(BaseModel):
    """Stable-ID-only same-exercise history; absent when identity/data is weak."""

    model_config = ConfigDict(extra="forbid")
    exercise: str   # its key on the Strength screen
    load_unit: Literal["kg", "lb"]
    takeaway: str
    points: list[StrengthProgressPoint]


class LastTimeView(BaseModel):
    """The sets of an exercise the last time it was done before this session (``analytics.strength_suggestion``)."""

    model_config = ConfigDict(extra="forbid")
    date: date
    label: str   # "80 kg × 5, 5, 4", "40 kg × 5 · 60 kg × 3"


class ExerciseView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["exercise", "note"] = "exercise"
    title: str
    subtitle: str | None = None
    cue: str | None = None
    dose_label: str | None = None     # "3 × 6–8", "2 × 30 s/side"
    load_label: str | None = None     # "67.5–72.5 kg", "Bodyweight", "Light band"
    load_note: str | None = None      # the plan's words on the load, when the label is its figures
    effort_label: str | None = None   # "RIR 3"
    tempo: str | None = None
    rest_label: str | None = None     # "rest 2:00"
    rest_seconds: float | None = None
    equipment: list[str] = Field(default_factory=list)
    priority: str = "must_do"
    regression: str | None = None
    program_exercise_id: str | None = None
    prescription_id: str | None = None
    rep_max: bool = False             # its sets say something of a one rep max, so the log asks the reps left
    sets: list[StrengthSetComparison] = Field(default_factory=list)
    starts: list[StrengthSetStart] = Field(default_factory=list)  # one a planned set, by set_index
    last: LastTimeView | None = None
    progression: StrengthProgressionView | None = None


class BlockView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    block_type: str
    title: str
    summary: str | None = None
    format_label: str | None = None   # "Superset · 2 rounds · 60 s between"
    format_kind: str | None = None
    rounds: int | None = None
    rest_between_rounds_seconds: float | None = None
    items: list[ExerciseView] = Field(default_factory=list)


class SportHours(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sport: str
    hours: float


class WeekRollup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    total_hours: float = 0.0          # planned hours (sum of session durations)
    session_count: int = 0
    key_count: int = 0
    by_sport: list[SportHours] = Field(default_factory=list)
    # Completed-vs-planned headline (0/None until the week has executions).
    done_count: int = 0               # completed + partial + modified
    missed_count: int = 0
    executed_hours: float | None = None  # matched-activity hours actually recorded
    mean_score: float | None = None      # mean composite execution score


class ExpectedStepView(BaseModel):
    """A work step's "expected" line (session stimulus W2b): what the step is predicted to
    cost beside its authored target — never a target, never exported to a device. Each
    part is display text the server writes; ``label`` is the whole line as a screen
    reader says it, led by "Expected, not a target"; ``note`` says where it comes from."""

    model_config = ConfigDict(extra="forbid")
    hr: str | None = None              # "HR 128–142 bpm from min 3", "HR 121–140 bpm if ridden indoors"
    output: str | None = None          # "≈ 190–250 W", "≈ 5:10–5:40 /km"
    rpe: str | None = None             # "RPE 4–5"
    label: str
    note: str


class IntensityTargetView(BaseModel):
    """A work or rest step's intensity target (its ``targets.intensity``), absolute
    wherever the athlete has the threshold it names (m003 FEAT-004).

    Resolved on the server, never in the client: the threshold values come from the
    selection pipeline, through the one threshold read the snapshot makes, and the
    exporters' resolver turns them into the numbers a Garmin or Zwift push sends.
    Without a usable threshold only ``relative`` is known, ``is_relative`` says so,
    and no number is invented.
    """

    model_config = ConfigDict(extra="forbid")
    #: The threshold the target is set against, as the plan names it.
    of: Literal["ftp", "lthr_bike", "lthr_run", "threshold_pace", "css"]
    #: The target as authored, in words: "98% FTP", "CSS +5 s/100 m", or a zone's own
    #: name exactly as its table holds it ("Z2", "Z5a", "Endurance"). This is the one
    #: place the zone's label is written; ``value`` never repeats it.
    relative: str
    #: True when no absolute value resolves: the athlete has no usable threshold of
    #: this kind, or the zone is not in their zone table. The client labels it relative.
    is_relative: bool
    #: The absolute target in ``unit``: a value or a range, written low number first as
    #: the Profile's zone tables write it ("245", "138–188", "4:33–5:08", "≥300"). A
    #: pace's faster end has the smaller m:ss, so it comes first; an open pace band is
    #: "≤3:36" (this fast or faster) or "≥5:08" (this slow or slower).
    value: str | None = None
    unit: Literal["W", "bpm", "/km", "/100 m"] | None = None
    #: The threshold value it was resolved from: "FTP 250 W", "CSS 1:20 /100 m".
    threshold: str | None = None

    @model_validator(mode="after")
    def _absolute_or_relative(self) -> Self:
        absolute = (self.value, self.unit, self.threshold)
        if self.is_relative and any(part is not None for part in absolute):
            raise ValueError("a relative target carries no value, unit or threshold")
        if not self.is_relative and any(part is None for part in absolute):
            raise ValueError("an absolute target carries its value, unit and threshold")
        return self


#: Why one step's profile segment has no duration (m003 FEAT-005): ``open_step`` — an
#: open step with no time; ``distance_without_speed_anchor`` — a distance step with no
#: speed anchor to turn metres into seconds (threshold pace for a run, CSS for a swim;
#: a ride has none).
StepProfileUnresolved = Literal["open_step", "distance_without_speed_anchor"]

#: Why a whole session has no intensity profile: ``strength`` — a strength session's
#: blocks have no time axis; ``no_steps`` — the session has no steps to draw (an
#: ``other`` session is one duration and an effort word).
SessionProfileUnresolved = Literal["strength", "no_steps"]


class ProfileSegmentView(BaseModel):
    """One work or rest step's segment of the session's intensity profile (m003 FEAT-005).

    One pass of the step: a group's ``count`` repeats its children's segments.
    ``duration_s`` comes from the forecast estimator's bout model, the rule the plan's
    derived session duration follows: a time step counts directly, and a distance step
    runs at its target's speed, or at the estimator's own fallback when it has none. One
    exception: an offset target ("+5 s/100 m") runs at its own pace here, which the
    estimator's bout cannot carry. ``intensity`` is the step's own target as a fraction of
    its threshold (0.98 is 98% of FTP; a zone is its band's midpoint, a zone starting at 0
    by the open-bottom rule and an open-topped band its floor, as the estimator reads it:
    ``intensity_resolver.zone_fraction``). A percent or zone target fixes that fraction
    itself, so it is set even before the athlete has the threshold (the owner, 2026-10-05).
    It is None when the step has no target, or an offset ("CSS +5 s/100 m") whose
    threshold is missing — never an estimate from RPE.
    """

    model_config = ConfigDict(extra="forbid")
    duration_s: float | None = None
    intensity: float | None = None
    #: The intensity rank of the zone ``intensity`` sits in (``zone_defaults.ZONE_RANKS``, 1 to 6), the
    #: colour the segment is drawn in; None wherever ``intensity`` is.
    zone_rank: int | None = None
    #: Why ``duration_s`` is None. Exactly one of the two is set.
    unresolved: StepProfileUnresolved | None = None

    @model_validator(mode="after")
    def _duration_or_reason(self) -> Self:
        if (self.duration_s is None) == (self.unresolved is None):
            raise ValueError("a profile segment carries a duration or an unresolved reason, exactly one")
        return self


class DrillView(BaseModel):
    """A swim drill step's ``drill_info``: the drill by name and its focus cue, shown as the
    step's own title (the step's name, often a rep scheme, goes under it)."""

    model_config = ConfigDict(extra="forbid")
    name: str
    focus: str | None = None


class StepView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["work", "rest", "group"]
    name: str
    intent: str | None = None
    activity: str | None = None
    measure: str | None = None        # "100 m", "32 min", "20 s"
    rpe: str | None = None            # "RPE 3–4"
    targets: list[str] = Field(default_factory=list)  # extra chips (intensity/cadence/...)
    #: The kit a step names, humanised ("pull buoy"); on a group, the kit its own ``equipment``
    #: names for the whole set (a child's own kit stays on the child).
    equipment: list[str] = Field(default_factory=list)
    stroke: str | None = None
    cue: str | None = None            # short description
    drill: DrillView | None = None    # a swim step's drill_info
    #: The expected line (W2b): on an upcoming session's work steps only.
    expected: ExpectedStepView | None = None
    # work and rest only (m003 TASK-008); the snapshot sets ``profile`` on every one.
    # While ``intensity_target`` is set, ``targets[0]`` still carries the same intensity
    # as a chip, for the screens that read it today; a client showing the target skips it.
    intensity_target: IntensityTargetView | None = None  # None when the step has none
    profile: ProfileSegmentView | None = None
    # group (repeat/block) only:
    count: int | None = None
    label: str | None = None          # repeat label, e.g. "8 × 100"
    set_total: str | None = None      # "800 m"
    send_off: str | None = None       # a swim repeat's send-off, "3:25" (each rep starts on it)
    children: list["StepView"] = Field(default_factory=list)


class StructureView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["endurance", "strength", "simple"]
    steps: list[StepView] = Field(default_factory=list)       # endurance
    blocks: list[BlockView] = Field(default_factory=list)     # strength
    effort: str | None = None                                 # simple (other)
    activity_type: str | None = None                          # simple (other)
    #: Why the session has no intensity profile; None when its steps carry one.
    profile_unresolved: SessionProfileUnresolved | None = None


class SessionChange(BaseModel):
    """One stored revision of a session, as the session page lists it
    (``traen.pages.dashboard.session_changes``)."""

    model_config = ConfigDict(extra="forbid")
    day: date = Field(description="The day the change was made, on the athlete's calendar (their own zone).")
    time: str = Field(description="The clock time the change was made, HH:MM in the athlete's own zone.")
    author: str = Field(description="Who made it, as the screen names them: 'Your Claude', 'In-app coach', "
                                    "'Another assistant', 'Earlier in-app coach', 'By hand', or 'Other source' "
                                    "for any other stored author (``pages.dashboard._text.AUTHOR_LABELS``).")
    kind: Literal["created", "changed", "removed", "restored"] = Field(
        description="'created' for the session's first revision, 'removed' for a removal, 'restored' for the "
                    "revision that directly follows a removal (the session brought back), else 'changed'.")
    reason: str = Field(description="The reason given for the change as stored, plain text, never markup; on a "
                                    "removal without the ' (removed)' the write path appends. Empty for none.")


class SessionView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    date: date
    weekday: str                       # "Tue"
    part: str | None = None            # "AM"/"PM" if derivable from title
    sport: SportName
    title: str
    purpose: str
    workout_type: str | None = None
    difficulty: int | None = None
    status: Literal["today", "planned", "completed", "partial", "modified", "missed"]
    key: bool = Field(default=False, description=f"A key session: {KEY_SESSION_RULE}.")
    duration_min: float | None = None
    distance_label: str | None = None
    #: A run or ride still to come with no distance of its own: its distance read off the
    #: athlete's recent laps ("5.6 km"; ``analytics.forecast.distance``), else None.
    estimated_distance_label: str | None = None
    pool_length: str | None = None
    equipment: list[str] = Field(default_factory=list)
    rpe_overall: str | None = None
    description: str = ""
    structure: StructureView
    #: The prescribed fuelling dose (gap 12) — rendered on the session card so
    #: the athlete reads it BEFORE the session, and the trigger that offers the
    #: record card's fuelling block regardless of duration.
    fuelling: FuellingPlan | None = None
    execution: ExecutionView | None = None
    activity_key: str | None = None   # stable Garmin id of the matched activity (deep-link)
    #: The matched activity's recording, whole, on the session page only; else None.
    recording: ActivityDetailPayload | None = None
    # The athlete's confirmed swim report, straight off the frozen payload. The
    # front-end renders the set table from this rather than recomputing it, so
    # what they read back is exactly the structure that produced the load. Kept
    # as the raw dict: it is passed through untouched, and re-validating it here
    # would give the snapshot a second opinion about a payload the transformer
    # already owns.
    swim_report: dict | None = None
    #: A run still to come: its shoe (WP45, ``traen.shoes.views``), on the session page only; else None.
    shoe: PlannedShoe | None = None
    #: The athlete's day the page was built for (``traen.pages``), on the session page only; else None.
    #: The screen judges today, missed and planned by it, never by the browser's clock.
    today: date | None = None
    changes: list[SessionChange] | None = Field(
        default=None,
        description="The session's changes, newest first, on the session page only; else None.")


class SessionAssessmentView(BaseModel):
    """The coach's assessment of a done session, in the screen's words (``traen.app.session_assessment``)."""

    model_config = ConfigDict(extra="forbid")
    outcome: str = Field(description="'Achieved', 'Partly achieved', 'Not achieved' or 'Can't tell'.")
    why: str
    next: str = Field(description="'Progress', 'Repeat', 'Change' or 'As planned'.")
    next_note: str | None = None
    on: date = Field(description="The athlete's day it was last written or confirmed.")
    came_in_since: list[str] = Field(
        default_factory=list, description="What came in after that ('a comment'), which it does not rest on.")


class SessionAssessmentPayload(BaseModel):
    """``GET /api/plan/sessions/{id}/assessment``: beside the session page's stored document, never in it."""

    model_config = ConfigDict(extra="forbid")
    assessment: SessionAssessmentView | None = None
    key_part: KeyPartFacts | None = Field(
        default=None, description="What was measured of the key part of a session that is done; else None.")


class CommitmentDayView(BaseModel):
    """One standing commitment's EXPECTED occurrence(s) on one date (gap 22).

    Athlete-owned and not a prescription: it has no completion status and never
    will — a work-from-home day is not non-compliance. Emitted for today and
    future days only; what actually happened on past days is the activity
    mirror's business and arrives as a commitment-attributed
    :class:`UnplannedActivityView`. One row per (date, commitment), with the
    day's occurrences collapsed into ``count`` — the calendar renders a single
    muted line, not ``times_per_day`` prescription cards.
    """

    model_config = ConfigDict(extra="forbid")
    commitment_id: str | None = None
    date: date
    label: str                        # "Bike commute" — the athlete's own words
    sport: SportName
    count: int                        # occurrences expected this day (after skips/closures)
    duration_min: float               # expected minutes, day total across occurrences
    distance_label: str | None = None  # "27 km" — day total, when declared
    load_basis: Literal["device", "none"]


class UnplannedActivityView(BaseModel):
    """An executed activity that matched no planned session this week.

    Rendered rather than dropped: the training happened and its load is real —
    hiding it makes the calendar disagree with CTL. ``commitment_label`` marks
    the rows that are a standing commitment's occurrence (a commute leg), which
    must not read as unplanned extra training.
    """

    model_config = ConfigDict(extra="forbid")
    activity_key: str | None = None   # stable provider id (ActivityDetail deep-link)
    date: date
    sport: str
    title: str | None = None          # the activity's own title, when it has one
    duration_min: float
    distance_label: str | None = None
    load_label: str | None = None     # rounded load score, e.g. "19"
    commitment_id: str | None = None
    commitment_label: str | None = None


class WeekRoleView(BaseModel):
    """A week's role, its intent and the hours aimed for, from the plan's ``week`` item of that ISO
    week (``traen.plan.items_read.set_weeks``), and the ``phase`` it sits in, with its place there.

    The athlete's Claude writes it; the screens show it beside the week (Today's "This week",
    the Calendar's role card) and never judge the week against it."""

    model_config = ConfigDict(extra="forbid")
    role: Literal["step", "hold", "unload", "taper", "off"]
    intent: str
    hours_min: float | None = None
    hours_max: float | None = None
    #: The ``set`` phase whose span shares a day with the week (the earliest, should two ever overlap),
    #: by its title; the week's place in it, counted in whole weeks from the phase's first (1-based),
    #: and the phase's length in weeks.
    phase_title: str | None = None
    phase_week: int | None = None
    phase_weeks: int | None = None


class WeekView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    iso_week: str
    start_date: date
    end_date: date
    notes: str | None = None
    #: The week's role from the plan, or None where no ``set`` week item names the week. A shown
    #: week with no stored row carries no sessions and no note, but its role, its commitments and
    #: what was recorded in it.
    role: WeekRoleView | None = None
    rollup: WeekRollup = Field(default_factory=WeekRollup)
    sessions: list[SessionView] = Field(default_factory=list)
    # Athlete-owned expectations and executed-but-unmatched activities. Both are
    # deliberately OUTSIDE `rollup` — its counts are the plan-adherence signal,
    # and neither a commute nor an unplanned ride is a verdict on the plan.
    commitments: list[CommitmentDayView] = Field(default_factory=list)
    #: Monday to Sunday, the minutes the week's standing commitments are expected to take, by sport:
    #: the occurrences Stats counts in a week's planned time (``StatsContext.expected_minutes``).
    #: ``commitments`` holds today's and later days' alone, so a week's planned time reads this.
    commitment_minutes: dict[SportName, float] = Field(default_factory=dict)
    unplanned: list[UnplannedActivityView] = Field(default_factory=list)
    outside_own_week: list[DayOutside] = Field(default_factory=list)


class PlanPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    today: date
    current_week: str | None = None
    weeks: list[WeekView] = Field(default_factory=list)


class ReadinessMetric(BaseModel):
    """One figure of Today's Overnight panel (``traen.pages.dashboard.readiness``): a channel's night
    on the day read, or its latest (``as_of``). No figure carries a mark (WORKLOG D234): what each
    reading says is the panel's summary."""

    model_config = ConfigDict(extra="forbid")
    key: Literal["hrv", "resting_hr", "sleep"]
    label: str
    value: str
    as_of: date | None = None
    stale: bool = False


class ReadinessView(BaseModel):
    """Today's Overnight panel. Its names keep the panel's first name, Readiness, as does the
    payload's key (``TodayPayload.readiness``): they are the app's own contract with its client,
    never shown, and a rename would touch every reader of ``/api/today`` for no change on the
    screen."""

    model_config = ConfigDict(extra="forbid")
    metrics: list[ReadinessMetric] = Field(default_factory=list)
    summary: str = ""
    as_of: date
    #: The day the panel reads (``readiness`` module docstring); the screen dates a row whose
    #: night is another. None when no night is within two days of ``as_of``.
    read_day: date | None = None
    #: One dated line on a recorded illness whose nights the panel's 7-day readings hold ("Ill since
    #: Tue 8 Dec", "Ill 8–11 Dec"); None with none, or where the plan store could not be read.
    illness: str | None = None


class EffortAsk(BaseModel):
    """A run or ride Today asks about: how hard was its hardest part (``pages.dashboard.effort_ask``)."""

    model_config = ConfigDict(extra="forbid")
    activity_key: str
    sport: Literal["bike", "run"]
    date: _dt.date
    #: Where it came nearest to the curve of its morning ("20 min", "5 km"), and how near.
    effort: str
    percent: int


class EffortAskPayload(BaseModel):
    """Today's question about a hard session, if there is one: a read of its own, since the curve behind it takes the
    athlete's whole record and the opening read takes a bounded one."""

    model_config = ConfigDict(extra="forbid")
    ask: EffortAsk | None = None


class TodayPayload(BaseModel):
    """The opening screen's compact plan and Overnight panel (``readiness``); details load
    independently. ``has_plan``: the athlete holds a goal, phase, week or rule item (any status),
    which shows the Plan tab (``traen.plan.items_read.has_plan_items``)."""

    model_config = ConfigDict(extra="forbid")
    generated_at: datetime
    plan: TodayPlan | None = None
    readiness: ReadinessView | None = None
    has_plan: bool = False


class ProfileStepSummary(BaseModel):
    """Only the geometry and target the compact session hero renders."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["work", "rest", "group"]
    name: str
    intent: str | None = None
    measure: str | None = None
    count: int | None = None
    intensity_target: IntensityTargetView | None = None
    profile: ProfileSegmentView | None = None
    children: list[ProfileStepSummary] = Field(default_factory=list)


class SessionPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    steps: list[ProfileStepSummary] = Field(default_factory=list)
    profile_unresolved: SessionProfileUnresolved | None = None


class CompletionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    executed: bool = True
    provenance: str
    no_device_data: bool = False
    #: A strength log's sets done and planned, those its status is read from (``StrengthExecutionSummary.judged``).
    judged_sets: tuple[int, int] | None = None


class SessionSummary(BaseModel):
    """Today's card and checklist; deliberately not a full SessionView."""

    model_config = ConfigDict(extra="forbid")
    id: str
    date: date
    weekday: str
    part: str | None = None
    sport: SportName
    title: str
    purpose: str
    description: str = ""
    workout_type: str | None = None
    difficulty: int | None = None
    status: Literal["today", "planned", "completed", "partial", "modified", "missed"]
    key: bool = False
    duration_min: float | None = None
    actual_duration_min: float | None = None
    distance_label: str | None = None
    #: As ``SessionView.estimated_distance_label``.
    estimated_distance_label: str | None = None
    preview: SessionPreview = Field(default_factory=SessionPreview)
    execution: CompletionSummary | None = None
    activity_key: str | None = None
    #: A run still to come: its shoe (WP45, ``traen.shoes.views``); else None.
    shoe: PlannedShoe | None = None


class WeekSummaryView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    iso_week: str
    start_date: date
    end_date: date
    notes: str | None = None
    role: WeekRoleView | None = None
    rollup: WeekRollup = Field(default_factory=WeekRollup)
    sessions: list[SessionSummary] = Field(default_factory=list)
    commitments: list[CommitmentDayView] = Field(default_factory=list)
    commitment_minutes: dict[SportName, float] = Field(default_factory=dict)  # as WeekView's
    unplanned: list[UnplannedActivityView] = Field(default_factory=list)
    outside_own_week: list[DayOutside] = Field(default_factory=list)


class TodayPlan(BaseModel):
    """Today's week and the sessions after today. ``current_week`` is the athlete's present ISO week,
    with or without a stored row, and ``weeks`` holds that one week (no sessions where it has no row).
    ``upcoming`` is the sessions dated after today in the weeks Today reads (the present one, the next
    and the next session's), in date order, at most ``UPCOMING`` (plan_view.py); ``next_session`` is its
    first, however far ahead."""

    model_config = ConfigDict(extra="forbid")
    today: date
    current_week: str | None = None
    available_weeks: list[str] = Field(default_factory=list)
    weeks: list[WeekSummaryView] = Field(default_factory=list)
    next_session: SessionSummary | None = None
    upcoming: list[SessionSummary] = Field(default_factory=list)


class CalendarPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    today: date
    current_week: str | None = None
    #: The stored rows' ISO weeks.
    available_weeks: list[str] = Field(default_factory=list)
    #: Every ISO week a ``set`` week item names. With ``available_weeks``, the light index the
    #: Calendar steps through, so a week that holds only an item is reachable.
    role_weeks: list[str] = Field(default_factory=list)
    weeks: list[WeekView] = Field(default_factory=list)


# ─── The Calendar's wide-screen grid (``traen.pages.dashboard.grid``) ────────


class GridLoad(BaseModel):
    """CTL, ATL and TSB at a week's end, as the Stats load chart prints them (one decimal). The
    rule for which day and which source is the grid module's; here only what each field holds."""

    model_config = ConfigDict(extra="forbid")
    #: The day the values are of.
    on: date
    #: None in the first days of a history, as on the chart; a load with all three None is not sent.
    ctl: float | None = None
    atl: float | None = None
    tsb: float | None = None
    #: The TSB band's key (``TsbBandView.key``), on the history only; None on a projected day.
    band: str | None = None
    #: The forecast's day (a drafted week), not the history.
    projected: bool = False


#: Where a grid week stands: ended before today, holding today, ahead with a stored week, ahead without.
GridWeekState = Literal["past", "current", "drafted", "undrafted"]


class GridWeekFigures(BaseModel):
    """A grid week's figures, read from the context Stats' cards read (the grid module says which
    week reads which): minutes and TSS done, minutes and TSS planned, and the load at its end."""

    model_config = ConfigDict(extra="forbid")
    state: GridWeekState
    trained_minutes: float | None = None
    trained_tss: float | None = None
    planned_minutes: float | None = None
    planned_tss: float | None = None
    load: GridLoad | None = None


class GridSessionLoad(BaseModel):
    """One session's TSS: ``done`` the load of the activity matched to it, ``planned`` the forecast
    estimator's (Stats' planned load); None where there is none."""

    model_config = ConfigDict(extra="forbid")
    done: float | None = None
    planned: float | None = None


class CalendarGridWeek(WeekSummaryView):
    """One row of the grid: Today's summary of the week, its ``figures``, each session's TSS by its
    id (every session of the week has an entry), and its days ill as bands within the week (``ill``,
    dates alone: ``illness.illness_bands``)."""

    figures: GridWeekFigures
    session_loads: dict[str, GridSessionLoad] = Field(default_factory=dict)
    ill: list[IllnessBand] = Field(default_factory=list)


class CalendarGridPayload(BaseModel):
    """The Calendar's wide-screen grid: four consecutive weeks, the one before ``focus_week`` first.
    ``available_weeks`` and ``role_weeks`` are ``CalendarPayload``'s, the index the grid's steps go
    by. ``note`` and ``bands`` are the load chart's (``LoadTrajectoryPlot.bands``), said once under
    the grid."""

    model_config = ConfigDict(extra="forbid")
    today: date
    current_week: str
    focus_week: str
    available_weeks: list[str] = Field(default_factory=list)
    role_weeks: list[str] = Field(default_factory=list)
    note: str
    bands: list[TsbBandView] = Field(default_factory=list)
    weeks: list[CalendarGridWeek] = Field(default_factory=list)


# ─── a goal and a measure, on the Plan, the Profile and Memory ───────────────


class MeasureView(BaseModel):
    """A measure an item names: what it stood at in the item's latest stamp (``then``, on
    ``then_on``) and, for a threshold only, what the pipeline selects today (``today``, from
    ``today_on``). An ongoing goal written more than once also has what it began at (``began``, on
    ``began_on``); its ``then`` counts from there and says so ("6 reps since", "nothing new since"), and its
    ``today`` is left out where it rests on nothing newer. A value that cannot be printed here is None."""

    model_config = ConfigDict(extra="forbid")
    label: str
    began: str | None = None
    began_on: date | None = None
    then: str | None = None
    #: Why ``then`` is empty when the stamp holds a value: "not shown here" (no plain figure).
    then_note: str | None = None
    then_on: date | None = None
    today: str | None = None
    today_on: date | None = None


class GoalView(BaseModel):
    """An open goal as the Plan's season draws it: an ``event`` has its day and priority, an ongoing goal the
    day of its next look. What it aims at is on the Profile (:class:`ProfileGoal`)."""

    model_config = ConfigDict(extra="forbid")
    id: str
    title: str
    goal_type: GoalType
    on: date | None = None
    priority: Literal["A", "B", "C"] | None = None
    review_on: date | None = None


class OwnWas(BaseModel):
    """What one of the athlete's fields said before the last change; ``text`` None where it said nothing."""

    model_config = ConfigDict(extra="forbid")
    label: str                   # "Day" · "Target time"
    text: str | None = None      # "Sat 12 Jun 2027" · "5:10:00"


class OwnTouch(BaseModel):
    """The last change of what is the athlete's own in a goal, or of an entry of their week or their profile, by whoever
    made it (``traen.plan.own_changes``), or its first writing when nothing was changed since (``added``)."""

    model_config = ConfigDict(extra="forbid")
    by: str                      # "You" · "Your Claude"
    on: date
    added: bool = False
    was: list[OwnWas] = Field(default_factory=list)
    #: Whether the athlete can take it back (``POST …/{id}/undo``).
    undo: bool = False


class ProfileGoal(GoalView):
    """An open goal on the Profile: what the athlete aims at, who changed that last, what the goal is for and where
    its measures stand. The athlete edits their part of it there (``traen.coach.items.goal_edit``)."""

    #: The revision shown, which a change of the goal names.
    revision: int
    #: In the plan's words; None while the athlete has stated none.
    target: str | None = None
    target_time_s: int | None = None
    #: The A race a B or C race lies before: the first one on or after its day. None after the last A race.
    leads_to: str | None = None
    touched: OwnTouch | None = None
    #: What the goal is for in the season; None where the plan states nothing.
    role: str | None = None
    measures: list[MeasureView] = Field(default_factory=list)


class DroppedGoal(GoalView):
    """A goal that was dropped and can still be brought back: a race whose day has not passed, or an ongoing goal."""

    revision: int
    #: Who dropped it, and when.
    by: str
    dropped_on: date


class ProfileGoals(BaseModel):
    """The Profile's goals (``traen.pages.dashboard.goals``): on the page, and as the answer to a change of one
    (``traen.app.goals_api``), so the screen shows the goals as they stand after it."""

    model_config = ConfigDict(extra="forbid")
    #: Each A race by day, after it the races that lead to it, then the other races and the ongoing goals.
    goals: list[ProfileGoal] = Field(default_factory=list)
    dropped: list[DroppedGoal] = Field(default_factory=list)
    #: Open goals whose content no longer parses, so left out of ``goals``.
    goals_unreadable: int = 0
    #: Said when a goal names a threshold and today's could not be read (``_text.THRESHOLDS_UNREADABLE``).
    thresholds_note: str | None = None


class WeekEntry(BaseModel):
    """One entry of the athlete's own week: their time per day (``time``), a session tied to a weekday (``fixed``) or a
    stretch of days (``dates``). What each type states is ``plan_items.ScheduleFormat``'s; the rest is empty."""

    model_config = ConfigDict(extra="forbid")
    id: str
    #: The revision shown, which a change of the entry names.
    revision: int
    schedule_type: ScheduleType
    title: str | None = None
    #: The most each weekday holds, by "mon" … "sun". A day left out was not stated, which is not 0.
    day_minutes: dict[str, int] | None = None
    weekday: str | None = None
    sport: str | None = None
    #: How long a fixed session lasts, or the most each day of a stretch holds ("usual": what the weekday does).
    minutes: int | Literal["usual"] | None = None
    coached: bool = False
    starts_on: date | None = None
    ends_on: date | None = None
    when: str | None = None      # "from mid-May", while no day is set
    sports_closed: list[str] = Field(default_factory=list)
    note: str | None = None
    touched: OwnTouch | None = None


class RemovedEntry(WeekEntry):
    """An entry taken out of the week not long ago, which can still be brought back."""

    #: Who took it out, and when.
    by: str
    removed_on: date


class MyWeek(BaseModel):
    """What the athlete can do when (``traen.pages.dashboard.schedule``): on the Profile, and as the answer to a change
    of one entry (``traen.app.schedule_api``), so the screen shows the week as it stands after it."""

    model_config = ConfigDict(extra="forbid")
    #: Their time per day; None while they have not said.
    time: WeekEntry | None = None
    #: From Monday on.
    fixed: list[WeekEntry] = Field(default_factory=list)
    #: The stretches of days that are not over, by their first day, the ones with no day set last.
    dates: list[WeekEntry] = Field(default_factory=list)
    removed: list[RemovedEntry] = Field(default_factory=list)
    #: Standing entries whose content no longer parses, so left out above.
    unreadable: int = 0


class ProfileEntry(BaseModel):
    """One entry of the athlete's own profile: a limit of theirs, a preference, or equipment
    (``plan_items.ProfileFormat``)."""

    model_config = ConfigDict(extra="forbid")
    id: str
    #: The revision shown, which a change of the entry names.
    revision: int
    profile_type: ProfileType
    title: str
    note: str | None = None
    touched: OwnTouch | None = None


class RemovedProfileEntry(ProfileEntry):
    """An entry the athlete took off their profile not long ago, which can still be brought back."""

    #: Who took it off, and when.
    by: str
    removed_on: date


class ProfileEntries(BaseModel):
    """What the athlete says of themselves (``traen.pages.dashboard.profile_entries``): on the Profile, and as the
    answer to a change of one entry (``traen.app.profile_api``), so the screen shows them as they stand after it."""

    model_config = ConfigDict(extra="forbid")
    #: The limits, then the preferences, then the equipment, each the oldest first (``profile_own.in_order``).
    standing: list[ProfileEntry] = Field(default_factory=list)
    removed: list[RemovedProfileEntry] = Field(default_factory=list)
    #: Standing entries whose content no longer parses, so left out above.
    unreadable: int = 0


# ─── Profile view (the Overview and Zones tabs) ──────────────────────────────


class ProfileBodyRow(BaseModel):
    """One body value: the newest there is of it, measured, or as the athlete stated it."""

    model_config = ConfigDict(extra="forbid")
    label: str                   # "Weight" · "HRV, 7 nights"
    value: str                   # "72.4"
    unit: str                    # "kg"
    #: The day it holds for: the weigh-in's, a 7-night figure's last night, or the day the athlete said
    #: it. None for a value said with no day.
    on: date | None = None
    usual: str | None = None     # "66 ms": the athlete's own usual, which the figure is read against
    stated: bool = False         # the athlete's own word, not a measurement (E-S126)


class ProfileBody(BaseModel):
    """The athlete's body as it stands (``traen.pages.dashboard.profile.build_body``): on the Profile, and as the answer
    to a value they state there (``traen.app.profile_api``), so the screen shows it as it stands after it."""

    model_config = ConfigDict(extra="forbid")
    body: list[ProfileBodyRow] = Field(default_factory=list)
    you: str | None = None       # "Female, 37 years, 180 cm"
    #: What the athlete stated, as the form they change it in starts from: a weight only where it is today's, since
    #: each is a reading of its day.
    born_on: date | None = None
    height_cm: float | None = None
    weight_today: float | None = None


class ProfilePerKg(BaseModel):
    """The FTP over body weight (``weight_measures.print_w_per_kg``): over the weigh-ins of the week to the
    FTP's own day, else over the weight the athlete stated, which the screen says (E-S126)."""

    model_config = ConfigDict(extra="forbid")
    text: str                    # "3.87 W/kg"
    stated: bool = False
    stated_on: date | None = None


class ProfileZone(BaseModel):
    """One zone row in a training-zone table."""

    model_config = ConfigDict(extra="forbid")
    # The name a prescription writes: the exporter's resolver matches zone
    # targets on this string, so it is the vocabulary, not a display label.
    # "Z1" / "Z5a" (Coggan, Friel) or "Endurance" (the CSS swim bands).
    name: str
    label: str                   # what the band trains — "Endurance"
    pct_range: str               # "55–75% FTP"
    abs_range: str | None = None  # "173–236 W" · "4:33–5:08 /km", low number first
    tone: int = 1                # intensity rank 1–6 → the shared zone colour ramp


class ProfileFlag(BaseModel):
    """One caveat about the anchor behind a zone table.

    Staleness and trust are separate facts and must never be merged: an anchor
    declared yesterday is FRESH and low-trust at the same time, and calling that
    "stale" tells the athlete to retest something they just tested.
    """

    model_config = ConfigDict(extra="forbid")
    label: str                   # short chip — "Stale" · "Reference only"
    detail: str                  # one sentence: what it means, and what to do


class ProfileZoneScale(BaseModel):
    """One (sport × metric) zone table — e.g. bike power zones off FTP.

    Every sport carries both its prescribing metric (power or pace) and heart
    rate, so the Profile screen can render the whole grid. A surface with no
    anchor behind it still ships, carrying `unavailable` instead of zones — the
    athlete sees the gap and what would close it, rather than a missing card.
    """

    model_config = ConfigDict(extra="forbid")
    sport: str                   # "swim" | "bike" | "run"
    metric: str                  # "power" | "pace" | "heart_rate"
    metric_label: str            # "Power" | "Pace" | "Heart rate"
    anchor_label: str            # "FTP 315 W" — empty when unavailable
    #: The day the anchor holds from: the test, the session or the statement it rests on.
    on: date | None = None
    per_kg: ProfilePerKg | None = None  # bike power alone
    #: "187 bpm": the sport's maximum heart rate as the pipeline selects it, on its heart-rate table. No
    #: zone is drawn from it, so it stands there with or without an LTHR.
    max_hr: str | None = None
    note: str | None = None      # how to read the table (basis, pace direction)
    flags: list[ProfileFlag] = Field(default_factory=list)  # age / trust caveats
    unavailable: str | None = None  # why there are no zones, and what would fix it
    zones: list[ProfileZone] = Field(default_factory=list)


class InjuryRule(BaseModel):
    """A rule in force that an injury or illness set: its name and the limit itself."""

    model_config = ConfigDict(extra="forbid")
    id: str
    title: str
    limit: str


class ProfileInjury(BaseModel):
    model_config = ConfigDict(extra="forbid")
    #: The episode's plan-item id: the one key the list has, since two episodes can share a site.
    id: str
    location: str
    status: Literal["active", "monitoring", "resolved"]
    onset: str | None = None
    #: The episode's ``closed_on``, the last day with symptoms, as ISO text or "not stated"; None while
    #: it is open.
    ended: str | None = None
    kind: str | None = None
    note: str | None = None
    rules: list[InjuryRule] = Field(default_factory=list)


class ProfilePayload(ProfileGoals, ProfileBody):
    """The athlete's own page (``traen.pages.dashboard.profile``): the goals, their week, the body, what they say of
    themselves, the injuries and illnesses, and the Zones tab's tables with the thresholds they are computed from."""

    #: The athlete's day, which "Today" and the weeks to a race are said from.
    today: date
    my_week: MyWeek = Field(default_factory=MyWeek)
    entries: ProfileEntries = Field(default_factory=ProfileEntries)
    zones: list[ProfileZoneScale] = Field(default_factory=list)
    injuries: list[ProfileInjury] = Field(default_factory=list)


# ── the Plan screen (/api/plan): the plan above the sessions, from the item store ──────────────


class PlanDueRow(BaseModel):
    """One line of "Due and open". ``kind`` says what it is: an item's own day (a hypothesis's check,
    a rule's review, a goal's day (``goal_review``: an ongoing goal's next look), an episode's next check,
    labelled by its type only), or a gap
    (``week``: a coming week of the current phase without a role; ``uncovered``: a goal no phase
    covers; ``phase_gap``: days between two phases). ``state`` is ``overdue``, ``today``, ``soon`` or
    ``gap``; ``days`` is ``due_on`` less today."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["hypothesis", "rule", "goal", "goal_review", "episode", "week", "uncovered", "phase_gap"]
    state: Literal["overdue", "today", "soon", "gap"]
    label: str
    item_id: str | None = None
    due_on: date | None = None
    days: int | None = None
    iso_week: str | None = None
    gap_from: date | None = None
    gap_to: date | None = None


class PlanPhaseView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    title: str
    starts_on: date
    ends_on: date
    weeks: int
    current: bool = False
    purpose: str | None = None


class PlanSeasonView(BaseModel):
    """The timeline's span (``starts_on`` … ``ends_on``, today inside it, an ongoing goal's review never
    counted), the set phases in date order and the planned goals: the events by day, then the ongoing ones."""

    model_config = ConfigDict(extra="forbid")
    starts_on: date
    ends_on: date
    phases: list[PlanPhaseView] = Field(default_factory=list)
    goals: list[GoalView] = Field(default_factory=list)


class PlanWeekView(BaseModel):
    """One ISO week of the current phase: its ``set`` week item's role, intent and hours, or none;
    its number in the phase; how many sessions are drafted in it."""

    model_config = ConfigDict(extra="forbid")
    iso_week: str
    start_date: date
    end_date: date
    number: int
    role: Literal["step", "hold", "unload", "taper", "off"] | None = None
    intent: str | None = None
    hours_min: float | None = None
    hours_max: float | None = None
    sessions: int = 0
    current: bool = False


class PlanRuleView(BaseModel):
    """A rule in force: what it is called and the limit it sets. Its other fields are Memory's."""

    model_config = ConfigDict(extra="forbid")
    id: str
    title: str
    limit: str


class PlanScreenPayload(BaseModel):
    """The Plan screen: the plan above the sessions, read from the item store (P3-SPEC, PR B). An
    empty section is an empty list (the screen omits it). Facts, episodes' text, reviews, notes,
    asks and closed items are never read for it: they are Memory's (``traen.schemas.memory``). The
    check-ins that wait on the athlete are the client's own read, never this page's. ``unreadable``
    counts stored items whose content no longer parses."""

    model_config = ConfigDict(extra="forbid")
    generated_at: datetime
    today: date
    has_plan: bool
    due: list[PlanDueRow] = Field(default_factory=list)
    season: PlanSeasonView | None = None
    current_phase: str | None = None
    weeks: list[PlanWeekView] = Field(default_factory=list)
    rules: list[PlanRuleView] = Field(default_factory=list)
    unreadable: int = 0


StepView.model_rebuild()
TodayPayload.model_rebuild()
DashboardSnapshot.model_rebuild()
