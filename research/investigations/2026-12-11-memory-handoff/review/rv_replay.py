"""The reviewer's perturbation of the researcher's replay (2026-12-11-memory-handoff), synthetic data only.

Runs as a pytest module in a detached worktree of traen, beside a copy of the researcher's ``replay.py``
(``tests/traen/lab_rv/mh_replay.py``), whose generator it reuses unchanged: only what is measured on each
sampled Wednesday changes (``mh_replay.ARMS`` and ``mh_replay.measure`` are monkeypatched).

What it asks, on fresh seeds (301-308) and a three-year horizon (156 weeks):

1. **The stub sizes.** The replay passes a dose stub of 3,900 or 6,500 characters and, beside it, a block stub
   of 1,300; but 3,900 and 6,500 are the sizes ``DOSE_MARK_CHARS``'s comment gives for the dose part and the
   weeks back and ahead *together* (parts 2 and 3). So the frozen configurations carried about 1,300 characters
   more than they are labelled with. Here the dose stub sweeps 2,600, 3,900, 5,200, 6,500 and 9,000 with the
   block stub at 1,300: 2,600 and 5,200 give parts 2 and 3 at the comment's moderate and peak sizes; 3,900 and
   6,500 repeat the frozen configurations; 9,000 stands for a store whose never-cut part is larger (more rules
   in force, check-ins).
2. **The horizon.** The frozen design averaged weeks 8 to 103. Year three (weeks 104 to 155) shows whether the
   rule removes the cliff or only delays it.
3. **What drives it.** ``ips_weeks`` takes only past week items and ended phases out of the index (the rule as
   first stated in the log), not ended fact windows.
4. **The unused budget.** One uncut build per arm (``MAX_CHARS`` lifted, dose stub 0) gives the index's own size
   and the brief's length before any cut, so the cut for any stub size can be read off.

Output: one JSON line per sampled Wednesday to ``$RV_OUT`` (keep it in the private folder; never in git).
"""

from __future__ import annotations

import datetime as dt
import json
import os

import pytest
import time_machine

from tests.traen.lab_rv import mh_replay as R
from traen.analytics import plan_measures as pm
from traen.coach.items import brief as B
from traen.db.session import session_scope
from traen.plan.dates import monday_of

STUBS = (2_600, 3_900, 5_200, 6_500, 9_000)
PLAN = [("traen", s) for s in STUBS] + [("ips", s) for s in STUBS] + [("ips_weeks", 2_600), ("ips_weeks", 5_200)]
KEPT = ("durable_fact", "week_past", "phase_ended", "window_fact_ended", "note", "window_fact_now")


def _expired_weeks_and_phases(ctx, entry) -> bool:
    if entry.kind == "week":
        return R._week_monday(entry.item.week) < monday_of(ctx.today)
    if entry.kind == "phase":
        return entry.item.ends_on < ctx.today
    return False


def _arm(mp, arm: str) -> None:
    if arm == "ips":
        R._arm(mp, "ips")
    elif arm == "ips_weeks":
        mp.setattr(R, "_expired", _expired_weeks_and_phases)  # R's closures read ``_expired`` at call time
        R._arm(mp, "ips")


def _shown(store, day, text: str) -> dict:
    shown = {c: [0, 0] for c in KEPT}
    for item_id, content in store.items.items():
        kind, status = content["kind"], content["status"]
        wanted = R.OPEN.get(kind)
        open_ = status in wanted if isinstance(wanted, tuple) else status == wanted
        if not open_:
            continue
        cat = R.category(day, kind, content)
        if cat in shown:
            shown[cat][0] += 1
            shown[cat][1] += item_id in text
    return shown


def _build(engine, day, arm, dose, *, uncut=False):
    with pytest.MonkeyPatch.context() as mp:
        _arm(mp, arm)
        if uncut:
            mp.setattr(B, "MAX_CHARS", 10_000_000)
        with time_machine.travel(R.clock(day), tick=False), session_scope(engine) as s:
            return B.build_brief(s, today=day, max_chars=10_000_000 if uncut else B.DEFAULT_CHARS,
                                 measure_reader=pm.print_measure, dose_reader=R.stub(dose),
                                 block_reader=R.stub(1_300))


def measure(engine, store, day: dt.date, cfg: dict, arm_unused: str) -> dict:
    out: dict[str, dict] = {}
    for arm in ("traen", "ips"):
        brief = _build(engine, day, arm, 0, uncut=True)
        index_chars = len(brief.text.split("== index ==\n", 1)[1]) if "== index ==\n" in brief.text else 0
        out[f"{arm}@uncut"] = {"chars": brief.chars, "cuts": brief.cut, "index_chars": index_chars,
                               "shown": _shown(store, day, brief.text)}
    for arm, dose in PLAN:
        brief = _build(engine, day, arm, dose)
        out[f"{arm}@{dose}"] = {"chars": brief.chars, "cuts": brief.cut, "over": brief.over_budget,
                                "shown": _shown(store, day, brief.text)}
    return {"arm": "rv", "day_index": (day - R.START).days, "m": out}


def _plan():
    configs = os.environ.get("RV_CONFIGS", "d3900_f0.5").split(",")
    seeds = [int(s) for s in os.environ.get("RV_SEEDS", "301").split(",")]
    return [(c, s) for c in configs for s in seeds]


@pytest.mark.parametrize(("config_name", "seed"), _plan())
def test_rv(engine, monkeypatch, config_name, seed):
    monkeypatch.setattr(R, "ARMS", ("rv",))
    monkeypatch.setattr(R, "measure", measure)
    monkeypatch.setenv("MH_OUT", os.environ["RV_OUT"])
    monkeypatch.setenv("MH_EVERY", os.environ.get("RV_EVERY", "2"))
    R._run(engine, [config_name], [seed], int(os.environ.get("RV_WEEKS", "156")), int(os.environ.get("RV_FIRST", "8")))
