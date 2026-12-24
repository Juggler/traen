"""The overview's context sections: the header, data coverage, the thresholds, and how
load was scored over time."""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict
from typing import Any

from traen.analytics.efficiency import intensity_ratio_basis
from traen.analytics.flagged_recording import FLAGGED_MARK, flagged_count_sentence, flagged_row_legend
from traen.analytics.overview.collect import OverviewData
from traen.analytics.overview.fmt import clip, mean, mmss, r0, r1, tsv
from traen.analytics.overview.models import OverviewDepth, OverviewSection
from traen.analytics.overview.prepare import (
    TEST_TITLE,
    Prepared,
    has_hr,
    imported_note,
    kind_of,
    moving_seconds,
    quarter_of,
    sport_of,
)
from traen.analytics.swim_pace import SWIM_PACE_BASIS, swim_pace_s_per_100m
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.analytics.threshold_state.config import STALENESS_BANDS
from traen.analytics.threshold_state.status import LOAD_USE, SYNC_USE, AnchorStatus
from traen.analytics.threshold_state.view import ServedBand, distinct_evidence
from traen.analytics.threshold_state.vocabulary import anchor_for, anchor_name, field_name, sport_word
from traen.analytics.zones_view import LOAD_ANCHOR_FIELDS_BY_SPORT, RESOLVER_TO_ANCHOR
from traen.db.models import AnchorId, AnchorSport
from traen.intensity_resolver import canonical_of
from traen.swim_load import SWIM_TSS_PER_HOUR
from traen.timezone import athlete_local
from traen.transformers.domain_classifier import (
    RATIO_BASIS_AVG_POWER,
    RATIO_BASIS_HR,
    RATIO_BASIS_NP,
    RATIO_BASIS_SPEED,
)

#: Sync findings about the PLAN (a planned session nothing was recorded for) are
#: plan compliance, which the overview leaves out; the rest are data quality.
_PLAN_FINDINGS = {"PLANNED_NOT_RECORDED"}


def _sync_text(data: OverviewData) -> str:
    """The last sync that finished, with what failed inside it when it was degraded, and a newer
    attempt that failed: what ``sync_status`` states, each attempt once (``sync_health.last_sync``).

    ``completed_at`` reads back naive UTC: a bare ``.astimezone`` took it for process-local time,
    an identity under the deployment's Copenhagen zone, so the line printed the UTC clock face as
    "local" (BH-38). ``athlete_local`` stamps it UTC first."""
    runs, zone = data.last_sync, data.now_local.tzinfo
    if runs.latest is None:
        return "no sync recorded"
    finished, failed = runs.finished, runs.failed_attempt
    if finished is None:
        text = "no sync has finished"
    else:
        text = (f"last sync {athlete_local(finished.completed_at, zone):%Y-%m-%d %H:%M} local "
                f"(window through {runs.window_end})")
        if failures := finished.failures():
            text += ", degraded: " + ", ".join(f"{name} {n}" for name, n in failures.items())
    if failed is not None:
        text += f"; newest attempt {athlete_local(failed.completed_at, zone):%Y-%m-%d %H:%M} local failed"
    return text


def _ranked(counter: Counter) -> list[tuple[Any, int]]:
    """A counter's items, most first, a tie in name order. ``most_common`` breaks a tie by
    first insertion, which follows the activities' start time and then their random row id, so
    the same history could print its sports in a different order from one read to the next."""
    return sorted(counter.items(), key=lambda item: (-item[1], str(item[0])))


#: A wellness series counts as starting late when its first value comes this long
#: after the first value of any series — a day apart is the same watch.
_LATE_SERIES_DAYS = 30

#: The wellness series the mirror stores — anything else (sleep stages, SpO2,
#: training readiness, body composition) is not synced, so it cannot be missing here.
_WELLNESS_STORED = (
    "overnight HRV, Garmin's 7-day HRV average, resting HR, sleep duration/efficiency/score, stress, body "
    "battery high/low, scale weight, Garmin endurance score"
)


