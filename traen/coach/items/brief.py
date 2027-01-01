"""The brief: the plan above the sessions, as one plain text, built by code at read (P2-FORMATS-SPEC §6).

:func:`build_brief` assembles, in this order:

1. **about itself**: when it was built, its reader's own previous ``plan_brief`` call (the latest
   answered ``tool_calls`` row of the same ``caller``, named by :data:`CALLED_FROM`), the plan writes
   since (distinct write ids in both revision tables) and the athlete's own input in the app since,
   counted by kind (``traen.interactions.input_log``: what the athlete made, never what their Claude
   recorded through a tool; counts only, never text). The reader's own, because two coaches read
   briefs, the plugin's Claude and the app's coach: what one has read is still new to the other.
   That window opens where the previous call began, not where it was recorded (:func:`_input_window`);
2. **the training dose** (``dose_reader``): the state and this ISO week's and the next's dose, as
   ``put_sessions`` answers them (review item 2, WORKLOG D200): what the plan is for and what it does
   to the training comes before what is written about it (agent-patterns E-A44, E-A106);
3. **the weeks back and ahead** (``block_reader``, :data:`WEEKS_HEADING`): the weeks around this one, a
   row each, with the week items' role and hours and the training planned and done (WORKLOG D225);
4. **due and waiting**, one line each, oldest first (:func:`due_lines`): every open item due on or
   before today, every open ask; then every active check-in with its answers of the last seven days
   and, when Today asks it today unanswered, ``no answer today`` (:func:`check_in_lines`);
5. **goals**, each with its measures then (its latest stamp) and now, an ongoing goal's since it began
   (:func:`goals`);
6. **the current phase in full** (:func:`current_phase`);
7. **the athlete's own week and limits** (:data:`OWN_WEEK_HEADING`): what they can do when, as they said it
   (:func:`their_week`, at most :data:`OWN_WEEK_CHARS`), and every limit of theirs (:func:`their_limits`); then
   **every rule in force, in full**, but one tied to a phase that is not current, which the index names by id
   (:func:`rules_in_force`), **every open episode in full** (:func:`open_episodes`) and the injuries resolved in the
   year with the running since, the earlier ones on one line (:func:`closed_injuries`, D242): after the goals and the
   phase, so what the plan is for is read before what limits it (D225), and a day's time never before what the
   training is for (E-S343). **Their own preferences and equipment** (:func:`their_preferences_and_equipment`,
   :data:`OWN_PROFILE_HEADING`, at most :data:`OWN_PROFILE_CHARS`) come after what limits the plan, since they say how
   it is carried out. **The key sessions done** follow (``key_reader``, :data:`KEY_HEADING`): how many in the last two
   weeks, each with no assessment, and what its coach judged of the others;
8. **this ISO week and the next** (:func:`weeks_now_and_next`): each week item's intent and the fact
   windows over them (:func:`facts_in_window`); their role, hours and numbers are parts 2's and 3's;
9. **the rest**: open hypotheses (:func:`open_hypotheses`), what falls due in the next 14 days, what a
   second opinion still asks (:func:`opinion_lines`, only when one does, and never told to the reader that
   writes one), what the coach in the app looked at since the last weekly review (:func:`look_lines`, only when it
   did), the drift list (:func:`drift_list`: one finding a line, its kind first, at most ``DRIFT_SHOWN`` and
   the rest counted per kind; what each kind means and what resolves it is the contract's "Drift")
   and the last ten changes (:func:`last_changes`);
10. **the index**: one line per open item not shown above, the latest reviews, then the history
    (:func:`index`). **An open item past its span is history, not current** (:func:`_expired`, WORKLOG
    D280): a week item whose ISO week ended before this week's Monday, a phase whose ``ends_on`` is before
    today, and a standing fact whose window's ``ends_on``, or a stretch of the athlete's own days whose last
    one, is before this week's Monday. Each stays open in the store (``OPEN_STATUSES``); the index gives them no
    line and counts them by kind (:func:`_history`), on no line when there is none; the weeks back are part 3's.

**Parts 1 to 4 and part 7 are never cut**, nor the key sessions' first line (the marks on the peak day: at most
18,000 characters besides parts 2 and 3, WORKLOG D138, and ``DOSE_MARK_CHARS`` for those two, D200, D225), but
for part 7's resolved injuries, cut to their ids before the phase's method (:data:`CLOSED_CUT`), and part 4's
check-ins: the fallback cuts them to one line (:data:`CHECK_INS_CUT`) only when, with them whole, the brief
passes ``max_chars`` even with the goals and the phase left out, and then keeps the goals and the phase where
they fit (the athlete's answers before what the plan is for: part 4 comes before part 5); ``fixed_chars`` is
their size as printed. When they alone pass ``max_chars`` they print whole, the check-ins cut to one line,
``over_budget`` is true and part 1 says so. **Over the budget the rest is cut from the end inward**
(:data:`CUT_ORDER`), each cut named in ``cut``, and in part 1 where it changed the text (:func:`cut_note`), so a
shortened goal, hypothesis or index never reads as the whole of it. A goal, a phase, a hypothesis or a resolved
injury cut down keeps its id. **The index cut and the fallback keep one line, id and label, for every rule in
force and whatever else holds now** (:func:`_always_listed`), and count
the rest on one line, the reviews included, naming ``plan_items``; the cuts are settled with the history counted
among the rest (:func:`_index_counts`). A cut index is never longer than the whole index, which prints in its
place where it is no longer (:func:`_index_cut`), and the index's cut is made only where it shortens the brief,
its name in part 1 counted. **The last step then spends the room left under ``max_chars`` on the index**
(WORKLOG D280): the history counted apart, then the counted items' lines back, newest first (``updated_at``,
then id), as many as the brief fits (each number of them weighed), printed in the index's order, the older ones
still counted; the brief never passes ``max_chars`` for it. Part 1 names the index's cut by what the index
printed: :data:`INDEX_NEWEST` once a line came back, not at all once it printed whole (the cut note without it,
none when no other cut is named; the fallback's note without its index clause, :func:`_left_out_said`). The
fallback prints parts 1 to 4, the goals one line each and the current phase without its method where they fit
(the owner's 24,000 is there so the dose does not push goals and phase out, D200), part 7 (its resolved injuries
cut), what falls due in the next 14 days and the index counts; part 1 then says what it left out
(:data:`LEFT_OUT_KEPT_AIMS`, else :data:`LEFT_OUT`; the ``_UNREAD`` forms when neither the dose part nor the
block was read, since the week items' role and hours then went too), so a cut brief never reads as an empty
plan.

It states facts and gives no instructions. **Injected, never imported:** ``measure_reader`` is
``traen.analytics.plan_measures.print_measure``, ``dose_reader`` is ``traen.coach.dose.brief_dose``
and ``block_reader`` is ``traen.coach.block.brief_block`` and ``key_reader`` is
``traen.coach.assessments.brief_key_sessions`` (the module docstring of ``write.py`` says why: they reach the
commitments). A read of one that raises leaves the brief standing with one line in its place
(:data:`DOSE_UNREAD`, :data:`BLOCK_UNREAD`, :data:`KEY_UNREAD`; :func:`read_part`), logged by the
exception's type alone. The session is the caller's, scoped to the athlete (row-level security);
``today`` is the athlete's day, read by the caller.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from collections.abc import Callable, Iterable
from typing import NamedTuple, Protocol

import structlog
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traen.analytics.weight_measures import w_per_kg_text
from traen.clock_text import clock_text
from traen.db.coach_models import PlanRevision, PlanSession
from traen.db.plan_item_models import PlanItem, PlanItemRevision
from traen.db.second_opinion_models import OPINION_READER
from traen.db.tool_call_models import ToolCall
from traen.interactions.input_log import APP, INPUT_SLACK, input_mark, inputs_since
from traen.plan import looks, opinions, profile_own
from traen.plan.dates import (
    WEEKDAY_ABBRS,
    WEEKDAY_CODES,
    WEEKDAY_INDEX,
    iso_week_of,
    monday_of,
    session_date,
    week_monday,
    week_span,
)
from traen.plan.goal_progress import (
    Began,
    began,
    best_alone,
    evidence_day,
    exercise_text,
    nothing_newer,
    weekly_text,
    window_from,
)
from traen.plan.items_read import (
    StoredItems,
    goal_stamps,
    item_versions,
    latest_stamps,
    phase_holding,
    revision_count,
)
from traen.plan.my_week import in_order, week_text
from traen.refusal import Refused
from traen.schemas.plan_items import (
    NOT_STATED,
    RETIRED_KINDS,
    USUAL_TIME,
    ItemFormat,
    parse_item,
)
from traen.timezone import athlete_day, naive_utc

logger = structlog.get_logger(__name__)

#: The brief's size in characters: the default, the least and the most a caller asks. The default was
#: the owner's 20,000 (D130) until the never-cut dose part joined (D200): at 20,000 a busy day's brief
#: then fell back to the index counts, goals and phase left out, so it is the most a caller may ask.
DEFAULT_CHARS = 24_000
MIN_CHARS = 4_000
MAX_CHARS = 24_000
#: The mark for the never-cut part (parts 1 to 4 and 7) less the dose and block parts, on the peak day:
#: 18,000, set by the orchestrator on 2026-11-21 (the owner left the number to him; WORKLOG D138), kept
#: when the dose part joined (D200) and the block (D225), which have their own mark beside it.
FIXED_MARK_CHARS = 18_000
#: The mark for the dose part and the weeks back and ahead (parts 2 and 3) together: the dose part
#: measured at 2,213 characters on the peak test plan with seven sessions in each of its two weeks and a
#: year of history (D200), 2,268 once the sports table gained its two difference columns (D201), under a
#: mark of 3,000; with each week day by day (D223), ``time_in_zone_28d`` (D224) and the weeks with their
#: rehab column (D225), 3,795 on that plan and 4,040 on its label-heavy day. That plan holds nine weeks
#: and no zoned activity, so the mark is set at the parts' largest (``test_brief``, 2026-12-09): the phase
#: eight weeks ahead (thirteen rows, a week item on each), three goals and the phase with titles at the
#: cap, 28 days zoned on heart rate and power on two FTPs and two LTHRs, strength, rehab and a weekday
#: commute in both weeks: 6,041 (dose 4,633 with its days dated in full, weeks 1,408) on the peak day,
#: 5,909 on the label-heavy day. On D200's plan they measure 4,103 (dose 3,135, weeks 968; the brief
#: 22,701 of 24,000, no cut). With the run spike by distance beside the minutes (D229), the anchors
#: line and the run calibration (D230), the anchors' values moved out of ``time_in_zone_28d``, every anchor
#: on record, each run done with a lap and six runs matched: 6,425 (dose 5,017, weeks 1,408) on the peak
#: day. With the latest readings as values at their largest too (D232), 6,906, the goals and phase pushed
#: out, so the dose and weeks were trimmed (D232): joined, 6,378 (dose 5,043, weeks 1,335) on the peak day,
#: its brief 23,914 of 24,000 with goals one line each and the phase without its method; 6,246 on the
#: label-heavy day; on D200's plan 3,991 (dose 3,097, weeks 894; the brief 22,589, no cut) (2026-12-09).
#: Each reading whose reference left a recorded illness's nights out says so (D234's review), on all three at
#: the largest, whose closed illness lies in the references: 6,395 to 6,422 (dose 5,087, weeks 1,335), the brief
#: 23,958 with goals one line each and the phase kept; 6,290 on the label-heavy day; a dose with no illness in its
#: references unchanged (2026-12-10). With each session's feel beside its RPE and the easy runs' HR at pace in
#: ``latest`` (D235), printing there at the snapshot's longest line, 6,571 and the goals and phase pushed out; paid
#: for by trims each fact kept (the head's days as ``Nd``, ``ill out`` once in the head when every reading carries
#: it, ``watch estimate``, the unzoned minutes left out at 0, the brief's second week without the definitions its
#: first says, ``RPE/feel`` without ``session``, the fallback's note shorter): 6,473 (dose 5,138, weeks 1,335), the
#: brief 23,990 with goals one line each and the phase kept; 6,341 on the label-heavy day; on D200's plan 3,986 (dose
#: 3,092, weeks 894; the brief 22,584, no cut), from 4,012 (2026-12-10). With the evening before the newest night
#: and a closed illness's days and sessions since in ``latest`` (D237), seeded so both print, 6,546 and the goals and
#: phase pushed out; paid for by trims each fact kept (each week's ``prev_week_min`` basis said once, on its sports
#: label, and the later week's rows under ``columns above``; a day's load after a comma; the weeks' legend and the
#: fallback's note in fewer words): 6,462 (dose 5,137, weeks 1,325), the brief 23,963 with goals one line each and
#: the phase kept; 6,330 on the label-heavy day; on D200's plan 3,938 (dose 3,060, weeks 878; the brief 22,536, no
#: cut); re-measured on the final PR 2, the same. With the night's habitual onset after the evening's finish and
#: ``activities since`` (D237's post-reviews), 6,477 (dose 5,152, weeks 1,325), the brief 23,978 with goals one line
#: each and the phase kept; 6,345 on the label-heavy day; D200's plan unchanged (2026-12-10). With each current LT1
#: beside its upper anchor and the time-in-zone rule naming drift (D250, +58 at the largest), 6,527 and the goals and
#: phase pushed out; paid for inside the dose by trims each fact kept (a pace as ``4:16/km``; days and weeks counted
#: ``60d``, ``28d``, ``30d``, ``90d``, ``3w``; ``no review``, its key naming the 28 days; the next A goal's priority
#: said by its label alone; the feel scale's two ends by a comma, -59): 6,476 (dose 5,151, weeks 1,325), the brief
#: 23,977 with goals one line each and the phase kept; 6,351 on the label-heavy day (2026-12-10). With run and bike
#: tempo listed as quality (D255 a, +50), paid for by trims each fact kept (the time-in-zone head without "time in
#: zone", its key naming it; a planned week's intensity unit said once; ``quality:`` after the hard list; ``avg``):
#: 6,471 on the peak day, the label-heavy day with three check-ins 23,988 of 24,000 (2026-12-10). With ``quality,
#: not hard:`` back and the key ``time_in_zone_28d`` (the science post-review, +23), paid for by trims each fact
#: kept (``equals`` for ``equal to``, ``baseline done``, ``done to yesterday``, ``flat rate only``, -18): 6,476 on
#: the peak day (dose 5,151, weeks 1,325), the label-heavy day with three check-ins 23,993 (2026-12-10).
#: With the weeks' ``runs`` column (D243, +52 in the weeks), the mark rises to hold it, its characters paid for
#: outside the dose part (part 7's heading, an episode's ``check``, the rules' sports without a space, the
#: fallback's notes): 6,528 on the peak day (dose 5,151, weeks 1,377), the brief 23,972 with goals one line each
#: and the phase kept; 6,403 on the label-heavy day, 23,998 there with three check-ins (2026-12-11).
#: With five labels defined where they print (D274: the domains by zone, ``no review written``, the projected
#: baseline's ``its 28d``, the weeks' planned minutes by domain under a name, ``habitual onset``; +67), paid for by
#: trims each fact kept (a day line's ``min`` said on the week's first total alone, and on the brief's first week
#: to print one; ``a run:`` in the weeks' legend; -54): 6,541 on the peak day (dose 5,166, weeks 1,375). D274's
#: reviews then named the weeks' field ``planned_time_in_zone`` (+3 a week, +6) and swim's mid zones in the domains
#: (`` (swim Tempo-Threshold)``, +23): 6,541 + 6 + 23 = 6,570 on the peak day (dose 5,195, weeks 1,375), the mark;
#: 6,445 on the label-heavy day. For the brief's total the fallback's note says ``index to its counts`` for what its
#: index holds (-42) and ``current phase`` again (+8), the part by its heading, since the dose part prints a
#: ``phase`` line: the label-heavy day with three check-ins 23,993 of 24,000, from 23,998; no fixture's cuts moved,
#: and the drift test's brief fits its cuts from 4,554, the cut note naming only the cuts that changed the text
#: (2026-12-12). With the days outside the athlete's own week said on their day lines, all seven of the second week
#: at the parts' largest (+400 in the dose), the mark rises to hold them, paid for outside the dose part, where that
#: week stands for four of the 38 rules (:data:`OWN_WEEK_CHARS`): 6,970 on the peak day (dose 5,595, weeks 1,375),
#: 6,845 on the label-heavy day (2026-12-31).
DOSE_MARK_CHARS = 6_970
#: A one-line entry (a due line, an index line) is cut to this length; its id comes first.
LINE_MAX = 160
#: What falls due within these days after today is listed in part 9.
COMING_DAYS = 14
#: How many changes part 9 lists, and how many reviews the index carries.
CHANGES_SHOWN = 10
REVIEWS_SHOWN = 5
#: The coming ISO weeks (this one included) the drift list checks for a week item.
WEEKS_AHEAD = 4

#: The index's cut (part 10), the first of :data:`CUT_ORDER`, and part 1's name for it when the last step gave
#: counted items their lines back (the module docstring).
INDEX_CUT = "index to its counts"
INDEX_NEWEST = "index to its newest lines"
#: The key sessions' cut: their first line alone, which counts them and names each with no assessment.
KEY_CUT = "key sessions to their count"
#: The cut that shortens what the second opinions still ask (:func:`opinion_lines`); second_opinion reads each whole.
OPINIONS_CUT = "second opinions to one line"
#: The cut that shortens what was looked at between two weekly reviews (:func:`look_lines`) to its count.
LOOKS_CUT = "looks between reviews to their count"
#: The cuts, in the order they are made over the budget: from the end inward, the index (part 10) first,
#: since plan_items lists it again by kind, while the goals, the phase's method and the weeks are what
#: a plan is written from. What holds now keeps its line through that cut (:func:`_always_listed`;
#: WORKLOG D154; P2 §6.3 had the index last).
CUT_ORDER = (
    INDEX_CUT,
    "changes to one line",
    LOOKS_CUT,
    "drift list to its first findings",
    OPINIONS_CUT,
    "hypotheses to one line each",
    KEY_CUT,
    "weeks to their item ids",
    "closed injuries to their ids",
    "phase method to the index",
    "goals to one line each",
)
#: The cut that shortens part 7's resolved injuries (:func:`closed_injuries`); the fallback makes it too.
CLOSED_CUT = "closed injuries to their ids"
#: The cuts that shorten plan items (a hypothesis, a week item, a resolved injury, the phase, a goal), each read
#: whole by ``plan_items``. Not the index's, whose count line names ``plan_items`` itself, nor the last changes'
#: or the drift list's: neither is an item, and no other read lists them (``plan_history`` reads one item's).
ITEM_CUTS = frozenset({"hypotheses to one line each", "weeks to their item ids", CLOSED_CUT,
                       "phase method to the index", "goals to one line each"})
#: Where an item a cut shortened is read whole, said after the cuts in part 1 when one of :data:`ITEM_CUTS` is named
#: (:func:`cut_note`).
CUT_READ = "plan_items reads each cut item whole"


def cut_note(cuts: list[str]) -> str | None:
    """Part 1's line for the cuts on the :data:`CUT_ORDER` path that changed the text (``build_brief`` passes
    those alone, the index's by what the index printed: the module docstring): each by its name, then
    :data:`CUT_READ` when one shortened items; None with none. The fallback says what it left out instead
    (:data:`LEFT_OUT`)."""
    if not cuts:
        return None
    return f"cut to fit: {', '.join(cuts)}" + (f"; {CUT_READ}" if ITEM_CUTS.intersection(cuts) else "")


#: The fallback's name in ``cut``: the parts that may be cut left out or in their cut forms, the index to its counts.
FALLBACK = "the rest to the index counts"
#: The cuts the fallback keeps the goals and the current phase in.
FALLBACK_CUTS = frozenset({"goals to one line each", "phase method to the index"})
#: The rest the fallback leaves out, then its index (:func:`_index_counts`) by the name of the cut that prints it so,
#: last, so part 1 names it by what the index printed (:func:`_left_out_said`).
_LEFT_OUT_REST = f"hypotheses, drift, last changes; {INDEX_CUT}"
#: What part 1 says whenever the fallback ran, each part by its heading: ``current phase``, since the dose part
#: still prints its ``phase`` line. The week items' role and hours stay in the block and the dose part.
LEFT_OUT = f"left out to fit: goals, current phase, week items' intent, {_LEFT_OUT_REST}"
#: The same when neither the dose part nor the block could be read (:data:`DOSE_UNREAD`,
#: :data:`BLOCK_UNREAD`): the roles and hours went too.
LEFT_OUT_UNREAD = f"left out to fit: goals, current phase, the week items (role, hours, intent), {_LEFT_OUT_REST}"
#: The same when the fallback kept the goals one line each and the current phase without its method.
_KEPT_AIMS = "goals' detail (one line each), phase method"
LEFT_OUT_KEPT_AIMS = LEFT_OUT.replace("goals, current phase", _KEPT_AIMS)
LEFT_OUT_KEPT_AIMS_UNREAD = LEFT_OUT_UNREAD.replace("goals, current phase", _KEPT_AIMS)
#: The dose part's one line when its read raised: the rest of the brief stands.
DOSE_UNREAD = "the training dose could not be read here; plan_audit reads these weeks"
#: Part 7's first heading: the athlete's own week (:func:`their_week`), then their limits (:func:`their_limits`). It
#: says once what the week's minutes are.
OWN_WEEK_HEADING = "the athlete's own week and limits (minutes: the most a day holds)"
#: The most characters that week's lines take, the ones left out counted on one more. A schedule was written as rules
#: before it had a kind of its own, and four of the peak day's 38 rules took 1,442: this, its heading and the days
#: outside it at their most (``test_brief``; 2026-12-31).
OWN_WEEK_CHARS = 1_000
#: Part 7's second heading: the rules in force, the open episodes, and the injuries closed (:func:`closed_injuries`).
STANDING_HEADING = "rules in force (review standing unless said) and episodes"
#: Part 7's third heading: how the athlete wants things done, and what they have to train with
#: (:func:`their_preferences_and_equipment`).
OWN_PROFILE_HEADING = "the athlete's own preferences and equipment"
#: The most characters those lines take, the ones left out counted on one more. They and the limits were written as
#: rules before they had a kind of their own, and stand for ten of the peak day's 38 (``test_brief``; 2027-01-01).
OWN_PROFILE_CHARS = 1_500
#: How many days a resolved injury stays in part 7 line by line after ``closed_on``, its last day with symptoms
#: (included): the year most running-injury studies ask about as "previous injury"; a convention, since no study
#: tested the cut-off (E-S228; WORKLOG D242).
CLOSED_INJURY_DAYS = 365
#: The most resolved injuries part 7 names in the year, and before it; the rest are counted.
CLOSED_SHOWN = 3
#: Part 3's heading. Not "block", the authoring contract's word for a set of a session's structure.
WEEKS_HEADING = "weeks back and ahead"
#: Part 3's one line when its read raised.
BLOCK_UNREAD = "the weeks back and ahead could not be read here; plan_week and query_training_data read them"
#: The heading of the key sessions done and their assessments.
KEY_HEADING = "key sessions done"
#: That part's one line when its read raised.
KEY_UNREAD = "could not be read here; week_review reads them"


class MeasureReader(Protocol):
    """``traen.analytics.plan_measures.print_measure``: one measure printed for a day."""

    def __call__(self, session: Session, ref, *, on: dt.date, items=None) -> BaseModel: ...


class PartReader(Protocol):
    """An injected part's lines for a day: ``traen.coach.dose.brief_dose`` (the dose part) or
    ``traen.coach.block.brief_block`` (the block)."""

    def __call__(self, session: Session, *, today: dt.date) -> list[str]: ...


class Brief(BaseModel):
    """The brief as plain text. ``fixed_chars`` is the never-cut part's size as printed (parts 1 to 4 and 7 and
    the key sessions' first line, with the blank lines between); ``cut`` names each cut made to fit
    ``max_chars``, in order, one with nothing to shorten too, where part 1 names those that changed the text
    (:func:`cut_note`) or what the fallback left out (:data:`LEFT_OUT`); ``stamp`` is the athlete's item
    revision count and ``inputs`` their input mark (``traen.interactions.input_log.input_mark``), both read in
    the same transaction before any part: what the brief token signs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str
    chars: int
    fixed_chars: int
    over_budget: bool
    cut: list[str]
    stamp: int
    inputs: int


