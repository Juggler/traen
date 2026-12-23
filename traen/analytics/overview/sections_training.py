"""The overview's long-view sections: volume and load by year, month and week, the
intensity distribution over the whole history, performance markers, and wellness.

``load``, ``ctl``, ``atl`` and ``tsb`` are the stored load and its curve, the numbers
``training_load`` and the ``fitness`` table give, so the overview has one fitness number
(WORKLOG D228). The stored load put years on different scales, so the yearly and monthly tables,
which compare years, also give the FIXED yardstick (``fixed_load``: each run and ride re-scored
from its measurements against today's anchors) in their own ``fx_`` columns, and their legends say
which is which; the weekly table, the recent weeks, gives the stored load alone.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from traen.analytics.flagged_recording import flagged_count_sentence
from traen.analytics.monotony import week_ended
from traen.analytics.overview.collect import OverviewData
from traen.analytics.overview.fmt import hours, mean, mmss, r0, r1, tsv
from traen.analytics.overview.models import OverviewDepth, OverviewSection
from traen.analytics.overview.prepare import (
    _EF_RUN_BAND,
    PeriodTotals,
    Prepared,
    days_between,
    flagged_keys,
    has_hr,
    imported_note,
    indoor_run,
    kind_of,
    period_totals,
    quarter_of,
    recent_months,
    recent_weeks,
    sport_of,
)
from traen.analytics.overview.sections_context import anchor_status_of, leading_int
from traen.analytics.period_volume import calendar_years
from traen.analytics.swim_pace import SWIM_PACE_BASIS, swim_pace_s_per_100m
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.transformers.histogram import bin_value

_VOLUME_COLS = ("h", "run_h", "run_km", "bike_h", "bike_in_h", "bike_km", "swim_h", "swim_km", "str_h", "oth_h",
                "n")


def _volume_cells(p: PeriodTotals) -> list[Any]:
    def km(sport: str) -> float | None:
        value = p.km.get(sport)
        return round(value, 1) if value else None

    def h(sport: str) -> float | None:
        value = p.minutes.get(sport)
        return hours(value) if value else None

    indoor = p.indoor_minutes.get("bike")
    return [
        hours(p.total_minutes) if p.total_minutes else 0, h("run"), km("run"), h("bike"),
        hours(indoor) if indoor else None, km("bike"), h("swim"), km("swim"), h("strength"), h("other"),
        p.total_count,
    ]


def _split(loads: dict[str, float]) -> list[int | None]:
    """A period's load by sport, as the tables print it: run, bike, swim, and strength + other."""
    other = (loads.get("strength") or 0) + (loads.get("other") or 0)
    return [r0(loads.get("run")) or None, r0(loads.get("bike")) or None, r0(loads.get("swim")) or None,
            r0(other) or None]


VOLUME_LEGEND = (
    "bike_in_h = indoor riding (virtual km, included in bike_km); oth_h = other activity types (section 1); "
    "load, ctl, atl, tsb = as stored; fx_ = on the FIXED yardstick (section 4), for comparing years; "
    "load_run, load_bike, load_swim, load_oth and fx_run, fx_bike, fx_swim, fx_oth = the split by sport, "
    "oth = strength + other"
)


def yearly(data: OverviewData, prep: Prepared, depth: OverviewDepth) -> OverviewSection:
    """The calendar years and their volume as the Stats Years cards count them (``period_volume``)."""
    rows = []
    if prep.first_day is not None:
        for year, start, end in calendar_years(prep.first_day, data.today):
            p = period_totals(data, prep, label=str(year), start=start, end=end)
            observed_days = (min(end, data.today) - max(start, prep.first_day)).days + 1
            fixed_end = p.fixed_end
            rows.append([
                f"{year}" + (" YTD" if year == data.today.year else ""), *_volume_cells(p),
                r1(p.total_minutes / 60 / (observed_days / 7)) if observed_days > 0 else None, p.active_days,
                r0(p.longest_min.get("bike")) or None, r0(p.longest_min.get("run")) or None,
                r0(p.fixed_load), f"{p.on_yardstick_load / p.fixed_load:.0%}" if p.fixed_load else None,
                r0(p.fixed_peak), r0(fixed_end.ctl) if fixed_end and fixed_end.ctl is not None else None,
                r0(p.load), r0(p.ctl_peak),
            ])
    legend = (
        "h_per_wk = average weekly hours over the observed part of the year; active_d = days with any activity; "
        "long_bike/long_run = longest single ride/run in minutes; fx_load = fixed-yardstick load (resc = share of "
        "it on that yardstick: re-scored from measured power/speed, or a swim's flat rate; the rest kept as "
        "stored); fx_ctl_peak/fx_ctl_end = highest CTL and CTL on "
        "31 Dec (today for this year) on the fixed yardstick; load/ctl_peak = the stored load and "
        f"its CTL peak, on shifting bases (section 4). {VOLUME_LEGEND}."
    )
    if (imported := imported_note(data, prep)) is not None:
        legend += " " + imported
    body = legend + "\n" + tsv(
        ("year", *_VOLUME_COLS, "h_per_wk", "active_d", "long_bike", "long_run", "fx_load", "resc", "fx_ctl_peak",
         "fx_ctl_end", "load", "ctl_peak"),
        rows,
    ) if rows else "no activities"
    return OverviewSection(key="yearly", title="3. Training history by year (all activities)", body=body)


