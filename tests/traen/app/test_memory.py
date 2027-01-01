"""Memory (``/api/memory``, ``traen.app.memory``): everything the coach keeps about the athlete is on it.

The first test holds that by construction: an item of every kind with every field of its format filled, so a
field a format gains fails it until the item here names it, and passes once the read shows it. Made-up words only.
"""

from __future__ import annotations

import datetime as dt
import json
import re

import pytest
from sqlalchemy import select

from tests.traen.plan_items.examples import MINIMAL, STORED_GATE
from tests.traen.plan_items.seed import seed_gate, seed_item, seed_stored
from traen.app import memory
from traen.chat import compaction, store
from traen.db.coach_chat_models import CoachTurn, CoachWakeUp
from traen.db.coach_models import PlanSession, PlanWeek, new_write_id
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.interactions_models import Answer, Question
from traen.db.plan_item_models import PlanItemRevision
from traen.db.second_opinion_models import SecondOpinion
from traen.db.session import session_scope
from traen.pages.dashboard.cited import ID_TOKEN
from traen.schemas.plan_items import ITEM_FORMATS, canonical, parse_item
from traen.timezone import utc_stamp

TODAY = dt.date(2026, 11, 25)
NOW = dt.datetime(2026, 11, 25, 9, 0, tzinfo=dt.UTC)
IDS = {kind: f"i_full{kind[:8]:x<8}" for kind in ITEM_FORMATS}
CSS = {"measure": "threshold", "anchor": "css"}

#: One item of each kind, every field of its format filled; "SAYS …" is a text that must reach the screen.
FULL: dict[str, dict] = {
    "schedule": {"kind": "schedule", "status": "standing", "schedule_type": "dates", "title": "SAYS schedule title",
                 "starts_on": "2026-11-20", "ends_on": "2026-12-02", "minutes": 45, "sports_closed": ["swim", "bike"],
                 "note": "SAYS schedule note"},
    "profile": {"kind": "profile", "status": "ended", "after_the_fact": True, "profile_type": "limit",
                "title": "SAYS profile title", "note": "SAYS profile note"},
    "week": {"kind": "week", "status": "set", "after_the_fact": True, "week": "2026-W48", "role": "hold",
             "hours": {"min": 8, "max": 9.5}, "intent": "SAYS week intent"},
    "goal": {"kind": "goal", "status": "done", "after_the_fact": True, "title": "SAYS goal title", "on": "2026-10-04",
             "priority": "A", "activity_key": "12345", "official_time_s": 4 * 3600 + 36 * 60 + 12,
             "target_time_s": 4 * 3600 + 30 * 60, "measures": [CSS], "goal_type": "event",
             "supports": [{"capability": "SAYS goal capability", "why": "SAYS goal why"}],
             "target": "SAYS goal target", "role": "SAYS goal role", "course": "SAYS goal course",
             "sources": "SAYS goal sources"},
    "phase": {"kind": "phase", "status": "set", "after_the_fact": True, "title": "SAYS phase title",
              "starts_on": "2026-11-16", "ends_on": "2026-12-20", "purpose": "SAYS phase purpose",
              "rhythm": "SAYS phase rhythm", "fuelling": "SAYS phase fuelling", "planned_tests": "SAYS phase tests",
              "method": {"run": "SAYS phase method run", "all": "SAYS phase method all"}},
    "rule": {"kind": "rule", "status": "in_force", "after_the_fact": True, "title": "SAYS rule title",
             "rule_class": "restriction", "set_by": "clinician", "sports": ["run", "bike"], "review_on": "2026-12-01",
             "episode": IDS["episode"], "phase": IDS["phase"], "limit": "SAYS rule limit", "reason": "SAYS rule reason",
             "lifts_when": "SAYS rule lifts", "protects": "SAYS rule protects", "missing_report": "SAYS rule missing"},
    "fact": {"kind": "fact", "status": "superseded", "after_the_fact": True, "said_on": "2026-11-20",
             "said_by": "clinician", "relayed": True, "quote": "SAYS fact quote",
             "window": {"starts_on": "2026-11-20", "ends_on": "2026-12-02", "sports_closed": ["swim"]},
             "declares": {"name": "height_cm", "value": 181}, "superseded_by": IDS["note"],
             "context": "SAYS fact context"},
    "hypothesis": {"kind": "hypothesis", "status": "supported", "after_the_fact": True,
                   "claim": "SAYS hypothesis claim", "check_on": "2026-12-10", "measures": [CSS],
                   "evidence": "SAYS hypothesis evidence", "would_change": "SAYS hypothesis change",
                   "outcome": "SAYS hypothesis outcome"},
    "episode": {"kind": "episode", "status": "resolved", "after_the_fact": True, "episode_type": "illness",
                "site": "SAYS episode site", "onset": "2026-11-10", "next_check_on": "2026-11-30",
                "closed_on": "2026-11-18", "rests_on": IDS["fact"], "current_state": "SAYS episode state"},
    "review": {"kind": "review", "status": "written", "after_the_fact": True, "about": IDS["phase"], "on": "2026-11-23",
               "deviations": [{"session": "s_ride000001", "cause": "life", "note": "SAYS review deviation"}],
               "lessons": [{"text": "SAYS review lesson", "changed": IDS["rule"]}], "facts": [IDS["fact"]],
               "what_happened": "SAYS review text"},
    "note": {"kind": "note", "status": "open", "after_the_fact": True, "card": True,
             "about": IDS["goal"], "on": "2026-11-22", "title": "SAYS note title", "text": "SAYS note text"},
    "ask": {"kind": "ask", "status": "answered", "after_the_fact": True, "question": "SAYS ask question",
            "waits_on": "other", "due_on": "2026-11-29", "hypotheses": [IDS["hypothesis"]],
            "answer": "SAYS ask answer"},
    "assessment": {"kind": "assessment", "status": "written", "after_the_fact": True, "session": "s_ride000001",
                   "outcome": "partly", "next": "repeat",
                   "why": "SAYS assessment why", "next_note": "SAYS assessment next"},
}

