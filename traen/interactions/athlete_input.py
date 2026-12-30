"""The read of the athlete's own input — ``list_interactions`` (the MCP pivot).

What the athlete said, through the dashboard and through their own Claude, over a window
of their days: the check-ins scheduled for them with their status and MISSING days, their
answers with the question each answers, their comments on planned sessions with that
session, and their session reports — and two flags over their own words.

**The flags.** A comment or an answer wakes no one when it is written: the athlete's own
Claude reads their input when a conversation opens. So the read carries the words in
front of the reader:

- ``health`` — an illness or a fever, pain or an injury, by the health-report
  vocabulary (``traen.interactions.health_words``), and the words of :data:`HEALTH_PHRASES`
  (palpitations, fainting, a tight chest …): a pointer to what was written, no instruction;
- ``energy`` — an energy-availability warning sign (a missed period, weight loss,
  dizziness …), by the same vocabulary's energy-availability phrases (``ENERGY_PHRASES``).

Both read English and Danish — the athlete writes both — and both honour the one
negation rule (``negated``: "no fever", "not dizzy", "pain-free"), read inside
the word's own clause; the health words also skip a word scored zero beside it ("pain
0/10"). Training talk that uses a health word for effort or the weather ("the pain cave",
"the last rep hurt", "water temperature 17C") is not read at all (:func:`_masked`). A flag
is a pointer to read the item, never a finding about the athlete.

**Its own module, outside** ``traen.interactions.store``: it reads the plan, the activities
and the session reports, which the store's writers have no need of. Only the read surface
imports this one — the ``list_interactions`` tool.
"""

from __future__ import annotations

import bisect
import datetime as dt
import re

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from traen.db.coach_models import PlanSession
from traen.db.interactions_models import Answer, Question, SessionComment
from traen.db.models import ActivityResult, RawActivity
from traen.db.session_report_models import SessionReport
from traen.interactions import schedule, store
from traen.interactions.health_words import (
    ENERGY_PHRASE_RE,
    ILLNESS_TERMS,
    INJURY_TERMS,
    NEGATION_REACH,
    negated,
    zero_scored,
)
from traen.interactions.session_report import report_view
from traen.plan.session_read import date_or_none
from traen.schemas.interactions import (
    CheckIn,
    InteractionAnswer,
    InteractionComment,
    InteractionSessionReport,
    InteractionsView,
    WordFlag,
)
from traen.timezone import athlete_day, athlete_day_of_stamp, athlete_today, utc_bounds_for_local_days


def list_interactions(s: Session, since: dt.date | None = None, *, today: dt.date | None = None) -> InteractionsView:
    """The athlete's own input from ``since`` (an athlete-local day; None reads
    everything) through ``today`` (theirs): check-ins, answers, comments on planned
    sessions and session reports, newest first, and the flags over their words
    (:func:`word_flags`).

    **A check-in** is listed when its window reaches into the range; its status pivots on
    ``today``, it says how it is asked, and it lists its unanswered asked days in the range,
    through yesterday (today is not missing yet, the athlete may still answer), by
    ``traen.interactions.schedule``.

    **Each answer carries the ``prompt`` and ``kind`` of the question it answers** (issue
    #215), on the same ``SELECT``: a LEFT OUTER join on purpose, because
    ``answers.question_id`` references ``questions.id``, which is unique per row rather
    than per athlete, and RLS scopes the questions side exactly as it scopes the answers
    side — so an answer whose question is not visible here comes back with ``prompt`` and
    ``kind`` of ``None`` rather than being silently dropped. An answer the athlete gave is
    never withheld, and its prompt is never invented.

    **A session report** is listed when it was written in the range or its activity
    started in it (:func:`_session_reports`), with its activity's day.

    **The statements are bounded, but for the session check-ins:** the check-ins, their answer
    days, the answers with their questions, the comments, their planned sessions, the session
    reports with their activities — each one query whatever the window holds. A check-in asked
    on session days reads the plan and its activities once more (``schedule.schedule``, and
    ``schedule.asked_today`` too when a session of it was run today), a few statements each.
    """
    today = today or athlete_today()
    lower = utc_bounds_for_local_days(since, since)[0] if since is not None else None
    check_ins = _check_ins(s, since=since, today=today)

    ans_q = select(Answer, Question).outerjoin(Question, Answer.question_id == Question.id)
    if lower is not None:
        # An answer is in the range when the day it is FOR is, or when it was given or last
        # changed in it (``created_at``, which an overwrite resets): today's answer to a day
        # a month back, or a correction of one, is input the athlete gave today, as a
        # session report written today about an old run is (BH-15).
        ans_q = ans_q.where(or_(Answer.answer_date >= since.isoformat(), Answer.created_at >= lower.isoformat()))
    # ``Answer.id`` breaks the tie so two answers dated the same day come back in a
    # stable order rather than whatever the query plan happened to produce.
    answers = [
        InteractionAnswer(
            question_id=a.question_id, date=a.answer_date, value=a.value,
            prompt=q.prompt if q is not None else None, kind=q.kind if q is not None else None,
            given_on=_given_on(a),
        )
        for a, q in s.execute(ans_q.order_by(Answer.answer_date.desc(), Answer.id.desc())).all()
    ]

    com_q = select(SessionComment)
    if lower is not None:
        # ``created_at`` is an ISO UTC instant written by ``traen.timezone.utc_stamp``; the bound
        # is the athlete-local start of ``since`` in the same form.
        com_q = com_q.where(SessionComment.created_at >= lower.isoformat())
    comment_rows = s.execute(com_q.order_by(SessionComment.created_at.desc(), SessionComment.id.desc())).scalars().all()
    planned = {
        row.id: row
        for row in s.execute(
            select(PlanSession).where(PlanSession.id.in_(sorted({c.session_id for c in comment_rows})))
        ).scalars()
    } if comment_rows else {}
    comments = []
    for c in comment_rows:
        session = planned.get(c.session_id)
        day = date_or_none(session.iso_week, session.day) if session is not None else None
        comments.append(InteractionComment(
            id=c.id, session_id=c.session_id, body=c.body, created_at=c.created_at,
            session_date=day.isoformat() if day is not None else None,
            session_title=session.title if session is not None else None,
            sport=session.sport if session is not None else None,
        ))

    view = InteractionsView(
        since=since.isoformat() if since is not None else None, check_ins=check_ins, answers=answers,
        comments=comments, session_reports=_session_reports(s, lower=lower),
    )
    return view.model_copy(update={"flags": word_flags(view)})


