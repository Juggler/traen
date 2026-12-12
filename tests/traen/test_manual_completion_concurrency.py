"""The dashboard completed-click under CONCURRENCY (issue #262).

The sibling of ``test_manual_activity.py``: that file pins the single-caller
round-trip (materialise, second click returns the same row, untoggle deletes),
this one pins the invariant that survives two callers at once. A double-click, a
browser retry and a flaky connection all produce two overlapping
``PUT /sessions/{id}/completion`` requests, and ``traen/app/interactions_api.py``
gives each of them its own transaction — so the sequential coverage proves
nothing about them: the second call there only sees one row because the first
had already committed.

Every wait here is bounded well above any healthy duration, so a test that
somehow deadlocks FAILS instead of hanging a CI runner.
"""

from __future__ import annotations

import contextvars
import threading
import uuid as _uuid

import pytest
from sqlalchemy import select

# The reproduction reuses the issue's own fixtures rather than re-typing them,
# so the race is proved against the very plan week the sequential test uses.
from tests.traen.test_manual_activity import _ISO_WEEK, _STRENGTH_WEEK_YAML, _strength_actual
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import open_session, session_scope
from traen.db.session_report_models import SessionReport
from traen.db.tenancy import provision_user
from traen.enums import SportType
from traen.interactions.session_report_write import put_session_report
from traen.schemas.session_report import SessionReportPatch
from traen.schemas.strength import StrengthCompletionLog
from traen.sync import manual
from traen.sync.manual import materialize_completion
from traen.sync.service import SyncService

_TIMEOUT_S = 30.0
_SESSION_ID = "s_str0000001"

#: A second planned session on the SAME DAY and of the SAME SPORT as the first.
#: Deliberately not a different day: completing both must stay legal, which is the
#: acceptance bullet forbidding any blanket ``(athlete, sport, date)`` rule.
_SECOND_WEEK_YAML = _STRENGTH_WEEK_YAML + """\
  - id: s_str0000002
    day: mon
    sport: strength
    title: Upper Strength
    purpose: test
    export_to_garmin: false
    prescription:
      description: Upper body strength
      general_info:
        title: Upper Strength
        workout_type: strength
        estimated_duration_minutes: 45.0
        purpose: test
        equipment_needed: []
        difficulty: 5
      blocks:
        - block_type: main
          title: Main lift
          format: {kind: straight_sets}
          items:
            - type: exercise
              title: Bench press
              program_exercise_id: bench-press
              prescription_id: upper-a-press
              priority: must_do
              dose: {mode: reps, sets: 1, reps: {min: 5, max: 5}, side: bilateral}
              load_prescription: {mode: kg, min: 60, max: 65}
              effort_target: {mode: rir, min: 2, max: 2}
"""


@pytest.fixture()
def racing_completion(monkeypatch):
    """Release N callers into the write at the same instant.

    The barrier wraps ``log_manual_activity`` — the issue's own synchronisation
    point, reached AFTER the existing-completion lookup and BEFORE anything is
    written — so every caller is past the check together. It replaces no write
    logic; it only decides when the real function runs.

    ``threading.Barrier`` is the load-bearing assertion, not a convenience: if a
    refactor ever stops routing the completion through ``log_manual_activity``,
    the parties never meet, ``wait`` raises ``BrokenBarrierError`` at the
    timeout, and this file fails loudly rather than passing without ever having
    raced anything.

    The tick takes its session's week before the lookup (``plan_match.lock_plan_week``),
    which queues two ticks of one week before either looks; that lock is lifted here,
    so the callers do race past the lookup and the claim alone must hold them to one
    completion, as it does for a writer that never took the week.
    """

    def _arm(parties: int) -> threading.Barrier:
        barrier = threading.Barrier(parties)
        original = manual.log_manual_activity

        def _barriered(*args, **kwargs):
            barrier.wait(timeout=_TIMEOUT_S)
            return original(*args, **kwargs)

        monkeypatch.setattr(manual, "log_manual_activity", _barriered)
        monkeypatch.setattr(manual, "lock_plan_week", lambda _db, _day: True)
        return barrier

    return _arm


