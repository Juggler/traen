"""One answer to "what were the conditions, and if not, why not".

**Why this is a description and never an adjustment.** Not because the effect is
small — the retired heat-conditioned doctrine graded it *well supported* that
internal load rises for the same external pace and self-paced output drops — but
because **this archive cannot identify it**.

Every comparison available here is between uncontrolled sessions: different
fitness, season, phase, route and intent, spread over seven years, with only
``intensity_ratio`` available as a filter. That design estimates nothing. The
descriptive spreads it produces (spec 0.1d) are summaries of confounded
sessions, not effect sizes, and an earlier version of this docstring used them
as if they were.

What the archive CAN say is how little heat is in it: the hottest session ever
recorded is **30.0 C**, there are **26** above 25 C in seven years, and the
longest run of consecutive days carrying a session above 25 C is **two**, for
both athletes, against that doctrine's ~5-14 day induction. So this module
reports what the conditions were and adjusts nothing — a refusal to guess, not a
finding that there is nothing to correct for.

**The provider's coverage is a GPS question, not a data-quality one.** A
temperature is present if and only if the activity had a position fix: measured,
GPS+temp 1 390, no-GPS+temp **0**, GPS-but-no-temp 558 of which 555 are
``virtual_ride`` (Zwift supplies synthetic coordinates and the lookup at them
returns an empty record). On genuinely outdoor located activities the fill rate
is **99.8 %**.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from traen.analytics.environment.models import (
    ConditionsState,
    ObservedConditions,
    SeriesConditions,
)

# The one "no outdoor environment" set. It is DEFINED beside `ConditionsState`
# in `traen/schemas/conditions.py` (with its rationale) so the sync transform —
# which writes `activity_results.conditions` and sits below this layer — decides
# from the same set every reader here does; re-exported so readers keep importing
# it from this module.
from traen.schemas.conditions import NOT_OUTDOOR_TYPE_KEYS


def resolve_activity_conditions(
    *,
    type_key: str | None,
    provider: str,
    weather: Mapping | None,
    has_gps: bool,
) -> ObservedConditions:
    """The conditions of one effort, or the named reason there are none.

    Precedence, and each step is load-bearing:

    1. A manual self-report has no device and no position — ``NO_LOOKUP``, and
       distinct from a device row whose lookup came back empty.
    2. An indoor / virtual / pool type has no outdoor environment — ``NOT_OUTDOOR``
       BEFORE the payload is inspected (see ``NOT_OUTDOOR_TYPE_KEYS``).
    3. A record carrying a temperature — ``OBSERVED``.
    4. Located, no record — ``NOT_RETURNED``.
    5. Otherwise — ``UNLOCATED``.

    ``weather`` may be a real dict or ``None``. Before 2026-09-02
    ``activity_results.weather`` was **never SQL NULL** (0 of 2 844 rows): the
    bare ``JSON`` type persisted an assigned ``None`` as JSON ``null``. The
    column is ``none_as_null`` now and migration d65e554ba82c nulled the stored
    ``null`` scalars, so ``weather IS NULL`` is trustworthy — but a SQL predicate
    in this area should still test ``weather->>'temp_c'``: a located row whose
    lookup came back empty is a real dict without a temperature, not a NULL.
    """
    if provider == "manual":
        return ObservedConditions(state=ConditionsState.NO_LOOKUP)
    if type_key in NOT_OUTDOOR_TYPE_KEYS:
        return ObservedConditions(state=ConditionsState.NOT_OUTDOOR)

    values = weather if isinstance(weather, Mapping) else {}
    # `is not None`, never truthiness: 0.0 C is a temperature and 40 rows in
    # this archive are below freezing. Gap 9's rule — a recorded ZERO is an
    # answer, everywhere.
    if _num(values.get("temp_c")) is not None:
        return ObservedConditions(
            state=ConditionsState.OBSERVED,
            temp_c=_num(values.get("temp_c")),
            apparent_temp_c=_num(values.get("apparent_temp_c")),
            dew_point_c=_num(values.get("dew_point_c")),
            humidity_pct=_num(values.get("humidity_pct")),
            wind_speed_ms=_num(values.get("wind_speed_ms")),
            wind_gust_ms=_num(values.get("wind_gust_ms")),
            description=_text(values.get("description")),
        )
    return ObservedConditions(
        state=ConditionsState.NOT_RETURNED if has_gps else ConditionsState.UNLOCATED
    )


def conditions_from_rows(
    *, weather: Mapping | None, raw_data: Mapping | None, provider: str
) -> ObservedConditions:
    """``resolve_activity_conditions`` over the two stored blobs, for every caller.

    Takes DICTS, never ORM rows, so this package stays importable by the pure
    modules and ``check_environment_purity`` keeps its meaning. Callers pass
    ``activity.weather``, ``raw.raw_data`` and ``raw.provider``.

    One function rather than the same four lines in the peak deriver, the race
    producer and the efficiency block — gap 21's rule after it collapsed three
    private copies of a block resolver onto one.
    """
    raw = raw_data if isinstance(raw_data, Mapping) else {}
    activity_type = raw.get("activityType")
    type_key = (
        activity_type.get("typeKey") if isinstance(activity_type, Mapping) else None
    )
    return resolve_activity_conditions(
        type_key=type_key if isinstance(type_key, str) else None,
        provider=provider,
        weather=weather,
        # Zwift supplies synthetic coordinates, so a position fix is NOT
        # evidence of being outdoors — which is why the type decides first.
        has_gps=raw.get("startLatitude") is not None,
    )


def summarise_series_conditions(
    stored: Iterable[Mapping | None] | Sequence[Mapping | None],
) -> SeriesConditions:
    """Describe the conditions across one comparable-effort series.

    ``stored`` is a sequence of conditions blobs (``threshold_state.retest`` passes
    one per block), in any order, including ``None`` for a row with none recorded.
    Those count in ``n_observations`` and appear nowhere else: a row with no
    recorded conditions is not a row with no conditions, and quietly dropping it
    would make coverage read as complete over the subset that happens to have
    been re-derived.

    Publishes a span and nothing else — no verdict, no threshold, no note. See
    ``SeriesConditions``.
    """
    temps: list[float] = []
    states: dict[str, int] = {}
    total = 0
    for blob in stored:
        total += 1
        if not isinstance(blob, Mapping):
            states["unrecorded"] = states.get("unrecorded", 0) + 1
            continue
        state = blob.get("state")
        key = state if isinstance(state, str) else "unrecorded"
        states[key] = states.get(key, 0) + 1
        value = _num(blob.get("temp_c"))
        if value is not None:
            temps.append(value)

    lo = min(temps) if temps else None
    hi = max(temps) if temps else None
    return SeriesConditions(
        n_observations=total,
        n_with_temperature=len(temps),
        temp_c_min=lo,
        temp_c_max=hi,
        # A span needs two points. One observation's span is not zero, and
        # reporting 0.0 there would read as "these efforts were in identical
        # conditions" on the strength of a single measurement.
        temp_c_span=round(hi - lo, 1) if len(temps) >= 2 else None,
        states=states,
    )


def _num(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None