#: The units and load definitions every table below relies on — one sentence.
CONVENTIONS = (
    "Conventions: dates are athlete-local; h = hours, min = minutes (the recorded timer duration); "
    "distance km; run pace min:ss per km, swim pace min:ss per 100 m; power W; HR bpm. load = TSS-scale "
    "session load (1 h at threshold = 100; a swim's is a flat rate on its full time) as stored, on the basis "
    "of its day, the load training_load reads; an fx_ column is the same on ONE fixed yardstick, for comparing "
    "years (section 4). CTL/ATL = 42-/7-day exponentially weighted "
    "daily load over all sports; TSB = CTL - ATL. Tables are tab-separated; an empty cell means no data."
)


def as_of_line(data: OverviewData) -> str:
    iso = data.today.isocalendar()
    return (
        f"As of {data.today.strftime('%a')} {data.today.isoformat()} (ISO week {iso.year}-W{iso.week:02d}); "
        f"athlete timezone {data.zone_name}; generated {data.now_local.strftime('%Y-%m-%d %H:%M')} local."
    )


def header(data: OverviewData) -> str:
    who = data.subject or "the CLI's default athlete"
    return "\n".join([
        f"# ATHLETE OVERVIEW — {who}",
        as_of_line(data),
        (
            "Content: measured data only — device-synced activities and wellness (Garmin), the sessions logged "
            "as done, and what the system derives from them (load model, threshold pipeline, zones, curves). By "
            "design it holds no declared profile (age, sex, height), no goals or season plan, no planned sessions, "
            "and none of the athlete's own words (check-ins, comments, RPE, notes, injury reports)."
        ),
        CONVENTIONS,
    ])


def coverage(data: OverviewData, prep: Prepared, depth: OverviewDepth) -> OverviewSection:
    lines: list[str] = []
    acts = data.activities
    if acts:
        hand = sum(1 for a in acts if a.raw_activity_id in data.manual_raw_ids)
        typed = sum(1 for a in acts if a.raw_activity_id in data.source_manual_ids)
        imported = sum(1 for a in acts if a.raw_activity_id in data.imported_raw_ids)
        by_sport = Counter(sport_of(a) for a in acts)
        lines.append(
            f"activities: {len(acts)} from {prep.first_day} to {prep.last_day} — "
            f"{len(acts) - hand - typed - imported} recorded by a device, {typed} typed into Garmin Connect by hand "
            "(duration and distance only), "
            + (f"{imported} imported from the athlete's own pre-device log (duration and distance only), "
               if imported else "")
            + f"{hand} logged on the dashboard; by sport: "
            + ", ".join(f"{s} {n}" for s, n in _ranked(by_sport))
        )
        types: dict[str, Counter] = defaultdict(Counter)
        for a in acts:
            types[sport_of(a)][kind_of(data, a) or "unknown"] += 1
        lines.append(
            "source activity types (indoor = virtual/indoor/treadmill; typed-in = no recording behind it): "
            + "; ".join(
                f"{sport}: " + ", ".join(f"{k} {n}" for k, n in _ranked(types[sport]))
                for sport, _ in _ranked(by_sport)
            )
        )
    else:
        lines.append("activities: none recorded")

    latest_wellness = max((d for d, _, _ in data.wellness), default=None)
    lines.append(f"latest activity {prep.last_day}; latest wellness {latest_wellness}; {_sync_text(data)}")
    late = [f for f in (data.sync_health.findings if data.sync_health else []) if f.code == "LATE_ARRIVAL"]
    if prep.last_day is not None and prep.last_day < data.today:
        gap = (data.today - prep.last_day).days
        lines.append(
            f"no activity is recorded for the last {gap} day(s) ({prep.last_day + dt.timedelta(days=1)} to "
            f"{data.today})"
            + ("; activities have arrived up to a week late recently (below), so these days may still fill in"
               if late else "")
        )

    series: dict[str, list[dt.date]] = defaultdict(list)
    for day, metric, _ in data.wellness:
        series[metric].append(day)
    if series:
        lines.append(
            "wellness, days with a value (first one): "
            + ", ".join(f"{m} {len(days)} ({min(days)})" for m, days in sorted(series.items()))
        )
        # Why a series starts when it does: days fetched before its first value and
        # recorded empty mean the source had nothing (the device did not record it); no
        # rows at all before it mean the sync only began collecting it then.
        earliest_empty: dict[str, dt.date] = {}
        for metric, _, _, first in data.wellness_unobserved:
            earliest_empty[metric] = min(first, earliest_empty.get(metric, first))
        start = min(min(days) for days in series.values())
        late = {m: min(days) for m, days in series.items() if (min(days) - start).days > _LATE_SERIES_DAYS}
        recorded_late = sorted(m for m, first in late.items() if earliest_empty.get(m, first) < first)
        collected_late = sorted(m for m, first in late.items() if earliest_empty.get(m, first) >= first)
        if recorded_late or collected_late:
            lines.append(
                "before its first value a series was "
                + "; ".join(part for part in (
                    "fetched and empty at the source — the device did not record it — for " + ", ".join(recorded_late)
                    if recorded_late else "",
                    "not collected by the sync until that day for " + ", ".join(collected_late)
                    if collected_late else "",
                ) if part)
            )
    lines.append(f"wellness stored at all: {_WELLNESS_STORED}. Nothing else (sleep stages, SpO2, readiness, "
                 "body composition) is synced.")

    if data.sync_health is not None:
        for finding in data.sync_health.findings:
            if finding.code in _PLAN_FINDINGS:
                continue
            # Named by its kind, as sync_status lists it: a kept self-report beside a recording
            # (MANUAL_OVERLAP_KEPT) is an adherence finding, the rest the sync's.
            lines.append(f"{finding.kind} finding [{finding.severity}] {finding.code}: {clip(finding.detail, 300)}")
    races = [a for a in acts if a.raw_activity_id in data.source_race_ids]
    if races:
        lines.append(
            "activities the source marks as races: "
            + "; ".join(f"{prep.day_of[a.id]} {sport_of(a)} {clip(a.title, 40)}" for a in races)
        )
    else:
        lines.append("race flags: no activity is marked as a race in the source data; best efforts are training "
                     "maxima unless a title says otherwise")

    window_start = data.today - dt.timedelta(days=89)
    recent = [a for a in acts if prep.day_of[a.id] >= window_start]
    if recent:
        measured = [a for a in recent if has_hr(a)]
        sources = Counter((a.hr_source.value if a.hr_source else "unclassified") for a in measured)
        no_hr = Counter(sport_of(a) for a in recent if not has_hr(a) and sport_of(a) in ("run", "bike", "swim"))
        part = [a for a in measured if not a.avg_hr]
        lines.append(
            "HR source, last 90 d (activities with HR): "
            + (", ".join(f"{k} {v}" for k, v in _ranked(sources)) or "none")
            + ("; without HR: " + ", ".join(f"{k} {v}" for k, v in _ranked(no_hr)) if no_hr else "")
            + (f"; its chest strap measured too little of {len(part)} of them for an average, so avg_hr and max_hr are "
               "blank" if part else "")
        )
        no_power = sum(1 for a in recent if sport_of(a) == "bike" and not a.avg_power)
        if no_power:
            lines.append(f"rides without a power meter reading, last 90 d: {no_power}")
    return OverviewSection(key="coverage", title="1. Data coverage and freshness", body="\n".join(lines))