#: The rest of the athlete's own week, whose types hold different fields: the most each day holds, a session tied to a
#: weekday, and days not set yet.
OWN_WEEK: list[dict] = [
    {"kind": "schedule", "status": "standing", "after_the_fact": True, "schedule_type": "time",
     "day_minutes": {"mon": 60, "tue": 60, "wed": 0, "sun": 150}},
    {"kind": "schedule", "status": "standing", "schedule_type": "fixed", "title": "Rowing club", "weekday": "tue",
     "sport": "other", "minutes": 75, "coached": True},
    {"kind": "schedule", "status": "ended", "schedule_type": "dates", "title": "Lake warm enough",
     "when": "some time in May", "minutes": "usual"},
]
#: A goal with no event: the fields an event has none of (no goal has both).
FULL_ONGOING: dict = {
    "kind": "goal", "status": "done", "title": "Swim 400 m without a stop", "goal_type": "skill", "on": "2026-11-20",
    "review_on": "2026-12-01", "target": "in the lake, twice", "role": "SAYS ongoing role", "rests_on": IDS["fact"],
    "outcome": "SAYS ongoing outcome",
}


def _read(mine, today: dt.date = TODAY):
    with session_scope(mine) as s:
        return memory.build_memory(s, as_of=today, generated_at=NOW)


def _entry(page, item_id: str):
    return next(e for e in page.entries if e.id == item_id)


def _fields(entry) -> dict[str, str | list[str]]:
    return {f.label: f.text if f.text is not None else f.items for f in entry.fields}


def _revise(session, item_id: str, content: dict, *, revision: int, ago: int, reason: str = "New.",
            author: str = "mcp") -> None:
    session.add(PlanItemRevision(item_id=item_id, revision=revision, content=content, author=author, reason=reason,
                                 write_id=new_write_id(), ts=dt.datetime.now(dt.UTC) - dt.timedelta(days=ago)))
    session.flush()


@pytest.fixture
def mine(engine):
    """The database inside one athlete's scope, as a request reads it (this directory's tests run fail-closed)."""
    with use_athlete(DEFAULT_ATHLETE_ID):
        yield engine


@pytest.fixture
def full(mine):
    with session_scope(mine) as s:
        s.add(PlanWeek(iso_week="2026-W48", revision=1))
        s.flush()
        s.add(PlanSession(id="s_ride000001", iso_week="2026-W48", ordinal=0, title="Long ride", prescription={},
                          revision=1))
        for kind, content in FULL.items():
            seed_item(s, IDS[kind], content, reason=f"SAYS {kind} change")
    return _read(mine)


@pytest.mark.parametrize("kind", list(ITEM_FORMATS))
def test_every_field_of_every_kind_reaches_the_screen(full, kind):
    content, entry = FULL[kind], _entry(full, IDS[kind])
    filled = set(content).union(*({"goal": [FULL_ONGOING], "schedule": OWN_WEEK}.get(kind, [])))
    assert filled == set(ITEM_FORMATS[kind].model_fields) - {"id"}, "a new field: fill it in FULL"
    shown = entry.model_dump_json()
    for text in re.findall(r"SAYS [a-z ]+", json.dumps(content)):
        assert text in shown, text
    assert entry.changed.reason == f"SAYS {kind} change"
    # The words of the fields that are no text: none reads as it is stored.
    assert _fields(entry).items() >= {
        "schedule": {"Time": "45 min", "Can't train": "Swim, bike"},
        "profile": {"Type": "Limit", "Written afterwards": "Yes"},
        "week": {"Hours": "8–9:30 h", "Written afterwards": "Yes"},
        "goal": {"Priority": "A", "Target time": "4:30:00", "Official time": "4:36:12", "Written afterwards": "Yes",
                 "Your coach builds": "SAYS goal capability: SAYS goal why"},
        "phase": {"Method (run)": "SAYS phase method run", "Method (all sports)": "SAYS phase method all"},
        "rule": {"Type": "Restriction", "Set by": "Clinician", "Sports": "Run, bike", "Review": "Tue 1 Dec",
                 "Injury or illness": [IDS["episode"]], "Phase": [IDS["phase"]]},
        "fact": {"Said by": "Clinician", "Retold, not word for word": "Yes", "Applies": "20 Nov – 2 Dec, no swim",
                 "Sets on your profile": "Height: 181 cm", "Replaced by": [IDS["note"]]},
        "hypothesis": {"Written afterwards": "Yes"},
        "episode": {"Type": "Illness", "Next check": "Mon 30 Nov", "Rests on": [IDS["fact"]]},
        "review": {"What you said": [IDS["fact"]], "Learned": "SAYS review lesson",
                   "Went otherwise": "“Long ride”, life: SAYS review deviation", "About": [IDS["phase"]],
                   "Mentions": [IDS["rule"]]},
        "note": {"About": [IDS["goal"]]},
        "ask": {"Waits on": "Someone else", "Tests": [IDS["hypothesis"]]},
        "assessment": {"Outcome": "Partly achieved", "Next time": "Repeat", "Written afterwards": "Yes"},
    }[kind].items()
    assert not ID_TOKEN.search(" ".join(filter(None, [entry.title, entry.body, *(f.text for f in entry.fields)])))


