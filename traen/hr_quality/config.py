"""Every quantity the heart-rate detector reads, in one place (WP47 PR 1).

They are the science pre-reviews' starting quantities, to be re-measured on the archive (the read-only scan,
``traen findings scan --dry-run``). Each says its source: **[S]** derived from a source, **[A]** a heuristic, to
be found on the archive. They are fitted to no one: the first pre-review's acceptance bar asks that, once
measured, they are said to rest on one athlete's archive.
"""

from __future__ import annotations

#: The onset a detector skips: about three time constants of heart rate after a change of output, where it is
#: still rising toward its level [S: 3 tau, E-S63; Hunt 2015, tau 57.6 +/- 23.6 s on treadmill speed steps].
ONSET_SKIP_S = 180

#: A start plateau: heart rate at least this far above the same recording's heart rate at the same output
#: later [A].
PLATEAU_EXCESS_BPM = 10
#: ... held at least this long [S: 3 tau, E-S63] ...
PLATEAU_MIN_S = 180
#: ... beginning within this many seconds of the start [A; practitioner E-S60: "warm up 5-10 min"] ...
PLATEAU_START_WITHIN_S = 20 * 60
#: ... and ending in a sudden fall (the step below). Walking back from the fall, a run of seconds read at the
#: same output WITHOUT that excess, or with no same-output reference at all, ends the stretch only once it is
#: longer than this; a shorter dip is crossed [A: a heuristic, about two time constants (E-S63); a brief right
#: reading inside a wrong stretch is not its end, and an unbounded span without evidence is not part of it].
PLATEAU_MAX_DIP_S = 120
#: A plateau's heart rate "tracks the cadence" in a second where it lies within this many bpm of the cadence or
#: of half of it, the sign of a wrist sensor locked onto repetitive motion [A: "within a few bpm", the
#: archive-reading review; E-S62]. A number on the finding only: no rule reads it yet.
CADENCE_MATCH_BPM = 5

#: A sudden change: heart rate moves at least this many bpm ... [S: a load-driven change closes only part of
#: its gap in 10 s, about 16 % at the mean tau of 57.6 s and about 39 % at a fast tau of 20 s, so a
#: physiological 15 bpm step needs a gap of about 38 bpm even for a fast heart; E-S63] ...
STEP_BPM = 15
#: ... within this many seconds ...
STEP_WITHIN_S = 10
#: ... with output steady for this long on each side, and the new level held for this long [A: reuses the
#: low-reading check's 60 s floor, ``validity/dropout.py``].
STEADY_WINDOW_S = 60
STEP_HOLD_S = 60
#: Output is steady when it stays within this share of its own level, and the "same output" of a reference is
#: within this share of the stretch's [S/A: at Hunt's gain, 5 % of a running speed moves steady heart rate by
#: about 4 bpm; for power it assumes power about proportional to speed on the flat].
STEADY_TOLERANCE = 0.05
#: A finding and a sudden change closer than this to a low-reading stretch's edge are the same event: the
#: low reading's fall into it and rise out of it are not reported again [A].
LOW_READING_EDGE_S = 15
#: The least same-output reference a plateau's excess is read against, in seconds [A].
PLATEAU_MIN_REFERENCE_S = 120

#: The detector's version, stored on every finding: a change to any rule or quantity above raises it.
#: 2 (WP47 PR 2): the start plateau's stretch reaches back across pauses and short dips; its numbers gain the
#: cadence comparison.
DETECTOR_VERSION = 2
