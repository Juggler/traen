"""A minimal FIT encoder for the tests' synthetic activity files.

Written for the m004 coaching simulation (TASK-005, ARCH-005), whose simulated Garmin account
handed traen's sync the bytes a device would have uploaded; it moved here when that simulation
was deleted with the in-app agents (2026-10-29), because ``fit_factory`` builds its census-shaped
FIT bytes with it. Not a test module: it defines no ``test_*`` function. traen reads a FIT file
in exactly one place,
``traen.transformers.fit_parser.parse_fit``, and through it exactly eight messages: ``file_id``,
``device_info``, ``record``, ``lap``, ``length``, ``session``, ``hr`` (the beats a chest strap
stored itself) and ``split`` (global 312, the
watch's own steps, WP15; fitparse's profile predates it, so it decodes as ``unknown_312``). This
module writes those eight, a timer ``event`` and nothing else, in the protocol's binary layout:

- a 14-byte file header: protocol 1.0, the profile version, the size of the data section,
  ``.FIT``, and the header's own CRC;
- for each message type, one definition message before its first data message, then the data
  messages, little-endian;
- the closing CRC-16 over header and data, which the decoder checks.

Field numbers, base types, scales and offsets are the FIT profile's, as ``fitparse`` (traen's
decoder) knows them. A caller passes PHYSICAL values — metres, seconds, m/s, aware datetimes,
enum numbers — and they are scaled, offset and range-checked into raw integers here. ``None``
is written as the base type's invalid value, which the decoder reads back as absent; a value
that does not fit its field raises rather than wrapping, because a wrapped heart rate would
reach the transform as a plausible wrong number.

Why an encoder of our own rather than a dependency: seven messages and some forty fields are a
few hundred lines, every byte of which the round-trip tests decode with the real decoder; a
FIT SDK would add a dependency to ``pyproject.toml`` for the same seven messages. The brief for
this task prefers the minimal encoder and reserves a dev-only dependency for the case where
this proves infeasible; it did not.
"""

from __future__ import annotations

import struct
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, NamedTuple

#: FIT ``date_time`` counts seconds from 1989-12-31T00:00:00Z.
FIT_EPOCH = datetime(1989, 12, 31, tzinfo=UTC)
#: Protocol 1.0: no developer fields and no 64-bit types, which these seven messages never need.
PROTOCOL_VERSION = 0x10
#: The profile revision the field tables below follow (21.32). The decoder does not gate on it.
PROFILE_VERSION = 2132


class BaseType(NamedTuple):
    """A FIT base type: its number in a definition message, its ``struct`` code, its invalid value."""

    number: int
    code: str
    invalid: int


ENUM = BaseType(0x00, "B", 0xFF)
SINT8 = BaseType(0x01, "b", 0x7F)
UINT8 = BaseType(0x02, "B", 0xFF)
SINT16 = BaseType(0x83, "h", 0x7FFF)
UINT16 = BaseType(0x84, "H", 0xFFFF)
SINT32 = BaseType(0x85, "i", 0x7FFFFFFF)
UINT32 = BaseType(0x86, "I", 0xFFFFFFFF)
UINT8Z = BaseType(0x0A, "B", 0x00)
UINT16Z = BaseType(0x8B, "H", 0x0000)
UINT32Z = BaseType(0x8C, "I", 0x00000000)
BYTE = BaseType(0x0D, "B", 0xFF)

#: The "z" types reserve 0 as invalid; every other type reserves its own extreme value.
_ZERO_INVALID = frozenset({UINT8Z.number, UINT16Z.number, UINT32Z.number})


class Field(NamedTuple):
    """One profile field. ``raw = round((physical + offset) * scale)``; ``timestamp`` marks a
    FIT ``date_time``, written as seconds since :data:`FIT_EPOCH` from an aware datetime; a ``count``
    above 1 is an array, passed as that many values."""

    number: int
    base: BaseType
    scale: float = 1.0
    offset: float = 0.0
    timestamp: bool = False
    count: int = 1


class MessageType(NamedTuple):
    number: int
    fields: dict[str, Field]


def _ts(number: int) -> Field:
    return Field(number, UINT32, timestamp=True)