def test_an_ongoing_goal_says_its_type_its_review_and_its_outcome(mine):
    """An event says its priority; a goal with no event says how it is judged. An event's own type goes without
    saying."""
    open_goal = {**FULL_ONGOING, "status": "planned", "on": None, "outcome": None, "rests_on": None}
    with session_scope(mine) as s:
        seed_item(s, IDS["fact"], FULL["fact"])
        seed_item(s, "i_goalswim0001", FULL_ONGOING)
        seed_item(s, "i_goalswim0002", {k: v for k, v in open_goal.items() if v is not None})
        seed_item(s, "i_goalrace0001", MINIMAL["goal"])
    page = _read(mine)
    done, planned = _entry(page, "i_goalswim0001"), _entry(page, "i_goalswim0002")
    assert (done.state, str(done.on), done.in_use) == ("Done", "2026-11-20", False)
    assert _fields(done) == {"Type": "Skill", "Review": "Tue 1 Dec", "Role": "SAYS ongoing role",
                             "Rests on": [IDS["fact"]], "Outcome": "SAYS ongoing outcome"}
    assert (planned.state, planned.on, planned.in_use) == ("Skill", None, True)
    assert "Type" not in _fields(_entry(page, "i_goalrace0001"))


def test_the_athletes_own_week_reads_as_their_profile_says_it(mine):
    """Each type by the fields it has: the usual week as runs of days that hold the same, a fixed session told apart
    by its weekday, days not set yet in the athlete's words."""
    with session_scope(mine) as s:
        for n, content in enumerate(OWN_WEEK):
            seed_item(s, f"i_ownweek0000{n}", content)
    page = _read(mine)
    usual, club, lake = (_entry(page, f"i_ownweek0000{n}") for n in range(3))
    assert (usual.title, usual.state, usual.in_use) == ("Time per day", None, True)
    assert _fields(usual) == {"At most": "Mon and Tue 1 h, Wed 0 min, Sun 2:30 h", "Written afterwards": "Yes"}
    assert (club.title, club.state) == ("Rowing club", "Every Tuesday")
    assert _fields(club) == {"Sport": "Other", "Time": "1:15 h", "With a coach": "Yes"}
    assert (lake.title, lake.state, lake.in_use, lake.on) == ("Lake warm enough", "Ended", False, None)
    assert _fields(lake) == {"When": "Some time in May", "Time": "As usual"}


def test_a_limit_a_preference_and_equipment_say_which_they_are(mine):
    """Once, as the entry's state, while it counts."""
    own = {"limit": "No open water alone", "preference": "Long sessions before lunch", "equipment": "Rowing machine"}
    with session_scope(mine) as s:
        for n, (kind, title) in enumerate(own.items()):
            seed_item(s, f"i_ownentry000{n}", {"kind": "profile", "status": "standing", "profile_type": kind,
                                               "title": title})
    page = _read(mine)
    for n, (kind, title) in enumerate(own.items()):
        entry = _entry(page, f"i_ownentry000{n}")
        assert (entry.title, entry.state, entry.in_use, _fields(entry)) == (title, kind.capitalize(), True, {})


def test_a_value_alone_is_told_apart_from_the_athletes_words(mine):
    """A typed height is a figure on the Profile. Who the athlete is, is said on no other screen, and a quote that
    states a value may say more beside it: both stay among their words."""
    values = {"height_cm": (181, "Height: 181 cm"), "weight_kg": (70.5, "Weight: 70.5 kg"),
              "born_on": ("1990-02-01", "Born on: 1990-02-01"), "resting_hr": (50, "Resting HR: 50 bpm"),
              "hrv_ms": (60, "HRV: 60 ms")}
    words = {"descriptor": ("Made-up rower", "Made-up rower"),
             "weight_kg": (70.5, "I weigh 70.5 kg, and my calf has been sore since Tuesday.")}
    said = [(name, *what, "stated_value") for name, what in values.items()]
    said += [(name, *what, "fact") for name, what in words.items()]
    with session_scope(mine) as s:
        for n, (name, value, quote, _) in enumerate(said):
            seed_item(s, f"i_saidvalue00{n}", {**MINIMAL["fact"], "quote": quote,
                                               "declares": {"name": name, "value": value}})
    page = _read(mine)
    assert [_entry(page, f"i_saidvalue00{n}").kind for n in range(len(said))] == [kind for *_, kind in said]


