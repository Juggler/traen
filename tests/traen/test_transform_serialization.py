"""Transforms of ONE raw activity under CONCURRENCY (issue #145).

``SyncService._transform_raw`` is a replace-and-rebuild: read the raw's prior
result, delete it and its children, insert a fresh one. The cron sync, the
dashboard sync-now and an operator ``db retransform`` each run on their own
connection, so before the raw row was locked two transforms of the same raw
could both read the same prior result, both delete it, and both insert — two
live results for one raw, both counting toward load. The sequential suites
(``test_sync_service.py``'s reprocess test, ``test_manual_activity.py``'s
retransform tests) prove nothing about that: their second transform only sees
one row because the first has already committed. *A race is not what a serial
test does.*

The sibling of ``test_manual_completion_concurrency.py`` (#262: one RAW per
planned session, against concurrent completions); this file is one RESULT per
raw, against concurrent transforms. Neither invariant subsumes the other.

Every wait here is bounded well above any healthy duration, so a test that
somehow deadlocks FAILS instead of hanging a CI runner.
"""

from __future__ import annotations

import contextvars
import datetime as dt
import threading

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

import traen.timezone as tz
from tests.traen.activity_fixtures import add_raw
from tests.traen.transformers.fit_factory import make_run_fit_data
from traen.db.context import use_athlete
from traen.db.models import ActivityResult, ActivitySplit, ActivityStream, PeakEffort, RawActivity
from traen.db.session import open_session, session_scope
from traen.db.tenancy import provision_user
from traen.enums import SportType
from traen.schemas.manual_activity import ManualActivityLog
from traen.sync import service as service_module
from traen.sync.manual import log_manual_activity
from traen.sync.service import SyncService

_TIMEOUT_S = 30.0


def _garmin(key: str, start_gmt: str = "2026-07-09 07:00:00") -> dict:
    return {
        "activityId": key,
        "activityName": "Morning Run",
        "startTimeGMT": start_gmt,
        "activityType": {"typeKey": "running"},
        "duration": 3600.0,
        "distance": 10000.0,
        "averageHR": 150.0,
        "maxHR": 172.0,
    }


@pytest.fixture(autouse=True)
def _utc_zone(monkeypatch):
    """A self-report's placeholder start time is athlete-local; pin the process
    zone so the same-day overlap with the 07:00Z device ride is a fact of the
    fixture, not of the host."""
    monkeypatch.setattr(tz, "local_zone", lambda: dt.timezone.utc)


@pytest.fixture(autouse=True)
def parsed_fit(monkeypatch):
    """Every Garmin raw here carries FIT bytes the real parser cannot read; hand
    the service a parsed run instead, so each transform writes CHILDREN too
    (splits, peaks, a stream) — the rows whose orphaning the race would leave."""
    monkeypatch.setattr("traen.sync.transform.parse_fit", lambda _b: make_run_fit_data(num_laps=4))


@pytest.fixture()
def racing_transform(monkeypatch):
    """Release N transforms into the write at the same instant.

    The barrier wraps ``_transform_raw`` — the issue's own synchronisation
    point, reached AFTER the anchors are resolved and BEFORE the raw is locked,
    its prior result read, deleted and replaced — so every writer is at the
    door together. It replaces no write logic; it only decides when the real
    method runs.

    ``threading.Barrier`` is the load-bearing assertion, not a convenience: if a
    refactor ever stops routing a transform through ``_transform_raw``, the
    parties never meet, ``wait`` raises ``BrokenBarrierError`` at the timeout,
    and this file fails loudly rather than passing without ever having raced
    anything. Only the first ``parties`` transforms meet at it; a transform run
    afterwards in the same test (the replay) goes straight through.
    """

    def _arm(parties: int) -> threading.Barrier:
        barrier = threading.Barrier(parties)
        original = SyncService._transform_raw
        admitted = 0
        gate = threading.Lock()

        def _barriered(self, raw, athlete_metrics, zone_sets, **kwargs):
            nonlocal admitted
            with gate:
                racing = admitted < parties
                admitted += 1
            if racing:
                barrier.wait(timeout=_TIMEOUT_S)
            return original(self, raw, athlete_metrics, zone_sets, **kwargs)

        monkeypatch.setattr(service_module.SyncService, "_transform_raw", _barriered)
        return barrier

    return _arm


