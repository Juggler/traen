"""The UI review's capture from the synthetic athlete (wiki/ui-ux.md, "Reviewing a screen").

Opt-in, like the gallery: it is evidence for a review, not a gate.

    python -m pytest tests/traen/e2e -m ui_review -q
    UI_REVIEW_SCREENS=today,session-run UI_REVIEW_WALK=1 python -m pytest tests/traen/e2e -m ui_review -q

Into `.ui-review/<label>/` (gitignored; `UI_REVIEW_LABEL` names the run, a UTC timestamp by default),
for each screen in `UI_REVIEW_SCREENS` (all of `SCREENS` by default):

- `<screen>.html`: the screen as `scripts/ui_review/snapshot.js` takes it, at 390 x 844, a fold of
  `OPENED` opened first;
- `<screen>.png` and `<screen>.measure.json`: drawn and measured from that file by
  `scripts/ui_review/render.py`, the path every sketch takes too, so the two compare like for like;
- with `UI_REVIEW_WALK=1`, `walk-<screen>.webm`: every control on the screen tapped in turn, each
  ringed first, the screen opened afresh before each, for a reviewer of interactions. The taps write
  to the test database only.

The athlete is the gallery's on a busy day (`gallery_seed`, `busy_day=True`, with long notes, shoes and
the plan), every value invented, so these files may go to a reviewer of another vendor.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import expect

from scripts.ui_review import render
from tests.traen.e2e import gallery_seed as seed
from tests.traen.e2e.conftest import ROOT, SMOKE_EMAIL

pytestmark = pytest.mark.ui_review

OUT = ROOT / ".ui-review" / (os.environ.get("UI_REVIEW_LABEL") or dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ"))
SNAPSHOT_JS = (ROOT / "scripts" / "ui_review" / "snapshot.js").read_text(encoding="utf-8")
PHONE = {"width": 390, "height": 844}
TIMEOUT = 30_000
#: The screens a review can ask for, by name; `UI_REVIEW_SCREENS` picks some.
SCREENS = {
    "today": "#/today",
    "week": "#/calendar",
    "plan": "#/plan",
    "session-run": f"#/session/{seed.TODAY_RUN}",
    "session-swim": f"#/session/{seed.BUSY_SWIM}",
    "session-ride": f"#/session/{seed.PLANNED_RIDE}",
    "session-strength-done": f"#/session/{seed.BUSY_STRENGTH}",
    "session-strength-log": f"#/session/{seed.BUSY_STRENGTH}",
    "activity-run": f"#/activity/{seed.RUN_KEY}",
    "activities": "#/activities",
    "stats": "#/stats/load.weekly",
    "profile": "#/profile",
}
#: The screens taken with a fold opened: the button's accessible name, tapped once the screen is open.
OPENED = {"session-strength-log": "Exercises"}
#: What the walk taps: every control a person can reach, but not the navigation, which only leaves.
_TAPPABLE = ", ".join(f"main {s}" for s in ("a[href]", "button", "input", "textarea", "select", "[role=button]",
                                             "[role=tab]", "summary"))
_CONTROLS = """(sel) => [...document.querySelectorAll(sel)]
  .filter((el) => { const r = el.getBoundingClientRect(); return r.width > 1 && r.height > 1; }).length"""
_RING = """([sel, i]) => {
  const el = [...document.querySelectorAll(sel)]
    .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1; })[i];
  if (!el) return null;
  el.scrollIntoView({block: 'center'});
  el.style.setProperty('outline', '3px solid #F24E0D', 'important');
  el.style.setProperty('outline-offset', '2px', 'important');
  el.setAttribute('data-walk', String(i));
  return (el.innerText || el.getAttribute('aria-label') || el.tagName).trim().slice(0, 40);
}"""
#: At most this many taps a screen, so a long list does not make an hour of video.
WALK_LIMIT = 30


def _chosen() -> dict[str, str]:
    names = [n.strip() for n in os.environ.get("UI_REVIEW_SCREENS", "").split(",") if n.strip()]
    unknown = [n for n in names if n not in SCREENS]
    assert not unknown, f"no such screen {unknown}; the screens are {sorted(SCREENS)}"
    return {n: SCREENS[n] for n in names} if names else dict(SCREENS)


def _open(page, base: str, route: str) -> None:
    page.goto("about:blank")
    page.goto(f"{base}/{route}")
    try:
        page.wait_for_load_state("networkidle", timeout=15_000)
    except Exception:  # noqa: BLE001 - a poll that never goes quiet still gets its picture
        pass
    page.wait_for_timeout(600)


def _walk(chromium, base: str, name: str, route: str) -> Path:
    """Record every control of the screen tapped in turn; returns the video."""
    videos = OUT / "video-tmp"
    context = chromium.new_context(viewport=PHONE, record_video_dir=str(videos), record_video_size=PHONE,
                                   has_touch=True, is_mobile=True, service_workers="block")
    page = context.new_page()
    page.goto(f"{base}/auth/callback")
    expect(page).to_have_url(re.compile(r"/(#.*)?$"), timeout=TIMEOUT)
    _open(page, base, route)
    count = min(page.evaluate(_CONTROLS, _TAPPABLE), WALK_LIMIT)
    for i in range(count):
        if i:
            _open(page, base, route)
        if page.evaluate(_RING, [_TAPPABLE, i]) is None:
            continue
        page.wait_for_timeout(700)
        try:
            page.locator(f"[data-walk='{i}']").click(timeout=3_000)
        except Exception:  # noqa: BLE001 - a control that cannot be tapped is a finding the video shows
            pass
        page.wait_for_timeout(1_400)
    video = page.video
    context.close()
    target = OUT / f"walk-{name}.webm"
    shutil.move(video.path(), target)
    shutil.rmtree(videos, ignore_errors=True)
    return target


def test_ui_review_capture(chromium, dashboard_url):
    seed.seed_gallery_athlete(SMOKE_EMAIL, busy_day=True, long_text=True, shoes=True, plan_items=True)
    OUT.mkdir(parents=True, exist_ok=True)
    screens = _chosen()
    context = chromium.new_context(viewport=PHONE, has_touch=True, is_mobile=True, reduced_motion="reduce",
                                   service_workers="block")
    try:
        page = context.new_page()
        page.goto(f"{dashboard_url}/auth/callback")
        expect(page).to_have_url(re.compile(r"/(#.*)?$"), timeout=TIMEOUT)
        files = []
        for name, route in screens.items():
            _open(page, dashboard_url, route)
            if name in OPENED:
                page.get_by_role("button", name=OPENED[name]).click()
                page.wait_for_timeout(400)
            path = OUT / f"{name}.html"
            path.write_text(page.evaluate(SNAPSHOT_JS), encoding="utf-8")
            files.append(path)
    finally:
        context.close()
    for png in render.shoot(files, browser=chromium):
        assert png.stat().st_size > 10_000, f"{png.name} drew nothing"
    if os.environ.get("UI_REVIEW_WALK"):
        for name, route in screens.items():
            _walk(chromium, dashboard_url, name, route)
    print(f"\nui review capture: {OUT}")
