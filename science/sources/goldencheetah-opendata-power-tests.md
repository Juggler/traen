# GoldenCheetah OpenData: other cyclists' best efforts per ride

- **Citation:** GoldenCheetah, the OpenData project. https://huggingface.co/datasets/GoldenCheetah/opendata-test
  (revision 351f8bcb, 2026-11-26).
- **Type:** public data set (CC0), analysed by traen (`scripts/power_curve_backtest.py`); not a published study
- **Population:** anonymous users of GoldenCheetah, 2.6 million activities; no level, sex or age read. Rides with power
  between 2006 and 2020 were used
- **Access:** open (CC0); **File:** none
- **Read:** 2026-12-23 and 12-24, by the build (D310 to D312), the per-activity best powers, best times and heart rates

## How it was read
- **An all-out effort is inferred**, since nobody labelled one: even, near the rider's top heart rate, and the rider
  stopped after it (the limits: `EFFORT` in the script).
- **Forward in time only:** the rule reads each rider's rides in order and predicts each effort on its morning. A rider's
  first 90 days, an effort within 5 days of the last, and two more than about 40 % apart are not scored.
- Riders with two or more such efforts were split at random. The rule was chosen on half A; the numbers are half B's.

## Key findings (half B, 1,720 riders)
| Effort | n | The curve missed by | The effort before by | In the 80 % range | The curve reads high by |
|---|---|---|---|---|---|
| 1 min | 4,511 | 10.0 % | 11.2 % | 79 % | 2.9 % |
| 2 min | 2,984 | 9.8 % | 10.5 % | 79 % | 4.3 % |
| 3 min | 3,162 | 7.7 % | 8.7 % | 88 % | 2.8 % |
| 5 min | 3,715 | 7.3 % | 8.8 % | 86 % | 1.6 % |
| 8 min | 217 | 9.5 % | 11.2 % | 75 % | 6.3 % |
| 10 min | 7,720 | 7.7 % | 8.6 % | 80 % | 2.8 % |
| 20 min | 3,791 | 6.8 % | 8.4 % | 84 % | 0.2 % |
| 30 min | 4,954 | 7.0 % | 7.6 % | 82 % | 3.2 % |
| 60 min | 2,429 | 7.8 % | 8.4 % | 80 % | 3.8 % |
| 10 min and longer | 18,894 | 7.34 % | 8.27 % | 81 % | 2.5 % |
| of them, 90 days or more since the last | 2,816 | 9.0 % | 10.5 % | 78 % | 2.0 % |
| of them, after an easy month | 5,174 | 8.1 % | 9.0 % | 78 % | 2.8 % |
| of them, after a very easy month | 1,400 | 9.0 % | 10.0 % | 75 % | 3.1 % |

- The gain at 10 min and longer: 0.93 points (95 % 0.83 to 1.03, bootstrap over riders). Nearer than the effort before
  in 52 %: the gain is in the large misses.
- An easy month: the best 20 min of 28 days under 90 % of the half year's; a very easy one, under 80 %.
- **What each part is worth** (half A, 19,647 efforts of 10 min and longer; the rule 7.24 %, the effort before 8.38):
  without the average 7.50, without training 7.46, training that may only raise the level 7.49, reading 5.3 % high after
  an easy month against 3.1. At 20 min (4,026; the rule 6.80 %): 7.06, 7.03 and 6.81. An effort below the curve counted
  in full: 7.24, and 7.05 at 20 min. A hard edge at 28 days instead of the fade: 7.20; the fade is the price of a best
  that no day and no ride drops at once.
- **The best lately at a short duration** (half A): when it stood 25 to 35 % under the estimate, the next all-out effort
  there came in 7 to 9 % under it, and further under where it stood lower still. Moving the estimate 0.3 of the way (0.2
  and 0.4 are as good) took the miss from 10.7 to 10.1 % at 1 min, 10.7 to 9.9 at 2, 7.9 to 7.3 at 3 and 7.4 to 7.0 at
  5; on half B, with the rule as it was, from 10.5 to 9.9 at 1 min and 7.7 to 7.2 at 5. Not measured under 1 min. Age
  alone did not show: a rider's own height over the usual shape at 1 and 5 min held up to 16 months.