def _given_on(answer: Answer) -> str | None:
    """The athlete's day an answer was given or last changed, when that is not the day it is for
    (a late answer or a correction); None when they are the same day."""
    day = athlete_day_of_stamp(answer.created_at)
    return day.isoformat() if day is not None and day.isoformat() != answer.answer_date else None


def _check_ins(s: Session, *, since: dt.date | None, today: dt.date) -> list[CheckIn]:
    """Every question whose window reaches into the range, newest first, with its status
    on ``today``, how it is asked, and its unanswered asked days in the range, by
    ``traen.interactions.schedule`` (the one rule of which days a check-in is asked)."""
    q = select(Question).order_by(Question.created_at.desc(), Question.id.desc())
    if since is not None:
        q = q.where(Question.active_to >= since.isoformat())
    rows = s.execute(q).scalars().all()
    answered: dict[str, set[str]] = {}
    if rows:
        ids = [row.id for row in rows]
        for qid, day in s.execute(select(Answer.question_id, Answer.answer_date).where(Answer.question_id.in_(ids))):
            answered.setdefault(qid, set()).add(day)
    out: list[CheckIn] = []
    for row in rows:
        plan = schedule.schedule(s, row, since, today=today, answered=answered.get(row.id, set()))
        out.append(CheckIn(
            id=row.id, prompt=row.prompt, kind=row.kind, active_from=row.active_from, active_to=row.active_to,
            why=row.why, look_when=row.look_when,
            status=store.check_in_status(row.active_from, row.active_to, today=today),
            asked=schedule.describe(row),
            missing_days=[d.isoformat() for d in plan.days("missing")],
            not_done_days=[d.isoformat() for d in plan.days("not_done")] if plan.asked_on == "sessions" else None,
            next_asked=plan.next_asked.isoformat() if plan.asked_on == "sessions" and plan.next_asked else None,
        ))
    return out


