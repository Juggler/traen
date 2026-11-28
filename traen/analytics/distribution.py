"""Training distribution analytics — intensity bands, zones, intent.

Synchronous reads over a SQLAlchemy Session, scoped to one athlete by row-level
security (no `athlete_id` filter here: tenancy is implicit). The athlete's today is
`traen.timezone.athlete_today()` (issue #282); the result is `DistributionResult`
(Pydantic), and threshold lookups go through
`traen.analytics.threshold_state.{candidates,selector}`.
"""

from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from traen.analytics.periods import compute_window, generate_period_keys, period_label
from traen.analytics.zones_view import select_anchor
from traen.clock_text import clock_text
from traen.db.models import ActivityResult, AnchorId, AnchorSport, ThresholdAnchorCandidate
from traen.enums import SportType, SportWord
from traen.plan.dates import monday_of
from traen.timezone import athlete_day, athlete_today, athlete_zone, utc_bounds_for_local_days

# ---------------------------------------------------------------------------
# Band definitions
# ---------------------------------------------------------------------------

# N breakpoints produce N+1 bands.
# Bike: 9 bands → 8 breakpoints
BIKE_BANDS = [0.55, 0.65, 0.75, 0.88, 0.95, 1.05, 1.15, 1.30]

# Run: 8 breakpoints → 9 bands (same count as bike).
RUN_BANDS = [0.70, 0.80, 0.88, 0.95, 1.00, 1.05, 1.15, 1.30]


def compute_band_breakpoints(
    threshold: float,
    band_pcts: list[float],
    bin_width: float,
) -> list[float]:
    """Convert percentage breakpoints to absolute values snapped to bin edges.

    Each percentage is multiplied by threshold, then rounded to the nearest
    bin edge (nearest multiple of bin_width, ties round up).

    Returns a sorted list of snapped breakpoints. If snapping causes duplicates,
    they are deduplicated (which merges bands — an acceptable edge case for
    very low thresholds).
    """
    snapped = []
    for pct in band_pcts:
        raw = threshold * pct
        # Round to nearest bin edge (ties round up)
        snapped_val = math.floor(raw / bin_width + 0.5) * bin_width
        # Round to avoid floating point artifacts
        snapped_val = round(snapped_val, 1)
        snapped.append(snapped_val)

    # Deduplicate while preserving order
    seen: set[float] = set()
    result = []
    for v in snapped:
        if v not in seen:
            seen.add(v)
            result.append(v)
    return result


def reband_histogram(
    histogram_bins: dict[str, int],
    breakpoints: list[float],
    bin_width: float,
) -> list[int]:
    """Map sparse histogram bins into band totals.

    Args:
        histogram_bins: Sparse dict from intensity_histogram.bins
            Keys are bin floors as strings (e.g., "200", "3.5")
            or cap keys ("<50", ">600", "<1.0", ">6.5").
        breakpoints: Sorted list of absolute breakpoints from compute_band_breakpoints.
        bin_width: Width of each histogram bin (5 for power, 0.1 for speed).

    Returns:
        List of seconds per band. Length = len(breakpoints) + 1.
        Index 0 = below first breakpoint, index -1 = above last breakpoint.
    """
    num_bands = len(breakpoints) + 1
    band_totals = [0] * num_bands

    for key, seconds in histogram_bins.items():
        if key.startswith("<"):
            # Floor cap — always below first breakpoint
            band_totals[0] += seconds
        elif key.startswith(">"):
            # Ceiling cap — always above last breakpoint
            band_totals[-1] += seconds
        else:
            bin_floor = float(key)
            # Find which band this bin belongs to using the bin's midpoint
            bin_mid = bin_floor + bin_width / 2
            band_idx = 0
            for i, bp in enumerate(breakpoints):
                if bin_mid >= bp:
                    band_idx = i + 1
                else:
                    break
            band_totals[band_idx] += seconds

    return band_totals