#: How the overview names each served zone system's anchor and unit. The systems
#: themselves, their zones and the anchor that sets them are
#: ``threshold_state.view.served_zone_systems``, the read ``thresholds`` publishes.
_SERVED_ANCHOR_LABEL = {
    "ftp": "FTP", "lthr_bike": "LTHR", "threshold_pace": "threshold pace", "lthr_run": "LTHR", "css": "CSS",
}
_SERVED_UNIT = {"power": "W", "heart_rate": "bpm"}
_SERVED_PACE_UNIT = {"run": "min:ss per km, fast-slow", "swim": "min:ss per 100 m, fast-slow"}


def _served_bands(field: str, anchor_value: float, bands: tuple[ServedBand, ...]) -> str:
    """``bands`` (fractions of the anchor) on ``anchor_value``: each zone's name and absolute
    bounds, an open edge an ellipsis. A pace set's fractions are of SPEED, so its bounds read
    fastest first."""
    per = _PACE_PER.get(field)
    shown = []
    for band in bands:
        name, lower, upper = band.name, band.lower, band.upper
        if per is None:
            low = str(r0(lower * anchor_value)) if lower else "…"
            high = "…" if upper is None else str(r0(upper * anchor_value))
        else:  # speed fractions: the upper speed is the fast end, the lower the slow one
            low = "…" if upper is None else mmss(per / (upper * anchor_value))
            high = mmss(per / (lower * anchor_value)) if lower else "…"
        shown.append(f"{name} {low}-{high}")
    return " | ".join(shown)


