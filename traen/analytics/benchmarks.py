"""benchmarks — typical outputs per training intensity.

Synchronous reads over a SQLAlchemy Session, scoped to one athlete by row-level
security (no `athlete_id` filter here: tenancy is implicit). The athlete's today is
`traen.timezone.athlete_today()` (issue #282); results are Pydantic models.
"""

from __future__ import annotations

import datetime as dt
import statistics

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from traen.analytics.activity_columns import defer_heavy_activity_columns
from traen.analytics.sanity import SanityVerdict, check_speed
from traen.analytics.threshold_state.candidates import athlete_flagged
from traen.clock_text import clock_seconds, clock_text
from traen.db.models import ActivityResult, ActivitySplit
from traen.enums import SportType, SportWord
from traen.plan.dates import iso_week_of, iso_weeks_between
from traen.timezone import athlete_day, athlete_today, athlete_zone, utc_bounds_for_local_days

# ---------------------------------------------------------------------------
# Shared constants
# ---------------------------------------------------------------------------

_VALID_INTENTS = {"recovery", "endurance", "tempo", "threshold", "vo2max", "sprint"}
_INTENT_ORDER = ["recovery", "endurance", "tempo", "threshold", "vo2max", "sprint"]


# ---------------------------------------------------------------------------
# Work-split metric extraction (verbatim from source)
# ---------------------------------------------------------------------------


def _get_work_splits(row: ActivityResult) -> list[ActivitySplit]:
    """Return work splits with valid duration, or empty list."""
    return [s for s in (row.splits or []) if s.split_type == "work" and s.duration_seconds and s.duration_seconds > 0]


def _work_pace_seconds(splits: list[ActivitySplit]) -> float | None:
    """Seconds per km over the work splits: their total time over their total distance.

    Pace is time per distance, so its mean is weighted by DISTANCE. Weighting each lap's
    pace by its time (what this did) counts a slow lap more because it takes longer: 1 km
    in 4:00 and 1 km in 6:00 averaged 5:12 where the athlete ran 2 km in 10:00, 5:00
    (BH-47). A lap that carries a pace and no distance counts the distance its pace
    implies (time over pace), which is the same weighting.
    """
    seconds = metres = 0.0
    for s in splits:
        if s.distance_meters and s.distance_meters > 0:
            seconds += s.duration_seconds
            metres += s.distance_meters
        elif s.avg_pace and (per_km := clock_seconds(s.avg_pace)):
            seconds += s.duration_seconds
            metres += s.duration_seconds / per_km * 1000
    return seconds / metres * 1000 if metres > 0 else None


def _extract_work_metrics(
    row: ActivityResult,
) -> tuple[float | None, float | None, int | None]:
    """Extract duration-weighted power and HR, and distance-weighted pace (seconds per
    km), from work splits."""
    work_splits = _get_work_splits(row)

    if not work_splits:
        pace_secs = clock_seconds(row.avg_pace) if row.avg_pace else None
        return (
            float(row.avg_power) if row.avg_power is not None else None,
            pace_secs,
            row.avg_hr,
        )

    # Weighted power
    power_splits = [s for s in work_splits if s.avg_power is not None]
    if power_splits:
        power_dur = sum(s.duration_seconds for s in power_splits)
        w_power = sum(s.avg_power * s.duration_seconds for s in power_splits) / power_dur
    else:
        w_power = None

    # Pace (as seconds per km): total time over total distance
    w_pace = _work_pace_seconds(work_splits)

    # Weighted HR
    hr_splits = [s for s in work_splits if s.avg_hr is not None]
    if hr_splits:
        hr_dur = sum(s.duration_seconds for s in hr_splits)
        w_hr = sum(s.avg_hr * s.duration_seconds for s in hr_splits) / hr_dur
    else:
        w_hr = None

    return (w_power, w_pace, round(w_hr) if w_hr is not None else None)


# ---------------------------------------------------------------------------
# Structure classification
# ---------------------------------------------------------------------------


