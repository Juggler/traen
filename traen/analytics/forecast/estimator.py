"""Estimate a planned session's training load (TSS) from its prescription.

A swim is the flat rate on its planned minutes, as its recording or log is on its own
(`_swim_session_estimate`; traen/swim_load.py): no intensity enters its load, so the
execution report's swim delta is a difference of duration and of nothing else. Its bouts'
pace-weighted sum (IF cubed) is kept as a reading for the planned class alone
(:func:`swim_pace_weighted_reading`).

A run or ride mirrors the executed load model load_score = (duration_h * IF^2) * 100
(one formula for both sides, traen/tss.py). Per structured bout:
    bout_tss = duration_hours * IF^2 * 100
summed over the flattened session. IF comes from the prescription intensity via
intensity_resolver.intensity_fraction, which needs no anchor value for percent and
zone targets (a bout whose anchor is unusable is marked `anchor_unusable`); a swim
offset resolves against CSS and needs it (without one it is marked
`offset_anchor_unusable` and falls back); a fallback ladder covers bouts/sessions
without a resolvable intensity, marking them low-confidence. An HR-anchored run or
bike bout is the exception to IF² on its own fraction: it is forecast on the
instrument the executed side will score it with (session stimulus W3c,
:func:`_hr_anchored_tss`).

A bout with no duration to load (a distance with no speed reference, an open step with
no time) takes its time from the session's authored total, when that holds more than
the timed bouts (`authored_duration`), as part of one continuous span whose RPE reads at
the span's length (:func:`_span_reading`); otherwise it loads nothing and the estimate says
`no_duration` (:func:`estimate_session_tss`). A swim written in metres for an athlete
with no CSS once forecast its timed rests alone, 2.2 TSS for an hour, and its prediction
record froze that as the planned load (2026-10-04's first-Sunday audit).
"""

from __future__ import annotations

from traen.analytics.audit.constants import DEFAULT_REFERENCE_FOR_SPORT
from traen.analytics.forecast.models import (
    AUTHORED_DURATION,
    NO_DURATION,
    SWIM_FLAT_RATE,
    DurationResult,
    ExecutedInstrument,
    SessionEstimate,
)
from traen.enums import SportType
from traen.intensity_resolver import (
    IntensityTarget,
    anchor_value,
    anchor_zone_key,
    intensity_fraction,
    offset_resolvable,
)
from traen.plan.prescriptions.strength import resolve_strength_tss
from traen.plan.schema import PlannedSession
from traen.rpe import COGGAN_POWER, authored_rpe, bout_rpe_fraction, rated_bout_fraction
from traen.schemas.interval_adherence import PlannedBout
from traen.swim_load import swim_load
from traen.transformers.garmin import (
    RESTING_HR_FALLBACK_RATIO,
    hr_load_model,
    summary_hr_load_score,
)
from traen.transformers.plan_flattener import flatten_plan
from traen.transformers.swim_report import SWIM_LOAD_EXPONENT
from traen.tss import DURATION_FALLBACK_TSS_PER_HOUR, tss

# A planned "other" session scores the executed rate, `tss.DURATION_FALLBACK_TSS_PER_HOUR`
# (E-S94), as strength does through resolve_strength_tss. A run or bike with no structure
# to flatten scores this flat rate instead: unchanged since before E-S94, and unsourced.
STRUCTURELESS_ENDURANCE_TSS_PER_HOUR = 30.0
DEFAULT_OPEN_IF = 0.65  # endurance-ish, used for open/duration-only bouts

# No prescribable bout exceeds ~3x threshold (short neuromuscular sprints). Any
# resolved IF above this is corrupt input, not training — cap it and say so,
# rather than letting one bad target explode the projection (a 106-as-fraction
# typo once produced a 468k-TSS session and a projected TSB of -10,682).
_MAX_PLAUSIBLE_IF = 3.0


# Speed reference for distance->time: prefer the bout's own anchor, else the
# sport's natural one (swim distance sets are the norm and must derive off CSS).
_SPEED_KEY_FOR_OF = {"threshold_pace": "threshold_speed", "threshold_speed": "threshold_speed", "css": "css"}
_SPEED_KEY_FOR_SPORT = {"run": "threshold_speed", "swim": "css"}