def _session_reports(s: Session, *, lower: dt.datetime | None) -> list[InteractionSessionReport]:
    """The reports written on or after ``lower`` or on an activity that started then, newest
    activity first, each with its activity's day on the athlete's calendar, sport and title.

    **By when the athlete wrote, as well as when the session was.** ``list_interactions``
    is "the athlete's own input since a date", and a report can be written any time: the
    words written today about a run a month ago — "my achilles has hurt since this run" —
    and the health flag they raise used to be outside the default read, which selected on
    the activity's start alone (the pipeline bug hunt's BH-15). ``lower`` is the athlete-
    local start of the window's first day, so the bound on ``updated_at`` is in their days
    too. The row keeps the activity's own date; one statement, joined, whatever the window
    holds."""
    q = (
        select(
            SessionReport, ActivityResult.started_at, ActivityResult.duration_minutes,
            ActivityResult.sport_type, ActivityResult.title, RawActivity.provider_activity_id,
        )
        .join(ActivityResult, ActivityResult.raw_activity_id == SessionReport.raw_activity_id)
        .join(RawActivity, RawActivity.id == ActivityResult.raw_activity_id)
    )
    if lower is not None:
        q = q.where(or_(ActivityResult.started_at >= lower, SessionReport.updated_at >= lower))
    rows = s.execute(q.order_by(ActivityResult.started_at.desc(), RawActivity.provider_activity_id)).all()
    reports: list[InteractionSessionReport] = []
    for row in rows:
        report = row.SessionReport
        view = report_view(row.provider_activity_id, report, row.duration_minutes)
        reports.append(InteractionSessionReport(
            **view.model_dump(), date=athlete_day(row.started_at).isoformat(),
            sport=getattr(row.sport_type, "value", str(row.sport_type)), title=row.title,
        ))
    return reports


# ── the flags ────────────────────────────────────────────────────────────────
#
# The health words are the health-report vocabulary's (``ILLNESS_TERMS`` and ``INJURY_TERMS``
# of ``traen.interactions.health_words``) and the energy signs its ``ENERGY_PHRASES``, each
# read by its own rules: ``negated`` and the zero score beside a word.
# What the flag needs beyond those lists is added here, for the flag alone (the lists
# once also served a load watch, which is gone):
#
# - **Danish.** The athlete writes it as often as English, and neither list holds a Danish
#   word. A word is letters in any alphabet: ``[a-z]+`` cut "knæet" at the æ.
# - **Phrases** (their list from a retired text, ``b5ff3d60:docs/mcp/coaching-identity.md``; E-S27) that
#   no health word carries on its own: palpitations, fainting, a tight chest, shortness of
#   breath, numbness, dark urine, a pop, a leg that cannot bear weight.
# - **Negation inside the clause.** ``negated`` reads the three words before a term, across
#   any punctuation, so "No fever. Pain in my calf" reported nothing; it is read here inside
#   the term's own clause. It also does not know a contraction ("doesn't hurt"), "neither …
#   nor", "free of", "negative for" or a Danish negation, which are added; and a negation
#   of something else ("no improvement in the pain") negates nothing.
# - **Training talk is not a report.** "The pain cave", "the last rep hurt", "water
#   temperature 17C", "starving after the long ride": a pointer that fires on every hard
#   session or open-water swim is one the reader learns to skip. Those idioms are blanked
#   before the text is read (:func:`_masked`), which keeps every offset — and the rules that
#   read them — where the athlete wrote it.

_LETTERS_RE = re.compile(r"[^\W\d_]+")
#: A word with its apostrophes, so a contraction ("doesn't", "didn’t") is one word.
_WORD_APOS_RE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")
#: Where a clause ends: a sentence or list mark (a decimal point or comma — "7.5/10",
#: "7,5/10" — is not one), a line, "but" or "and", "men" or "og". "Or" and "eller" are not:
#: "no pain or swelling" negates both.
_CLAUSE_END_RE = re.compile(r"[.,](?=\s|$)|[;!?\n]|\b(?:but|and|men|og)\b", re.IGNORECASE)

#: Negations ``negated`` does not know: an auxiliary's contraction written without
#: its apostrophe (one with it is read by :data:`_NOT_AUXILIARIES`), "neither … nor", and
#: Danish.
_MORE_NEGATIONS = frozenset({
    "dont", "doesnt", "didnt", "isnt", "wasnt", "arent", "werent", "havent", "hasnt", "hadnt", "neither", "nor",
    "ikke", "ingen", "intet", "uden", "aldrig", "hverken", "nul",
})
#: The auxiliaries whose "n't" negates what follows ("doesn't hurt", "didn't have a fever",
#: "haven't been sick"). A modal's does not: "can't shake the flu" reports one.
_NOT_AUXILIARIES = frozenset({"do", "does", "did", "is", "was", "are", "were", "have", "has", "had", "ai"})
#: Two words that negate what follows: "free of pain", "negative for covid", "fri for smerter".
_NEGATING_PAIRS = frozenset({("free", "of"), ("free", "from"), ("negative", "for"), ("negativ", "for"), ("fri", "for")})