# ── the store as the brief reads it ──────────────────────────────────────────


class _Item:
    """One stored item: its row's columns and its parsed content."""

    __slots__ = ("id", "kind", "status", "is_open", "due_on", "created_at", "updated_at", "item")

    def __init__(self, row: PlanItem, item: ItemFormat) -> None:
        self.id, self.kind, self.status, self.is_open = row.id, row.kind, row.status, row.is_open
        self.due_on, self.created_at, self.updated_at = row.due_on, row.created_at, row.updated_at
        self.item = item


class _Context:
    """What every part reads: the session, the day, the items, each item's latest stamp, the
    injected printer, and the ids already shown (the index lists the rest)."""

    def __init__(self, session: Session, today: dt.date, measure_reader: MeasureReader) -> None:
        self.session, self.today, self.measure_reader = session, today, measure_reader
        self.source = StoredItems(session)
        self.items: dict[str, _Item] = {}
        #: Stored items whose content no longer parses as their kind's format (or is no JSON object):
        #: the open ones named in part 1, the closed ones counted. A retired kind's rows are history,
        #: not unreadable: they are not read (``RETIRED_KINDS``).
        self.unreadable: list[str] = []
        self.unreadable_closed = 0
        rows = select(PlanItem).where(PlanItem.kind.not_in(list(RETIRED_KINDS))).order_by(PlanItem.id)
        for row in session.execute(rows).scalars():
            try:
                item = parse_item({**row.content, "id": row.id, "kind": row.kind, "status": row.status})
            except (ValidationError, TypeError):
                if row.is_open:
                    self.unreadable.append(row.id)
                else:
                    self.unreadable_closed += 1
                continue
            self.items[row.id] = _Item(row, item)
        #: The open items' latest stamps: only an open item's measures print (the goals, the hypotheses, the drift).
        self.stamps = latest_stamps(session, [i.id for i in self.items.values() if i.is_open])
        #: Every stamp of the open ongoing goals: where each began.
        self.goal_stamps = goal_stamps(
            session, [i.id for i in self.of_kind("goal", open_only=True) if i.item.ongoing and i.item.measures])
        #: Every revision of the open entries of the athlete's own profile: since when each says what it says.
        self.profile_versions = item_versions(session, [i.id for i in self.of_kind("profile", open_only=True)])
        self.shown: set[str] = set()
        self._printed: dict[str, dict] = {}
        phase = phase_holding((i.item for i in self.of_kind("phase", open_only=True)), today)
        self.current_phase: _Item | None = None if phase is None else self.items[phase.id]

    def of_kind(self, kind: str, *, open_only: bool = False) -> list[_Item]:
        return [i for i in self.items.values() if i.kind == kind and (i.is_open or not open_only)]

    def now(self, ref) -> dict:
        """``ref`` printed for today, once per brief."""
        key = ref.model_dump_json()
        if key not in self._printed:
            self._printed[key] = self.measure_reader(
                self.session, ref, on=self.today, items=self.source).model_dump(mode="json")
        return self._printed[key]