def _seed_garmin(engine, key: str, **payload_overrides) -> object:
    with session_scope(engine) as session:
        return add_raw(session, key=key, raw_data={**_garmin(key), **payload_overrides}, fit_data=b"fit-bytes",
                       processed=False).id


def _transform(engine, raw_id, out: dict, key: str) -> None:
    """One transform, in its own transaction — what a sync or a retransform does
    per activity on its own connection."""
    try:
        with session_scope(engine) as session:
            raw = session.get(RawActivity, raw_id)
            activity = SyncService(session).transform_one(raw)
            out[key] = activity.id if activity is not None else None
    except BaseException as exc:  # noqa: BLE001 — reported to the test, not swallowed
        out[key] = exc


def _run_in_threads(targets: list) -> None:
    """Each callable in its own thread, on its own COPY of this context (the
    athlete scope and calendar zone live in ContextVars, and a thread starts
    from an empty context)."""
    threads = [
        threading.Thread(target=contextvars.copy_context().run, args=(fn,), daemon=True)
        for fn in targets
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=_TIMEOUT_S)
    alive = [t for t in threads if t.is_alive()]
    assert not alive, f"{len(alive)} transform(s) never returned — a writer is wedged"


def _derived_rows(session):
    results = session.execute(select(ActivityResult)).scalars().all()
    splits = set(session.execute(select(ActivitySplit.activity_result_id)).scalars())
    peaks = set(session.execute(select(PeakEffort.activity_result_id)).scalars())
    streams = session.execute(select(ActivityStream.activity_result_id)).scalars().all()
    return results, splits, peaks, streams


def _assert_one_coherent_result(session, raw_id) -> ActivityResult:
    """Exactly one result for the raw, and every child row belongs to it."""
    results, splits, peaks, streams = _derived_rows(session)
    mine = [r for r in results if r.raw_activity_id == raw_id]
    assert len(mine) == 1, f"{len(mine)} results for one raw — the transforms interleaved"
    survivor = mine[0]
    assert splits == {survivor.id}, "splits of a deleted result survived it"
    assert peaks == {survivor.id}, "peak efforts of a deleted result survived it"
    assert streams == [survivor.id], "a stream row that is not the survivor's"
    assert session.get(RawActivity, raw_id).processed is True
    return survivor


def test_two_overlapping_transforms_of_one_raw_leave_one_result(engine, racing_transform):
    """Issue #145's reproduction, as a regression test.

    Two transforms of ONE raw, each in its own transaction, both past the
    anchor resolution before either touches the derived rows. Exactly one
    result — with exactly its children — may remain, and neither transform may
    fail: on the unlocked code both insert, and the raw counts twice.
    """
    raw_id = _seed_garmin(engine, "g-race")
    racing_transform(2)
    out: dict = {}

    _run_in_threads([
        lambda: _transform(engine, raw_id, out, "a"),
        lambda: _transform(engine, raw_id, out, "b"),
    ])

    assert not isinstance(out["a"], BaseException), out["a"]
    assert not isinstance(out["b"], BaseException), out["b"]
    with session_scope(engine) as session:
        survivor = _assert_one_coherent_result(session, raw_id)
        # The result that stands is one of the two written — the loser of the
        # lock replaced the winner's committed row rather than sitting beside it.
        assert survivor.id in {out["a"], out["b"]}


def test_a_second_transform_waits_for_an_open_one_and_then_replaces_it(engine):
    """The mechanism itself, with two real database sessions and no barrier.

    Transform A runs and does NOT commit. Transform B, on its own connection,
    transforms the same raw: it must block on A's row lock rather than write
    beside it, and once A commits it must replace A's result — so the row that
    stands is B's, and A's is gone with its children.
    """
    raw_id = _seed_garmin(engine, "g-wait")
    out: dict = {}
    b_done = threading.Event()

    def _b() -> None:
        _transform(engine, raw_id, out, "b")
        b_done.set()

    with session_scope(engine) as session:
        raw = session.get(RawActivity, raw_id)
        out["a"] = SyncService(session).transform_one(raw).id
        worker = threading.Thread(target=contextvars.copy_context().run, args=(_b,), daemon=True)
        worker.start()
        # B is blocked on A's uncommitted lock until this block commits.
        assert not b_done.wait(timeout=0.5), "the second transform did not wait for the first"
    worker.join(timeout=_TIMEOUT_S)

    assert b_done.is_set(), "the second transform never returned"
    assert not isinstance(out["b"], BaseException), out["b"]
    with session_scope(engine) as session:
        survivor = _assert_one_coherent_result(session, raw_id)
        assert survivor.id == out["b"] != out["a"]


