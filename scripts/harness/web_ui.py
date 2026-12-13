"""Checks on the dashboard's source (milestone m003, ARCH-008): plural copy, colour literals, token
contrast and the image budget."""

from __future__ import annotations

import ast
import json
import math
import re
import zlib
from pathlib import Path
from typing import NamedTuple

from scripts.harness import paths as _paths
from scripts.harness.common import CheckResult, _numbered, _tracked_files, parsed

#: The UI copy builders (``check_ui_copy_plurals``): the modules whose strings an athlete
#: reads on a screen, or — where a module also writes for the tools — the
#: functions that build the screen's rows. A path ending in ``/`` is every module under it;
#: ``None`` reads the whole module. The dashboard's views are the only copy on a screen
#: since the owner's System card went in the final-design cleanup.
UI_COPY_BUILDERS: dict[str, tuple[str, ...] | None] = {
    "traen/pages/dashboard/": None,  # the dashboard's views: Stats, Today, Calendar, Profile
}

#: A count that hedges its noun with a bracketed plural ending: "session(s)", "match(es)",
#: "activity(ies)", "athlete(s)'".
LAZY_PLURAL = re.compile(r"[A-Za-z]\((?:e?s|ies)\)")


def check_ui_copy_plurals(
    root: Path | None = None, builders: dict[str, tuple[str, ...] | None] | None = None,
) -> CheckResult:
    """A count in UI copy agrees with its noun: "1 session", "2 sessions", never "session(s)".

    Reads the f-strings of the screen copy builders in `UI_COPY_BUILDERS` (today every module under
    `traen/pages/dashboard/`; an entry may narrow a module to named functions) and fails on a
    bracketed plural ending (`LAZY_PLURAL`), an interpolated noun included (`f"{n} {noun}(s)"`), or on a
    builder that has moved. Docstrings and comments may quote the defect; tool results are not UI copy
    (the owner's decision). Why: "1 legs" or "demand(s)" on a screen reads as unfinished; the rule is in
    the Copy section of `DESIGN.md`. Fix: write the count with
    `traen.pages.dashboard.plan_view.fmt_count(n, noun)`. `root` and `builders` are for tests.
    Incident: 2026-10-01, #445 then #447 — the same defect fixed twice in two days.
    """
    base = root if root is not None else _paths.ROOT
    plurals: list[str] = []
    moved: list[str] = []
    for rel, functions in (builders if builders is not None else UI_COPY_BUILDERS).items():
        target = base / rel
        if rel.endswith("/"):
            paths = sorted(target.rglob("*.py")) if target.is_dir() else []
        else:
            paths = [target] if target.is_file() else []
        if not paths:
            moved.append(f"{rel} is gone — teach this check where that copy is built now")
            continue
        for path in paths:
            where = path.relative_to(base).as_posix()
            tree = parsed(path)
            scopes: list[ast.AST] = [tree]
            if functions is not None:
                defined = {
                    node.name: node for node in tree.body
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                }
                scopes = [defined[name] for name in functions if name in defined]
                moved += [
                    f"{where} has no {name}() — teach this check where those rows are built now"
                    for name in functions if name not in defined
                ]
            for scope in scopes:
                for node in ast.walk(scope):
                    if not isinstance(node, ast.JoinedStr):
                        continue
                    # An interpolation stands in as a letter, so `{noun}(s)` reads as a word too.
                    skeleton = "".join(p.value if isinstance(p, ast.Constant) else "x" for p in node.values)
                    if LAZY_PLURAL.search(skeleton):
                        shown = "".join(p.value if isinstance(p, ast.Constant) else "{…}" for p in node.values)
                        plurals.append(f'{where}:{node.lineno}: f"{" ".join(shown.split())[:100]}"')
    if plurals or moved:
        detail = []
        if plurals:
            detail.append(
                "a count in UI copy hedges its noun with a bracketed plural — write it with "
                'plan_view.fmt_count(n, noun) so it agrees ("1 session", "2 sessions"):\n'
                + "\n".join(f"  - {p}" for p in sorted(set(plurals)))
            )
        if moved:
            detail.append("a UI copy builder this check reads has moved:\n" + "\n".join(f"  - {m}" for m in moved))
        return CheckResult("ui-copy-plurals", False, "\n".join(detail))
    return CheckResult(
        "ui-copy-plurals", True,
        "every count in the UI copy builders agrees with its noun: no bracketed plural in an f-string.",
    )


# ── The redesign's UI guards (milestone m003, ARCH-008) ─────────────────────────────
#
# Milestone m003 replaces the "training ledger" design system (warm paper, oxblood,
# Inter Tight) screen by screen on `main`. These four guards hold the token discipline
# while that happens. Each starts from today's tree with an EXACT exemption set of
# today's offenders that may only shrink; two of them are already empty and stay so.

#: The dashboard's source, and the one file in it that may name a colour (ARCH-001).
UI_SOURCE_ROOT = "web/src/"
UI_TOKENS_FILE = "web/src/lib/tokens.css"
UI_COLOUR_SOURCE_SUFFIXES = (".svelte", ".css", ".js")
UI_TEST_SUFFIX = ".test.js"
#: The colour pairs the screens use, each with its WCAG role (ARCH-002).
UI_PAIRS_FILE = "web/src/lib/tokens.pairs.json"
#: The photo renditions' manifest (ARCH-006), written by `scripts/images/renditions.py`.
UI_IMAGE_MANIFEST = "web/src/lib/images/manifest.json"
#: Build output and installed packages are never the repository's content.
UI_SKIPPED_DIRS = frozenset({"node_modules", "dist", ".git"})