# Two of the fallback ladder's reason tokens, read again by `_span_reading`.
_RPE_FALLBACK = "rpe_fallback"
_OFFSET_ANCHOR_UNUSABLE = "offset_anchor_unusable"


def bout_duration_hours(
    bout: PlannedBout, intensity_if: float | None, profile: dict, sport: str | None = None
) -> float | None:
    """Duration in hours: from time, else distance / (IF x speed reference), else its share of
    a swim send-off (``plan_flattener.send_off_shares``).

    A send-off share is the clock of the swim and the wall rest the clock leaves. With a
    speed reference the swim keeps its pace-derived time, capped at the share (a pace slower
    than the send-off cannot make the interval), and the rest is :func:`send_off_rest_hours`;
    without one the whole share is the bout's (no pace splits it). Either way one iteration
    lasts the send-off (WORKLOG D178)."""
    if bout.duration_seconds is not None:
        return bout.duration_seconds / 3600.0
    share = bout.send_off_share_seconds / 3600.0 if bout.send_off_share_seconds is not None else None
    if bout.distance_meters is not None and intensity_if is not None:
        key = _SPEED_KEY_FOR_OF.get(bout.intensity_of or "") or _SPEED_KEY_FOR_SPORT.get(sport or "")
        speed_ref = profile.get(key) if key else None
        if speed_ref:
            speed = intensity_if * speed_ref  # m/s
            if speed > 0:
                hours = (bout.distance_meters / speed) / 3600.0
                return hours if share is None else min(hours, share)
    return share


def send_off_rest_hours(bout: PlannedBout, swim_hours: float | None) -> float:
    """The wall rest a send-off leaves after ``bout``'s swim (:func:`bout_duration_hours`):
    its share less the swim, else 0. Counted in the minutes and read as a rest step, so a
    send-off set reads as the same set written with explicit rest steps (D178)."""
    if bout.send_off_share_seconds is None or bout.duration_seconds is not None or swim_hours is None:
        return 0.0
    return max(0.0, bout.send_off_share_seconds / 3600.0 - swim_hours)


def implicit_rest(bout: PlannedBout, hours: float) -> PlannedBout:
    """The rest step a send-off leaves after ``bout``, as an authored rest step would flatten."""
    return bout.model_copy(update=dict(
        intent="recovery", name=f"{bout.name} (rest to the send-off)", duration_seconds=hours * 3600.0,
        distance_meters=None, intensity_zone=None, intensity_percent=None, intensity_of=None,
        intensity_offset=None, rpe_min=None, rpe_max=None, cadence_min=None, cadence_max=None,
        recovery_seconds_after=None, recovery_style=None, send_off_share_seconds=None,
        activity="rest", own_recovery_style=None,
    ))


def bout_if(
    bout: PlannedBout, profile: dict, zone_sets: dict, sport: str | None = None
) -> tuple[float, str | None]:
    """Return (IF, fallback_reason). reason is None for a clean zone/percent/offset resolve.

    A percent or zone prescription fixes its IF without the anchor's value, so a
    bout whose anchor is unusable still forecasts at its prescribed IF; it is
    marked ``anchor_unusable``, which keeps its session at low confidence and
    names why. Only a distance bout's duration still needs the anchor
    (`bout_duration_hours`).

    A swim offset ("+5s/100m" off CSS) resolves against CSS: speed fraction =
    CSS pace / (CSS pace + offset). It is a fraction only relative to a known
    CSS, so without a usable one the bout stays on the RPE or open fallback,
    marked ``offset_anchor_unusable``. An offset on an anchor that is not a speed
    (``offset_resolvable``) names no fraction at all and falls back like a
    malformed offset.

    ``sport`` places an RPE fallback in that sport's served zone system
    (:func:`_fallback_if`).
    """
    modes = (bout.intensity_zone, bout.intensity_percent, bout.intensity_offset)
    if bout.intensity_of and any(m is not None for m in modes):
        try:
            target = IntensityTarget(
                zone=bout.intensity_zone,
                percent=bout.intensity_percent,
                offset=bout.intensity_offset,
                of=bout.intensity_of,
            )
            if target.offset is not None and not offset_resolvable(target.of):
                return _fallback_if(bout, sport, zone_sets, profile)
            usable = anchor_value(profile, target.of) is not None
            if target.offset is not None and not usable:
                return (_fallback_if(bout, sport, zone_sets, profile)[0], _OFFSET_ANCHOR_UNUSABLE)
            if_value = intensity_fraction(target, profile, zone_sets)
            if if_value > _MAX_PLAUSIBLE_IF:
                return (_MAX_PLAUSIBLE_IF, "implausible_intensity_capped")
            if not usable:
                return (if_value, "anchor_unusable")
            return (if_value, None)
        except (ValueError, KeyError):
            pass  # unknown reference / bad zone / malformed offset -> fall through
    return _fallback_if(bout, sport, zone_sets, profile)