# ── rendering ────────────────────────────────────────────────────────────────


def _one_line(text: object) -> str:
    return " ".join(str(text).split())


def _clip(line: str, limit: int = LINE_MAX) -> str:
    return line if len(line) <= limit else line[: limit - 1] + "…"


def _text(label: str, text: str | None) -> str | None:
    """A labelled text, whole; every kind of line break in it is kept and indented, so no stored text
    starts a line as a header or an item's does."""
    if text is None:
        return None
    return f"{label}: " + "\n  ".join(text.strip().splitlines())


def _day(value: object) -> str:
    return value.isoformat() if isinstance(value, dt.date) else str(value)


def _stated(day: object) -> str:
    """A day that may be unknown (``said_on``, ``closed_on``): as written, or "date not stated",
    never another day in its place (E-S106)."""
    return "date not stated" if day == NOT_STATED else _day(day)


def _label(entry: _Item) -> str:
    """An item's short handle: its title, else the text that names it."""
    item = entry.item
    for name in ("title", "question", "claim", "site", "quote"):
        value = getattr(item, name, None)
        if isinstance(value, str):
            return _one_line(value)
    if entry.kind == "week":
        return f"{item.week} {item.role}"
    if entry.kind == "review":
        return f"review of {item.about} on {item.on.isoformat()}"
    if entry.kind == "schedule":  # the one with no title: their time each weekday
        return "time each day"
    return entry.kind


def _sports(value: object) -> str:
    return ",".join(value) if isinstance(value, list) else str(value)


def _measure_name(ref: dict) -> str:
    if ref["measure"] == "weekly_sessions":
        return f"weekly_sessions {ref['sport']}, at least {ref['at_least']} {ref['per']}s a week"
    args = [str(v) for k, v in ref.items() if k != "measure"]
    return _one_line(ref["measure"] + (f" {' '.join(args)}" if args else ""))


def _threshold_text(value: dict) -> str:
    if not value.get("available") or value.get("value") is None:
        return f"{value.get('standing', 'unsupported')}, no value"
    shown = f"{value.get('display_value')} {value.get('display_unit') or ''}".strip()
    source = " ".join(str(v) for v in (value.get("source_type"), value.get("source_date")) if v)
    return f"{shown} ({source}; {value.get('standing')})"


_QUIET = frozenset({"available", "missing", "measure", "label", "source", "planned_load_label", "anchor"})


def _flat(value: object, prefix: str = "") -> list[str]:
    out: list[str] = []
    if isinstance(value, dict):
        for key, sub in value.items():
            if key in _QUIET or sub in (None, [], {}):
                continue
            out += _flat(sub, f"{prefix}{key} " if not isinstance(sub, dict | list) else f"{prefix}{key}.")
    elif isinstance(value, list):
        out.append(f"{prefix.rstrip('.')} ×{len(value)}")
    else:
        out.append(f"{prefix}{value}")
    return out


def _value_text(value: dict | None, start: Began | None = None, *, short: bool = False) -> str:
    """One printed measure, short and on one line (a printed prompt or key is stored text): what it
    stands at, or why it cannot be printed. ``start``: a measure that counts weeks or logged days, over those
    since a goal began alone; ``short``, without each week and day."""
    return _one_line(_value_words(value, start, short=short))


#: The latest answers a check-in measure names.
ANSWERS_SHOWN = 7


def _answers_text(value: dict) -> str:
    """A check-in measure's latest answers as figures (``store.answer_figure``): the athlete's words never print."""
    from traen.interactions.store import answer_figure

    answers = value.get("answers") or []
    said = ", ".join(f"{a['answer_date'][5:]} {answer_figure(value.get('kind') or '', a['value']) or 'text'}"
                     for a in answers[-ANSWERS_SHOWN:])
    latest = f", latest {said}" if said else ""
    parts = [f"{len(answers)} answers {value['first_day']} to {value['last_day']}{latest}"]
    if value.get("days_without_answer"):
        parts.append(f"{value['days_without_answer']} asked days without one")
    return "; ".join(parts)


def _value_words(value: dict | None, start: Began | None = None, *, short: bool = False) -> str:
    if value is None:
        return "not stamped"
    if not value.get("available") and value.get("measure") != "w_per_kg":
        return f"not available: {value.get('missing')}"
    if value.get("measure") == "threshold":
        return _threshold_text(value)
    if value.get("measure") == "weekly_sessions":
        return weekly_text(value, start, short=short)
    if value.get("measure") == "exercise_best":
        return exercise_text(value, start, short=short)
    if value.get("measure") == "checkin_answers":
        return _answers_text(value)
    if value.get("measure") == "w_per_kg":
        weight = value.get("weight") or {}
        ratio = w_per_kg_text(value["w_per_kg"]) if value.get("w_per_kg") is not None else "no ratio"
        # With no mean weight the printer says what is missing (``print_w_per_kg``).
        weighed = (f"weight {weight['mean_kg']} kg n {weight.get('n', 0)}" if weight.get("mean_kg") is not None
                   else value.get("missing") or "no weight")
        return f"{ratio} · {value.get('anchor')} {_threshold_text(value.get('threshold') or {})} · {weighed}"
    return _clip("; ".join(_flat(value)), 240)


def _then(entry: _Item, ctx: _Context, ref: dict) -> tuple[dict | None, str | None]:
    """The value ``ref`` held in the item's latest stamp, and that stamp's day."""
    stamp = ctx.stamps.get(entry.id)
    if stamp is None:
        return None, None
    for pair in stamp.get("values", []):
        if pair.get("ref") == ref:
            return pair.get("value"), stamp.get("athlete_today")
    return None, stamp.get("athlete_today")


def _measure_lines(entry: _Item, ctx: _Context, measures: Iterable) -> list[str]:
    lines: list[str] = []
    for model in measures:
        ref = model.model_dump(mode="json", exclude_none=True)
        then, on = _then(entry, ctx, ref)
        if entry.item.after_the_fact:
            then_text = "recorded after the fact: no stamp"
        else:
            then_text = f"{_value_text(then)}" + (f" ({on})" if on else "")
        lines.append(f"  {_measure_name(ref)}: then {then_text} · now {_value_text(ctx.now(model))}")
    return lines


def _progress_lines(entry: _Item, ctx: _Context, measures: Iterable) -> list[str]:
    """An ongoing goal's measures: each where the goal began (its first stamp of the same measure and arguments),
    at its last write and now. What counts weeks or logged days counts those since it began, and a value whose
    evidence is no newer than that says so instead of standing for a change (E-S322)."""
    lines: list[str] = []
    for model in measures:
        ref = model.model_dump(mode="json", exclude_none=True)
        start = began(ctx.goal_stamps.get(entry.id, []), ref)
        if start is None:  # an item no stamp was cut for since the measure was added
            lines.append(f"  {_measure_name(ref)}: not stamped · now {_value_text(ctx.now(model))}")
            continue
        parts = [f"began with nothing to print ({start.day.isoformat()})" if start.value is None else
                 f"began {_value_text(start.value, short=True)} ({start.value_day.isoformat()})"]
        then, on = _then(entry, ctx, ref)
        if then is not None and on != start.since.isoformat():
            parts.append(f"last write {_since_began(then, start, short=True)} ({on})")
        parts.append(f"now {_since_began(ctx.now(model), start)}")
        lines.append(f"  {_measure_name(ref)}: {' · '.join(parts)}")
    return lines or ["  no measure named"]


def _since_began(value: dict, start: Began, *, short: bool = False) -> str:
    """A value over the time since the goal began. One that rests on evidence from before it says so; a best says that
    none since was better, since newer efforts may exist."""
    if nothing_newer(value, start):
        from_day = evidence_day(value).isoformat()
        return (f"none better since the beginning (the best is from {from_day})" if best_alone(value) else
                f"nothing newer than the beginning (its evidence is from {from_day})")
    said = _value_text(value, start, short=short)
    first = window_from(value, start) if best_alone(value) and value.get("available") else None
    return f"the best from {first.isoformat()}, not of the whole time since: {said}" if first else said


# ── parts 2 and 3: the training dose and the block ──────────────────────────


def read_part(session: Session, today: dt.date, reader: PartReader, *, name: str, unread: str) -> list[str]:
    """An injected part (``name``): what ``reader`` prints for ``today``, in a savepoint, so a read
    that raises (a database error too) leaves the brief's transaction usable and the part one line,
    ``unread``. Logged by the exception's type alone: its text can quote a stored title."""
    try:
        with session.begin_nested():
            return reader(session, today=today)
    except Exception as exc:  # noqa: BLE001 — the brief stands without the part
        logger.warning("plan_brief part read failed", part=name, error_type=type(exc).__name__)
        return [unread]


# ── part 4: due and waiting ──────────────────────────────────────────────────


def _goal_due(goal: ItemFormat) -> str:
    return "goal review" if goal.ongoing else "goal"


def due_lines(ctx: _Context) -> list[str]:
    """Every open item due on or before today (a rule's ``review_on``, a hypothesis's ``check_on``, an
    episode's ``next_check_on``, an event's date, an ongoing goal's ``review_on``) and every open ask (who
    it ``waits_on``, the ``hypotheses`` it tests): one line each, oldest first, the undated asks last. The
    check-ins follow them (:func:`check_in_lines`)."""
    dated: list[tuple[dt.date, str, str]] = []
    undated: list[tuple[dt.datetime, str, str]] = []
    for entry in ctx.items.values():
        item = entry.item
        if not entry.is_open:
            continue
        if entry.kind == "ask":
            line = f"{entry.id} ask · waits on {item.waits_on}"
            if item.hypotheses:
                line += f" · tests {', '.join(item.hypotheses)}"
            line += f" · {_one_line(item.question)}"
            if item.due_on is not None:
                dated.append((item.due_on, entry.id, f"{item.due_on.isoformat()} {line}"))
            else:
                undated.append((entry.created_at, entry.id, line))
            ctx.shown.add(entry.id)
            continue
        if entry.due_on is None or entry.due_on > ctx.today:
            continue
        # The day a line shows is the item's own: the column ``due_on`` is derived from it.
        day, what = {
            "rule": lambda i: (i.review_on, "rule review"),
            "hypothesis": lambda i: (i.check_on, "hypothesis check"),
            "episode": lambda i: (i.next_check_on, "episode next check"),
            "goal": lambda i: (entry.due_on, _goal_due(i)),
        }.get(entry.kind, lambda i: (entry.due_on, entry.kind))(item)
        line = f"{_day(day)} {entry.id} {what}"
        # A rule or an episode part 7 prints whole is named by its id alone; any other by its title.
        if not (entry.kind == "episode" or (entry.kind == "rule" and _rule_in_full(ctx, item))):
            line += f" · {_label(entry)}"
        dated.append((entry.due_on, entry.id, line))
        ctx.shown.add(entry.id)
    lines = [_clip(line) for _, _, line in sorted(dated)]
    lines += [_clip(line) for _, _, line in sorted(undated)]
    return lines


#: The most points the second opinions' part lists, a line each.
OPINION_LINES = 6