#: How a served zone line names the anchor behind its bounds, by the anchor's one status
#: (``threshold_state.status``). Only a current anchor sets zones; the others' bounds are
#: printed for reference and say so.
_SERVED_STATUS_NOTE = {
    AnchorStatus.CURRENT: "current",
    AnchorStatus.PROVISIONAL: "provisional — reference only, the pipeline sets no zones from it",
    AnchorStatus.STALE: "stale — reference only, not a current anchor",
}


def served_zone_lines(data: OverviewData) -> list[str]:
    """One line per served zone system: the zone names a session target uses with ``of``
    and their bounds, on the anchor behind them with its one status — current, the anchor
    that sets them; provisional or stale, for reference only — and the bare names where the
    anchor is unsupported (nothing on record)."""
    lines = []
    for system in data.served_zones:
        # The pipeline's name for the anchor (``threshold_pace`` is its ``threshold_speed``).
        field = canonical_of(system.of)
        label = f"{system.sport} {system.metric.replace('_', ' ')}"
        standing = data.anchor_status.get(anchor_for(system.of))
        status = standing.status if standing is not None else AnchorStatus.UNSUPPORTED
        if status is AnchorStatus.CURRENT and system.threshold is not None and system.threshold > 0:
            value: float | None = system.threshold
        else:
            value = standing.anchor.value if status in _SERVED_STATUS_NOTE and standing.anchor else None
        if value is None or value <= 0:
            names = " | ".join(band.name for band in system.bands)
            lines.append(f"{label}, of: {system.of}: {names} (unsupported — no anchor on record, so no bounds)")
            continue
        unit = _SERVED_UNIT.get(system.metric) or _SERVED_PACE_UNIT[system.sport]
        lines.append(
            f"{label}, of: {system.of} ({unit}; {_SERVED_ANCHOR_LABEL[system.of]} "
            f"{anchor_display(field, value)}, {_SERVED_STATUS_NOTE[status]}): "
            f"{_served_bands(field, value, system.bands)}"
        )
    return lines


def _anchor_rows(data: OverviewData) -> tuple[list[tuple], list[str]]:
    """Every anchor with its one status: a row for each current, provisional or stale anchor,
    naming the evidence that status rests on, and the unsupported ones' names by sport."""
    rows: list[tuple] = []
    unsupported: dict[str, list[str]] = {}
    for standing in data.anchor_status.values():
        if standing.status is AnchorStatus.UNSUPPORTED or standing.anchor is None:
            unsupported.setdefault(standing.sport_word, []).append(standing.name)
            continue
        a, c = standing.anchor, standing.confidence
        # What the pipeline sets from it: nothing from a stale or provisional anchor.
        use = []
        if standing.status is AnchorStatus.CURRENT and c is not None and c.usable_for_zone_setting:
            use.append("zones")
        if standing.status is AnchorStatus.CURRENT and c is not None and c.usable_for_session_targeting:
            use.append("targets")
        rows.append((
            standing.sport_word, standing.name, standing.status.value, standing.display,
            a.source_type.value if a.source_type else None, a.source_date,
            (data.today - a.source_date).days if a.source_date else None,
            a.staleness_band.value if a.staleness_band else None,
            c.confidence_level.value if c is not None else None, "+".join(use) or "none",
        ))
    return rows, [f"{sport}: {', '.join(names)}" for sport, names in unsupported.items()]


def threshold_evidence_rows(data: OverviewData) -> list[tuple]:
    rows: list[tuple] = []
    result = data.threshold_history
    if result is None:
        return rows
    for sport, state in result.sport_states.items():
        for anchor_id, candidates in state.raw_evidence.candidate_sets.items():
            # A same-day repeat of one value is one result (``distinct_evidence``).
            for cand in distinct_evidence(candidates):
                rows.append((
                    cand.source_date, sport.value, anchor_id.value,
                    f"{cand.display_value} {cand.display_unit}".strip(), cand.source_type.value,
                    cand.protocol_quality.value, cand.outlier_status.value, clip(cand.derivation_method, 56),
                ))
    rows.sort(key=lambda row: (row[0], row[1], row[2]))
    return rows