def _ui_files(base: Path, tracked: list[str] | None) -> tuple[list[str], str | None]:
    """The files the UI guards read, as posix paths relative to ``base``, or why not.

    The real tree is read through its git INDEX (:func:`_tracked_files`), as
    ``test-discovery`` reads it and for the same reason: a working copy holds trees that
    are not the repository's content. On the owner's machine ``.claude/worktrees/``
    keeps whole linked checkouts of this repo, each with its own ``web/`` and
    ``traen/``; ``web/dist`` and ``web/node_modules`` are build output and installed
    packages. A walk would read all of them, and no exact exemption set could match it.
    A test's scratch tree is no git checkout, so it is walked; ``tracked`` overrides both.
    """
    if tracked is None:
        if base == _paths.ROOT:
            tracked, failure = _tracked_files()
            if failure is not None:
                return [], failure
        else:
            tracked = sorted(path.relative_to(base).as_posix() for path in base.rglob("*") if path.is_file())
    return [rel for rel in tracked if UI_SKIPPED_DIRS.isdisjoint(rel.split("/")[:-1])], None


def _index_failure(name: str, failure: str) -> CheckResult:
    return CheckResult(
        name, False,
        f"cannot read the repository index ({failure}). The UI guards read TRACKED files, because a walk "
        "would also read .claude/worktrees/ and the build output. Run the harness inside the git checkout.",
    )


def _blanked(text: str, spans: list[tuple[int, int]]) -> str:
    """``text`` with every span overwritten by spaces, newlines kept, so offsets and lines still hold."""
    if not spans:
        return text
    parts: list[str] = []
    last = 0
    for start, end in sorted(spans):
        start = max(start, last)
        parts.append(text[last:start])
        parts.append(re.sub(r"[^\n]", " ", text[start:end]))
        last = max(last, end)
    parts.append(text[last:])
    return "".join(parts)


#: What the JavaScript reader stops at: a comment opener, a quote, a slash or a brace.
_JS_TOKEN = re.compile(r"//|/\*|[\"'`/{}]")
_JS_QUOTED = {quote: re.compile(rf"(?:\\[\s\S]|[^\\\n{quote}])*{quote}?") for quote in "\"'"}
_JS_TEMPLATE_STOP = re.compile(r"\\[\s\S]|`|\$\{")
_JS_REGEX_BODY = re.compile(r"(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/[A-Za-z]*")
#: The words after which a ``/`` opens a regular expression instead of dividing.
_JS_REGEX_KEYWORDS = frozenset(
    {"return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw", "case", "do", "else",
     "yield", "await"}
)
#: A CSS comment or string: the two things a stylesheet reader steps over.
_CSS_COMMENT_OR_STRING = re.compile(r"/\*[\s\S]*?(?:\*/|\Z)|\"(?:\\[\s\S]|[^\"\\\n])*\"?|'(?:\\[\s\S]|[^'\\\n])*'?")
_HTML_COMMENT = re.compile(r"<!--[\s\S]*?(?:-->|\Z)")
_SVELTE_BLOCK = re.compile(r"<(script|style)\b[^>]*>([\s\S]*?)</\1\s*>", re.IGNORECASE)
#: Where a CSS selector ends (``{``) or a declaration does (``;``, ``}``).
_CSS_BOUNDARY = re.compile(r"[{;}]")


def _js_template_end(text: str, i: int, open_substitutions: list[int], depth: int) -> int:
    """Read a template literal's text from ``i``: past its closing backtick, or into a ``${``."""
    while (stop := _JS_TEMPLATE_STOP.search(text, i)) is not None:
        if stop.group() == "`":
            return stop.end()
        if stop.group() == "${":
            open_substitutions.append(depth)
            return stop.end()
        i = stop.end()
    return len(text)


def _js_slash_opens_regex(text: str, slash: int) -> bool:
    """Whether the ``/`` at ``slash`` opens a regular expression: it does unless it follows a value."""
    j = slash - 1
    while j >= 0 and text[j] in " \t\r\n":
        j -= 1
    if j < 0:
        return True
    if text[j] in ")]}":
        return False
    if text[j].isalnum() or text[j] in "_$":
        k = j
        while k >= 0 and (text[k].isalnum() or text[k] in "_$"):
            k -= 1
        return text[k + 1:j + 1] in _JS_REGEX_KEYWORDS
    return True


def _js_comment_spans(text: str) -> list[tuple[int, int]]:
    """The comments in a piece of JavaScript.

    It reads past strings, template literals (with their ``${…}``) and regular-expression
    literals, so a ``//`` in a URL or a pattern is not taken for a comment, and a quote
    in a comment is not taken for a string.
    """
    spans: list[tuple[int, int]] = []
    open_substitutions: list[int] = []
    depth = 0
    i = 0
    while (found := _JS_TOKEN.search(text, i)) is not None:
        token, start, i = found.group(), found.start(), found.end()
        if token == "//":
            newline = text.find("\n", i)
            i = len(text) if newline < 0 else newline
            spans.append((start, i))
        elif token == "/*":
            close = text.find("*/", i)
            i = len(text) if close < 0 else close + 2
            spans.append((start, i))
        elif token in "\"'":
            i = _JS_QUOTED[token].match(text, i).end()
        elif token == "`":
            i = _js_template_end(text, i, open_substitutions, depth)
        elif token == "{":
            depth += 1
        elif token == "}":
            if open_substitutions and open_substitutions[-1] == depth:
                open_substitutions.pop()
                i = _js_template_end(text, i, open_substitutions, depth)
            elif depth:
                depth -= 1
        elif _js_slash_opens_regex(text, start) and (body := _JS_REGEX_BODY.match(text, i)) is not None:
            i = body.end()
    return spans


