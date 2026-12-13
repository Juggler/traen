"""The redesign's UI guards (milestone m003, ARCH-008, TEST-007).

``ui-colour-literals``, ``ui-token-contrast``, ``ui-page-colours`` and ``ui-image-budget`` each fail on a
violation planted in a scratch tree and pass on the real tree.
"""

from __future__ import annotations

import json
import struct
import subprocess
import zlib
from pathlib import Path

import pytest

from scripts.harness import gate, web_ui
from scripts.harness import paths as _paths

GUARDS = ("check_ui_colour_literals", "check_ui_token_contrast", "check_ui_page_colours", "check_ui_image_budget")


def _tree(tmp_path: Path, files: dict[str, str | bytes]) -> Path:
    """A scratch tree under ``tmp_path`` holding ``files`` (path → text or bytes)."""
    for rel, content in files.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    return tmp_path


# ── all three, on the real tree ───────────────────────────────────────────────────


@pytest.mark.parametrize("guard", GUARDS)
def test_each_guard_passes_on_the_real_tree(guard):
    result = getattr(web_ui, guard)()
    assert result.ok, f"{result.name}: {result.detail}"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


#: Each guard that reads the checkout through its git index, and a file under ``web/`` it fails.
INDEX_PROBES = [
    ("check_ui_colour_literals", "web/src/lib/_ui_guard_probe.svelte", b"<style>.x { color: #fff; }</style>\n"),
    ("check_ui_image_budget", "web/src/lib/_ui_guard_probe.png", b"x" * 200_001),
]


@pytest.mark.parametrize(("guard", "rel", "content"), INDEX_PROBES, ids=[probe[0] for probe in INDEX_PROBES])
def test_the_checkout_is_read_from_its_git_index(tmp_path, monkeypatch, guard, rel, content):
    """An untracked file is not the repository's content (``web_ui._ui_files`` says why): beside one
    the guard would fail it passes, and once git tracks the file it fails. The checkout is a git
    repository of the test's own, never the real tree, where every other worker would read the probe."""
    repo = _tree(tmp_path, {"web/src/lib/Card.svelte": "<style>.x { color: var(--ink); }</style>\n", rel: content})
    _git(repo, "init", "-q")
    _git(repo, "add", "web/src/lib/Card.svelte")
    monkeypatch.setattr(_paths, "ROOT", repo)
    check = getattr(web_ui, guard)
    assert check().ok, f"{guard} read an untracked file"
    _git(repo, "add", rel)
    result = check()
    assert not result.ok and Path(rel).name in result.detail, result.detail


def test_the_guards_run_in_both_tiers():
    """Registered in ``gate.REGISTRY`` with tier ``both``, so ``--fast`` runs them too."""
    tiers = {check.run.__name__: check.tier for check in gate.REGISTRY}
    for guard in GUARDS:
        assert tiers.get(guard) == "both", guard


@pytest.mark.parametrize("guard", GUARDS)
def test_each_guard_says_what_it_enforces_and_why(guard):
    doc = getattr(web_ui, guard).__doc__ or ""
    assert "m003" in doc and "ARCH-008" in doc


# ── ui-colour-literals ───────────────────────────────────────────────────────────


def _colour_check(tmp_path: Path, files: dict[str, str]):
    return web_ui.check_ui_colour_literals(_tree(tmp_path, files))


def _hits(detail: str) -> list[str]:
    """The ``line: literal`` rows of a failure, as printed under each file."""
    return [line.strip() for line in detail.splitlines() if line.startswith("      ")]


def test_a_hex_colour_in_a_component_fails_and_is_named(tmp_path):
    source = "<div class='x'></div>\n<style>\n  .x { color: #fff; }\n</style>\n"
    result = _colour_check(tmp_path, {"web/src/lib/components/Card.svelte": source})
    assert not result.ok
    assert "  - web/src/lib/components/Card.svelte:" in result.detail
    assert "3: #fff" in result.detail


