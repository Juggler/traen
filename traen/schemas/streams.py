"""Persisted per-activity stream payload (downsampled FIT time series).

Stored zlib-compressed in activity_streams.payload; this module is the ONLY
reader/writer of those bytes. Units: hr bpm, power W, speed m/s, cadence
sport-native, altitude m, distance cumulative m, gct ms, vertical_oscillation
cm, stride_length cm, stance_time_balance % (left foot, FIT-native),
vertical_ratio % (FIT-native), grade % (rise over run — DERIVED from altitude
over distance, see ``transformers/stream_builder.derive_grade``).

``STREAM_CHANNELS`` is closed on purpose: a channel the payload can carry is a
channel every reader may be asked about, so adding one is a schema change with
a test (``test_stream_builder.test_the_channel_set_is_closed_and_pinned``), not a
dict key. ``DERIVED_CHANNELS`` names the members that are computed from other
channels rather than binned from FIT records — a reader can find one on a row
whose stored payload predates it, computed at read, and the coverage block says
which happened.

**Coverage.** A stream that does not carry a channel is not a stream where that
channel was zero, and a reader that cannot tell the two apart reports "no
power" where the truth is "no power METER" (gap 9's trap; gap 16's rule that
silence is never a finding). :class:`StreamCoverage` is the typed answer served
beside the arrays by every stream read: for every name in ``STREAM_CHANNELS``,
whether it is present, derived at read, carried but empty, or not carried at all.

**Pauses.** A device pause is a gap, never a zero: a bin's mean covers the
seconds the device recorded, and a bin wholly inside a pause is None on
``PAUSE_MASKED_CHANNELS``. ``StreamPayload.pause_masked`` says a payload was
built that way; one stored before (None) is repaired at read where it can be
(``UNMARKED_ZERO_GAP_CHANNELS``).

**Recording holes.** A hole the FIT gap-fill does not interpolate (longer than
``fit_parser.MAX_INTERPOLATED_GAP_S`` with the timer running) is None on every
channel but ``distance``, which is summed from recorded speed and so holds
still through it: after a hole the cumulative distance is short by the travel
the recorder never wrote, and ``grade`` is never derived across one.
"""
from __future__ import annotations

import enum
import zlib
from collections.abc import Collection
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from traen.enums import HrSource

STREAM_CHANNELS = (
    "hr", "power", "speed", "cadence", "altitude", "distance",
    "gct", "vertical_oscillation", "stride_length",
    "stance_time_balance", "vertical_ratio",
    "grade",
)

#: Channels computed from other channels rather than binned from FIT records.
#: Stored on rows transformed since 2026-09-13; derived at read for older rows.
DERIVED_CHANNELS = ("grade",)

#: The unit each channel is stored in — the module docstring's list, as data, so
#: a toolkit result (#320) can label every number it serves without a second
#: copy of the list. Keys are exactly ``STREAM_CHANNELS`` (pinned by test).
CHANNEL_UNITS: dict[str, str] = {
    "hr": "bpm",
    "power": "W",
    "speed": "m/s",
    "cadence": "rpm/spm",
    "altitude": "m",
    "distance": "m",
    "gct": "ms",
    "vertical_oscillation": "cm",
    "stride_length": "cm",
    "stance_time_balance": "%",
    "vertical_ratio": "%",
    "grade": "%",
}


#: The channels a pause-filled second carries no reading on. The FIT gap-fill
#: writes a paused second as HR 0 / 0 W / 0 m/s / cadence 0 so the 1 Hz stream
#: stays positionally honest; binned as values they read as measurements in
#: every toolkit statistic and diluted the bin straddling a pause (BH-17). The
#: stream builder writes None for them on a pause second instead, as the
#: interval analytics have since audit 2.15. Distance stays cumulative (a
#: paused athlete travels nowhere) and altitude stays a fact.
PAUSE_MASKED_CHANNELS = ("hr", "power", "speed", "cadence")

#: The channels whose 0 a reader takes as a gap on a payload stored before the
#: masking (``StreamPayload.pause_masked`` None). An HR of 0 is never a reading. A
#: cadence of 0 can be one (a coast, a standing second), but at read it cannot be
#: told from a pause placeholder, so it goes too: until the retransform rebuilds
#: the stream, a cadence statistic on an unmarked payload covers the seconds the
#: legs turned, and a marked payload keeps a coast's 0. Power and speed are left
#: as stored: a 0 W coast and a standing 0 m/s are readings, and dropping every
#: zero would lift each average power and pace read off an unmarked payload.
UNMARKED_ZERO_GAP_CHANNELS = ("hr", "cadence")


class StreamPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step_s: int
    channels: dict[str, list[float | None]]
    # 1 Hz seconds the FIT gap-fill INTERPOLATED across smart-recording gaps
    # (pause-filled seconds are not counted — those are rest, not invention).
    # None on a payload written before the field existed: "not recorded" is a
    # different statement from 0, and the coverage block keeps them apart.
    interpolated_seconds: int | None = None
    # True on every payload the builder writes: a pause second is a gap (None)
    # on PAUSE_MASKED_CHANNELS, so a 0 in them is a reading — a 0 W coast, a
    # standing second. None on a payload stored before the masking (BH-17,
    # 2026-10), whose pause seconds may still sit there as 0: a reader that
    # must tell a coast from a pause (the FTP test window) decides by this
    # field, and ``read_stream`` repairs the UNMARKED_ZERO_GAP_CHANNELS of an
    # unmarked payload. Stored payloads change only through a retransform.
    pause_masked: bool | None = None

    @field_validator("channels")
    @classmethod
    def _validate_channels(cls, v: dict[str, list[float | None]]):
        unknown = set(v) - set(STREAM_CHANNELS)
        if unknown:
            raise ValueError(f"unknown stream channels: {sorted(unknown)}")
        lengths = {len(series) for series in v.values()}
        if len(lengths) > 1:
            raise ValueError(f"channel length mismatch: {sorted(lengths)}")
        return v

    @property
    def samples(self) -> int:
        """Bins per channel (every channel has the same length by validation)."""
        return len(next(iter(self.channels.values()), []))