def test_a_stretch_of_the_athletes_days_is_past_once_its_week_is(mine):
    """As the brief reads it: this week's Monday is the line."""
    stretch = {**FULL["schedule"], "starts_on": "2026-11-16"}
    with session_scope(mine) as s:
        seed_item(s, "i_stretch00001", {**stretch, "ends_on": "2026-11-22"})
        seed_item(s, "i_stretch00002", {**stretch, "ends_on": "2026-11-23", "minutes": 0})
    page = _read(mine)
    gone, on = _entry(page, "i_stretch00001"), _entry(page, "i_stretch00002")
    assert (gone.in_use, gone.state) == (False, "Past") and (on.in_use, on.state) == (True, None)
    assert _fields(on)["Time"] == "No time"


def test_a_kinds_own_day_state_and_recording(full):
    seen = {e.kind: (e.on and str(e.on), e.until and str(e.until), e.state, e.in_use) for e in full.entries}
    assert seen == {
        "schedule": ("2026-11-20", "2026-12-02", None, True),
        "profile": (None, None, "Ended", False),
        "week": ("2026-11-23", "2026-11-29", "Hold", True),
        "goal": ("2026-10-04", None, "Done", False),
        "phase": ("2026-11-16", "2026-12-20", "Now", True),
        "rule": (None, None, None, True),
        "fact": ("2026-11-20", None, "Superseded", False),
        "hypothesis": ("2026-12-10", None, "Supported", False),
        "episode": ("2026-11-10", "2026-11-18", "Resolved", False),
        "review": ("2026-11-23", None, None, True),
        "note": ("2026-11-22", None, None, True),
        "ask": ("2026-11-29", None, "Answered", False),
        "assessment": (None, None, None, True),
    }
    assert _entry(full, IDS["goal"]).activity == "12345"
    assert [m.label for m in _entry(full, IDS["goal"]).measures] == ["CSS"]
    assert _entry(full, IDS["review"]).title == "Review of SAYS phase title"


def test_a_retired_kind_and_a_row_no_format_takes_are_shown_as_stored(mine):
    """A gate (retired, D260), content with a field no format has, a value of an odd shape, and content that is
    no object: each an entry, none a failed screen."""
    with session_scope(mine) as s:
        seed_gate(s, "i_gate00000001", STORED_GATE)
        seed_stored(s, "i_oldrule00001", {**MINIMAL["rule"], "retired_field": "kept words",
                                          "odd": [{"a": 1, "b": ["x", {"c": None}]}, 3], "review_on": 5}, is_open=True)
        seed_stored(s, "i_oddphase0001", {"kind": "phase", "status": "set", "title": None, "starts_on": "soon",
                                          "ends_on": 7, "method": "plain", "measures": "none"}, is_open=True)
        seed_stored(s, "i_oddweek00001", {"kind": "week", "status": "set", "week": "2026-W99", "role": None,
                                          "hours": {"min": 8}}, is_open=True)
        seed_stored(s, "i_oddreview001", {"kind": "review", "status": "written", "about": None,
                                          "deviations": ["words", {"note": "a note"}], "lessons": "one"}, is_open=False)
        seed_stored(s, "i_oddfact00001", {"kind": "fact", "status": "standing", "quote": "q", "said_on": "2026-02-31",
                                          "window": {"ends_on": "2026-11-01"}, "declares": {"name": "new_one",
                                                                                            "value": 4}}, is_open=True)
    page = _read(mine)
    gate = _entry(page, "i_gate00000001")
    assert (gate.title, gate.body, gate.state, gate.in_use) == ("Long run ready", "90 min easy", "Retired", False)
    assert _fields(gate)["If pass"] == "Add tempo"
    rule = _fields(_entry(page, "i_oldrule00001"))
    assert rule["Retired field"] == "Kept words" and rule["Odd"].startswith("A: 1; B: ") and rule["Review"] == "5"
    assert _fields(_entry(page, "i_oddphase0001")) == {"Starts": "Soon", "Ends": "7", "Method": "Plain"}
    assert _fields(_entry(page, "i_oddfact00001"))["Said"] == "2026-02-31"
    assert len(page.entries) == 6


def test_a_text_reads_its_ids_in_words_and_links_what_it_names(mine):
    """An id in a sentence reads as what it names, whatever the kind (the athlete may read them all here), and the
    entry lists it once under Mentions; an id the store does not hold is a word, and no link."""
    with session_scope(mine) as s:
        seed_item(s, "i_fact00000001", {**MINIMAL["fact"], "quote": "The calf is fine."})
        s.add(Question(id="q_5e5e84ee7c", prompt="How is  the calf?", kind="scale_0_10", active_from="2026-11-20",
                       active_to="2026-11-30", cadence="daily", channel="card", why="after i_fact00000001",
                       source="mcp", created_at=utc_stamp()))
        seed_item(s, "i_note00000001", {
            **MINIMAL["note"], "text": "From i_fact00000001 and q_5e5e84ee7c; i_gone00000001 and s_gone000001 went."})
    page = _read(mine)
    note = _entry(page, "i_note00000001")
    assert note.body == ("From “The calf is fine.” and “How is the calf?”; an item and a removed session went.")
    assert _fields(note) == {"Mentions": ["i_fact00000001", "q_5e5e84ee7c"]}
    assert _fields(_entry(page, "q_5e5e84ee7c"))["Why"] == "After “The calf is fine.”"


