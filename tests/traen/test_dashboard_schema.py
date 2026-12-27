"""Tests for the DashboardSnapshot JSON contract: one card shape, its chip rows and ranges, a discriminated
plot, and series as columns."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from tests.traen.dashboard_plots import option_at, trend_points
from traen.schemas.dashboard import (
    AiCurvePlot,
    AiZonesPlot,
    AllOutDot,
    BestCurvePlot,
    BestRow,
    BestsPlot,
    CardOption,
    Chip,
    ChipRow,
    DashboardSnapshot,
    EffortCurve,
    EffortPoint,
    EstimatedLine,
    HeatmapCell,
    HeatmapPlot,
    IllnessBand,
    IllnessesPlot,
    IllnessRow,
    IllnessYear,
    IntensityWeeksPlot,
    LoadDay,
    LoadSeries,
    LoadTrajectoryPlot,
    MonthGridPlot,
    MonthRow,
    MonthRunningPlot,
    OptionText,
    PlotKind,
    RangeChip,
    ThresholdStep,
    ThresholdStepsPlot,
    TrendPlot,
    ViewPayload,
    WeekBarsPlot,
    WeekSeries,
    YearBar,
    YearBarsPlot,
    YearLine,
    YearOverYearPlot,
)

ROOT = Path(__file__).resolve().parents[2]

TODAY = date(2026, 9, 29)


def _week_bars() -> WeekBarsPlot:
    return WeekBarsPlot(unit="TSS", today=TODAY, start=date(2026, 9, 21), current=1,
                        done=[400.0, 60.0, None], planned=[None, 452.0, 480.0])


def _every_plot() -> list:
    return [
        _week_bars(),
        LoadTrajectoryPlot(start=TODAY, end=TODAY, today=TODAY,
                           past=LoadSeries.of([LoadDay(date=TODAY, ctl=60.0, atl=55.0, tsb=5.0)])),
        IntensityWeeksPlot(today=TODAY, start=date(2026, 9, 28), low=[30.0], moderate=[0.0], high=[0.0],
                           unread=[10.0]),
        HeatmapPlot(cells=[HeatmapCell(date="2026-06-01", value=72.0), HeatmapCell(date="2026-06-02")],
                    unit="load", vmax=120.0),
        YearOverYearPlot(today=TODAY, slot_today=38, years=[YearLine(year=2026, current=True, values=[1.0, None])],
                         drafted=[None, 2.0]),
        ThresholdStepsPlot(start=TODAY, end=TODAY, today=TODAY, sport="bike", unit="W",
                           steps=[ThresholdStep(date=TODAY, value=300.0, status="authoritative")]),
        BestCurvePlot(sport="run", unit="m/s", curves=[
            EffortCurve(period="3m", label="Last 12 weeks", start=TODAY, end=TODAY,
                        points=[EffortPoint(anchor="5km", x=5000.0, value=4.1, date=TODAY)]),
        ]),
        TrendPlot(unit="ms", start=TODAY, end=TODAY, values=[50.0], averages=[None], baselines=None,
                  illnesses=[IllnessBand(first=TODAY, last=TODAY)]),
        BestsPlot(rows=[BestRow(metric="5 km", value="20:00 · 4:00 /km", date=TODAY, activity_key="a1")]),
        YearBarsPlot(unit="TSS", today=TODAY, years=[
            YearBar(year=2025, done=4100.0, estimated=900.0), YearBar(year=2026, done=3000.0, partial=True,
                                                                     planned=400.0),
        ]),
        MonthGridPlot(unit="h", today=TODAY, rows=[MonthRow(year=2026, months=[30.0] * 9 + [None] * 3)]),
        IllnessesPlot(years=[IllnessYear(year=2026, illnesses=1, days=4)], rows=[
            IllnessRow(id="i_illness00001", first_day=TODAY, last_day=TODAY + timedelta(days=3), days=4, site="chest"),
            IllnessRow(id="i_illness00002", site="flu"),
        ]),
        MonthRunningPlot(month=date(2026, 9, 1), today=date(2026, 9, 2), values=[0.75, 1.5] + [None] * 28),
        AiCurvePlot(sport="bike", unit="W", start=TODAY, end=TODAY, days=[TODAY], agents=[3],
                    lines=[EstimatedLine(anchor="20min", shown=True, medians=[260.0], lows=[255.0], highs=[268.0])],
                    efforts=[AllOutDot(date=TODAY, size="30 min", value=250.0)]),
        AiZonesPlot(sport="bike", unit="W", start=TODAY, end=TODAY, weeks=[TODAY],
                    limits=[[140.0], [190.0], [225.0], [262.0]], tested=[]),
    ]


def _view(plot=None) -> ViewPayload:
    return ViewPayload(options=[CardOption(
        key="all", value="438", unit="TSS", caption="This week so far, of 480 planned",
        takeaway="The last 4 whole weeks averaged 412 TSS.", plot=plot,
    )])


def test_snapshot_roundtrips_and_reads_kind():
    snap = DashboardSnapshot(generated_at=datetime(2026, 6, 15, 12, 0), views={"load.weekly": _view(_week_bars())})
    again = DashboardSnapshot.model_validate_json(snap.model_dump_json())
    assert again.schema_version == 7
    assert again.views["load.weekly"].options[0].plot.kind == "week_bars"
    assert again.views["load.weekly"].options[0].plot.bars()[2].done is None
    assert again == snap


def test_the_client_is_built_for_the_schema_written_here():
    """A tab that kept its bundle through a deploy reloads itself once when a snapshot's schema is newer
    than the one its bundle was built for (``web/src/lib/schemaReload.js``, WP24). Its constant is the
    schema written here, so a bump moves both, and a bundle never reloads for its own schema."""
    source = (ROOT / "web" / "src" / "lib" / "schemaReload.js").read_text(encoding="utf-8")
    built = re.search(r"^export const SNAPSHOT_SCHEMA = (\d+);\r?$", source, re.MULTILINE)
    assert built is not None and int(built.group(1)) == DashboardSnapshot.model_fields["schema_version"].default


def test_schema_5s_series_names_are_not_reused():
    """Schema 5 sent CTL/ATL/TSB and a trend's average and baseline as lists of dated points. Schema 6's
    columns go by other names, so a schema-5 client finds none of them and draws an empty plot, where
    it would throw on a series it read as days (WP24)."""
    assert {"history", "projection"}.isdisjoint(LoadTrajectoryPlot.model_fields)
    assert {"average", "baseline", "points"}.isdisjoint(TrendPlot.model_fields)
    assert {"weeks"}.isdisjoint(WeekBarsPlot.model_fields) and {"weeks"}.isdisjoint(IntensityWeeksPlot.model_fields)


def test_the_snapshot_has_no_headline_tiles():
    """Stats lost its three top tiles (WP24, schema 5): the snapshot has no place for them."""
    assert "headline" not in DashboardSnapshot.model_fields
    with pytest.raises(ValidationError):
        DashboardSnapshot.model_validate({
            "generated_at": "2026-06-15T12:00:00Z", "views": {},
            "headline": {"load": {"label": "Chronic load · CTL", "value": "79"}},
        })


def test_every_plot_kind_discriminates_through_the_card():
    plots = _every_plot()
    assert {p.kind.value for p in plots} == {k.value for k in PlotKind}
    for plot in plots:
        again = ViewPayload.model_validate_json(_view(plot).model_dump_json())
        assert type(again.options[0].plot) is type(plot)
        assert again.options[0].plot == plot


def test_week_columns_read_back_as_weeks_past_current_and_drafted():
    bars = _week_bars().bars()
    assert [(w.start, w.state, w.done, w.planned) for w in bars] == [
        (date(2026, 9, 21), "past", 400.0, None), (date(2026, 9, 28), "current", 60.0, 452.0),
        (date(2026, 10, 5), "drafted", None, 480.0),
    ]
    with pytest.raises(ValueError):
        WeekBarsPlot(unit="h", today=TODAY, start=TODAY, current=0, done=[1.0], planned=[]).bars()


def test_a_trend_reads_its_steps_back_as_days_or_weeks():
    daily = TrendPlot(start=TODAY, end=TODAY + timedelta(days=1), values=[1.0, None])
    assert [(p.date, p.value) for p in trend_points(daily)] == [(TODAY, 1.0), (TODAY + timedelta(days=1), None)]
    weekly = TrendPlot(start=date(2026, 9, 21), end=date(2026, 9, 28), step="week", values=[1.5, 1.4])
    assert [p.date for p in trend_points(weekly)] == [date(2026, 9, 21), date(2026, 9, 28)]
    sparse = TrendPlot(start=TODAY, end=TODAY + timedelta(days=9), sparse=True, days=[0, 9], values=[74.2, 74.0],
                       weeks=WeekSeries(start=date(2026, 9, 28), values=[74.1, None]))
    assert [(p.date, p.value) for p in trend_points(sparse)] == [(TODAY, 74.2), (TODAY + timedelta(days=9), 74.0)]


@pytest.mark.parametrize("fields", [
    {"sparse": True, "values": [1.0]},  # a sparse trend with no days
    {"days": [0], "values": [1.0]},  # days on a dense one
    {"sparse": True, "days": [0, 1], "values": [1.0]},  # a day short of a reading
    {"values": [1.0, 2.0], "average": [1.0]},  # an average off the readings' steps
])
def test_a_trend_keeps_its_shape(fields):
    with pytest.raises(ValidationError):
        TrendPlot(start=TODAY, end=TODAY, **fields)


def _rows_view(**fields) -> dict:
    return {
        "rows": [{"key": "sport", "label": "Sport", "chips": [{"key": "run", "label": "Run"},
                                                            {"key": "bike", "label": "Bike"}]}],
        "options": [{"key": "run", "chips": {"sport": "run"}, "takeaway": "t"},
                    {"key": "bike", "chips": {"sport": "bike"}, "takeaway": "t"}],
        **fields,
    }


def test_a_card_names_each_options_chips_on_its_rows_and_its_ranges():
    view = ViewPayload.model_validate(_rows_view(
        ranges=[{"key": "3m", "start": "2026-07-01"}, {"key": "6m", "start": "2026-04-01"}], default_range="3m",
    ))
    assert [row.key for row in view.rows] == ["sport"] and view.default_range == "3m"
    option = view.options[0].model_copy(update={"by_range": {"6m": OptionText(takeaway="Six.")}})
    assert [option_at(option, key).takeaway for key in ("6m", "3m", None)] == ["Six.", "t", "t"]


@pytest.mark.parametrize("fields", [
    {"options": [{"key": "run", "chips": {}, "takeaway": "t"}]},  # an option naming no chip on a row
    {"options": [{"key": "run", "chips": {"sport": "swim"}, "takeaway": "t"}]},  # a chip its row lacks
    {"options": [{"key": "run", "chips": {"sport": "run"}, "takeaway": "t"},
                 {"key": "run", "chips": {"sport": "bike"}, "takeaway": "t"}]},  # two options one key
    {"ranges": [{"key": "3m", "start": "2026-07-01"}], "default_range": "3m"},  # a row of one range
    {"ranges": [{"key": "3m", "start": "2026-07-01"}, {"key": "6m", "start": "2026-04-01"}],
     "default_range": "1y"},  # opening on a range it does not offer
    {"default_range": "3m"},  # a default with no row
])
def test_a_card_that_does_not_hold_together_is_refused(fields):
    with pytest.raises(ValidationError):
        ViewPayload.model_validate(_rows_view(**fields))


def test_a_row_holds_two_chips_at_least_and_a_card_two_rows_at_most():
    with pytest.raises(ValidationError):
        ChipRow(key="sport", label="Sport", chips=[Chip(key="run", label="Run")])
    row = ChipRow(key="sport", label="Sport", chips=[Chip(key="run", label="Run"), Chip(key="bike", label="Bike")])
    with pytest.raises(ValidationError):
        ViewPayload(rows=[row, row, row], options=[CardOption(key="a", takeaway="t")])
    assert RangeChip(key="2y", start=TODAY).key == "2y"


def test_an_option_with_no_plot_round_trips_and_says_why():
    view = ViewPayload(options=[CardOption(key="all", takeaway="No HRV data yet in this window.")])
    again = ViewPayload.model_validate_json(view.model_dump_json())
    assert again.options[0].plot is None and again.options[0].value is None


def test_a_view_needs_an_option():
    with pytest.raises(ValidationError):
        ViewPayload(options=[])


def test_a_takeaway_is_required_on_every_option():
    with pytest.raises(ValidationError):
        CardOption(key="all")


@pytest.mark.parametrize(("model", "field"), [
    (ViewPayload, {"options": [{"key": "a", "takeaway": "t"}], "coverage": "90 days"}),
    (ViewPayload, {"options": [{"key": "a", "takeaway": "t", "label": "A"}]}),
    (WeekBarsPlot, {"unit": "h", "today": TODAY, "start": TODAY, "current": 0, "weeks": []}),
])
def test_rejects_unknown_fields(model, field):
    with pytest.raises(ValidationError):
        model.model_validate(field)


def test_an_unknown_plot_kind_is_refused():
    with pytest.raises(ValidationError):
        ViewPayload.model_validate({"options": [
            {"key": "a", "takeaway": "t", "plot": {"kind": "donut", "labels": [], "values": []}},
        ]})
    assert {"line", "bars", "stacked_bars", "scatter", "table", "season_map", "block_plan"}.isdisjoint(
        k.value for k in PlotKind
    )


def test_a_trend_is_dense_unless_it_says_sparse():
    plot = TrendPlot(start=TODAY, end=TODAY)
    assert plot.sparse is False and plot.unit is None and plot.averages is None and plot.baselines is None


def test_a_month_running_total_has_a_value_for_each_of_its_days():
    """The Coach cost card's month (``traen.app.coach_cost``): a value a day of that month, so the chart's x is
    the day; September's 30 pass in `_every_plot`."""
    with pytest.raises(ValidationError, match="a value for each of its days"):
        MonthRunningPlot(month=date(2026, 9, 1), values=[0.0] * 31)