- **Riding time as a training response** (10 min and longer): 10 % more of it (42-day average) than at the last effort
  went with 0.5 % more power than that effort. Added to the curve, which already reads the best lately, it took the miss
  from 7.28 to 7.26 % on half A and 7.36 to 7.34 on half B: better where riding had fallen over a fifth (8.7 to 8.3),
  worse where it had risen (8.2 to 8.4). The better part is the curve's general high reading: with that taken off, a
  term for falls alone did nothing (8.39 to 8.46 on A, 8.07 to 8.04 on B). Boosted trees trained on half A, given
  everything the curve reads and more, missed 6.75 % on half B without riding time and 6.72 with it: about half a point
  is left in the data, and not in riding time.
- **Earlier forms of the rule** (half A; an hour's or a test's five-minute warm-up was filed differently, so the numbers
  do not compare with those above): other weights for the three parts at 20 min 5.86 to 6.27 against 5.92 % for equal
  ones; a look-back for training of 28 to 120 days 5.98 to 6.12; every ride over the curve a floor 7.09 against 6.85 for
  only an all-out or hard one. After an effort over 12 % below the curve, the next within 42 days found it 5 to 6 % high.
- **Shape**, power over 20-min power, the median rider. Inferred efforts within 60 days: 10 min 1.03, 5 min 1.13, 3 min
  1.21, 1 min 1.46, 30 min 0.93, 60 min 0.88. A season's bests: 10 min 1.06, 5 min 1.18, 3 min 1.27, 2 min 1.38, 1 min
  1.70, 30 s 2.21, 15 s 2.77, 5 s 3.36, 60 min 0.87 (few ride an hour all out).
- **Between riders** the spread of that shape (log) per square root of log duration: about 0.05 for the inferred efforts
  of 1 to 60 min, about 0.10 for a season's bests under 10 min.
- **Looking back** (one effort of 10 min or longer hidden, up to 12 a rider, an effort at least 5 days off on each side,
  none over 0.35 log from it; its 20-min power read from what is left). High or low in brackets.

| Half B, the hidden effort | n | The effort before | The curve of its morning | Halfway to the line | The effort after |
|---|---|---|---|---|---|
| All with a curve that morning (1,356 riders) | 6,223 | 8.84 % (-0.3) | 7.87 % (+2.3) | 7.14 % (+1.1) | 8.83 % (0.0) |
| 10 to 30 days between the two beside it | 1,507 | 7.50 % | 7.03 % | 6.24 % | 7.36 % |
| 30 to 90 days | 2,571 | 8.47 % | 7.47 % | 6.84 % | 8.60 % |
| 90 days to a year | 1,802 | 10.03 % | 8.74 % | 7.91 % | 9.88 % |
| Over a year | 343 | 11.27 % | 10.00 % | 9.37 % | 11.45 % |
| No curve that morning: the line alone | 390 | 11.98 % (+4.9) | | 8.93 % (+2.4) | 10.02 % (+1.6) |
| The next effort within 90 days | 5,538 | 8.83 % | 7.67 % | 6.98 % | 8.45 % (+0.4) |
| of them, 0 to 30, 30 to 60, 60 to 90 days on | 3,839, 1,154, 545 | | | | 7.97, 9.30, 10.03 % |

  Halfway against the morning's curve: 0.73 points (95 % 0.63 to 0.83), nearer in 58 %; half A (6,087) 6.98 against
  7.55 %, 0.57 points (0.47 to 0.68). On a first cut (half B, 5,207 efforts, 826 riders) the straight line alone missed
  by 7.25 %, halfway by 6.81, the morning's curve by 7.51.
