"""HR dropout, adjudicated by a second signal (gap 8 §2.3, built on §2.6's corpus).

**Why this could not ship in the 2026-08-09 pass, and why it can now.** §2.3 was
specified and deliberately not built because its threshold was plausible rather
than measured: *"< 60 bpm during active running"* is a guess, and this gap ships
no constant it cannot defend. §2.6 named the route to a measured one — the only
corpus in this archive where a second, independently measured signal can
adjudicate an HR reading — and was itself blocked on `hr_source` being empty.
The 2026-08-10 backfill filled `hr_source`, so the cross-check ran on 2026-08-15
(`4027e4955^:scripts/gap08_hr_power_crosscheck.py`, production, read-only; deleted in
the pipeline close-out) and every constant below is a
number out of it.

**What the cross-check found, and it inverted the premise.** §0.2(c) reported the
signature as *"implausibly low samples inside an active stream, on 46 of 60
recent runs per athlete"*. That count did not condition on the athlete moving.
Re-run requiring genuine running speed, over **393 050 paired (HR, speed)
samples across 801 runs**, only **8 runs** carry a single sub-60 sample and the
longest is **10 seconds**; the second athlete has **zero** in 86 473 samples. The
"46 of 60" signature was overwhelmingly *real low HR during walk breaks, stops
and warm-up* — not sensor dropout. Conditioning on the second signal is
therefore not a refinement of the rule, it is the whole rule.

**Where the real problem is.** On the bike, where power adjudicates: of 233
activities carrying both HR and power (**237 141 paired samples**), **2** carry a
sustained dropout — 2025-10-04 (452 samples, ~38 min of a 76-min ride) and
2025-10-20 (320 samples, ~27 min of a 40-min ride). Both wrist-optical. Those two
activities have roughly half their HR wrong, feeding `avg_hr`, time-in-zone, the
load score and decoupling, and nothing in the system said so.

**Why a duration floor rather than a count.** The archive's episodes are **1-4
samples (5-20 s) or 320-452 samples (27-38 min)** and there is nothing in
between. A floor anywhere inside that hole separates the two populations without
being tuned to either, which is why one exists at all — see `_MIN_SUSTAINED_S`.

**The sensor is the explanation**, which §2.3 could not assume: wrist-optical
carries 5 of 116 adjudicable activities with candidates and a 452-sample
maximum; paired-sensor carries 1 of 19 with a 1-sample maximum.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from traen.schemas.validity import HrDropout, ValidityState

#: Below this, an HR reading taken while the athlete is demonstrably working is
#: not a physiological low. Measured, not assumed: above 150 W the 1st percentile
#: of observed HR is **113.6 bpm** over 191 473 samples, and above 2.5 m/s it is
#: **111.2 bpm** over 393 050 samples. 60 sits far below both, so the rule cannot
#: clip a real reading — it is deliberately a floor on absurdity, not a boundary
#: drawn through the distribution.
_HR_CEILING_BPM = 60.0

#: "Demonstrably working" on the bike. Roughly half of this athlete's FTP; the
#: percentiles above are computed at exactly this floor.
_POWER_FLOOR_W = 150.0

#: "Demonstrably running" — 2.5 m/s is 6:40/km, which is running and not walking.
#: THIS CONSTANT IS THE LOAD-BEARING ONE. Without it the rule fires on 46 of 60
#: runs, and those firings are real low HR during walk breaks and stops rather
#: than dropouts. Removing it does not loosen the rule, it invalidates it.
_SPEED_FLOOR_MS = 2.5

#: An unbroken stretch this long is a broken sensor rather than a stray sample.
#: THE SEPARATION IS MEASURED, not asserted. Over every adjudicable activity in
#: the archive, the longest implausible stretch per activity — computed with no
#: floor at all — lands in exactly two clumps:
#:
#:     5-30 s   16 activities
#:     30-60 s   0
#:     1-5 min   0
#:     5-20 min  0
#:     >20 min   2   (1 620 s and 1 595 s)
#:
#: The largest stray is **20 s** and the smallest real dropout is **1 595 s**, so
#: any floor from ~25 s to ~26 min classifies the archive identically. 60 sits
#: deep inside that empty region, which is what makes it defensible rather than
#: tuned. The second athlete has **no** adjudicable candidate at any length.
_MIN_SUSTAINED_S = 60


class _Scan(BaseModel):
    """What one pass over a recording finds: the second signal read, the working samples, the implausible
    ones, and the longest unbroken run of them (its first sample index and its length, in samples)."""

    model_config = ConfigDict(extra="forbid")

    label: str
    working: int
    affected: int
    longest: int
    longest_start: int


def _scan(
    hr: list[float | None],
    *,
    power: list[float | None] | None,
    speed: list[float | None] | None,
    step_s: int,
) -> _Scan | None:
    """The rule itself, once: None when there is no second signal, when the sensor never read plausibly
    while the athlete was working (guard 2), or when no implausible stretch reaches ``_MIN_SUSTAINED_S``."""
    if power and any(p is not None for p in power):
        second, floor, label = power, _POWER_FLOOR_W, "power"
    elif speed and any(s is not None for s in speed):
        second, floor, label = speed, _SPEED_FLOOR_MS, "speed"
    else:
        return None

    n = min(len(hr), len(second))
    working = 0
    affected = 0
    longest = 0
    longest_start = 0
    current = 0
    plausible = 0
    for i in range(n):
        h, s = hr[i], second[i]
        if h is None or s is None or s < floor:
            current = 0
            continue
        working += 1
        if h < _HR_CEILING_BPM:
            affected += 1
            current += 1
            if current > longest:
                longest, longest_start = current, i - current + 1
        else:
            plausible += 1
            current = 0

    # Guard 2 — the sensor never once read plausibly while the athlete was
    # demonstrably working, so it was not measuring him at all. Independent of
    # guard 1 on purpose: guard 1 trusts a summary column, this one only trusts
    # the stream, and a row with a spurious `avg_hr` over a dead channel needs
    # the second. On the archive the false positives run 100 % implausible while
    # the two true dropouts run 81 % and 67 %, so nothing real is near this line.
    if plausible == 0:
        return None
    if longest * step_s < _MIN_SUSTAINED_S:
        return None
    return _Scan(label=label, working=working, affected=affected, longest=longest, longest_start=longest_start)


def low_reading_stretch(
    hr: list[float | None],
    *,
    power: list[float | None] | None = None,
    speed: list[float | None] | None = None,
    step_s: int = 1,
) -> tuple[int, int] | None:
    """Where :func:`hr_dropout` fires, as ``[start, end)`` in elapsed seconds: its longest unbroken low
    stretch, or None when it does not fire. The same rule and guards, read for the heart-rate detector's
    ``low_reading`` finding (WP47), which needs the place and not only the count. The detector reads the 1 s
    records (``step_s=1``); the 60 s floor was measured on 5 s bins, and ``traen findings scan`` compares the
    two (``step_s=5`` over binned series)."""
    if not hr or not any(h is not None for h in hr):
        return None
    scan = _scan(hr, power=power, speed=speed, step_s=step_s)
    if scan is None:
        return None
    return scan.longest_start * step_s, (scan.longest_start + scan.longest) * step_s


def hr_dropout(
    hr: list[float | None] | None,
    *,
    has_hr: bool,
    power: list[float | None] | None = None,
    speed: list[float | None] | None = None,
    step_s: int,
) -> HrDropout | None:
    """Stretches of HR that the activity's own second signal contradicts.

    Returns None when there is nothing to say *or nothing to say it with* — no HR
    channel, no second signal, or no sustained contradiction. The middle case is
    the important one and it is deliberately silent rather than reassuring: an
    activity with no power and no speed cannot be adjudicated, and reporting
    "no dropout found" there would claim a check that did not happen.

    ``power`` is preferred over ``speed`` when both are present: it is measured
    by an independent device, whereas speed on an indoor ride is derived from the
    same unit that reports the HR.

    **A DROPOUT IS A STRETCH INSIDE AN OTHERWISE VALID SIGNAL, and the two guards
    below are what enforce that.** The first production replay of this function
    fired on **313 activities and 311 of them were wrong**: a bike computer with
    no HR sensor connected records the channel as a run of zeros rather than as
    nulls, so the whole activity read as one enormous dropout. Both athletes were
    affected and every false positive carried ``avg_hr IS NULL`` — the activity
    had no heart rate at all, which is absence, and absence is `hr_provenance`'s
    subject rather than this one's. The two survivors were the two the offline
    cross-check had already named.
    """
    if not hr or step_s <= 0:
        return None
    # Guard 1 — the row has no HR summary, so no sensor produced a reading to
    # drop out of. Mirrors `hr_provenance`'s `has_hr` contract deliberately, so
    # both functions answer "was there heart rate here" the same way.
    if not has_hr:
        return None

    scan = _scan(hr, power=power, speed=speed, step_s=step_s)
    if scan is None:
        return None
    label, working, affected, longest = scan.label, scan.working, scan.affected, scan.longest
    longest_s = longest * step_s

    affected_s = affected * step_s
    share = (affected / working) if working else 0.0
    return HrDropout(
        affected_samples=affected,
        affected_seconds=affected_s,
        longest_run_seconds=longest_s,
        working_samples=working,
        adjudicated_by=label,
        state=ValidityState.OBSERVED_CAVEATED,
        statement=(
            f"This activity's heart rate contains {affected_s // 60} min {affected_s % 60} s "
            f"of readings below {int(_HR_CEILING_BPM)} bpm recorded while "
            f"{'power was above %d W' % int(_POWER_FLOOR_W) if label == 'power' else 'the athlete was running'}"
            f" — {share:.0%} of the working portion, the longest unbroken stretch being "
            f"{longest_s // 60} min {longest_s % 60} s. The {label} channel is measured "
            f"independently and says the athlete was working throughout, so these are sensor "
            f"dropouts rather than a physiological low. They are NOT missing values: the FIT "
            f"parser interpolates across gaps, so they are already inside this activity's "
            f"average HR, time-in-zone, load score and decoupling figure. Nothing here has "
            f"been corrected — treat every HR-derived number on this session as unusable "
            f"rather than merely uncertain, and do not compare it against another session."
        ),
    )