#: Danish words for an illness or a fever, pain or an injury — the health words in the
#: athlete's other language. Whole words; "sygt" (slang: "insanely") is not "syg", and
#: "hævet" is left out because it also means raised ("hævet puls", "hævede tempoet").
DANISH_HEALTH_WORDS = frozenset({
    "feber", "feberen", "febril", "feberagtig", "syg", "syge", "sygdom", "sygdommen", "forkølet", "forkølelse",
    "forkølelsen", "influenza", "corona", "covid", "opkast", "diarré", "diarre", "omgangssyge",
    "ondt", "smertefuld", "smertefulde", "smertefuldt", "forstuvet", "forstuvede", "forstuvning", "forstrækning",
    "forstrakt", "fibersprængning", "hævelse", "hævelsen", "hævelser", "skavank", "skavanker", "betændt", "brækket",
    # A dull ache ("det murrer i knæet", the running-problem question), tender to the touch and morning
    # stiffness (site signs; E-S235). "Øm" and "ømhed" stay out, as "sore" does: muscle soreness after a session.
    "murrer", "murrede", "murrende", "trykøm", "trykømt", "trykømme", "trykømhed", "trykømheden", "morgenstivhed",
    "morgenstivheden",
})
#: A Danish word ending in one of these names pain, an injury or an inflammation, alone or
#: in a compound: "smerter", "knæsmerter", "lægskade", "senebetændelse", "halsbetændelse".
DANISH_HEALTH_ENDINGS = (
    "smerte", "smerter", "smerten", "smerterne", "skade", "skaden", "skader", "skaderne", "skadet", "skadede",
    "betændelse", "betændelsen",
)

