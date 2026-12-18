"""The structure signature — the pure key ``session_history`` matches sessions on (#321).

"This exact workout, the last N times" needs a definition of "this workout"
that is a function of stored rows and nothing else. The signature is that
function: ``sport | basis:label | structure | Nx | work=band | rest=band |
target=mode``, computed from the PLAN when the activity resolved to a planned
session (the ``workout_type``, the flattened work steps' count, the band of
their median duration or distance, the band of the median rest between them,
the first work step's targeting mode) and otherwise from the executed side
(the ``session_intent`` primary label and structure, the stored bouts' count
and bands; a continuous session's work band is its whole duration).

Two sessions are comparable when their signature strings are equal. The
bands are ENGINEERING ladders — edges chosen so the common interval lengths
(1, 2, 3, 4, 5, 8, 10, 12, 15, 20 min; 25, 100, 200, 400 m, 1 km …) each sit
inside one band rather than on an edge — not physiological classes; a session
authored at 5 min and one at 6 min share a band, one at 4 min does not. The
intensity LEVEL is deliberately not in the signature: ``workout_type`` is the
intensity class the plan itself declares, and a 5 × 5 at 100 % and at 95 %
of FTP are the same workout done at two levels, which the comparison reads
show. Nothing here reads a database.
"""

from __future__ import annotations

import statistics
from typing import Any

from traen.analytics.adherence import rep_plan
from traen.refusal import Refused
from traen.schemas.interval_adherence import PlannedBout
from traen.schemas.session_analysis import SIGNATURE_FIELDS, StructureSignature

__all__ = [
    "REST_DURATION_EDGES_S",
    "WORK_DISTANCE_EDGES_M",
    "WORK_DURATION_EDGES_S",
    "band_label",
    "parse_signature",
    "signature_from_bouts",
    "signature_from_plan",
]

#: Band edges (seconds) for a work step's duration, ascending; a value falls in
#: ``[edge_i, edge_i+1)``. An ENGINEERING ladder: the edges bracket the common
#: rep lengths so 30 s, 1, 2, 3, 4, 5–6, 8, 10, 12–15, 20 min and the continuous
#: session lengths (25–40, 40–60, 60–90, 90–120, 120–180 min) each sit inside one
#: band. Not a physiological claim about where an interval changes character.
WORK_DURATION_EDGES_S: tuple[int, ...] = (
    45, 90, 150, 210, 270, 390, 540, 720, 1080, 1500, 2400, 3600, 5400, 7200, 10800,
)

#: Band edges (metres) for a distance-prescribed work step (a 4 × 1 km run, a
#: swim's 100 m repeats): 25, 50–100, 200, 400, 800–1 000, 1 500–2 000, 3–5 km,
#: longer. The same kind of ladder as the durations.
WORK_DISTANCE_EDGES_M: tuple[int, ...] = (50, 150, 300, 600, 1200, 2500, 6000)

#: Band edges (seconds) for the rest between work steps: a swim's 15–30 s wall
#: rest, 1 min, 90 s, 2, 3, 4, 5–6 min, longer. Engineering, as above.
REST_DURATION_EDGES_S: tuple[int, ...] = (20, 45, 90, 150, 210, 300, 420, 600)


def band_label(value: float, edges: tuple[int, ...], unit: str) -> str:
    """The band ``value`` falls in, named by its edges: ``lt45s``, ``270-390s``, ``ge1500s``."""
    if value < edges[0]:
        return f"lt{edges[0]}{unit}"
    for lo, hi in zip(edges, edges[1:], strict=False):
        if lo <= value < hi:
            return f"{lo}-{hi}{unit}"
    return f"ge{edges[-1]}{unit}"


def _median(values: list[float]) -> float:
    return float(statistics.median(values))


def _work_band_from_bouts(work: list[PlannedBout]) -> str:
    durations = [float(b.duration_seconds) for b in work if b.duration_seconds is not None]
    if durations and len(durations) == len(work):
        return band_label(_median(durations), WORK_DURATION_EDGES_S, "s")
    distances = [float(b.distance_meters) for b in work if b.distance_meters is not None]
    if distances and len(distances) == len(work):
        return band_label(_median(distances), WORK_DISTANCE_EDGES_M, "m")
    if durations or distances:
        return "mixed"
    return "open"


def _rest_band(rests: list[float]) -> str:
    return band_label(_median(rests), REST_DURATION_EDGES_S, "s") if rests else "none"


def _targeting(first: PlannedBout | None) -> str:
    if first is None:
        return "none"
    if first.intensity_percent is not None and first.intensity_of:
        return f"percent:{first.intensity_of}"
    if first.intensity_zone is not None:
        return f"zone:{first.intensity_of}" if first.intensity_of else "zone"
    if first.intensity_offset is not None and first.intensity_of:
        # The swim offset ("+5s/100m" off css), the contract's preferred swim target: a
        # targeting mode like percent and zone, never "none" (session stimulus W3d).
        return f"offset:{first.intensity_of}"
    if first.rpe_min is not None or first.rpe_max is not None:
        return "rpe"
    return "none"