def _ef_cell(p: PeriodTotals, key: str) -> str | None:
    value = p.ef.get(key)
    if value is None or not value[1]:
        return None
    median, n = value
    return f"{median:.2f} ({n})"


def monthly(data: OverviewData, prep: Prepared, depth: OverviewDepth) -> OverviewSection:
    rows = []
    for start, end in recent_months(data.today, depth.months):
        p = period_totals(data, prep, label=start.strftime("%Y-%m"), start=start, end=end)
        fixed_end = p.fixed_end
        rows.append([
            start.strftime("%Y-%m"), *_volume_cells(p),
            r0(p.fixed_load), *_split(p.fixed_sport_load), r0(fixed_end.ctl) if fixed_end else None,
            r0(fixed_end.tsb) if fixed_end else None, r0(p.load), p.best_20min_w, p.best_5min_w,
            mmss(p.best_run_3k_s), p.vo2max.get("run"), p.vo2max.get("bike"), _ef_cell(p, "bike_out"),
            _ef_cell(p, "bike_in"), _ef_cell(p, "run"),
        ])
    yard = prep.fixed.yardstick
    band = []
    if yard.ftp_w:
        band.append(f"rides >= 30 min at 55-75 % of today's FTP ({0.55 * yard.ftp_w:.0f}-{0.75 * yard.ftp_w:.0f} W)")
    if yard.threshold_speed:
        low, high = _EF_RUN_BAND
        band.append(
            f"outdoor runs >= 20 min at {low * 100:.0f}-{high * 100:.0f} % of today's threshold speed "
            f"({mmss(1000 / (low * yard.threshold_speed))}-{mmss(1000 / (high * yard.threshold_speed))}/km)"
        )
    legend = (
        "fx_ctl/fx_tsb at month end; bike20/bike5 = best 20-/5-min power in any ride that month (not spike-filtered); "
        "run3k = fastest 3 km inside any outdoor run (treadmill and GPS-artefact runs left out); vo2_run/vo2_bike "
        "= Garmin's VO2max estimate (last of the month); ef_bo/ef_bi/ef_run = aerobic efficiency over every "
        f"session in one fixed aerobic band — {'; '.join(band)} — as median NP/avg HR (outdoor / indoor rides) "
        "or speed in m/min / avg HR (runs), with the number of sessions in brackets; other columns as in section 3"
    )
    months = recent_months(data.today, depth.months)
    strapped = [prep.day_of[a.id] for a in data.activities if a.strap_hr is not None]
    if strapped:
        legend += (
            f"; from {min(strapped):%Y-%m} a run whose recording says so counts only the HR its chest strap measured "
            "well (before, a dry strap's and the wrist's readings too), which moves ef_run by itself"
        )
    # The columns this legend speaks for read rides and runs only (science post review of #669, Must 2).
    flagged = flagged_keys(data, prep, since=months[0][0], sports=("bike", "run")) if months else []
    if flagged:
        legend += (
            "; " + flagged_count_sentence(
                len(flagged), "left out of bike20, bike5, run3k, vo2 and ef (never a best, a VO2max reading or "
                "an efficiency)", keys=flagged,
            )
            + "; a later row may still carry the VO2max value the device moved after a flagged recording"
        )
    body = legend + "\n" + tsv(
        ("month", *_VOLUME_COLS, "fx_load", "fx_run", "fx_bike", "fx_swim", "fx_oth", "fx_ctl", "fx_tsb",
         "load", "bike20", "bike5", "run3k", "vo2_run", "vo2_bike", "ef_bo", "ef_bi", "ef_run"),
        rows,
    )
    return OverviewSection(
        key="monthly", title=f"5. Monthly volume, load and fitness markers (last {depth.months} months)", body=body
    )