#: Between a joint and how it is ("knee feels a bit unstable", "achilles is still stiff"): no
#: negation can sit here, so "the knee is not unstable" reads nothing.
_JOINT_FILLER = (
    r"(?:(?:is|was|are|were|feels?|felt|feeling|still|always|really|so|quite|a|bit|very|slightly|kind\s+of)\s+){0,3}"
)
_DANISH_JOINT_FILLER = r"(?:(?:er|var|føles|føltes|virker|virkede|lidt|helt|stadig|så|meget)\s+){0,3}"
#: Health reports in more than one word, as an athlete writes them (English, then Danish),
#: and the Danish health words said in two: what the flag points at, never advice. "Chest
#: pain" is here so it reads as itself rather than as "pain". Left out on purpose:
#: "breathless" (effort talk), "numb" (cold hands) and "chest" alone (a chest strap, a
#: chest press).
HEALTH_PHRASES: tuple[str, ...] = (
    r"chest\s+pains?", r"palpitations?", r"irregular\s+heart\s*beats?", r"heart\s+(?:skipping|skipped|fluttering)",
    r"skipped\s+beats?", r"fainted", r"fainting", r"(?:felt|feel|feeling|nearly|almost)\s+faint",
    r"near[\s-]+faint\w*", r"passed\s+out", r"blacked\s+out",
    r"tight(?:ness)?\s+(?:in\s+(?:my|the)\s+)?chest", r"chest\s+(?:tightness|pressure)",
    r"chest\s+(?:felt|feels|was|is|got)\s+tight", r"shortness\s+of\s+breath", r"(?:difficulty|trouble)\s+breathing",
    r"numbness", r"pins\s+and\s+needles",
    # The running-problem question's phrases (E-S235), each with a joint, so the trail or tired legs read
    # nothing: giving way (not "giving way to" traffic), giving out or buckling, unstable, or locking (not
    # "locked out" a lift, "locked in" a pace); morning stiffness, and a joint or tendon named stiff.
    r"(?:knees?|ankles?|hips?|joints?)\s+(?:(?:just|suddenly|nearly|almost|kind\s+of|has|had|keeps|kept)\s+)?"
    r"(?:giving|gave|gives|give)\s+way(?!\s+to\b)",
    r"(?:knees?|ankles?|hips?)\s+(?:(?:just|suddenly|nearly|almost|kind\s+of)\s+)?"
    r"(?:gave\s+out|gives\s+out|giving\s+out|buckled|buckles|buckling)",
    r"(?:knees?|ankles?|hips?|joints?|shoulders?)\s+" + _JOINT_FILLER + r"unstable\b",
    r"instability\s+(?:in|of)\s+(?:my|the|both)\s+(?:(?:left|right)\s+)?(?:knees?|ankles?|hips?|shoulders?)\b",
    r"(?:knees?|hips?|ankles?|joints?|back)\s+(?:(?:is|was|are|were|keeps|kept|started|has\s+been|have\s+been)\s+)?"
    r"(?:locking|locked|locks)(?:\s+up)?(?!\s+out\b)"
    r"(?!\s+in\s+(?:(?:the|a|my|on)\s+)?(?:pace|effort|rhythm|groove|tempo|speed|cadence|power|watts)\b)",
    r"morning\s+stiffness",
    r"(?:achilles|knees?|ankles?|hips?|heels?|joints?|plantar\s+fascia)\s+" + _JOINT_FILLER + r"stiff(?:ness)?\b",
    r"stiff\s+(?:achilles|knees?|ankles?|heels?|joints?)\b",
    r"(?:dark\s+)?(?:brown|red|black|cola[\s-]+colou?red)\s+(?:urine|pee|wee)", r"dark\s+(?:urine|pee|wee)",
    r"blood\s+in\s+(?:my\s+|the\s+)?(?:urine|pee|wee|stool|poo)", r"(?:felt|heard)\s+(?:a\s+)?(?:pop|snap)",
    r"(?:can['’]?t|cannot|couldn['’]?t|could\s+not|unable\s+to)\s+(?:bear|put|take)\s+(?:any\s+)?weight",
    r"hjertebanken", r"hjerteflimmer", r"uregelmæssig\s+hjerterytme", r"ekstraslag", r"besvim\w*",
    r"(?:trykken|stramhed|stramning)\s+(?:for|i)\s+brystet", r"brystet\s+(?:strammede|strammer|snørede|snører)",
    r"åndenød", r"vejrtrækningsbesvær", r"følelsesløshed\w*",
    r"(?:mørk|mørkebrun|brun|rød|colafarvet)\s+urin", r"blod\s+i\s+(?:urinen|tisset|afføringen)",
    r"(?:hørte|mærkede|følte)\s+et\s+(?:smæld|knæk|pop)", r"(?:kan|kunne)\s+ikke\s+støtte\s+på",
    r"(?:har|havde|haft|fik|fået)\s+(?:lidt\s+|let\s+|høj\s+)?temperatur", r"hæve(?:t|de)\s+op",
    r"kast(?:e|ede|er)\s+op", r"tynd\s+mave",
    r"(?:knæ(?:et)?|ankel(?:en)?|anklen|hofte(?:n)?|ryg(?:gen)?)\s+(?:\w+\s+)?"
    r"(?:svigt(?:er|ede|et)|g(?:iver|av)\s+efter|lås(?:er|te|t|ede|et)\b|g(?:år|ik)\s+i\s+baglås)",
    r"(?:knæ(?:et)?|ankel(?:en)?|anklen|hofte(?:n)?|skulder(?:en)?)\s+" + _DANISH_JOINT_FILLER + r"ustabil\w*",
    r"ustabil\w*\s+(?:i|på)\s+(?:knæet|anklen|hoften|skulderen)",
    r"(?:achillessenen|akillessenen|knæet|anklen|hoften|hælen)\s+" + _DANISH_JOINT_FILLER + r"stiv\w*",
    r"stiv\w*\s+i\s+(?:achillessenen|akillessenen|knæet|anklen|hoften|hælen)",
)
#: The energy-availability warning signs in Danish — the vocabulary's ``ENERGY_PHRASES``' own
#: signs (Mountjoy et al. 2023): a missed period, weight loss, persistent hunger or eating
#: too little, dizziness, always being cold, a bone-stress injury.
DANISH_ENERGY_PHRASES: tuple[str, ...] = (
    r"(?:udeblevet|udeblevne|manglende|uregelmæssig|ingen)\s+(?:menstruation|mens)",
    r"(?:menstruation(?:en)?|mensen)\s+(?:er\s+)?udebl\w*", r"(?:mistet|misset)\s+min\s+(?:menstruation|mens)",
    r"ikke\s+(?:fået|haft)\s+(?:min\s+)?(?:menstruation|mens)",
    r"tabt\s+mig", r"taber\s+mig", r"tabe\s+mig", r"tabt\s+(?:\d+(?:[.,]\d+)?\s*)?(?:kg|kilo)", r"vægttab\w*",
    r"altid\s+sulten", r"sulten\s+hele\s+tiden", r"konstant\s+sulten",
    r"spiser\s+for\s+lidt", r"spist\s+for\s+lidt", r"spr(?:inger|unget)\s+måltider(?:\s+over)?",
    r"fryser\s+(?:hele\s+tiden|altid)", r"altid\s+(?:kold|frossen)",
    r"svimmel(?:t|hed|heden)?", r"ør\s+i\s+hovedet", r"træthedsbrud\w*", r"stressfraktur\w*",
    r"(?:lav|nedsat|ingen|mindre|mistet)\s+(?:sexlyst|libido|lyst\s+til\s+sex)",
    r"(?:ingen|færre|sjældnere|mistet|mindre)\s+morgenrejsning(?:er)?", r"rejsningsproblem\w*",
)


def _alternation(phrases: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(phrases) + r")\b", re.IGNORECASE)


_HEALTH_PHRASE_RE = _alternation(HEALTH_PHRASES)
_DANISH_ENERGY_RE = _alternation(DANISH_ENERGY_PHRASES)