#: The messages ``parse_fit`` reads, with the fields the simulation writes. Names are the
#: decoder's names, so a value written as ``avg_heart_rate`` is read back as ``avg_heart_rate``.
PROFILE: dict[str, MessageType] = {
    "file_id": MessageType(0, {
        "type": Field(0, ENUM),
        "manufacturer": Field(1, UINT16),
        "product": Field(2, UINT16),
        "serial_number": Field(3, UINT32Z),
        "time_created": _ts(4),
    }),
    "device_info": MessageType(23, {
        "timestamp": _ts(253),
        "device_index": Field(0, UINT8),
        "device_type": Field(1, UINT8),
        "manufacturer": Field(2, UINT16),
        "serial_number": Field(3, UINT32Z),
        "product": Field(4, UINT16),
        "software_version": Field(5, UINT16, scale=100),
        "source_type": Field(25, ENUM),
    }),
    "record": MessageType(20, {
        "timestamp": _ts(253),
        "heart_rate": Field(3, UINT8),
        "cadence": Field(4, UINT8),
        "distance": Field(5, UINT32, scale=100),
        "power": Field(7, UINT16),
        "fractional_cadence": Field(53, UINT8, scale=128),
        "enhanced_speed": Field(73, UINT32, scale=1000),
        "enhanced_altitude": Field(78, UINT32, scale=5, offset=500),
        # Undocumented: the decoder hands them back as ``unknown_134`` and ``unknown_144``.
        "strap_contact": Field(134, UINT8),
        "strap_heart_rate": Field(144, UINT8),
    }),
    # A beat the strap stored, with the watch's time for it; then eight at a time, each beat's low 12
    # bits of event time packed two in three bytes. One FIT message (132) in the two shapes it takes.
    "hr_anchor": MessageType(132, {
        "timestamp": _ts(253),
        "fractional_timestamp": Field(0, UINT16, scale=32768),
        "filtered_bpm": Field(6, UINT8),
        "event_timestamp": Field(9, UINT32, scale=1024),
    }),
    "hr": MessageType(132, {
        "filtered_bpm": Field(6, UINT8, count=8),
        "event_timestamp_12": Field(10, BYTE, count=12),
    }),
    "lap": MessageType(19, {
        "timestamp": _ts(253),
        "message_index": Field(254, UINT16),
        "event": Field(0, ENUM),
        "event_type": Field(1, ENUM),
        "start_time": _ts(2),
        "total_elapsed_time": Field(7, UINT32, scale=1000),
        "total_timer_time": Field(8, UINT32, scale=1000),
        "total_distance": Field(9, UINT32, scale=100),
        "total_cycles": Field(10, UINT32),
        "total_calories": Field(11, UINT16),
        "avg_heart_rate": Field(15, UINT8),
        "max_heart_rate": Field(16, UINT8),
        "avg_cadence": Field(17, UINT8),
        "max_cadence": Field(18, UINT8),
        "avg_power": Field(19, UINT16),
        "max_power": Field(20, UINT16),
        "total_ascent": Field(21, UINT16),
        "total_descent": Field(22, UINT16),
        "intensity": Field(23, ENUM),
        "lap_trigger": Field(24, ENUM),
        "sport": Field(25, ENUM),
        "num_lengths": Field(32, UINT16),
        "normalized_power": Field(33, UINT16),
        "first_length_index": Field(35, UINT16),
        "swim_stroke": Field(38, ENUM),
        "sub_sport": Field(39, ENUM),
        "num_active_lengths": Field(40, UINT16),
        "total_moving_time": Field(52, UINT32, scale=1000),
        "avg_fractional_cadence": Field(80, UINT8, scale=128),
        "enhanced_avg_speed": Field(110, UINT32, scale=1000),
        "enhanced_max_speed": Field(111, UINT32, scale=1000),
    }),
    "length": MessageType(101, {
        "timestamp": _ts(253),
        "message_index": Field(254, UINT16),
        "event": Field(0, ENUM),
        "event_type": Field(1, ENUM),
        "start_time": _ts(2),
        "total_elapsed_time": Field(3, UINT32, scale=1000),
        "total_timer_time": Field(4, UINT32, scale=1000),
        "total_strokes": Field(5, UINT16),
        "avg_speed": Field(6, UINT16, scale=1000),
        "swim_stroke": Field(7, ENUM),
        "avg_swimming_cadence": Field(9, UINT8),
        "length_type": Field(12, ENUM),
    }),
    "session": MessageType(18, {
        "timestamp": _ts(253),
        "message_index": Field(254, UINT16),
        "event": Field(0, ENUM),
        "event_type": Field(1, ENUM),
        "start_time": _ts(2),
        "sport": Field(5, ENUM),
        "sub_sport": Field(6, ENUM),
        "total_elapsed_time": Field(7, UINT32, scale=1000),
        "total_timer_time": Field(8, UINT32, scale=1000),
        "total_distance": Field(9, UINT32, scale=100),
        "total_cycles": Field(10, UINT32),
        "total_calories": Field(11, UINT16),
        "avg_heart_rate": Field(16, UINT8),
        "max_heart_rate": Field(17, UINT8),
        "avg_cadence": Field(18, UINT8),
        "max_cadence": Field(19, UINT8),
        "avg_power": Field(20, UINT16),
        "max_power": Field(21, UINT16),
        "total_ascent": Field(22, UINT16),
        "total_descent": Field(23, UINT16),
        "first_lap_index": Field(25, UINT16),
        "num_laps": Field(26, UINT16),
        "trigger": Field(28, ENUM),
        "normalized_power": Field(34, UINT16),
        "pool_length": Field(44, UINT16, scale=100),
        "pool_length_unit": Field(46, ENUM),
        "num_active_lengths": Field(47, UINT16),
        "total_moving_time": Field(59, UINT32, scale=1000),
        "avg_fractional_cadence": Field(92, UINT8, scale=128),
        "enhanced_avg_speed": Field(124, UINT32, scale=1000),
        "enhanced_max_speed": Field(125, UINT32, scale=1000),
    }),
    "event": MessageType(21, {
        "timestamp": _ts(253),
        "event": Field(0, ENUM),
        "event_type": Field(1, ENUM),
    }),
    # The FIT SDK 21.x profile's ``split``: fitparse 1.2.0 does not know it, so these names are
    # the SDK's, and the decoder hands the fields back as ``unknown_<number>`` raw values.
    "split": MessageType(312, {
        "message_index": Field(254, UINT16),
        "split_type": Field(0, ENUM),
        "total_elapsed_time": Field(1, UINT32, scale=1000),
        "total_timer_time": Field(2, UINT32, scale=1000),
        "total_distance": Field(3, UINT32, scale=100),
        "start_time": _ts(9),
        "end_time": _ts(27),
    }),
}

