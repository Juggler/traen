"""The audit's prescription section and ``WORKOUT_TYPE_MISMATCH`` (session stimulus W1a,
decision D2).

One compact row per run, bike and swim session: what it prescribes (minutes per domain
and label band, the work), the class its structure computes to, the label check and the
effective intensity — from :func:`traen.analytics.prescription.analyse_session`. A
checkable ``workout_type`` that a cleanly resolved structure contradicts raises
``WORKOUT_TYPE_MISMATCH``: a warning to the plan's author, who revises the label or the
structure, or leaves the flag standing. Above the fallback budget there is no flag; the
row says the session was not checked and why. The audit never blocks.

``HR_TARGET_UNSUITABLE`` (W2a, info): a run or bike work bout that targets heart rate on a
rep of about 3 min or less, or above threshold, where the authoring contract's
one-measure rule asks for power, pace or RPE (V-A2).
"""

from __future__ import annotations

from collections.abc import Sequence

from traen.analytics.audit.common import SessionInputs, inputs_for
from traen.analytics.audit.models import AuditFlag, KeySessionRef, PrescriptionRow, PrescriptionSection
from traen.analytics.forecast.estimator import bout_duration_hours
from traen.analytics.forecast.models import SessionEstimate
from traen.analytics.prescription import PrescriptionAnalysis, WorkSet, analyse_session
from traen.clock_text import clock_text
from traen.enums import SportType
from traen.intensity_domains import band_at, base_zone_name, domain_bands
from traen.intensity_resolver import anchor_zone_key
from traen.plan.dates import session_date
from traen.plan.schema import PlannedSession, WeekFile
from traen.schemas.interval_adherence import PlannedBout
from traen.schemas.plan_vocabulary import key_session_reasons
from traen.transformers.plan_flattener import flatten_plan

_MAX_WORK_CHARS = 70


def _duration(seconds: float) -> str:
    if seconds >= 60 and abs(seconds / 60 - round(seconds / 60)) < 0.05:
        return f"{round(seconds / 60)}min"
    if seconds >= 60:
        return f"{seconds / 60:.1f}min"
    return f"{round(seconds)}s"


def _set_text(ws: WorkSet, *, with_count: bool = True) -> str:
    size = _duration(ws.seconds) if ws.seconds else f"{ws.distance_meters:g}m" if ws.distance_meters else "open"
    if ws.source == "target":
        at = f"@{ws.fraction:.2f}"
    elif ws.source == "rpe":
        at = f"@RPE{ws.rpe}"
    else:
        at = "@open"
    rest = f" r{_duration(ws.recovery_seconds)}" if ws.recovery_seconds else ""
    count = f"{ws.count}x" if with_count and ws.count > 1 else ""
    return f"{count}{size}{at}{_expected_text(ws)}{rest}"


def _pace(speed: float, per: float) -> str:
    return clock_text(per / speed)


def _span(low: str | None, high: str | None) -> str:
    if low is not None and high is not None:
        return low if low == high else f"{low}-{high}"
    return f">{low}" if low is not None else f"<{high}"


def _expected_text(ws: WorkSet) -> str:
    """The compact expected readout beside a set (session stimulus W2b): the expected HR
    ("~HR128-142") and, for an HR- or RPE-authored set, the expected power or pace
    ("~190-250W", "~5:10-5:40/km"). Expected RPE stays in the analysis: the row is kept
    near 250 characters."""
    e = ws.expected
    if e is None:
        return ""
    out = ""
    if e.hr is not None:
        low, high = e.hr.low_bpm, e.hr.drift_high_bpm
        out += f" ~HR{_span(str(low) if low is not None else None, str(high) if high is not None else None)}"
    o = e.output
    if o is not None:
        if o.metric == "power":
            low = f"{o.low:.0f}" if o.low is not None else None
            high = f"{o.high:.0f}" if o.high is not None else None
            out += f" ~{_span(low, high)}W"
        else:
            per, unit = (100.0, "/100m") if o.of == "css" else (1000.0, "/km")
            # Faster speed is the quicker pace: the range reads quick to slow.
            quick = _pace(o.high, per) if o.high else None
            slow = _pace(o.low, per) if o.low else None
            out += f" ~{_span(quick, slow)}{unit}"
    return out