def _svelte_regions(text: str) -> list[tuple[str, int, int]]:
    """A component's languages, as (kind, start, end): its ``<script>`` is ``js``, its
    ``<style>`` is ``css``, and everything else is ``markup``."""
    regions: list[tuple[str, int, int]] = []
    last = 0
    for block in _SVELTE_BLOCK.finditer(text):
        regions.append(("markup", last, block.start(2)))
        regions.append(("js" if block.group(1).lower() == "script" else "css", block.start(2), block.end(2)))
        last = block.end(2)
    regions.append(("markup", last, len(text)))
    return regions


#: A hex colour (#rgb, #rgba, #rrggbb, #rrggbbaa) standing on its own: not after a word,
#: a path or another ``#`` (``/page#top``), not as a link's fragment (``href="#…"``,
#: ``url(#…)``), and never followed by more of an identifier (``#cal-today``, ``#add-form``).
_HEX_COLOUR = re.compile(
    r"(?<![\w$#./])(?<!url\()(?<!url\(['\"])(?<!href=['\"])"
    r"#(?:[0-9A-Fa-f]{8}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{4}|[0-9A-Fa-f]{3})(?![\w$-])"
)
#: A colour function whose name means nothing else in any of the dashboard's languages.
_COLOUR_FUNCTION = re.compile(r"(?<![\w$-])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(", re.IGNORECASE)
#: In a stylesheet, ``color()`` as well. In script it is only a name (``Heatmap.svelte`` defines one).
_CSS_COLOUR_FUNCTION = re.compile(r"(?<![\w$-])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(", re.IGNORECASE)
#: A bare word in a stylesheet: not part of an identifier, a selector, an at-rule or a path.
_CSS_WORD = re.compile(r"(?<![\w$#.@/-])[A-Za-z]+(?![\w(./-])")
#: CSS's named colours (CSS Color 4). ``transparent`` and ``currentcolor`` are absent: they name no palette value.
CSS_NAMED_COLOURS = frozenset(
    """
    aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown
    burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan
    darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid
    darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet
    deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro
    ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki
    lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow
    lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray
    lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine
    mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise
    mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab
    orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru
    pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown
    seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan
    teal thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen
    """.split()
)


def _shown(code: str, match: re.Match[str]) -> str:
    """A literal as the failure prints it: a colour function with its arguments, on one line."""
    if not match.group().endswith("("):
        return match.group()
    depth, j = 0, match.end() - 1
    while j < len(code) and code[j] != "\n" and j - match.start() < 60:
        depth += {"(": 1, ")": -1}.get(code[j], 0)
        j += 1
        if depth == 0:
            break
    return code[match.start():j]


def _colour_literals(rel: str, text: str) -> list[str]:
    """Every colour literal in one dashboard source file, as ``"line: literal"``, in order."""
    if rel.endswith(".svelte"):
        regions = _svelte_regions(text)
    else:
        regions = [("css" if rel.endswith(".css") else "js", 0, len(text))]
    found: list[tuple[int, str]] = []
    for kind, start, end in regions:
        segment = text[start:end]
        if kind == "css":
            spans = [(m.start(), m.end(), m.group().startswith("/*")) for m in _CSS_COMMENT_OR_STRING.finditer(segment)]
            code = _blanked(segment, [(s, e) for s, e, comment in spans if comment])
            # Strings blanked as well: what is left is the stylesheet's structure and its bare words.
            bare = _blanked(segment, [(s, e) for s, e, _ in spans])

            def in_selector(at: int, bare: str = bare) -> bool:
                boundary = _CSS_BOUNDARY.search(bare, at)
                return boundary is not None and boundary.group() == "{"

            hits = [m for m in _HEX_COLOUR.finditer(code) if not in_selector(m.end())]
            hits += _CSS_COLOUR_FUNCTION.finditer(code)
            hits += [
                m for m in _CSS_WORD.finditer(bare)
                if m.group().lower() in CSS_NAMED_COLOURS and not in_selector(m.end())
            ]
        else:
            comments = (
                _js_comment_spans(segment) if kind == "js" else [m.span() for m in _HTML_COMMENT.finditer(segment)]
            )
            code = _blanked(segment, comments)
            hits = [*_HEX_COLOUR.finditer(code), *_COLOUR_FUNCTION.finditer(code)]
        hits.sort(key=lambda m: m.start())
        line_base = text.count("\n", 0, start)
        found += [(line_base + line, _shown(code, m)) for line, m in _numbered(segment, hits)]
    return [f"{line}: {literal}" for line, literal in found]  # regions and hits are in document order


