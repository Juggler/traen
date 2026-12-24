"""The per-basis breakdown of a window's load — what produced the numbers the
load curve sums (agent-data-pipeline audit §2.4).

One helper for `training_load` and `week_review`: the TSS-weighted share and
the session count per ``ActivityResult.load_basis``, a NULL basis filed as
``not_derived``, and one plain sentence whenever part of the load is not a
measured intensity — a flat duration rate (every swim, and a session with
nothing measured), a plan's estimate, or rows
nobody has derived yet. Pure over ORM rows: no DB, no curve, no projection.

The two anchor lines beside it (audit §2.5) are the same shape and read as one
paragraph with it: a sport with NO load anchor (``anchorless_note``) and a sport
whose only anchor is the pipeline's estimated LTHR (``provisional_anchor_note``).
Both take the sports from ``zones_view.load_anchor_state``, never from candidates.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel, ConfigDict

from traen.db.models import ActivityResult
from traen.enums import LOAD_BASIS_NOT_DERIVED, LoadBasis, SportType, load_basis_key

#: What each reporting key means, for the tools' self-describing definitions.
LOAD_BASIS_DEFINITION = (
    "share of the window's summed load_score, and session count, per load basis: "
    "power = NP (or avg power)/FTP, power_curve = NP/an FTP estimated in hindsight from the all-out efforts "
    "nearest that day (0.95 x the power curve's 20 minutes), "
    "hr = HR TRIMP, 1 h at the sport's LTHR = 100 (Banister's on an "
    "observed HRmax, else the LTHR variant; activity_detail's hr_load_model names which), "
    "pace = run speed/threshold speed (Garmin's grade-adjusted speed when present), "
    "css = a swim on the retired pace rule (retransform pending), "
    "rpe / planned / explicit = the self-report ladder (an RPE estimate on Friel's table, "
    "the linked planned session's estimate, a stated load; a swim's only until it is retransformed), "
    "duration = a flat per-hour rate: every swim by rule, on its full time with rests and pauses "
    "(an older row on its older rate until retransformed), and a session with nothing measured "
    "(not a measured intensity), not_derived = transformed before the basis "
    "existed (retransform pending). Weigh the load accordingly."
)


class LoadBasisShare(BaseModel):
    """One basis's slice of a window's load."""

    model_config = ConfigDict(extra="forbid")

    basis: str  # a LoadBasis value, or LOAD_BASIS_NOT_DERIVED
    sessions: int
    load_score: float  # summed load_score on this basis
    load_share: float | None  # of the window's summed load; None when that sum is 0


def load_basis_mix(activities: Iterable[ActivityResult]) -> list[LoadBasisShare]:
    """Per-basis slices, largest load first. Sessions with no ``load_score`` at
    all contribute nothing and are left out — they have no load to attribute,
    which is a different statement from a load whose basis is unknown. Each
    share is rounded to three decimals on its own, so the shares can total
    0.999 or 1.001; ``load_score`` carries the exact split."""
    loads: dict[str, float] = {}
    counts: dict[str, int] = {}
    for activity in activities:
        if activity.load_score is None:
            continue
        key = load_basis_key(activity.load_basis)
        loads[key] = loads.get(key, 0.0) + float(activity.load_score)
        counts[key] = counts.get(key, 0) + 1
    total = sum(loads.values())
    shares = [
        LoadBasisShare(
            basis=key,
            sessions=counts[key],
            load_score=round(load, 1),
            load_share=round(load / total, 3) if total > 0 else None,
        )
        for key, load in loads.items()
    ]
    return sorted(shares, key=lambda s: (-s.load_score, s.basis))


def _pct(share: LoadBasisShare) -> str:
    return f"{share.load_share * 100:.0f} %" if share.load_share is not None else "an unknown share"


def load_basis_note(mix: list[LoadBasisShare]) -> str | None:
    """The plain sentence, or None when every session's load is a measured
    intensity or a self-report the athlete made on purpose."""
    parts: list[str] = []
    for share in mix:
        n = f"{share.sessions} session{'s' if share.sessions != 1 else ''}"
        if share.basis == LoadBasis.DURATION.value:
            parts.append(
                f"{_pct(share)} of the load ({n}) is on the duration basis — a flat per-hour rate "
                "(every swim, and a session with nothing measured), not a measured intensity"
            )
        elif share.basis == LoadBasis.PLANNED.value:
            parts.append(
                f"{_pct(share)} of the load ({n}) is the linked planned session's estimate, not an observation"
            )
        elif share.basis == LOAD_BASIS_NOT_DERIVED:
            parts.append(
                f"{_pct(share)} of the load ({n}) has no load basis — not derived "
                "(transformed before load_basis existed); retransform pending"
            )
    return "; ".join(parts) or None


#: A run's internal (HR) load over its external (pace) load. Inside this band the two
#: instruments agree; outside it the gap is reported (session stimulus W3b, D3). A
#: policy choice, not a research figure: the band is symmetric in ratio (0.8 = 1/1.25),
#: and wider than a pace instrument's own error (a 5 % pace error is about 10 % of
#: rTSS, V-B5) so a GNSS wobble does not read as a physiological signal.
RUN_LOAD_GAP_BAND: tuple[float, float] = (0.8, 1.25)

RunLoadGapReading = Literal["within", "internal_above_external", "internal_below_external", "trail_expected"]

_GAP_STATEMENTS: dict[str, str] = {
    "within": "the HR load and the pace load agree",
    "internal_above_external": (
        "the HR load (internal) is well above the pace load (external): the run cost more than its "
        "pace says, e.g. hills or wind (the pace load reads raw speed unless load_basis_note says it "
        "was grade-adjusted), an HR sensor reading high, heat, fatigue, illness or lost fitness. "
        "A signal to corroborate, not a load"
    ),
    "internal_below_external": (
        "the HR load (internal) is well below the pace load (external): the run cost less than its "
        "pace says, e.g. gained fitness, a downhill or a fast course, or an HR sensor reading low. "
        "A signal to corroborate, not a load"
    ),
    "trail_expected": (
        "a trail run: pace degrades on trails, so the gap between the HR and pace loads is "
        "expected and is not a fitness or fatigue signal"
    ),
}


class RunLoadGap(BaseModel):
    """A run's two load figures side by side: the pace load that scored it (external,
    what CTL sums) and the HR load kept beside it (internal). Never averaged: their
    mismatch is itself the fitness or fatigue signal (Impellizzeri et al. 2019), once the
    pace instrument's own blind spots are ruled out.

    The figures are named by INSTRUMENT, not internal/external: ``activity_detail``
    already serves an ``internal_load``, Foster's session-RPE load, which is not on
    ``load_score``'s scale, while ``hr_load`` here is by design."""

    model_config = ConfigDict(extra="forbid")

    pace_load: float  # load_score, on the pace basis (external)
    hr_load: float  # hr_load_score (internal)
    ratio: float  # hr_load / pace_load
    reading: RunLoadGapReading
    statement: str


