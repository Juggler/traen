# GoldenCheetah OpenData: other cyclists' best efforts per ride

- **Citation:** GoldenCheetah, the OpenData project. https://huggingface.co/datasets/GoldenCheetah/opendata-test
  (revision 351f8bcb, 2026-11-26).
- **Type:** public data set (CC0), analysed by traen; not a published study
- **Population:** 6,515 anonymous users of GoldenCheetah, 2.6 million activities; no level, sex or age read. 1.3 million
  rides with power between 2006 and 2020 were used
- **Access:** open (CC0); **File:** none
- **Read:** 2026-12-23, by the build (D309), the per-activity best powers and heart rates

## How it was read
- **An all-out effort is inferred**, since nobody labelled one: the ride's best 20 min with heart rate above 88 % of the
  rider's top, evenly paced (best 10 min under 1.05 and best 5 min under 1.12 of it), and the best 30 min under 0.92 of
  it, so the rider stopped there. Other durations alike.
- **Forward in time only:** each effort is predicted from the days before it; the first 90 days, and an effort within
  5 days of the last, are not scored. Two efforts more than about 40 % apart are taken as an error in the data.
- Riders with two or more such efforts were split at random, half A and half B. Weights were compared on A; the numbers
  below are B's.

## Key findings (half B: 3,466 efforts of 20 min, 768 riders)
- **Mean miss 5.85 %, the latest effort's 6.67 %.** Over the bootstrap of riders the gain was 0.83 points (95 % 0.65 to
  1.00; run before the last rule, the floor, which moved nothing measurable). After 90 days or more without an effort:
  6.94 against 8.32 % (n = 1,187).
- It is not nearer more often: 49 % of the efforts. The gain is in the large misses.
- 82.6 % of the results fell in the 80 % range (79.9 % after 90 days or more); mean half width 9.9 %.
- After an easy month (best 20 min under 90 % of the half year's best): 6.80 against 7.36 %, reading 1.8 % low; under
  80 %: 7.91 against 8.23 %.
- On A (3,705 efforts): equal parts 5.92 %; one part halved or doubled 5.86 to 6.27; without the average 6.40, without
  training 6.42; a look-back of 28 to 120 days for training 5.98 to 6.12 (before a low effort counted half).
- Half the latest effort and half the best 20 min of 28 days times the rider's margin: 6.32 against 6.65 % (7,006
  efforts, 1,485 riders), but no better than the latest effort after an easy month, where it reads 2.6 % low.
- **Running** (20-min pace, the same rule): 6.07 against 6.31 %, a gain of 0.32 points (95 % -0.23 to 0.87): not shown
  to help.
- **Shape**, power over 20-min power, the median rider. Inferred efforts within 60 days: 10 min 1.03, 5 min 1.13, 3 min
  1.21, 1 min 1.46, 30 min 0.93, 60 min 0.88. A season's bests: 10 min 1.06, 5 min 1.18, 3 min 1.27, 2 min 1.38, 1 min
  1.70, 30 s 2.21, 15 s 2.77, 5 s 3.36, 60 min 0.87 (few ride an hour all out).
- **Between riders** the spread of that shape (log) is about 0.05 per square root of log duration for the inferred
  efforts of 1 to 60 min, about 0.10 for a season's bests under 10 min.

## Limits
Efforts are inferred, so some are not maximal and a true one can be missed: a miss here is part prediction, part label,
and the latest effort carries the same error. Meters are uncalibrated and unnamed; indoor and outdoor rides are mixed.
Users of an analysis program, not a sample of cyclists. Rider weights and the rule were chosen on this same data set
(half A, and earlier tries on parts of the whole), so half B is held out by rider, not a fresh data set.

## Used by
E-S284, E-S285