def test_every_hex_length_and_colour_function_is_found(tmp_path):
    css = (
        ".a { color: #abc; background: #abcd; border-color: #aabbcc; outline-color: #aabbccdd; }\n"
        ".b { color: rgb(1, 2, 3); background: rgba(1, 2, 3, 0.5); fill: hsl(10 20% 30%); }\n"
        ".c { stroke: hsla(10, 20%, 30%, 0.5); color: oklch(70% 0.1 30); background: color(display-p3 1 0 0); }\n"
    )
    js = (
        'export const a = "#123456";\n'
        "export const b = (o) => `rgba(0, 0, 0, ${o})`;\n"
        'export const c = "HSL(1, 2%, 3%)";\n'
    )
    result = _colour_check(tmp_path / "css", {"web/src/a.css": css})
    assert _hits(result.detail) == [
        "1: #abc", "1: #abcd", "1: #aabbcc", "1: #aabbccdd", "2: rgb(1, 2, 3)", "2: rgba(1, 2, 3, 0.5)",
        "2: hsl(10 20% 30%)", "3: hsla(10, 20%, 30%, 0.5)", "3: oklch(70% 0.1 30)", "3: color(display-p3 1 0 0)",
    ]
    result = _colour_check(tmp_path / "js", {"web/src/lib/b.js": js})
    assert _hits(result.detail) == ["1: #123456", "2: rgba(0, 0, 0, ${o})", "3: HSL(1, 2%, 3%)"]


def test_hashes_that_are_not_colours_pass(tmp_path):
    """Ids, hash routes, URL fragments, comments (where ``#325`` is an issue) and Svelte blocks."""
    component = """<script>
  // Answer the assessment's question (#325) through the inbox.
  /* see #140, and #fade below */
  const route = "#/today";
  const page = "/session#top";
  const remote = "https://example.com/#fff";
  const quote = /["']/; // a quote in a pattern does not open a string: #238
  const almost = ["#12345", "#1234567"];
</script>

<!-- The session assessment (#326), under the comparison -->
<a href="#cal-today">Today</a>
<a href="#bad">Jump</a>
<svg><rect fill="url(#fade)" /></svg>
{#each items as item}<span>{item}</span>{/each}

<style>
  #cal-today { scroll-margin: 8px; }
  #add, #bad { color: var(--ink-0); }
  @media (max-width: 600px) { .x:hover #face { outline: none; } }
  /* oxblood #B5302A, before the redesign */
</style>
"""
    result = _colour_check(tmp_path, {"web/src/lib/components/Hashes.svelte": component})
    assert result.ok, result.detail


def test_template_literals_and_comments_are_told_apart(tmp_path):
    """A ``//`` inside a template literal (even past a nested one) is text, and a colour
    in it is found; a real comment after it, or inside a ``${…}``, is not read."""
    js = (
        'const t = `a ${x ? `b` : "c"} // inside the template: #fff`;\n'
        "// a real comment: #325\n"
        "const u = `${a /* a comment inside a substitution: #140 */}`;\n"
    )
    result = _colour_check(tmp_path, {"web/src/lib/t.js": js})
    assert _hits(result.detail) == ["1: #fff"]


def test_a_named_colour_counts_in_a_stylesheet_only(tmp_path):
    style = (
        "<style>\n"
        "  .a { border: solid white; }\n"
        "  .b { white-space: nowrap; content: \"white\"; transition: color 0.2s; font-family: Georgia, serif; }\n"
        "  .c { background: url(red.png); }\n"
        "  @keyframes red { from { opacity: 0; } }\n"
        "</style>\n"
    )
    script = (
        "<script>\n"
        '  const tone = { ok: "green", bad: "red" };\n'
        "  function color(cell) { return cell; }\n"
        "</script>\n"
    )
    result = _colour_check(tmp_path, {"web/src/lib/components/Named.svelte": script + style})
    assert not result.ok
    assert result.detail.count("\n      ") == 1 and "6: white" in result.detail


def test_the_tokens_file_test_files_and_files_outside_web_src_may_name_colours(tmp_path):
    result = _colour_check(tmp_path, {
        "web/src/lib/tokens.css": ":root { --surface: #FFFFFF; --tint: rgba(0, 0, 0, 0.1); }\n",
        "web/src/lib/palette.test.js": 'expect(color).toBe("#fff");\n',
        "web/index.html": '<meta name="theme-color" content="#F6F2EA">\n',
        "web/src/lib/components/Clean.svelte": "<style>.x { color: var(--ink-0); }</style>\n",
    })
    assert result.ok, result.detail