def weekly(data: OverviewData, prep: Prepared, depth: OverviewDepth) -> OverviewSection:
    rows = []
    previous_ctl: float | None = None
    weeks = recent_weeks(data.today, depth.weeks + 1)
    for index, (start, end) in enumerate(weeks):
        # Foster's monotony and strain are a whole week's (E-S136, D176): none for the running one.
        p = period_totals(data, prep, label=start.isoformat(), start=start, end=end,
                          with_monotony=week_ended(end, data.today))
        point = p.end_point
        ctl = point.ctl if point else None
        if index == 0:
            previous_ctl = ctl
            continue
        iso = start.isocalendar()
        rows.append([
            f"{iso.year}-W{iso.week:02d}", *_volume_cells(p), p.active_days,
            r0(p.load), *_split(p.sport_load), r0(ctl), r0(point.atl) if point else None,
            r0(point.tsb) if point else None,
            r1(ctl - previous_ctl) if ctl is not None and previous_ctl is not None else None,
            r1(p.monotony), r0(p.strain),
        ])
        previous_ctl = ctl
    legend = (
        "ISO weeks (Mon-Sun), the last one still running; active_d = days with any activity; ctl/atl/tsb at week "
        "end (today for the running week); d_ctl = CTL change over the week; mono = mean/SD of an ended week's 7 "
        "daily loads (none for the running week), strain = load x the unrounded mono; other columns as in section 3"
    )
    body = legend + "\n" + tsv(
        ("week", *_VOLUME_COLS, "active_d", "load", "load_run", "load_bike", "load_swim", "load_oth",
         "ctl", "atl", "tsb", "d_ctl", "mono", "strain"),
        rows,
    )
    return OverviewSection(key="weekly", title=f"6. Weekly volume and load (last {depth.weeks} weeks)", body=body)


#: Coggan's power zones as fractions of FTP, and Friel's run pace zones as
#: fractions of threshold SPEED (Z5 merges his 5a-5c) — the yardsticks the
#: whole-history distribution is read on.
_COGGAN = (0.55, 0.75, 0.90, 1.05, 1.20)
_FRIEL_SPEED = (0.78, 0.88, 0.94, 1.01)
_HR_ZONES = ("Z1", "Z2", "Z3", "Z4", "Z5")


def _zone_index(value: float, edges: list[float]) -> int:
    for index, edge in enumerate(edges):
        if value < edge:
            return index
    return len(edges)


def _hr_zone_minutes(dist: Any) -> dict[str, float]:
    out: dict[str, float] = defaultdict(float)
    if isinstance(dist, dict):
        for key, minutes in dist.items():
            if isinstance(minutes, (int, float)):
                name = "Z5" if key.startswith("Z5") else key
                if name in _HR_ZONES:
                    out[name] += minutes
    return out


def _pct(part: float, whole: float) -> str | None:
    return f"{part / whole:.0%}" if whole else None


def _unless_current(data: OverviewData, field: str) -> str:
    """``, stale`` (the anchor's one status, ``threshold_state.status``) when a yardstick anchor is not current,
    else nothing: a stale-admitted pace scores the tables as a current one does, and the caption says which it is
    (WORKLOG D247)."""
    status = anchor_status_of(data, field)
    return f", {status}" if status not in (None, "current") else ""


def zone_seconds(activity: Any, yard: Any) -> tuple[str, list[float]] | None:
    """One ride's seconds in each Coggan zone of today's FTP, or one run's in each Friel
    pace zone of today's threshold speed (standing and walking left out), from its
    per-second histogram — the binning this section reports by quarter, and the block
    review per week. None for any other session, or one without a histogram, an anchor
    or a single bin it could place."""
    sport = sport_of(activity)
    hist = activity.intensity_histogram if isinstance(activity.intensity_histogram, dict) else None
    if sport not in ("bike", "run") or not hist or not isinstance(hist.get("bins"), dict):
        return None
    width = float(hist.get("bin_width") or 1)
    if sport == "bike" and hist.get("metric") == "power" and yard.ftp_w:
        edges, skip_standing = [f * yard.ftp_w for f in _COGGAN], False
    elif sport == "run" and hist.get("metric") == "speed" and yard.threshold_speed:
        edges, skip_standing = [f * yard.threshold_speed for f in _FRIEL_SPEED], True
    else:
        return None
    seconds = [0.0] * (len(edges) + 1)
    placed = False
    for key, value_seconds in hist["bins"].items():
        if skip_standing and key.startswith("<"):
            continue  # standing or walking
        value = bin_value(key, width)
        if value is not None:
            seconds[_zone_index(value, edges)] += value_seconds
            placed = True
    return (sport, seconds) if placed else None


