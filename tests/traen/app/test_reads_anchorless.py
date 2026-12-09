"""The anchorless athlete's reads say so loudly (audit §2.5).

`thresholds()` always reported an absent anchor; `training_load`, `week_review`
and `benchmarks` did not, so a coach read per-hour load and unclassified
sessions as facts about the athlete. `week_review` and `benchmarks` now carry one
line — derived from the transform's own threshold pass, beside the load-basis
note — and the line goes away once the sport has an anchor, the provisional LTHR
included. `training_load` states it the way every threshold tool does since the
toolkit evaluation (item 9): `anchors`, each load anchor's one status and what the
load does with it, a sport with no anchor saying its load is duration-based.
"""

from __future__ import annotations

import datetime as dt

from tests.traen.activity_fixtures import add_activity
from tests.traen.analytics.threshold_state.evidence_fixtures import protocol_activity, steady_series
from tests.traen.candidate_fixtures import add_candidate
from traen.analytics.zones_view import build_threshold_dict
from traen.app import tools
from traen.app.tools.reads import thresholds as thresholds_tool
from traen.db.context import use_athlete
from traen.db.models import (
    ActivityStream,
    AnchorId,
    AnchorSport,
)
from traen.db.session import open_session
from traen.db.tenancy import provision_user, use_subject
from traen.enums import HrSource, LoadBasis, SportType
from traen.schemas.streams import StreamPayload, encode_stream

SUBJECT = "github|alice"
RUN_LINE = "no usable run anchors as of the start of today — load is duration-based; see thresholds()"
BIKE_LTHR_LINE = (
    "no bike LTHR as of the start of today — a bike with only a summary (data_tier partial) is unclassified; "
    "see thresholds()"
)
PROVISIONAL_RUN_LINE = (
    "run load and classification rest on a PROVISIONAL LTHR (estimated from ordinary sessions, "
    "low confidence — not a training target); see thresholds()"
)
STEP_S = 5


def _seed_sessions(athlete_id, sessions: list[dict]) -> None:
    """Each entry: sport, days_ago (or `started`), minutes, load, basis, optional hr series."""
    with use_athlete(athlete_id), open_session() as s:
        for spec in sessions:
            started = spec.get("started") or (
                dt.datetime.now(dt.UTC).replace(hour=7, minute=0, second=0, microsecond=0)
                - dt.timedelta(days=spec["days_ago"])
            )
            hr = spec.get("hr")
            act = add_activity(
                s, started, sport=spec["sport"], minutes=spec["minutes"], load_score=spec["load"],
                load_basis=spec["basis"], avg_hr=round(sum(hr) / len(hr)) if hr else None,
                hr_source=HrSource.WRIST_OPTICAL if hr else None,
            )
            if hr:
                s.add(
                    ActivityStream(
                        activity_result_id=act.id,
                        step_s=STEP_S,
                        start_ts=started,
                        payload=encode_stream(StreamPayload(step_s=STEP_S, channels={"hr": hr})),
                    )
                )


def _seed_ftp(athlete_id) -> None:
    """Sanctioned direct candidate insert — test seeding only."""
    with use_athlete(athlete_id), open_session() as s:
        add_candidate(s, AnchorSport.CYCLING, AnchorId.FTP, 268.0, "W", dt.date.today() - dt.timedelta(days=5))


def _this_monday() -> dt.datetime:
    today = dt.date.today()
    monday = today - dt.timedelta(days=today.weekday())
    return dt.datetime(monday.year, monday.month, monday.day, 7, 0, tzinfo=dt.UTC)


def test_training_load_names_each_anchorless_sports_anchors_beside_the_basis_note():
    athlete = provision_user(SUBJECT)
    _seed_sessions(
        athlete,
        [
            {"sport": SportType.RUN, "days_ago": 7, "minutes": 50, "load": 45.0, "basis": LoadBasis.DURATION},
            {"sport": SportType.RUN, "days_ago": 14, "minutes": 50, "load": 45.0, "basis": LoadBasis.DURATION},
            {"sport": SportType.BIKE, "days_ago": 10, "minutes": 60, "load": 55.0, "basis": LoadBasis.DURATION},
        ],
    )
    with use_subject(SUBJECT):
        view = tools.training_load()
    (note,) = [n for n in view["notes"] if "duration basis" in n]
    assert "100 % of the load (3 sessions) is on the duration basis" in note
    anchors = {row["anchor"]: row for row in view["anchors"]}
    assert set(anchors) == {"ftp", "lthr_bike", "threshold_pace", "lthr_run"}  # no swim in the window
    for name, row in anchors.items():
        sport = "bike" if name in ("ftp", "lthr_bike") else "run"
        assert (row["sport"], row["status"]) == (sport, "unsupported"), name
        assert row["use"] == (
            f"load does not use it; no {sport} anchor scores load, so {sport} load is duration-based"
        ), name