def test_a_transform_of_another_raw_does_not_wait(engine):
    """The lock is one raw's row, not the table: a transform of a DIFFERENT raw
    completes while the first one's transaction is still open. A fix that made
    concurrent transforms safe by making them exclusive would pass the tests
    above and fail this one — and would serialize every athlete's sync behind
    every other's."""
    first = _seed_garmin(engine, "g-one")
    second = _seed_garmin(engine, "g-two", startTimeGMT="2026-07-10 07:00:00")
    out: dict = {}
    b_done = threading.Event()

    def _b() -> None:
        _transform(engine, second, out, "b")
        b_done.set()

    with session_scope(engine) as session:
        out["a"] = SyncService(session).transform_one(session.get(RawActivity, first)).id
        worker = threading.Thread(target=contextvars.copy_context().run, args=(_b,), daemon=True)
        worker.start()
        assert b_done.wait(timeout=_TIMEOUT_S), "a transform of another raw waited on this one"
    worker.join(timeout=_TIMEOUT_S)

    assert not isinstance(out["b"], BaseException), out["b"]
    with session_scope(engine) as session:
        results = session.execute(select(ActivityResult)).scalars().all()
        assert {r.raw_activity_id for r in results} == {first, second}
        assert {r.id for r in results} == {out["a"], out["b"]}


def test_two_athletes_transforming_at_once_stay_apart(racing_transform):
    """Athlete isolation, under the race, with no tenant predicate anywhere.

    Both athletes hold a raw with the SAME provider key: if the serialization
    were keyed on anything but the raw row, one athlete's transform would wait
    on — or replace — the other's. Neither the write path nor these assertions
    name ``athlete_id``; RLS does the scoping.
    """
    luka = provision_user("github|luka", email="luka@example.com")
    mira = provision_user("github|mira", email="mira@example.com")
    raw_ids: dict = {}
    for athlete_id, key in ((luka, "luka"), (mira, "mira")):
        with use_athlete(athlete_id), open_session() as session:
            raw = RawActivity(
                provider="garmin", provider_activity_id="g-shared", raw_data=_garmin("g-shared"),
                fit_data=b"fit-bytes", generated_by="sync", processed=False,
            )
            session.add(raw)
            session.flush()
            raw_ids[key] = raw.id

    racing_transform(2)
    out: dict = {}

    def _for(athlete_id, key):
        def _run():
            with use_athlete(athlete_id), open_session() as session:
                try:
                    raw = session.get(RawActivity, raw_ids[key])
                    out[key] = SyncService(session).transform_one(raw).id
                except BaseException as exc:  # noqa: BLE001
                    out[key] = exc

        return _run

    _run_in_threads([_for(luka, "luka"), _for(mira, "mira")])

    for athlete_id, key in ((luka, "luka"), (mira, "mira")):
        assert not isinstance(out[key], BaseException), out[key]
        with use_athlete(athlete_id), open_session() as session:
            survivor = _assert_one_coherent_result(session, raw_ids[key])
            assert survivor.id == out[key]


def test_the_survivor_outlives_a_retransform(engine, racing_transform):
    """`traen db retransform` after the race still leaves one result per raw —
    the replay deletes and re-inserts under the same lock and the same
    constraint, and must not trip either."""
    raw_id = _seed_garmin(engine, "g-replay")
    racing_transform(2)
    out: dict = {}
    _run_in_threads([
        lambda: _transform(engine, raw_id, out, "a"),
        lambda: _transform(engine, raw_id, out, "b"),
    ])
    assert not isinstance(out["a"], BaseException), out["a"]
    assert not isinstance(out["b"], BaseException), out["b"]

    with session_scope(engine) as session:
        session.get(RawActivity, raw_id).processed = False
    with session_scope(engine) as session:
        stats = SyncService(session).retransform()
    assert stats == {"transformed": 1, "transform_failed": 0}
    with session_scope(engine) as session:
        survivor = _assert_one_coherent_result(session, raw_id)
        assert survivor.id not in {out["a"], out["b"]}  # replaced again, still alone