def intensity(data: OverviewData, prep: Prepared, depth: OverviewDepth) -> OverviewSection:
    lines: list[str] = []
    yard = prep.fixed.yardstick
    power: dict[str, list[float]] = defaultdict(lambda: [0.0] * (len(_COGGAN) + 1))
    speed: dict[str, list[float]] = defaultdict(lambda: [0.0] * (len(_FRIEL_SPEED) + 1))
    hr: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    power_edges = [f * yard.ftp_w for f in _COGGAN] if yard.ftp_w else None
    speed_edges = [f * yard.threshold_speed for f in _FRIEL_SPEED] if yard.threshold_speed else None
    for a in data.activities:
        sport = sport_of(a)
        if sport not in ("bike", "run"):
            continue
        q = quarter_of(prep.day_of[a.id])
        if has_hr(a):  # a session without HR has no time in an HR zone, whatever its table says
            for zone, minutes in _hr_zone_minutes(a.zone_distribution).items():
                hr[(q, sport)][zone] += minutes
        zoned = zone_seconds(a, yard)
        if zoned is not None:
            target = power if zoned[0] == "bike" else speed
            for index, seconds in enumerate(zoned[1]):
                target[q][index] += seconds

    if power and power_edges:
        bounds = [r0(e) for e in power_edges]
        lines.append(
            f"bike power — share of riding time in Coggan zones of today's FTP {yard.ftp_w:.0f} W"
            f"{_unless_current(data, 'ftp')} (Z1 "
            f"<{bounds[0]} W, Z2 {bounds[0]}-{bounds[1]}, Z3 {bounds[1]}-{bounds[2]}, Z4 {bounds[2]}-{bounds[3]}, "
            f"Z5 {bounds[3]}-{bounds[4]}, Z6 >{bounds[4]}), from every ride's per-second power histogram; one "
            "fixed yardstick for all years; coasting counts in Z1; h = hours with power data:"
        )
        rows = []
        for q in sorted(power):
            total = sum(power[q])
            rows.append([q, r1(total / 3600), *(_pct(s, total) for s in power[q])])
        lines.append(tsv(("quarter", "h", "Z1", "Z2", "Z3", "Z4", "Z5", "Z6"), rows))
    if speed and speed_edges:
        paces = [mmss(1000 / e) for e in speed_edges]
        lines.append(
            f"run pace — share of moving time in Friel pace zones of threshold pace {mmss(1000 / yard.threshold_speed)}"
            f"/km (today's load anchor{_unless_current(data, 'threshold_speed')}): Z1 slower than {paces[0]}/km, "
            f"Z2 {paces[0]}-{paces[1]}, Z3 "
            f"{paces[1]}-{paces[2]}, Z4 {paces[2]}-{paces[3]}, Z5 faster than {paces[3]}; from every run's "
            "per-second speed histogram (standing below 1 m/s left out; treadmill speed is the watch's estimate; "
            "grade not adjusted); h = hours:"
        )
        rows = []
        for q in sorted(speed):
            total = sum(speed[q])
            rows.append([q, r1(total / 3600), *(_pct(s, total) for s in speed[q])])
        lines.append(tsv(("quarter", "h", "Z1", "Z2", "Z3", "Z4", "Z5"), rows))
    if hr and depth.intensity_hr:
        lines.append(
            "heart rate — share of time in the Friel HR zones each session's stored zone table uses (% of LTHR: "
            "run Z1 <85, Z2 85-90, Z3 90-95, Z4 95-100, Z5 >100; bike Z1 <81, Z2 81-90, Z3 90-94, Z4 94-100, Z5 "
            ">100), sessions with HR only (of a run its chest strap measured in part, those minutes). Each session "
            "was zoned against the LTHR it was scored with, which moved over the years (section 4), so the HR shares "
            "are NOT on one yardstick — the power and pace tables are; h = hours with HR:"
        )
        rows = []
        for q in sorted({q for q, _ in hr}):
            row: list[Any] = [q]
            for sport in ("run", "bike"):
                zones = hr.get((q, sport), {})
                total = sum(zones.values())
                row.append(r1(total / 60) if total else None)
                row += [_pct(zones.get(z, 0.0), total) for z in _HR_ZONES]
            rows.append(row)
        lines.append(tsv(("quarter", "run_h", "rZ1", "rZ2", "rZ3", "rZ4", "rZ5", "bike_h", "bZ1", "bZ2", "bZ3",
                          "bZ4", "bZ5"), rows))
    if not lines:
        lines.append("no zone or histogram data")
    return OverviewSection(key="intensity", title="7. Intensity distribution over the whole history, by quarter",
                           body="\n".join(lines))