def _speed_to_pace(speed_ms: float, unit: str) -> str:
    """Convert m/s to pace string (min:sec per km or per 100m)."""
    if speed_ms <= 0:
        return "---"
    if unit == "km":
        seconds_per_unit = 1000 / speed_ms
    else:  # 100m
        seconds_per_unit = 100 / speed_ms
    return f"{clock_text(seconds_per_unit)}/{unit}"


def format_power_label(band_idx: int, breakpoints: list[float]) -> str:
    """Format a power band label like '<155W', '155-180W', '>365W'."""
    if band_idx == 0:
        return f"<{int(breakpoints[0])}W"
    elif band_idx == len(breakpoints):
        return f">{int(breakpoints[-1])}W"
    else:
        low = int(breakpoints[band_idx - 1])
        high = int(breakpoints[band_idx])
        return f"{low}-{high}W"


def format_pace_label(band_idx: int, breakpoints: list[float], unit: str = "km") -> str:
    """Format a pace band label. Ordered by increasing intensity (slow → fast).

    Speed breakpoints are ascending (faster = higher number), but pace is inverted
    (faster = lower number). So band 0 (lowest speed) = slowest pace.
    """
    if band_idx == 0:
        pace = _speed_to_pace(breakpoints[0], unit)
        return f"slower than {pace}"
    elif band_idx == len(breakpoints):
        pace = _speed_to_pace(breakpoints[-1], unit)
        return f"faster than {pace}"
    else:
        slow_pace = _speed_to_pace(breakpoints[band_idx - 1], unit)
        fast_pace = _speed_to_pace(breakpoints[band_idx], unit)
        return f"{slow_pace}-{fast_pace}"


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_BUCKET_SPORTS = {"bike", "run"}

# Per-sport (anchor sport, anchor id) used for threshold lookups.
_BUCKET_ANCHOR: dict[str, tuple[AnchorSport, AnchorId]] = {
    "bike": (AnchorSport.CYCLING, AnchorId.FTP),
    "run": (AnchorSport.RUNNING, AnchorId.THRESHOLD_PACE),
}

# Fixed zone keys for flat columnar period output
_HR_ZONE_KEYS = ["Z1", "Z2", "Z3", "Z4", "Z5a", "Z5b", "Z5c"]
_POWER_ZONE_KEYS = ["Z1", "Z2", "Z3", "Z4", "Z5", "Z6"]


# ---------------------------------------------------------------------------
# Result model
# ---------------------------------------------------------------------------


class DistributionResult(BaseModel):
    """Result of get_training_distribution."""

    model_config = ConfigDict(extra="forbid")

    coverage: str = Field(description="Human-readable coverage summary.")
    sports_data: dict[str, dict] = Field(
        description="Per-sport distribution data. Keys are sport names."
    )
    notes: list[str] = Field(
        default_factory=list,
        description="Caveats and quality notes.",
    )

    def agent_view(self) -> dict:
        """The token-efficient `--json` / MCP envelope over this distribution."""
        payload: dict = {"coverage": self.coverage, "sports": self.sports_data}
        if self.sports_data:
            # One legend for the per-sport `periods` TSV headers (all-zero
            # columns are dropped per table, so only present ones need reading).
            payload["columns_legend"] = {
                "label": "period",
                "n": "activity count",
                "min": "total minutes",
                "thr": "threshold used for the period's bucket analysis",
                "i_<intent>": "session count by classified intent",
                "hr_<zone>": "minutes in HR zone",
                "pwr_<zone>": "minutes in power zone",
                "b<i>": "minutes in intensity band i (labels in bucket_labels)",
            }
        if self.notes:
            payload["notes"] = self.notes
        return payload


# ---------------------------------------------------------------------------
# Window / period helpers
# ---------------------------------------------------------------------------


def _period_key(d: dt.date, aggregation: str) -> str:
    if aggregation == "week":
        return monday_of(d).isoformat()
    else:
        return d.replace(day=1).isoformat()


# ---------------------------------------------------------------------------
# Aggregation helpers
# ---------------------------------------------------------------------------