def opinion_lines(ctx: _Context) -> list[str]:
    """What a second opinion still asks of the coach (``traen.plan.opinions``): one line that counts it, then the points
    nobody answered, a line per opinion, and for each point the plan did not take whole, what the reader said to watch
    for and by when. Nothing when nothing is asked."""
    unanswered, watches = opinions.still_open(ctx.session, ctx.today)
    if not unanswered and not watches:
        return []
    lines = [f"{o.opinion_id} on the {o.decision} from {o.starts_on.isoformat()} · "
             f"no answer to point {', '.join(map(str, o.points))}" for o in unanswered]
    lines += [f"by {w.by.isoformat()} {w.opinion_id} point {w.point}, {w.did} · watch for: {_one_line(w.watch)}"
              for w in watches]
    counted = f"{sum(len(o.points) for o in unanswered)} points without an answer, {len(watches)} to watch"
    return [f"{counted}; second_opinion(id) returns each whole",
            *(_clip(line, 2 * LINE_MAX) for line in lines[:OPINION_LINES])]


#: The most looks the part lists, a line each.
LOOK_LINES = 5
_CAME_OF_IT = {"asked": "asked the athlete something", "stopped": "stopped by the athlete"}
#: The two kinds a wake-up of the coach's own is looked at as (``traen.coach.events.WAKE_KINDS``) are one to a reader.
_WOKEN = {"promise": "wake-up", "wake_up": "wake-up"}


def look_lines(ctx: _Context) -> list[str]:
    """What the coach in the app looked at between two weekly reviews (``traen.plan.looks``): one line that counts it,
    then a line per look, newest first, with what happened by kind and id, and what came of it."""
    looked = looks.lately(ctx.session, ctx.today)
    if not looked:
        return []
    changed = sum(bool(one.changes) for one in looked)
    head = (f"{len(looked)} in the last {looks.SHOWN_FOR.days} days by the coach in the app, {changed} changed the "
            "plan; what is named here has been looked at, and one that asked waits for the athlete's answer")
    return [head, *(_clip(
        f"{one.day.isoformat()} · "
        f"{', '.join(f'{_WOKEN.get(kind, kind)} {ref}' for kind, ref in one.events)} · "
        + (f"changed {one.changes}" if one.changes else _CAME_OF_IT.get(one.outcome, "no change")))
        for one in looked[:LOOK_LINES])]


#: The days of answers a check-in's line carries: today and the six days before it, as the prior-week item
#: E-S222 rests on; the length itself a heuristic.
CHECK_IN_DAYS = 7
#: The fallback's last resort for part 4's check-ins, named in ``cut`` when made (:func:`build_brief`).
CHECK_INS_CUT = "check-ins to one line"


class CheckInLines(NamedTuple):
    """Part 4's check-ins: ``lines`` whole, one a check-in, and ``cut``, the one line they are cut to."""

    lines: list[str]
    cut: list[str]


def check_in_lines(ctx: _Context) -> CheckInLines:
    """One line per active check-in (``store.active_check_ins``), oldest first: its id, the session days it
    is asked on when it is not asked daily (``schedule.on_session_label``) or ``not on Today`` for one asked on
    no day (``schedule.NOT_ON_TODAY``, ``schedule.describe``'s words: an older one-off, whose days without an
    answer are not days skipped), ``no answer today`` when Today asks it today and it has none
    (``store.due_check_ins``, the schedule's rule: a session check-in on a day without its session is not
    unanswered), its answers of the last :data:`CHECK_IN_DAYS` days, each dated ``MM-DD`` and oldest first, then
    the prompt, the line clipped to ``LINE_MAX``. A 0-10 score and yes/no print as stored, any other answer as ``text``
    (``store.answer_figure``): the athlete's words never print. A day with no answer is left out, never
    filled, and no answer is summed or averaged with another, of its check-in or another (E-S26, E-S222:
    a total hides what a single item shows). Cut, they are one line: how many are active and the
    ids with no answer today. It names no tool: the skill's description, in every conversation, names
    ``list_interactions`` as the read before planning, and at the size fixtures at their largest the
    pointer did not fit (WORKLOG D236)."""
    from traen.interactions import schedule, store

    active = store.active_check_ins(ctx.session, ctx.today)
    if not active:
        return CheckInLines([], [])
    waiting = [q.id for q, answer in store.due_check_ins(ctx.session, ctx.today) if answer is None]
    first = ctx.today - dt.timedelta(days=CHECK_IN_DAYS - 1)
    answers = store.answers_between(ctx.session, [q.id for q in active], first, ctx.today)
    lines = []
    for question in active:
        on = schedule.on_session_label(question)
        asked = f" on {on} days" if on else ""
        if schedule.asked_on(question) == "not_asked":
            asked = f" {schedule.NOT_ON_TODAY}"
        said = ", ".join(f"{day.strftime('%m-%d')} {store.answer_figure(question.kind, value) or 'text'}"
                         for day, value in answers.get(question.id, []))
        parts = [f"{question.id} check-in{asked}"]
        if question.id in waiting:
            parts.append("no answer today")
        parts += [f"last {CHECK_IN_DAYS} days: {said or 'none'}", _one_line(question.prompt)]
        lines.append(_clip(" · ".join(parts)))
    cut = f"{len(active)} check-in{'s' if len(active) > 1 else ''} cut to fit"
    if waiting:
        cut += f"; no answer today: {', '.join(waiting)}"
    return CheckInLines(lines, [cut])


# ── part 5: goals ────────────────────────────────────────────────────────────


def goals(ctx: _Context, *, short: bool = False) -> list[str]:
    """Every planned goal, the events by ``priority`` then day (``on``), then the ongoing ones by ``review_on``: its
    header (``goal_type`` for an ongoing one), its texts, an event's ``target_time_s`` as a clock time ("target: not
    stated" left out beside one) and what its coach develops for it (``supports``), then each of its ``measures``: an
    event's then (its latest stamp) and now, an ongoing goal's since it began (:func:`_progress_lines`). ``short``:
    one line per goal."""
    lines: list[str] = []
    planned = ctx.of_kind("goal", open_only=True)
    events = sorted((e for e in planned if not e.item.ongoing), key=lambda e: (e.item.priority, e.item.on, e.id))
    ongoing = sorted((e for e in planned if e.item.ongoing), key=lambda e: (e.item.review_on, e.id))
    for entry in events + ongoing:
        goal = entry.item
        header = (f"{entry.id} goal {goal.goal_type} · review {goal.review_on.isoformat()} · {_one_line(goal.title)}"
                  if goal.ongoing else
                  f"{entry.id} goal {goal.priority} · {goal.on.isoformat()} · {_one_line(goal.title)}")
        ctx.shown.add(entry.id)
        if short:
            lines.append(_clip(header))
            continue
        lines.append(header)
        time = clock_text(goal.target_time_s, hours=True) if goal.target_time_s is not None else None
        target = goal.target if time is None or goal.target != NOT_STATED else None
        supports = [_text("supports", f"{_one_line(s.capability)}: {s.why}") for s in goal.supports]
        lines += [t for t in (_text("target", target), _text("target time", time), *supports, _text("role", goal.role),
                              _text("course", goal.course), _text("sources", goal.sources)) if t is not None]
        lines += (_progress_lines if goal.ongoing else _measure_lines)(entry, ctx, goal.measures)
    return lines


# ── part 6: the current phase ────────────────────────────────────────────────


def current_phase(ctx: _Context, *, method: bool = True) -> list[str]:
    """The phase whose ``starts_on`` … ``ends_on`` holds today, whole (its ``method`` per sport unless
    cut)."""
    entry = ctx.current_phase
    if entry is None:
        return ["no phase holds today"]
    phase = entry.item
    lines = [f"{entry.id} phase · {phase.starts_on.isoformat()} to {phase.ends_on.isoformat()} · "
             f"{_one_line(phase.title)}"]
    lines += [t for t in (_text("purpose", phase.purpose), _text("rhythm", phase.rhythm),
                          _text("fuelling", phase.fuelling), _text("tests", phase.planned_tests)) if t is not None]
    if method:
        lines += [_text(f"method {sport}", text) for sport, text in phase.method.items()]
    else:
        lines.append(f"method: not printed here (cut to fit); {len(phase.method)} sports in {entry.id}")
    ctx.shown.add(entry.id)
    return lines


# ── part 7: what the athlete set up, rules in force, episodes ────────────────


def _day_time(minutes: int | None) -> str:
    return "not stated" if minutes is None else f"{minutes} min" if minutes else "no time"


def their_week(ctx: _Context) -> list[str]:
    """What the athlete can do when, as they said it (their ``schedule`` items), a line each: the most each weekday
    holds (``time``; "not stated" where they have not said, so a silence never reads as no limit), each session tied to
    a weekday from Monday on (``fixed``), then each stretch of days by its first day, with the sports it closes and what
    it says of the time (``dates``), one with no day set yet in their words and last. One that ended before this week's
    Monday is history (:func:`_expired`). A stretch that begins after the next week is cut to :data:`LINE_MAX`, and the
    lines end at :data:`OWN_WEEK_CHARS`, the rest counted: the nearest come first."""
    entries = sorted((e for e in ctx.of_kind("schedule", open_only=True) if not _expired(ctx, e)),
                     key=lambda e: in_order(e.item))
    stated = bool(entries) and entries[0].item.schedule_type == "time"
    lines = [] if stated else ["each day: not stated"]
    room = OWN_WEEK_CHARS
    for n, entry in enumerate(entries):
        week = entry.item
        if week.schedule_type == "time":
            held = {code: week.day_minutes.get(code) for code in WEEKDAY_CODES}
            parts = [f"each day: {week_text(held, _day_time)}"]
        elif week.schedule_type == "fixed":
            parts = [f"every {WEEKDAY_ABBRS[WEEKDAY_INDEX[week.weekday]]}: {_one_line(week.title)}",
                     f"{week.sport} {week.minutes} min" + (", coached" if week.coached else "")]
        else:
            days = (f"no day set, {_one_line(week.when)}" if week.starts_on is None else
                    f"{week.starts_on.isoformat()} to {week.ends_on.isoformat() if week.ends_on else 'open'}")
            parts = [f"{days}: {_one_line(week.title)}"]
            if week.sports_closed:
                parts.append(f"closed: {', '.join(week.sports_closed)}")
            if week.minutes == USUAL_TIME:
                parts.append("time as usual")
            elif week.minutes is not None:
                parts.append(f"{week.minutes} min a day" if week.minutes else "no time")
            elif not week.sports_closed:  # one that only closes a sport says nothing of the time
                parts.append("time not stated")
        line = " · ".join([f"{entry.id} {parts[0]}", *parts[1:], *([_one_line(week.note)] if week.note else [])])
        if not _holds_these_weeks(ctx, entry) or len(line) >= room:
            line = _clip(line)
        if len(line) >= room:
            lines.append(f"{len(entries) - n} more: plan_items, kind schedule")
            break
        room -= len(line) + 1
        lines.append(line)
        ctx.shown.add(entry.id)
    return lines


#: Each type of the athlete's own profile as the line for what is not stated names it.
_PROFILE_NAMES = {"limit": "limits", "preference": "preferences", "equipment": "equipment"}


def _profile_lines(ctx: _Context, *types: str, room: int | None = None) -> list[str]:
    """The athlete's own ``profile`` entries of ``types``, a line each in the order the Profile lists them
    (``profile_own.in_order``): its type, the day it was written as it stands (``profile_own.written``: when these words
    were first written here, E-S127; their age is no reason to ask about them again, E-S344), what it says and its
    note, whole. Past ``room`` the rest are counted. Then the types they have said nothing of, so a silence never reads
    as no limit and no equipment (E-S26, E-S346)."""
    entries = sorted((e for e in ctx.of_kind("profile", open_only=True) if e.item.profile_type in types),
                     key=lambda e: profile_own.in_order(e.item, e.created_at))
    lines: list[str] = []
    for n, entry in enumerate(entries):
        said, versions = entry.item, ctx.profile_versions.get(entry.id)
        day = athlete_day(profile_own.written(versions) if versions else entry.created_at)
        line = (f"{entry.id} {said.profile_type}, written {day.isoformat()}: {_one_line(said.title)}"
                + (f" · {_one_line(said.note)}" if said.note else ""))
        if room is not None:
            if len(line) >= room:
                lines.append(f"{len(entries) - n} more: plan_items, kind profile")
                break
            room -= len(line) + 1
        lines.append(line)
        ctx.shown.add(entry.id)
    stated = {entry.item.profile_type for entry in entries}
    silent = [_PROFILE_NAMES[name] for name in types if name not in stated]
    return lines + ([f"not stated: {', '.join(silent)}"] if silent else [])


def their_limits(ctx: _Context) -> list[str]:
    """Every limit of the athlete's own, whole: one bounds the plan as a rule in force does, so none is ever counted."""
    return _profile_lines(ctx, "limit")


def their_preferences_and_equipment(ctx: _Context) -> list[str]:
    """How the athlete wants things done, then what they have to train with, within :data:`OWN_PROFILE_CHARS`."""
    return _profile_lines(ctx, "preference", "equipment", room=OWN_PROFILE_CHARS)