def published_evidence_rows(rows: list[tuple]) -> list[tuple]:
    """:func:`threshold_evidence_rows` as the brief prints them: each sport and anchor in the
    plan's words (``threshold_state.vocabulary``). The rows themselves keep the pipeline's
    words, for any reader that matches on them."""
    return [
        (row[0], sport_word(AnchorSport(row[1])), anchor_name(AnchorId(row[2])), *row[3:]) for row in rows
    ]


def anchor_status_of(data: OverviewData, field: str) -> str | None:
    """A resolver field's anchor's one status today (``threshold_state.status``)."""
    standing = data.anchor_status.get(RESOLVER_TO_ANCHOR[field][1]) if field in RESOLVER_TO_ANCHOR else None
    return standing.status.value if standing is not None else None


#: The resolver fields a sport's LOAD is scored on (the rest — LT1s, HR maxima — classify a
#: session or time it above 90 % of HR max).
_LOAD_FIELDS = frozenset(field for fields in LOAD_ANCHOR_FIELDS_BY_SPORT.values() for field in fields)

#: Speed anchors are stored in m/s; a reader thinks in pace.
_PACE_PER = {"threshold_speed": 1000.0, "lt1_speed": 1000.0, "css": 100.0, "lt1_swim_speed": 100.0}


def _band_text(anchor_id: AnchorId) -> str:
    fresh, aging, stale = STALENESS_BANDS[anchor_id]
    return f"<= {fresh} / {aging} / " + (f"{stale} d" if stale is not None else "never very stale")


def anchor_display(field: str, value: float) -> str:
    if field in _PACE_PER and value > 0:
        per = "km" if _PACE_PER[field] == 1000.0 else "100 m"
        return f"{mmss(_PACE_PER[field] / value)} /{per}"
    unit = "W" if field in ("ftp", "lt1_power") else "bpm"
    return f"{value:.0f} {unit}"


def _hr_maxima(data: OverviewData, prep: Prepared) -> list[str]:
    """Per sport and year: the highest session max HR and the third highest — one
    sensor spike moves the first, it takes three sessions to move the second."""
    by_key: dict[tuple[str, int], list[int]] = defaultdict(list)
    flagged: list[str] = []  # by activity_key, oldest first, as every count of flagged recordings names them
    for a in data.activities:
        sport = sport_of(a)
        if sport in ("run", "bike") and a.max_hr:
            if athlete_flagged(a.anomalies):  # a glitched recording's HR max is no maximum (WP34)
                flagged.append(data.activity_keys.get(a.raw_activity_id, str(a.id)))
                continue
            by_key[(sport, prep.day_of[a.id].year)].append(a.max_hr)
    if not by_key:
        return []
    years = sorted({y for _, y in by_key})
    rows = []
    for sport in ("run", "bike"):
        row: list[Any] = [sport]
        for y in years:
            values = sorted(by_key.get((sport, y), []), reverse=True)
            row.append(f"{values[0]}/{values[2]}" if len(values) >= 3 else (str(values[0]) if values else None))
        rows.append(row)
    head = (
        "session max HR per year as highest/third-highest (any sensor; a single wrist or strap spike moves only "
        "the first figure)"
    )
    if flagged:
        head += "; " + flagged_count_sentence(len(flagged), "left out of these maxima", keys=flagged)
    return [head + ":", tsv(("sport", *map(str, years)), rows)]