def run_load_gap(
    *,
    sport_type: SportType,
    load_basis: LoadBasis | None,
    load_score: float | None,
    hr_load_score: float | None,
    trail: bool,
) -> RunLoadGap | None:
    """The internal–external reading of one run, or None when there are not two
    instruments to read: not a run, pace did not score it (HR scored it, so the two
    figures are one), or either figure is missing or zero.

    ``trail`` is whether Garmin recorded it as a trail run
    (``transformers.garmin.is_trail_run`` on the raw payload): there a gap outside
    ``RUN_LOAD_GAP_BAND`` reads ``trail_expected``, not a signal.
    """
    if sport_type != SportType.RUN or load_basis != LoadBasis.PACE:
        return None
    if not load_score or not hr_load_score or load_score <= 0 or hr_load_score <= 0:
        return None
    ratio = hr_load_score / load_score
    low, high = RUN_LOAD_GAP_BAND
    reading: RunLoadGapReading
    if low <= round(ratio, 6) <= high:
        reading = "within"
    elif trail:
        reading = "trail_expected"
    elif ratio > high:
        reading = "internal_above_external"
    else:
        reading = "internal_below_external"
    return RunLoadGap(
        pace_load=round(load_score, 1),
        hr_load=round(hr_load_score, 1),
        ratio=round(ratio, 2),
        reading=reading,
        statement=_GAP_STATEMENTS[reading],
    )