def _holds_these_weeks(ctx: _Context, entry: _Item) -> bool:
    """Whether an entry of the athlete's own week holds over this ISO week or the next: every one but a stretch of days
    that lies outside them, or has no day set."""
    item = entry.item
    return item.schedule_type != "dates" or (item.starts_on is not None and _over_these_weeks(ctx, item))


def _rule_in_full(ctx: _Context, rule) -> bool:
    """Whether part 7 prints this rule whole: unless it is tied to a phase that is not current."""
    current = ctx.current_phase.id if ctx.current_phase is not None else None
    return rule.phase is None or rule.phase == current


def rules_in_force(ctx: _Context) -> list[str]:
    """Every rule in force, whole: a header (id, ``rule_class``, ``set_by``, ``sports``, its review day unless
    that is "standing", which the part's heading says once, title, its ``episode`` and ``phase`` when set),
    then each text on its own line. A rule tied to a ``phase`` that is not current is left to the index, never
    because of its class."""
    lines: list[str] = []
    for entry in sorted(ctx.of_kind("rule", open_only=True), key=lambda e: e.id):
        rule = entry.item
        if not _rule_in_full(ctx, rule):
            continue
        review = "" if rule.review_on == "standing" else f"review {_day(rule.review_on)} · "
        header = (f"{entry.id} {rule.rule_class} · {rule.set_by} · {_sports(rule.sports)} · {review}"
                  f"{_one_line(rule.title)}")
        if rule.episode is not None:
            header += f" · episode {rule.episode}"
        if rule.phase is not None:
            header += f" · phase {rule.phase}"
        lines.append(header)
        lines += [t for t in (
            _text("limit", rule.limit), _text("why", rule.reason), _text("lifts", rule.lifts_when),
            _text("protects", rule.protects), _text("if no report", rule.missing_report),
        ) if t is not None]
        ctx.shown.add(entry.id)
    return lines


def open_episodes(ctx: _Context) -> list[str]:
    """Every open episode, whole: its ``episode_type``, site, ``onset``, next check (``check``), status and the
    fact it rests on, its ``closed_on`` when stated, then its current state."""
    lines: list[str] = []
    for entry in sorted(ctx.of_kind("episode", open_only=True), key=lambda e: e.id):
        episode = entry.item
        onset = _one_line(_day(episode.onset))
        header = (f"{entry.id} {episode.episode_type} · {_one_line(episode.site)} · onset {onset} · "
                  f"check {_day(episode.next_check_on)} · {entry.status} · fact {episode.rests_on}")
        if episode.closed_on is not None:
            header += f" · closed {_stated(episode.closed_on)}"
        lines += [header, _text("state", episode.current_state)]
        ctx.shown.add(entry.id)
    return lines


def _closed_day(entry: _Item) -> dt.date:
    """A resolved injury's day: its ``closed_on``, or, closed "not stated", the athlete's day it was last written
    (a later edit to the resolved item moves that day; the revisions are not read for the one that resolved it)."""
    closed = entry.item.closed_on
    return closed if isinstance(closed, dt.date) else athlete_day(entry.updated_at)


def _run_days(ctx: _Context, first: dt.date) -> list[tuple[dt.date, float]]:
    """Each run recorded on the athlete's days ``first`` … today, its day and minutes, oldest first: every
    recording of sport run is one run, as the weeks' ``runs`` column counts them (``coach.block``)."""
    from traen.analytics.activity_history import activities_between
    from traen.enums import SportType
    from traen.timezone import athlete_zone, utc_bounds_for_local_days

    zone = athlete_zone()
    return [(athlete_day(a.started_at, zone), float(a.duration_minutes or 0)) for a in activities_between(
        ctx.session, *utc_bounds_for_local_days(first, ctx.today, zone), sports=[SportType.RUN])]


def _since(runs: list[tuple[dt.date, float]], closed: dt.date, today: dt.date) -> str:
    """The running after ``closed``, a day with symptoms: from the next athlete day to today."""
    after = [(day, minutes) for day, minutes in runs if day > closed]
    if not after:
        return "since: no run"
    return (f"since: {_runs(len(after))}, first {after[0][0].isoformat()}, longest "
            f"{max(m for _, m in after):.0f} min, last {(today - after[-1][0]).days}d ago")


def _runs(n: int) -> str:
    return f"{n} run{'' if n == 1 else 's'}"


def closed_injuries(ctx: _Context, *, short: bool = False) -> list[str]:
    """The injuries resolved in the year to today (WORKLOG D242, E-S228, E-S229), newest first: those whose
    ``closed_on`` is within :data:`CLOSED_INJURY_DAYS` days before today, both ends included, each on one line
    with its site, ``onset``, closing day, the runs during it when ``onset`` is a date, and the running since
    (:func:`_since`: count, first, longest and last run after ``closed_on``, the last day with symptoms); at most
    :data:`CLOSED_SHOWN`, the rest counted. One closed "not stated" and last written in the year says so, with
    that day (:func:`_closed_day`), and no running (E-S106). Then the earlier resolved injuries on one line, by
    id, site and closing day, at most :data:`CLOSED_SHOWN`, the rest counted. Cut (``short``, the cut "closed
    injuries to their ids"), a line keeps its id, site and closing day, and the earlier ones are a count. A
    withdrawn episode and an illness never print here."""
    closed = sorted((e for e in ctx.of_kind("episode") if e.status == "resolved" and e.item.episode_type == "injury"),
                    key=lambda e: (_closed_day(e), e.id), reverse=True)
    if not closed:
        return []
    start = ctx.today - dt.timedelta(days=CLOSED_INJURY_DAYS)
    recent = [e for e in closed if _closed_day(e) >= start]
    earlier = [e for e in closed if _closed_day(e) < start]
    shown = recent[:CLOSED_SHOWN]
    dated = [e.item for e in shown if isinstance(e.item.closed_on, dt.date)]
    firsts = [d for ep in dated for d in (ep.onset, ep.closed_on) if isinstance(d, dt.date)]
    runs = _run_days(ctx, min(firsts)) if firsts and not short else []
    lines: list[str] = []
    for entry in shown:
        episode = entry.item
        head = f"{entry.id} injury · {_one_line(episode.site)}"
        if not short:
            head += f" · onset {_one_line(_day(episode.onset))}"
        if not isinstance(episode.closed_on, dt.date):
            lines.append(f"{head} · closed, date not stated, written {_closed_day(entry).isoformat()}")
        elif short:
            lines.append(f"{head} · closed {episode.closed_on.isoformat()}")
        else:
            during = (f" · {_runs(sum(episode.onset <= day <= episode.closed_on for day, _ in runs))} in it"
                      if isinstance(episode.onset, dt.date) else "")
            lines.append(f"{head} · closed {episode.closed_on.isoformat()}{during} · "
                         f"{_since(runs, episode.closed_on, ctx.today)}")
    if len(recent) > CLOSED_SHOWN:
        more = len(recent) - CLOSED_SHOWN
        lines.append(f"{more} more {'injury' if more == 1 else 'injuries'} closed in the year: plan_items")
    if earlier and short:
        lines.append(f"{len(earlier)} {'injury' if len(earlier) == 1 else 'injuries'} closed earlier: plan_items")
    elif earlier:
        named = ", ".join(f"{e.id} {_one_line(e.item.site)} {_stated(e.item.closed_on)}"
                          for e in earlier[:CLOSED_SHOWN])
        lines.append(f"injuries closed earlier: {named}"
                     + (f" +{len(earlier) - CLOSED_SHOWN}" if len(earlier) > CLOSED_SHOWN else ""))
    return lines


# ── part 8: this week and the next ───────────────────────────────────────────


def weeks_now_and_next(ctx: _Context, *, whole: bool = True) -> list[str]:
    """This ISO week and the next: each ``week`` item's id, or "no week item"; unless cut (``whole``
    false), its intent and then every standing fact whose ``window`` (``starts_on`` … ``ends_on``, its
    ``sports_closed``) overlaps either week. The week items' role and hours are the block's and the
    dose part's, and the weeks' numbers theirs alone, so none is printed here (WORKLOG D225)."""
    this_week = iso_week_of(ctx.today)
    next_week = iso_week_of(ctx.today + dt.timedelta(days=7))
    week_items = {e.item.week: e for e in ctx.of_kind("week", open_only=True)}
    lines: list[str] = []
    for name, iso_week in (("this week", this_week), ("next week", next_week)):
        entry = week_items.get(iso_week)
        if entry is None:
            lines.append(f"{iso_week} {name}: no week item")
            continue
        lines.append(f"{iso_week} {name}: {entry.id}")
        if whole:
            lines.append(_text("intent", entry.item.intent))
        ctx.shown.add(entry.id)
    if whole:
        # An undated fact sorts last: it is neither the newest nor the oldest.
        for entry in sorted(ctx.of_kind("fact", open_only=True), key=lambda e: (e.item.said_on == NOT_STATED, e.id)):
            window = entry.item.window
            if window is None:
                continue
            if _over_these_weeks(ctx, window):
                closed = ", ".join(window.sports_closed) or "none"
                span = f"{window.starts_on.isoformat()} to {window.ends_on.isoformat() if window.ends_on else 'open'}"
                lines.append(f"  window {span}, closed: {closed} · " + facts_in_window(ctx, [entry])[0])
    return lines


def _over_these_weeks(ctx: _Context, window) -> bool:
    """Whether a fact's window or a stretch of days (``starts_on`` … ``ends_on``, open-ended without one) lies over
    this ISO week or the next."""
    first = monday_of(ctx.today)
    last = first + dt.timedelta(days=13)
    return window.starts_on <= last and first <= (window.ends_on or dt.date.max)


def facts_in_window(ctx: _Context, entries: Iterable[_Item]) -> list[str]:
    """One line per fact: its id, when it was said (``said_on``) and by whom (``said_by``), marked
    relayed when the words are a paraphrase as ``relayed``, and its quote."""
    out: list[str] = []
    for entry in entries:
        fact = entry.item
        relayed = ", relayed" if fact.relayed else ""
        gap = "," if fact.said_on == NOT_STATED else ""
        out.append(f"{entry.id} fact, {fact.said_by}{gap} {_stated(fact.said_on)}{relayed}: {_one_line(fact.quote)}")
        ctx.shown.add(entry.id)
    return out


# ── part 9: hypotheses, coming due, drift, changes ───────────────────────────


def open_hypotheses(ctx: _Context, *, short: bool = False) -> list[str]:
    """Every open hypothesis: its claim, check day, evidence and what would change, the asks that
    test it (derived from each ask's ``hypotheses``), and its ``measures`` then and now. ``short``:
    one line each."""
    tested_by: dict[str, list[str]] = {}
    for ask in ctx.of_kind("ask", open_only=True):
        for target in ask.item.hypotheses:
            tested_by.setdefault(target, []).append(ask.id)
    lines: list[str] = []
    for entry in sorted(ctx.of_kind("hypothesis", open_only=True), key=lambda e: e.id):
        hypothesis = entry.item
        header = f"{entry.id} hypothesis · check {_day(hypothesis.check_on)} · {_one_line(hypothesis.claim)}"
        ctx.shown.add(entry.id)
        if short:
            lines.append(_clip(header))
            continue
        lines.append(header)
        lines += [_text("evidence", hypothesis.evidence), _text("would change", hypothesis.would_change)]
        if entry.id in tested_by:
            lines.append(f"asks: {', '.join(tested_by[entry.id])}")
        lines += _measure_lines(entry, ctx, hypothesis.measures)
    return lines


def _coming_due(ctx: _Context) -> list[_Item]:
    """Open items due after today and within ``COMING_DAYS``, soonest first; an ask is left out (part 4
    lists every open ask, dated or not)."""
    end = ctx.today + dt.timedelta(days=COMING_DAYS)
    rows = sorted((e for e in ctx.items.values()
                   if e.is_open and e.kind != "ask" and e.due_on is not None and ctx.today < e.due_on <= end),
                  key=lambda e: (e.due_on, e.id))
    ctx.shown.update(e.id for e in rows)
    return rows


#: What a coming-due line names for an item part 7 prints whole (by its id alone, as ``due_lines``).
_DUE_WHAT = {"rule": "rule review", "episode": "episode next check"}


def _coming_lines(rows: list[_Item], *, whole: set[str], in_full: set[str]) -> list[str]:
    """The coming-due lines: an item another part prints in full (``in_full``: a goal, a hypothesis)
    is left out; a rule or an episode part 7 prints whole (``whole``) is named by its id
    alone; any other carries its label."""
    out: list[str] = []
    for e in rows:
        if e.id in in_full:
            continue
        what = _goal_due(e.item) if e.kind == "goal" else _DUE_WHAT.get(e.kind, e.kind)
        line = f"{e.due_on.isoformat()} {e.id} {what}"
        if e.id not in whole or e.kind not in _DUE_WHAT:
            line += f" · {_label(e)}"
        out.append(_clip(line))
    return out


def _events(ctx: _Context) -> list[_Item]:
    """The planned goals that lie on a day, by id; an ongoing goal puts no day on the plan."""
    return sorted((e for e in ctx.of_kind("goal", open_only=True) if not e.item.ongoing), key=lambda e: e.id)