def check_ui_colour_literals(root: Path | None = None, tracked: list[str] | None = None) -> CheckResult:
    """No colour literal in the dashboard's source outside ``web/src/lib/tokens.css``
    (milestone m003, ARCH-001 and ARCH-008(a)).

    Scans `web/src/**/*.{svelte,css,js}` (`*.test.js` and the tokens file excepted) for a hex colour (`#rgb`
    to `#rrggbbaa`), a colour function (`rgb()`, `hsl()`, `oklch()` and kin; `color()` only in a stylesheet)
    and, in a stylesheet, a named colour in a declaration. Comments, CSS id selectors, hash routes and URL
    fragments do not count; a bare hex-lettered string in script or markup (`"#bad"`) does.
    Why: a literal keeps a retired palette alive on a screen that looks converted; the tokens file is the one
    place a colour is named. No file is exempt: 63 literals in 26 files on 2026-10-03 were brought to none by
    WP40 (2026-11-16), and a new one is a token missing from the palette. `root` and `tracked` are for tests.
    Fix: read the colour with `var(--…)`, adding the token to `tokens.css` if the palette lacks it.
    """
    base = root if root is not None else _paths.ROOT
    files, failure = _ui_files(base, tracked)
    if failure is not None:
        return _index_failure("ui-colour-literals", failure)
    found: dict[str, list[str]] = {}
    scanned = 0
    for rel in files:
        if not (rel.startswith(UI_SOURCE_ROOT) and rel.endswith(UI_COLOUR_SOURCE_SUFFIXES)):
            continue
        if rel == UI_TOKENS_FILE or rel.endswith(UI_TEST_SUFFIX) or not (base / rel).is_file():
            continue
        scanned += 1
        if literals := _colour_literals(rel, (base / rel).read_text(encoding="utf-8", errors="replace")):
            found[rel] = literals
    if found:
        offences = []
        for rel, hits in sorted(found.items()):
            shown = "".join(f"\n      {hit}" for hit in hits[:25])
            offences.append(f"  - {rel}:{shown}" + (f"\n      … and {len(hits) - 25} more" if len(hits) > 25 else ""))
        return CheckResult(
            "ui-colour-literals", False,
            f"A colour is named outside {UI_TOKENS_FILE} (ARCH-001, ARCH-008(a)). Read it from a token "
            "with var(--…), adding the token if the palette lacks it:\n" + "\n".join(offences),
        )
    return CheckResult(
        "ui-colour-literals", True,
        f"{scanned} dashboard source files read; no colour literal outside {UI_TOKENS_FILE}.",
    )


#: WCAG 2.x minimum contrast per role (UX-014): body text, large text (24 px, or 18.66 px
#: bold) and non-text UI (a control's boundary, a focus ring, a mark a reader needs).
UI_CONTRAST_MINIMUMS = {"text": 4.5, "large": 3.0, "ui": 3.0}
UI_PAIR_KEYS = frozenset({"fg", "bg", "role", "over", "where"})
_TOKEN_DECLARATION = re.compile(r"(?<![\w-])(--[\w-]+)\s*:\s*([^;{}]*)")
_TOKEN_HEX = re.compile(r"#([0-9A-Fa-f]{6})([0-9A-Fa-f]{2})?")
#: A block of the tokens file: its selectors, then its declarations between braces.
_TOKEN_BLOCK = re.compile(r"([^{}]*)\{([^{}]*)\}")
#: A selector the tokens file's blocks name: the root, or the root in one palette, spelled with double
#: quotes (``palette.js`` and its test read the same spelling).
_TOKEN_SELECTOR = re.compile(r':root(?:\[data-palette="([a-z][a-z0-9-]*)"\])?')