def encode_stream(payload: StreamPayload) -> bytes:
    return zlib.compress(payload.model_dump_json().encode("utf-8"), 6)


def decode_stream(blob: bytes) -> StreamPayload:
    return StreamPayload.model_validate_json(zlib.decompress(blob))


class ChannelState(str, enum.Enum):
    """What a stream read can say about one channel.

    ``NOT_CARRIED`` and ``CARRIED_EMPTY`` are kept apart deliberately: the
    first is "no sensor / not in the file", the second is "the channel was
    written and holds no value", and a writer that emits the second is telling
    a reader something the first would hide. ``DERIVED`` is a channel computed
    at read time from carried channels — the value is real, its provenance is
    the current derivation, not the stored bytes.
    """

    PRESENT = "present"
    DERIVED = "derived"
    CARRIED_EMPTY = "carried_empty"
    NOT_CARRIED = "not_carried"


class StreamCoverage(BaseModel):
    """Which channels a stream read could read, and which it could not.

    Served BESIDE the arrays by every stream read so a toolkit result can say
    "not observed" and "not carried" as two different things. ``channels`` names
    every member of ``STREAM_CHANNELS`` — it is never empty and never partial,
    so an absent channel is a stated absence, not a missing key (the MCP read
    layer strips empty containers, which is why the absences are also inside the
    map and not only in the two lists).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    step_s: int = Field(description="Seconds per bin.")
    samples: int = Field(ge=0, description="Bins per channel.")
    channels: dict[str, ChannelState] = Field(
        description="Every channel the payload schema knows, with its state on this stream."
    )
    channels_present: list[str] = Field(
        description="Channels a reader can take values from (present or derived), in schema order."
    )
    not_carried: list[str] = Field(description="Channels this stream does not carry at all.")
    carried_empty: list[str] = Field(description="Channels carried with no value in any bin.")
    interpolated_fraction: float | None = Field(
        default=None, ge=0.0, le=1.0,
        description=(
            "Share of the 1 Hz seconds the FIT gap-fill interpolated across smart-recording "
            "gaps; None when the stored payload predates the field (the statement says so)."
        ),
    )
    hr_source: HrSource | Literal["not_recorded"] = Field(
        description="The stored HR provenance enum, or 'not_recorded' when the row carries none."
    )
    statement: str = Field(description="One sentence a reader can quote: what was read, what could not be.")


def stream_coverage(
    payload: StreamPayload,
    *,
    hr_source: HrSource | None,
    derived: Collection[str] = (),
) -> StreamCoverage:
    """The coverage block for one decoded payload.

    ``derived`` names the channels ``complete_derived_channels`` added at read
    time (they are in ``payload.channels`` now, but were not in the stored bytes).
    A channel present with at least one value is ``present``; present and
    all-``None`` is ``carried_empty``; absent is ``not_carried``.
    """
    derived_set = set(derived)
    states: dict[str, ChannelState] = {}
    for name in STREAM_CHANNELS:
        series = payload.channels.get(name)
        if series is None:
            states[name] = ChannelState.NOT_CARRIED
        elif not any(v is not None for v in series):
            states[name] = ChannelState.CARRIED_EMPTY
        elif name in derived_set:
            states[name] = ChannelState.DERIVED
        else:
            states[name] = ChannelState.PRESENT

    present = [n for n, s in states.items() if s in (ChannelState.PRESENT, ChannelState.DERIVED)]
    not_carried = [n for n, s in states.items() if s is ChannelState.NOT_CARRIED]
    carried_empty = [n for n, s in states.items() if s is ChannelState.CARRIED_EMPTY]
    samples = payload.samples

    fraction: float | None = None
    if payload.interpolated_seconds is not None and samples > 0:
        fraction = round(min(1.0, payload.interpolated_seconds / (samples * payload.step_s)), 3)

    readable = ", ".join(
        f"{n} (derived at read)" if states[n] is ChannelState.DERIVED else n for n in present
    ) or "no channel"
    parts = [f"Carries {readable} at {payload.step_s} s over {samples} samples"]
    if not_carried:
        parts.append(f"not carried: {', '.join(not_carried)}")
    if carried_empty:
        parts.append(f"carried but empty: {', '.join(carried_empty)}")
    if fraction is None:
        parts.append("interpolation share not recorded (payload predates the field; a retransform records it)")
    else:
        parts.append(f"{fraction:.0%} of seconds interpolated across recording gaps")
    parts.append(
        "HR source not recorded on the row" if hr_source is None else f"HR source {hr_source.value}"
    )
    return StreamCoverage(
        step_s=payload.step_s,
        samples=samples,
        channels=states,
        channels_present=present,
        not_carried=not_carried,
        carried_empty=carried_empty,
        interpolated_fraction=fraction,
        hr_source=hr_source if hr_source is not None else "not_recorded",
        statement="; ".join(parts) + ".",
    )