def _string(sport: str, basis: str, label: str, structure: str, steps: int, work: str, rest: str, target: str) -> str:
    return f"{sport}|{basis}:{label}|{structure}|{steps}x|work={work}|rest={rest}|target={target}"


def _clean(token: str) -> str:
    """A field value with the separators the string uses removed."""
    return token.replace("|", "/").replace(":", "-").strip() or "unlabelled"


def signature_from_plan(sport: str, workout_type: str | None, all_planned: list[PlannedBout]) -> StructureSignature:
    """The signature of a planned session from its flattened prescription; its work steps are
    the reps the comparator counts (``adherence.rep_plan``: an easy lead-in to strides is no rep,
    E-S132). A percent-targeted lead-in is read against the default zones, never one athlete's, so
    a signature is the same function of a plan for every session it is compared with."""
    work = [b for b in rep_plan(all_planned) if b.intent == "work"]
    steps = len(work)
    structure = "intervals" if steps > 1 else ("continuous" if steps == 1 else "no_work")
    work_band = _work_band_from_bouts(work) if work else "none"
    rests = [float(b.recovery_seconds_after) for b in work if b.recovery_seconds_after is not None]
    rest_band = _rest_band(rests)
    targeting = _targeting(work[0] if work else None)
    label = _clean(workout_type) if workout_type else "untyped"
    return StructureSignature(
        sport=sport, basis="plan", label=label, structure=structure, work_steps=steps,
        work_band=work_band, rest_band=rest_band, targeting=targeting,
        string=_string(sport, "plan", label, structure, steps, work_band, rest_band, targeting),
    )


def _stored_bouts(interval_analysis: dict[str, Any] | None) -> tuple[list[float], list[float]]:
    """``(work durations, recovery durations)`` of the stored bouts, in the comparator's order."""
    works: list[float] = []
    rests: list[float] = []
    for set_dict in (interval_analysis or {}).get("sets", []) or []:
        for bout in set_dict.get("bouts", []) or []:
            if bout.get("duration_sec") is not None:
                works.append(float(bout["duration_sec"]))
        for recovery in set_dict.get("recoveries", []) or []:
            if recovery.get("duration_sec") is not None:
                rests.append(float(recovery["duration_sec"]))
    return works, rests


def signature_from_bouts(
    sport: str, session_intent: dict[str, Any] | None, interval_analysis: dict[str, Any] | None, duration_s: int
) -> StructureSignature:
    """The signature of an UNPLANNED session from its executed side.

    ``basis`` is ``intent`` when a ``session_intent`` was stored (the classifier
    ran) and ``none`` otherwise — a manual self-report, or a row the classifier
    left empty; the structure then comes from the stored bouts alone.
    """
    intent = session_intent if isinstance(session_intent, dict) else None
    basis = "intent" if intent else "none"
    label = _clean(str(intent.get("primary"))) if intent and intent.get("primary") else "unclassified"
    works, rests = _stored_bouts(interval_analysis)
    if works:
        steps = len(works)
        structure = str(intent.get("structure")) if intent and intent.get("structure") else "intervals"
        work_band = band_label(_median(works), WORK_DURATION_EDGES_S, "s")
        rest_band = _rest_band(rests)
    else:
        steps = 1
        structure = str(intent.get("structure")) if intent and intent.get("structure") else "continuous"
        work_band = band_label(float(duration_s), WORK_DURATION_EDGES_S, "s")
        rest_band = "none"
    structure = _clean(structure)
    return StructureSignature(
        sport=sport, basis=basis, label=label, structure=structure, work_steps=steps,
        work_band=work_band, rest_band=rest_band, targeting="none",
        string=_string(sport, basis, label, structure, steps, work_band, rest_band, "none"),
    )


def parse_signature(string: str) -> StructureSignature:
    """A printed signature back into its parts — refused when it is not one."""
    fields = (string or "").strip().split("|")
    if len(fields) != SIGNATURE_FIELDS:
        raise Refused(
            f"{string!r} is not a structure signature — expected {SIGNATURE_FIELDS} '|'-separated fields: "
            "sport|basis:label|structure|Nx|work=band|rest=band|target=mode (copy the `signature.string` a "
            "session_history result printed)"
        )
    sport, basis_label, structure, steps, work, rest, target = fields
    basis, sep, label = basis_label.partition(":")
    problem = None
    if not sport:
        problem = "the first field is the sport"
    elif basis not in ("plan", "intent", "none") or not sep or not label:
        problem = "the second field must be plan:<workout_type> | intent:<label> | none:<label>"
    elif not structure:
        problem = "the third field is the structure"
    elif not steps.endswith("x") or not steps[:-1].isdigit():
        problem = "the fourth field must be the work-step count as '<N>x'"
    else:
        for prefix, field in (("work=", work), ("rest=", rest), ("target=", target)):
            if not field.startswith(prefix) or len(field) == len(prefix):
                problem = f"expected '{prefix}<value>', got {field!r}"
                break
    if problem is not None:
        raise Refused(f"{string!r} is not a structure signature: {problem}")
    return StructureSignature(
        sport=sport, basis=basis, label=label, structure=structure, work_steps=int(steps[:-1]),
        work_band=work[len("work="):], rest_band=rest[len("rest="):], targeting=target[len("target="):],
        string=string.strip(),
    )