# ── ui-token-contrast ────────────────────────────────────────────────────────────


def _contrast_check(tmp_path: Path, tokens: str, pairs):
    document = pairs if isinstance(pairs, (dict, str)) else {"pairs": pairs}
    text = document if isinstance(document, str) else json.dumps(document)
    root = _tree(tmp_path, {"web/src/lib/tokens.css": tokens, "web/src/lib/tokens.pairs.json": text})
    return web_ui.check_ui_token_contrast(root)


TOKENS = """:root {
  /* surfaces */
  --surface: #FFFFFF; --page: #F4F4F4; --ink: #111111; --grey-pass: #767676; --grey-fail: #777777;
  --just-under: #6C7B67; --shadow: #00000080; --tint: #FF000033; --legacy-tint: rgba(181, 48, 42, 0.05);
  --font-ui: "Some Face", sans-serif;
}
"""


def test_the_ratio_is_wcag_2s():
    white, black = (255, 255, 255), (0, 0, 0)
    assert web_ui.contrast_ratio(black, white) == pytest.approx(21.0)
    assert web_ui.contrast_ratio(white, black) == pytest.approx(21.0)
    assert web_ui.contrast_ratio(white, white) == pytest.approx(1.0)
    assert web_ui.contrast_ratio((0x76,) * 3, white) == pytest.approx(4.54, abs=0.005)
    assert web_ui.contrast_ratio((0x77,) * 3, white) == pytest.approx(4.48, abs=0.005)


def test_a_text_pair_under_its_minimum_fails_and_is_named(tmp_path):
    result = _contrast_check(tmp_path, TOKENS, [
        {"fg": "--grey-pass", "bg": "--surface", "role": "text"},
        {"fg": "--grey-fail", "bg": "--surface", "role": "text", "where": "meta text"},
    ])
    assert not result.ok
    assert "--grey-fail on --surface (text): 4.47:1, under the 4.5:1 a text pair needs" in result.detail
    assert "--grey-pass" not in result.detail


def test_large_text_and_ui_pairs_need_three_to_one(tmp_path):
    assert _contrast_check(tmp_path, TOKENS, [
        {"fg": "--grey-fail", "bg": "--surface", "role": "large"},
        {"fg": "--grey-fail", "bg": "--surface", "role": "ui"},
    ]).ok
    result = _contrast_check(tmp_path, TOKENS, [{"fg": "--page", "bg": "--surface", "role": "ui"}])
    assert not result.ok and "--page on --surface (ui)" in result.detail


def test_the_ratio_is_compared_unrounded_and_printed_floored(tmp_path):
    ratio = web_ui.contrast_ratio((0x6C, 0x7B, 0x67), (255, 255, 255))
    assert 4.4999 < ratio < 4.5  # rounds to 4.50, and is still not a pass
    result = _contrast_check(tmp_path, TOKENS, [{"fg": "--just-under", "bg": "--surface", "role": "text"}])
    assert not result.ok and "4.49:1" in result.detail


def test_a_translucent_fg_is_composited_over_its_bg(tmp_path):
    # Black at alpha 0x80 over white paints grey 127 (#7F7F7F): 4.004:1. Read opaque, it would be 21:1.
    assert _contrast_check(tmp_path, TOKENS, [{"fg": "--shadow", "bg": "--surface", "role": "large"}]).ok
    result = _contrast_check(tmp_path, TOKENS, [{"fg": "--shadow", "bg": "--surface", "role": "text"}])
    assert not result.ok and "--shadow on --surface (text): 4.00:1" in result.detail