def test_session_lines(data: OverviewData, prep: Prepared) -> list[str]:
    """Every activity whose own title names a test — the measured efforts behind (or
    missing from) the evidence list above — each with its ``activity_key``, the handle
    ``test_review`` takes (the toolkit evaluation's gap: a test listed here had no path to
    its review)."""
    rows = []
    marked = False
    for a in data.activities:
        title = a.title or ""
        if not TEST_TITLE.search(title):
            continue
        sport = sport_of(a)
        # A flagged test keeps its row and its key, marked, with every measured cell blank: test_review
        # then refuses it and says why (census ruling 7).
        flagged = athlete_flagged(a.anomalies)
        marked = marked or flagged
        bike = sport == "bike" and not flagged
        pace = None
        if not flagged and sport == "run" and a.distance_km:
            pace = mmss((moving_seconds(a) or 0) / a.distance_km)
        elif not flagged and sport == "swim":
            pace = mmss(swim_pace_s_per_100m(a))
        rows.append((
            prep.day_of[a.id].isoformat(), sport, clip(title, 44) + (f" {FLAGGED_MARK}" if flagged else ""),
            a.duration_minutes, round(a.distance_km, 2) if a.distance_km else None,
            None if flagged else a.avg_hr, None if flagged else a.max_hr,
            *((a.avg_power, a.weighted_power, a.peak_power_1min, a.peak_power_5min, a.peak_power_20min) if bike
              else (None,) * 5),
            pace, kind_of(data, a), data.activity_keys.get(a.raw_activity_id),
        ))
    if not rows:
        return []
    legend = (
        "sessions titled as tests (title says test or Cooper), all history, as whole recorded sessions (a test "
        "inside a longer session is not isolated) — avg_w/np_w/p1/p5/p20 = average, normalized and best 1-/5-/"
        f"20-min power of a ride; pace = a run's average over the moving time, a swim's {SWIM_PACE_BASIS}; "
        "activity_key = the handle test_review takes"
    )
    if marked:
        legend += "; " + flagged_row_legend(
            "listed with its measured cells blank, and test_review refuses it with the reason"
        )[:-1]
    return [
        legend + ":",
        tsv(("date", "sport", "title", "min", "km", "avg_hr", "max_hr", "avg_w", "np_w", "p1", "p5", "p20",
             "pace", "kind", "activity_key"), rows),
    ]


def thresholds(data: OverviewData, prep: Prepared, depth: OverviewDepth) -> OverviewSection:
    lines: list[str] = []
    rows, unsupported = _anchor_rows(data)
    lines.append(
        "each anchor's one status today, the word every traen tool uses (current = the pipeline stands behind "
        "it: zones and session targets are built from it, an HR max sets neither; provisional = a bare number "
        "or an estimate, reference only; stale = the best "
        "evidence on record is past its staleness band, reference only; age_d = days since the evidence; use = "
        "what the pipeline sets from it):"
    )
    if rows:
        lines.append(tsv(("sport", "anchor", "status", "value", "source", "date", "age_d", "staleness",
                          "confidence", "use"), rows))
    else:
        lines.append("none on record")
    if unsupported:
        lines.append("unsupported (nothing on record the pipeline can select): " + "; ".join(unsupported))
    if data.load_anchors:
        lines.append(
            "what the load model and the zone tables score sessions with today — and the fixed yardstick of "
            "section 4 — with each anchor's status and what the sync does with it:"
        )
        lines.append(tsv(
            ("anchor", "status", "value", "use", "source", "date"),
            [
                (field_name(field), anchor_status_of(data, field), anchor_display(field, anchor.value),
                 (LOAD_USE if field in _LOAD_FIELDS else SYNC_USE).get(anchor.status, anchor.status),
                 anchor.source, anchor.source_date)
                for field, anchor in data.load_anchors.items()
            ],
        ))
    lines.append(
        "staleness bands, days since the evidence (fresh / aging / stale, beyond = very stale): power, pace and "
        "CSS anchors " + _band_text(AnchorId.FTP) + "; LTHR " + _band_text(AnchorId.LTHR_RUNNING)
        + "; HR max " + _band_text(AnchorId.HR_MAX_RUNNING)
    )
    lines.append(
        "zone sets a planned session's targets are served in — `targets: {intensity: {of: <anchor>, zone: <name>}}`, "
        "a name optionally suffixed -low/-mid/-high — with their bounds on the anchor that sets them:"
    )
    lines.extend(served_zone_lines(data))
    rhr = [(d, v) for d, m, v in data.wellness if m == "resting_hr"]
    if rhr:
        recent = [v for d, v in rhr if d >= data.today - dt.timedelta(days=27)]
        lines.append(
            "resting HR (Garmin, overnight): "
            + (f"last 28 d mean {r1(mean(recent))}, " if recent else "")
            + f"all-time low {min(v for _, v in rhr):g}"
        )
    return OverviewSection(key="thresholds", title="2. Thresholds and zones", body="\n".join(lines))


