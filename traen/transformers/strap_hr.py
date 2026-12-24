"""The heart rate a chest strap measured well, and no other (WORKLOG D309).

A Garmin watch with a paired strap may record the strap's heart rate one minute and its own wrist sensor's the next,
and a strap on dry skin reads wrong while it reads steadily: either looks like a heart rate, and neither is one
(E-S60, E-S283). Since July 2026 the watch's file says which it was. A run's seconds the strap did not measure well
lose their heart rate here, inside the parser, so no average, zone, lap, drift, trend or load downstream can count
them. Nothing is modelled or repaired (E-S73): a second keeps what a sensor measured, or it holds nothing.

**What the file says** (undocumented fields, worked out from recordings). Each ``record`` carries the strap's contact
with the skin (:data:`CONTACT_FIELD`, 0 bad to 100 good) and the strap's own rate (:data:`STRAP_HR_FIELD`) beside the
recorded one. The ``hr`` messages carry the beats the strap stored itself, each with its own time, from before the
watch had linked to it as well.

**A second keeps its heart rate** when one of the two holds:

1. *The strap measured it live*: contact is established (:func:`_established`) and the recorded value is the strap's,
   within :data:`SAME_BPM`. Contact is established after :data:`SETTLE_S` of unbroken good contact; a loss of up to
   :data:`LONG_LOSS_S` leaves it so (the strap's reading holds through one), a longer one ends it. The clock counts a
   pause: a strap settles on the skin through it.
2. *The strap stored it* (:class:`StoredBeats`): the last :data:`BEAT_WINDOW_S` of its beats agree with the rate it
   states for them, beat by beat and in their count (:func:`_settled_stretches`). A strap that wakes or dries fails
   that for its first minutes. Agreement alone proves consistency, not truth (E-S285), so a stretch of them is used
   only where the live strap bears out the same stretch (:func:`_stored_rates`).

Every number is traen's own heuristic, measured on one athlete's recordings against their usual rate at a pace; no
source gives one (E-S284). A sudden jump with good contact stays: contact is what is judged, never the value (E-S67).

**Runs only**, one session a file, and only a file that carries the fields: a run without a linked strap, an older
one, a ride and a Zwift file keep every heart rate they recorded. A strap that never had contact leaves its run none.
Two rules that came with it reach every file: decoupling needs heart rate on 80 % of each half (E-S288), and a run rated
by heart rate needs it on 80 % of the run (E-S287).
"""

from __future__ import annotations

import datetime as dt
from bisect import bisect_right
from collections.abc import Sequence
from typing import TYPE_CHECKING, NamedTuple

import structlog

if TYPE_CHECKING:
    from fitparse.records import DataMessage

    from traen.transformers.fit_parser import FitRecord

logger = structlog.get_logger(__name__)

#: fitparse's names for the two ``record`` fields its profile does not know, by their numbers.
CONTACT_FIELD, STRAP_HR_FIELD = "unknown_134", "unknown_144"

#: The least contact that is good. The watch writes 0 or 100; the line between them is free.
GOOD_CONTACT = 80
#: How far the recorded rate may sit from the strap's and still be it, bpm.
SAME_BPM = 2
#: The unbroken good contact that establishes it: a strap reads low for about this long after a long loss.
SETTLE_S = 30
#: The longest loss that leaves contact established.
LONG_LOSS_S = 60

#: The beats a stored beat is judged on: those of the seconds before it, itself the last. And how long its rate holds:
#: a second takes the last beat's.
BEAT_WINDOW_S, BEAT_HOLD_S = 30, 2
#: How far a beat's interval may sit from the one its stated rate implies, and the share of beats that must not.
#: One premature beat puts two intervals out, so it does not cost the window.
BEAT_TOLERANCE, MIN_BEATS_AGREEING = 0.15, 0.90
#: How far the beats' count may sit from the mean stated rate.
RATE_TOLERANCE = 0.05
#: A stretch of stored beats against the live strap, before any of it is used: the seconds both must hold, how far
#: apart a second may read, and the share that must not.
MIN_SHARED_S, SHARED_BPM, MIN_SHARED_AGREEING = 30, 5, 0.90
#: The step in the rate that ends a stretch. A strap agrees with itself on wrong beats only by missing every second one
#: (or more), which halves its rate; a heart does not move by a quarter from one beat to the next.
MAX_RATE_STEP = 0.25

#: The share of good-contact seconds that must record the strap's own rate for the fields to mean what they are read
#: as. Low, because a watch may record its wrist through most of a run beside a strap that reads.
MIN_FIELDS_AGREEING = 0.10