def test_a_translucent_bg_needs_the_opaque_token_beneath_it(tmp_path):
    result = _contrast_check(tmp_path, TOKENS, [{"fg": "--ink", "bg": "--tint", "role": "text"}])
    assert not result.ok and 'is translucent and has no contrast of its own. Add "over"' in result.detail
    assert _contrast_check(tmp_path, TOKENS, [{"fg": "--ink", "bg": "--tint", "over": "--surface", "role": "text"}]).ok
    # White on a 20 % red tint over white is white on pale pink: 1.42:1. Read as opaque red it would pass, at 4.0:1.
    pink = {"fg": "--surface", "bg": "--tint", "over": "--surface", "role": "large"}
    result = _contrast_check(tmp_path, TOKENS, [pink])
    assert not result.ok and "--surface on --tint over --surface (large): 1.42:1" in result.detail
    result = _contrast_check(tmp_path, TOKENS, [{"fg": "--ink", "bg": "--tint", "over": "--shadow", "role": "text"}])
    assert not result.ok and "must be opaque" in result.detail
    result = _contrast_check(tmp_path, TOKENS, [{"fg": "--ink", "bg": "--page", "over": "--surface", "role": "text"}])
    assert not result.ok and "applies only under a translucent bg" in result.detail


@pytest.mark.parametrize(("pair", "complaint"), [
    ({"fg": "--legacy-tint", "bg": "--surface", "role": "ui"}, "ARCH-001 writes a colour token"),
    ({"fg": "--font-ui", "bg": "--surface", "role": "text"}, "ARCH-001 writes a colour token"),
    ({"fg": "--missing", "bg": "--surface", "role": "text"}, "is not a custom property declared"),
    ({"fg": "--ink", "bg": "--surface", "role": "body"}, "a role is one of"),
    ({"fg": "--ink", "bg": "--surface", "role": "text", "colour": "x"}, "unknown keys ['colour']"),
    ({"fg": "--ink", "role": "text"}, "has no bg"),
    ("not a pair", "is not an object"),
])
def test_a_pair_the_guard_cannot_check_is_refused(tmp_path, pair, complaint):
    result = _contrast_check(tmp_path, TOKENS, [pair])
    assert not result.ok and complaint in result.detail


def test_a_pair_declared_twice_is_refused(tmp_path):
    pair = {"fg": "--ink", "bg": "--surface", "role": "text"}
    result = _contrast_check(tmp_path, TOKENS, [pair, dict(pair, where="again")])
    assert not result.ok and "--ink on --surface (text) is declared twice" in result.detail


@pytest.mark.parametrize(("document", "complaint"), [
    ({"pairs": []}, '"pairs" is a non-empty list'),
    ([{"fg": "--ink", "bg": "--surface", "role": "text"}], '"pairs" is a non-empty list'),
    ({"pairs": [{"fg": "--ink", "bg": "--surface", "role": "text"}], "notes": "x"}, "unknown top-level keys"),
    ("{not json", "is not valid JSON"),
])
def test_a_malformed_pairs_file_fails(tmp_path, document, complaint):
    text = document if isinstance(document, str) else json.dumps(document)
    root = _tree(tmp_path, {"web/src/lib/tokens.css": TOKENS, "web/src/lib/tokens.pairs.json": text})
    result = web_ui.check_ui_token_contrast(root)
    assert not result.ok and complaint in result.detail


def test_a_token_declared_twice_in_one_scope_is_refused(tmp_path):
    twice = TOKENS + ":root { --surface: #000000; }\n"
    result = _contrast_check(tmp_path, twice, [{"fg": "--ink", "bg": "--surface", "role": "text"}])
    assert not result.ok and "--surface is declared more than once in the shared :root block" in result.detail


#: Two palettes (D283): what they share in a bare `:root` block, the default's block also naming `:root`.
PALETTES = """:root { --font-ui: "Some Face", sans-serif; --r-card: 20px; }
:root, :root[data-palette="day"] { --surface: #FFFFFF; --ink: #111111; --mark: #767676; }
:root[data-palette="dusk"] { --surface: #FFFFFF; --ink: #111111; --mark: #777777; }
"""


def test_each_palette_is_checked_and_named(tmp_path):
    pair = {"fg": "--mark", "bg": "--surface", "role": "text"}
    result = _contrast_check(tmp_path, PALETTES, [pair])
    assert not result.ok
    assert "--mark on --surface (text) in dusk: 4.47:1, under the 4.5:1 a text pair needs" in result.detail
    assert " in day" not in result.detail
    result = _contrast_check(tmp_path, PALETTES, [dict(pair, role="ui")])
    assert result.ok and "in each of the 2 palettes (day, dusk)" in result.detail


