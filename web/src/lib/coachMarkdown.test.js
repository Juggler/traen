import { describe, expect, it } from "vitest";
import { escapeHtml, renderInline, renderMarkdown, safeUrl } from "./coachMarkdown.js";

// The coach's Markdown on the Coach screen (coachMarkdown.js). Invented text throughout.
const md = renderMarkdown;

describe("the coach's Markdown: what it leaves inert", () => {
  it("escapes raw HTML, a script and an event handler, so none of it is markup", () => {
    const html = md('<script>alert(1)</script>\n<img src=x onerror="alert(2)">\n<b>bold?</b>');
    expect(html).not.toMatch(/<(script|img|b)\b/i);
    expect(html).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(html).toContain("&lt;img src=x onerror=&quot;alert(2)&quot;&gt;");
    // Rendered in a document, the only elements are the renderer's own.
    const box = document.createElement("div");
    box.innerHTML = html;
    expect([...box.querySelectorAll("*")].map((e) => e.tagName)).toEqual(["P", "BR", "BR"]);
    expect(box.textContent).toContain("<script>alert(1)</script>");
  });

  it("keeps a javascript:, data: or relative link's words and drops its target", () => {
    for (const target of ["javascript:alert(1)", "JaVaScRiPt:alert(1)", "java\tscript:alert(1)",
      "data:text/html,<b>x</b>", "/api/coach", "//evil.example", "vbscript:x"]) {
      const html = md(`[open](${target})`);
      expect(html).not.toContain("<a");
      expect(html).not.toMatch(/javascript:|data:text/i);
      expect(html).toContain("open");
    }
  });

  it("opens an http or https link in a new tab, with no opener and no referrer", () => {
    expect(md("[the study](https://example.org/a?b=1&c=2)")).toBe(
      '<p><a href="https://example.org/a?b=1&amp;c=2" target="_blank" rel="noopener noreferrer">the study</a></p>');
    expect(safeUrl("http://example.org")).toBe("http://example.org/");
    expect(safeUrl("ftp://example.org")).toBeNull();
  });

  it("cannot break out of an attribute", () => {
    const html = md('[x](https://example.org/"onmouseover="alert(1))');
    const box = document.createElement("div");
    box.innerHTML = html;
    const a = box.querySelector("a");
    expect(a.getAttributeNames().sort()).toEqual(["href", "rel", "target"]);
  });

  it("escapes code, inline and fenced", () => {
    expect(renderInline("use `<div>` here")).toBe("use <code>&lt;div&gt;</code> here");
    expect(md("```html\n<p onclick=\"x\">hi</p>\n```")).toBe(
      '<pre data-lang="html"><code>&lt;p onclick=&quot;x&quot;&gt;hi&lt;/p&gt;</code></pre>');
  });

  it("escapes every character that opens markup", () => {
    expect(escapeHtml(`<a href="x">'&'</a>`)).toBe("&lt;a href=&quot;x&quot;&gt;&#39;&amp;&#39;&lt;/a&gt;");
  });
});