def drift_gaps(ctx: _Context) -> list[str]:
    """Gaps: a planned event no set phase covers (its ``on`` outside every ``starts_on`` …
    ``ends_on``), a gap between two set phases that has not passed, and each of the coming ISO weeks
    with no ``week`` item."""
    phases = sorted((e.item.starts_on, e.item.ends_on, e.id) for e in ctx.of_kind("phase", open_only=True))
    out: list[str] = []
    for entry in _events(ctx):
        if not any(start <= entry.item.on <= end for start, end, _ in phases):
            out.append(f"{entry.id} goal on {entry.item.on.isoformat()} lies in no phase")
    for (_, end, first), (start, _, second) in zip(phases, phases[1:], strict=False):
        if (start - end).days > 1 and start - dt.timedelta(days=1) >= ctx.today:  # its last day not passed
            out.append(f"no phase from {(end + dt.timedelta(days=1)).isoformat()} to "
                       f"{(start - dt.timedelta(days=1)).isoformat()}, between {first} and {second}")
    weeks = {e.item.week for e in ctx.of_kind("week", open_only=True)}
    for ahead in range(WEEKS_AHEAD):
        iso_week = iso_week_of(ctx.today + dt.timedelta(days=7 * ahead))
        if iso_week not in weeks:
            out.append(f"{iso_week} has no week item")
    return out


#: A parent's dates: what a goal's day or a phase's span is read from.
_PARENT_DATES = {"goal": ("on",), "phase": ("starts_on", "ends_on")}


def _dates_changed_at(ctx: _Context, parents: list[_Item]) -> dict[str, dt.datetime]:
    """When each goal's day or phase's dates last changed, by id: the ts of the latest revision whose
    dates differ from the revision before it; a parent whose dates never changed is absent."""
    kinds = {entry.id: entry.kind for entry in parents}
    if not kinds:
        return {}
    revisions = ctx.session.execute(
        select(PlanItemRevision.item_id, PlanItemRevision.content, PlanItemRevision.ts)
        .where(PlanItemRevision.item_id.in_(sorted(kinds)))
        .order_by(PlanItemRevision.item_id, PlanItemRevision.revision)).all()
    changed: dict[str, dt.datetime] = {}
    for (item_id, before, _), (next_id, after, ts) in zip(revisions, revisions[1:], strict=False):
        if item_id == next_id and any(before.get(name) != after.get(name) for name in _PARENT_DATES[kinds[item_id]]):
            changed[item_id] = ts
    return changed


def _span_of(entry: _Item) -> tuple[dt.date, dt.date]:
    if entry.kind == "goal":
        return entry.item.on, entry.item.on
    return entry.item.starts_on, entry.item.ends_on


def _written_before_parent(ctx: _Context) -> list[str]:
    """Week items in a parent's span and a phase's sessions from today on, last written before the
    parent's dates changed (a ``confirm`` clears the mark)."""
    out: list[str] = []
    parents = sorted(_events(ctx) + ctx.of_kind("phase", open_only=True), key=lambda e: e.id)
    changed_at = _dates_changed_at(ctx, parents)
    weeks = sorted(((e, *week_span(e.item.week)) for e in ctx.of_kind("week", open_only=True)), key=lambda w: w[0].id)
    moved_phase = any(parent.kind == "phase" for parent in parents if parent.id in changed_at)
    sessions = _sessions_from_today(ctx) if moved_phase else {}
    for parent in parents:
        changed = changed_at.get(parent.id)
        if changed is None:
            continue
        start, end = _span_of(parent)
        on = athlete_day(changed).isoformat()
        for e, monday, sunday in weeks:
            if monday <= end and start <= sunday and e.updated_at < changed:
                out.append(f"{e.id} {e.kind} was last written before {parent.id}'s dates changed ({on})")
        if parent.kind == "phase":
            out += _sessions_before(ctx, parent, sessions, start, end, changed)
    return out


def _instant(text: str) -> dt.datetime:
    """A session revision's ``ts`` (ISO text, ``traen.timezone.utc_stamp``) as the database's own
    instants read back: naive UTC (``UTCDateTime``), so the two compare."""
    return naive_utc(dt.datetime.fromisoformat(text))


def _sessions_from_today(ctx: _Context) -> dict[str, dt.date]:
    """The stored sessions of today's week on, by id, each with its day."""
    sessions: dict[str, dt.date] = {}
    for row in ctx.session.execute(select(PlanSession.id, PlanSession.iso_week, PlanSession.day).where(
            PlanSession.iso_week >= iso_week_of(ctx.today), PlanSession.day.is_not(None))).all():
        try:
            sessions[row.id] = session_date(row.iso_week, row.day)
        except ValueError:  # a stored day no date can be read from names no span (the write logs it)
            continue
    return sessions


def _sessions_before(ctx: _Context, parent: _Item, sessions: dict[str, dt.date], start: dt.date, end: dt.date,
                     changed: dt.datetime) -> list[str]:
    inside = sorted(sid for sid, day in sessions.items() if day >= ctx.today and start <= day <= end)
    if not inside:
        return []
    # ``max(ts)`` over text is the latest instant only because every writer stores ``ts`` as UTC ISO
    # text of one shape (``traen.timezone.utc_stamp``: ``datetime.now(timezone.utc).isoformat()``); a
    # writer that stored another zone or form would sort wrong here.
    last = dict(ctx.session.execute(
        select(PlanRevision.entity_id, func.max(PlanRevision.ts))
        .where(PlanRevision.entity_kind == "session", PlanRevision.entity_id.in_(inside))
        .group_by(PlanRevision.entity_id)).all())
    out = []
    for sid in inside:
        ts = last.get(sid)
        if ts is not None and _instant(ts) < changed:
            out.append(f"{sid} session on {sessions[sid].isoformat()} was last written before "
                       f"{parent.id}'s dates changed")
    return out


#: The day that brings an open item of these kinds back to be checked. Said "not stated", the item
#: never comes due, so the drift list names it. Every other "not stated" fills a silence the format
#: allows and is acted on where it is read (a rule's ``set_by``, ``sports`` and ``review_on``, whose
#: review may be an event its ``reason`` names; a restriction's texts), or is sealed (a fact's
#: ``said_on``, a resolved episode's ``closed_on``: E-S106), so no write resolves it.
CHECK_DAY_FIELDS = {"hypothesis": "check_on", "episode": "next_check_on"}
#: The text that names an item, the first of these it has, which a second open item of its kind
#: repeats only when one item was written twice. Other texts repeat by design (a ``context`` shared
#: by facts said together), and so does the name of an entry in the athlete's own week, on another
#: weekday or other days (:data:`WHEN_FIELDS`): a club that meets twice a week is two entries.
NAMING_TEXTS = ("title", "question", "claim", "quote", "site")
WHEN_FIELDS = ("weekday", "starts_on", "when")

_MOVED = ("value", "source_date", "source_type", "protocol_id")


def _moved_measures(ctx: _Context) -> list[str]:
    """A threshold (alone or under a W/kg) newly selected, or a test review that changed, under an
    open item: its stamp against now."""
    out: list[str] = []
    for entry in sorted(ctx.items.values(), key=lambda e: e.id):
        if not entry.is_open or entry.item.after_the_fact:
            continue
        for model in getattr(entry.item, "measures", None) or []:
            if model.measure not in ("threshold", "w_per_kg", "test_result"):
                continue
            ref = model.model_dump(mode="json", exclude_none=True)
            then, _ = _then(entry, ctx, ref)
            if then is None:
                continue
            now = ctx.now(model)
            if model.measure == "test_result":
                if then != now:
                    out.append(f"{entry.id} {entry.kind} · {_measure_name(ref)}: the review changed since the stamp")
                continue
            then_t, now_t = (then.get("threshold", then), now.get("threshold", now))
            if any(then_t.get(k) != now_t.get(k) for k in _MOVED):
                out.append(f"{entry.id} {entry.kind} · {_measure_name(ref)}: {ref['anchor']} then "
                           f"{_threshold_text(then_t)} · now {_threshold_text(now_t)}")
    return out


def drift_loose_ends(ctx: _Context) -> list[str]:
    """Loose ends, each something a write resolves: an open item linking an item that is closed; a superseded fact
    whose ``superseded_by`` was withdrawn, so nothing holds what it said (one that was itself replaced, or an entry the
    athlete ended, is how things went); an open item whose naming text (:data:`NAMING_TEXTS`) an open item of its kind
    already has; an open hypothesis or episode whose check day (:data:`CHECK_DAY_FIELDS`: ``check_on``,
    ``next_check_on``) is not stated; and a rule in force that the athlete set with no episode, stored before what is
    their own had kinds of its own (``checks.wrong_kind``). One whose setter nobody stated is none: its line says "not
    stated", and only the athlete can say."""
    out: list[str] = []
    for entry in sorted(ctx.items.values(), key=lambda e: e.id):
        item = entry.item
        links: list[str] = []
        if entry.is_open:
            links += [v for v in (getattr(item, "about", None), getattr(item, "episode", None),
                                  getattr(item, "phase", None), getattr(item, "rests_on", None)) if v]
            links += list(getattr(item, "hypotheses", None) or [])
        closed = [e for target in links if isinstance(target, str) and (e := ctx.items.get(target)) and not e.is_open]
        if entry.kind == "fact" and entry.status == "superseded":
            closed += [e for e in (ctx.items.get(item.superseded_by or ""),) if e and e.status == "withdrawn"]
        out += [f"{entry.id} {entry.kind} links {e.id} {e.kind}, which is {e.status}" for e in closed]
    seen: dict[tuple, str] = {}
    for entry in sorted(ctx.items.values(), key=lambda e: e.id):
        field = next((name for name in NAMING_TEXTS if isinstance(getattr(entry.item, name, None), str)), None)
        if not entry.is_open or field is None or getattr(entry.item, field).strip() == NOT_STATED:
            continue
        when = [getattr(entry.item, name) for name in WHEN_FIELDS] if entry.kind == "schedule" else []
        first = seen.setdefault((entry.kind, getattr(entry.item, field).strip(), *when), entry.id)
        if first != entry.id:
            out.append(f"{entry.id} {entry.kind}: the same {field} as {first}")
    for entry in sorted(ctx.items.values(), key=lambda e: e.id):
        field = CHECK_DAY_FIELDS.get(entry.kind)
        if entry.is_open and field is not None and getattr(entry.item, field) == NOT_STATED:
            out.append(f"{entry.id} {entry.kind}: {field} not stated, so it never comes due")
    out += [f"{entry.id} rule: set by the athlete, no episode"
            for entry in sorted(ctx.of_kind("rule", open_only=True), key=lambda e: e.id) if entry.item.athletes_own]
    return out


def last_changes(ctx: _Context) -> list[str]:
    """The last ten item changes, newest first, one row per item revision (a write of five items is
    five rows): its day, write id, kind, a review's day (``on``), item id, "by the athlete" where they made it
    in the app (on their Profile) and the reason's first 120 characters."""
    rows = ctx.session.execute(
        select(PlanItemRevision.write_id, PlanItemRevision.item_id, PlanItemRevision.reason, PlanItemRevision.ts,
               PlanItemRevision.author, PlanItem.kind)
        .join(PlanItem, PlanItem.id == PlanItemRevision.item_id)
        .order_by(PlanItemRevision.ts.desc(), PlanItemRevision.item_id, PlanItemRevision.revision.desc())
        .limit(CHANGES_SHOWN)).all()
    out: list[str] = []
    for write_id, item_id, reason, ts, author, kind in rows:
        entry = ctx.items.get(item_id)
        on = f" {entry.item.on.isoformat()}" if entry is not None and entry.kind == "review" else ""
        by = "by the athlete · " if author == APP else ""
        out.append(_clip(
            f"{athlete_day(ts).isoformat()} {write_id} {kind}{on} {item_id} · {by}{_one_line(reason)[:120]}"))
    return out


# ── part 10: the index ───────────────────────────────────────────────────────


def _expired(ctx: _Context, entry: _Item) -> bool:
    """Whether an open item is past its span, so history (each kind's span: the module docstring, part 10). Read
    at the brief only: nothing is closed."""
    item = entry.item
    if entry.kind == "week":
        return week_monday(item.week) < monday_of(ctx.today)
    if entry.kind == "phase":
        return item.ends_on < ctx.today
    if entry.kind == "fact" and item.window is not None and item.window.ends_on is not None:
        return item.window.ends_on < monday_of(ctx.today)
    if entry.kind == "schedule" and item.ends_on is not None:
        return item.ends_on < monday_of(ctx.today)
    return False


def _unshown(ctx: _Context) -> list[_Item]:
    """The open items no part above showed, by kind and id."""
    return sorted((e for e in ctx.items.values() if e.is_open and e.id not in ctx.shown), key=lambda e: (e.kind, e.id))