# The profile's enum numbers the simulation writes. fitparse decodes each back to its name.
FILE_ACTIVITY = 4
MANUFACTURER = {"garmin": 1, "development": 255, "zwift": 260}
#: ``garmin_product`` 65534: a file Garmin Connect wrote itself, as for a manual entry.
GARMIN_PRODUCT_CONNECT = 65534
SOURCE_TYPE = {"ant": 0, "antplus": 1, "bluetooth": 2, "bluetooth_low_energy": 3, "wifi": 4, "local": 5}
#: ANT+ device types (read through fitparse's ``antplus_device_type`` subfield).
ANTPLUS_DEVICE_TYPE = {"bike_power": 11, "heart_rate": 120}
#: Bluetooth LE numbers a heart-rate sensor 1. fitparse 1.2.0 has no BLE subfield, so the
#: decoder hands traen the bare ``device_type`` 1 beside ``source_type`` bluetooth_low_energy —
#: exactly the case ``fit_parser._announces_hr_sensor`` reads against the BLE enum.
BLE_DEVICE_TYPE_HEART_RATE = 1
EVENT = {"timer": 0, "session": 8, "lap": 9, "length": 28}
EVENT_TYPE = {"start": 0, "stop": 1, "stop_all": 4}
#: ``interval`` (5) is the SDK's and not fitparse 1.2.0's, which decodes it as the bare 5: what
#: every lap of a run on this watch's interval feature carries.
INTENSITY = {"active": 0, "rest": 1, "warmup": 2, "cooldown": 3, "interval": 5}
LAP_TRIGGER = {"manual": 0, "time": 1, "distance": 2, "session_end": 7}
#: ``split_type`` (FIT SDK 21.x): the interval steps, and run/walk detection's run, which a free
#: run writes beside its one whole-run ``interval_active``.
SPLIT_TYPE = {
    "interval_active": 3, "interval_rest": 4, "interval_warmup": 5, "interval_cooldown": 6,
    "interval_recovery": 7, "interval_other": 8, "rwd_run": 17, "rwd_walk": 18, "rwd_stand": 22,
}
SPORT = {"generic": 0, "running": 1, "cycling": 2, "swimming": 5}
SUB_SPORT = {
    "generic": 0, "treadmill": 1, "street": 2, "trail": 3, "track": 4, "indoor_cycling": 6,
    "road": 7, "lap_swimming": 17, "open_water": 18, "virtual_activity": 58,
}
SWIM_STROKE = {"freestyle": 0, "backstroke": 1, "breaststroke": 2, "butterfly": 3, "drill": 4, "mixed": 5, "im": 6}
LENGTH_TYPE = {"idle": 0, "active": 1}
SESSION_TRIGGER_ACTIVITY_END = 0
DISPLAY_MEASURE_METRIC = 0
DEVICE_INDEX_CREATOR = 0