#: The efforts an athlete says hurt. Not "one": "the left one hurts" is a knee.
_EFFORTS = r"(?:reps?|intervals?|sets?|efforts?|climbs?|hills?|sprints?|laps?|finish|kick|sessions?|workouts?|races?)"
#: Between an effort and its "hurt": a verb of being or an intensifier ("the intervals were
#: really painful").
_EFFORT_FILLER = (
    r"(?:(?:was|were|is|are|felt|feel|feels|got|gets|really|so|properly|proper|absolutely|seriously|quite|bloody|"
    r"badly|all|very)\s+){0,2}"
)
#: Between a muscle group and its ache ("legs still ache", "quads are a bit aching").
_ACHE_FILLER = r"(?:(?:is|are|was|were|feel|feels|felt|still|really|so|all|slightly|bit|a|kind\s+of)\s+){0,3}"
_DANISH_EFFORTS = (
    r"(?:intervallerne|intervallet|intervaller|interval|bakkerne|bakken|bakker|bakke|spurterne|spurten|spurter|"
    r"spurt|gentagelserne|gentagelsen|gentagelser|gentagelse|sættene|sættet|sæt|serierne|serien|serier|serie|"
    r"omgangene|omgangen|omgange|omgang)"
)
#: What makes an effort's hurt a place on the body, so a report: an object or a site after
#: it ("hurt my knee", "painful on the achilles", "ondt i knæet", "ondt på ydersiden").
_NO_SITE = r"(?!\s+(?:my|me|his|her|the|a|an|both|left|right|in|on|for|at|around|behind|under|across|through)\b)"
_NO_DANISH_SITE = r"(?!\s+(?:i|på|under|bag|ved|over|omkring)\b)"
#: An injury site just before a muscle group ("calf muscles ache", "hamstring muscle aching"): the soreness
#: masks do not apply after one. One fixed-width look-behind per word.
_NOT_AFTER_SITE = "".join(rf"(?<!{site} )" for site in (
    "calf", "calves", "shin", "shins", "hamstring", "hamstrings", "groin", "achilles", "hip", "back", "adductor",
    "adductors", "soleus", "foot", "arch",
))
#: A place on the body after an ache, so a report ("legs ache in the knees", "quads ache above my
#: knee"); a preposition alone is no site ("legs aching for the final 5 km", "legs ache at the end").
_BODY_PARTS = (
    r"(?:knee|kneecap|ankle|achilles|calf|calves|shin|hip\s+flexor|hip|hamstring|groin|foot|feet|heel|toe|arch|"
    r"back|it\s*band|itb|tendon|joint|bone|patella|tibia|plantar|shoulder|elbow|wrist)"
)
_NO_BODY_SITE = (
    r"(?!\s+(?:(?:in|on|at|around|behind|under|across|through|of|near|above|below)\s+)?"
    r"(?:(?:my|me|his|her|the|a|an|both)\s+)?(?:(?:left|right|lower|upper|inner|outer)\s+)?"
    + _BODY_PARTS + r"(?:e?s)?\b)"
)
#: Words that are not what they look like — training talk using a health or energy word
#: for something else, and a negation of something else — each blanked (the ``w`` group)
#: before the text is read. An effort that hurt is talk unless a site follows
#: (:data:`_NO_SITE`: "the climb hurt my knee", "gjorde ondt i knæet").
TRAINING_TALK: tuple[re.Pattern[str], ...] = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"\b(?P<w>pain)\s+caves?\b",
    r"\b(?:such\s+a|what\s+a)\s+(?P<w>pain)\b", r"\ba\s+(?P<w>pain)\s+to\b",
    r"\b" + _EFFORTS + r"\s+" + _EFFORT_FILLER + r"(?P<w>hurt|hurts|hurting|painful)\b" + _NO_SITE,
    r"\b(?P<w>painful)\s+(?:\w+\s+)?" + _EFFORTS + r"\b" + _NO_SITE,
    r"\b" + _DANISH_EFFORTS + r"\s+(?:\w+\s+){0,2}?(?P<w>ondt)\b" + _NO_DANISH_SITE,
    r"\b(?P<w>injur(?:y|ies))[\s-]+prevent\w*",
    # The soreness after a session in the big muscles or all over: "legs ache after the squats", "aching quads".
    # A site ("my calf aches", "calf muscles ache", "the knee is aching", a shoulder) is a report.
    _NOT_AFTER_SITE + r"\b(?:legs?|quads?|glutes?|muscles?|arms?|everything|body)\s+" + _ACHE_FILLER
    + r"(?P<w>ache|aches|aching)\b" + _NO_BODY_SITE,
    r"\b(?P<w>aching)\s+(?:legs?|quads?|glutes?|muscles?|arms?|body)\b",
    _NOT_AFTER_SITE + r"\bmuscle\s+(?P<w>aches?|aching)\b",
    # A Danish verb the athlete negates after it ("knæet svigtede ikke", "det murrer ikke i knæet").
    r"\b(?P<w>murrer|murrede|svigter|svigtede|svigtet|låser|låste|låst|giver|gav)\s+(?:ikke|aldrig)\b",
    r"\b(?P<w>flu|covid|corona|influenza)[\s-]+(?:jabs?|shots?|vaccines?|vaccinations?|boosters?|vaccinated)\b",
    r"\b(?:vaccin\w*|jabs?|shots?)\s+(?:mod|against|for)\s+(?P<w>flu|covid|corona|influenza)\b",
    r"\b(?P<w>covid|corona)[\s-]+(?:test|tests|testen)\s+(?:was\s+|is\s+|came\s+back\s+|var\s+|er\s+)?negati\w*",
    r"\b(?P<w>sick)\s+(?:workout|session|ride|run|climb|descent|views?|splits?|pace|effort|intervals?)\b",
    r"\b(?P<w>sick)\s+(?:of|and\s+tired)\b",
    r"\b(?P<w>syg)\s+(?:tur|træning|bakke|udsigt|fart)\b",
    r"\b(?P<w>ill)-(?:fitting|timed|advised|judged|prepared|suited|tempered)\b",
    r"\bdet\s+(?P<w>skader)\s+ikke\b",
    r"\b(?P<w>starving)\s+(?:after|post)\b(?!\s+(?:every|each|all|most)\b)",
    r"\b(?P<w>no\s+period)\s+of\b",
    # A negation of something else — a change, a relief — rather than of the word after
    # it: "no improvement in the pain", "ingen bedring i smerterne". Its negating word goes.
    r"\b(?P<w>no|not|ingen|ikke)\s+(?:improvement|change|relief|difference|better|only|bedring|forbedring|ændring|"
    r"lindring|forskel|bedre|kun)\b",
))
_TEMPERATURE_RE = re.compile(r"\btemperature\b", re.IGNORECASE)
#: The words that make "temperature" the body's ("a temperature", "my temperature", "had
#: temperature") within the two before it; or a fever reading just after ("temperature
#: 38.5"). Anything else is the weather or the water.
_BODY_TEMPERATURE = frozenset({
    "a", "my", "body", "slight", "elevated", "raised", "have", "has", "had", "having", "got",
})
_FEVER_READING_RE = re.compile(r"\A\W*(?:[^\W\d]+\W+){0,2}?(?:37[.,][5-9]|3[89](?:[.,]\d)?|4[0-2](?:[.,]\d)?)(?!\d)")


