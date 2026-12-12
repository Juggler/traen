"""traen's 7-day and 3-night readings re-implemented in numpy, for simulation (no illness days), and checked
against traen's own functions on the real nights (explore.py, step 0). The rules: traen/analytics/wellness_view.py
(compute_one_baseline, _compute_hrv_endpoint): the 7-day mean of the observed nights D-6..D (ln for HRV), scored
from 5 nights against the median of the observed nights D-34..D-7 (from 14; HRV's band from 21) over
max(1.4826 MAD, floor); resting HR and sleep words at |z| 1.0 / 1.5 / 2.0, HRV band at |z| 0.5. The 3-night mean
of the observed nights D-2..D."""

from __future__ import annotations

import numpy as np

FLOOR = {"overnight_hrv": 0.05, "resting_hr": 1.4826, "sleep_duration": 20.0}
CUT = {"overnight_hrv": 0.5, "resting_hr": 1.0, "sleep_duration": 1.0}
REF_MIN = {"overnight_hrv": 21, "resting_hr": 14, "sleep_duration": 14}


def shown(x: np.ndarray, metric: str) -> dict[str, np.ndarray]:
    """For each day with an observed value (x not NaN; HRV already in ln): the 7-day mean, 3-night mean, the
    reference median and spread, z, and the word's sign (-1, 0, +1; NaN where unscored), in the scoring space."""
    n = len(x)
    out = {k: np.full(n, np.nan) for k in ("r7", "r3", "med", "spread", "z", "sign", "n7", "n3", "refn")}
    obs = ~np.isnan(x)
    for d in range(34, n):
        if not obs[d]:
            continue
        w7 = x[d - 6:d + 1]; w7 = w7[~np.isnan(w7)]
        w3 = x[d - 2:d + 1]; w3 = w3[~np.isnan(w3)]
        ref = x[d - 34:d - 6]; ref = ref[~np.isnan(ref)]
        out["n7"][d], out["n3"][d], out["refn"][d] = len(w7), len(w3), len(ref)
        out["r3"][d] = w3.mean()
        if len(w7) >= 5:
            out["r7"][d] = w7.mean()
        if len(ref) >= 14:
            med = np.median(ref)
            sp = max(1.4826 * np.median(np.abs(ref - med)), FLOOR[metric])
            out["med"][d], out["spread"][d] = med, sp
            if len(w7) >= 5 and len(ref) >= REF_MIN[metric]:
                z = (out["r7"][d] - med) / sp
                out["z"][d] = z
                out["sign"][d] = 0 if abs(z) < CUT[metric] else np.sign(z)
    return out