def _fallback_if(
    bout: PlannedBout, sport: str | None = None, zone_sets: dict | None = None, profile: dict | None = None
) -> tuple[float, str]:
    """The IF a bout without a resolvable prescription is forecast at: its RPE, else open.

    An RPE reads the one RPE module's rule (:func:`rpe_reading`): a short work bout on the
    bout table (Coggan's CR10 per level) in the sport's served zone system, or on Coggan's
    own power levels without a sport; from 20 min its load holds until Friel's session
    table catches up, then the session table. An RPE outside 1-10 (a stored row; new writes are refused) reads as open.
    """
    fraction = rpe_reading(bout, sport, profile or {}, zone_sets)
    if fraction is not None:
        return (fraction, _RPE_FALLBACK)
    return (DEFAULT_OPEN_IF, "open_fallback")


def rpe_reading(bout: PlannedBout, sport: str | None, profile: dict, zone_sets: dict | None) -> float | None:
    """The fraction of its anchor an RPE-rated ``bout`` reads, by the one rule
    (:func:`traen.rpe.rated_bout_fraction`); None without an RPE on the 1-10 scale.

    A work bout reads the intensity its load implies, ``max(session-table load,
    bout-table load up to 20 min)`` read back on the sport's own reading exponent (a swim cubes),
    so that load never falls as it lengthens. The session table's load is Friel's TSS on
    every sport, so a swim reads the CSS fraction whose cube gives it
    (:func:`traen.rpe.rated_bout_load`); the fraction places a swim's pace, zone and class,
    never its load, which is the flat rate. Its minutes are its authored time, else its
    distance timed at its bout-table reading against the sport's speed anchor (unknown
    without one, which reads the bout table). The audit's distribution and W2b's expected
    power or pace read this too, so no two readers disagree on a bout.
    """
    rpe = authored_rpe(bout.rpe_min, bout.rpe_max)
    if rpe is None:
        return None
    key = DEFAULT_REFERENCE_FOR_SPORT.get(sport or "", COGGAN_POWER)
    minutes: float | None = None
    if bout.intent == "work":
        if bout.duration_seconds is not None:
            minutes = bout.duration_seconds / 60.0
        else:
            hours = bout_duration_hours(bout, bout_rpe_fraction(rpe, key, zone_sets), profile, sport)
            minutes = hours * 60.0 if hours is not None else None
    exponent = SWIM_LOAD_EXPONENT if sport == "swim" else 2
    return rated_bout_fraction(
        rpe, minutes=minutes, work=bout.intent == "work", key=key, zone_sets=zone_sets, exponent=exponent
    )


#: The HR anchors, by the sport whose LTHR each is.
_HR_ANCHOR_SPORT = {"lthr_bike": "bike", "lthr_run": "run"}