describe("the coach's Markdown: blocks", () => {
  it("sets paragraphs apart and keeps a single line break", () => {
    expect(md("Mon: easy\nTue: rest\n\nThat is the week.")).toBe("<p>Mon: easy<br>Tue: rest</p><p>That is the week.</p>");
  });

  it("sets a heading one level under the screen's own", () => {
    expect(md("# Week 3\n## Key session\n#### Note")).toBe("<h3>Week 3</h3><h4>Key session</h4><h6>Note</h6>");
    expect(md("#hashtag")).toBe("<p>#hashtag</p>");
  });

  it("reads unordered and ordered lists, with one nested level", () => {
    expect(md("- swim\n- bike\n  - long ride\n  - hills\n- run")).toBe(
      "<ul><li>swim</li><li>bike<ul><li>long ride</li><li>hills</li></ul></li><li>run</li></ul>");
    expect(md("1. warm up\n2. 3 × 8 min\n3. cool down")).toBe(
      "<ol><li>warm up</li><li>3 × 8 min</li><li>cool down</li></ol>");
    expect(md("3. third\n4. fourth")).toBe('<ol start="3"><li>third</li><li>fourth</li></ol>');
  });

  it("sets a deeper item in the nested list rather than a third level", () => {
    expect(md("- a\n  - b\n    - c")).toBe("<ul><li>a<ul><li>b</li><li>c</li></ul></li></ul>");
  });

  it("keeps a list through the blank lines between its items, and ends it at a paragraph", () => {
    expect(md("- one\n\n- two\n\nAfter the list.")).toBe("<ul><li>one</li><li>two</li></ul><p>After the list.</p>");
  });

  it("continues an item on its next lines", () => {
    expect(md("- a long item\n  that wraps\n- next")).toBe("<ul><li>a long item<br>that wraps</li><li>next</li></ul>");
  });

  it("starts a list right under a paragraph", () => {
    expect(md("This week:\n- swim\n- run")).toBe("<p>This week:</p><ul><li>swim</li><li>run</li></ul>");
  });

  it("reads a table, its alignment and its inline marks", () => {
    const html = md("| Day | Session | TSS |\n|:--|---|--:|\n| Mon | **Easy** run | 40 |\n| Tue | Rest |  |");
    expect(html).toBe('<div class="table"><table><thead><tr><th style="text-align:left">Day</th><th>Session</th>'
      + '<th style="text-align:right">TSS</th></tr></thead><tbody><tr><td style="text-align:left">Mon</td>'
      + '<td><strong>Easy</strong> run</td><td style="text-align:right">40</td></tr><tr><td style="text-align:left">Tue</td>'
      + '<td>Rest</td><td style="text-align:right"></td></tr></tbody></table></div>');
  });

  it("keeps a pipe inside code or escaped in its cell", () => {
    expect(md("| a | b |\n|---|---|\n| `x|y` | 1 \\| 2 |")).toContain("<td><code>x|y</code></td><td>1 | 2</td>");
  });

  it("reads a blockquote and a rule", () => {
    expect(md("> Listen to the legs.\n> Then decide.\n\n---\n\nNext.")).toBe(
      "<blockquote><p>Listen to the legs.<br>Then decide.</p></blockquote><hr><p>Next.</p>");
  });

  it("reads a fenced code block and keeps its lines", () => {
    expect(md("~~~\nline 1\n  line 2\n~~~")).toBe("<pre><code>line 1\n  line 2</code></pre>");
  });
});

describe("the coach's Markdown: inline marks", () => {
  it("reads bold, italic, both and struck text", () => {
    expect(renderInline("**hard** and *easy* and ***both*** and ~~gone~~")).toBe(
      "<strong>hard</strong> and <em>easy</em> and <strong><em>both</em></strong> and <del>gone</del>");
    expect(renderInline("__bold__ _it_")).toBe("<strong>bold</strong> <em>it</em>");
    expect(renderInline("**bold with *italic* inside**")).toBe("<strong>bold with <em>italic</em> inside</strong>");
  });

  it("leaves arithmetic, snake_case and a lone mark as text", () => {
    expect(renderInline("5 * 3 * 2")).toBe("5 * 3 * 2");
    expect(renderInline("zone_two_minutes")).toBe("zone_two_minutes");
    expect(renderInline("a ** b")).toBe("a ** b");
    expect(renderInline("\\*not italic\\*")).toBe("*not italic*");
  });

  it("links a bare address without the punctuation that ends its sentence", () => {
    expect(renderInline("See https://example.org/x, then (https://example.org/y).")).toBe(
      'See <a href="https://example.org/x" target="_blank" rel="noopener noreferrer">https://example.org/x</a>, then '
      + '(<a href="https://example.org/y" target="_blank" rel="noopener noreferrer">https://example.org/y</a>).');
    expect(renderInline("<https://example.org>")).toBe(
      '<a href="https://example.org/" target="_blank" rel="noopener noreferrer">https://example.org</a>');
  });
});

describe("the coach's Markdown while it streams", () => {
  it("draws an unclosed fence as a code block to the end", () => {
    expect(md("Try this:\n```\n4 × 5 min")).toBe("<p>Try this:</p><pre><code>4 × 5 min</code></pre>");
  });

  it("shows an unpaired mark as text until its pair arrives", () => {
    expect(md("This is **impor")).toBe("<p>This is **impor</p>");
    expect(md("This is **important**")).toBe("<p>This is <strong>important</strong></p>");
  });

  it("holds a table's header row as a paragraph until its delimiter row comes", () => {
    expect(md("| Day | Session |")).toBe("<p>| Day | Session |</p>");
    expect(md("| Day | Session |\n|---|---|")).toContain("<table>");
  });

  it("renders any text without throwing", () => {
    for (const text of ["", "*", "**", "[", "[a](", "```", "|", "- ", "1.", "> ", "\\", "`", "<", "~~", "_"]) {
      expect(() => md(text)).not.toThrow();
    }
    expect(md(null)).toBe("");
  });

  it("draws a nested item that has only its marker so far", () => {
    // The line under an item is a bare "-" whenever a delta ends right after it.
    expect(md("- a\n  -")).toBe("<ul><li>a<ul><li></li></ul></li></ul>");
    expect(() => md("1. a\n   -")).not.toThrow();
  });
});