def evidence_and_tests(data: OverviewData, prep: Prepared, depth: OverviewDepth) -> OverviewSection:
    """Section 2b, the history behind section 2's anchors: every piece of threshold evidence on
    record, the sessions titled as tests (each with the ``activity_key`` ``test_review`` takes) and
    the session HR maxima per year. Out of the default set (WORKLOG D203): the default keeps each
    anchor's one status today, and this history is one call away for a retest or a disputed value.
    """
    lines: list[str] = []
    history = threshold_evidence_rows(data)
    if history:
        lines.append(
            "all threshold evidence on record, oldest first (incl. stale and superseded values; a same-day "
            "repeat of one value is shown once; protocol_test = a structured test, manual_entry = a value "
            "entered by hand, workout_derived = read from training). "
            "Nothing earlier is on record:"
        )
        lines.append(tsv(("date", "sport", "anchor", "value", "source", "quality", "outlier", "method"),
                         published_evidence_rows(history)))
    lines.extend(test_session_lines(data, prep))
    lines.extend(_hr_maxima(data, prep))
    return OverviewSection(key="tests", title="2b. Threshold evidence and tests",
                           body="\n".join(lines) if lines else "none on record")


def _implied_reference(a: Any) -> tuple[str, float] | None:
    """The reference a session's stored IF implies, the measured value over the IF, on the
    ratio's own basis (``efficiency.intensity_ratio_basis``): FTP from NP, or from a summary
    ride's average power; threshold speed from the run's speed; LTHR from the average HR. A
    row whose ratio has no known basis (a summary row written before item 29d) reads by its
    load basis: power NP/FTP, pace speed/threshold speed, hr avg HR/LTHR."""
    ratio = a.intensity_ratio
    if not ratio or ratio <= 0:
        return None
    basis = intensity_ratio_basis(a) or _load_ratio_basis(a)
    if basis == RATIO_BASIS_NP and a.weighted_power:
        return "ftp", a.weighted_power / ratio
    if basis == RATIO_BASIS_AVG_POWER and a.avg_power:
        return "ftp", a.avg_power / ratio
    if basis in RATIO_BASIS_HR.values() and a.avg_hr:
        return "lthr", a.avg_hr / ratio
    if basis == RATIO_BASIS_SPEED and a.distance_km and moving_seconds(a):
        speed = a.distance_km * 1000 / moving_seconds(a)
        return "thr_pace", speed / ratio
    return None


def _load_ratio_basis(a: Any) -> str | None:
    """The ratio basis a row's load basis stands for, read only where the ratio's own is unknown."""
    load_basis = a.load_basis.value if a.load_basis else None
    if load_basis == "hr":
        return RATIO_BASIS_HR.get(a.sport_type.value)
    return {"power": RATIO_BASIS_NP, "pace": RATIO_BASIS_SPEED}.get(load_basis)


def yardstick_text(data: OverviewData, prep: Prepared) -> str:
    """The anchors the fixed yardstick scores against today, each with its one status and what
    the load does with it (section 2's words) — empty when there is none."""

    def provenance(field: str) -> str:
        anchor = data.load_anchors.get(field)
        if anchor is None:
            return ""
        status = anchor_status_of(data, field)
        return (
            f" ({f'{status}; ' if status else ''}{LOAD_USE.get(anchor.status, anchor.status)}, "
            f"{anchor.source_date})"
        )

    yard = prep.fixed.yardstick
    return ", ".join(
        part for part in (
            f"FTP {yard.ftp_w:.0f} W{provenance('ftp')}" if yard.ftp_w else None,
            f"threshold pace {mmss(1000 / yard.threshold_speed)}/km{provenance('threshold_speed')}"
            if yard.threshold_speed else None,
        ) if part
    )