def _classify_structure(row: ActivityResult) -> str:
    """Classify a session as 'continuous', 'interval_short', or 'interval_long'.

    Work splits are the one source. A repeat block in the generated title
    (``4x4 min``) is rendered FROM those same splits, so a row without work
    splits has no interval structure to read anywhere else. A former fallback
    regex-parsed the title for ``4x4:00`` — a format the title generator never
    emitted, behind a ``re.match`` anchored at a title that always opens with the
    sport name — and could not fire (audit 2.12).
    """
    work_splits = _get_work_splits(row)
    if not work_splits:
        return "continuous"
    durations = sorted(s.duration_seconds for s in work_splits)
    median_dur = durations[len(durations) // 2]
    return "interval_short" if median_dur < 300 else "interval_long"


def _render_structure_mix(structures: list[str]) -> str:
    """Build a human-readable structure mix string."""
    counts: dict[str, int] = {}
    for s in structures:
        counts[s] = counts.get(s, 0) + 1

    if len(counts) == 1:
        label = next(iter(counts))
        return f"all_{label}"

    parts = []
    if "continuous" in counts:
        parts.append(f"{counts['continuous']}c")
    total_intervals = counts.get("interval_short", 0) + counts.get("interval_long", 0)
    if total_intervals:
        parts.append(f"{total_intervals}i")
    return f"mixed({'+'.join(parts)})"


# ---------------------------------------------------------------------------
# Confidence tier + percentile helpers (verbatim from source)
# ---------------------------------------------------------------------------


def _confidence_tier(n: int) -> str:
    if n >= 7:
        return "sufficient"
    if n >= 5:
        return "usable"
    if n >= 3:
        return "low"
    return "insufficient"


def _percentile(values: list[float], pct: float) -> float:
    """Compute percentile using linear interpolation. pct in [0, 100]."""
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    k = (pct / 100) * (n - 1)
    f = int(k)
    c = f + 1
    if c >= n:
        return sorted_vals[-1]
    d = k - f
    return sorted_vals[f] + d * (sorted_vals[c] - sorted_vals[f])


# ---------------------------------------------------------------------------
# Coverage renderer (verbatim from source)
# ---------------------------------------------------------------------------


def _render_coverage(
    sessions_count: int,
    from_d: dt.date,
    to_d: dt.date,
    sport: str,
    weeks_total: int,
    weeks_with_sessions: int,
) -> str:
    # Calendar (ISO) weeks, the ones `weeks_with_sessions` counts: a window of N weeks that starts
    # midweek touches N + 1 of them, and the wording says which weeks these are.
    weeks_without = weeks_total - weeks_with_sessions
    base = (
        f"{sessions_count} {sport} sessions across {weeks_total} calendar weeks "
        f"({from_d.isoformat()} to {to_d.isoformat()})"
    )
    if weeks_without > 0:
        return f"{base}; {weeks_without}/{weeks_total} calendar weeks had no {sport} sessions"
    return base


# ---------------------------------------------------------------------------
# Sanity filter (verbatim from source)
# ---------------------------------------------------------------------------


def _fails_sanity(row: ActivityResult, sport: str) -> bool:
    """Return True if the row's pace/speed exceeds world-record thresholds."""
    if row.distance_km and row.duration_minutes and row.duration_minutes > 0:
        mps = (row.distance_km * 1000) / (row.duration_minutes * 60)
        if check_speed(sport, mps) == SanityVerdict.IMPOSSIBLE:
            return True
    return False


# ---------------------------------------------------------------------------
# Pydantic result models
# ---------------------------------------------------------------------------


class BenchmarkRow(BaseModel):
    """One benchmark row for a single session intent."""

    model_config = {"extra": "forbid"}

    intent: str
    structure_mix: str
    # Bike fields (None for run/swim)
    median_power_w: int | None = None
    p25_power_w: int | None = None
    p75_power_w: int | None = None
    # Run/swim fields (None for bike). Quartiles are direction-named because
    # pace inverts numerically (a faster quartile is a smaller number).
    median_pace: str | None = None
    slow_q_pace: str | None = None  # the easier quartile of work efforts
    fast_q_pace: str | None = None  # the harder quartile of work efforts
    # Shared
    median_hr_bpm: int | None = None
    typical_duration_min: int | None = None
    n: int = 0
    confidence: str = "insufficient"
    most_recent: str = ""


class BenchmarksResult(BaseModel):
    """Container returned by get_benchmarks."""

    model_config = {"extra": "forbid"}

    sport: str
    lookback_weeks: int
    window: str
    sessions_analyzed: int
    days_since_last_session: int
    rows: list[BenchmarkRow] = Field(default_factory=list)
    coverage: str = ""
    notes: list[str] = Field(default_factory=list)
    sanity_messages: list[str] = Field(default_factory=list)
    # Populated when rows is empty and the cause is volume-only sessions
    volume_only_note: str | None = None

    def diagnostic_note(self) -> str:
        """The one-line reason there are no benchmark rows."""
        return self.volume_only_note or (
            f"no intent-classified {self.sport} sessions in the last {self.lookback_weeks} weeks "
            "— benchmarks group by session intent (recovery/endurance/tempo/threshold/vo2max/"
            "sprint), assigned by the classifier during the Garmin sync transform; activities "
            "that predate it stay unclassified until a re-sync"
        )

    def agent_view(self) -> dict:
        """The token-efficient `--json` / MCP envelope over this result.

        Trend is a separate result woven in by the command (it depends on the
        --trend flag), so it is layered on there, not here."""
        if not self.rows:
            return {
                "sport": self.sport,
                "lookback_weeks": self.lookback_weeks,
                "rows": [],
                "coverage": self.coverage,
                "notes": self.notes,
                "sanity_messages": self.sanity_messages,
                "note": self.diagnostic_note(),
            }
        payload: dict = {
            "sport": self.sport,
            "lookback_weeks": self.lookback_weeks,
            "window": self.window,
            "sessions_analyzed": self.sessions_analyzed,
            "days_since_last_session": self.days_since_last_session,
            "rows": [r.model_dump(exclude_none=True) for r in self.rows],
            "coverage": self.coverage,
        }
        if self.notes:
            payload["notes"] = self.notes
        if self.sanity_messages:
            payload["sanity_messages"] = self.sanity_messages
        return payload


# ---------------------------------------------------------------------------
# Public API — benchmarks
# ---------------------------------------------------------------------------


def get_benchmarks(
    session: Session,
    *,
    sport: SportWord,
    lookback_weeks: int = 12,
) -> BenchmarksResult:
    """Return typical outputs per training intensity for `sport`.

    Always returns a BenchmarksResult. Check `.rows` — if empty, check
    `.volume_only_note` and `.notes` for the reason.
    """
    sport_enum = SportType(sport)
    # The window is a span of ATHLETE-LOCAL DAYS, and the bound it is read with
    # has to be the UTC instant that OPENS the first of them. `datetime.now()`
    # was naive HOST-local compared against a naive-UTC column, so under the
    # pinned Copenhagen process zone the 12-week window opened two hours late,
    # and under any other athlete's zone somewhere else again (#282). Being
    # day-granular also makes the same read twice in one day the same read.
    # The selection is otherwise untouched: still only a lower bound, so a
    # future-dated row still counts here exactly as it did.
    zone = athlete_zone()
    today = athlete_today(zone)
    from_d = today - dt.timedelta(weeks=lookback_weeks)
    from_dt, _ = utc_bounds_for_local_days(from_d, today, zone)

    # Fetch rows (eager-load splits for work-split metric extraction)
    stmt = (
        select(ActivityResult)
        .where(
            ActivityResult.sport_type == sport_enum,
            ActivityResult.started_at >= from_dt,
        )
        .options(*defer_heavy_activity_columns(), selectinload(ActivityResult.splits))
        .order_by(ActivityResult.started_at.desc())
    )
    rows = session.execute(stmt).scalars().all()

    # Filter
    notes: list[str] = []
    sanity_msgs: list[str] = []
    volume_only_count = 0
    flagged_count = 0
    filtered: list[ActivityResult] = []

    for r in rows:
        if r.data_tier == "volume_only":
            volume_only_count += 1
            continue
        intent = (r.session_intent or {}).get("primary")
        if intent not in _VALID_INTENTS:
            continue
        # A recording flagged as a glitch is no benchmark (WP34). Tested after the gates above, so the count
        # is of sessions that would otherwise have been read.
        if athlete_flagged(r.anomalies):
            flagged_count += 1
            continue
        if _fails_sanity(r, sport):
            d = athlete_day(r.started_at, zone).isoformat()
            sanity_msgs.append(f"{d} {intent} session dropped: speed exceeds world-record threshold")
            continue
        filtered.append(r)

    if volume_only_count > 0:
        notes.append(f"{volume_only_count} volume-only sessions excluded from {sport} benchmarks")
    if flagged_count:
        from traen.analytics.flagged_recording import flagged_count_sentence

        notes.append(flagged_count_sentence(flagged_count, f"left out of the {sport} benchmarks"))

    if not filtered:
        if volume_only_count > 0:
            vol_note = (
                f"{volume_only_count} {sport} sessions in the last {lookback_weeks} weeks "
                "are volume-only (time + distance only) — no HR or interval data to derive "
                "performance benchmarks"
            )
        else:
            vol_note = None
        return BenchmarksResult(
            sport=sport,
            lookback_weeks=lookback_weeks,
            window=f"{lookback_weeks} weeks ({from_d.isoformat()} to {today.isoformat()})",
            sessions_analyzed=0,
            days_since_last_session=-1,
            rows=[],
            coverage="",
            notes=notes,
            sanity_messages=sanity_msgs,
            volume_only_note=vol_note,
        )

    # Group by intent
    groups: dict[str, list[ActivityResult]] = {}
    for r in filtered:
        intent = r.session_intent["primary"]
        groups.setdefault(intent, []).append(r)

    # Days since last session — counted in whole days on the athlete's calendar,
    # never as a difference between a host clock and a stored UTC instant.
    most_recent_dt = max(r.started_at for r in filtered)
    days_since = (today - athlete_day(most_recent_dt, zone)).days

    # Coverage, over the ISO weeks the window touches: today - 12 weeks .. today is 13 of them.
    session_weeks = {iso_week_of(athlete_day(r.started_at, zone)) for r in filtered}
    weeks_with = len(session_weeks)

    # Build per-intent rows
    is_bike = sport == "bike"
    sorted_intents = [i for i in _INTENT_ORDER if i in groups]
    benchmark_rows: list[BenchmarkRow] = []

    for intent in sorted_intents:
        intent_rows = groups[intent]
        n = len(intent_rows)
        structures = [_classify_structure(r) for r in intent_rows]
        structure_mix = _render_structure_mix(structures)
        confidence = _confidence_tier(n)
        most_recent = athlete_day(max(r.started_at for r in intent_rows), zone).isoformat()

        durations = [r.duration_minutes for r in intent_rows if r.duration_minutes]
        typical_dur: int | None = round(statistics.median(durations)) if durations else None

        metrics = [_extract_work_metrics(r) for r in intent_rows]
        hrs = [m[2] for m in metrics if m[2] is not None and m[2] > 0]
        median_hr: int | None = round(statistics.median(hrs)) if hrs else None

        if is_bike:
            powers = [m[0] for m in metrics if m[0] is not None]
            if powers:
                median_p: int | None = round(statistics.median(powers))
                p25: int | None = round(_percentile(powers, 25))
                p75: int | None = round(_percentile(powers, 75))
            else:
                median_p = p25 = p75 = None
            benchmark_rows.append(
                BenchmarkRow(
                    intent=intent,
                    structure_mix=structure_mix,
                    median_power_w=median_p,
                    p25_power_w=p25,
                    p75_power_w=p75,
                    median_hr_bpm=median_hr,
                    typical_duration_min=typical_dur,
                    n=n,
                    confidence=confidence,
                    most_recent=most_recent,
                )
            )
        else:
            pace_secs = [m[1] for m in metrics if m[1] is not None]
            if pace_secs:
                median_pace: str | None = clock_text(round(statistics.median(pace_secs)))
                slow_q_pace: str | None = clock_text(round(_percentile(pace_secs, 75)))
                fast_q_pace: str | None = clock_text(round(_percentile(pace_secs, 25)))
            else:
                median_pace = slow_q_pace = fast_q_pace = None
            benchmark_rows.append(
                BenchmarkRow(
                    intent=intent,
                    structure_mix=structure_mix,
                    median_pace=median_pace,
                    slow_q_pace=slow_q_pace,
                    fast_q_pace=fast_q_pace,
                    median_hr_bpm=median_hr,
                    typical_duration_min=typical_dur,
                    n=n,
                    confidence=confidence,
                    most_recent=most_recent,
                )
            )

    coverage = _render_coverage(len(filtered), from_d, today, sport, len(iso_weeks_between(from_d, today)), weeks_with)
    window = f"{lookback_weeks} weeks ({from_d.isoformat()} to {today.isoformat()})"

    return BenchmarksResult(
        sport=sport,
        lookback_weeks=lookback_weeks,
        window=window,
        sessions_analyzed=len(filtered),
        days_since_last_session=days_since,
        rows=benchmark_rows,
        coverage=coverage,
        notes=notes,
        sanity_messages=sanity_msgs,
    )
