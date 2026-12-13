"""Draw the traen mark and write the app's icons from it (m003, the owner's logo, 2026-10-03).

    python scripts/images/app_icons.py              # write the icons and the favicon
    python scripts/images/app_icons.py --preview D  # also write preview PNGs into directory D

The mark is a T in ink with an accent quarter circle at the crossbar's top-right corner: the
circle cuts a notch into the crossbar, parted from the ink by a hairline, and hangs below it, so
the mark is more than a T. Its geometry is defined here once, on the
owner's drawing's proportions, and drawn two ways: as SVG for the favicon (inline in
`web/index.html`) and as PNG for the home-screen icons (`web/public/icon-192.png`,
`icon-512.png`, `apple-touch-icon.png`). The colours are the default palette's ink, accent and page,
read from `web/src/lib/tokens.css` (D283); the same run writes that page colour as `web/index.html`'s
theme-color and the web manifest's background and theme colours, so the page's own colours follow the
default palette (the `ui-page-colours` check holds them to it).

The PNGs are drawn with Pillow at eight times their size and scaled down, which is how they get
smooth edges; Pillow is the dev extra's (see `renditions.py`).
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "web" / "public"
INDEX = ROOT / "web" / "index.html"
MANIFEST = PUBLIC / "manifest.webmanifest"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))  # the checkout: `scripts` is a package

from scripts.harness.web_ui import UI_TOKENS_FILE, token_palettes  # noqa: E402


def default_colours() -> tuple[str, str, str]:
    """The default palette's ink, accent and page colours (`--ink-0`, `--accent`, `--app-bg`), as written."""
    scopes = token_palettes((ROOT / UI_TOKENS_FILE).read_text(encoding="utf-8"))
    if scopes.problems:
        raise SystemExit(f"{UI_TOKENS_FILE} cannot be read by palette: {scopes.problems[0]}")
    default = scopes.values(next(iter(scopes.palettes)))
    return default["--ink-0"], default["--accent"], default["--app-bg"]


INK, ACCENT, PAGE = default_colours()

#: The mark in its own units, measured from the owner's drawing: the T is 138 wide and 141 tall,
#: its crossbar 31 deep, its stem 33 wide and centred. The accent is a quarter circle centred on
#: the crossbar's top-right corner, larger than the crossbar is deep, parted from the ink by a
#: hairline. It must clear the stem: NOTCH + GAP stays under the corner's distance to the stem.
WIDTH, HEIGHT = 138.0, 141.0
BAR = 31.0
STEM = 33.0
NOTCH = 48.0
GAP = 2.5


def shapes(cx: float, cy: float, width: float) -> dict:
    """The mark's two shapes, as SVG path data, centred on (cx, cy) at the given width."""
    s = width / WIDTH
    left, top = cx - width / 2, cy - HEIGHT * s / 2
    right, bar_bottom, bottom = left + width, top + BAR * s, top + HEIGHT * s
    stem_l, stem_r = cx - STEM * s / 2, cx + STEM * s / 2
    r, rg = NOTCH * s, (NOTCH + GAP) * s
    if rg >= math.hypot(right - stem_r, BAR * s):
        raise ValueError("the accent's circle would reach the stem")
    # Where the hairline's outer edge crosses the crossbar's bottom edge.
    ink_bottom_x = right - math.sqrt(rg * rg - (BAR * s) ** 2)

    def f(v: float) -> str:
        return f"{v:.2f}".rstrip("0").rstrip(".")

    ink = (f"M{f(left)} {f(top)}H{f(right - rg)}"
           f"A{f(rg)} {f(rg)} 0 0 0 {f(ink_bottom_x)} {f(bar_bottom)}"
           f"H{f(stem_r)}V{f(bottom)}H{f(stem_l)}V{f(bar_bottom)}H{f(left)}Z")
    accent = f"M{f(right - r)} {f(top)}H{f(right)}V{f(top + r)}A{f(r)} {f(r)} 0 0 1 {f(right - r)} {f(top)}Z"
    return {"ink": ink, "accent": accent}


