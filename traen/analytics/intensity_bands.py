"""How executed zone time folds into easy / moderate / hard — read off the one table.

The three bands are the three-zone model's domains: **easy** is below the first
threshold (LT1), **moderate** is between the two thresholds — tempo and threshold
work — and **hard** is above the second (LT2). They are not a table of their own.
Each zone's domain is read from the one intensity-domain table,
``traen.intensity_domains.DOMAIN_TABLE``, the same table the plan audit rolls
planned minutes up with and the executed band reader classifies with. So the
Stats intensity view (``int.weekly``) and the planned-week audit band every
zone of every served zone system the same way: bike power, bike and run HR, run
pace, and the swim pace zones by name.

Why threshold work is moderate and not hard, from the served doctrine:

- the load-management skill's distribution guardrails name the three columns
  "Low intensity", "Threshold/tempo" and "VO2 and harder", and its black-hole
  check reads the middle one as "threshold/moderate intensity";
- block-design's threshold reference calls zone 2 the "threshold zone in 3-zone
  model";
- the served zone tables (zones-and-testing) put every Z4 at or below the
  threshold anchor (bike 90–105 % of FTP, bike HR 94–100 % and run HR 95–100 % of
  LTHR, run pace 94–101 % of threshold speed), and Z5 / Z5a start at or above it;
- the research those skills cite draws the same lines: zone 2 between the first
  and second lactate or ventilatory thresholds, called threshold training, and
  zone 3 above the second (Seiler & Kjerland 2006; Stöggl & Sperlich 2015). Treff
  et al. (2019)'s polarization index uses the same three zones; counting
  threshold minutes as zone 3 would make threshold-heavy training read as
  polarized.

Issue #227 already refused to count a 90 % FTP sweet-spot bout as above-threshold
time in the audit. Until 2026-10-01 this module banded Z4 as hard — a mapping
copied from an early dashboard chart with no argument behind it — so the dose
called that same bout hard. It reads the one table now.

Heart rate lags power and pace, so HR time in zone under-reads short hard
intervals (Sylta et al. 2014). That is a limit of the measurement; it is not a
reason to move a zone boundary, and power does not lag.

``hr_band`` / ``power_band`` / ``band_for`` return ``None`` for a zone key they
do not recognise. Each caller states its own fallback out loud rather than
inheriting a silent one: the dose counts it as unclassified and the Stats view
as unread, because calling an unrecognised key "hard" would overstate the
intensity of a window.

**Session stimulus W4a has landed** (PR #439): the audit's former
``THREE_ZONE_ROLLUP`` is gone, and ``band_for`` reads
``DOMAIN_TABLE[key][zone].domain``, the same domains (Z4 mid everywhere); nothing
else here changed (``b5ff3d60:wiki/history/improvement-pipeline/CROSS_GAP_NOTES.md``, "The dose and Stats band on the
audit's three-zone table", and W4a's section).
"""

from __future__ import annotations

from traen.intensity_domains import DOMAIN_TABLE

#: The band each three-zone domain reads as. ``IntensityShare``'s field names
#: (``easy`` / ``moderate`` / ``hard``) predate this module's use of the table and
#: are kept: they name the same three domains.
BAND_OF_DOMAIN: dict[str, str] = {"low": "easy", "mid": "moderate", "high": "hard"}


#: The served zone system an HR zone key is read in. Friel's seven HR zones are
#: the same keys with the same domains on the bike and the run (a test pins it),
#: so HR minutes band without asking which sport's LTHR produced them.
HR_ZONE_SYSTEM: tuple[str, str] = ("run", "heart_rate")
#: The served zone system a power zone key is read in (Coggan, % of FTP).
POWER_ZONE_SYSTEM: tuple[str, str] = ("bike", "power")


def band_for(zone_system: tuple[str, str], zone: str) -> str | None:
    """Band of ``zone`` in a served zone system, ``(sport, metric)`` as the audit
    keys it (``("swim", "pace")`` reads ``"Threshold"``), or None if that system
    does not hold the key."""
    zone_class = DOMAIN_TABLE.get(zone_system, {}).get(zone)
    return BAND_OF_DOMAIN[zone_class.domain] if zone_class is not None else None


def hr_band(zone: str) -> str | None:
    """Band for an HR zone key, or None if the key is not recognised."""
    return band_for(HR_ZONE_SYSTEM, zone)


def power_band(zone: str) -> str | None:
    """Band for a power zone key, or None if the key is not recognised."""
    return band_for(POWER_ZONE_SYSTEM, zone)