def test_the_constraint_refuses_a_second_result_for_one_raw(engine):
    """The schema half: a writer that never took the lock — a future caller, a
    ``psql`` session — still cannot put a second result beside the first.
    ``uq_activity_result_raw_activity`` is the property no lock gives."""
    raw_id = _seed_garmin(engine, "g-unique")
    with session_scope(engine) as session:
        SyncService(session).transform_one(session.get(RawActivity, raw_id))

    with pytest.raises(IntegrityError, match="uq_activity_result_raw_activity"):
        with session_scope(engine) as session:
            session.add(
                ActivityResult(
                    raw_activity_id=raw_id,
                    sport_type=SportType.RUN,
                    started_at=dt.datetime(2026, 7, 9, 7, 0),
                    duration_minutes=60,
                    generated_by="test",
                )
            )
            session.flush()


# ── the other writer of a raw's results: device supersession ─────────────────

_SELF_REPORT = ManualActivityLog(
    sport=SportType.RUN,
    title="Easy run",
    date=dt.date(2026, 7, 9),
    duration_minutes=60,
    rpe=3,
    source="chat",
)


def _log_self_report(engine):
    with session_scope(engine) as session:
        log_manual_activity(session, _SELF_REPORT)
    with session_scope(engine) as session:
        return session.execute(
            select(RawActivity.id).where(RawActivity.provider == "manual")
        ).scalar_one()


def test_a_device_sync_waits_for_an_open_transform_of_the_report_it_supersedes(engine):
    """A retransform of the self-report is in flight (open, uncommitted) when
    the watch syncs the same run. The device transform must wait at the
    supersession — the manual raw's row — and, once the retransform commits,
    delete the result IT left, not the one read before the wait. One result
    stands, the device's, and the report is flagged."""
    manual_id = _log_self_report(engine)
    garmin_id = _seed_garmin(engine, "g-device")
    out: dict = {}
    g_done = threading.Event()

    def _device() -> None:
        _transform(engine, garmin_id, out, "g")
        g_done.set()

    with session_scope(engine) as session:
        raw = session.get(RawActivity, manual_id)
        out["m"] = SyncService(session).transform_one(raw).id  # the report's NEW result
        worker = threading.Thread(target=contextvars.copy_context().run, args=(_device,), daemon=True)
        worker.start()
        assert not g_done.wait(timeout=0.5), "the device sync did not wait for the open retransform"
    worker.join(timeout=_TIMEOUT_S)

    assert g_done.is_set(), "the device transform never returned"
    assert not isinstance(out["g"], BaseException), out["g"]
    with session_scope(engine) as session:
        results = session.execute(select(ActivityResult)).scalars().all()
        assert [r.id for r in results] == [out["g"]], "the superseded report still counts"
        assert session.get(RawActivity, manual_id).superseded_by == "g-device"


def test_a_retransform_of_a_report_waits_for_the_device_sync_superseding_it(engine):
    """The reverse order. The device transform has flagged the report (open,
    uncommitted) when a retransform of that report starts: the retransform
    must wait on the row, then re-read it under the lock and emit NOTHING —
    a stale ``superseded_by`` read before the wait would resurrect the
    double-counted load the flag exists to retire."""
    manual_id = _log_self_report(engine)
    garmin_id = _seed_garmin(engine, "g-device")
    out: dict = {}
    m_done = threading.Event()

    def _report() -> None:
        _transform(engine, manual_id, out, "m")
        m_done.set()

    with session_scope(engine) as session:
        out["g"] = SyncService(session).transform_one(session.get(RawActivity, garmin_id)).id
        worker = threading.Thread(target=contextvars.copy_context().run, args=(_report,), daemon=True)
        worker.start()
        assert not m_done.wait(timeout=0.5), "the retransform did not wait for the device sync"
    worker.join(timeout=_TIMEOUT_S)

    assert m_done.is_set(), "the retransform never returned"
    assert not isinstance(out["m"], BaseException), out["m"]
    assert out["m"] is None, "a superseded report produced a result"
    with session_scope(engine) as session:
        results = session.execute(select(ActivityResult)).scalars().all()
        assert [r.id for r in results] == [out["g"]]
        assert session.get(RawActivity, manual_id).superseded_by == "g-device"