def favicon_svg() -> str:
    """The favicon: the mark large on a rounded tile of the page colour, so it reads on dark tabs."""
    p = shapes(32, 32, 46)
    return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'>"
            f"<rect width='64' height='64' rx='14' fill='{PAGE}'/>"
            f"<path d='{p['ink']}' fill='{INK}'/><path d='{p['accent']}' fill='{ACCENT}'/></svg>")


def favicon_data_uri() -> str:
    svg = favicon_svg()
    return "data:image/svg+xml," + svg.replace("<", "%3C").replace(">", "%3E").replace("#", "%23").replace('"', "'")


def draw_png(size: int, mark_width_share: float):
    """A square icon of the page colour with the mark centred, `mark_width_share` of its width wide."""
    from PIL import Image, ImageDraw

    k = 8
    big = size * k
    width = big * mark_width_share
    s = width / WIDTH
    cx = cy = big / 2
    left, top = cx - width / 2, cy - HEIGHT * s / 2
    right, bar_bottom, bottom = left + width, top + BAR * s, top + HEIGHT * s
    stem_l, stem_r = cx - STEM * s / 2, cx + STEM * s / 2
    r, rg = NOTCH * s, (NOTCH + GAP) * s

    ink = Image.new("L", (big, big), 0)
    d = ImageDraw.Draw(ink)
    d.rectangle([left, top, right, bar_bottom], fill=255)
    d.rectangle([stem_l, bar_bottom, stem_r, bottom], fill=255)
    d.ellipse([right - rg, top - rg, right + rg, top + rg], fill=0)  # the notch and its hairline

    accent = Image.new("L", (big, big), 0)
    # The quarter below and left of the corner: Pillow's angles run clockwise from 3 o'clock.
    ImageDraw.Draw(accent).pieslice([right - r, top - r, right + r, top + r], start=90, end=180, fill=255)

    img = Image.new("RGB", (big, big), PAGE)
    img.paste(Image.new("RGB", (big, big), INK), (0, 0), ink)
    img.paste(Image.new("RGB", (big, big), ACCENT), (0, 0), accent)
    return img.resize((size, size), Image.LANCZOS)


#: Home-screen icons are maskable: the platform may cut them to a circle of 80% of their width,
#: so the mark stays inside it (its corners at 0.54 of the width lie 38.6% from the centre).
MASKABLE_SHARE = 0.54


def write() -> None:
    for name, size in (("icon-192.png", 192), ("icon-512.png", 512), ("apple-touch-icon.png", 180)):
        draw_png(size, MASKABLE_SHARE).save(PUBLIC / name, optimize=True)
        print(f"wrote web/public/{name}")
    html = INDEX.read_text(encoding="utf-8")
    html, n = re.subn(r'<link rel="icon" href="[^"]*" />', f'<link rel="icon" href="{favicon_data_uri()}" />', html)
    if n != 1:
        raise SystemExit("web/index.html: expected exactly one <link rel=\"icon\" … />")
    theme = f'<meta name="theme-color" content="{PAGE}" />'
    html, n = re.subn(r'<meta name="theme-color" content="[^"]*" />', theme, html)
    if n != 1:
        raise SystemExit("web/index.html: expected exactly one <meta name=\"theme-color\" … />")
    INDEX.write_text(html, encoding="utf-8")
    print("wrote the favicon and the theme-color into web/index.html")
    # Each colour in place, so the manifest keeps its own layout.
    manifest = MANIFEST.read_text(encoding="utf-8")
    manifest, n = re.subn(r'"(background_color|theme_color)": "[^"]*"', rf'"\1": "{PAGE}"', manifest)
    if n != 2:
        raise SystemExit("web/public/manifest.webmanifest: expected one background_color and one theme_color")
    MANIFEST.write_text(manifest, encoding="utf-8")
    print("wrote the page colour into web/public/manifest.webmanifest")


def preview(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "favicon.svg").write_text(favicon_svg(), encoding="utf-8")
    for size in (16, 32, 48, 64, 180, 512):
        draw_png(size, 0.72 if size <= 64 else MASKABLE_SHARE).save(out / f"mark-{size}.png")
    print(f"previews in {out}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--preview", type=Path, help="also write preview PNGs and the favicon SVG here")
    parser.add_argument("--no-write", action="store_true", help="write only the previews")
    args = parser.parse_args(argv)
    if not args.no_write:
        write()
    if args.preview:
        preview(args.preview)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
