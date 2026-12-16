"""Draw, measure and compare screens for the UI review (DESIGN.md, "Reviewing a screen").

A screen enters as a standalone HTML file: a snapshot `snapshot.js` took of the real app (the
synthetic athlete's, from the gallery, `tests/traen/e2e/test_gallery.py`, or production's, through a
browser tool), or a sketch an agent edited from one. Every picture is drawn here by the same path, so the
current screen and each sketch are compared like for like:

    python scripts/ui_review/render.py shoot DIR/today.html DIR/today-b.html [--width 390] [--scale 2]
        DIR/<name>.png, the whole screen at that width with the navigation at its foot, and
        DIR/<name>.measure.json, `measure.js` run on it
    python scripts/ui_review/render.py sketch SNAPSHOT.html PATCH.html OUT.html
        a sketch: the snapshot with a patch (a `<style>` block, and a `<script>` for what CSS
        cannot move) put in before `</body>`; a patch is small, and one patch applies to the
        synthetic and the production snapshot of a screen alike
    python scripts/ui_review/render.py sheet OUT.png A.png B.png ... [--labels Now,A,B]
        the pictures side by side under their labels, for a person to compare
    python scripts/ui_review/render.py decode RESULT OUT.html
        a snapshot a browser tool saved to a file (`snapshot.js` with `{pad: 60000}`), written out
        as HTML

The files' stylesheets, fonts and photos are the built `web/dist` (run `npm --prefix web run build`
first), served beside the files from a temporary folder of links; nothing is written into the
repository. A production snapshot holds the athlete's text: keep it, and its pictures, outside the
repository.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import functools
import html
import json
import re
import tempfile
import threading
from collections.abc import Iterator
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
DIST = ROOT / "web" / "dist"
MEASURE_JS = (HERE / "measure.js").read_text(encoding="utf-8")
#: An absolute URL of the app's own assets or fonts, as a lazily loaded stylesheet is linked.
ASSET_URL = re.compile(r"https?://[^/\"'\s]+/(assets|fonts)/")
#: Phone height the page is opened at before it is grown to its whole length.
PHONE_HEIGHT = 844

#: Lets every scrolling box grow to its content, so one picture holds the whole screen (the shell is
#: one viewport tall and its content scrolls inside it). The gallery's own copy is `_EXPAND` in
#: tests/traen/e2e/test_gallery.py.
EXPAND = """() => {
  const boxes = [...document.querySelectorAll('*')].filter((el) => {
    const s = getComputedStyle(el);
    return (s.overflowY === 'auto' || s.overflowY === 'scroll') && el.scrollHeight > el.clientHeight + 1;
  });
  const clips = new Set();
  for (const box of boxes) {
    for (let el = box.parentElement; el && el !== document.body; el = el.parentElement) {
      if (getComputedStyle(el).overflowY !== 'visible') clips.add(el);
    }
  }
  for (const el of [document.documentElement, document.body, ...clips, ...boxes]) {
    el.style.setProperty('height', 'auto', 'important');
    el.style.setProperty('max-height', 'none', 'important');
    el.style.setProperty('overflow', 'visible', 'important');
  }
}"""

#: Waits for the fonts and every image, so a picture never catches a fallback face or a blank photo.
SETTLED = """async () => {
  await document.fonts.ready;
  await Promise.all([...document.images].map((img) => img.complete ? null
    : new Promise((done) => { img.onload = done; img.onerror = done; })));
}"""


@contextlib.contextmanager
def _served(files: list[Path]) -> Iterator[str]:
    """Serve `files` beside the build's assets and fonts; yields the base URL."""
    if not (DIST / "index.html").is_file():
        raise SystemExit(f"no build at {DIST}: run `npm --prefix web run build` first")
    with tempfile.TemporaryDirectory(prefix="ui-review-") as tmp:
        folder = Path(tmp)
        for part in ("assets", "fonts"):
            (folder / part).symlink_to(DIST / part, target_is_directory=True)
        for f in files:
            # A lazily loaded stylesheet or photo is linked by its absolute URL: point it at the build.
            text = ASSET_URL.sub(r"/\1/", f.read_text(encoding="utf-8"))
            (folder / f.name).write_text(text, encoding="utf-8")
        handler = functools.partial(_Quiet, directory=str(folder))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:  # noqa: ARG002 - the server's request log is noise here
        return