def _hr_anchored_tss(
    bout: PlannedBout, hr_fraction: float, reason: str | None, hours: float, profile: dict, zone_sets: dict,
    sport: str | None,
) -> tuple[float, str] | None:
    """An HR-anchored bout's load on the instrument the executed side will score it with
    (session stimulus W3c, decision D3; problem P6c), or None for any other bout.

    ``hr_fraction`` is the bout's resolved fraction of LTHR, anchor-free for a percent or
    zone target (W3a). Squaring it, as for a fraction of FTP, put 80 % LTHR at 64 per
    hour where the executed side measures about 42.

    The instrument is :class:`~traen.analytics.forecast.models.ExecutedInstrument`'s, chosen
    the way the sync transform chooses it: from the transform's own stale-inclusive anchor
    set as of the day the profile was read (``zones_view.resolver_inputs``), so a run
    whose threshold pace is only stale-admitted still forecasts on pace. A profile that
    did not come from there is judged on its own anchors.

    - **Pace (a run) or power (a ride):** the bout forecasts at the output it is expected
      to produce, W2b's inverse mapping of the zones' correspondence
      (``response.expected.expected_output_fraction``), then IF². Named
      ``hr_mapped_to_pace`` or ``hr_mapped_to_power``: a population mapping, wide
      individually. The IF comes from fractions, so no stale value enters it.
    - **HR (no threshold pace, no FTP, even stale):** the bout forecasts on W3f's HR load
      model, the function the executed summary path scores a steady session with
      (``garmin.summary_hr_load_score``). The model is the one ``hr_load_model`` picks,
      named ``hr_load_<model>``: the published convention only with an LTHR and an
      observed HRmax above it, weighted as the transform weights it (the stored profile
      sex the one anchor snapshot put in ``ExecutedInstrument.hr_load_inputs``, handed on
      here and compared only in ``hr_load_model``: gap 14's scope amendment, extended to
      the forecast on 2026-10-02), else today's ``trimp_lthr`` variant. The record and
      the reason name the model, never the input. Its resting HR is the
      athlete's observed one (``wellness_view.observed_resting_hr``, the transform's own
      reader), else the executed side's fallback (``RESTING_HR_FALLBACK_RATIO`` of LTHR).
      Without an LTHR in the profile it computes in fractions of LTHR, which that variant
      needs no value for, at the fallback ratio: an observed resting HR cannot be placed
      without the LTHR it is a fraction of.

    The bout's own anchor still marks ``anchor_unusable`` when the LTHR is unusable. Its
    minutes are unchanged: ``hours`` is the caller's, from the authored time.
    """
    hr_sport = _HR_ANCHOR_SPORT.get(bout.intensity_of or "")
    if hr_sport is None or hr_sport != sport or reason not in (None, "anchor_unusable"):
        return None
    reasons = [reason] if reason else []
    instrument = ExecutedInstrument.of(profile)
    if (instrument.run if sport == "run" else instrument.bike) != "hr":
        from traen.analytics.response.expected import expected_output_fraction  # it imports this module

        fraction = expected_output_fraction(sport, hr_fraction, zone_sets)
        if fraction is None:
            return None
        reasons.append("hr_mapped_to_pace" if sport == "run" else "hr_mapped_to_power")
        return (tss(hours, fraction), ",".join(reasons))
    lthr = anchor_value(profile, bout.intensity_of)
    scale = float(lthr) if lthr is not None else 1.0
    resting = instrument.resting_hr if lthr is not None else None
    if resting is None or not 0 < resting < scale:
        resting = scale * RESTING_HR_FALLBACK_RATIO
    hr_max = profile.get(f"max_hr_{sport}") if lthr is not None else None
    weighting = instrument.hr_load_inputs
    model = hr_load_model(lthr=scale, resting_hr=float(resting), hr_max=hr_max, sex=weighting.get("sex"))
    hr_load = summary_hr_load_score(
        hr_fraction * scale, scale, float(resting), hours * 3600.0, model=model, hr_max=hr_max
    )
    if hr_load is None:
        return None
    reasons.append(f"hr_load_{model.value}")
    return (hr_load, ",".join(reasons))