def test_training_load_never_says_css_scores_a_swims_load():
    athlete = provision_user(SUBJECT)
    _seed_sessions(
        athlete, [{"sport": SportType.SWIM, "days_ago": 7, "minutes": 60, "load": 50.0, "basis": LoadBasis.DURATION}]
    )
    with use_subject(SUBJECT):
        view = tools.training_load()
    (css,) = view["anchors"]
    assert css["anchor"] == "css" and css["use"] == (
        "load does not use it: a swim's load is a flat rate on its full time, with or without a CSS"
    )


def test_week_review_reads_the_two_notes_as_one_sentence():
    athlete = provision_user(SUBJECT)
    _seed_sessions(
        athlete,
        [{"sport": SportType.RUN, "started": _this_monday(), "minutes": 50, "load": 45.0, "basis": LoadBasis.DURATION}],
    )
    with use_subject(SUBJECT):
        totals = tools.week_review()["totals"]
    assert totals["load_basis_note"] == (
        "100 % of the load (1 session) is on the duration basis — a flat per-hour rate (every swim, "
        f"and a session with nothing measured), not a measured intensity; {RUN_LINE}"
    )


def test_benchmarks_says_why_nothing_is_classified():
    athlete = provision_user(SUBJECT)
    _seed_sessions(
        athlete, [{"sport": SportType.RUN, "days_ago": 3, "minutes": 50, "load": 45.0, "basis": LoadBasis.DURATION}]
    )
    with use_subject(SUBJECT):
        view = tools.benchmarks("run")
    assert view["rows"] == [] and RUN_LINE in view["notes"]
    assert "no intent-classified run sessions" in view["note"]


def test_an_anchored_sport_gets_no_line_and_the_anchorless_one_still_does():
    athlete = provision_user(SUBJECT)
    _seed_ftp(athlete)
    _seed_sessions(
        athlete,
        [
            {"sport": SportType.BIKE, "started": _this_monday(), "minutes": 60, "load": 70.0, "basis": LoadBasis.POWER},
            {"sport": SportType.RUN, "days_ago": 4, "minutes": 50, "load": 45.0, "basis": LoadBasis.DURATION},
        ],
    )
    with use_subject(SUBJECT):
        bike_only = tools.training_load(sports=["bike"])
        both = tools.training_load()
        benchmarks_bike = tools.benchmarks("bike")
        totals = tools.week_review()["totals"]
    assert not any("no usable" in n for n in bike_only.get("notes", []))
    bike = {row["anchor"]: row for row in bike_only["anchors"]}
    assert set(bike) == {"ftp", "lthr_bike"}  # only the sport asked for
    assert (bike["ftp"]["status"], bike["ftp"]["use"]) == ("current", "load uses it")
    assert (bike["lthr_bike"]["status"], bike["lthr_bike"]["use"]) == ("unsupported", "load does not use it")
    every = {row["anchor"]: row for row in both["anchors"]}
    assert every["ftp"]["use"] == "load uses it"
    assert every["threshold_pace"]["use"].endswith("so run load is duration-based")
    assert not any("no usable" in n for n in benchmarks_bike.get("notes", []))
    # An FTP alone classes the bike's recorded rides, not a summary-only one: that is read on
    # average heart rate against the LTHR (29b's Should 3), and the line says so.
    assert BIKE_LTHR_LINE in benchmarks_bike["notes"]
    # The run four days ago lands in this week only late in the week; either
    # way the bike says only its LTHR line and the run, when present, says its line.
    if "run" not in {line.split("\t")[0] for line in totals["by_sport"].splitlines()[1:]}:
        assert totals["load_basis_note"] == BIKE_LTHR_LINE
    else:
        assert totals["load_basis_note"].endswith(f"{RUN_LINE}; {BIKE_LTHR_LINE}")


