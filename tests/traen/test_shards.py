"""The CI shards split the suite's files into a partition: every file in one shard, none twice."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.traen import shards

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("count", [1, 2, 4, 7])
def test_every_file_lands_in_exactly_one_shard(count):
    files = [f"tests/traen/test_{i}.py" for i in range(40)]
    weights = {file: float(i % 9) for i, file in enumerate(files[:30])}  # ten unweighed files
    split = shards.assign(files, weights, count)
    assert len(split) == count
    assert sorted(file for shard in split for file in shard) == sorted(files)


def test_the_heaviest_files_spread_out_and_the_shards_finish_close():
    weights = {"a.py": 100.0, "b.py": 90.0, "c.py": 10.0, "d.py": 10.0, "e.py": 5.0}
    split = shards.assign(list(weights), weights, 2)
    loads = sorted(sum(weights[f] for f in shard) for shard in split)
    assert loads == [105.0, 110.0]


def test_the_split_ignores_the_order_files_were_collected_in():
    files = [f"t{i}.py" for i in range(12)]
    assert shards.assign(files, {}, 3) == shards.assign(list(reversed(files)), {}, 3)


@pytest.mark.parametrize("spec", ["0/4", "5/4", "2", "a/b", ""])
def test_a_malformed_shard_is_refused(spec):
    with pytest.raises(ValueError):
        shards.parse(spec)


def test_the_weights_name_real_test_files():
    """A stale weights file only unbalances the shards, but a file it names should still exist."""
    weights = shards.load_weights()
    assert weights, "tests/traen/shard_weights.json is missing: refresh it (tests/traen/shards.py)"
    gone = [file for file in weights if not (ROOT / file).is_file()]
    assert len(gone) <= len(weights) // 10, f"over a tenth of the weighed files are gone; refresh: {gone[:5]}"


def test_the_shards_collect_the_whole_suite_between_them(tmp_path):
    """Collected as CI does, two shards of one small directory (three files) hold its tests once each."""
    target = "tests/traen/schemas"
    seen: list[str] = []
    for index in (1, 2):
        env = {**os.environ, "TRAEN_TEST_SHARD": f"{index}/2"}
        done = subprocess.run(
            [sys.executable, "-m", "pytest", target, "--collect-only", "-q", "-p", "no:cacheprovider"],
            cwd=ROOT, env=env, capture_output=True, text=True, check=False,
        )
        assert done.returncode in (0, 5), done.stdout[-2000:]
        seen += [line for line in done.stdout.splitlines() if "::" in line]
    done = subprocess.run(
        [sys.executable, "-m", "pytest", target, "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=ROOT, env={k: v for k, v in os.environ.items() if k != "TRAEN_TEST_SHARD"},
        capture_output=True, text=True, check=True,
    )
    whole = [line for line in done.stdout.splitlines() if "::" in line]
    assert sorted(seen) == sorted(whole) and whole