def _relative_luminance(rgb: tuple[float, float, float]) -> float:
    """WCAG 2.x relative luminance of an sRGB colour with 0–255 channels.

    The transfer function's threshold is 0.04045, as WCAG 2.2 writes it. WCAG 2.0's
    0.03928 gives the same result for every 8-bit channel value.
    """
    def linear(channel: float) -> float:
        channel /= 255
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(c) for c in rgb)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast_ratio(fg: tuple[float, float, float], bg: tuple[float, float, float]) -> float:
    """The WCAG 2.x contrast ratio of two opaque sRGB colours: (L1 + 0.05) / (L2 + 0.05)."""
    lighter, darker = sorted((_relative_luminance(fg), _relative_luminance(bg)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _composite(top: tuple[float, ...], under: tuple[float, ...]) -> tuple[float, float, float]:
    """``top`` (RGBA, alpha 0–1) painted over an opaque ``under``, as a browser blends it."""
    alpha = top[3]
    return (
        alpha * top[0] + (1 - alpha) * under[0],
        alpha * top[1] + (1 - alpha) * under[1],
        alpha * top[2] + (1 - alpha) * under[2],
    )


class TokenPalettes(NamedTuple):
    """``tokens.css`` read by scope (``token_palettes``): what every palette shares, each palette's own
    declarations with the default first, and what in the file cannot be read that way. A file with no
    palette block is one palette, named "", with nothing of its own."""

    shared: dict[str, str]
    palettes: dict[str, dict[str, str]]
    problems: list[str]

    def values(self, palette: str) -> dict[str, str]:
        """Every token the screens see in ``palette``, each value as written."""
        return {**self.shared, **self.palettes[palette]}


def _holds_colour(value: str) -> bool:
    """Whether a declared value names a colour: a hex colour, a colour function or a named colour."""
    bare = _blanked(value, [m.span() for m in _CSS_COMMENT_OR_STRING.finditer(value)])
    return bool(
        _HEX_COLOUR.search(bare)
        or _CSS_COLOUR_FUNCTION.search(bare)
        or any(word.group().lower() in CSS_NAMED_COLOURS for word in _CSS_WORD.finditer(bare))
    )


def token_palettes(css: str) -> TokenPalettes:
    """Read ``tokens.css`` by scope, each colour palette apart (D283).

    The file is flat blocks of custom properties, comments aside. A bare ``:root`` block holds what every
    palette shares (type, sizes, radii, spaces, motion). Each palette is one block,
    ``:root[data-palette="<name>"]``, declaring every colour token, the same names as the others; the
    default's block also names bare ``:root``, so the screens wear it before a script sets the attribute.
    A token is declared once in its scope, never both shared and in a palette, and once palettes exist no
    colour is shared: one colour in every palette is a colour no palette can change. An at-rule (a theme
    under ``@media``), a nested block or another selector is refused, since this reader would miss it.
    ``scripts/images/app_icons.py`` reads the default palette here for the page's own colours.
    """
    code = _blanked(css, [m.span() for m in _CSS_COMMENT_OR_STRING.finditer(css) if m.group().startswith("/*")])
    blocks = list(_TOKEN_BLOCK.finditer(code))
    problems: list[str] = []
    if stray := " ".join(_blanked(code, [block.span() for block in blocks]).split()):
        problems.append(
            f"{stray[:60]!r} lies outside the blocks this guard reads: tokens.css is flat `:root` blocks, so an "
            "at-rule (such as @media) or a nested block is never checked. Make a palette a block of its own."
        )
    shared: dict[str, str] = {}
    palettes: dict[str, dict[str, str]] = {}
    defaults: list[str] = []
    for block in blocks:
        selectors = [selector.strip() for selector in block.group(1).split(",")]
        matched = [_TOKEN_SELECTOR.fullmatch(selector) for selector in selectors]
        named = [match.group(1) for match in matched if match is not None and match.group(1)]
        if not all(matched) or len(named) > 1:
            problems.append(
                f"the block {' '.join(block.group(1).split())!r} is not one this guard reads: `:root` for what "
                'every palette shares, `:root[data-palette="<name>"]` for one palette, or both for the default.'
            )
            continue
        if named and named[0] in palettes:
            problems.append(f"the {named[0]} palette has two blocks; a palette is declared in one.")
            continue
        if named:
            palettes[named[0]] = {}
            if len(selectors) > 1:
                defaults.append(named[0])
        scope = palettes[named[0]] if named else shared
        where = f"the {named[0]} palette" if named else "the shared :root block"
        for declaration in _TOKEN_DECLARATION.finditer(block.group(2)):
            token = declaration.group(1)
            if token in scope:
                problems.append(f"{token} is declared more than once in {where}; a token is declared once in a scope.")
            scope[token] = declaration.group(2).strip()
    if not palettes:
        return TokenPalettes(shared, {"": {}}, problems)
    if len(defaults) != 1:
        problems.append(
            f"{' and '.join(defaults)} each name bare `:root`; one palette is the default." if defaults else
            'no palette is the default: its block also names bare `:root` (`:root, :root[data-palette="<name>"]`), '
            "so the screens wear it before a script sets the attribute."
        )
    first = defaults[0] if defaults else next(iter(palettes))
    palettes = {first: palettes[first], **{name: own for name, own in palettes.items() if name != first}}
    for token, value in shared.items():
        if overlap := [name for name, own in palettes.items() if token in own]:
            problems.append(
                f"{token} is declared in the shared :root block and in {', '.join(overlap)}; a token is shared or "
                "every palette's, never both."
            )
        elif _holds_colour(value):
            problems.append(
                f"{token} is a colour in the shared :root block. With palettes, a colour is declared in every "
                "palette, so each can change it."
            )
    expected = palettes[first].keys()
    for name, own in palettes.items():
        if missing := sorted(expected - own.keys()):
            problems.append(
                f"the {name} palette has no {', '.join(missing)}, which {first} declares: a palette declares every "
                f"colour token, or switching to it leaves {first}'s colour showing."
            )
        if extra := sorted(own.keys() - expected):
            problems.append(f"the {name} palette declares {', '.join(extra)}, which the default, {first}, does not.")
    return TokenPalettes(shared, palettes, problems)


def _hex_colours(values: dict[str, str]) -> dict[str, tuple[float, ...]]:
    """The tokens written ``#RRGGBB`` or ``#RRGGBBAA``, as RGBA with alpha 0–1."""
    colours: dict[str, tuple[float, ...]] = {}
    for name, value in values.items():
        if (written := _TOKEN_HEX.fullmatch(value)) is not None:
            rgb, alpha = written.group(1), written.group(2)
            colours[name] = (
                int(rgb[0:2], 16), int(rgb[2:4], 16), int(rgb[4:6], 16), int(alpha, 16) / 255 if alpha else 1.0,
            )
    return colours


def _pair_label(pair: dict) -> str:
    over = f" over {pair['over']}" if "over" in pair else ""
    return f"{pair['fg']} on {pair['bg']}{over} ({pair['role']})"


def _valid_pairs(pairs: list) -> tuple[list[tuple[str, dict]], list[str]]:
    """The declared pairs this guard can check, each with its label, and why it cannot check the others."""
    problems: list[str] = []
    labels: set[str] = set()
    valid: list[tuple[str, dict]] = []
    for index, pair in enumerate(pairs, start=1):
        if not isinstance(pair, dict):
            problems.append(f"  - pair {index} is not an object.")
            continue
        if missing := sorted({"fg", "bg", "role"} - pair.keys()):
            problems.append(f"  - pair {index} has no {', '.join(missing)}.")
            continue
        if unknown := sorted(pair.keys() - UI_PAIR_KEYS):
            problems.append(f"  - pair {index} has unknown keys {unknown}; a pair holds {sorted(UI_PAIR_KEYS)}.")
            continue
        if pair["role"] not in UI_CONTRAST_MINIMUMS:
            roles = sorted(UI_CONTRAST_MINIMUMS)
            problems.append(f"  - pair {index} has role {pair['role']!r}; a role is one of {roles}.")
            continue
        label = _pair_label(pair)
        if label in labels:
            problems.append(f"  - {label} is declared twice.")
            continue
        labels.add(label)
        valid.append((label, pair))
    return valid, problems


def _pair_verdict(pair: dict, values: dict[str, str], colours: dict[str, tuple[float, ...]], label: str) -> str | None:
    """Why ``pair`` cannot be checked in one palette (``"problem: …"``), how it fails, or None when it passes."""
    resolved: dict[str, tuple[float, ...]] = {}
    for key in ("fg", "bg", "over"):
        if key not in pair:  # only "over" is optional; fg and bg were required
            continue
        token = pair[key]
        if not isinstance(token, str) or token not in values:
            return f"problem: {label}: {key} {token!r} is not a custom property declared in {UI_TOKENS_FILE}."
        if token not in colours:
            return (
                f"problem: {label}: {token} is written {values[token]!r}. ARCH-001 writes a colour token "
                "#RRGGBB or #RRGGBBAA, and that is all this guard reads."
            )
        resolved[key] = colours[token]
    background = resolved["bg"]
    if background[3] < 1:
        beneath = resolved.get("over")
        if beneath is None:
            return (
                f"problem: {label}: {pair['bg']} is translucent and has no contrast of its own. Add \"over\", the "
                "opaque token it is painted on."
            )
        if beneath[3] < 1:
            return f"problem: {label}: \"over\" {pair['over']} must be opaque."
        background = _composite(background, beneath)
    elif "over" in pair:
        return f"problem: {label}: \"over\" applies only under a translucent bg, and {pair['bg']} is opaque."
    foreground = resolved["fg"]
    foreground = _composite(foreground, background) if foreground[3] < 1 else foreground[:3]
    ratio = contrast_ratio(foreground, background[:3])
    minimum = UI_CONTRAST_MINIMUMS[pair["role"]]
    if ratio >= minimum:
        return None
    # Floored, never rounded up: a printed 4.50 must not hide a 4.499 that failed.
    shown = math.floor(ratio * 100) / 100
    return f"{shown:.2f}:1, under the {minimum:g}:1 a {pair['role']} pair needs"


def check_ui_token_contrast(root: Path | None = None) -> CheckResult:
    """Every colour pair the screens use meets its WCAG 2.x contrast minimum in every colour palette
    (milestone m003, ARCH-002, ARCH-008(c) and UX-014; the palettes, D283).

    `web/src/lib/tokens.pairs.json` declares the pairs (`fg`, `bg`, `role`, optional `over` and `where`).
    `fg`, `bg` and `over` name `tokens.css` properties written `#RRGGBB` or `#RRGGBBAA`; any other form is
    refused. `role` sets the minimum (`UI_CONTRAST_MINIMUMS`: `text` 4.5:1, `large` and `ui` 3:1), compared
    unrounded. A translucent `fg` is composited over `bg`; a translucent `bg` needs `over`, the opaque token
    beneath it. Every pair is checked in every palette `token_palettes` reads, and a tokens file it cannot
    read palette by palette fails (a theme under an at-rule, a palette short of a colour, a shared colour).
    Why: a palette makes a contrast failure once and ships it on every screen, so pairs are checked at the
    token level, and a palette anyone can switch to clears every pair the default does. No pair is exempt:
    16 of the old palette's 49 failed on 2026-10-03, and the foundation's tokens (TASK-007) fixed them all.
    `root` is for tests.
    Fix: change the token's value in the palette named (never exempt the pair), or declare the pair the
    screen actually uses.
    """
    name = "ui-token-contrast"
    base = root if root is not None else _paths.ROOT
    for rel in (UI_TOKENS_FILE, UI_PAIRS_FILE):
        if not (base / rel).is_file():
            return CheckResult(
                name, False,
                f"{rel} is missing: this guard checks the pairs it declares against the tokens' values "
                "(ARCH-002). Restore it, or teach the guard where the tokens and pairs live now.",
            )
    scopes = token_palettes((base / UI_TOKENS_FILE).read_text(encoding="utf-8"))
    try:
        declared = json.loads((base / UI_PAIRS_FILE).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return CheckResult(name, False, f"{UI_PAIRS_FILE} is not valid JSON: {exc}")
    pairs = declared.get("pairs") if isinstance(declared, dict) else None
    if not isinstance(pairs, list) or not pairs:
        return CheckResult(
            name, False,
            f'{UI_PAIRS_FILE} must be an object whose "pairs" is a non-empty list of '
            '{"fg", "bg", "role"} pairs (see check_ui_token_contrast).',
        )
    checked, problems = _valid_pairs(pairs)
    if extra := sorted(set(declared) - {"about", "pairs"}):
        problems.insert(0, f'  - {UI_PAIRS_FILE} has unknown top-level keys {extra}; it holds "about" and "pairs".')
    unchecked: dict[str, list[str]] = {}  # each problem once, in order, with the palettes it holds in
    failing: dict[str, str] = {}
    held: set[str] = set()
    for palette in scopes.palettes:
        values = scopes.values(palette)
        colours = _hex_colours(values)
        for label, pair in checked:
            verdict = _pair_verdict(pair, values, colours, label)
            if verdict is None:
                continue
            held.add(label)
            if verdict.startswith("problem: "):
                unchecked.setdefault(verdict.removeprefix("problem: "), []).append(palette)
            else:
                failing[f"{label} in {palette}" if palette else label] = verdict
    named = [palette for palette in scopes.palettes if palette]
    for problem, where in unchecked.items():
        only = f" (in {', '.join(where)} only)" if named and len(where) < len(named) else ""
        problems.append(f"  - {problem}{only}")
    offences = [f"  - {label}: {verdict}" for label, verdict in sorted(failing.items())]
    detail = []
    if scopes.problems:
        detail.append(
            f"{UI_TOKENS_FILE} cannot be read palette by palette:\n" + "\n".join(f"  - {p}" for p in scopes.problems)
        )
    if problems:
        detail.append(f"{UI_PAIRS_FILE} declares pairs this guard cannot check:\n" + "\n".join(problems))
    if offences:
        detail.append(
            "A colour pair misses its WCAG 2.x minimum (ARCH-002, ARCH-008(c), UX-014):\n" + "\n".join(offences)
        )
    if detail:
        return CheckResult(name, False, "\n".join(detail))
    where = f" in each of the {len(named)} palettes ({', '.join(named)})" if named else ""
    passing = len([label for label, _ in checked if label not in held])
    return CheckResult(name, True, f"{passing} declared colour pairs meet their WCAG 2.x minimum{where}.")


#: The page's own colours (``check_ui_page_colours``): what paints before the dashboard's stylesheet,
#: or outside it, and so cannot read a token.
UI_INDEX_FILE = "web/index.html"
UI_MANIFEST_FILE = "web/public/manifest.webmanifest"
#: The home-screen icons `app_icons.py` draws on the page colour, which fills each one's corner.
UI_ICON_FILES = ("web/public/icon-192.png", "web/public/icon-512.png", "web/public/apple-touch-icon.png")
_THEME_COLOUR = re.compile(r'<meta name="theme-color" content="([^"]*)"')
_FAVICON = re.compile(r'<link rel="icon" href="([^"]*)"')
_FAVICON_FILL = re.compile(r"fill='%23([0-9A-Fa-f]{6})'")


def _png_corner(data: bytes) -> str | None:
    """The top-left pixel of an 8-bit RGB or RGBA PNG as ``#RRGGBB``; None for any other image.

    Every PNG filter stores a scanline's first pixel as it is on the first scanline (its left, upper
    and upper-left neighbours count as zero), so the corner is read without unfiltering the image.
    """
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    at, header, image = 8, b"", b""
    while at + 8 <= len(data) and data[at + 4:at + 8] != b"IEND":
        length = int.from_bytes(data[at:at + 4], "big")
        kind, body = data[at + 4:at + 8], data[at + 8:at + 8 + length]
        header = body if kind == b"IHDR" else header
        image += body if kind == b"IDAT" else b""
        at += 12 + length
    if len(header) != 13 or header[8] != 8 or header[9] not in (2, 6) or header[12] != 0:
        return None
    try:
        first = zlib.decompressobj().decompress(image, 4)
    except zlib.error:
        return None
    return "#" + first[1:4].hex().upper() if len(first) == 4 else None


def check_ui_page_colours(root: Path | None = None) -> CheckResult:
    """The page's own colours are the default palette's (milestone m003, ARCH-001 and ARCH-008(a); D283).

    What paints before the dashboard's stylesheet loads, or outside the page, cannot read a token:
    `web/index.html`'s theme-color (a phone's status bar) and favicon, the web manifest's background and
    theme colours (an installed app's splash and title bar), and the home-screen icons, read by the page
    colour in their corner. `scripts/images/app_icons.py` writes them all from the default palette's
    `--app-bg`, `--ink-0` and `--accent` (`token_palettes`); `palette.js` moves theme-color to another
    palette at run time.
    Why: palettes are swapped by editing tokens.css alone, and a new default would otherwise leave the
    status bar, the splash, the icons and the favicon in the old one's colours, which no screen review
    shows.
    `root` is for tests.
    Fix: run `python scripts/images/app_icons.py`, which writes them all.
    """
    name = "ui-page-colours"
    base = root if root is not None else _paths.ROOT
    for rel in (UI_TOKENS_FILE, UI_INDEX_FILE, UI_MANIFEST_FILE, *UI_ICON_FILES):
        if not (base / rel).is_file():
            return CheckResult(name, False, f"{rel} is missing: this guard reads the page's colours from it.")
    scopes = token_palettes((base / UI_TOKENS_FILE).read_text(encoding="utf-8"))
    default = scopes.values(next(iter(scopes.palettes)))
    expected = {token: default.get(token, "").upper() for token in ("--app-bg", "--ink-0", "--accent")}
    if not all(_TOKEN_HEX.fullmatch(value) for value in expected.values()):
        return CheckResult(
            name, False,
            f"{UI_TOKENS_FILE}'s default palette writes --app-bg, --ink-0 and --accent as {expected}; the page's "
            "own colours need each as #RRGGBB.",
        )
    page = expected["--app-bg"]
    html = (base / UI_INDEX_FILE).read_text(encoding="utf-8")
    problems: list[str] = []
    theme = _THEME_COLOUR.search(html)
    if theme is None or theme.group(1).upper() != page:
        problems.append(f"{UI_INDEX_FILE}'s theme-color is {theme.group(1) if theme else 'missing'}, not {page}.")
    favicon = _FAVICON.search(html)
    fills = {"#" + fill.upper() for fill in _FAVICON_FILL.findall(favicon.group(1))} if favicon else set()
    if fills != set(expected.values()):
        problems.append(f"{UI_INDEX_FILE}'s favicon is filled {sorted(fills)}, not {sorted(set(expected.values()))}.")
    try:
        manifest = json.loads((base / UI_MANIFEST_FILE).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return CheckResult(name, False, f"{UI_MANIFEST_FILE} is not valid JSON: {exc}")
    for key in ("background_color", "theme_color"):
        if str(manifest.get(key, "")).upper() != page:
            problems.append(f"{UI_MANIFEST_FILE}'s {key} is {manifest.get(key)!r}, not {page}.")
    for rel in UI_ICON_FILES:
        corner = _png_corner((base / rel).read_bytes())
        if corner != page:
            seen = corner or "unreadable (app_icons.py writes an 8-bit RGB PNG)"
            problems.append(f"{rel}'s corner is {seen}, not {page}.")
    if problems:
        return CheckResult(
            name, False,
            "The page's own colours are not the default palette's (run python scripts/images/app_icons.py):\n"
            + "\n".join(f"  - {problem}" for problem in problems),
        )
    return CheckResult(
        name, True, f"theme-color, the favicon, the manifest and the icons wear the default palette's {page}."
    )


#: Byte ceilings (1 KB = 1000 bytes, the stricter reading). The plan lowers them after
#: TASK-005's first measurement; raising one needs the owner.
UI_IMAGE_CEILING_BYTES = 200_000
UI_IMAGE_800_CEILING_BYTES = 120_000
#: Raster images, which must stay under the ceiling anywhere under ``web/``.
UI_RASTER_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif")


def _image_manifest_problems(manifest: Path) -> tuple[int, int, list[str]]:
    """(entries, renditions checked, problems) of the photo manifest."""
    rel = UI_IMAGE_MANIFEST
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return 0, 0, [f"  - {rel} is not readable JSON: {exc}"]
    images = data.get("images") if isinstance(data, dict) else None
    if not isinstance(images, list):
        return 0, 0, [f'  - {rel} must be an object whose "images" is a list (see check_ui_image_budget).']
    folder = manifest.parent.resolve()
    problems: list[str] = []
    ids: set[str | int] = set()
    checked = 0
    for index, image in enumerate(images):
        if not isinstance(image, dict):
            problems.append(f"  - images[{index}] is not an object.")
            continue
        image_id = image.get("id")
        if isinstance(image_id, bool) or not isinstance(image_id, (str, int)) or image_id == "":
            problems.append(f"  - images[{index}] has no id.")
            label = f"images[{index}]"
        else:
            label = f"image {image_id!r}"
            if image_id in ids:
                problems.append(f"  - {label} is listed twice.")
            ids.add(image_id)
        alt = image.get("alt")
        if image.get("decorative") is not True and not (isinstance(alt, str) and alt.strip()):
            problems.append(f'  - {label} has no alt text and is not marked "decorative": true (UX-005).')
        renditions = image.get("renditions")
        if not isinstance(renditions, list) or not renditions:
            problems.append(f"  - {label} lists no renditions.")
            continue
        for rendition in renditions:
            file = rendition.get("file") if isinstance(rendition, dict) else None
            if not isinstance(file, str) or not file:
                problems.append(f"  - {label} has a rendition with no file.")
                continue
            width = rendition.get("width")
            if isinstance(width, bool) or not isinstance(width, int) or width <= 0:
                problems.append(f"  - {label}: {file} has no width in px.")
                continue
            path = (folder / file).resolve()
            if not path.is_relative_to(folder):
                problems.append(f"  - {label}: {file} is outside {UI_IMAGE_MANIFEST.rsplit('/', 1)[0]}/.")
                continue
            if not path.is_file():
                problems.append(f"  - {label}: {file} does not exist.")
                continue
            checked += 1
            size = path.stat().st_size
            ceiling = UI_IMAGE_800_CEILING_BYTES if width == 800 else UI_IMAGE_CEILING_BYTES
            if size > ceiling:
                problems.append(
                    f"  - {label}: {file} ({width} px) is {size:,} bytes, over its {ceiling:,}-byte ceiling."
                )
    return len(images), checked, problems


def check_ui_image_budget(root: Path | None = None, tracked: list[str] | None = None) -> CheckResult:
    """Every photo rendition within its byte ceiling and described, and no heavy image
    under ``web/`` (milestone m003, ARCH-006, ARCH-008(d), ARCH-017 and UX-005).

    Every tracked raster under `web/` (`UI_RASTER_SUFFIXES`) is at most `UI_IMAGE_CEILING_BYTES` (200 KB;
    1 KB = 1000 bytes), listed or not. When `web/src/lib/images/manifest.json` exists, each entry has a unique
    `id` and alt text or `"decorative": true` (UX-005), and each rendition's `file` lies in the manifest's
    folder and is at most 120 KB at width 800 (`UI_IMAGE_800_CEILING_BYTES`) and 200 KB at any width.
    Why: nearly all traffic is phones and the photos ship in the image; a multi-MB master copied into `web/`
    or a grown rendition makes every screen that shows it heavy, and nothing at runtime says so.
    Fix: keep the PNG masters out of the repository and ship renditions (`scripts/images/renditions.py`).
    `root` and `tracked` are for tests.
    """
    name = "ui-image-budget"
    base = root if root is not None else _paths.ROOT
    files, failure = _ui_files(base, tracked)
    if failure is not None:
        return _index_failure(name, failure)
    problems: list[str] = []
    rasters = 0
    for rel in files:
        if not rel.startswith("web/") or not rel.lower().endswith(UI_RASTER_SUFFIXES) or not (base / rel).is_file():
            continue
        rasters += 1
        size = (base / rel).stat().st_size
        if size > UI_IMAGE_CEILING_BYTES:
            problems.append(
                f"  - {rel} is {size:,} bytes, over the {UI_IMAGE_CEILING_BYTES:,}-byte ceiling for any image "
                "under web/. A master stays out of the repository; ship a rendition."
            )
    manifest = base / UI_IMAGE_MANIFEST
    if manifest.is_file():
        entries, checked, manifest_problems = _image_manifest_problems(manifest)
        problems += manifest_problems
        summary = f"{entries} manifest entries described and {checked} renditions within their ceilings"
    else:
        summary = (
            f"no image manifest yet ({UI_IMAGE_MANIFEST}, which scripts/images/renditions.py writes), "
            "so no rendition to check"
        )
    if problems:
        return CheckResult(
            name, False,
            "An image under web/ is over its byte budget or undescribed (ARCH-008(d), UX-005):\n" + "\n".join(problems),
        )
    return CheckResult(
        name, True, f"{rasters} raster images under web/ within {UI_IMAGE_CEILING_BYTES:,} bytes; {summary}.",
    )