def _index_open(ctx: _Context) -> list[_Item]:
    """The open items no part above showed and not past their span (:func:`_expired`), by kind and id."""
    return [e for e in _unshown(ctx) if not _expired(ctx, e)]


#: Where the index's counts are read whole.
INDEX_READ = "(plan_items, open or kind)"
#: The history's words per kind, for one and for more (:func:`_history`).
_HISTORY_WORDS = {"week": ("past week", "past weeks"), "phase": ("ended phase", "ended phases"),
                  "fact": ("ended fact window", "ended fact windows"),
                  "schedule": ("past stretch of the athlete's days", "past stretches of the athlete's days")}


def _history(ctx: _Context) -> str | None:
    """The open items no part above showed that are past their span (:func:`_expired`), counted by kind; None
    without one."""
    kinds = Counter(e.kind for e in _unshown(ctx) if _expired(ctx, e))
    if not kinds:
        return None
    return "history: " + ", ".join(f"{kinds[kind]} {_HISTORY_WORDS[kind][kinds[kind] > 1]}"
                                   for kind in _HISTORY_WORDS if kinds[kind])


def _index_line(entry: _Item) -> str:
    due = f" · due {entry.due_on.isoformat()}" if entry.due_on is not None else ""
    on = f" · {entry.item.on.isoformat()}" if entry.kind == "note" and entry.item.on is not None else ""
    return _clip(f"{entry.id} {entry.kind} {entry.status}{due}{on} · {_label(entry)}")


def index(ctx: _Context) -> list[str]:
    """One line per open item not shown above and not past its span (:func:`_index_open`: id, kind, status,
    due day, title; a note's day ``on``), then the latest reviews with their ``deviations`` counted by
    ``cause``, then the history on one line (:func:`_history`)."""
    out = [_index_line(entry) for entry in _index_open(ctx)]
    reviews = sorted((e for e in ctx.of_kind("review") if e.status == "written"),
                     key=lambda e: (e.item.on, e.id), reverse=True)[:REVIEWS_SHOWN]
    for entry in reviews:
        causes = Counter(d.cause for d in entry.item.deviations)
        counted = ", ".join(f"{cause} {n}" for cause, n in sorted(causes.items())) or "no deviations"
        out.append(_clip(f"{entry.id} review {entry.item.on.isoformat()} of {entry.item.about} · {counted}"))
    history = _history(ctx)
    return out + ([f"{history} {INDEX_READ}"] if history else [])


def _always_listed(ctx: _Context, entry: _Item) -> bool:
    """What holds now and so is never only counted (WORKLOG D154): a rule in force, an entry of the athlete's own
    profile, a standing fact whose window lies over this week or the next, an entry of their own week that does
    (:func:`_holds_these_weeks`). Read over the open items alone."""
    if entry.kind in ("rule", "profile"):
        return True
    if entry.kind == "schedule":
        return _holds_these_weeks(ctx, entry)
    return entry.kind == "fact" and entry.item.window is not None and _over_these_weeks(ctx, entry.item.window)


def _counted(ctx: _Context) -> list[_Item]:
    """The open items the last step can give a line back to (the module docstring), in its order: those of
    :func:`_index_open` that :func:`_always_listed` does not keep."""
    return sorted((e for e in _index_open(ctx) if not _always_listed(ctx, e)), key=lambda e: (e.updated_at, e.id),
                  reverse=True)


def _written_reviews(ctx: _Context) -> int:
    return sum(1 for entry in ctx.of_kind("review") if entry.status == "written")


def _count_line(kinds: Counter[str], reviews: int, history: str | None) -> str | None:
    """The cut index's last line: the open items it counts, per kind, the written reviews (never open, so counted
    apart) and the history; None with none of them."""
    counted = []
    if kinds:
        total = sum(kinds.values())
        per_kind = ", ".join(f"{kind} {n}" for kind, n in sorted(kinds.items()))
        counted.append(f"{total} more open item{'s' if total > 1 else ''}: {per_kind}")
    if reviews:
        counted.append(f"written reviews: {reviews}")
    if history:
        counted.append(history)
    return f"{'; '.join(counted)} {INDEX_READ}" if counted else None


def _index_counts(ctx: _Context, newest: int | None = None) -> list[str]:
    """The index cut to its counts: a line for each item :func:`_always_listed` keeps, then the rest on one line
    (:func:`_count_line`). ``newest`` None, as the cuts settle: the items past their span counted among the rest; a
    number, the last step's grade (the module docstring): the history apart, and that many of :func:`_counted`
    keep their lines."""
    history = None if newest is None else _history(ctx)
    listed = {e.id for e in _counted(ctx)[:newest or 0]}
    rest = _unshown(ctx) if newest is None else _index_open(ctx)
    kept = [_index_line(entry) for entry in rest if entry.id in listed or _always_listed(ctx, entry)]
    kinds = Counter(entry.kind for entry in rest if entry.id not in listed and not _always_listed(ctx, entry))
    line = _count_line(kinds, _written_reviews(ctx), history)
    return kept + ([line] if line else [])


def _index_cut(ctx: _Context, newest: int | None = None) -> tuple[list[str], bool]:
    """The index under its cut (:func:`_index_counts`), but the whole index (:func:`index`) where that is no longer,
    so a cut index never lengthens the brief; True with the whole index."""
    counts, whole = _index_counts(ctx, newest), index(ctx)
    if len(_section("index", whole)) <= len(_section("index", counts)):
        return whole, True
    return counts, False


def _line_chars(line: str | None) -> int:
    """A line's length with the line break that joins it to the text before it; 0 for none."""
    return len(line) + 1 if line else 0


def _grade_sizes(ctx: _Context) -> list[int]:
    """The cut index's printed length with 0, 1, … all of :func:`_counted` keeping their lines (:func:`_index_counts`
    with that ``newest``), from one sort and one line each: each grade one line more than the one before, its count
    line as it then reads."""
    counted, reviews, history = _counted(ctx), _written_reviews(ctx), _history(ctx)
    kinds = Counter(entry.kind for entry in counted)
    line = _count_line(kinds, reviews, history)
    sizes = [len(_section("index", _index_counts(ctx, 0)))]
    for entry in counted:
        kinds -= Counter((entry.kind,))
        then = _count_line(kinds, reviews, history)
        sizes.append(sizes[-1] + _line_chars(_index_line(entry)) + _line_chars(then) - _line_chars(line))
        line = then
    return sizes


def _left_out_said(note: str, *, uncut: bool, newest: int | None) -> str:
    """The fallback's part 1 ``note``, which ends with the index's cut (:data:`_LEFT_OUT_REST`), by what its index
    printed: without that clause when the index is whole (``uncut``), :data:`INDEX_NEWEST` once lines came back."""
    rest = note.removesuffix(f"; {INDEX_CUT}")
    return rest if uncut else f"{rest}; {INDEX_NEWEST if newest else INDEX_CUT}"


# ── the whole ────────────────────────────────────────────────────────────────


def _section(title: str, lines: list[str]) -> str:
    return f"== {title} ==\n" + ("\n".join(lines) if lines else "none")


#: Whose previous call part 1 counts from, in its words, by the call's ``caller`` (``traen.app.surface``);
#: any other caller, or none, is not named.
CALLED_FROM = {"mcp": " through the plugin", "coach": " in the app's coach chat"}


def _about(ctx: _Context, built: dt.datetime, caller: str | None) -> list[str]:
    lines = [f"plan brief · built {built.strftime('%Y-%m-%dT%H:%MZ')} · athlete's day {ctx.today.isoformat()}"]
    if ctx.unreadable:
        named = ", ".join(ctx.unreadable[:UNREADABLE_NAMED])
        more = len(ctx.unreadable) - UNREADABLE_NAMED
        lines.append(f"{len(ctx.unreadable)} open items unreadable (their content no longer parses): {named}"
                     + (f" +{more}" if more > 0 else ""))
    if ctx.unreadable_closed:
        lines.append(f"{ctx.unreadable_closed} closed or withdrawn items unreadable")
    # The last one answered: a refused or failed call was never read. Of two recorded at one instant,
    # the longer, which began first, so the input window is the wider; the id makes the pick stable.
    answered = select(ToolCall.called_at, ToolCall.duration_ms).where(
        ToolCall.tool == "plan_brief", ToolCall.outcome == "ok")
    if caller is not None:
        answered = answered.where(ToolCall.caller == caller)
    previous = ctx.session.execute(
        answered.order_by(ToolCall.called_at.desc(), ToolCall.duration_ms.desc(), ToolCall.id).limit(1)
    ).first()
    said = f"previous plan_brief call{CALLED_FROM.get(caller, '')}"
    if previous is None:
        lines.append(f"{said}: none recorded")
        return lines
    last = previous.called_at
    item_writes = ctx.session.execute(
        select(PlanItemRevision.write_id, PlanItemRevision.author).where(PlanItemRevision.ts > last)).all()
    writes = {write_id for write_id, _ in item_writes}
    own = len({write_id for write_id, author in item_writes if author == APP})
    # The text pre-filter on ``plan_revisions.ts`` (a day's prefix, then the exact instant in Python)
    # holds because every writer stores ``ts`` as UTC ISO text (``traen.timezone.utc_stamp``:
    # ``datetime.now(timezone.utc).isoformat()``); another zone or form would be compared wrongly.
    for write_id, ts in ctx.session.execute(select(PlanRevision.write_id, PlanRevision.ts).where(
            PlanRevision.write_id.is_not(None), PlanRevision.ts >= last.date().isoformat())).all():
        if _instant(ts) > last:
            writes.add(write_id)
    lines.append(f"{said}: {last.strftime('%Y-%m-%dT%H:%MZ')} · plan writes since: {len(writes)}"
                 + (f", {own} by the athlete in the app" if own else ""))
    lines.append(_input_line(inputs_since(ctx.session, _input_window(last, previous.duration_ms))))
    return lines


def _input_window(called_at: dt.datetime, duration_ms: int) -> dt.datetime:
    """Where part 1 starts counting the athlete's input: where the previous brief began, less
    ``input_log.INPUT_SLACK``, never where it was recorded. Its ``tool_calls`` row is stamped by the
    database after that brief was answered (``traen.app.mcp.calls.record_call``), so an input landing
    between that brief's read of the mark and the stamp would fall before a window opened at
    ``called_at``. The call's start is ``called_at`` less ``duration_ms``, which the app measures
    before the record's own transaction begins; the slack covers that transaction's setup and an
    input written just before the previous brief that landed while it read (a row's ``at`` is its
    insert, ``input_log.note_input``). So an input from those seconds may count twice, and one the
    previous brief missed is counted. The token's mark is a count, exact either way."""
    return called_at - dt.timedelta(milliseconds=duration_ms) - INPUT_SLACK


#: Part 1's names for the kinds of the athlete's input, in the order printed.
INPUT_KINDS = {"answer": "check-in answers", "comment": "session comments", "report": "session reports",
               "activity": "activities ticked, logged or taken back"}


def _input_line(counted: dict[str, int]) -> str:
    """The athlete's own input in the app since the previous call, counted by kind (counts only)."""
    said = " · ".join(f"{name} {counted[kind]}" for kind, name in INPUT_KINDS.items() if counted.get(kind))
    if not said:
        return "athlete's input in the app since: none"
    return f"athlete's input in the app since: {said} (list_interactions and recent_activities read it)"


#: The most findings the drift list prints whole; the rest are counted per kind.
DRIFT_SHOWN = 10
#: The drift list cut down: its first findings within this length, the rest counted per kind.
DRIFT_CUT_CHARS = 4 * LINE_MAX
#: The most unreadable open items part 1 names.
UNREADABLE_NAMED = 20

#: The drift list's kinds of finding, in the order printed; the contract's "Drift" says each.
DRIFT_KINDS = ("gap", "written before its parent changed", "measure moved", "loose end")
#: The drift list's first line: where its kinds are said, once.
DRIFT_POINTER = 'each kind and what resolves it: read_authoring_contract, "Drift"'


def drift_list(drift: list[tuple[str, str]], *, cut: bool = False) -> list[str]:
    """The drift list: :data:`DRIFT_POINTER`, then one finding a line, its kind first, in the order
    of :data:`DRIFT_KINDS`: at most :data:`DRIFT_SHOWN`, or ``cut``, as many as fit
    :data:`DRIFT_CUT_CHARS` (one at least); then the rest counted per kind."""
    rows = sorted(drift, key=lambda finding: DRIFT_KINDS.index(finding[0]))
    lines: list[str] = []
    for kind, line in rows[:DRIFT_SHOWN]:
        line = _clip(f"{kind}: {line}")
        if cut and lines and sum(len(x) + 1 for x in lines) + len(line) > DRIFT_CUT_CHARS:
            break
        lines.append(line)
    rest = Counter(kind for kind, _ in rows[len(lines):])
    if rest:
        counted = ", ".join(f"{kind} {rest[kind]}" for kind in DRIFT_KINDS if rest[kind])
        lines.append(f"+{sum(rest.values())} more: {counted}")
    return [DRIFT_POINTER, *lines]


