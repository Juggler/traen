"""Threshold write tool — record an athlete-declared value — and the test review
that earns its strongest tier.

The threshold *reads* live in ``reads.py`` (``thresholds``, ``duration_curve``).
``declare_threshold`` is the write verb: an athlete-reported value, stored
low-trust (manual entry) unless the caller names the test protocol behind it —
then it is a protocol_test the pipeline can actually set zones from — and,
with ``activity_key`` (or ``activity_keys`` for a multi-trial battery), a reviewed
result recomputed from the file. ``test_review`` is the read that makes the
reviewed tier possible. ``record_estimate`` stores what an AI agent makes of the athlete's data, which is
no evidence and sets nothing. Each enters through ``traen.app.tools.entry``.

Both take the activity by its durable ``activity_key``, the handle every other activity
tool takes (the toolkit evaluation's item 1, 2026-10-17); the core resolves it
(``activity_view.resolve_activity``) exactly as it resolved the analytics id the
parameters used to be named after.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from pydantic import Field

from traen.analytics.ai_estimates import EstimateSport
from traen.analytics.threshold_state.config import DeclarableProtocol
from traen.analytics.threshold_state.vocabulary import AnchorName
from traen.app.surface import write_author
from traen.app.tools.entry import tool_entry
from traen.enums import SportWord


def _published(evidence) -> dict:
    """A review's evidence as the tool publishes it: its anchor and sport in the plan's words
    (``threshold_state.vocabulary``), and no analytics id (the next transform re-mints it)."""
    from traen.analytics.threshold_state.vocabulary import anchor_name, sport_word

    dump = evidence.model_dump(mode="json", exclude_none=True, exclude={"activity_id"})
    if evidence.anchor_id is not None:
        dump["anchor_id"] = anchor_name(evidence.anchor_id)
    if evidence.sport is not None:
        dump["sport"] = sport_word(evidence.sport)
    return dump


# What the review leaves to the caller, and why each protocol reads as it does — kept here,
# out of the published description (the zones-and-testing reference says the same):
#
# - ftp_20min -> ftp (0.95 x the 20-min mean power) and lthr_bike (mean HR over the same
#   20 min); threshold_pace_30min -> threshold_pace (the 30-min mean speed) and lthr_run
#   (mean HR over the FINAL 20 of the 30). Gates: one unambiguous work lap, stream coverage,
#   RPE >= 8, even pacing across the effort's quarters, no material second-half fade; for LTHR
#   a paired sensor and a steady trace.
# - css_400_200 -> css: (400 - 200) / (T400 - T200) from the two laps that ARE the efforts.
# - cp_multi_trial / cs_multi_trial -> CP and W' / CS and D', from the COMPLETE battery only
#   (one activity per trial, 48 h apart, inside 10 days); a partial battery is refused with
#   the missing piece named.
# - ftp_ramp is refused by name: the protocol reference gives the formula but no rule for
#   reading a stage off the file. The talk tests are refused because their stage is the athlete's
#   speech; their refusal is how to run and declare one (``config.TALK_TEST_RULE``, D254). Every
#   other protocol has no review: the athlete's own arithmetic is declared with `protocol` alone.
#
# Left to the caller: the weather, the athlete's feel, and whether the result disagrees with
# the standing anchor. An LTHR anchor never expires on its own, so a wrong one is permanent.
def test_review(
    activity_key: Annotated[
        str | None, Field(description="The test's activity_key; null for a battery.")
    ],
    protocol: Literal[
        "ftp_20min", "threshold_pace_30min", "css_400_200", "cp_multi_trial", "cs_multi_trial", "ftp_ramp",
        "lt1_power_talk", "lt1_pace_talk",
    ],
    activity_keys: Annotated[
        list[str] | None, Field(description="A battery's trial activity_keys, one per trial.")
    ] = None,
) -> dict:
    """Recompute a completed threshold test from its recorded samples: per anchor, the value to
    declare, whether it is usable, and the refusals and flags behind that. ftp_ramp and the talk tests
    are refused; the refusal says how to declare them. Read it before declare_threshold, then declare a
    usable anchor at exactly its value with the same activity."""
    from traen.analytics.activity_view import activity_key_for
    from traen.analytics.threshold_state.battery_review import review_battery
    from traen.analytics.threshold_state.config import BATTERY_REVIEW_RULES, LTHR_WINDOW_RULES
    from traen.analytics.threshold_state.lthr_review import (
        load_activity_for_review,
        review_lthr_window,
    )
    from traen.analytics.threshold_state.output_review import review_output
    from traen.analytics.threshold_state.vocabulary import anchor_name, sport_word
    from traen.plan.session_read import CoachReadError

    battery_rule = BATTERY_REVIEW_RULES.get(protocol)
    if battery_rule is not None and not activity_keys:
        raise CoachReadError(
            f"{protocol} is a multi-trial battery — pass activity_keys, one activity per trial "
            f"({', '.join(t.label for t in battery_rule.trials)}), and activity_key=null"
        )
    if battery_rule is None and activity_keys:
        raise CoachReadError(f"{protocol} is a single-activity protocol — pass activity_key, not activity_keys")
    if battery_rule is None and activity_key is None:
        raise CoachReadError(f"{protocol} takes activity_key — the activity the test was run in")

    with tool_entry() as session:
        if battery_rule is not None:
            activities = []
            for handle in activity_keys:
                activity = load_activity_for_review(session, handle)
                if activity is None:
                    raise CoachReadError(f"activity {handle!r} not found (or ambiguous)")
                activities.append(activity)
            battery = review_battery(session, activities, protocol)
            # The review names its trials by analytics id, which the next transform re-mints;
            # the caller gets the durable activity_key, the handle declare_threshold takes.
            key_of = {str(activity.id): activity_key_for(session, activity) for activity in activities}
            verdict = {"usable": battery.usable, "refusals": battery.refusals, "flags": battery.flags}
            anchors = {
                anchor_name(anchor): {
                    "value": battery.values.get(anchor),
                    "unit": battery.units.get(anchor),
                    "display": battery.displays.get(anchor),
                    **verdict,
                }
                for anchor in battery.anchor_ids
            }
            block = battery.model_dump(
                mode="json", exclude_none=True,
                exclude={"values", "displays", "units", "anchor_ids", "usable", "refusals", "flags",
                         "activity_ids", "activity_id"},
            )
            for trial in block.get("trials", []):
                trial["activity_key"] = key_of.get(trial.pop("activity_id"))
            if battery.sport is not None:
                block["sport"] = sport_word(battery.sport)
            return {
                "protocol": protocol,
                "activity_keys": [key_of[result_id] for result_id in battery.activity_ids],
                "usable_anchors": [name for name, ev in anchors.items() if ev["usable"]],
                "anchors": anchors,
                "battery": block,
            }
        activity = load_activity_for_review(session, activity_key)
        if activity is None:
            raise CoachReadError(f"activity {activity_key!r} not found (or ambiguous)")
        anchors: dict[str, dict] = {}
        output = review_output(session, activity, protocol)
        anchors[anchor_name(output.anchor_id)] = _published(output)
        hr_rule = LTHR_WINDOW_RULES.get(protocol)
        if hr_rule is not None:
            anchors[anchor_name(hr_rule.anchor_id)] = _published(review_lthr_window(session, activity, protocol))
        return {
            "protocol": protocol,
            "activity_key": activity_key_for(session, activity),
            "usable_anchors": [name for name, ev in anchors.items() if ev.get("usable")],
            "anchors": anchors,
        }


# The three tiers (``declare.record_declared_candidate``), by the evidence behind the number:
#
# - No protocol: manual_entry, LOW confidence, provisional at best. It never sets zones,
#   session targets or load (``selector.py``, ``zones_view.py``) — the description says so,
#   because "my FTP is 250" otherwise reads as if it changed something.
# - A protocol named: a self-reported protocol_test at acceptable quality. It sets zones while it
#   wins selection (a lab test outranks it) and is fresh or aging (for FTP, pace and CSS fresh to
#   42 days, aging to 98: ``config.STALENESS_BANDS``), so a backdated one may set nothing. Several protocols have
#   no extraction from the file, a swim css_400_200 among them, so this is how their results
#   reach the plan. A DFA-alpha1 LT1 (lt1_power_dfa, lt1_pace_dfa) is a model's reading, not a test:
#   it lands submax_model, provisional, and sets nothing (``config.SUBMAX_MODEL_PROTOCOLS``, D253).
# - With activity_key (activity_keys for a battery) after test_review: the write recomputes the
#   anchor from the samples and refuses a value that disagrees — protocol_test at high quality,
#   not self-reported. LTHR can ONLY be declared this way.
#
# The protocols: bike ftp_20min, ftp_ramp, cp_multi_trial, cp_3min_allout, lt1_power_talk,
# lt1_power_dfa, hr_max_cycling_ramp; run threshold_pace_30min, threshold_pace_20min,
# cs_multi_trial, lt1_pace_talk, lt1_pace_dfa, hr_max_running_hill; swim css_400_200,
# lt1_swim_step. The schema enumerates the anchors (the plan's names: lthr_bike, not
# lthr_cycling; ``threshold_state.vocabulary``) and the protocols (``config.DeclarableProtocol``,
# the table ``validate_declared_protocol`` checks), so a name outside either is refused before
# the tool runs, with the allowed values listed. The PAIRING — the anchor one of the sport's,
# the protocol one that measures the anchor — is not expressible in the schema and is checked
# at runtime, the valid ones named. No pipeline name is accepted (no backward compatibility).
#
# A replay — the same sport, anchor, source, date, value and references — returns the row on
# file with `already_recorded` and writes nothing. The result's `selection` is the anchor as
# the pipeline selects it after the write, so the caller can tell the athlete whether the value
# took effect; `applies_to` says which stored activities it reaches.
def declare_threshold(
    sport: Annotated[SportWord, Field(description="The anchor's sport.")],
    anchor: Annotated[AnchorName, Field(description="The anchor, one of the sport's.")],
    value: Annotated[float | str, Field(description="W, bpm, kJ or m; a pace as '4:15/km' or '1:35/100m'.")],
    protocol: Annotated[
        DeclarableProtocol | None,
        Field(description="The test the athlete ran; it must measure the anchor. Omit for a bare number."),
    ] = None,
    activity_key: Annotated[
        str | None, Field(description="The test's activity_key, after test_review; needs protocol.")
    ] = None,
    activity_keys: Annotated[
        list[str] | None, Field(description="A battery's trial activity_keys, after test_review.")
    ] = None,
    declared_date: Annotated[
        dt.date | None, Field(description="The test's day (YYYY-MM-DD). Default: the athlete's today.")
    ] = None,
    note: Annotated[str | None, Field(description="What you weighed: the day, the conditions, the athlete.")] = None,
) -> dict:
    """Record an anchor's threshold. Name the protocol the athlete ran; after test_review pass its
    activity_key (activity_keys for a battery): the value must match. A bare number without a
    protocol never sets zones or load."""
    from traen.analytics.threshold_state.declare import declare_threshold_value

    # The whole verb is the core's (``declare.declare_threshold_value``); the tool scopes it to the
    # athlete and publishes its result, the keys it does not concern left out.
    with tool_entry() as session:
        return declare_threshold_value(
            session, sport=sport, anchor=anchor, value=value, protocol=protocol, activity_key=activity_key,
            activity_keys=activity_keys, declared_date=declared_date, note=note, via=write_author(),
        ).published()


# The weekly task outside traen (WORKLOG D318) starts a few agents, and each saves both sports with this.
# Every other conversation holds the definition too, so it says first when to call it: an estimate in
# passing belongs in the answer, not in the record Stats draws. The core checks the points, their order
# and the units, and a refusal names what is wrong (``ai_estimates``). A curve is one object rather than
# nine parameters, since the points differ by sport.
def record_estimate(
    sport: Annotated[EstimateSport, Field(description="bike or run; one call saves one sport.")],
    curve: Annotated[
        dict[str, float | str], Field(description="Every point with its W, or its pace as '4:15/km'.")
    ],
    zones: Annotated[
        list[float | str], Field(description="The limits Z1/Z2, Z2/Z3, Z3/Z4 and Z4/Z5, in W or pace.")
    ],
    source: Annotated[
        str, Field(pattern=r"^[a-z0-9-]{1,40}$", description="The agent's name, the same every week, like opus-1.")
    ],
    evidence: Annotated[
        str, Field(min_length=1, max_length=600, description="One or two sentences: the sessions that counted most.")
    ],
    date: Annotated[
        dt.date | None, Field(description="The day it speaks for; use no data after it. Default: the athlete's today.")
    ] = None,
) -> dict:
    """Save one agent's estimate of the athlete's power or pace curve and five training zones. Call it only
    when you are asked to estimate them for the record. A bike curve holds the power at 5s, 30s, 1min, 3min,
    5min, 12min, 20min, 60min and 2h; a run curve holds the pace at 400m, 800m, 1km, 1mile, 3km, 5km, 10km,
    21.1km and 42.2km. A longer effort never beats a shorter one. The zones are the ones `thresholds`
    names, with everything above Z4 as Z5. The same sport, date and source again replaces the earlier
    estimate. An estimate sets no zone, target or load; declare_threshold records a test."""
    from traen.analytics.ai_estimates import save

    with tool_entry() as session:
        return save(session, sport=sport, curve=curve, zones=zones, source=source, evidence=evidence, day=date)