def test_the_default_palette_is_read_first_with_what_all_share():
    dusk = ':root[data-palette="dusk"]'
    scopes = web_ui.token_palettes(PALETTES.replace(":root, :root[", ":root[").replace(dusk, f":root, {dusk}"))
    assert list(scopes.palettes) == ["dusk", "day"] and not scopes.problems
    assert scopes.values("day")["--r-card"] == "20px" and scopes.values("day")["--mark"] == "#767676"
    assert list(web_ui.token_palettes(TOKENS).palettes) == [""]


@pytest.mark.parametrize(("tokens", "complaint"), [
    (PALETTES.replace(" --mark: #777777;", ""), "the dusk palette has no --mark, which day declares"),
    (PALETTES.replace("#777777;", "#777777; --extra: #000000;"), "dusk palette declares --extra, which the default"),
    (PALETTES.replace("20px;", "20px; --line: #E4E7EB;"), "--line is a colour in the shared :root block"),
    (PALETTES.replace("20px;", "20px; --ink: #111111;"), "--ink is declared in the shared :root block and in day"),
    (PALETTES.replace(":root, :root", ":root"), "no palette is the default"),
    (PALETTES.replace(':root[data-palette="dusk"]', ':root, :root[data-palette="dusk"]'), "day and dusk each name"),
    (PALETTES + ':root[data-palette="dusk"] { --ink: #000000; }\n', "the dusk palette has two blocks"),
    (PALETTES + ".dark { --ink: #000000; }\n", "the block '.dark' is not one this guard reads"),
    (PALETTES + "@media (prefers-color-scheme: dark) { :root { --ink: #000000; } }\n", "lies outside the blocks"),
    (PALETTES.replace("#111111; --mark: #777777;", "#111111; --ink: #000; --mark: #777777;"), "--ink is declared more"),
])
def test_a_tokens_file_not_read_palette_by_palette_fails(tmp_path, tokens, complaint):
    result = _contrast_check(tmp_path, tokens, [{"fg": "--ink", "bg": "--surface", "role": "text"}])
    assert not result.ok and complaint in result.detail, result.detail


def test_a_pair_one_palette_cannot_check_names_that_palette(tmp_path):
    tokens = PALETTES.replace("--mark: #777777;", "--mark: rgba(0, 0, 0, 0.5);")
    result = _contrast_check(tmp_path, tokens, [{"fg": "--mark", "bg": "--surface", "role": "ui"}])
    assert not result.ok and "ARCH-001 writes a colour token" in result.detail and "(in dusk only)" in result.detail


def test_a_commented_out_token_is_not_a_declaration(tmp_path):
    commented = TOKENS + "/* --surface: #000000; was the dark experiment */\n"
    assert _contrast_check(tmp_path, commented, [{"fg": "--ink", "bg": "--surface", "role": "text"}]).ok


def test_a_missing_pairs_file_fails(tmp_path):
    root = _tree(tmp_path, {"web/src/lib/tokens.css": TOKENS})
    result = web_ui.check_ui_token_contrast(root)
    assert not result.ok and "web/src/lib/tokens.pairs.json is missing" in result.detail


# ── ui-page-colours ──────────────────────────────────────────────────────────────


PAGE_TOKENS = """:root { --r-card: 20px; }
:root, :root[data-palette="day"] { --app-bg: #FAF6F0; --ink-0: #1E1915; --accent: #E85319; }
:root[data-palette="dusk"] { --app-bg: #F5F6F7; --ink-0: #131518; --accent: #F24E0D; }
"""
FAVICON = (
    '<link rel="icon" href="data:image/svg+xml,%3Csvg%3E%3Crect fill=\'%23FAF6F0\'/%3E'
    "%3Cpath fill='%231E1915'/%3E%3Cpath fill='%23E85319'/%3E%3C/svg%3E\" />"
)