#: The clock of an ``hr`` message's event times, ticks a second.
_TICKS = 1024


class StrapSecond(NamedTuple):
    """What one ``record`` says of the strap: its contact and its own rate, each None when not written."""

    contact: float | None
    bpm: float | None


def strap_second(values: dict) -> StrapSecond:
    """The strap's two fields from a ``record`` message's values by name."""
    contact, bpm = (
        v if isinstance(v, (int, float)) else None for v in (values.get(CONTACT_FIELD), values.get(STRAP_HR_FIELD))
    )
    return StrapSecond(contact, bpm)


class StoredBeats:
    """The beats a strap stored itself, off the file's ``hr`` messages in file order: ``beats``, each its time and the
    rate the strap states at it (``filtered_bpm``).

    A message states one beat by ``event_timestamp`` (with ``timestamp``, the watch's clock for it), or eight by
    ``event_timestamp_12``: the low 12 bits of each beat's event time, two packed in three bytes, each counted on from
    the beat before. fitparse decodes neither the packing nor the clock. The 12 bits come round every 4 seconds, so a
    strap that recorded no beat for longer dates the beats after it that much early."""

    def __init__(self) -> None:
        self.beats: list[tuple[dt.datetime, float]] = []
        self._ticks: int | None = None
        #: The watch's time at the ticks beside it.
        self._anchor: tuple[dt.datetime, int] | None = None

    def add(self, message: DataMessage) -> None:
        fields: dict = {}
        for field in message.fields:  # the first of a name: fitparse adds its own expansion after it
            fields.setdefault(field.name, field)
        rates = _tuple(fields["filtered_bpm"].value) if "filtered_bpm" in fields else ()
        if (packed := fields.get("event_timestamp_12")) is not None:
            if self._ticks is None:
                return
            ticks = []
            for low in _unpacked(_tuple(packed.raw_value)):
                self._ticks += (low - (self._ticks & 0xFFF)) & 0xFFF
                ticks.append(self._ticks)
        elif (event := fields.get("event_timestamp")) is not None and isinstance(event.raw_value, int):
            self._ticks = event.raw_value
            ticks = [self._ticks]
            stamp = fields["timestamp"].value if "timestamp" in fields else None
            if isinstance(stamp, dt.datetime):
                part = fields["fractional_timestamp"].value if "fractional_timestamp" in fields else None
                self._anchor = (stamp + dt.timedelta(seconds=part if isinstance(part, float) else 0.0), self._ticks)
        else:
            return
        if self._anchor is None:
            return
        at, origin = self._anchor
        self.beats += [
            (at + dt.timedelta(seconds=(tick - origin) / _TICKS), float(rate))
            for tick, rate in zip(ticks, rates, strict=False) if isinstance(rate, (int, float)) and rate > 0
        ]


def _tuple(value: object) -> tuple:
    return value if isinstance(value, tuple) else (value,)


def _unpacked(raw: tuple) -> list[int]:
    """Two 12-bit counts in every three bytes, low bits first."""
    if not all(isinstance(byte, int) for byte in raw):
        return []
    out = []
    for i in range(0, len(raw) - 2, 3):
        out += [raw[i] | (raw[i + 1] & 0xF) << 8, raw[i + 1] >> 4 | raw[i + 2] << 4]
    return out


def _established(times: Sequence[dt.datetime], good: Sequence[bool]) -> list[bool]:
    """Whether contact is established at each second (the module docstring's rule 1). It starts lost, and a loss ends
    where unbroken good contact began, once that has lasted :data:`SETTLE_S`: a contact that comes and goes is one
    loss, not many short ones."""
    held = [False] * len(good)
    lost_from: int | None = 0
    good_from: int | None = None
    ever = False
    for i, ok in enumerate(good):
        if not ok:
            good_from = None
            lost_from = i if lost_from is None else lost_from
            held[i] = False
            continue
        good_from = i if good_from is None else good_from
        if lost_from is not None:
            if _seconds(times, good_from, i) < SETTLE_S:
                continue
            if ever and _seconds(times, lost_from, good_from) <= LONG_LOSS_S:
                held[lost_from:i] = [True] * (i - lost_from)
            lost_from, ever = None, True
        held[i] = True
    if ever and lost_from is not None and _seconds(times, lost_from, len(good) - 1) <= LONG_LOSS_S:
        held[lost_from:] = [True] * (len(good) - lost_from)
    return held


def _seconds(times: Sequence[dt.datetime], start: int, end: int) -> float:
    return (times[end] - times[start]).total_seconds()