def _sum_dicts(dicts: list[dict]) -> dict:
    """Sum numeric values across dicts with matching keys."""
    result: dict[str, float] = {}
    for d in dicts:
        if d is None:
            continue
        for k, v in d.items():
            if isinstance(v, (int, float)):
                result[k] = result.get(k, 0) + v
    return {k: round(v, 1) for k, v in result.items()}


def _render_coverage(
    total_activities: int,
    sports: list[str],
    lookback: int,
    aggregation: str,
    start: dt.date,
    end: dt.date,
) -> str:
    sport_label = "/".join(sports)
    period_label = f"{lookback} {'weeks' if aggregation == 'week' else 'months'}"
    f = f"{start.strftime('%b')} {start.day}"
    t = f"{end.strftime('%b')} {end.day}"
    return f"{total_activities} activities across {sport_label} over {period_label} ({f} – {t})"


# ---------------------------------------------------------------------------
# Threshold helpers (sync, no athlete_id)
# ---------------------------------------------------------------------------


def _select_anchor_value(
    session: Session,
    anchor_sport: AnchorSport,
    anchor_id: AnchorId,
    as_of: dt.date | None = None,
) -> float | None:
    """Return the authoritative threshold value via the full pipeline.

    Routes through `select_anchor` (which calls `get_threshold_state`) so
    results include workout-derived candidates, apply the 5-most-recent cap,
    and respect stale filtering — matching the app pipeline exactly.

    `as_of` is an athlete-local calendar day (or None for the athlete's today);
    the horizon it becomes is `zones_view.normalise_as_of`'s job and nobody
    else's. Combining it here with `time.max` read the local day-number as a UTC
    instant, which is the defect issue #282 closed — and it is why this hands the
    DAY over rather than a datetime it computed itself.
    """
    anchor = select_anchor(session, anchor_sport, anchor_id, as_of)
    if anchor is None:
        return None
    return anchor.value


def _load_thresholds(
    session: Session,
    sports: list[str],
) -> dict[str, float | None]:
    """Load current authoritative threshold for each sport."""
    thresholds: dict[str, float | None] = {}
    for sport in sports:
        if sport not in _BUCKET_ANCHOR:
            continue
        anchor_sport, anchor_id = _BUCKET_ANCHOR[sport]
        thresholds[sport] = _select_anchor_value(session, anchor_sport, anchor_id)
    return thresholds


def _threshold_for_date(
    session: Session,
    sport: str,
    target: dt.date,
) -> float | None:
    """Return the authoritative threshold value as of `target`."""
    if sport not in _BUCKET_ANCHOR:
        return None
    anchor_sport, anchor_id = _BUCKET_ANCHOR[sport]
    return _select_anchor_value(session, anchor_sport, anchor_id, as_of=target)


def _load_threshold_change_dates(
    session: Session,
    sport: str,
) -> list[dt.date]:
    """Return distinct candidate source_dates for the relevant anchor, descending.

    Metadata-only read: this queries `source_date` (when thresholds changed) to
    generate a coverage note, and never reads `.value`. Authoritative threshold
    VALUES go through the selection pipeline (`_select_anchor_value` →
    `select_anchor`). The harness threshold-pipeline check allowlists this file
    for exactly this reason — see scripts/harness/check_repo.py and the wiki's
    architecture page (wiki/architecture.md).
    """
    if sport not in _BUCKET_ANCHOR:
        return []
    anchor_sport, anchor_id = _BUCKET_ANCHOR[sport]

    stmt = (
        select(ThresholdAnchorCandidate.source_date)
        .where(
            ThresholdAnchorCandidate.sport == anchor_sport,
            ThresholdAnchorCandidate.anchor_id == anchor_id,
        )
        .order_by(ThresholdAnchorCandidate.source_date.desc())
        .distinct()
    )
    rows = session.execute(stmt).all()
    out: list[dt.date] = []
    for r in rows:
        d = r[0]
        if isinstance(d, dt.date):
            out.append(d)
        else:
            out.append(dt.date.fromisoformat(str(d)))
    return out


# ---------------------------------------------------------------------------
# Bucket / zone helpers
# ---------------------------------------------------------------------------


