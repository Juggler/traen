"""`activity_detail_view` exposes the rich-sync fields (spec AC #1), the laps and an absent stream.

The core under the ``activity_detail`` tool, which publishes it through ``published_detail``."""

import json
from datetime import UTC, datetime

from traen.analytics.activity_view import activity_detail_view, resolve_activity
from traen.db.models import ActivityResult, ActivitySplit, ActivityStream, RawActivity
from traen.db.session import open_session
from traen.enums import SportType
from traen.schemas.streams import StreamPayload, encode_stream


def _detail(handle: str) -> dict:
    """One activity's detail as the core composes it, resolved by an id prefix."""
    with open_session() as session:
        return json.loads(json.dumps(activity_detail_view(resolve_activity(session, handle), session), default=str))


def test_the_detail_includes_rich_fields_and_stream(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with open_session() as s:
        raw = RawActivity(provider="garmin", provider_activity_id="1", raw_data={}, generated_by="t", processed=True)
        s.add(raw)
        s.flush()
        ar = ActivityResult(
            raw_activity_id=raw.id,
            sport_type=SportType.RUN,
            started_at=datetime(2026, 5, 13, 7, 14, tzinfo=UTC),
            duration_minutes=34,
            generated_by="t",
            data_tier="full",
            aerobic_te=2.6,
            te_label="AEROBIC_BASE",
            vo2max=49.0,
            calories=447,
            water_estimated_ml=612,
            avg_gct_ms=247.6,
            feel=75,
            workout_rpe=30,
            location_name="Riverside",
            weather={"temp_c": 17.8},
        )
        s.add(ar)
        s.flush()
        s.add(
            ActivityStream(
                activity_result_id=ar.id,
                step_s=5,
                start_ts=datetime(2026, 5, 13, 7, 14, tzinfo=UTC),
                payload=encode_stream(StreamPayload(step_s=5, channels={"hr": [140.0, 141.0]})),
            )
        )
        aid = str(ar.id)

    payload = _detail(aid[:8])
    assert payload["aerobic_te"] == 2.6
    assert payload["te_label"] == "AEROBIC_BASE"
    # The watch's ratings on the athlete's scales, with their source; the raw device
    # encodings (RPE x 10, feel 0-100) are not served (bug hunt BH-42).
    assert (payload["rpe"], payload["rpe_source"]) == (3.0, "watch")
    assert (payload["feel"], payload["feel_source"]) == (4, "watch")
    assert "workout_rpe" not in payload
    assert payload["weather"]["temp_c"] == 17.8
    assert payload["water_estimated_ml"] == 612
    # The stream metadata IS the coverage block (#319): a channel the row does
    # not carry is a stated absence, never a zero series and never a missing key.
    stream = payload["stream"]
    assert stream["step_s"] == 5 and stream["samples"] == 2
    assert stream["channels_present"] == ["hr"]
    assert stream["channels"]["hr"] == "present" and stream["channels"]["power"] == "not_carried"
    assert "power" in stream["not_carried"] and stream["hr_source"] == "not_recorded"
    assert "not recorded" in stream["statement"]


def test_the_detail_carries_the_laps(tmp_path, monkeypatch):
    """The detail must carry the laps themselves, not only the detector's
    grouping of them. On a pool swim the two routinely disagree — the laps come
    off the watch's length counting, `interval_analysis` off the per-second
    stream — and an agent served only the derivation cannot see the session that
    was actually swum, nor notice the disagreement."""
    monkeypatch.chdir(tmp_path)
    with open_session() as s:
        raw = RawActivity(provider="garmin", provider_activity_id="9", raw_data={}, generated_by="t", processed=True)
        s.add(raw)
        s.flush()
        ar = ActivityResult(
            raw_activity_id=raw.id, sport_type=SportType.SWIM,
            started_at=datetime(2026, 7, 30, 20, 0, tzinfo=UTC),
            duration_minutes=30, generated_by="t", data_tier="full",
        )
        s.add(ar)
        s.flush()
        s.add_all([
            ActivitySplit(
                activity_result_id=ar.id, split_order=1, split_type="warmup",
                duration_seconds=390, distance_meters=300.0, avg_pace="2:10",
            ),
            ActivitySplit(
                activity_result_id=ar.id, split_order=2, split_type="work",
                duration_seconds=330, distance_meters=400.0, avg_pace="1:22",
            ),
            ActivitySplit(
                activity_result_id=ar.id, split_order=3, split_type="rest",
                duration_seconds=15,
            ),
        ])
        aid = str(ar.id)

    payload = _detail(aid[:8])
    laps = payload["splits"]
    assert [lap["split_order"] for lap in laps] == [1, 2, 3]
    assert [lap["split_type"] for lap in laps] == ["warmup", "work", "rest"]
    # The maximal effort is legible as itself — distance and pace, not just a duration.
    assert laps[1]["distance_meters"] == 400.0 and laps[1]["avg_pace"] == "1:22"
    # A rest lap carries no distance, and empty keys are dropped rather than nulled.
    assert "distance_meters" not in laps[2]


def test_the_detail_stream_is_null_when_absent(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with open_session() as s:
        raw = RawActivity(provider="garmin", provider_activity_id="2", raw_data={}, generated_by="t", processed=True)
        s.add(raw)
        s.flush()
        ar = ActivityResult(
            raw_activity_id=raw.id,
            sport_type=SportType.SWIM,
            started_at=datetime(2026, 7, 1, 9, 1, tzinfo=UTC),
            duration_minutes=60,
            generated_by="t",
            data_tier="volume_only",
        )
        s.add(ar)
        s.flush()
        aid = str(ar.id)

    payload = _detail(aid[:8])
    assert payload["stream"] is None
    assert payload["aerobic_te"] is None  # honestly absent, not errored
