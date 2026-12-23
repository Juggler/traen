# GoldenCheetah OpenData: other cyclists' best efforts per ride

- **Citation:** GoldenCheetah, the OpenData project. https://huggingface.co/datasets/GoldenCheetah/opendata-test
  (revision 351f8bcb, 2026-11-26).
- **Type:** public data set (CC0), analysed by traen (`scripts/power_curve_backtest.py`); not a published study
- **Population:** anonymous users of GoldenCheetah, 2.6 million activities; no level, sex or age read. Rides with power
  between 2006 and 2020 were used
- **Access:** open (CC0); **File:** none
- **Read:** 2026-12-23, by the build (D309), the per-activity best powers and heart rates

## How it was read
- **An all-out effort is inferred**, since nobody labelled one: even, near the rider's top heart rate, and the rider
  stopped after it (the limits: `EFFORT` in the script).
- **Forward in time only:** the rule reads each rider's rides in order and predicts each effort on its morning. A rider's
  first 90 days, an effort within 5 days of the last, and two more than about 40 % apart are not scored.
- Riders with two or more such efforts were split at random. The rule was chosen on half A; the numbers are half B's.

## Key findings (half B, 1,720 riders)
| Effort | n | The curve missed by | The effort before by | In the 80 % range | The curve reads high by |
|---|---|---|---|---|---|
| 1 min | 4,505 | 10.0 % | 11.2 % | 80 % | 2.2 % |
| 2 min | 2,982 | 9.7 % | 10.5 % | 80 % | 3.9 % |
| 3 min | 3,155 | 7.7 % | 8.7 % | 88 % | 2.5 % |
| 5 min | 3,708 | 7.3 % | 8.8 % | 86 % | 1.2 % |
| 8 min | 217 | 9.2 % | 11.2 % | 75 % | 5.8 % |
| 10 min | 7,720 | 7.6 % | 8.6 % | 80 % | 2.6 % |
| 20 min | 3,790 | 6.9 % | 8.4 % | 84 % | 0.1 % |
| 30 min | 4,953 | 6.9 % | 7.6 % | 82 % | 3.1 % |
| 60 min | 2,427 | 7.8 % | 8.4 % | 80 % | 3.7 % |
| 10 min and longer | 18,890 | 7.31 % | 8.27 % | 81 % | 2.4 % |
| of them, 90 days or more since the last | 2,814 | 9.0 % | 10.4 % | 78 % | 1.9 % |
| of them, after an easy month | 5,170 | 8.0 % | 9.0 % | 79 % | 2.4 % |
| of them, after a very easy month | 1,396 | 9.0 % | 10.0 % | 75 % | 2.4 % |

- The gain at 10 min and longer: 0.96 points (95 % 0.86 to 1.05, bootstrap over riders). Nearer than the effort before
  in 53 %: the gain is in the large misses.
- An easy month: the best 20 min of 28 days under 90 % of the half year's; a very easy one, under 80 %.
- **What each part is worth** (half A, 19,633 efforts of 10 min and longer; the rule 7.20 %, the effort before 8.38):
  without the average 7.46, without training 7.45, training that may only raise the level 7.46, reading 5.1 % high after
  an easy month against 2.6. At 20 min (4,024; the rule 6.82 %): 7.07, 7.05 and 6.81. An effort below the curve counted
  in full: 7.21, and 7.09 at 20 min.
- **The best of the last month at a short duration** (half A): when it stood 25 to 35 % under the estimate, the next
  all-out effort there came in 7 to 9 % under it. Moving the estimate 0.3 of the way (0.2 and 0.4 are as good) took the
  miss from 10.7 to 10.0 % at 1 min, 10.6 to 9.8 at 2, 8.0 to 7.3 at 3 and 7.4 to 7.0 at 5; on half B, with the rule as
  it was, from 10.5 to 9.9 at 1 min and 7.7 to 7.2 at 5. Age alone did not show: a rider's own height over the usual
  shape at 1 and 5 min held up to 16 months.
- **Riding time as a training response** (10 min and longer): 10 % more of it (42-day average) than at the last effort
  went with 0.5 % more power than that effort. Added to the curve, which already reads the month's best, it took the
  miss from 7.23 to 7.21 % on half A and 7.33 to 7.30 on half B: better where riding had fallen over a fifth (8.8 to
  8.3), worse where it had risen (8.3 to 8.4). Boosted trees trained on half A, given everything the curve reads and
  more, missed 6.76 % on half B without riding time and 6.72 with it: there is about half a point left in the data, and
  not in riding time.
- **Earlier forms of the rule** (half A; an hour's or a test's five-minute warm-up was filed differently, so the numbers
  do not compare with those above): other weights for the three parts at 20 min 5.86 to 6.27 against 5.92 % for equal
  ones; a look-back for training of 28 to 120 days 5.98 to 6.12; every ride over the curve a floor 7.09 against 6.85 for
  only an all-out or hard one. After an effort over 12 % below the curve, the next within 42 days found it 5 to 6 % high.
- **Running** (20-min pace, an earlier form of the rule, half B): 6.07 against 6.31 %, a gain of 0.32 points (95 % -0.23
  to 0.87): not shown to help.
- **Shape**, power over 20-min power, the median rider. Inferred efforts within 60 days: 10 min 1.03, 5 min 1.13, 3 min
  1.21, 1 min 1.46, 30 min 0.93, 60 min 0.88. A season's bests: 10 min 1.06, 5 min 1.18, 3 min 1.27, 2 min 1.38, 1 min
  1.70, 30 s 2.21, 15 s 2.77, 5 s 3.36, 60 min 0.87 (few ride an hour all out).
- **Between riders** the spread of that shape (log) per square root of log duration: about 0.05 for the inferred efforts
  of 1 to 60 min, about 0.10 for a season's bests under 10 min.

## Limits
Efforts are inferred, so some are not maximal and a true one can be missed. A noisy result counts in full against the
effort before and by a third against an average of three, so part of the gain is noise averaged away. Meters are
uncalibrated and unnamed; indoor and outdoor rides are mixed. Users of an analysis program, not a sample of cyclists.
Half B is held out by rider, not a fresh data set: earlier forms of the rule were scored on it. Which efforts are
scored, and at which duration, is decided by the rule itself.

## Used by
E-S284, E-S285