def _build_bucket_data(
    histograms: list[dict],
    threshold: float,
    sport: str,
) -> dict:
    """Aggregate histograms and reband into threshold-relative bands (for summary)."""
    if sport == "bike":
        band_pcts = BIKE_BANDS
        bin_width = 5
    else:
        band_pcts = RUN_BANDS
        bin_width = 0.1

    breakpoints = compute_band_breakpoints(threshold, band_pcts, bin_width)

    merged: dict[str, int] = {}
    for hist in histograms:
        for k, v in hist.get("bins", {}).items():
            merged[k] = merged.get(k, 0) + v

    band_seconds = reband_histogram(merged, breakpoints, bin_width)

    labels: list[str] = []
    for i in range(len(band_seconds)):
        if sport == "bike":
            labels.append(format_power_label(i, breakpoints))
        else:
            labels.append(format_pace_label(i, breakpoints, unit="km"))

    minutes_dict = {label: round(secs / 60, 1) for label, secs in zip(labels, band_seconds)}

    result: dict = {"minutes": minutes_dict}
    if sport == "bike":
        result["metric"] = "power"
        result["threshold"] = round(threshold)
        result["unit"] = "watts"
    else:
        result["metric"] = "pace"
        result["threshold"] = threshold
        result["threshold_display"] = _speed_to_pace(threshold, "km" if sport == "run" else "100m")
        result["unit"] = "m/s"

    return result


def _flat_zone_values(acts: list[ActivityResult]) -> list[float]:
    """Return flat HR + power zone minutes for columnar period rows."""
    hr_sum = _sum_dicts([a.zone_distribution for a in acts if a.zone_distribution])
    pwr_sum = _sum_dicts([a.power_zone_distribution for a in acts if a.power_zone_distribution])
    return [hr_sum.get(k, 0) for k in _HR_ZONE_KEYS] + [pwr_sum.get(k, 0) for k in _POWER_ZONE_KEYS]


def _flat_bucket_minutes(
    histograms: list[dict],
    threshold: float,
    sport: str,
) -> list[float]:
    """Return flat list of minutes per band for columnar period rows."""
    if sport == "bike":
        band_pcts = BIKE_BANDS
        bin_width = 5
    else:
        band_pcts = RUN_BANDS
        bin_width = 0.1

    breakpoints = compute_band_breakpoints(threshold, band_pcts, bin_width)
    merged: dict[str, int] = {}
    for hist in histograms:
        for k, v in hist.get("bins", {}).items():
            merged[k] = merged.get(k, 0) + v
    band_seconds = reband_histogram(merged, breakpoints, bin_width)
    return [round(s / 60, 1) for s in band_seconds]


def _bucket_label_list(threshold: float, sport: str) -> list[str]:
    """Compute human-readable bucket labels from threshold."""
    if sport == "bike":
        band_pcts = BIKE_BANDS
        bin_width = 5
    else:
        band_pcts = RUN_BANDS
        bin_width = 0.1
    breakpoints = compute_band_breakpoints(threshold, band_pcts, bin_width)
    labels = []
    for i in range(len(breakpoints) + 1):
        if sport == "bike":
            labels.append(format_power_label(i, breakpoints))
        else:
            labels.append(format_pace_label(i, breakpoints, unit="km"))
    return labels


def _to_tsv(columns: list[str], rows: list[list]) -> str:
    """Minimal TSV serialiser."""
    lines = ["\t".join(str(c) for c in columns)]
    for row in rows:
        lines.append("\t".join(str(v) for v in row))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main function
# ---------------------------------------------------------------------------


