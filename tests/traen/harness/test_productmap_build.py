"""`python -m scripts.productmap`: the CLI's exit codes, the viewer build and its Markdown subset.

`check` exits 1 on an error and 0 on warnings alone, ending with one summary line. `build` refuses
on an error, and otherwise writes one self-contained `map.html`: no external script, style, font or
fetch, the data as an escaped JSON bundle, byte-equal across two builds.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from scripts.productmap import schema
from scripts.productmap.__main__ import main
from scripts.productmap.build import render_inline, render_markdown

ROOT = Path(__file__).resolve().parents[3]
WIKI = "wiki/product"


def _plant(tree: Path, folder: str, text: str) -> None:
    path = tree / WIKI / folder / "README.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _page(summary: str = "Does one thing.", body: str = "Body.", sections: str = "") -> str:
    return f"---\nsummary: {summary!r}\nintent: active\nbuilt: done\n---\n\n# A page\n\n{body}\n{sections}"


def _bundle(html: str) -> schema.Bundle:
    match = re.search(r'<script type="application/json" id="map-data">(.*?)</script>', html, re.S)
    assert match, "no data bundle in map.html"
    return schema.Bundle.model_validate(json.loads(match.group(1)))


# ── check ───────────────────────────────────────────────────────────────────────────────────


def test_check_exits_0_on_the_real_tree_with_one_summary_line(capsys):
    assert main(["check"]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert out[-1].startswith("product map: ") and sum(line.startswith("product map: ") for line in out) == 1


def test_check_exits_1_on_an_error_and_0_on_a_warning(scratch_tree, capsys):
    _plant(scratch_tree, "data/x", _page(sections="\n## Works when\n\n- AC-1: WHEN a THEN b.\n"
                                                  "  verified: no-such-check\n"))
    assert main(["check", "--root", str(scratch_tree)]) == 0
    out = capsys.readouterr().out
    assert "WARNING" in out and "1 warning" in out.splitlines()[-1]
    _plant(scratch_tree, "data/x", _page(summary="s" * (schema.SUMMARY_CAP_CHARS + 1)))
    assert main(["check", "--root", str(scratch_tree)]) == 1
    out = capsys.readouterr().out
    assert "ERROR wiki/product/data/x/README.md (summary)" in out and "1 error" in out.splitlines()[-1]


# ── build ───────────────────────────────────────────────────────────────────────────────────


def test_build_is_deterministic_small_and_self_contained(tmp_path):
    # A three-page fixture tree, never the real one: a pytest test on the real tree is broken by a
    # wiki-only PR whose own gate runs the guards tier only (2026-11-16: the real tree outgrew a
    # 300 KB cap here and turned main red). The budget below is the viewer's own weight; the real
    # tree's size has no cap until the owner sets one, and then it belongs in the `product-map` guard.
    root = tmp_path / "tree"
    for folder in ("", "data", "data/x"):
        _plant(root, folder, _page())
    first, second = tmp_path / "a" / "map.html", tmp_path / "b" / "map.html"
    assert main(["build", "--root", str(root), "--out", str(first)]) == 0
    assert main(["build", "--root", str(root), "--out", str(second)]) == 0
    data = first.read_bytes()
    assert data == second.read_bytes(), "two builds differ"
    assert len(data) < 100_000, f"the viewer alone is {len(data):,} bytes"
    assert b"\r" not in data
    html = data.decode("utf-8")
    # The shell: everything but the data bundle, whose page prose may name anything.
    shell = re.sub(r'(<script type="application/json" id="map-data">).*?(</script>)', r"\1\2", html, flags=re.S)
    for needle in ("<script src", "<link", "fetch(", "XMLHttpRequest", "@import", "url(", " src=", "WebSocket",
                   "sendBeacon", "EventSource"):
        assert needle not in shell, needle
    assert html.count("<script") == 2 and html.count("</script>") == 2
    assert "default-src 'none'" in shell  # the page itself refuses any load
    assert 'performance.mark("map-start")' in shell and '"map-first-render", "map-start"' in shell
    bundle = _bundle(html)
    assert bundle.root == "product"
    assert bundle.pages["product"].children == ["data"] and bundle.pages["data"].children == ["x"]


def test_build_refuses_on_an_error(scratch_tree, tmp_path, capsys):
    _plant(scratch_tree, "data/x", _page(body="b" * 2000))
    out = tmp_path / "map.html"
    assert main(["build", "--root", str(scratch_tree), "--out", str(out)]) == 1
    assert not out.exists()
    assert "refusing to build" in capsys.readouterr().out


def test_the_bundle_escapes_html_and_closing_tags(scratch_tree, tmp_path):
    _plant(scratch_tree, "data/x", _page(
        summary="Ends </script> here", body="A <b>bold</b> claim </script><script>alert(1)</script> & more."))
    out = tmp_path / "map.html"
    assert main(["build", "--root", str(scratch_tree), "--out", str(out)]) == 0
    html = out.read_text(encoding="utf-8")
    assert html.count("</script>") == 2 and "alert(1)</script>" not in html
    page = _bundle(html).pages["x"]
    assert page.summary == "Ends </script> here"  # the JSON keeps the text; the viewer sets it as text
    assert "&lt;b&gt;bold&lt;/b&gt;" in page.body_html and "<b>" not in page.body_html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page.body_html and "&amp; more" in page.body_html


def test_links_become_page_hashes_or_file_paths(scratch_tree, tmp_path):
    _plant(scratch_tree, "data/x", _page(body="See [Data](../README.md), [the purpose](../../../purpose.md#problem) "
                                              "and [a site](https://example.org/a?b=1&c=2)."))
    out = scratch_tree / WIKI / "_build" / "map.html"
    assert main(["build", "--root", str(scratch_tree), "--out", str(out)]) == 0
    body = _bundle(out.read_text(encoding="utf-8")).pages["x"].body_html
    assert '<a href="#data">Data</a>' in body
    assert '<a href="../../purpose.md#problem">the purpose</a>' in body
    assert '<a href="https://example.org/a?b=1&amp;c=2">a site</a>' in body


def test_the_bundle_derives_needed_by(scratch_tree, tmp_path):
    """Links are declared one way; the viewer gets the other way, derived (E-A30)."""
    front = "---\nsummary: S.\nintent: active\nbuilt: done\n{}---\n\n# T\n\nBody.\n"
    _plant(scratch_tree, "data/zz-a", front.format(""))
    _plant(scratch_tree, "data/zz-b", front.format("depends_on: [zz-a]\n"))
    _plant(scratch_tree, "data/zz-c", front.format("depends_on: [zz-a, zz-b]\n"))
    out = tmp_path / "map.html"
    assert main(["build", "--root", str(scratch_tree), "--out", str(out)]) == 0
    bundle = _bundle(out.read_text(encoding="utf-8"))
    assert bundle.pages["zz-a"].needed_by == ["zz-b", "zz-c"] and bundle.pages["zz-b"].needed_by == ["zz-c"]
    assert bundle.pages["zz-c"].depends_on == ["zz-a", "zz-b"] and bundle.pages["zz-c"].needed_by == []


# ── the Markdown subset ─────────────────────────────────────────────────────────────────────


def _no_links(target: str) -> str | None:
    return None


def test_inline_markdown():
    assert render_inline("a *b* **c** _d_ `e < f`", _no_links) == (
        "a <em>b</em> <strong>c</strong> <em>d</em> <code>e &lt; f</code>")
    assert render_inline("snake_case_word stays", _no_links) == "snake_case_word stays"
    assert render_inline("[x](javascript:alert)", lambda t: None) == "x"
    assert render_inline("[x](#data)", lambda t: "#data") == '<a href="#data">x</a>'
    assert render_inline('[x](a"b)', lambda t: t) == '<a href="a&quot;b">x</a>'


def test_block_markdown():
    text = "One line\nwrapped.\n\n- first\n  continued\n- second\n\n1. one\n2. two\n\nLast."
    assert render_markdown(text, _no_links) == (
        "<p>One line wrapped.</p><ul><li>first continued</li><li>second</li></ul>"
        "<ol><li>one</li><li>two</li></ol><p>Last.</p>"
    )
    assert render_markdown("<img src=x onerror=alert(1)>", _no_links) == (
        "<p>&lt;img src=x onerror=alert(1)&gt;</p>")
