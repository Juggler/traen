"""The band of values traen accepts per anchor — pure vocabulary, no session.

One band per anchor, read by every path that takes a value in: a declaration
(``declare.normalize_declared_value``), the CSS test review (``css_review``, the
CSS computed from a css_400_200 test's two laps) and the battery review
(``battery_review``, the fitted CP / W′ and CS / D′). A declaration, through the tool or
`traen thresholds declare` (one core, `declare.declare_threshold_value`), and a reviewed one
are held to the same numbers.
"""

from __future__ import annotations

import math

from traen.clock_text import clock_text
from traen.db.models import AnchorId

#: A value outside its band is refused: most likely a unit mistake, a typo or a recording error.
#: In each anchor's canonical unit; a band's comment gives its basis.
PLAUSIBLE_BAND: dict[AnchorId, tuple[float, float]] = {
    AnchorId.FTP: (60.0, 600.0),
    AnchorId.CRITICAL_POWER: (60.0, 650.0),
    AnchorId.W_PRIME: (5.0, 50.0),  # kJ
    AnchorId.LT1_POWER: (40.0, 450.0),
    AnchorId.LTHR_CYCLING: (100.0, 210.0),
    AnchorId.HR_MAX_CYCLING: (140.0, 220.0),
    AnchorId.THRESHOLD_PACE: (1.8, 6.5),  # m/s (~9:15/km .. ~2:34/km) — floors sized for novice/older athletes
    AnchorId.CRITICAL_SPEED: (1.8, 7.0),
    AnchorId.D_PRIME: (50.0, 600.0),  # m
    AnchorId.LT1_PACE: (1.4, 6.0),
    AnchorId.LTHR_RUNNING: (100.0, 210.0),
    AnchorId.HR_MAX_RUNNING: (140.0, 225.0),
    # m/s, 2:02 .. 0:45.45 per 100 m (0:46 the fastest whole second accepted). Not physiology: no
    # source gives the distribution of CSS in adult swimmers (E-S19). A unit or typo guard on a
    # declared CSS and a lap-timing guard on one computed from a test's laps; the floor stays at or
    # below the LT1 swim floor over the 0.85 x CSS lower-boundary proxy
    # (`threshold_resolver._LOWER_PROXY_FRACTION_SWIM`, E-S16), so CSS is declarable wherever LT1
    # swim pace is (`test_css_band.py` holds the two together).
    AnchorId.CSS: (100 / 122, 2.2),
    AnchorId.LT1_PACE_SWIM: (0.7, 2.0),
}


def css_band_paces() -> str:
    """The CSS band as the swimmer reads it: the slowest and fastest whole-second paces it
    accepts, "2:02 to 0:46 per 100 m"."""
    lo, hi = PLAUSIBLE_BAND[AnchorId.CSS]
    return f"{clock_text(math.floor(100 / lo + 1e-9))} to {clock_text(math.ceil(100 / hi - 1e-9))} per 100 m"