def _settled_stretches(beats: Sequence[tuple[dt.datetime, float]]) -> list[list[tuple[dt.datetime, float]]]:
    """The strap's stored beats that bear out the rate stated for them (rule 2), in the stretches they come in: over
    :data:`LONG_LOSS_S` without one (a hole in the beats and the window after it), or a step in the rate of over
    :data:`MAX_RATE_STEP`, starts a new one."""
    beats = sorted(beats)
    agrees = [False] + [
        abs((at - before).total_seconds() * rate / 60 - 1) <= BEAT_TOLERANCE
        for (before, _), (at, rate) in zip(beats, beats[1:], strict=False)
    ]
    out: list[list[tuple[dt.datetime, float]]] = []
    first = agreeing = 0
    total = 0.0
    window = dt.timedelta(seconds=BEAT_WINDOW_S)
    for i, (at, rate) in enumerate(beats):
        agreeing, total = agreeing + agrees[i], total + rate
        while beats[first][0] <= at - window:
            agreeing, total, first = agreeing - agrees[first], total - beats[first][1], first + 1
        count = i - first + 1
        if (
            not agrees[i]
            or agreeing < MIN_BEATS_AGREEING * count
            or abs(count * 60 / BEAT_WINDOW_S / (total / count) - 1) > RATE_TOLERANCE
        ):
            continue
        last = out[-1][-1] if out else None
        if last is None or at - last[0] > dt.timedelta(seconds=LONG_LOSS_S) or abs(rate / last[1] - 1) > MAX_RATE_STEP:
            out.append([])
        out[-1].append((at, rate))
    return out


def _stored_rates(
    times: Sequence[dt.datetime], beats: Sequence[tuple[dt.datetime, float]], live: Sequence[int | None]
) -> list[int | None]:
    """The strap's stored rate at each second, in the stretches that read as the live strap does over enough of the
    seconds that hold both; None elsewhere. A strap that misses every second beat agrees with itself (E-S285), not with
    this, and it may do so for its first minutes alone, so each stretch has to match by itself."""
    out: list[int | None] = [None] * len(times)
    for stretch in _settled_stretches(beats):
        ats = [at for at, _ in stretch]
        rates = {
            i: round(stretch[k][1]) for i, now in enumerate(times)
            if (k := bisect_right(ats, now) - 1) >= 0 and (now - ats[k]).total_seconds() <= BEAT_HOLD_S
        }
        apart = [abs(rate - live[i]) for i, rate in rates.items() if live[i] is not None]
        if len(apart) >= MIN_SHARED_S and sum(d <= SHARED_BPM for d in apart) >= MIN_SHARED_AGREEING * len(apart):
            for i, rate in rates.items():
                out[i] = rate
    return out


def keep_strap_hr(records: list[FitRecord], strap: Sequence[StrapSecond], stored: StoredBeats) -> bool:
    """Take the heart rate off every record the strap did not measure well, in place, and mark it
    (``FitRecord.hr_discarded``). Returns whether the rule ran: False leaves the records as they were, on a file
    without the strap's fields, or one where good contact hardly ever goes with the strap's own rate
    (:data:`MIN_FIELDS_AGREEING`), so that a firmware that gives the numbers another meaning costs no heart rate.

    ``strap`` runs beside ``records``, on the watch's own clock, before any gap is filled."""
    at = [i for i, r in enumerate(records) if r.timestamp is not None]
    if not any(strap[i].contact is not None and strap[i].bpm for i in at):
        return False
    good = [(strap[i].contact or 0) >= GOOD_CONTACT and bool(strap[i].bpm) for i in at]
    same = [bool(records[i].hr and strap[i].bpm) and abs(records[i].hr - strap[i].bpm) <= SAME_BPM for i in at]
    if any(good) and sum(g and s for g, s in zip(good, same, strict=True)) < MIN_FIELDS_AGREEING * sum(good):
        logger.warning("strap_hr.fields_not_understood", good_seconds=sum(good))
        return False
    times = [records[i].timestamp for i in at]
    live = [
        records[i].hr if held and is_strap else None
        for i, held, is_strap in zip(at, _established(times, good), same, strict=True)
    ]
    beats = _stored_rates(times, stored.beats, live)
    kept = dict(zip(at, (a if a is not None else b for a, b in zip(live, beats, strict=True)), strict=True))
    for i, record in enumerate(records):
        hr = kept.get(i)
        record.hr_discarded = hr is None and record.hr is not None
        record.hr = hr
    return True