def test_a_merge_waits_for_an_open_write_of_the_recordings_record_and_keeps_it(engine):
    """The supersession merge reads both post-session records before it writes one (BH-12),
    so it locks them first: a dashboard autosave on the recording's record that is open
    when the device sync merges must be waited out and then read, never written over with
    the values read before it.

    The order of the writes is what makes the lock visible: the recording's record, then a
    LATER one on the self-report, then the autosave, latest of all. A merge that read the
    recording's record unlocked saw it older than the self-report's, took the self-report's
    notes, and wrote them over the autosave once its row lock came free."""
    from traen.db.session_report_models import SessionReport
    from traen.interactions.session_report_write import put_session_report
    from traen.schemas.session_report import SessionReportPatch

    with session_scope(engine) as session:
        manual_key = log_manual_activity(session, _SELF_REPORT).activity_key
    garmin_id = _seed_garmin(engine, "g-merge")
    with session_scope(engine) as session:  # the recording's record, the first write
        put_session_report(session, "g-merge", SessionReportPatch(notes="device words"), source="dashboard")
    with session_scope(engine) as session:  # the self-report's, a later one
        put_session_report(session, manual_key, SessionReportPatch(session_rpe=5, notes="manual words"),
                           source="chat")
    out: dict = {}
    g_done = threading.Event()

    def _device() -> None:
        _transform(engine, garmin_id, out, "g")
        g_done.set()

    with session_scope(engine) as session:  # the autosave, latest of all, open while the sync runs
        put_session_report(session, "g-merge", SessionReportPatch(notes="autosave words"), source="dashboard")
        session.flush()
        worker = threading.Thread(target=contextvars.copy_context().run, args=(_device,), daemon=True)
        worker.start()
        assert not g_done.wait(timeout=0.5), "the merge did not wait for the open write of the record"
    worker.join(timeout=_TIMEOUT_S)

    assert g_done.is_set(), "the device transform never returned"
    assert not isinstance(out["g"], BaseException), out["g"]
    with session_scope(engine) as session:
        assert session.execute(
            select(RawActivity.superseded_by).where(RawActivity.provider_activity_id == manual_key)
        ).scalar_one() == "g-merge"
        merged = session.execute(
            select(SessionReport).where(SessionReport.raw_activity_id == garmin_id)
        ).scalar_one()
        assert (merged.notes, merged.session_rpe) == ("autosave words", 5)
        assert merged.source == "dashboard"  # the survivor's own, never the merged-from record's
        assert len(session.execute(select(SessionReport)).scalars().all()) == 2  # nothing deleted


def test_a_clear_of_a_carried_rating_waits_for_an_open_transform_of_the_recording(engine):
    """A clear on a recording that holds a carried rating (the WP8 review's fix for WP3's
    edge) locks the recording's raw before it writes the record — the sync's own order,
    recording raw, then record, then result — so a transform of the recording in flight is
    waited out, and the rating THAT transform carried again (no record existed for it) is the
    one the clear releases. Taking the record first would let the two meet in opposite orders,
    and a clear that never waited would release the copy on the result the transform replaced."""
    from traen.db.session_report_models import SessionReport
    from traen.interactions.session_report_write import put_session_report
    from traen.schemas.session_report import SessionReportPatch

    _log_self_report(engine)  # RPE 3, no record
    garmin_id = _seed_garmin(engine, "g-clear")
    with session_scope(engine) as session:
        SyncService(session).transform_one(session.get(RawActivity, garmin_id))
    with session_scope(engine) as session:
        assert session.execute(select(ActivityResult.rpe)).scalar_one() == 3  # carried onto the recording

    out: dict = {}
    c_done = threading.Event()

    def _clear() -> None:
        try:
            with session_scope(engine) as session:
                view = put_session_report(session, "g-clear", SessionReportPatch(session_rpe=None), source="chat")
                out["c"] = view
        except BaseException as exc:  # noqa: BLE001 — reported to the test, not swallowed
            out["c"] = exc
        c_done.set()

    with session_scope(engine) as session:  # a retransform of the recording, open while the clear arrives
        raw = session.get(RawActivity, garmin_id)
        raw.processed = False
        out["g"] = SyncService(session).transform_one(raw).id
        worker = threading.Thread(target=contextvars.copy_context().run, args=(_clear,), daemon=True)
        worker.start()
        assert not c_done.wait(timeout=0.5), "the clear did not wait for the open transform of the recording"
    worker.join(timeout=_TIMEOUT_S)

    assert c_done.is_set(), "the clear never returned"
    assert not isinstance(out["c"], BaseException), out["c"]
    with session_scope(engine) as session:
        [result] = session.execute(select(ActivityResult)).scalars().all()
        assert result.id == out["g"] and result.rpe is None  # the copy the transform re-carried is gone
        record = session.execute(select(SessionReport)).scalar_one()
        assert record.raw_activity_id == garmin_id and record.session_rpe is None