def estimate_bout_tss(
    bout: PlannedBout, profile: dict, zone_sets: dict, sport: str | None = None
) -> tuple[float, str | None]:
    """Return (tss, fallback_reason) for a single bout; ``fallback_reason`` may name
    several, comma-joined.

    IF², except an HR-anchored run or bike bout, forecast on the instrument the executed
    side scores it with (:func:`_hr_anchored_tss`). No swim's load: that is the session's
    flat rate (:func:`_swim_session_estimate`), and a swim bout here is one term of the
    pace-weighted reading (:func:`_bout_tss_for`).

    A bout with no duration of its own loads nothing here; within a session, the
    authored total can time it (:func:`estimate_session_tss`).
    """
    if_ratio, reason = bout_if(bout, profile, zone_sets, sport)
    hours = bout_duration_hours(bout, if_ratio, profile, sport)
    if hours is None:
        return (0.0, NO_DURATION)
    return _bout_tss_for(bout, if_ratio, reason, hours, profile, zone_sets, sport)


def _bout_tss_for(
    bout: PlannedBout,
    if_ratio: float,
    reason: str | None,
    hours: float,
    profile: dict,
    zone_sets: dict,
    sport: str | None,
) -> tuple[float, str | None]:
    """(tss, fallback_reason) of a bout lasting ``hours`` at ``if_ratio``: the HR rung for an
    HR-anchored run or bike bout, else hours x IF^2 x 100. On a swim it is hours x IF^3 x 100
    and no load: one term of :func:`swim_pace_weighted_reading`."""
    hr_anchored = _hr_anchored_tss(bout, if_ratio, reason, hours, profile, zone_sets, sport)
    if hr_anchored is not None:
        return hr_anchored
    exponent = SWIM_LOAD_EXPONENT if sport == "swim" else 2
    return (tss(hours, if_ratio, exponent), reason)


#: Reasons whose IF is a reading of the bout's RPE (an offset with no CSS falls back to it).
_RPE_READINGS = frozenset({_RPE_FALLBACK, _OFFSET_ANCHOR_UNUSABLE})


def _authored_remainder(session: PlannedSession, timed_hours: float) -> float | None:
    """The hours the session's authored total holds beyond its timed bouts: the untimed
    bouts' time. None when there is no authored total, or nothing of it is left.

    The authored total (``general_info.estimated_duration_minutes``) is the coach's for
    exactly these sessions: the duration ladder (:func:`minutes_to_store`) derives the
    minutes only when every bout resolves, and leaves an authored value standing when one
    does not.
    """
    general_info = getattr(session.prescription, "general_info", None)
    authored = getattr(general_info, "estimated_duration_minutes", None)
    if authored is None:
        return None
    remaining = float(authored) / 60.0 - timed_hours
    return remaining if remaining > 0 else None


def _span_reading(
    bout: PlannedBout, if_ratio: float, reason: str | None, minutes: float, zone_sets: dict, sport: str | None
) -> float:
    """An untimed bout's IF as part of the one continuous span the authored remainder is.

    An RPE-rated bout reads the rule for a work effort of the span's ``minutes``
    (:func:`traen.rpe.rated_bout_fraction`: Friel's session table once the span passes
    ``SESSION_RATING_MINUTES``), whatever its intent, as a long timed set does. Read
    alone, its unknown length meant the short-bout table, and an easy swim written in
    metres (a swim's load was then read off it) forecast 82 TSS against executed
    hours of 20 to 36 (2026-10-04, the owner's choice of this reading). A bout whose IF its
    target fixes (a percent, a zone) keeps it.
    """
    if reason is None or not _RPE_READINGS & set(reason.split(",")):
        return if_ratio
    rpe = authored_rpe(bout.rpe_min, bout.rpe_max)
    key = DEFAULT_REFERENCE_FOR_SPORT.get(sport or "", COGGAN_POWER)
    exponent = SWIM_LOAD_EXPONENT if sport == "swim" else 2
    fraction = rated_bout_fraction(rpe, minutes=minutes, work=True, key=key, zone_sets=zone_sets, exponent=exponent)
    return fraction if fraction is not None else if_ratio


def _shares(untimed: list[tuple[PlannedBout, float, str | None]], hours: float) -> list[float]:
    """``hours`` shared among the untimed bouts in proportion to distance / IF, which is each
    bout's time at one common speed reference (unknown, but the same for every bout, so a
    faster bout takes less time per metre); evenly when one has no distance to weigh."""
    weights = [b.distance_meters / if_ratio for b, if_ratio, _ in untimed if b.distance_meters and if_ratio > 0]
    if len(weights) < len(untimed):
        return [hours / len(untimed)] * len(untimed)
    total = sum(weights)
    return [hours * w / total for w in weights]