def test_an_id_that_starts_a_line_or_a_quote_is_read_like_any_other(mine):
    """The code review of 12-25: the ids were sought in the texts' JSON, where the ``n`` of an escaped line break
    or the ``c`` of an escaped quote stood against the id, so a planned session read as removed and a cited item
    was not linked."""
    with session_scope(mine) as s:
        s.add(PlanWeek(iso_week="2026-W48", revision=1))
        s.flush()
        s.add(PlanSession(id="s_ride000001", iso_week="2026-W48", ordinal=0, title="Long ride", prescription={},
                          revision=1))
        seed_item(s, "i_fact00000001", {**MINIMAL["fact"], "quote": "The calf is fine."})
        seed_item(s, "i_note00000001", {
            **MINIMAL["note"], "text": "Moved:\ns_ride000001, for \u201ci_fact00000001\u201d"})
    note = _entry(_read(mine), "i_note00000001")
    assert "Long ride" in note.body and "removed" not in note.body
    assert _fields(note) == {"Mentions": ["i_fact00000001"]}


def test_a_write_landing_while_memory_is_read_breaks_nothing(mine, monkeypatch):
    """The code review of 12-25: the changes were read after the items, so an item written between the two had a
    change no entry named, and the page failed."""
    with session_scope(mine) as s:
        seed_item(s, "i_note00000001", MINIMAL["note"])
    written = []

    def then_a_write(read):
        def run(*args, **kwargs):
            out = read(*args, **kwargs)
            if not written:
                written.append(True)
                with session_scope(mine) as other:
                    seed_item(other, "i_note00000002", MINIMAL["note"])
            return out
        return run

    for name in ("every_item", "recent_revisions"):
        monkeypatch.setattr(memory, name, then_a_write(getattr(memory, name)))
    page = _read(mine)
    assert written and {c.item_id for c in page.changes} <= {e.id for e in page.entries}


def test_check_ins_with_their_answers(mine):
    def ask(s, ident, kind, first, last, **more):
        s.add(Question(id=ident, prompt=f"Question {ident[-1]}?", kind=kind, active_from=first, active_to=last,
                       channel="card", source="mcp", created_at=utc_stamp(), **{"cadence": "daily", **more}))
        s.flush()

    with session_scope(mine) as s:
        ask(s, "q_000001", "scale_0_10", "2026-11-20", "2026-11-30")
        ask(s, "q_000002", "bool", "2026-10-01", "2026-10-05", cadence="once")
        ask(s, "q_000003", "text", "2026-12-01", "2026-12-05")
        for question, day, value in (("q_000001", "2026-11-24", "3"), ("q_000001", "2026-11-25", "0"),
                                     ("q_000002", "2026-10-02", "yes"), ("q_000003", "2026-12-01", "made-up words")):
            s.add(Answer(question_id=question, answer_date=day, value=value, source="dashboard",
                         created_at=utc_stamp()))
    page = _read(mine)
    scale, once, text = (_entry(page, f"q_00000{n}") for n in (1, 2, 3))
    assert [(str(a.on), a.text) for a in scale.answers] == [("2026-11-25", "0"), ("2026-11-24", "3")]
    assert (scale.in_use, scale.state, str(scale.on), str(scale.until)) == (True, None, "2026-11-20", "2026-11-30")
    assert _fields(scale) == {"Asked": "Every day", "Answered with": "0 to 10"}
    assert [a.text for a in once.answers] == ["Yes"] and (once.in_use, once.state) == (False, "Ended")
    assert [a.text for a in text.answers] == ["made-up words"] and text.state == "Not started"


def test_the_chats_summary_is_the_current_epochs(mine):
    config = compaction.Config("made-up-model", "high", "made up", [], "made up")
    with session_scope(mine) as s:
        assert not [e for e in memory.build_memory(s, as_of=TODAY, generated_at=NOW).entries]
        thread = store.locked_thread(s, create=True)
        compaction.new_epoch(s, thread, number=1, kind="start", config=config, first_seq=1, summary=None)
        assert not [e for e in memory.build_memory(s, as_of=TODAY, generated_at=NOW).entries]
        for number, text in ((2, "An old summary."), (3, "**Said**\n\n- Mornings suit best.")):
            compaction.new_epoch(s, thread, number=number, kind="nightly", config=config, first_seq=1,
                                 summary={"type": "compaction", "content": text})
    (entry,) = _read(mine).entries
    assert (entry.kind, entry.body, entry.in_use) == ("conversation", "**Said**\n\n- Mornings suit best.", True)


def test_what_counts_comes_first_in_each_kinds_own_order(mine):
    """Goals by their day; facts from the newest back; an ended window, a past week and a closed item after what
    counts, the latest changed first."""
    with session_scope(mine) as s:
        for ident, on, status in (("i_goal00000001", "2027-06-01", "planned"),
                                  ("i_goal00000002", "2026-12-06", "planned"),
                                  ("i_goal00000003", "2026-06-01", "done")):
            seed_item(s, ident, {**MINIMAL["goal"], "on": on, "status": status})
        for ident, on, ends_on in (("i_fact00000001", "2026-11-01", None), ("i_fact00000002", "2026-11-20", None),
                                   ("i_fact00000003", "2026-11-22", "2026-11-22"),
                                   ("i_fact00000004", "2026-11-10", "2026-11-23")):
            window = {"starts_on": "2026-11-20", "ends_on": ends_on, "sports_closed": []} if ends_on else None
            seed_item(s, ident, {**MINIMAL["fact"], "said_on": on, "window": window})
        seed_item(s, "i_week00000047", {**MINIMAL["week"], "week": "2026-W47"})
        seed_item(s, "i_week00000048", MINIMAL["week"])
    entries = _read(mine).entries
    assert [(e.id[-2:], e.in_use) for e in entries if e.kind == "goal"] == [("02", True), ("01", True), ("03", False)]
    assert [(e.id[-2:], e.in_use) for e in entries if e.kind == "fact"] == [
        ("02", True), ("04", True), ("01", True), ("03", False)]
    assert [(e.id[-2:], e.in_use) for e in entries if e.kind == "week"] == [("48", True), ("47", False)]
    assert _entry(_read(mine), "i_week00000047").state == "Hold"