def _complete(engine, session_id: str, out: dict, key: str) -> None:
    """One request, in its own transaction — what the endpoint does per call."""
    try:
        with session_scope(engine) as session:
            out[key] = materialize_completion(session, session_id)
    except BaseException as exc:  # noqa: BLE001 — reported to the test, not swallowed
        out[key] = exc


def _run_in_threads(targets: list) -> None:
    """Run each ``callable`` in its own thread, on its own COPY of this context.

    A thread starts from an empty context, so the athlete scope (and with it the
    RLS stamp and the calendar zone) would be lost — each thread gets its own
    ``copy_context`` of the caller's scope. One copy per thread: a ``Context``
    cannot be entered twice.
    """
    threads = [
        threading.Thread(target=contextvars.copy_context().run, args=(fn,), daemon=True)
        for fn in targets
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=_TIMEOUT_S)
    alive = [t for t in threads if t.is_alive()]
    assert not alive, f"{len(alive)} completion request(s) never returned — a writer is wedged"


def _rows(session):
    raws = session.execute(select(RawActivity).order_by(RawActivity.ingested_at)).scalars().all()
    results = session.execute(select(ActivityResult)).scalars().all()
    return raws, results


def test_two_overlapping_completions_persist_one(engine, seed_coach_db, racing_completion):
    """Issue #262's executed reproduction, as a regression test.

    Two requests for ONE planned session, each with its own transaction, both
    past the existing-completion lookup before either writes. Exactly one
    completion may persist, and both requests must resolve to that same row —
    on the unfixed code both commit and the session counts twice.
    """
    seed_coach_db(weeks={_ISO_WEEK: _STRENGTH_WEEK_YAML})
    racing_completion(2)
    out: dict = {}

    _run_in_threads([
        lambda: _complete(engine, _SESSION_ID, out, "a"),
        lambda: _complete(engine, _SESSION_ID, out, "b"),
    ])

    a, b = out["a"], out["b"]
    assert not isinstance(a, BaseException), a
    assert not isinstance(b, BaseException), b
    # Both callers answer with the SAME completion — not two different ones.
    assert a.activity_key == b.activity_key
    assert a.session_id == b.session_id == _SESSION_ID  # the echo names the durable id (BH-83)

    with session_scope(engine) as session:
        raws, results = _rows(session)
        assert len(raws) == 1, "two manual raws for one planned session"
        assert len(results) == 1, "the session counts twice in load and stats"
        assert raws[0].provider_activity_id == a.activity_key
        assert results[0].planned_session_id == raws[0].completion_claim  # linked to what it claimed


def test_distinct_planned_sessions_stay_independent(engine, seed_coach_db, racing_completion):
    """Two DIFFERENT sessions completed at the same instant both persist.

    The serialization is per planned session, not a lock on the write path: a
    fix that made concurrent completion safe by making it exclusive would pass
    the test above and fail this one.

    Both sessions are strength, on the same day — so this is also the proof that
    nothing here added a blanket ``(athlete, sport, date)`` uniqueness rule.
    Two strength sessions on one Monday are legitimate training.
    """
    seed_coach_db(weeks={_ISO_WEEK: _SECOND_WEEK_YAML})
    racing_completion(2)
    out: dict = {}

    _run_in_threads([
        lambda: _complete(engine, "s_str0000001", out, "a"),
        lambda: _complete(engine, "s_str0000002", out, "b"),
    ])

    a, b = out["a"], out["b"]
    assert not isinstance(a, BaseException), a
    assert not isinstance(b, BaseException), b
    assert a.activity_key != b.activity_key
    assert (a.session_id, b.session_id) == ("s_str0000001", "s_str0000002")

    with session_scope(engine) as session:
        raws, results = _rows(session)
        assert len(raws) == 2
        assert len(results) == 2
        assert {r.planned_session_id for r in results} == {raw.completion_claim for raw in raws}
        assert len({r.planned_session_id for r in results}) == 2
        # Same sport, same athlete, same calendar day — and both are stored.
        assert a.date == b.date and a.sport == b.sport == "strength"
        assert {r.sport_type for r in results} == {SportType.STRENGTH}