def _coarse_session_tss(session: PlannedSession) -> float:
    """Duration-based load for sessions with no resolvable structure. Strength
    routes through resolve_strength_tss (honours an authored estimated_tss), and
    "other" scores the rate a recording of it scores (E-S94); a structureless run
    or bike scores ``STRUCTURELESS_ENDURANCE_TSS_PER_HOUR``."""
    dump = session.prescription.model_dump()
    gi = dump.get("general_info") or {}
    if session.sport == "strength":
        return resolve_strength_tss(gi)
    minutes = gi.get("estimated_duration_minutes") or dump.get("duration_minutes") or 0.0
    per_hour = (DURATION_FALLBACK_TSS_PER_HOUR[SportType.OTHER] if session.sport == "other"
                else STRUCTURELESS_ENDURANCE_TSS_PER_HOUR)
    return float(minutes) / 60.0 * per_hour


def _swim_session_estimate(session: PlannedSession, profile: dict, zone_sets: dict) -> SessionEstimate:
    """A planned swim: the flat rate on its planned minutes (WORKLOG D146, E-S107), always low
    confidence and named ``swim_flat_rate``.

    The stored ``estimated_duration_minutes`` are the planned minutes whenever there are some,
    and no anchor then enters the load, so a later CSS never re-times them. The write stores
    the partial sum of a swim it could not time (:func:`minutes_to_store`), so the estimate
    says ``no_duration`` when the stored minutes are no more than such a sum: the bouts timed
    by the clock alone (a distance was left out), or, with a bout ``profile``'s CSS cannot
    time either (an open step), the bouts timed on ``profile``. ``profile`` enters that check
    alone. A session with none stored (a draft before derivation) takes the sum of
    its resolvable bouts, with ``no_duration`` when some could not be timed. No minutes at all:
    0 and ``no_duration``.
    """
    general_info = getattr(session.prescription, "general_info", None)
    stored = getattr(general_info, "estimated_duration_minutes", None)
    if stored is not None:
        minutes = float(stored)
        timings = [session_duration_minutes(session, anchors, zone_sets) for anchors in ({}, profile)]
        # rounded as `minutes_to_store` rounds what it stores
        whole = all(timed.resolved or minutes > round(timed.minutes, 1) for timed in timings)
    else:
        summed = session_duration_minutes(session, profile, zone_sets)
        minutes, whole = summed.minutes, summed.resolved
    reasons = [SWIM_FLAT_RATE] if whole and minutes > 0 else [NO_DURATION, SWIM_FLAT_RATE]
    load = swim_load(minutes * 60.0)
    return SessionEstimate(
        sport=session.sport, title=session.title,
        tss=load,
        confidence="low",
        reason=",".join(reasons),
        load_by_basis={"flat": load} if load else {},
    )


def load_basis(bout: PlannedBout, reason: str | None) -> str:
    """What a planned run or ride bout's load stands on, named as the executed load's bases are
    (``traen.analytics.load_basis``): ``rpe`` for a bout read off its RPE, ``open`` for one read at
    the open default (no target, or none usable and no RPE), else its target's anchor (``power``,
    ``hr``, ``pace``). A swim's and a coarse session's is ``flat`` (:func:`estimate_session_tss`),
    the one name apart: the executed side calls its flat rate ``duration``.
    It names the input only; the load is :func:`_bout_tss_for`'s."""
    reasons = set((reason or "").split(","))
    if reasons & _RPE_READINGS:
        return "rpe" if authored_rpe(bout.rpe_min, bout.rpe_max) is not None else "open"
    if "open_fallback" in reasons:
        return "open"
    try:
        metric = anchor_zone_key(bout.intensity_of or "")[1]
    except KeyError:
        return "open"
    return "hr" if metric == "heart_rate" else metric


