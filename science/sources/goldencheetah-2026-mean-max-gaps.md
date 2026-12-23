# GoldenCheetah: gaps in the mean-maximal computation

- **Citation:** GoldenCheetah (M. Liversedge and contributors), read 2026. `src/FileIO/RideFileCache.cpp`,
  `MeanMaxComputer::run`, branch master.
  [github.com](https://github.com/GoldenCheetah/GoldenCheetah/blob/master/src/FileIO/RideFileCache.cpp)
- **Type:** method definition (an analysis tool's source)
- **Population:** n/a
- **Access:** open (GPL); **File:** none
- **Read:** 2026-12-23, by the build (D308), the function (through a summariser)

## Key findings
- Missing samples between two records are appended as zeros before the best mean per duration is searched. More than
  3,600 missing samples (an hour at 1 Hz) are read as a broken file and get one zero.

## Limits
A tool's convention, not a study; it fills any gap, not only a pause.

## Used by
E-S281