_CRC_TABLE = (
    0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
    0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400,
)


def crc16(data: bytes, crc: int = 0) -> int:
    """The FIT CRC-16 (the protocol's nibble-table algorithm) over ``data``."""
    for byte in data:
        tmp = _CRC_TABLE[crc & 0xF]
        crc = (crc >> 4) & 0x0FFF
        crc = crc ^ tmp ^ _CRC_TABLE[byte & 0xF]
        tmp = _CRC_TABLE[crc & 0xF]
        crc = (crc >> 4) & 0x0FFF
        crc = crc ^ tmp ^ _CRC_TABLE[(byte >> 4) & 0xF]
    return crc


def _valid_range(base: BaseType) -> tuple[int, int]:
    bits = struct.calcsize("<" + base.code) * 8
    if base.code.islower():  # signed: the invalid value is the type's maximum
        return -(1 << (bits - 1)), base.invalid - 1
    if base.number in _ZERO_INVALID:
        return 1, (1 << bits) - 1
    return 0, base.invalid - 1


def _raw(message: str, name: str, field: Field, value: Any) -> int:
    if value is None:
        return field.base.invalid
    if field.timestamp:
        if not isinstance(value, datetime) or value.tzinfo is None:
            raise ValueError(f"{message}.{name} is a FIT date_time and needs an aware datetime, got {value!r}")
        raw = round((value - FIT_EPOCH).total_seconds())
    else:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{message}.{name} needs a number, got {value!r}")
        raw = round((value + field.offset) * field.scale)
    low, high = _valid_range(field.base)
    if field.base is BYTE:  # an array of bytes is invalid only when every one of them is 0xFF
        high = 0xFF
    if not low <= raw <= high:
        raise ValueError(f"{message}.{name} = {value!r} does not fit its FIT field (raw {raw} outside {low}..{high})")
    return raw


def encode_fit(messages: Sequence[tuple[str, Mapping[str, Any]]]) -> bytes:
    """Encode ``(message name, {field: physical value})`` pairs, in file order, as FIT bytes.

    Each message type is defined once, over every field any of its messages carries; a message
    that lacks one of those fields writes the invalid value for it. At most 16 message types fit
    the local-type numbering, far more than the seven the profile above holds.
    """
    fields_by_type: dict[str, set[str]] = {}
    for name, values in messages:
        if name not in PROFILE:
            raise ValueError(f"unknown FIT message {name!r}; the encoder writes {sorted(PROFILE)}")
        unknown = set(values) - set(PROFILE[name].fields)
        if unknown:
            raise ValueError(f"{name} has no field(s) {sorted(unknown)} in the encoder's profile")
        fields_by_type.setdefault(name, set()).update(k for k, v in values.items() if v is not None)

    body = bytearray()
    layouts: dict[str, tuple[int, list[str], struct.Struct]] = {}
    for name, values in messages:
        if name not in layouts:
            message_type = PROFILE[name]
            present = sorted(fields_by_type[name], key=lambda f: message_type.fields[f].number)
            if not present:
                raise ValueError(f"every {name} message is empty; there is nothing to define")
            local = len(layouts)
            codec = struct.Struct("<B" + "".join(
                message_type.fields[f].base.code * message_type.fields[f].count for f in present))
            layouts[name] = (local, present, codec)
            body += struct.pack("<BBBHB", 0x40 | local, 0, 0, message_type.number, len(present))
            for field_name in present:
                field = message_type.fields[field_name]
                size = field.count * struct.calcsize("<" + field.base.code)
                body += struct.pack("<BBB", field.number, size, field.base.number)
        local, present, codec = layouts[name]
        fields = PROFILE[name].fields
        body += codec.pack(local, *(
            _raw(name, f, fields[f], value)
            for f in present
            for value in (values[f] if fields[f].count > 1 else (values.get(f),))
        ))

    header = struct.pack("<BBHI4s", 14, PROTOCOL_VERSION, PROFILE_VERSION, len(body), b".FIT")
    header += struct.pack("<H", crc16(header))
    data = header + bytes(body)
    return data + struct.pack("<H", crc16(data))