def test_a_fact_the_athlete_did_not_say_says_who_did(mine):
    with session_scope(mine) as s:
        for ident, who in (("i_fact00000001", "athlete"), ("i_fact00000002", "clinician")):
            seed_item(s, ident, {**MINIMAL["fact"], "said_by": who})
    assert [_entry(_read(mine), f"i_fact0000000{n}").state for n in (1, 2)] == [None, "Clinician"]


# ── the changes ──────────────────────────────────────────────────────────────


def test_a_change_says_who_why_and_what_changed_as_shown(mine):
    """Compared as shown: a "not stated" now left out is no change; a stored word reads in words on both sides
    (a planner's rule before D259); a predecessor that is no JSON object reads as none, never a failed screen."""
    rule = {**MINIMAL["rule"], "set_by": "not stated"}
    stored = canonical(parse_item({**rule, "id": "i_rule00000001"}))
    phase = {**MINIMAL["phase"], "rhythm": "3 up, 1 down"}
    with session_scope(mine) as s:
        seed_item(s, "i_rule00000001", rule, revision=2, reason="After i_phase0000001, as asked (i_phase0000001).")
        _revise(s, "i_rule00000001", {**stored, "set_by": "planner"}, revision=1, ago=2)
        seed_item(s, "i_phase0000001", phase, revision=2, reason="Rhythm reworded.")
        _revise(s, "i_phase0000001", {**canonical(parse_item({**phase, "id": "i_phase0000001"})),
                                      "rhythm": "4 up, 1 down", "fuelling": "not stated"}, revision=1, ago=3)
        seed_item(s, "i_note00000001", {**MINIMAL["note"], "status": "withdrawn"}, revision=2)
        _revise(s, "i_note00000001", [1, 2], revision=1, ago=4)
    page = _read(mine)
    latest = {c.item_id: c for c in page.changes if not c.created}
    rule_change = latest["i_rule00000001"]
    assert [(f.field, f.before, f.after) for f in rule_change.fields] == [("Set by", "Your Claude", None)]
    assert (rule_change.author, rule_change.reason) == ("Other source", "After “Base”, as asked.")
    assert [(f.field, f.before, f.after) for f in latest["i_phase0000001"].fields] == [
        ("Rhythm", "4 up, 1 down", "3 up, 1 down")]
    assert latest["i_note00000001"].withdrawn and latest["i_note00000001"].fields == []
    added = [c for c in page.changes if c.created]
    assert {c.author for c in added} == {"Your Claude"} and all(not c.fields for c in added)
    assert [c.on for c in page.changes] == sorted((c.on for c in page.changes), reverse=True)
    assert page.changes_total == len(page.changes) == 6
    assert _entry(page, "i_rule00000001").changed.version == 2


def test_the_changes_carry_fifty_and_count_the_rest(mine):
    with session_scope(mine) as s:
        for n in range(memory.CHANGES_CARRIED + 7):
            seed_item(s, f"i_rule{n:08d}", {**MINIMAL["rule"], "title": f"Rule {n}"})
    page = _read(mine)
    assert (len(page.entries), len(page.changes), page.changes_total) == (57, memory.CHANGES_CARRIED, 57)


@pytest.mark.parametrize(("stored", "label"), [
    ("mcp", "Your Claude"), ("operator", "By hand"), ("chatgpt", "Another assistant"), ("test_seed", "Other source"),
])
def test_each_stored_author_reads_as_a_sessions_changes_name_it(mine, stored, label):
    """F-2: one table names an author on every screen."""
    with session_scope(mine) as s:
        seed_item(s, "i_ruleauthor01", MINIMAL["rule"])
        s.execute(select(PlanItemRevision)).scalar_one().author = stored
    page = _read(mine)
    assert [c.author for c in page.changes] == [label] and page.entries[0].changed.author == label


