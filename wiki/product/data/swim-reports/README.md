---
summary: Turns a swim described in words into a set table.
intent: active
built: done
---

# Swim reports

In a pool the watch is least to be trusted: it can miss a length, times the laps beside a rest loosely,
and reads heart rate through water (E-S38). The athlete, though, reads the numbers that matter off the pace clock. So they can write a planned
swim's sets as they would on a whiteboard, and traen turns them into a set table, recorded as that
session's completion. Its load is the flat swim rate on its time.

This is one of traen's two model calls, and the model only transcribes. Its readings are voted on,
filled by fixed rules and checked without a model before anything is kept. Each set says which numbers
the athlete stated, and only a stated work pace may ever anchor a threshold. A closed tab loses nothing,
and a failed parse gives the words back. The rules are in
[swim reports](../../../data-pipeline.md#swim-reports-a-model-call).