def test_two_athletes_completing_at_once_do_not_collide(seed_coach_db, racing_completion):
    """Athlete isolation, under the race, with no tenant predicate anywhere.

    Both athletes seed the SAME plan week, so both compute the same synthetic
    ``planned_session_id``: if the serialization were global rather than
    per-tenant, one athlete's click would answer the other's. Neither the write
    path nor these assertions name ``athlete_id`` — RLS does the scoping.
    """
    luka = provision_user("github|luka", email="luka@example.com")
    mira = provision_user("github|mira", email="mira@example.com")
    for athlete_id in (luka, mira):
        with use_athlete(athlete_id):
            seed_coach_db(weeks={_ISO_WEEK: _STRENGTH_WEEK_YAML})

    racing_completion(2)
    out: dict = {}

    def _for(athlete_id, key):
        def _run():
            with use_athlete(athlete_id), open_session() as s:
                try:
                    out[key] = materialize_completion(s, _SESSION_ID)
                except BaseException as exc:  # noqa: BLE001
                    out[key] = exc

        return _run

    _run_in_threads([_for(luka, "luka"), _for(mira, "mira")])

    assert not isinstance(out["luka"], BaseException), out["luka"]
    assert not isinstance(out["mira"], BaseException), out["mira"]
    # Same plan session id, two different completions — one per athlete.
    assert out["luka"].session_id == out["mira"].session_id == _SESSION_ID
    assert out["luka"].activity_key != out["mira"].activity_key
    for athlete_id, key in ((luka, "luka"), (mira, "mira")):
        with use_athlete(athlete_id), open_session() as s:
            raws, results = _rows(s)
            assert len(raws) == 1 and len(results) == 1
            assert raws[0].provider_activity_id == out[key].activity_key


def test_a_second_request_cannot_complete_a_session_an_open_one_holds(engine, seed_coach_db):
    """Two real database sessions and no barrier.

    Request A materialises and does NOT commit. Request B, on its own
    connection, completes the same session: it must block on A rather than write
    a second row, and once A commits it must answer with A's row. B waits at the
    session's week lock, which A holds (``plan_match.lock_plan_week``), then finds
    A's row and never reaches the claim's insert: the claim's own wait is the
    racing tests' above (``racing_completion`` lifts the week lock).
    """
    seed_coach_db(weeks={_ISO_WEEK: _STRENGTH_WEEK_YAML})
    out: dict = {}
    b_done = threading.Event()

    def _b() -> None:
        _complete(engine, _SESSION_ID, out, "b")
        b_done.set()

    with session_scope(engine) as session:
        out["a"] = materialize_completion(session, _SESSION_ID)
        worker = threading.Thread(target=contextvars.copy_context().run, args=(_b,), daemon=True)
        worker.start()
        # B is blocked on A's week lock until this block commits.
        assert not b_done.wait(timeout=0.5), "the second request did not wait for the first"
    worker.join(timeout=_TIMEOUT_S)

    assert b_done.is_set(), "the second completion never returned"
    assert not isinstance(out["b"], BaseException), out["b"]
    assert out["b"].activity_key == out["a"].activity_key
    with session_scope(engine) as session:
        raws, results = _rows(session)
        assert len(raws) == 1 and len(results) == 1


def test_the_completion_survives_a_retransform(engine, seed_coach_db, racing_completion):
    """`traen db retransform` replays manual rows like any other (AGENTS.md).

    The race's survivor must still be exactly one completion afterwards, and the
    replay must not trip whatever protects the write path — the rebuild deletes
    and re-inserts the derived row, and the raw it derives from is untouched.
    """
    seed_coach_db(weeks={_ISO_WEEK: _STRENGTH_WEEK_YAML})
    racing_completion(2)
    out: dict = {}

    _run_in_threads([
        lambda: _complete(engine, _SESSION_ID, out, "a"),
        lambda: _complete(engine, _SESSION_ID, out, "b"),
    ])
    assert not isinstance(out["a"], BaseException), out["a"]

    with session_scope(engine) as session:
        stats = SyncService(session, match_plan=True).retransform()
    assert stats["transform_failed"] == 0

    with session_scope(engine) as session:
        raws, results = _rows(session)
        assert len(raws) == 1 and len(results) == 1
        assert results[0].planned_session_id == raws[0].completion_claim
        assert out["a"].session_id == _SESSION_ID
        assert results[0].generated_by == "dashboard"

    # …and a completion click after the replay is still idempotent.
    with session_scope(engine) as session:
        again = materialize_completion(session, _SESSION_ID)
        assert again.activity_key == out["a"].activity_key
    with session_scope(engine) as session:
        raws, results = _rows(session)
        assert len(raws) == 1 and len(results) == 1