def test_thresholds_shows_the_provisional_lthr_and_the_run_line_goes_away():
    """Three ordinary wrist-HR runs: `thresholds` shows lthr_run as
    provisional (submax_model, low, unusable) with the coach's sentence, and
    the reads stop calling the run anchorless — its load is now HR-anchored,
    and every read that said "no usable run anchors" says instead what the
    anchor is."""

    athlete = provision_user(SUBJECT)
    _seed_sessions(
        athlete,
        [
            {"sport": SportType.RUN, "days_ago": d, "minutes": 40, "load": 45.0, "basis": LoadBasis.DURATION,
             "hr": steady_series(bpm, 25)}
            for d, bpm in ((20, 168), (12, 172), (5, 165))
        ],
    )
    with use_subject(SUBJECT):
        view = thresholds_tool("run")
        load = tools.training_load()
        benchmarks = tools.benchmarks("run")
    (row,) = [a for a in view["anchors"] if a["anchor_id"] == "lthr_run"]
    assert row["status"] == "provisional" and row["source_type"] == "submax_model"
    assert row["confidence"] == "low" and row["usable_zones"] == "false" and row["usable_targeting"] == "false"
    assert row["display"] == "168"
    assert "provisional LTHR estimated from ordinary sessions, not a test" in row["selection_reason"]
    assert "never a zone, a prescription or an export target" in row["selection_reason"]
    # What the coach cannot infer from "provisional": which way each consumer
    # goes. Adherence and the session reads score against it; prescriptions and exporters refuse it.
    assert "adherence and the session reads score an `of: lthr_*` bout against it" in row["selection_reason"]
    assert "lthr_run" not in view["unsupported"]["run"]
    # The rows are still on the duration fallback (retransform pending) — that
    # note stays; the anchorless cause is gone, and the estimate's status and use
    # replace it rather than leaving the reader with nothing.
    assert [n for n in load["notes"] if "duration basis" in n]
    assert not any("no usable" in n for n in load["notes"])
    run = {row["anchor"]: row for row in load["anchors"]}
    assert (run["lthr_run"]["status"], run["lthr_run"]["source"]) == ("provisional", "submax_model")
    assert run["lthr_run"]["use"] == "load uses it as an estimate"
    assert run["threshold_pace"]["use"] == "load does not use it"
    assert not any("no usable" in n for n in benchmarks["notes"])
    assert PROVISIONAL_RUN_LINE in benchmarks["notes"]


def test_week_review_says_the_week_rests_on_the_estimate():
    """The same line on the week read, joined to the basis note — `week_review`
    is where a coach reads a week's adherence, and those scores were taken
    against the estimate."""

    athlete = provision_user(SUBJECT)
    _seed_sessions(
        athlete,
        [
            {"sport": SportType.RUN, "started": _this_monday(), "minutes": 40, "load": 45.0,
             "basis": LoadBasis.DURATION, "hr": steady_series(168, 25)},
            {"sport": SportType.RUN, "days_ago": 20, "minutes": 40, "load": 45.0,
             "basis": LoadBasis.DURATION, "hr": steady_series(172, 25)},
            {"sport": SportType.RUN, "days_ago": 12, "minutes": 40, "load": 45.0,
             "basis": LoadBasis.DURATION, "hr": steady_series(165, 25)},
            # The estimate reads only days before today, so on a Monday this week's run is not
            # among its sessions: the earlier ones must carry it on their own.
            {"sport": SportType.RUN, "days_ago": 16, "minutes": 40, "load": 45.0,
             "basis": LoadBasis.DURATION, "hr": steady_series(170, 25)},
        ],
    )
    with use_subject(SUBJECT):
        totals = tools.week_review()["totals"]
    assert totals["load_basis_note"].endswith(PROVISIONAL_RUN_LINE)
    assert "no usable" not in totals["load_basis_note"]