def test_a_clear_on_a_recordings_existing_record_waits_for_an_open_transform(engine):
    """The same lock where no foreign key gives it for free. The record already exists — it
    holds fuelling only, so the carried RPE stayed on the column — and an UPDATE of it checks
    nothing on the raw. The open transform drops the carried copy itself (a record row ends the
    carry); a clear that did not wait for the recording's raw would release the copy on the
    result the transform deleted, and its UPDATE would match no row."""
    from traen.db.session_report_models import SessionReport
    from traen.interactions.session_report_write import put_session_report
    from traen.schemas.session_report import SessionReportPatch

    _log_self_report(engine)  # RPE 3, no record
    garmin_id = _seed_garmin(engine, "g-clear2")
    with session_scope(engine) as session:
        SyncService(session).transform_one(session.get(RawActivity, garmin_id))
    with session_scope(engine) as session:
        put_session_report(session, "g-clear2", SessionReportPatch(carbs_g=60.0), source="chat")
    with session_scope(engine) as session:
        assert session.execute(select(ActivityResult.rpe)).scalar_one() == 3  # still carried: no word was written

    out: dict = {}
    c_done = threading.Event()

    def _clear() -> None:
        try:
            with session_scope(engine) as session:
                out["c"] = put_session_report(session, "g-clear2", SessionReportPatch(session_rpe=None), source="chat")
        except BaseException as exc:  # noqa: BLE001 — reported to the test, not swallowed
            out["c"] = exc
        c_done.set()

    with session_scope(engine) as session:  # a retransform of the recording, open while the clear arrives
        raw = session.get(RawActivity, garmin_id)
        raw.processed = False
        out["g"] = SyncService(session).transform_one(raw).id
        worker = threading.Thread(target=contextvars.copy_context().run, args=(_clear,), daemon=True)
        worker.start()
        assert not c_done.wait(timeout=0.5), "the clear did not wait for the open transform of the recording"
    worker.join(timeout=_TIMEOUT_S)

    assert c_done.is_set(), "the clear never returned"
    assert not isinstance(out["c"], BaseException), out["c"]
    with session_scope(engine) as session:
        [result] = session.execute(select(ActivityResult)).scalars().all()
        assert result.id == out["g"] and result.rpe is None
        record = session.execute(select(SessionReport)).scalar_one()
        assert (record.session_rpe, record.carbs_g) == (None, 60.0)


def test_a_recordings_first_record_waits_for_a_sync_moving_one_onto_it(engine):
    """The athlete writes the first record on a recording while the sync that supersedes their
    self-report is moving THAT report's record onto it (open, uncommitted). Inserting a record
    of its own would hold the record's unique slot and wait on the raw for its foreign key,
    while the sync waits on the slot: a deadlock, or, the other way round, a unique violation.
    The write takes the recording's raw first, as the sync does, finds the moved record when
    it looks again, and writes into it."""
    from traen.db.session_report_models import SessionReport
    from traen.interactions.session_report_write import put_session_report
    from traen.schemas.session_report import SessionReportPatch

    with session_scope(engine) as session:
        manual_key = log_manual_activity(session, _SELF_REPORT).activity_key
    with session_scope(engine) as session:
        put_session_report(session, manual_key, SessionReportPatch(notes="manual words"), source="chat")
    garmin_id = _seed_garmin(engine, "g-first")

    out: dict = {}
    w_done = threading.Event()

    def _write() -> None:
        try:
            with session_scope(engine) as session:
                out["w"] = put_session_report(session, "g-first", SessionReportPatch(session_rpe=7), source="chat")
        except BaseException as exc:  # noqa: BLE001 — reported to the test, not swallowed
            out["w"] = exc
        w_done.set()

    with session_scope(engine) as session:  # the sync supersedes the report and moves its record, uncommitted
        out["g"] = SyncService(session).transform_one(session.get(RawActivity, garmin_id)).id
        worker = threading.Thread(target=contextvars.copy_context().run, args=(_write,), daemon=True)
        worker.start()
        assert not w_done.wait(timeout=0.5), "the first record did not wait for the sync holding the recording"
    worker.join(timeout=_TIMEOUT_S)

    assert w_done.is_set(), "the write never returned"
    assert not isinstance(out["w"], BaseException), out["w"]
    with session_scope(engine) as session:
        [record] = session.execute(select(SessionReport)).scalars().all()
        assert record.raw_activity_id == garmin_id
        assert (record.session_rpe, record.notes) == (7, "manual words")  # one record, both words