def _png(colour: str, size: int = 4, first_filter: int = 0) -> bytes:
    """A size × size 8-bit RGB PNG of one colour, its first scanline stored under PNG filter
    ``first_filter`` (0 none, 1 sub: the pixels after the first are differences, so zero)."""
    rgb = bytes.fromhex(colour.removeprefix("#"))
    first = bytes([first_filter]) + rgb + (b"\x00" * 3 if first_filter == 1 else rgb) * (size - 1)
    raw = first + b"".join(b"\x00" + rgb * size for _ in range(size - 1))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def _page_check(
    tmp_path: Path, *, theme: str = "#faf6f0", favicon: str = FAVICON, manifest: dict | None = None,
    icon: bytes | None = None, tokens: str = PAGE_TOKENS,
):
    manifest = manifest if manifest is not None else {"background_color": "#FAF6F0", "theme_color": "#FAF6F0"}
    icons = {rel: _png("#FAF6F0", first_filter=1) for rel in web_ui.UI_ICON_FILES}
    if icon is not None:
        icons["web/public/icon-192.png"] = icon
    root = _tree(tmp_path, {
        "web/src/lib/tokens.css": tokens,
        "web/index.html": f'<head>{favicon}\n<meta name="theme-color" content="{theme}" /></head>\n',
        "web/public/manifest.webmanifest": json.dumps(manifest),
        **icons,
    })
    return web_ui.check_ui_page_colours(root)


def test_the_pages_own_colours_are_the_default_palettes(tmp_path):
    result = _page_check(tmp_path)
    assert result.ok and "#FAF6F0" in result.detail, result.detail


@pytest.mark.parametrize(("change", "complaint"), [
    ({"theme": "#F5F6F7"}, "theme-color is #F5F6F7, not #FAF6F0"),
    ({"favicon": FAVICON.replace("E85319", "F24E0D")}, "favicon is filled"),
    ({"manifest": {"background_color": "#FAF6F0", "theme_color": "#F5F6F7"}}, "theme_color is '#F5F6F7', not #FAF6F0"),
    ({"manifest": {"theme_color": "#FAF6F0"}}, "background_color is None"),
    ({"icon": _png("#F5F6F7")}, "web/public/icon-192.png's corner is #F5F6F7, not #FAF6F0"),
    ({"icon": b"GIF89a"}, "web/public/icon-192.png's corner is unreadable"),
])
def test_a_page_colour_the_default_palette_does_not_wear_fails(tmp_path, change, complaint):
    result = _page_check(tmp_path, **change)
    assert not result.ok and complaint in result.detail and "app_icons.py" in result.detail, result.detail


def test_a_favicon_holds_each_colour_once_however_many_tokens_share_it(tmp_path):
    shared = PAGE_TOKENS.replace("--accent: #E85319;", "--accent: #1E1915;", 1)
    favicon = FAVICON.replace("%23E85319", "%231E1915")
    assert _page_check(tmp_path, tokens=shared, favicon=favicon).ok


# ── ui-image-budget ──────────────────────────────────────────────────────────────


IMAGES = "web/src/lib/images"


def _manifest(images) -> str:
    return json.dumps({"images": images})


def _photo(alt="A runner on a forest path.", renditions=None, **extra):
    return {"id": "run-forest", "sport": "run", "tags": ["forest"], "alt": alt, "decorative": False,
            "renditions": renditions if renditions is not None else [
                {"file": "run-forest-480.avif", "format": "avif", "width": 480},
                {"file": "run-forest-800.avif", "format": "avif", "width": 800},
            ], **extra}


def test_without_a_manifest_the_guard_passes_and_says_so(tmp_path):
    result = web_ui.check_ui_image_budget(_tree(tmp_path, {"web/public/icon-192.png": b"\x89PNG" * 10}))
    assert result.ok and "no image manifest yet" in result.detail


@pytest.mark.parametrize("suffix", [".png", ".PNG", ".jpg", ".jpeg", ".webp", ".avif", ".gif"])
def test_a_raster_image_over_the_ceiling_under_web_fails(tmp_path, suffix):
    assert web_ui.check_ui_image_budget(_tree(tmp_path, {f"web/public/at{suffix}": b"x" * 200_000})).ok
    result = web_ui.check_ui_image_budget(_tree(tmp_path, {f"web/src/over{suffix}": b"x" * 200_001}))
    assert not result.ok and f"web/src/over{suffix} is 200,001 bytes" in result.detail