def build_brief(
    session: Session, *, max_chars: int = DEFAULT_CHARS, today: dt.date, measure_reader: MeasureReader,
    dose_reader: PartReader, block_reader: PartReader, key_reader: PartReader, caller: str | None = None,
) -> Brief:
    """The brief for the athlete the session is scoped to, on ``today``, cut to ``max_chars``
    (the module docstring). ``max_chars`` lies in ``MIN_CHARS`` … ``MAX_CHARS``. ``caller`` is the
    surface that reads it, as the call record names it; None, off a tool call, counts part 1 from
    the latest call of any."""
    if not MIN_CHARS <= max_chars <= MAX_CHARS:
        raise Refused(f"max_chars is {max_chars}; it lies in {MIN_CHARS} to {MAX_CHARS}")
    built = dt.datetime.now(dt.UTC)
    # The marks first: a write or the athlete's input landing while the brief is read moves its count
    # past them, so the token this brief yields is refused rather than let a write pass against a
    # brief that missed it.
    stamp = revision_count(session)
    inputs = input_mark(session)
    ctx = _Context(session, today, measure_reader)

    dose = read_part(session, today, dose_reader, name="dose", unread=DOSE_UNREAD)
    block = read_part(session, today, block_reader, name="block", unread=BLOCK_UNREAD)
    key = read_part(session, today, key_reader, name="key sessions", unread=KEY_UNREAD)
    key_line = _section(KEY_HEADING, key[:1])
    unread = dose == [DOSE_UNREAD] and block == [BLOCK_UNREAD]
    second = [] if caller == OPINION_READER else opinion_lines(ctx)
    looked = look_lines(ctx)
    left_out = LEFT_OUT_UNREAD if unread else LEFT_OUT
    left_out_kept = LEFT_OUT_KEPT_AIMS_UNREAD if unread else LEFT_OUT_KEPT_AIMS
    if second:  # named where there is one to leave out
        left_out, left_out_kept = (
            said.replace("drift,", "second opinions, drift,") for said in (left_out, left_out_kept))
    if looked:
        left_out, left_out_kept = (
            said.replace("drift,", "looks between reviews, drift,") for said in (left_out, left_out_kept))
    due = due_lines(ctx)
    check_ins = check_in_lines(ctx)
    own = _section(OWN_WEEK_HEADING, their_week(ctx) + their_limits(ctx))
    held = rules_in_force(ctx) + open_episodes(ctx)
    standing = {short: _section(STANDING_HEADING, held + closed_injuries(ctx, short=short)) for short in (False, True)}
    carried_out = _section(OWN_PROFILE_HEADING, their_preferences_and_equipment(ctx))
    parts_2_and_3 = _section("training dose", dose) + "\n\n" + _section(WEEKS_HEADING, block) + "\n\n"
    about = _about(ctx, built, caller)
    shown_never_cut = set(ctx.shown)
    coming_rows = _coming_due(ctx)
    shown_fixed = set(ctx.shown)

    def head(note: str | None, whole: bool = True) -> str:
        """Parts 1 to 4: the never-cut part but what the athlete set up and the rules (part 7), which follow the goals
        and the phase; the check-ins ``whole`` or cut to one line."""
        lines = due + (check_ins.lines if whole else check_ins.cut)
        return "\n".join(about + ([note] if note else [])) + "\n\n" + parts_2_and_3 + _section("due and waiting", lines)

    def never_cut(note: str | None, whole: bool = True, short: bool = True) -> int:
        """The never-cut part's size: part 7's resolved injuries cut (``short``) unless printed whole, and the key
        sessions their first line."""
        return len("\n\n".join((head(note, whole), own, standing[short], carried_out, key_line)))

    builders: dict[str, Callable[[set[str]], list[str]]] = {
        "goals": lambda cuts: goals(ctx, short="goals to one line each" in cuts),
        "phase": lambda cuts: current_phase(ctx, method="phase method to the index" not in cuts),
        "weeks": lambda cuts: weeks_now_and_next(ctx, whole="weeks to their item ids" not in cuts),
        "hypotheses": lambda cuts: open_hypotheses(ctx, short="hypotheses to one line each" in cuts),
    }
    # Each part is built once per form (whole or cut) and kept with the ids it showed; a render
    # starts from the ids the never-cut part and the coming-due list showed, so the index lists the
    # rest. The printers run once per measure (``_Context.now``).
    cache: dict[tuple[str, bool], tuple[list[str], set[str]]] = {}
    part_cut = {"goals": "goals to one line each", "phase": "phase method to the index",
                "weeks": "weeks to their item ids", "hypotheses": "hypotheses to one line each"}

    def part(name: str, cuts: set[str]) -> list[str]:
        key = (name, part_cut[name] in cuts)
        if key not in cache:
            before = set(ctx.shown)
            lines = builders[name](cuts)
            cache[key] = (lines, ctx.shown - before)
        lines, ids = cache[key]
        ctx.shown |= ids
        return lines

    def printed_in_full(cuts: set[str]) -> set[str]:
        """The goals and hypotheses this render prints whole in their own parts: every open goal
        unless goals are cut to one line, every open hypothesis unless hypotheses are."""
        out: set[str] = set()
        if "goals to one line each" not in cuts:
            out |= {e.id for e in ctx.of_kind("goal", open_only=True)}
        if "hypotheses to one line each" not in cuts:
            out |= {e.id for e in ctx.of_kind("hypothesis", open_only=True)}
        return out

    def body(cuts: set[str], newest: int | None = None) -> str:
        """Parts 5 to 10 under ``cuts``, part 7 among them: what follows the never-cut head; the index under its
        cut at grade ``newest`` (:func:`_index_cut`)."""
        ctx.shown = set(shown_fixed)
        parts = [
            _section("goals", part("goals", cuts)),
            _section("current phase", part("phase", cuts)),
            own,
            standing[CLOSED_CUT in cuts],
            carried_out,
            key_line if KEY_CUT in cuts else _section(KEY_HEADING, key),
            _section("this week and next", part("weeks", cuts)),
            _section("open hypotheses", part("hypotheses", cuts)),
            _section(f"due in the next {COMING_DAYS} days",
                     _coming_lines(coming_rows, whole=shown_never_cut, in_full=printed_in_full(cuts))),
            *([_section("second opinions", second[:1] if OPINIONS_CUT in cuts else second)] if second else []),
            *([_section("looks between reviews", looked[:1] if LOOKS_CUT in cuts else looked)] if looked else []),
            _section("drift", drift_list(drift, cut="drift list to its first findings" in cuts) if drift else []),
            _section("last changes", [f"{len(changes)} changes, newest {changes[0].split(' ')[1]}"] if changes and
                     "changes to one line" in cuts else changes),
        ]
        rest = _index_cut(ctx, newest)[0] if INDEX_CUT in cuts else index(ctx)
        parts.append(_section("index", rest))
        return "\n\n".join(parts)

    def render(top: str, cuts: set[str]) -> str:
        return top + "\n\n" + body(cuts)

    def changed(cuts: list[str]) -> list[str]:
        """The cuts made that the text shows, in order: each one whose absence would print another body. A cut
        with nothing to shorten (no resolved injury, a phase with no method) is made but not named."""
        made = body(set(cuts))
        return [step for step in cuts if body(set(cuts) - {step}) != made]

    def fallback(note: str, *, whole: bool, aims: bool, newest: int | None = None) -> tuple[str, str]:
        # Every cut made, or the never-cut part alone over the budget: the never-cut parts, the goals and
        # the phase in their cut forms (what the plan is for stays in view, D200, D225), what is due
        # in the next days with its lines (each with its id), what holds now its index line, and the
        # rest counted. Returns the brief and part 1's ``note`` as printed, the index named by what it printed.
        ctx.shown = set(shown_never_cut)
        kept = (_section("goals", part("goals", FALLBACK_CUTS)) + "\n\n"
                + _section("current phase", part("phase", FALLBACK_CUTS)) + "\n\n") if aims else ""
        ctx.shown |= {e.id for e in coming_rows}
        coming = _coming_lines(coming_rows, whole=shown_never_cut, in_full=set())
        rest, uncut = _index_cut(ctx, newest)
        said = _left_out_said(note, uncut=uncut, newest=newest)
        return (head(said, whole) + "\n\n" + kept + own + "\n\n" + standing[True] + "\n\n" + carried_out + "\n\n"
                + key_line + "\n\n" + _section(f"due in the next {COMING_DAYS} days", coming)
                + "\n\n" + _section("index", rest)), said

    cuts: list[str] = []
    named: list[str] = []  # the cuts part 1 names as they settle on the CUT_ORDER path (:func:`cut_note`)
    note: str | None = None
    whole, aims = True, False

    def told(uncut: bool, newest: int | None) -> str | None:
        """Part 1's note as the cuts settled (``settled``), the index's cut named by what the index printed (the
        module docstring)."""
        if FALLBACK in cuts:
            return _left_out_said(settled, uncut=uncut, newest=newest)
        return cut_note([INDEX_NEWEST if step == INDEX_CUT and newest else step
                         for step in named if not (uncut and step == INDEX_CUT)])

    def draft(newest: int | None) -> tuple[str, str | None]:
        """The brief as the cuts settled, its index at grade ``newest`` (:func:`_index_cut`), and part 1's note as
        printed (:func:`told`)."""
        if FALLBACK in cuts:
            return fallback(settled, whole=whole, aims=aims, newest=newest)
        rest = body(set(cuts), newest)
        said = told(_index_cut(ctx, newest)[1], newest)
        return head(said) + "\n\n" + rest, said

    # The check-ins' smaller form: one line, unless their whole lines are shorter still.
    least = never_cut(None) <= never_cut(None, whole=False)
    if never_cut(None, least) > max_chars:  # the never-cut part alone is over: straight to the fallback
        whole = least
        cuts = [FALLBACK]
        text, note = fallback(f"over budget: the never-cut part alone is {never_cut(None, whole):,} characters, above "
                              f"max_chars {max_chars:,}; printed whole\n{left_out}", whole=whole, aims=False)
    else:
        drift = ([("gap", line) for line in drift_gaps(ctx)]
                 + [("written before its parent changed", line) for line in _written_before_parent(ctx)]
                 + [("measure moved", line) for line in _moved_measures(ctx)]
                 + [("loose end", line) for line in drift_loose_ends(ctx)])
        changes = last_changes(ctx)
        text = render(head(None), set())
        for step in CUT_ORDER:
            if len(text) <= max_chars:
                break
            cuts.append(step)
            noted = changed(cuts)
            trial = render(head(cut_note(noted)), set(cuts))
            if step == INDEX_CUT and len(trial) >= len(text):  # no shorter with its name in part 1: not made
                cuts.pop()
                continue
            named, note, text = noted, cut_note(noted), trial
        if len(text) > max_chars:
            # The goals one line each and the phase without its method stay where they fit (D200, D225); the
            # check-ins are cut to one line only when neither fits with them whole.
            cuts.append(FALLBACK)
            tries = [(True, True), (True, False)] + ([(False, True), (False, False)] if check_ins.lines else [])
            for whole, aims in tries:
                text, note = fallback(left_out_kept if aims else left_out, whole=whole, aims=aims)
                if len(text) <= max_chars:
                    break
            if len(text) > max_chars:  # said from the length as rendered
                whole, aims = least, False
                text, note = fallback(f"over budget: with every cut made the brief is above max_chars {max_chars:,}"
                                      f"\n{left_out}", whole=whole, aims=aims)
    if (INDEX_CUT in cuts or FALLBACK in cuts) and len(text) <= max_chars:
        # The last step (the module docstring). Only the index and part 1's note change, so each grade is sized
        # from the settled text (:func:`_grade_sizes`), the whole index in its place where it is no longer
        # (:func:`_index_cut`); the one chosen is rendered, and a grade lower taken while it does not fit.
        settled = note
        draft(None)  # the brief as settled, so ``ctx.shown`` is its render's
        printed, uncut = _index_cut(ctx)
        if not uncut:
            whole_index = len(_section("index", index(ctx)))
            outside = len(text) - len(_section("index", printed)) - _line_chars(settled)
            # Every grade is weighed: the length is not monotonic in the grade (the last drops the count line,
            # and an index printed whole drops part 1's index clause), so the largest that fits is kept.
            chosen = None
            for newest, size in enumerate(_grade_sizes(ctx)):
                if outside + min(size, whole_index) + _line_chars(told(whole_index <= size, newest)) <= max_chars:
                    chosen = newest
            while chosen is not None:
                trial, said = draft(chosen)
                if len(trial) <= max_chars:
                    text, note = trial, said
                    break
                chosen = chosen - 1 if chosen else None
    if not whole:
        cuts.append(CHECK_INS_CUT)
    fixed = never_cut(note, whole, short=CLOSED_CUT in cuts or FALLBACK in cuts)
    return Brief(text=text, chars=len(text), fixed_chars=fixed, over_budget=len(text) > max_chars,
                 cut=cuts, stamp=stamp, inputs=inputs)