def get_training_distribution(
    session: Session,
    *,
    sports: list[SportWord] | None = None,
    lookback: int = 8,
    aggregation: Literal["week", "month"] = "week",
    as_of: dt.date | None = None,
) -> DistributionResult | None:
    """Compute training distribution over a lookback window.

    Returns None if there are no activities in the requested window.

    Parameters
    ----------
    session:
        SQLAlchemy sync Session.
    sports:
        Sports to include. Defaults to ['run', 'bike', 'swim'].
    lookback:
        Number of periods (1–52). Combined with aggregation.
    aggregation:
        'week' or 'month'.
    as_of:
        Reference date on the ATHLETE'S calendar. Defaults to their today.
    """
    active_sports: list[str] = sports if sports is not None else ["run", "bike", "swim"]
    # The window is a span of ATHLETE-LOCAL days; the bounds are the UTC instants
    # that open and close it. Stamping the local day-numbers with a UTC tzinfo
    # (what this did) moved every boundary by the athlete's offset, so a session
    # in the first or last hours of the span fell out of it (#282).
    zone = athlete_zone()
    today = as_of if as_of is not None else athlete_today(zone)
    start, end = compute_window(today, lookback, aggregation)

    from_dt, to_dt = utc_bounds_for_local_days(start, end, zone)

    sport_enums = [SportType(s) for s in active_sports]
    # Batch-aware: under a request memo this is a slice of the one
    # whole-history read (traen.analytics.activity_history).
    from traen.analytics.activity_history import activities_between

    activities: list[ActivityResult] = activities_between(
        session, from_dt, to_dt, sports=sport_enums
    )

    if not activities:
        return None

    thresholds: dict[str, float | None] = _load_thresholds(session, active_sports)
    notes: list[str] = []
    for sport in active_sports:
        if sport in _BUCKET_SPORTS:
            if thresholds.get(sport) is None:
                notes.append(
                    f"no threshold configured for {sport} — bucket analysis omitted"
                )
            else:
                change_dates = _load_threshold_change_dates(session, sport)
                if change_dates:
                    earliest = change_dates[-1]
                    if earliest > start:
                        earliest_value = _threshold_for_date(session, sport, earliest)
                        sport_label = "FTP" if sport == "bike" else "threshold speed"
                        notes.append(
                            f"{sport} {sport_label} history starts {earliest.isoformat()} "
                            f"— bucket analysis before that date uses earliest known "
                            f"value ({earliest_value}) which may not reflect actual fitness"
                        )
    if "run" in active_sports:
        notes.append(
            "run intensity bands are speed-based — approximate on hilly or technical terrain"
        )

    # Group activities by sport and period
    period_keys = generate_period_keys(start, end, aggregation)
    by_sport: dict[str, list[ActivityResult]] = defaultdict(list)
    by_sport_period: dict[str, dict[str, list[ActivityResult]]] = {}

    for sport in active_sports:
        by_sport_period[sport] = {pk: [] for pk in period_keys}

    for act in activities:
        sport_str = act.sport_type.value
        by_sport[sport_str].append(act)
        # The period is the one holding the session's day on the ATHLETE'S calendar,
        # the calendar the window was cut on. Its UTC date put a session in the first
        # local hours of a Monday in the week before, or in no row at all on the
        # window's first day, while it still counted in the sport totals (BH-37).
        pk = _period_key(athlete_day(act.started_at, zone), aggregation)
        if pk in by_sport_period.get(sport_str, {}):
            by_sport_period[sport_str][pk].append(act)

    # Discover unique intent keys per sport
    intent_keys_by_sport: dict[str, list[str]] = {}
    for sport in active_sports:
        keys: set[str] = set()
        for a in by_sport.get(sport, []):
            keys.add((a.session_intent or {}).get("primary", "unclassified"))
        intent_keys_by_sport[sport] = sorted(keys)

    # Build per-sport data
    sports_data: dict[str, dict] = {}
    for sport in active_sports:
        sport_acts = by_sport.get(sport, [])
        if not sport_acts:
            continue

        sport_data: dict = {
            "n": len(sport_acts),
            "min": sum(a.duration_minutes for a in sport_acts),
        }

        # Summary fields — flat at sport level
        intent_counts: dict[str, int] = defaultdict(int)
        for a in sport_acts:
            primary = (a.session_intent or {}).get("primary", "unclassified")
            intent_counts[primary] += 1
        ik = intent_keys_by_sport[sport]
        for k in ik:
            sport_data[f"i_{k}"] = intent_counts.get(k, 0)
        sport_data["intent_labels"] = ik

        hr_zones = _sum_dicts(
            [a.zone_distribution for a in sport_acts if a.zone_distribution]
        )
        pwr_zones = _sum_dicts(
            [a.power_zone_distribution for a in sport_acts if a.power_zone_distribution]
        )
        if hr_zones:
            sport_data["hr"] = hr_zones
        if pwr_zones:
            sport_data["pwr"] = pwr_zones

        has_buckets = sport in _BUCKET_SPORTS and thresholds.get(sport) is not None

        if has_buckets:
            histograms = [a.intensity_histogram for a in sport_acts if a.intensity_histogram]
            if histograms:
                bucket_data = _build_bucket_data(histograms, thresholds[sport], sport)
                sport_data["bucket_metric"] = bucket_data["metric"]
                sport_data["bucket_threshold"] = bucket_data["threshold"]
                sport_data["bucket_unit"] = bucket_data["unit"]
                if "threshold_display" in bucket_data:
                    sport_data["bucket_threshold_display"] = bucket_data["threshold_display"]
                bl = _bucket_label_list(thresholds[sport], sport)
                sport_data["bucket_labels"] = bl
                sport_data["bucket_total_min"] = list(bucket_data["minutes"].values())
            else:
                notes.append(
                    "no intensity histogram data available for bucket analysis "
                    "— activities may predate FIT processing"
                )

        # Build flat period table
        columns: list[str] = ["label", "n", "min"]
        if has_buckets:
            columns.append("thr")
        ik = intent_keys_by_sport[sport]
        columns.extend([f"i_{k}" for k in ik])
        columns.extend([f"hr_{k}" for k in _HR_ZONE_KEYS])
        columns.extend([f"pwr_{k}" for k in _POWER_ZONE_KEYS])

        num_bands = 0
        if has_buckets:
            bl_period = _bucket_label_list(thresholds[sport], sport)
            num_bands = len(bl_period)
            columns.extend([f"b{i}" for i in range(num_bands)])

        rows: list[list] = []
        for pk in period_keys:
            period_acts = by_sport_period[sport][pk]
            label = period_label(pk, aggregation)
            row: list = [
                label,
                len(period_acts),
                sum(a.duration_minutes for a in period_acts),
            ]

            period_threshold = None
            if has_buckets:
                period_date = dt.date.fromisoformat(pk)
                period_threshold = _threshold_for_date(session, sport, period_date)
                row.append(period_threshold if period_threshold else thresholds[sport])

            intent: dict[str, int] = defaultdict(int)
            for a in period_acts:
                primary = (a.session_intent or {}).get("primary", "unclassified")
                intent[primary] += 1
            ik = intent_keys_by_sport[sport]
            row.extend([intent.get(k, 0) for k in ik])

            row.extend(_flat_zone_values(period_acts))

            if has_buckets:
                period_hists = [
                    a.intensity_histogram for a in period_acts if a.intensity_histogram
                ]
                if period_hists:
                    resolved = period_threshold if period_threshold else thresholds[sport]
                    row.extend(_flat_bucket_minutes(period_hists, resolved, sport))
                else:
                    row.extend([0] * num_bands)

            rows.append(row)

        # Drop columns that are zero in every period (power zones on a run,
        # bucket bands with no histogram data, absent HR sub-zones) — an
        # all-zero column is pure token noise in the TSV.
        keep = [0, 1, 2] + [
            i for i in range(3, len(columns)) if any(r[i] not in (0, 0.0, "") for r in rows)
        ]
        columns = [columns[i] for i in keep]
        rows = [[r[i] for i in keep] for r in rows]

        sport_data["periods"] = _to_tsv(columns, rows)
        sports_data[sport] = sport_data

    coverage = _render_coverage(
        len(activities),
        active_sports,
        lookback,
        aggregation,
        start,
        end,
    )

    return DistributionResult(
        coverage=coverage,
        sports_data=sports_data,
        notes=notes,
    )
