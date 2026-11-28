"""`build`: the product map as one self-contained HTML file, refused while `check` finds an error.

The viewer's CSS and JavaScript (`viewer/`) are inlined into `viewer/template.html` with the map as a
JSON bundle (`schema.Bundle`) in `<script type="application/json">`, every `<` written `\\u003c` so no
text can close the element. Page text reaches the bundle as HTML rendered here from a small Markdown
subset (paragraphs, lists, links, emphasis, inline code) after escaping everything, so the viewer
inserts only markup this module wrote. Nothing in the output loads anything: no external script,
style, font or fetch, and a Content-Security-Policy of `default-src 'none'` to hold it. The output is
deterministic: sorted, no timestamps, LF, so two builds are byte-equal.

A link to another page's README becomes that page's `#id`; a link to any other file becomes a path
relative to the output file, so it opens beside the checkout.
"""

from __future__ import annotations

import html
import json
import os
import re
from collections import defaultdict
from collections.abc import Callable, Collection
from pathlib import Path
from urllib.parse import unquote

from scripts.productmap import schema
from scripts.productmap.check import load_map
from scripts.productmap.schema import Bundle, BundleCriterion, BundlePage, MapReport, RefState

VIEWER = Path(__file__).resolve().parent / "viewer"

LinkResolver = Callable[[str], "str | None"]

_INLINE = re.compile(r"`(?P<code>[^`\n]+)`|\[(?P<label>[^\]]+)\]\((?P<href>[^)\s]+)\)")
_STRONG = re.compile(r"\*\*(?=\S)(?P<t>.+?)(?<=\S)\*\*")
_EM_STAR = re.compile(r"(?<![\w*])\*(?=[^\s*])(?P<t>.+?)(?<=[^\s*])\*(?![\w*])")
_EM_UNDERSCORE = re.compile(r"(?<!\w)_(?=\S)(?P<t>.+?)(?<=\S)_(?!\w)")
_LIST_ITEM = re.compile(r"^(?:(?P<bullet>[-*])|(?P<number>\d+)\.)\s+(?P<text>.*)$")
_SAFE_SCHEME = re.compile(r"^(?:https?|mailto):", re.IGNORECASE)
_ANY_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


def _emphasis(escaped: str) -> str:
    text = _STRONG.sub(r"<strong>\g<t></strong>", escaped)
    text = _EM_STAR.sub(r"<em>\g<t></em>", text)
    return _EM_UNDERSCORE.sub(r"<em>\g<t></em>", text)


def render_inline(text: str, link: LinkResolver) -> str:
    """One line of the subset: inline code, links (via `link`, None drops the link), emphasis; all escaped."""
    out: list[str] = []
    pos = 0
    for match in _INLINE.finditer(text):
        out.append(_emphasis(html.escape(text[pos:match.start()], quote=False)))
        if match["code"] is not None:
            out.append(f"<code>{html.escape(match['code'], quote=False)}</code>")
        else:
            label = _emphasis(html.escape(match["label"], quote=False))
            href = link(match["href"])
            out.append(f'<a href="{html.escape(href, quote=True)}">{label}</a>' if href else label)
        pos = match.end()
    out.append(_emphasis(html.escape(text[pos:], quote=False)))
    return "".join(out)


def render_markdown(text: str, link: LinkResolver) -> str:
    """Paragraphs and bullet or numbered lists, each line through `render_inline`."""
    out: list[str] = []
    paragraph: list[str] = []
    items: list[str] = []
    ordered = False

    def flush() -> None:
        nonlocal ordered
        if paragraph:
            out.append(f"<p>{render_inline(' '.join(paragraph), link)}</p>")
            paragraph.clear()
        if items:
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{render_inline(item, link)}</li>" for item in items) + f"</{tag}>")
            items.clear()

    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            flush()
            continue
        if item := _LIST_ITEM.match(line):
            is_ordered = item["number"] is not None
            if paragraph or (items and is_ordered != ordered):
                flush()
            ordered = is_ordered
            items.append(item["text"].strip())
        elif items and raw[:1] in (" ", "\t"):
            items[-1] += " " + line
        else:
            if items:
                flush()
            paragraph.append(line)
    flush()
    return "".join(out)


def _link_resolver(page: schema.Page, root: Path, folders: dict[Path, str], out_dir: Path) -> LinkResolver:
    page_dir = (root / page.file).parent

    def link(target: str) -> str | None:
        if _SAFE_SCHEME.match(target):
            return target
        if _ANY_SCHEME.match(target):
            return None  # javascript:, data: and the rest never become a link
        if target.startswith("#"):
            return target
        path_part, _, fragment = target.partition("#")
        path_part = unquote(path_part.split("?", 1)[0])
        base = root if path_part.startswith("/") else page_dir
        path = Path(os.path.normpath(base / path_part.lstrip("/")))
        folder = path.parent if path.name == schema.PAGE_FILE else path
        if folder in folders:
            return "#" + folders[folder]
        try:
            relative = os.path.relpath(path, out_dir).replace(os.sep, "/")
        except ValueError:  # another drive: nothing relative reaches it
            return None
        return relative + (f"#{fragment}" if fragment else "")

    return link


def make_bundle(report: MapReport, root: Path, out: Path) -> Bundle:
    """The viewer's data. Call only on a report without errors (IDs are then unique)."""
    root = Path(os.path.abspath(root))
    out_dir = Path(os.path.abspath(out)).parent
    folders = {(root / page.file).parent: page.id for page in report.pages}
    needed_by: dict[str, list[str]] = defaultdict(list)
    for page in report.pages:
        for target in page.depends_on:
            needed_by[target].append(page.id)

    pages: dict[str, BundlePage] = {}
    for page in report.pages:
        link = _link_resolver(page, root, folders, out_dir)
        pages[page.id] = BundlePage(
            id=page.id, title=page.title, summary=page.summary, file=page.file,
            parent=page.parent, children=page.children, intent=page.intent, built=page.built,
            verification=report.verification.get(page.id),
            body_html=render_markdown(page.body, link),
            questions_html=[render_inline(q, link) for q in page.questions],
            criteria=[
                BundleCriterion(
                    id=c.id, html=render_inline(c.text, link),
                    refs=[RefState(ref=r, resolved=report.refs.get(r, False)) for r in c.refs],
                    verified=bool(c.refs) and all(report.refs.get(r, False) for r in c.refs),
                )
                for c in page.criteria
            ],
            criteria_note_html=render_markdown(page.criteria_note, link),
            depends_on=page.depends_on, needed_by=sorted(needed_by.get(page.id, [])),
        )
    root_id = next(page.id for page in report.pages if page.parent is None)
    return Bundle(root=root_id, pages=pages)


def render_html(bundle: Bundle) -> str:
    """The template with the CSS, the script and the JSON bundle inlined."""
    data = json.dumps(bundle.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    data = data.replace("<", "\\u003c")
    template = (VIEWER / "template.html").read_text(encoding="utf-8")
    css = (VIEWER / "viewer.css").read_text(encoding="utf-8").strip()
    script = (VIEWER / "viewer.js").read_text(encoding="utf-8").strip()
    return template.replace("/*__CSS__*/", css).replace("/*__JS__*/", script).replace("__MAP_DATA__", data)


def build_map(root: Path, tree: Path, check_ids: Collection[str], out: Path) -> MapReport:
    """Check the wiki and, when it has no error, write `out`; the report says which happened."""
    report = load_map(root, tree, check_ids)
    if report.errors:
        return report
    page = render_html(make_bundle(report, root, out))
    out = Path(os.path.abspath(out))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(page.encode("utf-8"))
    return report
