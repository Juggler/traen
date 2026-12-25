"""Activity write tools — log or remove a self-reported completed session (3b).

The agents' surface for the manual-activity write path (traen/sync/manual.py):
the athlete says "I just did a 60 min paddle match, log it" and the agent
persists a real ActivityResult row — same table and shape as a Garmin-synced
activity, ``provider="manual"`` — so it flows into load, stats and the calendar
like any other session. Each enters through ``traen.app.tools.entry``.

Two inputs are nested, and typed (the toolkit evaluation's #4, 2026-10-17):
``record_session_report``'s ``report`` is an object of ``SessionReportPatch``'s fields, and
``log_activity``'s ``strength_sets`` an array of ``StrengthSetActual`` objects. Each is
validated by the same model as before, so what is accepted, refused and stored is
unchanged; the published schema now checks the shape. From the MCP pivot until then each
was one JSON string, which no schema could check and whose escaping broke easily.

Both are published compactly, by ``WithJsonSchema`` over a schema built from the model
(:func:`_published_object`; the pattern of ``stat_vocabulary.StatText``), because the
definition budget is per conversation: the patch's own rendering, field descriptions and all,
costs more than ``record_session_report``'s whole 1 000-character cap, and the set model's
some 4 400. Built from the model, the compact form cannot name a field the model lacks or miss
one it has: each field's JSON type, ``null`` beside it where the model takes None, the required
fields required, and the object closed as the model is. The bounds stay the model's, which checks
them before the tool runs (the fuelling quantities, a set's load), except the report's ratings,
whose scales a caller could confuse (feel on 1-10). The closed vocabularies, whose words a caller
cannot guess, are published: the report's effort label and a strength set's units and status.
What a set means is the authoring contract's (``read_authoring_contract``).

A set field the caller leaves unset may be sent as null, which the set model reads as
unset. The report is the other way round: its patch reads an explicit null as "clear this
field", so a caller that sends every field would clear what it left out — a report names only
the fields it records.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field, WithJsonSchema

from traen.app.surface import write_author, write_channel
from traen.app.tools.entry import tool_entry
from traen.app.tools.plan_gate import refused_when_busy
from traen.enums import SportName
from traen.refusal import Refused
from traen.schemas.session_report import SessionReportPatch
from traen.schemas.strength import StrengthSetActual

#: The report's fields whose scale the schema states: the athlete's ratings, which a caller
#: could put on the wrong scale (feel on 1-10). The fuelling quantities and the texts keep
#: their bounds in the model, which refuses a value past one as before.
_RATINGS = frozenset({"session_rpe", "feel", "gi_severity"})
#: The report's field with a closed vocabulary, published with its words.
_WORDED = frozenset({"effort_label"})
#: A strength set's fields with a closed vocabulary, published with their words (``mode`` is the set's and,
#: nested, its effort's): a caller cannot guess them, and a schema's list is read where a guide may not be.
_SET_WORDED = frozenset({"mode", "load_unit", "load_semantics", "side", "status"})


def _published_object(model: type[BaseModel], *, bounded: frozenset[str] = frozenset()) -> dict:
    """``model`` as ``/mcp`` publishes it, compactly (the module docstring says why): an object of
    its fields, required and closed as the model is, a nested model the same way. Each field is
    its JSON type, with ``null`` beside it where the model takes None (on the report, an explicit
    null clears the field). Bounds, and a vocabulary, are published for the fields named in
    ``bounded`` only."""
    full = model.model_json_schema()
    return _compact_object(full, full.get("$defs", {}), bounded)


def _compact_object(schema: dict, defs: dict, bounded: frozenset[str]) -> dict:
    out: dict = {}
    if schema.get("additionalProperties") is False:
        out["additionalProperties"] = False
    out["properties"] = {name: _compact_field(name, prop, defs, bounded) for name, prop in schema["properties"].items()}
    if schema.get("required"):
        out["required"] = list(schema["required"])
    out["type"] = "object"
    return out


def _compact_field(name: str, prop: dict, defs: dict, bounded: frozenset[str]) -> dict:
    branches = prop.get("anyOf", [prop])
    (value,) = [branch for branch in branches if branch.get("type") != "null"]
    nullable = len(branches) > 1
    if "$ref" in value:
        nested = _compact_object(defs[value["$ref"].rsplit("/", 1)[-1]], defs, bounded)
        return {"anyOf": [nested, {"type": "null"}]} if nullable else nested
    published = {"type": [value["type"], "null"] if nullable else value["type"]}
    if name in bounded:
        published |= {bound: value[bound] for bound in ("minimum", "maximum") if bound in value}
        if "enum" in value:
            published["enum"] = [*value["enum"], None] if nullable else value["enum"]
    return published


#: ``record_session_report``'s report as ``/mcp`` publishes it: a closed object of the patch's
#: fields, every one nullable (null clears it), the ratings with their scales and the effort label with its words.
_REPORT_SCHEMA = _published_object(SessionReportPatch, bounded=_RATINGS | _WORDED)

#: ``log_activity``'s strength sets as ``/mcp`` publishes them: an array of closed set objects,
#: each field typed, its closed vocabularies listed and the model's required ones required. What each word
#: means, which go together and the bounds (the 0.5 effort steps) are the authoring contract's to state and
#: ``StrengthSetActual``'s to check.
_STRENGTH_SETS_SCHEMA = {
    "anyOf": [{"items": _published_object(StrengthSetActual, bounded=_SET_WORDED), "type": "array"}, {"type": "null"}],
}


def _published(schema: dict, description: str) -> WithJsonSchema:
    """A parameter published as ``schema``, its description inside: beside ``WithJsonSchema``, a
    ``Field`` description reaches the tool's input model but not Pydantic's own rendering of the
    signature, which ``test_tool_contract`` holds the two to."""
    return WithJsonSchema({**schema, "description": description})


# Log ONLY what the athlete explicitly reported: an invented metric is stored as theirs.
# The duplicate guard refuses an activity overlapping one already stored (the same sport,
# its window, or its day when no start time was given); allow_duplicate is the athlete
# confirming a separate session, which a later device sync then does not supersede.
# strength_sets is an array of `StrengthSetActual` objects (format: served by
# read_authoring_contract); the schema publishes each set's fields, typed, and its required
# ones (_STRENGTH_SETS_SCHEMA).
def log_activity(
    sport: Annotated[
        SportName,
        Field(description="Unlisted sports (paddle, yoga, hike…) are 'other', named in the title."),
    ],
    title: Annotated[str, Field(description="A short label, e.g. 'Paddle match'. Max 120 characters.")],
    date: Annotated[str, Field(description="ISO date it happened, on the athlete's calendar; not after today.")],
    duration_minutes: Annotated[int, Field(ge=1, le=600, description="Total minutes, swim pauses included.")],
    start_time: Annotated[
        str | None,
        Field(description="Local start 'HH:MM' as the athlete said it, never converted to UTC."),
    ] = None,
    distance_km: Annotated[float | None, Field(description="Distance in km.")] = None,
    avg_hr: Annotated[int | None, Field(description="Average heart rate, bpm.")] = None,
    rpe: Annotated[
        int | None,
        Field(description="Session RPE 1-10, only as the athlete stated it. It sets load, except a swim's."),
    ] = None,
    feel: Annotated[int | None, Field(description="Overall feel, 1 (poor) to 5 (excellent).")] = None,
    notes: Annotated[str | None, Field(description="The athlete's own words.")] = None,
    strength_sets: Annotated[
        list[StrengthSetActual] | None,
        _published(
            _STRENGTH_SETS_SCHEMA, "Strength only: one object per set; the format is in read_authoring_contract."
        ),
    ] = None,
    load_score: Annotated[
        float | None,
        Field(description="A TSS-scale load you estimated with reason, not a swim's; omit to use rpe."),
    ] = None,
    allow_duplicate: Annotated[
        bool,
        Field(description="true only once the athlete confirms an overlapping activity was separate."),
    ] = False,
) -> dict:
    """Log a session the athlete did without a device recording. It is stored as an
    activity like a synced one: it counts in load and matches a planned session of the
    same sport and date. Record only what the athlete said. The answer echoes what was
    stored, with the estimated load and its basis. An overlapping activity is refused
    unless allow_duplicate."""
    import datetime as dt

    from traen.schemas.manual_activity import ManualActivityLog
    from traen.sync.manual import ManualLogError, log_manual_activity, refuse_a_day_ahead

    # Any list, an empty one included, as when the sets were a JSON string ("[]" was refused too).
    if strength_sets is not None and sport != "strength":
        raise Refused("strength_sets are only valid when sport='strength'")

    # Inside the athlete's scope: the log freezes the zone its date and start time were
    # stated in, and a day after today is refused (BH-49) — both on the athlete's calendar,
    # never the server's. A lock wait that runs out (the plan week, `plan_match.lock_plan_week`)
    # is BUSY, as a plan write's is.
    with refused_when_busy("log_activity"), tool_entry() as session:
        # The log's own checks on what the caller sent (unique set coordinates, at most 300 sets)
        # are the tool's refusal, so they leave as one (the call record counts them `refused`);
        # the caller reads the same text.
        try:
            log = ManualActivityLog(
                sport=sport,
                title=title.strip(),
                date=dt.date.fromisoformat(date),
                start_time=dt.time.fromisoformat(start_time) if start_time else None,
                duration_minutes=duration_minutes,
                distance_km=distance_km,
                avg_hr=avg_hr,
                rpe=rpe,
                feel=feel,
                notes=notes,
                # Each set validated by the tool's contract (`StrengthSetActual`), the list again by
                # the log itself: at most 300, unique coordinates. A direct caller's dicts too.
                strength_sets=strength_sets,
                load_score=load_score,
                # An explicit duplicate override is the athlete confirming a separate
                # session — a later device sync must not supersede it.
                confirmed_distinct=allow_duplicate,
                source=write_channel(),
            )
        except ValueError as exc:  # the log's own checks (a ValidationError), or a date or time that does not parse
            raise ManualLogError(str(exc)) from exc
        refuse_a_day_ahead(log.date, what="this activity is dated")
        result = log_manual_activity(
            session, log, match_plan=True, allow_duplicate=allow_duplicate
        )
        # The subjective half also lands in the post-session record, which is the
        # durable store and the one the dose's coverage counts. Without this a
        # self-reported RPE would reach the activity row but never the coverage
        # counter, so a fully-reported window could read as unobserved.
        if any(v is not None for v in (rpe, feel, notes)):
            from traen.interactions.session_report_write import put_session_report

            put_session_report(
                session,
                result.activity_key,
                SessionReportPatch(**{
                    k: v for k, v in
                    {"session_rpe": rpe, "feel": feel, "notes": notes}.items()
                    if v is not None
                }),
                source=write_channel(), updated_by=write_author(),
            )
        return result.model_dump(mode="json", exclude_none=True)


# The athlete's Claude's way to put their RPE on an existing activity; the dashboard's report
# form writes the same record. On a device-synced session it is the record the readers take
# above the watch's own rating (analytics/efficiency.py::reported_rpe) and it never moves the
# recording's load; on a self-report it scores the load by the order of authority in
# sync/manual.py::mirror_report_into_manual_raw, which a swim is outside. An inferred RPE is worse than an absent one,
# because the dose counts it as observed.
# Fuelling is an execution record of a training dose, not a diet record: what was taken
# DURING the session; nothing scores it. `report` is a `SessionReportPatch`: a field left out
# is untouched, an explicit null clears it, and an empty object writes nothing. The schema
# carries the fields, their types and the ratings' scales (session_rpe 1-10, feel 1-5,
# gi_severity 0-10); the units are in the names (carbs_g, fluid_ml, sodium_mg). The effort label, fresh and the
# reserve say what a best effort in the recording is worth (D308): asked of the athlete, never read off the data.
def record_session_report(
    activity_key: Annotated[str, Field(description="From recent_activities or week_review.")],
    report: Annotated[
        SessionReportPatch,
        _published(_REPORT_SCHEMA, "Fields to set; one left out stays, null clears it."),
    ],
) -> dict:
    """Record only what the athlete said of an activity. Their RPE outranks the watch's and the plan's
    estimate, but a swim's load ignores RPE. Scales: session_rpe 1 (very easy) to 10 (maximal), feel 1
    (poor) to 5 (excellent), gi_severity 0 (none) to 10. effort_label, fresh (rested when it began) and
    minutes_in_reserve (how much longer they could have held it) are about the hardest part; all_out:
    nothing was left, in a race too. Fuelling: session totals, not per hour."""
    from traen.interactions.session_report_write import put_session_report

    # The tool's contract hands the patch over validated, with the fields the caller named;
    # a direct caller's dict is validated here, by the same model.
    patch = SessionReportPatch.model_validate(report)
    with refused_when_busy("record_session_report"), tool_entry() as session:
        view = put_session_report(session, activity_key, patch, source=write_channel(), updated_by=write_author())
    # An empty object is a no-op even where a record exists (the store then hands its view
    # back): `recorded` says whether this call wrote, never whether a record is on file.
    if view is None or patch.is_empty():
        return {"recorded": False, "note": "nothing was supplied, so nothing was written"}
    out = {"recorded": True} | view.agent_view()
    if view.activity_key != activity_key:
        # A self-report the watch's recording replaced: the record is on the recording (BH-12).
        out["note"] = f"{activity_key} was replaced by the synced activity {view.activity_key}; the record is on it"
    return out


def delete_logged_activity(
    activity_key: Annotated[
        str,
        Field(description="The manual activity's activity_key ('man_…'). A synced activity cannot be deleted."),
    ],
) -> dict:
    """Delete an activity the athlete logged by hand (log_activity or the dashboard's
    completed tick) when they say it was a mistake; its session report and set log are kept out
    of every read, and a new tick of its planned session brings them back. A synced
    device activity cannot be deleted. To correct one, delete it and log it again."""
    from traen.sync.manual import delete_manual_activity

    # The delete waits for the activity's week (`traen.db.locks`), bounded: one that runs out is BUSY.
    with refused_when_busy("delete_logged_activity"), tool_entry() as session:
        return delete_manual_activity(session, activity_key)
