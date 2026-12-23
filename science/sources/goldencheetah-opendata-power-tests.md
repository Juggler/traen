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

## Key findings (half B, 1,679 riders)
| Effort | n | The curve missed by | The effort before by | In the 80 % range |
|---|---|---|---|---|
| 1 min | 4,892 | 10.6 % | 11.2 % | 76 % |
| 3 min | 3,449 | 8.1 % | 8.6 % | 84 % |
| 5 min | 4,171 | 8.0 % | 9.0 % | 82 % |
| 10 min | 6,779 | 7.1 % | 8.1 % | 81 % |
| 20 min | 3,576 | 6.6 % | 8.0 % | 84 % |
| 30 min | 4,561 | 6.7 % | 7.4 % | 82 % |
| 60 min | 2,221 | 7.5 % | 8.3 % | 81 % |
| 10 min and longer | 17,137 | 6.95 % | 7.90 % | 82 % |
| of them, 90 days or more since the last | 2,726 | 8.6 % | 10.1 % | 78 % |
| of them, after an easy month | 4,596 | 7.6 % | 8.5 % | 79 % |

- The gain at 10 min and longer: 0.95 points (95 % 0.85 to 1.04, bootstrap over riders). Nearer than the effort before
  in 52 %: the gain is in the large misses. The curve reads 2.1 % high on average, the effort before 0.3 % low.
- An easy month: the best 20 min of 28 days under 90 % of the half year's.
- **The three parts** (20-min efforts of half A, 3,705): equal parts 5.92 %; one halved or doubled 5.86 to 6.27; without
  the average 6.40, without training 6.42. A look-back of 28 to 120 days for training: 5.98 to 6.12.
- **Choices with little in them** (half A, 10 min and longer): an effort below the curve counted in full 6.87 %, counted
  half 6.85; every ride over the curve a floor 7.09, only an all-out one 6.85.
- **Training that may only raise the level** (20-min efforts of half A, 3,523): 5.99 against 5.81 %, reading 2.8 % high
  after an easy month against 0.1.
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
Half B is held out by rider, not a fresh data set: earlier forms of the rule were scored on parts of it.

## Used by
E-S284, E-S285
