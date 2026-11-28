from traen.transformers.peak_calculator import compute_peak_paces, compute_peak_powers


def test_peak_power_5s():
    # 100 seconds: 50s at 200W, 10s at 400W, 40s at 200W
    power_stream = [200] * 50 + [400] * 10 + [200] * 40
    peaks = compute_peak_powers(power_stream)
    assert peaks["peak_power_5s"].value == 400


def test_peak_power_1min():
    power_stream = [300] * 60 + [200] * 60
    peaks = compute_peak_powers(power_stream)
    assert peaks["peak_power_1min"].value == 300


def test_peak_power_too_short():
    power_stream = [400, 400, 400]
    peaks = compute_peak_powers(power_stream)
    assert peaks["peak_power_5s"] is None


def test_peak_power_20min():
    power_stream = [260] * 1200 + [200] * 300
    peaks = compute_peak_powers(power_stream)
    assert peaks["peak_power_20min"].value == 260


def test_peak_power_no_data():
    peaks = compute_peak_powers([])
    assert peaks["peak_power_5s"] is None
    assert peaks["peak_power_1min"] is None


def test_peak_pace_400m():
    # 240 records: first 120 at 3.33 m/s, next 120 at 5.0 m/s
    records = []
    cum = 0.0
    for _ in range(120):
        cum += 3.33
        records.append({"speed": 3.33, "distance_accum": cum})
    for _ in range(120):
        cum += 5.0
        records.append({"speed": 5.0, "distance_accum": cum})
    paces = compute_peak_paces(records)
    assert paces["400m"] is not None
    assert paces["400m"].value < 100  # best 400m under 100 seconds


def test_peak_pace_800m():
    """Stream covering 1km total at 5 m/s → 800m should be found."""
    records = []
    cum = 0.0
    for _ in range(200):  # 200s at 5 m/s = 1000m total
        cum += 5.0
        records.append({"speed": 5.0, "distance_accum": cum})
    paces = compute_peak_paces(records)
    assert paces["800m"] is not None
    assert paces["800m"].value <= 160  # 800m at 5m/s = 160s


def test_peak_pace_new_distances_too_short():
    """Short activity should return None for longer distances."""
    records = []
    cum = 0.0
    for _ in range(110):  # 110s at 4 m/s = 440m total — enough for 400m but not 800m
        cum += 4.0
        records.append({"speed": 4.0, "distance_accum": cum})
    paces = compute_peak_paces(records)
    assert paces["400m"] is not None
    assert paces["800m"] is None
    assert paces["1mile"] is None
    assert paces["3km"] is None


def test_peak_pace_empty():
    paces = compute_peak_paces([])
    assert paces["400m"] is None
    assert paces["1km"] is None
    assert paces["800m"] is None


def test_peak_power_30s():
    # 120s stream: 60s at 200W, 30s at 500W, 30s at 200W
    power_stream = [200] * 60 + [500] * 30 + [200] * 30
    peaks = compute_peak_powers(power_stream)
    assert peaks["peak_power_30s"].value == 500


def test_peak_power_3min():
    power_stream = [320] * 180 + [200] * 120
    peaks = compute_peak_powers(power_stream)
    assert peaks["peak_power_3min"].value == 320


def test_peak_power_12min():
    power_stream = [275] * 720 + [200] * 180
    peaks = compute_peak_powers(power_stream)
    assert peaks["peak_power_12min"].value == 275


def test_peak_power_60min():
    power_stream = [230] * 3600 + [200] * 300
    peaks = compute_peak_powers(power_stream)
    assert peaks["peak_power_60min"].value == 230


def test_peak_power_60min_too_short():
    """Activity shorter than 60min should return None for 60min window."""
    power_stream = [250] * 3000  # 50 minutes
    peaks = compute_peak_powers(power_stream)
    assert peaks["peak_power_60min"] is None
    assert peaks["peak_power_20min"] is not None


# ── the start offset (gap 3) ────────────────────────────────────────────────
# The position of a peak inside its activity is what makes two peaks comparable
# — a 20-minute best at minute 15 and one at hour 3 are different observations.
# It is unrecoverable once the stream is gone, so these assert it exactly.


def test_peak_power_start_offset_is_the_window_position():
    # 600s: 300s at 200W, 30s at 500W starting at index 300, then 200W again.
    power_stream = [200] * 300 + [500] * 30 + [200] * 270
    peaks = compute_peak_powers(power_stream)
    assert peaks["peak_power_30s"].value == 500
    assert peaks["peak_power_30s"].start_index == 300


def test_peak_power_start_offset_zero_when_the_effort_is_first():
    """0 is a real offset — "started immediately" — not a missing value."""
    power_stream = [500] * 30 + [200] * 300
    peaks = compute_peak_powers(power_stream)
    assert peaks["peak_power_30s"].start_index == 0
    assert peaks["peak_power_30s"].start_index is not None


def test_peak_power_start_offset_ties_go_to_the_earliest_window():
    """Where the same value was produced twice, the earlier window is credited.

    Deliberate: it reports the effort as less fatigued, which claims less about
    the athlete's durability than crediting the later one would.
    """
    power_stream = [500] * 30 + [200] * 300 + [500] * 30
    peaks = compute_peak_powers(power_stream)
    assert peaks["peak_power_30s"].start_index == 0


def test_peak_pace_start_offset_is_the_window_position():
    """200s of walking, then 200s at 5 m/s — the best 800m starts at the handover.

    Exactly 199, not 200: a pace window accumulates distance *after* its start
    marker, so the marker is the last slow sample and the effort is the 160
    seconds that follow it. That is still "199 seconds of active work preceded
    this effort", which is what the offset means.
    """
    records = []
    cum = 0.0
    for _ in range(200):
        cum += 1.0
        records.append({"speed": 1.0, "distance_accum": cum})
    for _ in range(200):
        cum += 5.0
        records.append({"speed": 5.0, "distance_accum": cum})
    paces = compute_peak_paces(records)
    assert paces["800m"].value == 160
    assert paces["800m"].start_index == 199


def test_peak_offsets_count_active_seconds_only():
    """The scans run over active records, so a pause is not in the offset.

    This is the property that makes the offset a measure of WORK preceding the
    effort rather than clock time — a café stop is not preceding work. The
    transformer filters `is_pause` before building the stream, so a paused
    stretch simply is not in the list the index counts.
    """
    # Caller has already dropped 600s of pause: 60s easy, then the 30s effort.
    active_only = [200] * 60 + [500] * 30 + [200] * 60
    peaks = compute_peak_powers(active_only)
    assert peaks["peak_power_30s"].start_index == 60