def _summed_bouts(
    session: PlannedSession, structure: list, profile: dict, zone_sets: dict, by_basis: dict[str, float] | None = None,
) -> tuple[float, set[str]]:
    """The sum over a session's flattened bouts (:func:`_bout_tss_for`) and the reasons it
    carries: a run or ride's load, a swim's pace-weighted reading. ``by_basis``, when given,
    receives each bout's load under its :func:`load_basis`.

    The bouts with no duration of their own share what the authored total holds beyond the
    timed ones (:func:`_authored_remainder`, ``authored_duration``), as one continuous span
    (:func:`_span_reading`, :func:`_shares`); with nothing to share they add nothing, and the
    reasons say ``no_duration``.
    """
    bouts = flatten_plan(SportType(session.sport), structure)
    total = timed_hours = 0.0
    reasons: set[str] = set()
    untimed: list[tuple[PlannedBout, float, str | None]] = []

    def add(bout: PlannedBout, if_ratio: float, reason: str | None, hours: float) -> None:
        nonlocal total
        load, why = _bout_tss_for(bout, if_ratio, reason, hours, profile, zone_sets, session.sport)
        total += load
        if by_basis is not None:
            basis = load_basis(bout, reason)
            by_basis[basis] = by_basis.get(basis, 0.0) + load
        if why is not None:
            reasons.update(why.split(","))

    for b in bouts:
        if_ratio, reason = bout_if(b, profile, zone_sets, session.sport)
        hours = bout_duration_hours(b, if_ratio, profile, session.sport)
        if hours is None:
            untimed.append((b, if_ratio, reason))
            continue
        timed_hours += hours
        add(b, if_ratio, reason, hours)
        rest = send_off_rest_hours(b, hours)
        if rest > 0:
            rest_bout = implicit_rest(b, rest)
            rest_if, rest_reason = bout_if(rest_bout, profile, zone_sets, session.sport)
            timed_hours += rest
            add(rest_bout, rest_if, rest_reason, rest)
    if untimed:
        remaining = _authored_remainder(session, timed_hours)
        if remaining is None:
            reasons.add(NO_DURATION)
        else:
            reasons.add(AUTHORED_DURATION)
            span = [(b, _span_reading(b, if_ratio, reason, remaining * 60.0, zone_sets, session.sport), reason)
                    for b, if_ratio, reason in untimed]
            for (b, if_ratio, reason), hours in zip(span, _shares(span, remaining), strict=True):
                add(b, if_ratio, reason, hours)
    return total, reasons


def swim_pace_weighted_reading(session: PlannedSession, profile: dict, zone_sets: dict) -> float:
    """How hard a planned swim's paces weigh, hours x CSS fraction^3 x 100 over its bouts
    (E-S01): what the planned class's volume gate reads on a swim, so that the class does not
    move with the flat load. Never a load and never shown as one (``traen/swim_load.py`` is
    the load).

    An untimed bout takes its share of the stored minutes, as a run's does
    (:func:`_summed_bouts`): a warm-up in metres with no CSS is still part of the swim.
    """
    structure = session.prescription.model_dump().get("session_structure") or []
    total, _ = _summed_bouts(session, structure, profile, zone_sets)
    return round(total, 1)


def estimate_session_tss(session: PlannedSession, profile: dict, zone_sets: dict) -> SessionEstimate:
    """Estimate one planned session's TSS. See module docstring for the model.

    A swim is the flat rate on its minutes (:func:`_swim_session_estimate`). Any other is
    the sum of its bouts' loads (:func:`_summed_bouts`, over :func:`_bout_tss_for`, the body
    :func:`estimate_bout_tss` also wraps).
    """
    if session.sport == "swim":
        return _swim_session_estimate(session, profile, zone_sets)
    dump = session.prescription.model_dump()
    structure = dump.get("session_structure")

    if session.sport in ("strength", "other") or not structure:
        coarse = round(_coarse_session_tss(session), 1)
        return SessionEstimate(
            sport=session.sport, title=session.title,
            tss=coarse,
            confidence="low",
            reason=f"coarse_{session.sport}",
            load_by_basis={"flat": coarse},
        )

    by_basis: dict[str, float] = {}
    total, reasons = _summed_bouts(session, structure, profile, zone_sets, by_basis)
    confidence = "low" if reasons else "ok"
    return SessionEstimate(
        sport=session.sport, title=session.title,
        tss=round(total, 1),
        confidence=confidence,
        reason=",".join(sorted(reasons)) or None,
        load_by_basis={basis: round(load, 1) for basis, load in by_basis.items() if load > 0},
    )


