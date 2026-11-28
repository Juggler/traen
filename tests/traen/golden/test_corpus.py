"""Golden-master corpus — the regression baseline for the step-1 core extraction.

Each entry invokes a command in-process (CliRunner) against a deterministic fixture
under a frozen clock, and asserts the output is **byte-identical** to a committed
snapshot. This is the tripwire that proves the agent-facing output does not drift as
the core under it is refactored. The athlete reads run as the tools the athlete's Claude
calls, through ``traen tool`` (WP29 re-recorded them from the CLI reads it removed, and
removed the ``traen plan`` cases with the group).

Regenerate snapshots (only when an output change is intended and reviewed):

    GOLDEN_UPDATE=1 uv run python -m pytest tests/traen/golden -q
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import time_machine
from typer.testing import CliRunner

from tests.traen.golden.fixture import FROZEN_INSTANT, seed_corpus
from traen.cli import app
from traen.db.context import DEFAULT_ATHLETE_ID
from traen.db.tenancy import provision_user
from traen.timezone import use_athlete_zone

runner = CliRunner()
SNAPSHOTS = Path(__file__).parent / "snapshots"

#: The subject the tool reads run as, mapped onto the fixture's athlete (the default one).
SUBJECT = "test|golden-corpus"

# (snapshot-name, argv). Every read tool that is deterministic from the fixture, as
# `traen tool` prints it.
ATHLETE_CASES: list[tuple[str, list[str]]] = [
    ("week_review_w27.json", ["tool", "week_review", "iso_week=2026-W27"]),
    ("week_review_last.json", ["tool", "week_review", "iso_week=last"]),
    ("training_load.json", ["tool", "training_load"]),
    ("training_load_month.json", ["tool", "training_load", "days=180", "granularity=month"]),
    ("training_load_sports.json", ["tool", "training_load", 'sports:=["run", "bike"]']),
    ("zone_distribution.json", ["tool", "zone_distribution"]),
    ("wellness_detail.json", ["tool", "wellness", "detail:=true"]),
    ("recent_activities.json", ["tool", "recent_activities"]),
    # g00000063 is the most-recent (Sun long run) fixture activity.
    ("activity_detail.json", ["tool", "activity_detail", "activity_key=g00000063"]),
    # benchmarks/thresholds: the fixture has no classified sessions or threshold
    # anchors, so these deterministically exercise the empty/default branches.
    ("benchmarks_run.json", ["tool", "benchmarks", "sport=run"]),
    ("benchmarks_bike.json", ["tool", "benchmarks", "sport=bike"]),
    ("thresholds.json", ["tool", "thresholds"]),
    ("thresholds_bike.json", ["tool", "thresholds", "sport=bike"]),
]

UPDATE = os.environ.get("GOLDEN_UPDATE") == "1"


# Function-scoped and depending on _pg_clean so the seed lands AFTER the per-test
# reset (the corpus reads are read-only, so a rebuild per test is correct if
# a touch slower). Build under the frozen clock so import-time timestamps pin.
@pytest.fixture
def corpus(_pg_clean) -> None:
    with time_machine.travel(FROZEN_INSTANT, tick=False):
        seed_corpus()
        provision_user(SUBJECT, athlete_id=DEFAULT_ATHLETE_ID)



#: The calendar the corpus is frozen ON. A frozen INSTANT is only half of a
#: deterministic day: since #206/#282 every day key in the core resolves through
#: `traen.timezone`, which reads the athlete's stored zone and falls through to
#: the PROCESS zone — and this fixture's athlete stores none, so the corpus was
#: reading the host's `TZ`. That is +02:00 on a developer box and UTC on CI, and
#: under a far-offset zone the snapshots move. Pinning it here makes them a
#: property of the fixture rather than of whoever ran pytest. UTC is the pin
#: because `FROZEN_INSTANT` is midday, where UTC and the CI runner already agree,
#: so every committed snapshot stays byte-identical.
#:
#: Measured both ways, because a pin nobody tested is a comment: with this pin
#: removed and `TZ=Pacific/Auckland`, FOUR of the cases fail — `training_load.json`,
#: `training_load_month.json`, `training_load_sports.json` and `wellness_detail.json`
#: (measured at WP29, when the reads moved to `traen tool`; the fifth was the
#: `traen plan audit` case, which went with the group).
#: With it, all pass under that zone and under the host's.
CORPUS_ZONE = "UTC"


def _invoke(argv: list[str]) -> str:
    with time_machine.travel(FROZEN_INSTANT, tick=False), use_athlete_zone(CORPUS_ZONE):
        result = runner.invoke(app, argv, env={"TRAEN_SUBJECT": SUBJECT})
    assert result.exit_code == 0, f"{argv} exited {result.exit_code}:\n{result.output}"
    return result.output


def _check(name: str, argv: list[str], output: str) -> None:
    snap = SNAPSHOTS / name
    if UPDATE:
        snap.parent.mkdir(parents=True, exist_ok=True)
        snap.write_text(output, encoding="utf-8")
        pytest.skip(f"updated snapshot {name}")
    assert snap.exists(), f"missing snapshot {name} — run GOLDEN_UPDATE=1 to create it"
    assert output == snap.read_text(encoding="utf-8"), (
        f"output drift for `traen {' '.join(argv)}` vs {name}"
    )


@pytest.mark.parametrize("name,argv", ATHLETE_CASES, ids=[c[0] for c in ATHLETE_CASES])
def test_corpus_athlete(name: str, argv: list[str], corpus):
    _check(name, argv, _invoke(argv))