def _masked(text: str) -> str:
    """``text`` with what is not a report blanked (:data:`TRAINING_TALK`, and a
    "temperature" that is not the body's), each blanked word replaced by spaces of its
    own length — so every offset stays where the athlete wrote it."""
    spans = [m.span("w") for pattern in TRAINING_TALK for m in pattern.finditer(text)]
    for m in _TEMPERATURE_RE.finditer(text):
        before = {w.lower() for w in _WORD_APOS_RE.findall(text[:m.start()])[-2:]}
        if not before & _BODY_TEMPERATURE and not _FEVER_READING_RE.match(text[m.end():]):
            spans.append(m.span())
    chars = list(text)
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    return "".join(chars)


def _negated(clause: str, start: int, end: int) -> bool:
    """Whether the clause's own words say the opposite of ``clause[start:end]``: the
    one negation rule (``negated``: "no fever", "pain-free"), read inside the
    clause, and the negations it does not know — a contraction ("doesn't hurt", "didn’t
    have a fever"), "neither … nor", "free of" and Danish ("ingen smerter", "ikke syg")."""
    if negated(clause, start, end):
        return True
    before = [w.lower().replace("’", "'") for w in _WORD_APOS_RE.findall(clause[:start])]
    near = before[-NEGATION_REACH:]
    if any(w in _MORE_NEGATIONS or (w.endswith("n't") and w[:-3] in _NOT_AUXILIARIES) for w in near):
        return True
    return any(pair in _NEGATING_PAIRS for pair in list(zip(before, before[1:]))[-NEGATION_REACH:])


_ENGLISH_HEALTH_WORDS = frozenset(ILLNESS_TERMS + INJURY_TERMS)