#: The reads' sport order, so a multi-sport sentence always lists them the same way.
_ANCHOR_SPORT_ORDER = ("bike", "run", "swim")


def _named(sports_in_window: Iterable[str], subject: Iterable[str]) -> list[str]:
    """The window's sports that are in ``subject``, in the reads' fixed order."""
    hit = set(sports_in_window) & set(subject)
    return [sport for sport in _ANCHOR_SPORT_ORDER if sport in hit]


def _list(named: list[str], *, conjunction: str) -> str:
    """One comma style for both lines: run / bike or run / bike, run or swim."""
    return named[0] if len(named) == 1 else f"{', '.join(named[:-1])} {conjunction} {named[-1]}"


def anchorless_note(
    sports_in_window: Iterable[str],
    anchorless: Iterable[str],
    *,
    no_lthr: Iterable[str] = (),
    when: str = "today",
) -> str | None:
    """The line an anchorless athlete's reads owe them (audit §2.5): for the
    sports present in the window that have no usable anchor —
    ``zones_view.load_anchor_state().anchorless`` says which — "no usable run
    anchors today — load is duration-based; see thresholds()". A swim without a
    CSS loses no load (``traen/swim_load.py``), so its line is its own and says
    what it does lose: the class and a pace target's pace. A run or ride anchored
    by its output alone (``no_lthr``) loses the class of its summary-only sessions,
    which are read on average heart rate against the LTHR. None when every sport
    in the window has an anchor, or when the window has none of the three anchor
    sports.

    ``when`` dates the claim, and is not decoration. The anchor state is ONE
    snapshot, taken at the read's ``as_of``, while a transform selects each
    activity's anchors as of that activity's own day — so a window can hold
    older rows that were costed against an anchor this line calls absent. The
    line therefore speaks for a day ("today", or "as of <date>" for a past
    week), never for the window's history."""
    named = _named(sports_in_window, anchorless)
    parts: list[str] = []
    if land := [sport for sport in named if sport != "swim"]:
        parts.append(
            f"no usable {_list(land, conjunction='or')} anchors {when} — load is duration-based; see thresholds()"
        )
    if "swim" in named:
        parts.append(
            f"no usable swim anchors {when} — a swim has no class and a pace target has no pace "
            "(a swim's load needs no CSS); see thresholds()"
        )
    if lthrless := _named(sports_in_window, set(no_lthr) - set(named)):
        sports = _list(lthrless, conjunction="or")
        parts.append(
            f"no {sports} LTHR {when} — a {sports} with only a summary (data_tier partial) is unclassified; "
            "see thresholds()"
        )
    return "; ".join(parts) or None


def provisional_anchor_note(sports_in_window: Iterable[str], provisional: Iterable[str]) -> str | None:
    """The line the OTHER half of audit §2.5 owes them: the sport is no longer
    anchorless, but its only anchor is the LTHR the pipeline estimated from
    ordinary sessions (``zones_view.load_anchor_state().provisional`` says
    which), so the load and the intents exist and rest on an estimate. Without
    it, an agent that calls ``training_load()`` alone hears nothing at all
    once the estimate fires — the anchorless line goes away and no line replaces
    it. None when no sport in the window is in that state."""
    named = _named(sports_in_window, provisional)
    if not named:
        return None
    # "load and classification" is the (always plural) subject, whatever the
    # number of sports in front of it.
    return (
        f"{_list(named, conjunction='and')} load and classification rest on a PROVISIONAL LTHR "
        "(estimated from ordinary sessions, low confidence — not a training target); see thresholds()"
    )


def load_notes_paragraph(*notes: str | None) -> str | None:
    """The basis note and the anchor notes as ONE sentence when several apply —
    the reader sees the symptom (a duration share) and its cause (no anchor, or
    an estimated one) together — or whichever one applies alone; None when none
    do."""
    parts = [note for note in notes if note]
    return "; ".join(parts) or None