def test_a_concurrent_capture_submit_writes_one_post_session_record(
    engine, seed_coach_db, racing_completion
):
    """The claim serializes the whole REQUEST, not just its insert.

    The endpoint follows ``materialize_completion`` with ``put_session_report`` on
    the returned activity key, and ``session_reports`` is unique per raw
    (``uq_session_report_raw``). Before the claim the two requests wrote two raws,
    so each got a record of its own; now they resolve to ONE raw — and the loser
    must find the winner's record and update it rather than colliding with it.

    It can, and this is the reason: an ``ON CONFLICT`` insert waits for the other
    TRANSACTION to finish, not merely its statement, so by the time the loser
    learns it lost, everything the winner wrote is committed and visible. A fix
    that resolved the claim any earlier would turn a double-click on a strength
    session into a 500.
    """
    seed_coach_db(weeks={_ISO_WEEK: _STRENGTH_WEEK_YAML})
    racing_completion(2)
    out: dict = {}

    def _submit(key: str, notes: str):
        capture = StrengthCompletionLog.model_validate({
            "duration_minutes": 45,
            "rpe": 7,
            "feel": 4,
            "notes": notes,
            "sets": [_strength_actual()],
        })

        def _run():
            try:
                with session_scope(engine) as session:
                    result = materialize_completion(session, _SESSION_ID, strength=capture)
                    put_session_report(
                        session,
                        result.activity_key,
                        SessionReportPatch(session_rpe=7, feel=4, notes=notes),
                        source="dashboard",
                    )
                    out[key] = result
            except BaseException as exc:  # noqa: BLE001
                out[key] = exc

        return _run

    _run_in_threads([_submit("a", "First press"), _submit("b", "Second press")])

    assert not isinstance(out["a"], BaseException), out["a"]
    assert not isinstance(out["b"], BaseException), out["b"]
    assert out["a"].activity_key == out["b"].activity_key
    with session_scope(engine) as session:
        raws, results = _rows(session)
        assert len(raws) == 1 and len(results) == 1
        reports = session.execute(select(SessionReport)).scalars().all()
        assert len(reports) == 1, "two records for one activity — the claim resolved too early"
        assert reports[0].raw_activity_id == raws[0].id
        assert reports[0].session_rpe == 7


def test_a_device_synced_session_is_still_refused_after_the_race(engine, seed_coach_db):
    """The device lock outranks the claim: a session a synced activity recorded
    is refused, not silently completed a second time."""
    seed_coach_db(weeks={_ISO_WEEK: _STRENGTH_WEEK_YAML})
    with session_scope(engine) as session:
        materialize_completion(session, _SESSION_ID)
    with session_scope(engine) as session:
        from sqlalchemy import update

        garmin_raw = RawActivity(
            provider="garmin",
            provider_activity_id=str(_uuid.uuid4()),
            raw_data={},
            generated_by="sync",
            processed=True,
        )
        session.add(garmin_raw)
        session.flush()
        session.execute(
            update(ActivityResult).values(raw_activity_id=garmin_raw.id, generated_by="sync")
        )
    with session_scope(engine) as session:
        with pytest.raises(manual.ManualLogError, match="synced activity"):
            materialize_completion(session, _SESSION_ID)


def test_the_default_athlete_context_is_what_these_threads_carry():
    """Guard for the harness above: a thread that lost the scope would write to
    the phantom default tenant and every assertion here would still pass."""
    seen: dict = {}

    def _read() -> None:
        from traen.db.context import current_athlete_id

        seen["thread"] = current_athlete_id()

    other = _uuid.UUID("00000000-0000-0000-0000-0000000000ff")
    with use_athlete(other):
        _run_in_threads([_read])
    assert seen["thread"] == other != DEFAULT_ATHLETE_ID
