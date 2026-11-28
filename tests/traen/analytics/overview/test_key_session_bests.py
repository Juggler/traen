"""``athlete_overview``'s key sessions read a run's best 1 km only where the duration curve would
trust its speed stream: a GPS spike (a recorded maximum past ``RUN_MAX_CREDIBLE_SPEED_MS``) or a
blocking artefact fabricates a fast "best", which the curve and the same overview's best 3 km
already leave out. The key-session row used to read it, and called an easy run key on it."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from traen.analytics.duration_curve import RUN_MAX_CREDIBLE_SPEED_MS
from traen.analytics.overview.sections_recent import _best, _is_key


def _run(*, max_speed_ms: float, anomalies: list[str] | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(), raw_activity_id=uuid.uuid4(), sport_type=SimpleNamespace(value="run"),
        title=None, duration_minutes=30, anomalies=anomalies, max_speed_ms=max_speed_ms,
    )


def _data(*runs: SimpleNamespace) -> SimpleNamespace:
    # A 1 km in 2:30 against a threshold speed of 4 m/s (4:10 per km): 6.7 m/s, past the key bar.
    return SimpleNamespace(
        run_peaks={r.id: {1000.0: 150.0} for r in runs},
        load_anchors={"threshold_speed": SimpleNamespace(value=4.0)},
    )


def test_a_spiked_run_has_no_best_1k_and_is_not_key_on_it():
    clean = _run(max_speed_ms=5.0)
    spiked = _run(max_speed_ms=RUN_MAX_CREDIBLE_SPEED_MS + 4.0)
    data = _data(clean, spiked)
    assert _best(data, clean, 1000.0) == 150.0 and _is_key(data, clean)
    assert _best(data, spiked, 1000.0) is None
    assert not _is_key(data, spiked)


def test_a_run_with_a_blocking_artefact_has_no_best_1k():
    run = _run(max_speed_ms=5.0, anomalies=["unrealistic_speed"])
    assert _best(_data(run), run, 1000.0) is None