- **Forms fixed beforehand that failed** (one athlete's own efforts, 20 min; the latest effort alone 3.1 %): a filter and
  two Gaussian processes, 3.6 to 4.5 %; this rule with a 90-day look-back for training, 2.9 against 2.8 %.

## Running (half B, 398 runners, 345 of them with an effort of 3 km or longer; the same rule, the runs' best times)
The rule, its weights and its look-back are the bike's, but for the training lately: the mean of the best three days
instead of the best one, and no further than 10 % from what the efforts say. An effort is inferred by the same marks
(`RUN_EFFORT` in the script).

| Effort | n | The curve missed by | The effort before by | In the 80 % range | The curve reads fast by |
|---|---|---|---|---|---|
| 800 m | 358 | 8.0 % | 9.2 % | 77 % | 2.6 % |
| 1,000 m | 728 | 7.9 % | 9.1 % | 76 % | 2.7 % |
| 1,500 m | 246 | 7.4 % | 8.4 % | 74 % | 1.6 % |
| 2,000 m | 160 | 6.6 % | 8.1 % | 78 % | 1.3 % |
| 3 km | 514 | 6.1 % | 7.0 % | 77 % | 1.5 % |
| 4 km | 464 | 5.6 % | 6.4 % | 78 % | 1.6 % |
| 5 km | 906 | 5.1 % | 5.8 % | 79 % | 1.7 % |
| 10 km | 599 | 4.9 % | 5.7 % | 83 % | 0.7 % |
| 15 km | 35 | 5.9 % | 7.6 % | 80 % | 0.9 % |
| Half marathon | 124 | 5.2 % | 7.0 % | 82 % | -1.4 % |
| 3 km and longer | 2,642 | 5.35 % | 6.20 % | 80 % | 1.3 % |
| of them, 90 days or more since the last | 623 | 6.6 % | 7.3 % | 79 % | 1.0 % |
| of them, after an easy month | 612 | 6.0 % | 6.6 % | 74 % | 2.0 % |
| of them, after a very easy month | 188 | 6.6 % | 7.0 % | 66 % | 2.5 % |
| of them, training over 10 % below the efforts | 261 | | | 75 % | 1.9 % |
| of them, training over 10 % above the efforts | 191 | | | 76 % | 1.3 % |

- The gain at 3 km and longer: 0.85 points (95 % 0.69 to 1.01); half A 5.33 against 6.29 % (2,745 efforts, 384
  runners), 0.96 points (0.83 to 1.10). Nearer than the effort before in 50 %: the gain is in the large misses.
- **How much training says** (half A, half B): of a difference between it and the efforts, up to 15 %, 0.24 and 0.25
  shows in the next effort; of all of them 0.16 and 0.17.
- **How it is read** (chosen with both halves seen). As on the bike: 5.45 and 5.46 %, and the estimate moved 4 % or more
  overnight on 1.2 and 1.3 % of ordinary running days. The best day within 7 %: 5.35 and 5.35, on 0.3 % of days, but it hardly
  follows training; within 10 %: 5.35 and 5.35, on 0.5 and 0.6. The best three days within 10 %: 5.33 and 5.35, on 0.3.
  The same over six weeks: 5.35 and 5.34; at a quarter's weight and no limit, 5.37 and 5.38. The third best day alone,
  or eight weeks: worse. No training: 5.53 and 5.52. Without the average: 5.58 and 5.59.
- **Shape**, speed over 5 km speed, all runners. Inferred efforts within 60 days: 1,500 m 1.09, 3 km 1.03, 10 km 0.97,
  half marathon 0.93. A season's bests: 800 m 1.14, 1,000 m 1.11.
- **More of the training, tried and left out.** Pace at a heart rate on ordinary runs: no gain over the rule (2,100
  efforts, 95 % -0.01 to 0.01 points). Weekly distance over 42 days, with training at a fifth: a gain of 0.11 points in
  one half (2,858 efforts, 95 % 0.06 to 0.17) and 0.05 in the other (2,678, 0.00 to 0.11); with half a year or more
  since the last effort 0.41 in the first (410) and -0.09 in the second (428), so not repeated.
- **Climbing** (sport-science-reviewer, 2026-12-24): the curve read 0.6 % fast on runs with under 5 m of climb a km and
  2.9 % on those with 15 to 25.
- The runners were split again when efforts of 800 m and 1 km were added and half marathons inside longer runs left out
  (half B before: 5.25 against 6.07 %, 3,044 efforts), so some of this half B had been in half A.

## Limits
Efforts are inferred, so some are not maximal and a true one can be missed. A noisy result counts in full against the
effort before and by a third against an average of three, so part of the gain is noise averaged away. Meters are
uncalibrated and unnamed; indoor and outdoor rides are mixed. Users of an analysis program, not a sample of cyclists.
Half B is held out by rider, not a fresh data set: earlier forms of the rule were scored on it. Which efforts are
scored, and at which duration, is decided by the rule itself. A run's distance is GPS or a foot
pod's, hills and treadmills are not told apart, and a hard repetition
with rest after it can pass for an all-out 800 m or 1 km, which would make the curve read fast there.

## Used by
E-S290, E-S291, E-S295, E-S296, E-S307