def shoot(files: list[Path], *, width: int = 390, scale: float = 1.0, browser=None) -> list[Path]:
    """Draw each file at `width` CSS px as one picture of the whole screen, and measure it; returns the
    pictures, each written beside its file (`<name>.png`, `<name>.measure.json`). A caller that already
    holds a Playwright browser passes it, as a second sync Playwright cannot start in its thread."""
    names = [f.name for f in files]
    if len(set(names)) != len(names):
        raise SystemExit("two files share a name; give each sketch its own")
    if browser is None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            launched = pw.chromium.launch()
            try:
                return shoot(files, width=width, scale=scale, browser=launched)
            finally:
                launched.close()
    out: list[Path] = []
    with _served(files) as base:
        for f in files:
            context = browser.new_context(viewport={"width": width, "height": PHONE_HEIGHT},
                                          device_scale_factor=scale, reduced_motion="reduce",
                                          has_touch=width < 720, is_mobile=width < 720)
            try:
                page = context.new_page()
                page.goto(f"{base}/{f.name}", wait_until="load")
                page.evaluate(SETTLED)
                page.evaluate(EXPAND)
                height = page.evaluate("() => document.documentElement.scrollHeight")
                page.set_viewport_size({"width": width, "height": max(PHONE_HEIGHT, height)})
                page.wait_for_timeout(150)
                png = f.with_suffix(".png")
                page.screenshot(path=str(png))
                measures = page.evaluate(MEASURE_JS)
                f.with_suffix(".measure.json").write_text(json.dumps(measures, indent=1, ensure_ascii=False),
                                                         encoding="utf-8")
                out.append(png)
            finally:
                context.close()
    return out


def sheet(out: Path, pictures: list[Path], labels: list[str] | None = None, *, column: int = 390) -> Path:
    """Lay `pictures` side by side, each `column` px wide under its label, as one picture at twice the
    pixels (for a person's eyes)."""
    from playwright.sync_api import sync_playwright

    labels = labels or [p.stem for p in pictures]
    if len(labels) != len(pictures):
        raise SystemExit("give one label per picture")
    cells = "".join(
        f'<figure><figcaption>{html.escape(label)}</figcaption>'
        f'<img src="data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}"></figure>'
        for p, label in zip(pictures, labels, strict=True)
    )
    page_html = (
        "<!doctype html><meta charset=utf-8><style>"
        "body{margin:0;padding:24px;background:#DDE1E6;font:600 22px/1.2 system-ui,sans-serif;color:#131518}"
        ".row{display:flex;gap:28px;align-items:flex-start}"
        f"figure{{margin:0;width:{column}px}}figcaption{{margin:0 0 12px 4px}}"
        "img{width:100%;display:block;border-radius:18px;box-shadow:0 2px 14px #0002}"
        f"</style><div class=row>{cells}</div>"
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": len(pictures) * (column + 28) + 20, "height": 600},
                                    device_scale_factor=2)
            page.set_content(page_html, wait_until="load")
            page.screenshot(path=str(out), full_page=True)
        finally:
            browser.close()
    return out


def sketch(snapshot: Path, patch: Path, out: Path) -> Path:
    """Write the snapshot with the patch put in before `</body>`."""
    page = snapshot.read_text(encoding="utf-8")
    if "</body>" not in page:
        raise SystemExit(f"{snapshot} has no </body>")
    head, tail = page.rsplit("</body>", 1)
    insert = patch.read_text(encoding="utf-8")
    out.write_text(f"{head}\n<!-- ui-review patch: {patch.name} -->\n{insert}\n</body>{tail}", encoding="utf-8")
    return out


def decode(source: Path, out: Path) -> Path:
    """Write out the HTML of a snapshot a browser tool saved: its result file is a JSON list of text parts,
    the first the script's value as a JSON string (or the bare HTML itself); the pad comment is dropped."""
    text = source.read_text(encoding="utf-8")
    with contextlib.suppress(ValueError):
        parts = json.loads(text)
        text = parts[0]["text"] if isinstance(parts, list) else parts
    with contextlib.suppress(ValueError):
        # The value as JSON, which a tool may follow with a note of its own.
        text = json.JSONDecoder().raw_decode(text.lstrip())[0]
    if not isinstance(text, str) or "<html" not in text:
        raise SystemExit(f"{source} holds no snapshot")
    out.write_text(re.split(r"\n<!-- (?:ui-review )?pad ", text)[0], encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p_shoot = sub.add_parser("shoot", help="draw and measure each HTML file")
    p_shoot.add_argument("files", nargs="+", type=Path)
    p_shoot.add_argument("--width", type=int, default=390)
    p_shoot.add_argument("--scale", type=float, default=1.0, help="device pixels per CSS px (2 for a person)")
    p_sheet = sub.add_parser("sheet", help="lay pictures side by side")
    p_sheet.add_argument("out", type=Path)
    p_sheet.add_argument("pictures", nargs="+", type=Path)
    p_sheet.add_argument("--labels", help="comma-separated, one per picture")
    p_sketch = sub.add_parser("sketch", help="put a patch into a snapshot")
    p_sketch.add_argument("snapshot", type=Path)
    p_sketch.add_argument("patch", type=Path)
    p_sketch.add_argument("out", type=Path)
    p_decode = sub.add_parser("decode", help="write out a snapshot a browser tool saved to a file")
    p_decode.add_argument("source", type=Path)
    p_decode.add_argument("out", type=Path)
    args = parser.parse_args(argv)
    if args.command == "shoot":
        for png in shoot(args.files, width=args.width, scale=args.scale):
            print(png)
    elif args.command == "sketch":
        print(sketch(args.snapshot, args.patch, args.out))
    elif args.command == "sheet":
        print(sheet(args.out, args.pictures, args.labels.split(",") if args.labels else None))
    else:
        print(decode(args.source, args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