def test_the_route_serves_the_athletes_own_memory(engine, monkeypatch):
    """``/api/memory`` reads as the athlete the caller is: nothing of Alice's is Bob's, and no answer of it is
    stored (``page_cache`` holds no row of it, and the browser is told to keep none)."""
    from fastapi.testclient import TestClient

    from traen.app.server import build_app
    from traen.db.tenancy import provision_user

    alice = provision_user("alice-memory@example.com")
    provision_user("bob-memory@example.com")
    with use_athlete(alice), session_scope(engine) as s:
        seed_item(s, "i_fact00000001", {**MINIMAL["fact"], "quote": "Alice's words"})
        s.add(Question(id="q_000001", prompt="Alice's question?", kind="text", active_from="2026-11-20",
                       active_to="2026-11-30", cadence="daily", channel="card", source="mcp", created_at=utc_stamp()))
        thread = store.locked_thread(s, create=True)
        compaction.new_epoch(s, thread, number=1, kind="nightly", first_seq=1,
                             config=compaction.Config("made-up-model", "high", "made up", [], "made up"),
                             summary={"type": "compaction", "content": "Alice's chat"})
    with TestClient(build_app()) as client:
        assert client.get("/api/memory").status_code == 401
        monkeypatch.setenv("DEV_SUBJECT", "alice-memory@example.com")
        mine = client.get("/api/memory")
        assert mine.status_code == 200 and "memory_build;dur=" in mine.headers["server-timing"]
        assert {e["kind"] for e in mine.json()["entries"]} == {"fact", "check_in", "conversation"}
        monkeypatch.setenv("DEV_SUBJECT", "bob-memory@example.com")
        theirs = client.get("/api/memory")
        assert theirs.json()["entries"] == [] and theirs.json()["changes"] == [] and "Alice" not in theirs.text


def _seed_opinion(session, opinion_id: str, *, starts: dt.date, days: int, **values) -> None:
    row = {"caller": "coach", "decision": "block", "status": "done", "model": "anthropic:claude-opus-5-6",
           "asked": {"draft": "SAYS draft", "told": "SAYS told", "reasons": "SAYS reasons"}, **values}
    session.add(SecondOpinion(id=opinion_id, starts_on=starts, ends_on=starts + dt.timedelta(days=days), **row))


def test_a_second_opinion_shows_every_point_and_what_the_coach_did(mine):
    """What was asked, what the reader said and what came of it, nothing left out: every text stored with one reaches
    the screen, and an id in it reads as what it names."""
    point = {"stake": "SAYS stake", "smallest_change": "SAYS change", "watch": "SAYS watch.", "watch_by": "2026-12-09",
             "dose": "SAYS dose", "evidence": "SAYS theme (Strong)", "withdrawn_because": None}
    report = {"own_view": {"stands": "SAYS stands", "aim": "SAYS aim", "load": "SAYS load", "key_sessions": "SAYS key",
                           "unknown": ["SAYS unknown"]},
              "points": [{"n": 1, "weight": "material", "test": "limit", "about": "SAYS first",
                          "read": "SAYS the rule i_rulenohills0", **point},
                         {"n": 2, "weight": "choice", "test": None, "about": "SAYS second", "read": "x", **point},
                         {"n": 3, "weight": "material", "test": "date", "about": "SAYS third", "read": "x", **point,
                          "withdrawn_because": "fact: SAYS settled"}],
              "reasons_read": True, "checked": ["SAYS checked"], "not_verified": ["SAYS unverified"]}
    answers = [{"point": 1, "did": "changed", "why": "SAYS earlier", "at": "2026-11-20T09:00:00+00:00", "by": "coach"},
               {"point": 1, "did": "kept", "why": "SAYS why", "at": "2026-11-21T09:00:00+00:00", "by": "coach"}]
    with session_scope(mine) as session:
        seed_item(session, "i_rulenohills0", {**MINIMAL["rule"], "title": "No hills"})
        _seed_opinion(session, "o_1", starts=TODAY, days=28, report=report, answers=answers, material=1, choices=1,
                      withdrawn=1, kept=1)
    entry = _entry(_read(mine), "o_1")
    assert (entry.title, entry.body, entry.state, entry.in_use) == (
        "A training block", "1 problem raised, 1 other way to do it", "1 not answered", True)
    assert (entry.on, entry.until) == (TODAY, TODAY + dt.timedelta(days=28))
    point_labels = ["Rests on", "At stake", "Could change", "Watch for", "Your coach"]
    assert [f.label for f in entry.fields] == [
        "Problem raised", *point_labels, "Another way", *point_labels, "Settled", "Its own view", "Would ask",
        "Checked", "Could not check", "Asked by", "The draft", "The reasons", "Passed on", "Read by"]
    said = [f.text for f in entry.fields]
    assert said[1].startswith("SAYS the rule “No hills”") and said[4] == "SAYS watch, by Wed 9 Dec"
    assert (said[5], said[11]) == ("Kept the plan: SAYS why", "No answer yet")
    shown = "\n".join(f.text for f in entry.fields)
    for text in re.findall(r"SAYS \w+", json.dumps([report, answers[1], "SAYS draft", "SAYS told", "SAYS reasons"])):
        assert text in shown, text


def _said(**over) -> dict:
    return {"n": 1, "weight": "choice", "test": None, "about": "x", "read": "x", "stake": "x", **over}


NO_POINTS = {"own_view": {"stands": "x", "aim": "", "load": "", "key_sessions": "", "unknown": []}, "points": [],
             "checked": [], "not_verified": []}


@pytest.mark.parametrize(("points", "body", "first"), [
    ([_said(short_of="it names no test")], "1 weaker point", "Weaker point"),
    # Settled by the reasons is not the same as nothing raised.
    ([_said(withdrawn_because="fact: x")], "All it raised was settled by your coach's reasons", "Settled"),
])
def test_a_second_opinion_says_no_more_than_was_raised(mine, points, body, first):
    with session_scope(mine) as session:
        _seed_opinion(session, "o_1", starts=TODAY, days=20, report={**NO_POINTS, "points": points})
    entry = _entry(_read(mine), "o_1")
    assert (entry.body, entry.fields[0].label) == (body, first)
    assert entry.fields[-1].text.endswith("It can be wrong.")


