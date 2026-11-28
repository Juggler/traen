"""Which test files one CI shard runs: `TRAEN_TEST_SHARD=I/N` (1-based) runs the I-th of N.

CI runs the suite as N jobs side by side (`checks.yml`, the `pytest` matrix). A shard is a set of
files, never part of one, so a module's fixtures (the browser smoke's app server and chromium) are
built once. Each file weighs its seconds in `shard_weights.json` beside this module, and the files
go, heaviest first, to the shard with the least so far, so the shards finish close together. A file
missing there (a new one) weighs the median. The weights only balance the shards: every collected
file lands in exactly one shard whatever they say, so stale weights cost minutes, never a test.

Refresh the weights after the suite's shape changes (from a run's JUnit report):

    python -m pytest tests/traen -n auto --junitxml=report.xml
    python -m tests.traen.shards report.xml > tests/traen/shard_weights.json
"""

from __future__ import annotations

import json
import re
import statistics
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

WEIGHTS = Path(__file__).with_name("shard_weights.json")


def parse(spec: str) -> tuple[int, int]:
    """`"2/4"` -> `(2, 4)`; anything else is an error, never a silent full run."""
    match = re.fullmatch(r"\s*(\d+)\s*/\s*(\d+)\s*", spec)
    if not match or not 1 <= int(match[1]) <= int(match[2]):
        raise ValueError(f"TRAEN_TEST_SHARD={spec!r}: expected I/N with 1 <= I <= N")
    return int(match[1]), int(match[2])


def load_weights(path: Path = WEIGHTS) -> dict[str, float]:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def assign(files: list[str], weights: dict[str, float], count: int) -> list[list[str]]:
    """The files split into `count` shards, each file in exactly one, heaviest placed first."""
    default = statistics.median(weights.values()) if weights else 1.0
    shards: list[list[str]] = [[] for _ in range(count)]
    loads = [0.0] * count
    # Ties break by name, so every xdist worker of a shard computes the same split.
    for file in sorted(set(files), key=lambda f: (-weights.get(f, default), f)):
        lightest = min(range(count), key=lambda i: (loads[i], i))
        shards[lightest].append(file)
        loads[lightest] += weights.get(file, default)
    return shards


def weights_from_junit(report: Path) -> dict[str, float]:
    """Seconds per test file from a pytest JUnit report (setup, call and teardown)."""
    totals: dict[str, float] = {}
    for case in ET.parse(report).iter("testcase"):
        module = case.get("classname", "")
        # `tests.traen.x.test_y` or `tests.traen.x.test_y.TestClass`: the file is the `test_*` module.
        parts = module.split(".")
        while parts and not parts[-1].startswith("test_"):
            parts.pop()
        if parts:
            file = "/".join(parts) + ".py"
            totals[file] = totals.get(file, 0.0) + float(case.get("time") or 0)
    return {file: round(seconds, 1) for file, seconds in sorted(totals.items())}


if __name__ == "__main__":
    print(json.dumps(weights_from_junit(Path(sys.argv[1])), indent=0, sort_keys=True))