def session_duration_minutes(session: PlannedSession, profile: dict, zone_sets: dict) -> DurationResult:
    """Derive a structured session's total minutes from its flattened bouts.

    Reuses the same bout intensity + duration resolution as the TSS estimator so
    duration and load stay derived from identical semantics. Sums every flattened
    bout's duration EXACTLY ONCE — recovery bouts are their own bouts; the
    ``recovery_seconds_after`` field is a duplicate view kept for adherence and is
    never added here. A bout that resolves to no duration (open with no time, or
    distance with no threshold_speed) is recorded in ``unresolved_steps`` and
    flips ``resolved`` to False; the partial sum of the resolvable bouts is still
    returned in ``minutes``.
    """
    dump = session.prescription.model_dump()
    structure = dump.get("session_structure")
    if not structure:
        return DurationResult(minutes=0.0, resolved=False, unresolved_steps=[])

    bouts = flatten_plan(SportType(session.sport), structure)
    total_hours = 0.0
    unresolved: list[str] = []
    for b in bouts:
        if_ratio, _ = bout_if(b, profile, zone_sets, session.sport)
        hours = bout_duration_hours(b, if_ratio, profile, session.sport)
        if hours is None:
            unresolved.append(b.name or "(unnamed step)")
            continue
        total_hours += hours + send_off_rest_hours(b, hours)

    return DurationResult(
        minutes=round(total_hours * 60.0, 2),
        resolved=not unresolved,
        unresolved_steps=unresolved,
    )


#: The sports whose planned minutes are derived from their structure. Strength and
#: other carry no time axis (a strength ``blocks`` tree is costed by its own guard).
DERIVED_DURATION_SPORTS = ("run", "bike", "swim")


def minutes_to_store(session: PlannedSession, profile: dict, zone_sets: dict) -> float | None:
    """The ``estimated_duration_minutes`` a plan write stores for ``session``, or None
    when the authored value stands (or the sport is not derived).

    The one ladder every write path applies (``traen.coach.write``):

      resolved                       -> the derived minutes, whatever was authored
      not resolved, a value authored -> None: the authored estimate stands, unless it is
                                        below the partial sum (a session lasts at least
                                        its timed bouts; a stored partial sum read back
                                        and resent is not a total)
      not resolved, none authored    -> the partial sum of the resolvable bouts

    ``profile`` and ``zone_sets`` are the athlete's current anchors and zone sets
    (``zones_view.resolver_inputs``).
    """
    if session.sport not in DERIVED_DURATION_SPORTS:
        return None
    general_info = getattr(session.prescription, "general_info", None)
    if general_info is None:
        return None
    result = session_duration_minutes(session, profile, zone_sets)
    authored = general_info.estimated_duration_minutes
    if not result.resolved and authored is not None and authored >= round(result.minutes, 1):
        return None
    return round(result.minutes, 1)


def untimed_steps(session: PlannedSession, profile: dict, zone_sets: dict) -> list[str]:
    """The steps that count 0 min in ``session``'s stored minutes, each named once: those its
    structure cannot time (a distance with no usable speed anchor and no send-off, an open
    step), when the stored minutes are no more than the timed partial sum, so no authored
    total stands for them (:func:`minutes_to_store`). Empty when the structure is timed whole
    or an authored total covers it. What ``put_sessions`` reports per session (D178)."""
    if session.sport not in DERIVED_DURATION_SPORTS:
        return []
    general_info = getattr(session.prescription, "general_info", None)
    if general_info is None:
        return []
    result = session_duration_minutes(session, profile, zone_sets)
    stored = general_info.estimated_duration_minutes
    if result.resolved or (stored is not None and stored > round(result.minutes, 1)):
        return []
    return list(dict.fromkeys(result.unresolved_steps))
