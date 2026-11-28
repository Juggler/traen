"""The swim parse loads no agent code: the structured port stands apart from the agent port.

The swim-report parse is one of the app's two model calls (the shoe pick, WP45, rides the same path). Its path runs
``traen.llm.swim_parse`` → ``accounting.tracked_message`` → the structured port
(``traen.llm.drivers``) → a structured driver, and until the cleanup's WP2a it loaded the
whole dormant agent stack the moment it resolved that driver: the port's ``__init__``
imported ``toolspec`` and with it every tool adapter, the agent registry and the routine
runner, and each driver file bound its agent SDK at module level. Importing the two
modules was clean even then — the drivers load lazily — so the probe below also RUNS a
parse, on a scripted client, and resolves the structured driver of every provider (the
escalation model may name another vendor than the first).

A fresh interpreter is the only honest witness: this test process has long since
imported all of it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

#: What the swim parse must never load: the agent SDKs, the dormant agent packages, the
#: tool registry (and the tool-spec layer that imports it), and the agent half of the port.
AGENT_MODULES = (
    "claude_agent_sdk",
    "agents",
    "traen.agents",
    "traen.chat",
    "traen.routine",
    "traen.app.tools",
    "traen.app.mcp.toolspec",
    "traen.llm.drivers.agent",
    "traen.llm.drivers.anthropic_agent",
    "traen.llm.drivers.openai_agent",
)
#: The live ones among them. Each must still exist under this name: a module moved away from it
#: would leave the probe asking about a name nothing can load, and pass vacuously.
LIVE_AGENT_MODULES = ("traen.app.tools", "traen.app.mcp.toolspec")


def _not_importable(names) -> list[str]:
    import importlib.util

    def found(name: str) -> bool:
        try:
            return importlib.util.find_spec(name) is not None
        except ModuleNotFoundError:  # a missing parent package
            return False

    return [name for name in names if not found(name)]


def test_the_live_forbidden_modules_still_exist_under_their_names():
    assert set(LIVE_AGENT_MODULES) <= set(AGENT_MODULES)
    assert _not_importable(LIVE_AGENT_MODULES) == []
    # A planted absence: the name toolspec had before it moved is reported, not passed.
    assert _not_importable(("traen.llm.toolspec",)) == ["traen.llm.toolspec"]

_PROBE = r"""
import asyncio
import json
import sys
from types import SimpleNamespace

FORBIDDEN = json.loads(sys.argv[1])


def loaded():
    return sorted(name for name in FORBIDDEN if name in sys.modules)


import traen.llm.swim_parse
import traen.interactions.swim_jobs

at_import = loaded()

from traen.llm.drivers import get_structured_driver
from traen.llm.models import Provider
from traen.llm.swim_parse import ParsedSwimReport, parse_swim_report

PAYLOAD = {
    "pool_length_m": 25,
    "total_minutes": 20,
    "total_distance_m": 0,
    "breaks": False,
    "sets": [{
        "label": "8x100 st. 2:00", "intent": "work", "rounds": 1, "reps": 8, "count_word": "none",
        "rep_distance_m": 100, "rep_seconds": 95, "rep_seconds_each": [],
        "send_off_seconds": 120, "rest_seconds": -1, "stroke": "free",
        "equipment": [], "intensity": [], "intensity_scope": "none",
        "stated": ["rep_distance_m", "send_off_seconds"],
    }],
    "flags": [],
}


class Responses:
    # A Responses-dialect stand-in: the shipped swim-parse model is a meta: ref.
    async def parse(self, **kwargs):
        return SimpleNamespace(
            output_parsed=ParsedSwimReport.model_validate(PAYLOAD), model=kwargs["model"],
            status="completed", incomplete_details=None, usage=None, output=[],
        )


report = asyncio.run(parse_swim_report(
    "8x100 st. 2:00", subject="probe", client=SimpleNamespace(responses=Responses()),
))
assert [s.reps for s in report.sets] == [8], report

for provider in Provider:
    get_structured_driver(provider)
# What the ledger write imports when it runs (a parse without usage writes no row).
import traen.db.tenancy
import traen.db.context
import traen.db.session

print(json.dumps({"at_import": at_import, "on_call": loaded()}))
"""


def test_the_swim_parse_and_its_jobs_load_no_agent_code():
    env = {
        **os.environ,
        "PYTHONIOENCODING": "utf-8",
        # The shipped pair, pinned so a developer's .env cannot point the probe's
        # Responses-dialect client at another vendor's driver.
        "SWIM_PARSE_MODEL": "meta:muse-spark-1.3-contributor",
        "SWIM_PARSE_ESCALATION_MODEL": "meta:muse-spark-1.3-contributor",
        "SWIM_PARSE_EFFORT": "xhigh",
        "SWIM_PARSE_SAMPLES": "1",
    }
    completed = subprocess.run(
        [sys.executable, "-c", _PROBE, json.dumps(AGENT_MODULES)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    seen = json.loads(completed.stdout.strip().splitlines()[-1])
    assert seen == {"at_import": [], "on_call": []}, seen