def _health_candidates(text: str) -> list[tuple[int, int]]:
    """Every place ``text`` names a health problem, before negation: the health-report
    vocabulary's English words, the Danish ones (a compound by its ending), and the phrases."""
    spans = [m.span() for m in _HEALTH_PHRASE_RE.finditer(text)]
    for m in _LETTERS_RE.finditer(text):
        word = m.group(0).lower()
        if word in _ENGLISH_HEALTH_WORDS or word in DANISH_HEALTH_WORDS or word.endswith(DANISH_HEALTH_ENDINGS):
            spans.append(m.span())
    return spans


def _energy_candidates(text: str) -> list[tuple[int, int]]:
    """Every place ``text`` names an energy-availability warning sign, before negation:
    the vocabulary's energy-availability phrases (``ENERGY_PHRASE_RE``) and their Danish."""
    return [m.span() for m in ENERGY_PHRASE_RE.finditer(text)] + [m.span() for m in _DANISH_ENERGY_RE.finditer(text)]


def _words(text: str, candidates, *, skip_zero_scored: bool) -> list[str]:
    """What ``candidates`` finds in the masked ``text`` (:func:`_masked`) that its own
    clause does not negate — nor, with ``skip_zero_scored``, score zero beside it ("pain 0/10",
    ``zero_scored``) — as the athlete wrote it (lower-cased), in the order
    written, each once. A word inside a phrase reads as the phrase: "chest pain", not
    "pain"."""
    masked = _masked(text or "")
    # Each candidate's clause starts after the last clause end before it; a phrase that
    # spans a clause end ("pins and needles") is read in the clause it starts in.
    ends = [m.end() for m in _CLAUSE_END_RE.finditer(masked)]
    found = candidates(masked)
    # A word inside a phrase goes before the negation is read, so a negated phrase takes its
    # word with it: "no sign of chest pain" reads nothing, not "pain".
    outer = [(s, e) for s, e in found if not any(o != (s, e) and o[0] <= s and e <= o[1] for o in found)]
    kept: list[tuple[int, int]] = []
    for start, end in outer:
        i = bisect.bisect_right(ends, start)
        offset = ends[i - 1] if i else 0
        clause, s, e = masked[offset:], start - offset, end - offset
        if _negated(clause, s, e) or (skip_zero_scored and zero_scored(clause, s, e)):
            continue
        kept.append((start, end))
    return list(dict.fromkeys(" ".join(masked[s:e].lower().split()) for s, e in sorted(kept)))


def health_words(text: str) -> list[str]:
    """The words in the athlete's own text that report a health problem — an illness or
    a fever, pain or an injury, or a red flag of the referral line — in English or
    Danish, in the order written, each once. A word its clause negates ("no fever",
    "pain-free", "doesn't hurt", "ingen smerter") or scores zero ("pain 0/10") reports
    nothing, and neither does training talk ("the pain cave", "the last rep hurt")."""
    return _words(text, _health_candidates, skip_zero_scored=True)


def energy_words(text: str) -> list[str]:
    """The energy-availability warning signs the athlete's own text names
    (the vocabulary's ``ENERGY_PHRASES``, and the same signs in Danish), in the order written,
    each once — negations and training talk ("starving after the long ride") skipped."""
    return _words(text, _energy_candidates, skip_zero_scored=False)


def _comment_day(created_at: str) -> str:
    """The day on the athlete's calendar a comment was written (``created_at`` is UTC text,
    dated by ``traen.timezone.athlete_day_of_stamp``); text that is no ISO stamp keeps its
    own first ten characters."""
    day = athlete_day_of_stamp(created_at)
    return day.isoformat() if day is not None else created_at[:10]


def word_flags(view: InteractionsView) -> list[WordFlag]:
    """One flag per kind of word an item's text holds — comments, answers, and the notes
    of each session report the athlete entered (the deleted agents' transcriptions,
    source ``routine``, are listed but are not their words) — newest first. Call inside the
    athlete's scope: a comment's day is theirs."""
    items: list[tuple[str, str, str, str]] = [
        (_comment_day(c.created_at), "comment", str(c.id), c.body) for c in view.comments
    ]
    items += [(a.date, "answer", a.question_id, a.value) for a in view.answers]
    for report in view.session_reports:
        if report.source == "routine":
            continue
        fuelling = report.fuelling
        texts = (report.notes, fuelling.fuelling_note if fuelling else None, fuelling.gi_note if fuelling else None)
        # One line per field: a negation in the notes never reaches into the GI note.
        items.append((report.date, "session_report", report.activity_key, "\n".join(t for t in texts if t)))
    flags: list[WordFlag] = []
    for day, source, ref, text in items:
        for flag, words in (("health", health_words(text)), ("energy", energy_words(text))):
            if words:
                flags.append(WordFlag(flag=flag, date=day, source=source, ref=ref, words=words))
    return sorted(flags, key=lambda f: f.date, reverse=True)
