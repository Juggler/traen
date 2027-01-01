"""Made-up minimal items, one per kind, for the format and envelope tests. No athlete text."""

from __future__ import annotations

I1, I2, I3 = "i_aaaaaaaaaaa1", "i_bbbbbbbbbbb2", "i_ccccccccccc3"
#: A planned session's id: an assessment's session, which a test that writes one seeds done.
S1 = "s_assessed01"

MINIMAL: dict[str, dict] = {
    "week": {"kind": "week", "status": "set", "week": "2026-W48", "role": "hold", "intent": "keep the long run"},
    "goal": {
        "kind": "goal", "status": "planned", "title": "Autumn 10k", "on": "2026-12-06", "priority": "A",
        "target": "under 40 min", "role": "the season's A race",
    },
    "schedule": {
        "kind": "schedule", "status": "standing", "schedule_type": "dates", "title": "Cabin week",
        "starts_on": "2027-02-06", "ends_on": "2027-02-14",
    },
    "profile": {"kind": "profile", "status": "standing", "profile_type": "limit", "title": "No open water alone"},
    "phase": {
        "kind": "phase", "status": "set", "title": "Base", "starts_on": "2026-11-23", "ends_on": "2026-12-20",
        "purpose": "aerobic volume", "rhythm": "3 up, 1 down", "method": {"run": "easy mileage", "all": "sleep"},
    },
    "rule": {
        "kind": "rule", "status": "in_force", "title": "No hills", "rule_class": "plan", "set_by": "clinician",
        "sports": ["run"], "review_on": "2026-12-01", "limit": "flat routes", "reason": "calf",
        "lifts_when": "four weeks pain free",
    },
    "fact": {
        "kind": "fact", "status": "standing", "said_on": "2026-11-20", "said_by": "athlete",
        "quote": "made-up words",
    },
    "hypothesis": {
        "kind": "hypothesis", "status": "open", "claim": "made-up claim", "check_on": "2026-12-10",
        "evidence": "two weeks", "would_change": "the long run",
    },
    "episode": {
        "kind": "episode", "status": "active", "episode_type": "injury", "site": "left calf",
        "onset": "2026-11-10", "next_check_on": "2026-11-30", "rests_on": I2, "current_state": "sore",
    },
    "review": {"kind": "review", "status": "written", "about": "2026-W47", "on": "2026-11-23",
               "what_happened": "a quiet week"},
    "assessment": {"kind": "assessment", "status": "written", "session": S1, "outcome": "partly", "next": "repeat",
                   "why": "the last two reps faded"},
    "note": {"kind": "note", "status": "open", "title": "Shoes", "text": "made-up note"},
    "ask": {"kind": "ask", "status": "open", "question": "how is the calf?", "waits_on": "athlete"},
}

#: A goal without a race: what an ongoing one states while it is planned.
ONGOING_GOAL: dict = {
    "kind": "goal", "status": "planned", "goal_type": "habit", "title": "Train three days a week",
    "review_on": "2027-01-06", "target": "three days with a session in most weeks, whatever the sport",
    "role": "kept beside the running",
    "measures": [{"measure": "weekly_sessions", "sport": "all", "at_least": 3}],
}

#: The other two types of a schedule entry: the time each weekday holds, and a session tied to one.
WEEK_TIME: dict = {
    "kind": "schedule", "status": "standing", "schedule_type": "time",
    "day_minutes": {"mon": 45, "tue": 60, "wed": 45, "fri": 0, "sat": 150},
}
FIXED_SESSION: dict = {
    "kind": "schedule", "status": "standing", "schedule_type": "fixed", "title": "Rowing club", "weekday": "tue",
    "sport": "other", "minutes": 75, "coached": True,
}


#: The same items as an author writes them in YAML, by hand: unquoted ``on:`` keys and a week's
#: ``role: off``, which YAML 1.1 would read as booleans. ``YAML_OVERRIDES`` is what differs from
#: ``MINIMAL``.
YAML_EXAMPLES: dict[str, str] = {
    "week": "kind: week\nstatus: set\nweek: 2026-W48\nrole: off\nintent: keep the long run\n",
    "goal": (
        "kind: goal\nstatus: planned\ntitle: Autumn 10k\non: 2026-12-06\npriority: A\n"
        "target: under 40 min\nrole: the season's A race\n"
    ),
    "schedule": (
        "kind: schedule\nstatus: standing\nschedule_type: dates\ntitle: Cabin week\nstarts_on: 2027-02-06\n"
        "ends_on: 2027-02-14\n"
    ),
    "profile": "kind: profile\nstatus: standing\nprofile_type: limit\ntitle: No open water alone\n",
    "phase": (
        "kind: phase\nstatus: set\ntitle: Base\nstarts_on: 2026-11-23\nends_on: 2026-12-20\n"
        "purpose: aerobic volume\nrhythm: 3 up, 1 down\nmethod:\n  run: easy mileage\n  all: sleep\n"
    ),
    "rule": (
        "kind: rule\nstatus: in_force\ntitle: No hills\nrule_class: plan\nset_by: clinician\nsports: [run]\n"
        "review_on: 2026-12-01\nlimit: flat routes\nreason: calf\nlifts_when: four weeks pain free\n"
    ),
    "fact": "kind: fact\nstatus: standing\nsaid_on: 2026-11-20\nsaid_by: athlete\nquote: made-up words\n",
    "hypothesis": (
        "kind: hypothesis\nstatus: open\nclaim: made-up claim\ncheck_on: 2026-12-10\nevidence: two weeks\n"
        "would_change: the long run\n"
    ),
    "episode": (
        "kind: episode\nstatus: active\nepisode_type: injury\nsite: left calf\nonset: 2026-11-10\n"
        f"next_check_on: 2026-11-30\nrests_on: {I2}\ncurrent_state: sore\n"
    ),
    "review": "kind: review\nstatus: written\nabout: 2026-W47\non: 2026-11-23\nwhat_happened: a quiet week\n",
    "assessment": (f"kind: assessment\nstatus: written\nsession: {S1}\noutcome: partly\nnext: repeat\n"
                   "why: the last two reps faded\n"),
    "note": "kind: note\nstatus: open\ntitle: Shoes\ntext: made-up note\n",
    "ask": "kind: ask\nstatus: open\nquestion: how is the calf?\nwaits_on: athlete\n",
}
YAML_OVERRIDES: dict[str, dict] = {"week": {"role": "off"}}

#: A gate as one was stored before the kind was retired (WORKLOG D260): the raw content of a row a
#: test inserts directly, since no write path makes one any more.
STORED_GATE: dict = {
    "kind": "gate", "status": "open", "title": "Long run ready", "about": I1, "check": "90 min easy",
    "if_pass": "add tempo", "if_not": "hold", "measures": [], "after_the_fact": False,
}