@pytest.mark.parametrize(("values", "body", "labels"), [
    ({"status": "queued"}, "Waiting to be read", ["Asked by", "The draft", "The reasons", "Passed on", "Read by"]),
    ({"status": "failed", "error": "internal"},
     "It could not be finished. Your coach goes on without it.", None),
    ({"status": "done", "report": NO_POINTS}, "No problem raised", None),
])
def test_a_second_opinion_without_points_says_how_it_ended(mine, values, body, labels):
    with session_scope(mine) as session:
        _seed_opinion(session, "o_1", starts=TODAY - dt.timedelta(days=30), days=20, **values)
    entry = _entry(_read(mine), "o_1")
    assert (entry.body, entry.state, entry.in_use) == (body, None, False)  # its days are over
    assert labels is None or [f.label for f in entry.fields] == labels


def _follow_up(session, ref: str, note: str, **values) -> None:
    row = {"awaited": False, "latest": dt.date(2026, 11, 28), "created_at": dt.datetime(2026, 11, 23, 9), **values}
    session.add(CoachWakeUp(id=f"wake_{ref:0>10}", note=note, **row))


def test_a_follow_up_says_what_the_coach_looks_at_when_and_when_the_athlete_hears(mine):
    """Open ones the soonest first; what brings one forward and what a note names, in words."""
    with session_scope(mine) as session:
        session.add(PlanWeek(iso_week="2026-W48", revision=1))
        session.flush()
        session.add(PlanSession(id="s_ride000001", iso_week="2026-W48", ordinal=0, title="Threshold 4 x 8 min",
                                prescription={}, revision=1))
        session.add(Question(id="q_000001", prompt="How is the calf?", kind="scale_0_10", active_from="2026-11-20",
                             active_to="2026-11-30", cadence="daily", channel="card", source="mcp",
                             created_at=utc_stamp()))
        _follow_up(session, "4", "does Saturday stand?", sooner="session", sooner_ref="s_ride000001", awaited=True)
        _follow_up(session, "3", "Is the calf (q_000001) easing?", sooner="answer", sooner_ref="q_000001",
                   sooner_level="<=3", latest=dt.date(2026, 11, 27))
        _follow_up(session, "2", "Pace after s_ride000001?", sooner="next", sooner_ref="run/race_prep",
                   latest=dt.date(2026, 12, 2))
        _follow_up(session, "1", "The camp.", latest=dt.date(2026, 12, 9))
        _follow_up(session, "5", "Gone from the plan.", sooner="session", sooner_ref="s_gone000001",
                   latest=dt.date(2026, 12, 10))
    shown = [(e.title, e.on, e.state, e.in_use, {f.label: f.text for f in e.fields})
             for e in _read(mine).entries if e.kind == "wake_up"]
    quiet, set_on = {"You hear back": "If it changes your plan or asks you something"}, {"Set": "Mon 23 Nov"}
    assert shown == [
        ("Is the calf easing?", dt.date(2026, 11, 27), None, True,
         {"Sooner": "Once “How is the calf?” is answered 3 or less", **quiet, **set_on}),
        ("Does Saturday stand?", dt.date(2026, 11, 28), None, True,
         {"Sooner": "After “Threshold 4 x 8 min”", "You hear back": "Yes, your coach said it would look", **set_on}),
        ("Pace after “Threshold 4 x 8 min”?", dt.date(2026, 12, 2), None, True,
         {"Sooner": "After the next race prep run session", **quiet, **set_on}),
        ("The camp.", dt.date(2026, 12, 9), None, True, {**quiet, **set_on}),
        ("Gone from the plan.", dt.date(2026, 12, 10), None, True,
         {"Sooner": "After a removed session", **quiet, **set_on})]


def test_a_follow_up_that_has_ended_says_how_and_when_the_latest_first(mine):
    with session_scope(mine) as session:
        thread = store.locked_thread(session, create=True)
        turn = CoachTurn(thread_id=thread.id, athlete_seq=1, status="done")
        session.add(turn)
        session.flush()
        for n, (ended, turn_id) in enumerate({"closed": None, "sooner": turn.id, "latest": turn.id,
                                              "reviewed": None}.items()):
            _follow_up(session, str(n), f"{ended}?", ended=ended, turn_id=turn_id,
                       ended_at=dt.datetime(2026, 11, 20 + n, 9))
    entries = [e for e in _read(mine).entries if e.kind == "wake_up"]
    assert [(e.title, e.state, e.on, e.until, e.in_use) for e in entries] == [
        (title, state, day, day, False) for title, state, day in (
            ("Reviewed?", "Settled in the weekly review", dt.date(2026, 11, 23)),
            ("Latest?", "Followed up", dt.date(2026, 11, 22)), ("Sooner?", "Followed up", dt.date(2026, 11, 21)),
            ("Closed?", "Closed", dt.date(2026, 11, 20)))]
    assert {f.label: f.text for f in entries[0].fields}["Latest day"] == "Sat 28 Nov"