def work_text(sets: Sequence[WorkSet]) -> str | None:
    """The work as one short string: runs of identical bouts, and each repeating pattern
    of them folded ("9x(2min@0.97 + 1min@1.10)"), greedily from the start."""
    if not sets:
        return None
    parts: list[str] = []
    i, n = 0, len(sets)
    while i < n:
        best_period, best_count = 1, 1
        for period in range(1, (n - i) // 2 + 1):
            count = 1
            while i + (count + 1) * period <= n and sets[i + count * period : i + (count + 1) * period] == sets[
                i : i + period
            ]:
                count += 1
            if count > 1 and count * period > best_count * best_period:
                best_period, best_count = period, count
        chunk = sets[i : i + best_period]
        if best_count == 1:
            parts.append(_set_text(chunk[0]))
        elif best_period == 1:
            parts.append(f"{best_count * chunk[0].count}x{_set_text(chunk[0], with_count=False)}")
        else:
            parts.append(f"{best_count}x({' + '.join(_set_text(ws) for ws in chunk)})")
        i += best_period * best_count
    text = ", ".join(parts)
    return text if len(text) <= _MAX_WORK_CHARS else text[: _MAX_WORK_CHARS - 1] + "…"


def _minutes_text(a: PrescriptionAnalysis) -> str:
    """Minutes per domain; per label band; the three-zone shares. ASCII separators: they were
    chosen while the tool sent its result ASCII-escaped, where a "·" cost six characters (the
    phase 3 review, P3-02); results are served as UTF-8 since WORKLOG D203
    (``traen.app.mcp.toolspec.served_json``)."""
    domains = " ".join(f"{d} {a.domain_minutes[d]:.0f}" for d in ("low", "mid", "high") if d in a.domain_minutes)
    labels = " ".join(f"{name} {m:.0f}" for name, m in a.label_minutes.items())
    shares = "/".join(f"{a.shares.get(d, 0.0):.0%}".rstrip("%") for d in ("low", "mid", "high"))
    return f"{domains}; {labels}; {shares}%" if a.minutes else "none timed"


_NOT_CHECKED = "not checked: "


def _note(a: PrescriptionAnalysis) -> str | None:
    """Why not checked (the row's ``check`` already says it was not), the seam, or what
    made it hard; a mismatch's arithmetic is in its flag, not repeated here."""
    if a.reason and a.check != "mismatch":
        return a.reason.removeprefix(_NOT_CHECKED) if a.check == "not_checked" else a.reason
    if a.effective_by == "structure" and a.structure_hard_reason:
        return f"hard by structure: {a.structure_hard_reason}"
    return None


_BY_STRUCTURE = "hard by structure"
#: A session whose bouts name more than one anchor rendered on the one carrying most work
#: minutes, the others placed by their zone's label: the row says so.
_MIXED_ANCHORS = "mixed anchors"


def _key_why(session: PlannedSession, structure_reason: str | None = None) -> str | None:
    """Why ``session`` is key, joined; ``structure_reason`` (what made the structure hard)
    is appended to the structure's reason when given."""
    info = getattr(session.prescription, "general_info", None)
    reasons = key_session_reasons(session.sport, info.model_dump() if info is not None else None)
    if structure_reason:
        reasons = [f"{r}: {structure_reason}" if r == _BY_STRUCTURE else r for r in reasons]
    return "; ".join(reasons) or None


def row_for(
    session: PlannedSession, analysis: PrescriptionAnalysis, derived: PlannedSession | None = None
) -> PrescriptionRow:
    """The compact row; ``derived`` is the session with its derived effective intensity,
    which ``key`` reads (the session as given when absent). When the structure made the
    session hard, and so key, ``key`` says why and ``note`` does not repeat it."""
    key = _key_why(derived or session, analysis.structure_hard_reason)
    note = _note(analysis)
    if key and note and note.startswith(f"{_BY_STRUCTURE}:") and _BY_STRUCTURE in key:
        note = None
    if analysis.mixed_anchors:
        note = f"{_MIXED_ANCHORS}; {note}" if note else _MIXED_ANCHORS
    return PrescriptionRow(
        session_id=session.id,
        day=str(session.day),
        workout_type=analysis.workout_type,
        computed=analysis.computed_class,
        resolution=analysis.resolution,
        check=analysis.check,
        effective=f"{analysis.effective_intensity} by {analysis.effective_by}",
        minutes=_minutes_text(analysis),
        work=work_text(analysis.work),
        note=note,
        key=key,
    )


def mismatch_flag(session: PlannedSession, analysis: PrescriptionAnalysis) -> AuditFlag:
    """``WORKOUT_TYPE_MISMATCH`` for one session: both labels and the arithmetic. What the
    author does about it (fix the label or the structure, or accept it by name) is the
    ``plan_audit`` docstring's to say, once."""
    return AuditFlag(
        code="WORKOUT_TYPE_MISMATCH",
        severity="warning",
        message=f"'{session.title}' ({session.day}) is labelled {analysis.workout_type}, but {analysis.reason}.",
        session_ids=[session.id] if session.id else [],
    )


#: The authoring contract's one-measure rule counts a rep of about this long or less as
#: short: within it HR under-reads the work and over-reads the recoveries (V-A2).
SHORT_REP_SECONDS = 180.0
_HR_ANCHORS = frozenset({"lthr_run", "lthr_bike"})


def _hr_unsuitable(bout: PlannedBout, sport: str, profile: dict, zone_sets: dict) -> str | None:
    """Why an HR-targeted work bout breaks the one-measure rule ("short rep", "above
    threshold"), or None. A distance rep is timed at threshold speed, so it is short
    only if it would be short even there; without that anchor only its intensity is read."""
    if bout.intent != "work" or bout.intensity_of not in _HR_ANCHORS:
        return None
    try:
        bands = domain_bands(anchor_zone_key(bout.intensity_of), zone_sets)
    except KeyError:
        return None
    # Above threshold: a zone in the high domain (Friel's Z5a and up), or a percent above
    # 100 of LTHR — at 100 % the work is at threshold, which the rule allows.
    above = False
    if bout.intensity_zone is not None:
        wanted = base_zone_name(bout.intensity_zone)
        band = next((b for b in bands if b.name == wanted), None)
        above = band is not None and band.domain == "high"
    elif bout.intensity_percent is not None:
        fraction = float(bout.intensity_percent) / 100.0
        above = fraction > 1.0 and band_at(bands, fraction).domain == "high"
    if above:
        return "above threshold"
    hours = bout_duration_hours(bout, 1.0, profile, sport)
    if hours is not None and hours * 3600.0 <= SHORT_REP_SECONDS:
        return "short rep"
    return None


def hr_target_flag(session: PlannedSession, profile: dict, zone_sets: dict) -> AuditFlag | None:
    """``HR_TARGET_UNSUITABLE`` (info) for a session whose work bouts target heart rate
    where the authoring contract's one-measure rule keeps it off: reps of about 3 min or
    less, and any work above threshold. None when there is none."""
    structure = getattr(session.prescription, "session_structure", None)
    if session.sport not in ("run", "bike") or not structure:
        return None
    found: dict[str, str] = {}
    for bout in flatten_plan(SportType(session.sport), [s.model_dump() for s in structure]):
        why = _hr_unsuitable(bout, session.sport, profile, zone_sets)
        if why is not None:
            found.setdefault(bout.name or "(unnamed step)", why)
    if not found:
        return None
    steps = ", ".join(f"'{name}' ({why})" for name, why in found.items())
    return AuditFlag(
        code="HR_TARGET_UNSUITABLE",
        severity="info",
        message=f"'{session.title}' ({session.day}) targets heart rate on {steps}.",
        session_ids=[session.id] if session.id else [],
    )


def other_key_sessions(week: WeekFile, analysed: set[int]) -> list[KeySessionRef] | None:
    """The key sessions of ``week`` that have no prescription row (``analysed`` holds the
    ``id`` of each session that has one), and why; None when there are none."""
    refs = [
        KeySessionRef(session_id=session.id, day=str(session.day), why=why)
        for session in week.sessions
        if id(session) not in analysed and (why := _key_why(session)) is not None
    ]
    return refs or None


def analyses_for(
    week: WeekFile,
    profile: dict,
    zone_sets: dict,
    estimates: Sequence[tuple[PlannedSession, SessionEstimate]] = (),
    *,
    inputs_of: SessionInputs | None = None,
) -> dict[int, PrescriptionAnalysis | None]:
    """Each session's analysis, keyed by ``id(session)``, on ``inputs_of(session)`` when
    given. ``estimates`` are the forecast loads the assembler already computed (the volume
    gate reads them); a session without one is estimated here."""
    tss = {id(s): e.tss for s, e in estimates}
    on = inputs_for(inputs_of, profile, zone_sets)
    return {id(s): analyse_session(s, *on(s), tss=tss.get(id(s))) for s in week.sessions}


def build_prescription_section(
    *,
    week: WeekFile,
    profile: dict,
    zone_sets: dict,
    estimates: Sequence[tuple[PlannedSession, SessionEstimate]] = (),
    analyses: dict[int, PrescriptionAnalysis | None] | None = None,
    derived: WeekFile | None = None,
    inputs_of: SessionInputs | None = None,
) -> tuple[PrescriptionSection, list[AuditFlag]]:
    """The section and its flags for one week. ``analyses`` (from :func:`analyses_for`)
    reuses the assembler's; ``derived`` is the week with its derived effective intensity
    (``prescription.derive.derive_week``), from which the key sessions are read (the week as
    given when absent). ``inputs_of`` reads each session on its own inputs (:func:`analyses_for`)."""
    on = inputs_for(inputs_of, profile, zone_sets)
    if analyses is None:
        analyses = analyses_for(week, profile, zone_sets, estimates, inputs_of=on)
    derived = derived or week
    rows: list[PrescriptionRow] = []
    flags: list[AuditFlag] = []
    analysed: set[int] = set()
    for session, derived_session in zip(week.sessions, derived.sessions, strict=True):
        analysis = analyses.get(id(session))
        if analysis is None:
            continue
        analysed.add(id(derived_session))
        rows.append(row_for(session, analysis, derived_session))
        dated = {"dates": [session_date(week.iso_week, session.day)]}
        if analysis.check == "mismatch":
            flags.append(mismatch_flag(session, analysis).model_copy(update=dated))
        if (hr_flag := hr_target_flag(session, *on(session))) is not None:
            flags.append(hr_flag.model_copy(update=dated))
    return PrescriptionSection(sessions=rows, other_key_sessions=other_key_sessions(derived, analysed)), flags