def test_the_current_weeks_anchor_state_is_read_as_of_today_not_next_sunday(monkeypatch):
    """`week_review`'s summary ends on SUNDAY — up to six days ahead for the
    current week. The pipeline's `as_of` is a horizon, not a label, so asking it
    about next Sunday reads forward. Clamped to the athlete's own today, and only
    clamped: a past week still reads as of its own end.

    The clock is pinned to a Wednesday: on a real Sunday the clamp is a no-op
    and the assertion would pass on the unclamped code too.

    What the pipeline is handed is the day's SCORING HORIZON (E-S185), the
    instants the day's own activities were costed at, each converted through the
    athlete's zone (#206), so the assertion is made through that same horizon.
    """
    import time_machine

    from traen.analytics import zones_view
    from traen.analytics.week import last_complete_iso_week
    from traen.timezone import athlete_today

    seen: list = []
    real = zones_view.load_anchor_state

    def _spy(session, *, as_of=None):
        seen.append(as_of)
        return real(session, as_of=as_of)

    monkeypatch.setattr(zones_view, "load_anchor_state", _spy)
    with time_machine.travel(dt.datetime(2026, 9, 2, 12, 0, tzinfo=dt.UTC), tick=False):
        athlete = provision_user(SUBJECT)
        _seed_sessions(
            athlete, [{"sport": SportType.RUN, "started": _this_monday(), "minutes": 50, "load": 45.0,
                       "basis": LoadBasis.DURATION}]
        )
        today = athlete_today()
        assert today.weekday() == 2  # the pin held
        with use_subject(SUBJECT):
            tools.week_review()
            this_week = seen[-1]
            tools.week_review(iso_week="last")
            last_week = seen[-1]

        # This week's Sunday is four days away and is NOT what the pipeline was
        # asked: it was asked about the athlete's TODAY, at its scoring horizon.
        assert this_week == zones_view.scoring_horizon(today)
        # The completed week is behind us: its own Sunday, untouched by the clamp
        # — and that Sunday's own scoring horizon, derived the same way.
        assert last_week is not None and last_week.as_of < this_week.as_of
        year, week = (int(part) for part in last_complete_iso_week().split("-W"))
        last_sunday = dt.date.fromisocalendar(year, week, 7)
        assert last_sunday.weekday() == 6 and last_sunday < today
        assert last_week == zones_view.scoring_horizon(last_sunday)


def test_a_first_pace_test_today_is_current_and_what_the_next_runs_load_uses():
    """The evening of a first threshold-pace test, `training_load` says the pace is current and that
    load uses it, both read now (today's test in): the next run is scored on it. The test itself was
    scored on the anchors from before its day (E-S185), which is what its stored load says, not this
    line. `benchmarks` keeps the anchorless run line that day, which says why nothing stored is
    classified: every run on record, the test among them, was classified without the pace. It goes
    the next day, whose runs are classified on it."""
    import time_machine

    with time_machine.travel(dt.datetime(2026, 4, 1, 20, 0, tzinfo=dt.UTC), tick=False):
        athlete = provision_user(SUBJECT)
        _seed_sessions(athlete, [{"sport": SportType.RUN, "days_ago": 3, "minutes": 50, "load": 45.0,
                                  "basis": LoadBasis.DURATION}])
        with use_athlete(athlete), open_session() as s:
            protocol_activity(s, sport=SportType.RUN, protocol_id="threshold_pace_30min",
                              main_duration_seconds=1800, channel="speed", main_value=4.0,
                              started_at=dt.datetime(2026, 4, 1, 17, 0))
        with use_subject(SUBJECT):
            pace = {row["anchor"]: row for row in tools.training_load()["anchors"]}["threshold_pace"]
            benchmarks = tools.benchmarks("run")
    with time_machine.travel(dt.datetime(2026, 4, 2, 9, 0, tzinfo=dt.UTC), tick=False), use_subject(SUBJECT):
        tomorrow = tools.benchmarks("run")
    assert (pace["status"], pace["use"]) == ("current", "load uses it")
    assert RUN_LINE in benchmarks["notes"]
    assert RUN_LINE not in tomorrow.get("notes", [])


def test_a_first_pace_test_today_leaves_the_weeks_anchorless_note(monkeypatch):
    """A week of duration-costed runs, then a first threshold-pace test this evening: `week_review` still
    says the week's runs rest on no run anchor, because each was costed without one, the test itself at its
    own day's scoring horizon (E-S185). Read now, the pace would drop the line from a week it costed nothing in."""
    import time_machine

    with time_machine.travel(dt.datetime(2026, 4, 1, 20, 0, tzinfo=dt.UTC), tick=False):
        athlete = provision_user(SUBJECT)
        _seed_sessions(athlete, [
            {"sport": SportType.RUN, "started": dt.datetime(2026, 3, 30, 7, 0, tzinfo=dt.UTC), "minutes": 50,
             "load": 45.0, "basis": LoadBasis.DURATION},
        ])
        with use_athlete(athlete), open_session() as s:
            protocol_activity(s, sport=SportType.RUN, protocol_id="threshold_pace_30min",
                              main_duration_seconds=1800, channel="speed", main_value=4.0,
                              started_at=dt.datetime(2026, 4, 1, 17, 0))
            assert build_threshold_dict(s)["threshold_speed"] == 4.0  # the threshold now
        with use_subject(SUBJECT):
            totals = tools.week_review()["totals"]
    assert RUN_LINE in totals["load_basis_note"]
