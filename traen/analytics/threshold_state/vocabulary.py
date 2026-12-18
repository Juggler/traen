"""The anchor vocabulary at the tool boundary: the plan's words for every threshold anchor.

The pipeline and the database name an anchor by ``AnchorId`` (``lthr_cycling``) and its sport
by ``AnchorSport`` (``cycling``). A session target names the same anchor ``lthr_bike`` and the
sport ``bike``: the authoring contract's ``of:`` (``docs/mcp/authoring-contract.md``), which
``traen.intensity_resolver`` resolves. A reader met both, often in one conversation
(the toolkit evaluation of 2026-10-17, item 2). Every published input and output now speaks
the plan's words, and this module is the one map between the two: a tool, the overview, the
CLI's threshold read and the pipeline's own sentences (refusals, rationales) name an anchor
through :func:`anchor_name` and a sport through :func:`sport_word`, and read a name back
through :func:`anchor_for` and :func:`sport_for`.

**The rule.** The sport words inside an anchor's name are the plan's: ``_cycling`` becomes
``_bike`` and ``_running`` becomes ``_run``, for every anchor that has one (``lthr_bike``,
``hr_max_bike``, ``lthr_run``, ``hr_max_run``). Every other name is the pipeline's own, so the
five anchors a session target may name are exactly the contract's ``of:`` vocabulary (``ftp``,
``lthr_bike``, ``threshold_pace``, ``lthr_run``, ``css``; ``threshold_pace`` is the contract's
word for the run pace anchor, whose value is a speed in m/s and whose display is a pace), and an
anchor with no plan equivalent (``critical_power``, ``w_prime``, ``lt1_power``,
``critical_speed``, ``d_prime``, ``lt1_pace``, ``lt1_pace_swim``) keeps its name.

**The resolver's field names too.** The profile every transform, estimate, prediction record
and session analysis reads (``zones_view.RESOLVER_TO_ANCHOR``) keys an anchor by a field name
of its own: ``threshold_speed``, ``max_hr_run``, ``lt1_speed``. A published key or sentence
names such a field by its anchor (:func:`field_name`: ``threshold_pace``, ``hr_max_run``,
``lt1_pace``), so a session's comparables, a prediction's "anchors changed since" and the
overview's load table speak the same words as ``thresholds``.

**Nothing stored changes.** ``AnchorId`` and ``AnchorSport`` keep their values, every stored
candidate keeps its row, every stored plan its ``of:`` and every stored prediction record its
field keys: the map applies at the boundary only, in both directions.

**No old name is accepted** (the repo's rule: no backward compatibility). ``declare_threshold``
takes the boundary names only; its schema enumerates them, and :func:`anchor_for` refuses a
pipeline name with the valid ones listed.

Pure: only the database enums and the names' list (``traen.schemas.anchor_names``) are imported,
so any layer may read it.
"""

from __future__ import annotations

from typing import get_args

from traen.db.models import AnchorId, AnchorSport
from traen.enums import SportType
from traen.refusal import Refused
from traen.schemas.anchor_names import AnchorName

#: The activity sport each anchor sport governs: the one map between ``AnchorSport`` and
#: ``SportType`` (and ``ZoneSport``, whose values are the same words, ``zones_view``).
SPORT_TYPES: dict[AnchorSport, SportType] = {
    AnchorSport.CYCLING: SportType.BIKE,
    AnchorSport.RUNNING: SportType.RUN,
    AnchorSport.SWIMMING: SportType.SWIM,
}

#: The word a tool publishes for an anchor sport: its activity sport's (``traen.enums.SportWord``).
SPORT_WORDS: dict[AnchorSport, str] = {sport: kind.value for sport, kind in SPORT_TYPES.items()}

#: The pipeline's sport word inside an anchor's name, and the plan's.
_SPORT_SUFFIXES: tuple[tuple[str, str], ...] = (("_cycling", "_bike"), ("_running", "_run"))


def _boundary(anchor_id: AnchorId) -> str:
    name = anchor_id.value
    for pipeline, plan in _SPORT_SUFFIXES:
        if name.endswith(pipeline):
            return name[: -len(pipeline)] + plan
    return name


#: ``AnchorId`` -> the name every tool publishes and takes, by the rule above.
ANCHOR_NAMES: dict[AnchorId, str] = {anchor_id: _boundary(anchor_id) for anchor_id in AnchorId}
_ANCHORS_BY_NAME: dict[str, AnchorId] = {name: anchor_id for anchor_id, name in ANCHOR_NAMES.items()}
_SPORTS_BY_WORD: dict[str, AnchorSport] = {word: sport for sport, word in SPORT_WORDS.items()}

# The map is total and one-to-one, and its names are the Literal's: a new AnchorId fails here,
# at import, instead of publishing a name no schema admits.
assert set(ANCHOR_NAMES.values()) == set(get_args(AnchorName)) and len(_ANCHORS_BY_NAME) == len(AnchorId)


def anchor_name(anchor_id: AnchorId) -> str:
    """The name a tool publishes for ``anchor_id`` (``AnchorId.LTHR_CYCLING`` -> ``lthr_bike``)."""
    return ANCHOR_NAMES[anchor_id]


def sport_word(sport: AnchorSport) -> str:
    """The word a tool publishes for ``sport`` (``AnchorSport.CYCLING`` -> ``bike``)."""
    return SPORT_WORDS[sport]


def anchor_names(anchor_ids) -> list[str]:
    """``anchor_ids``' published names, in the order given."""
    return [ANCHOR_NAMES[anchor_id] for anchor_id in anchor_ids]


def anchor_for(name: str) -> AnchorId:
    """The ``AnchorId`` a published name stands for. Raises ``ValueError`` naming the valid
    names for anything else, a pipeline name (``lthr_cycling``) included."""
    found = _ANCHORS_BY_NAME.get(name)
    if found is None:
        raise Refused(f"unknown anchor {name!r} (valid: {', '.join(get_args(AnchorName))})")
    return found


def sport_for(word: str) -> AnchorSport:
    """The ``AnchorSport`` a published sport word stands for. Raises ``ValueError`` otherwise."""
    found = _SPORTS_BY_WORD.get(word)
    if found is None:
        raise Refused(f"unknown sport {word!r} (choose bike, run, or swim)")
    return found


#: The resolver's field names and the anchor each holds: ``zones_view.RESOLVER_TO_ANCHOR``'s
#: keys, which that module holds to this map at import (it cannot be imported here: this module
#: is the pipeline's leaf).
FIELD_ANCHORS: dict[str, AnchorId] = {
    "ftp": AnchorId.FTP,
    "lthr_bike": AnchorId.LTHR_CYCLING,
    "lthr_run": AnchorId.LTHR_RUNNING,
    "threshold_speed": AnchorId.THRESHOLD_PACE,
    "css": AnchorId.CSS,
    "lt1_power": AnchorId.LT1_POWER,
    "lt1_speed": AnchorId.LT1_PACE,
    "lt1_swim_speed": AnchorId.LT1_PACE_SWIM,
    "max_hr_bike": AnchorId.HR_MAX_CYCLING,
    "max_hr_run": AnchorId.HR_MAX_RUNNING,
}


def field_name(field: str) -> str:
    """The published name of a resolver field's anchor (``threshold_speed`` -> ``threshold_pace``,
    ``max_hr_run`` -> ``hr_max_run``); a key that names no anchor is returned as it is."""
    anchor_id = FIELD_ANCHORS.get(field)
    return ANCHOR_NAMES[anchor_id] if anchor_id is not None else field