def test_images_outside_web_or_in_installed_packages_are_not_budgeted(tmp_path):
    result = web_ui.check_ui_image_budget(_tree(tmp_path, {
        "wiki/design-direction/image-library/run.png": b"x" * 3_000_000,
        "web/node_modules/pkg/big.png": b"x" * 300_000,
        "web/dist/assets/big.png": b"x" * 300_000,
    }))
    assert result.ok, result.detail


def test_a_described_manifest_within_its_ceilings_passes(tmp_path):
    root = _tree(tmp_path, {
        f"{IMAGES}/manifest.json": _manifest([_photo(), _photo(alt="", decorative=True, id="sea")]),
        f"{IMAGES}/run-forest-480.avif": b"x" * 200_000,
        f"{IMAGES}/run-forest-800.avif": b"x" * 120_000,
    })
    result = web_ui.check_ui_image_budget(root)
    assert result.ok and "2 manifest entries described and 4 renditions within their ceilings" in result.detail


@pytest.mark.parametrize("alt", ["", "   ", None])
def test_an_entry_without_alt_text_fails_unless_decorative(tmp_path, alt):
    files = {f"{IMAGES}/run-forest-480.avif": b"x", f"{IMAGES}/run-forest-800.avif": b"x"}
    root = _tree(tmp_path, {f"{IMAGES}/manifest.json": _manifest([_photo(alt=alt)]), **files})
    result = web_ui.check_ui_image_budget(root)
    assert not result.ok and "image 'run-forest' has no alt text" in result.detail
    root = _tree(tmp_path, {f"{IMAGES}/manifest.json": _manifest([_photo(alt=alt, decorative=True)]), **files})
    assert web_ui.check_ui_image_budget(root).ok


@pytest.mark.parametrize(("width", "size", "ok"), [
    (800, 120_000, True), (800, 120_001, False), (480, 120_001, True), (1200, 200_000, True), (1200, 200_001, False),
])
def test_each_rendition_has_its_ceiling(tmp_path, width, size, ok):
    rendition = [{"file": f"run-forest-{width}.webp", "format": "webp", "width": width}]
    root = _tree(tmp_path, {
        f"{IMAGES}/manifest.json": _manifest([_photo(renditions=rendition)]),
        f"{IMAGES}/run-forest-{width}.webp": b"x" * size,
    })
    result = web_ui.check_ui_image_budget(root)
    assert result.ok is ok, result.detail
    if not ok:
        assert f"run-forest-{width}.webp ({width} px) is {size:,} bytes" in result.detail


@pytest.mark.parametrize(("images", "complaint"), [
    ([_photo()], "run-forest-480.avif does not exist"),
    ([_photo(renditions=[])], "lists no renditions"),
    ([_photo(renditions=[{"file": "run-forest-480.avif"}])], "has no width in px"),
    ([_photo(renditions=[{"width": 480}])], "has a rendition with no file"),
    ([_photo(renditions=[{"file": "../outside.avif", "width": 480}])], "is outside web/src/lib/images/"),
    ([_photo(id="")], "has no id"),
    ([_photo(), _photo()], "is listed twice"),
    (["not an entry"], "is not an object"),
])
def test_a_manifest_the_guard_cannot_trust_fails(tmp_path, images, complaint):
    root = _tree(tmp_path, {f"{IMAGES}/manifest.json": _manifest(images), "web/src/lib/outside.avif": b"x"})
    result = web_ui.check_ui_image_budget(root)
    assert not result.ok and complaint in result.detail


@pytest.mark.parametrize("text", ["{not json", json.dumps({"photos": []}), json.dumps([])])
def test_a_malformed_manifest_fails(tmp_path, text):
    result = web_ui.check_ui_image_budget(_tree(tmp_path, {f"{IMAGES}/manifest.json": text}))
    assert not result.ok and "web/src/lib/images/manifest.json" in result.detail