#: A swim average slower than this, or faster than the next, is a recording
#: artefact (a wrong pool length, a GPS glitch) rather than a swim.
_SWIM_PACE_RANGE_S = (60.0, 240.0)


def _with_date(value: Any, source_date: str | None) -> str | None:
    if value is None:
        return None
    return f"{value} ({source_date[5:]})" if source_date else str(value)


def performance(data: OverviewData, prep: Prepared, depth: OverviewDepth) -> OverviewSection:
    lines: list[str] = []
    labels = [w.label for w in data.curve_windows]

    bike_rows = []
    for label in labels:
        curve = data.curves.get(("bike", label))
        if curve is None or not curve.rows:
            continue
        best = {row["anchor"]: (row["best_power_w"], row.get("source_date")) for row in curve.rows}
        bike_rows.append([label, leading_int(curve.coverage), *(
            _with_date(*best[a]) if a in best else None
            for a in ("5s", "30s", "1min", "3min", "5min", "12min", "20min", "60min")
        )])
    if bike_rows:
        lines.append(
            "bike best power in W (date MM-DD) per window — observed maxima from the power stream, indoor and "
            "outdoor, not modelled and not spike-filtered; n = rides with power data in the window:"
        )
        lines.append(tsv(("window", "n", "5s", "30s", "1min", "3min", "5min", "12min", "20min", "60min"),
                         bike_rows))

    by_id = {str(a.id): a for a in data.activities}

    def treadmill(activity_id: str | None) -> bool:
        source = by_id.get(str(activity_id)) if activity_id else None
        return source is not None and indoor_run(data, source)

    run_rows = []
    excluded: list[str] = []
    too_fast: list[str] = []
    for label in labels:
        curve = data.curves.get(("run", label))
        if curve is None or not curve.rows:
            continue
        best = {
            row["anchor"]: (row["best_time"], (row.get("source_date") or "") + (
                " tm" if treadmill(row.get("source_activity_id")) else ""
            ))
            for row in curve.rows
        }
        run_rows.append([label, leading_int(curve.coverage), *(
            _with_date(*best[a]) if a in best else None
            for a in ("400m", "800m", "1km", "1mile", "3km", "5km", "10km")
        )])
        # The curve's own counts: the runs it left out for an artefact, and the runs it kept with
        # an effort dropped as faster than world-record pace; each said only when there is one.
        # The flagged recordings are said apart, below (WP34 wording rule 2).
        if curve.artefacts:
            excluded.append(f"{label} {curve.artefacts}")
        if curve.too_fast:
            too_fast.append(f"{label} {curve.too_fast}")
    if run_rows:
        lines.append(
            "run best times (date MM-DD; tm = from a treadmill or other indoor run, whose speed the watch "
            "estimates) per window — "
            "the fastest rolling segment of that distance inside any run, not race results; GPS-spike-filtered, "
            "but a glitch the filter misses can survive; n = runs with second-by-second data in the window:"
        )
        lines.append(tsv(("window", "n", "400m", "800m", "1km", "1mile", "3km", "5km", "10km"), run_rows))
    if excluded:
        lines.append("runs left out of the curve for a GPS speed spike or sensor artefact: " + ", ".join(excluded))
    if too_fast:
        lines.append("runs with an effort dropped as faster than world-record pace: " + ", ".join(too_fast))
    # Counted by the curves themselves, so only the recordings with a stored peak (the ones a curve would
    # have read): the calendar-year windows are disjoint and hold every one, so each is named once however
    # many windows left it out (science post review of #669, Should 2), by its activity_key.
    on_curves = list(dict.fromkeys(
        activity_id for (_sport, label), curve in data.curves.items()
        if curve is not None and label[:4].isdigit() for activity_id in curve.flagged_ids
    ))
    if on_curves:
        on_curves = sorted(on_curves, key=lambda i: (str(by_id[i].started_at) if i in by_id else "~", i))
        keys = [data.activity_keys.get(by_id[i].raw_activity_id, i) if i in by_id else i for i in on_curves]
        lines.append(flagged_count_sentence(len(keys), "left out of the bike and run curves above", keys=keys))

    swims: dict[tuple[int, str], list[tuple[Any, float | None]]] = defaultdict(list)
    swim_flags: list[Any] = []
    for a in data.activities:
        if sport_of(a) != "swim" or not a.distance_km:
            continue
        pace = swim_pace_s_per_100m(a)
        if pace is not None and not _SWIM_PACE_RANGE_S[0] <= pace <= _SWIM_PACE_RANGE_S[1]:
            continue
        # A flagged swim counts in n and km but sets no pace (census ruling 7), as does a log with none.
        flagged = athlete_flagged(a.anomalies)
        if flagged:
            swim_flags.append(a)
        swims[(prep.day_of[a.id].year, kind_of(data, a) or "unknown")].append((a, None if flagged else pace))
    if swims:
        rows = []
        for (year, kind), items in sorted(swims.items()):
            paces = sorted(p for _, p in items if p is not None)
            rows.append([year, kind, len(items), r1(sum(a.distance_km for a, _ in items)),
                         mmss(paces[0]) if paces else None, mmss(paces[len(paces) // 2]) if paces else None,
                         r1(mean(a.distance_km for a, _ in items))])
        legend = (
            f"swims per year and source — pace per 100 m = {SWIM_PACE_BASIS}; a log with no report or an untimed "
            "rep has none and counts in n and km only. typed-in = typed into Garmin Connect by hand: one duration "
            "(wall rest included) and one distance, nothing else exists for them; hand-logged = dashboard log; "
            "imported = the athlete's own pre-device log (a duration and a distance); pool/open water = device "
            "recordings (open water = GPS distance). Averages outside 1:00-4:00/100 m are left out as recording "
            "errors"
        )
        if swim_flags:
            keys = [data.activity_keys.get(a.raw_activity_id, str(a.id)) for a in swim_flags]
            legend += "; " + flagged_count_sentence(
                len(keys), "counted in n and km but left out of best_avg and median_avg", keys=keys,
            )
        lines.append(legend + ":")
        lines.append(tsv(("year", "source", "n", "km", "best_avg", "median_avg", "mean_km"), rows))
    return OverviewSection(key="performance", title="8. Performance markers", body="\n".join(lines))


#: The monthly wellness columns: the overnight readings (``wellness_view.OVERNIGHT_METRICS``), the weigh-ins and
#: Garmin's endurance score, a fitness marker. Garmin's composites are the ``wellness`` tool's, when named (WORKLOG
#: D234), as in the daily table: its sleep score folds in HRV and is unvalidated (E-S216), and its stress and Body
#: Battery are computed from the same heart-rate and HRV signal as the cardiac readings.
_WELLNESS_METRICS = (
    ("overnight_hrv", "hrv"), ("resting_hr", "rhr"), ("sleep_duration", "sleep_h"), ("weight", "kg"),
    ("endurance_score", "endur"),
)


def wellness_value(metric: str, value: float | None) -> Any:
    if value is None:
        return None
    if metric == "sleep_duration":
        return r1(value / 60.0)
    if metric == "weight":
        return r1(value)
    return r0(value)


def wellness_monthly(data: OverviewData, prep: Prepared, depth: OverviewDepth) -> OverviewSection:
    rows = []
    for start, end in recent_months(data.today, depth.months):
        values: dict[str, list[float]] = defaultdict(list)
        days = 0
        for day in days_between(start, min(end, data.today)):
            observed = prep.wellness_by_day.get(day)
            if observed:
                days += 1
                for metric, value in observed.items():
                    values[metric].append(value)
        rows.append([
            start.strftime("%Y-%m"), days or None, len(values.get("weight", [])) or None,
            *(wellness_value(m, mean(values.get(m, []))) for m, _ in _WELLNESS_METRICS),
        ])
    legend = (
        "monthly means over the days observed (Garmin): hrv = overnight HRV ms, rhr = resting HR, sleep_h, "
        "kg = scale weigh-ins (wi = how many), endur = Garmin endurance score; days = days with any reading"
    )
    body = legend + "\n" + tsv(("month", "days", "wi", *(label for _, label in _WELLNESS_METRICS)), rows)
    return OverviewSection(key="wellness", title=f"9. Wellness by month (last {depth.months} months)", body=body)