def scoring_history(data: OverviewData, prep: Prepared, depth: OverviewDepth) -> OverviewSection:
    """How load and IF were scored, quarter by quarter — the context without which a
    multi-year load or CTL comparison cannot be read."""
    quarters: dict[str, dict[str, Any]] = {}
    for a in data.activities:
        sport = sport_of(a)
        if sport not in ("bike", "run", "swim"):
            continue
        q = quarter_of(prep.day_of[a.id])
        bucket = quarters.setdefault(q, {s: {"basis": Counter(), "refs": defaultdict(list)} for s in
                                         ("bike", "run", "swim")})
        basis = a.load_basis.value if a.load_basis else "not_derived"
        bucket[sport]["basis"][basis] += 1
        implied = _implied_reference(a)
        if implied is not None:
            bucket[sport]["refs"][implied[0]].append(implied[1])

    def refs_text(refs: dict[str, list[float]]) -> str | None:
        parts = []
        for kind, values in sorted(refs.items()):
            values = sorted(values)
            mid = values[len(values) // 2]
            if kind == "thr_pace":
                parts.append(f"thr pace ~{mmss(1000 / mid)}/km")
            elif kind == "ftp":
                parts.append(f"FTP ~{mid:.0f} W")
            else:
                parts.append(f"LTHR ~{mid:.0f}")
        return ", ".join(parts) or None

    stored_by_q: dict[str, float] = defaultdict(float)
    fixed_by_q: dict[str, float] = defaultdict(float)
    for a in data.activities:
        q = quarter_of(prep.day_of[a.id])
        stored_by_q[q] += a.load_score or 0.0
        fixed_by_q[q] += prep.fixed.load_of.get(a.id, 0.0)

    rows = []
    for q in sorted(quarters):
        bucket = quarters[q]
        row: list[Any] = [q]
        for sport in ("bike", "run", "swim"):
            counter = bucket[sport]["basis"]
            row.append(" ".join(f"{k}:{v}" for k, v in _ranked(counter)) or None)
            if sport != "swim":
                row.append(refs_text(bucket[sport]["refs"]))
        row += [r0(stored_by_q.get(q)), r0(fixed_by_q.get(q))]
        rows.append(row)
    zero = [
        a for a in data.activities
        if sport_of(a) in ("bike", "run") and not a.load_score and (a.weighted_power or a.avg_power or a.distance_km)
    ]
    yard_text = yardstick_text(data, prep)
    stored_legend = (
        "STORED scoring — per quarter and sport, how many sessions each load basis scored (power = NP/FTP, "
        "power_curve = NP/an FTP estimated in hindsight from the all-out efforts nearest the day, not the reference "
        "shown, hr = "
        "HR TRIMP vs LTHR, pace = speed vs threshold speed, css = a swim on the retired pace rule, duration = "
        "a flat per-hour rate: every swim, and a session with nothing measured; rpe/planned = hand-logged "
        "estimates) and the reference the stored IF implies (median of "
        "measured value / IF). The stored load is comparable across quarters only where basis and reference "
        "match, which they mostly do not."
    )
    fixed_legend = (
        "FIXED yardstick — every fx_ column (sections 3, 5 and 10) re-scores each run and ride from its "
        f"measurements against the anchors the load model uses today — {yard_text} — with TSS's own convention "
        "(1 h at threshold = 100): a ride with power hours x (NP/FTP)^2 x 100; a run the sum of seconds x "
        "(speed/threshold speed)^2 over its per-second speed histogram (else its average speed); a swim keeps "
        "its stored load, "
        f"hours x {SWIM_TSS_PER_HOUR:g} over its full time, rests and pauses included, the same scale in every "
        "year; strength, other sports and rides without power keep their stored load. "
        "One scale for every year — but a year whose FTP was above today's reads "
        "harder on it than it was relative to that year's FTP (the test table in section 2b shows each test's "
        "power)."
    )
    if not depth.scoring_table:  # the yardstick alone: the per-quarter scoring is history a season does not need
        return OverviewSection(key="scoring", title="4. How load and IF were scored, and the fixed yardstick",
                               body=fixed_legend)
    legend = stored_legend + "\n" + fixed_legend + " load = stored, fx_load = fixed, per quarter:"
    body = legend + "\n" + tsv(
        ("quarter", "bike_basis", "bike_ref", "run_basis", "run_ref", "swim_basis", "load", "fx_load"), rows
    )
    if zero:
        body += (
            f"\n{len(zero)} rides/runs carry a stored load of 0 although they recorded power or distance (an HR-scored "
            "session without HR); the fixed yardstick re-scores them, e.g. "
            + "; ".join(f"{prep.day_of[a.id]} {clip(a.title, 30)}" for a in zero[-3:])
        )
    if (imported := imported_note(data, prep)) is not None:
        body += "\n" + imported
    return OverviewSection(key="scoring", title="4. How load and IF were scored, and the fixed yardstick",
                           body=body)


def leading_int(text: str) -> int | None:
    match = re.match(r"\s*(\d+)", text)
    return int(match.group(1)) if match else None
