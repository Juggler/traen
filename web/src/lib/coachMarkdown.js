// The coach's Markdown as HTML, for the Coach screen's messages (`CoachMarkdown.svelte` sets it with
// {@html}). Written here rather than taken from a package, so what the screen draws is exactly this
// file's: every character of the source is escaped before it is placed, and the only markup in the
// output is the markup below. Raw HTML in the source is text (`<script>` reads "<script>"), and a link
// is a link only when it points at http or https (a `javascript:` or `data:` URL keeps its words and
// loses its target).
//
// What it reads, the subset a coach writes in a chat: paragraphs, where one line break is a line break
// (a coach writes "Mon: easy\nTue: rest" meaning two lines); headings; bold, italic and struck text;
// inline code and fenced code blocks; ordered and unordered lists, with one level of nesting (a deeper
// item joins the nested list); tables; blockquotes; rules; links and bare http(s) addresses.
//
// It reads a message as it streams in, so the unfinished end of one never breaks what came before it:
// an open fence is a code block to the end, a lone `**` is two asterisks until its pair arrives, and a
// table's header row is a paragraph until its delimiter row comes. A heading is set one level under the
// screen's own (h3 for `#`, down to h6), so a message never outranks the page.

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

/** Text as HTML text or an attribute's value: every character that could open markup, escaped. */
export function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => ESCAPES[c]);
}

/** The URL a link may point at: an absolute http or https address, normalised, else null. */
export function safeUrl(raw) {
  const text = String(raw ?? "").trim().replace(/^<(.*)>$/, "$1");
  if (!/^https?:\/\//i.test(text)) return null;
  try {
    const url = new URL(text);
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
}

const PUNCTUATION = /[!"#$%&'()*+,\-./:;<=>?@[\\\]^_`{|}~]/;
const SPACE = /\s/;
const WORD = /[\p{L}\p{N}]/u;

function link(href, inner) {
  return `<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer">${inner}</a>`;
}

/** The end of an emphasis opened at `from` by `mark`, or -1: a closing run with no space before it. */
function closing(text, mark, from) {
  for (let j = text.indexOf(mark, from); j !== -1; j = text.indexOf(mark, j + 1)) {
    if (j === from || SPACE.test(text[j - 1])) continue;
    // A single mark is not half of a double one ("*a **b** c*" closes at the last).
    if (mark.length === 1 && (text[j + 1] === mark || text[j - 1] === mark)) continue;
    // An underscore closes only at a word's end, so snake_case stays one word.
    if (mark[0] === "_" && WORD.test(text[j + mark.length] ?? "")) continue;
    return j;
  }
  return -1;
}

/** The `[text](url)` link starting at `at`: its text, its URL and where it ends, or null. */
function readLink(text, at) {
  let depth = 0;
  let close = -1;
  for (let j = at; j < text.length; j++) {
    if (text[j] === "\\") { j += 1; continue; }
    if (text[j] === "[") depth += 1;
    else if (text[j] === "]" && --depth === 0) { close = j; break; }
  }
  if (close === -1 || text[close + 1] !== "(") return null;
  let parens = 0;
  for (let j = close + 2; j < text.length; j++) {
    if (text[j] === "(") parens += 1;
    else if (text[j] === ")") {
      if (parens === 0) {
        const target = text.slice(close + 2, j).trim().replace(/\s+("[^"]*"|'[^']*')$/, "");
        return { label: text.slice(at + 1, close), target, end: j + 1 };
      }
      parens -= 1;
    } else if (text[j] === "\n") return null;
  }
  return null;
}

/** A bare http(s) address at `at`, without the punctuation that ends a sentence, or null. */
function readBareUrl(text, at) {
  const match = /^https?:\/\/[^\s<>"'`]+/i.exec(text.slice(at));
  if (!match) return null;
  let url = match[0];
  for (;;) {
    const last = url[url.length - 1];
    if (/[.,:;!?'"*_~\]]/.test(last)) url = url.slice(0, -1);
    else if (last === ")" && (url.match(/\(/g)?.length ?? 0) < (url.match(/\)/g)?.length ?? 0)) url = url.slice(0, -1);
    else break;
  }
  return url.length > "https://".length ? url : null;
}

/** One line or one cell of inline Markdown as HTML. `depth` bounds the nesting a hostile text could pile up. */
export function renderInline(text, depth = 0) {
  let out = "";
  let i = 0;
  while (i < text.length) {
    const c = text[i];
    if (c === "\\" && PUNCTUATION.test(text[i + 1] ?? "")) {
      out += escapeHtml(text[i + 1]);
      i += 2;
      continue;
    }
    if (c === "\n") {
      out += "<br>";
      i += 1;
      continue;
    }
    if (c === "`") {
      let run = 1;
      while (text[i + run] === "`") run += 1;
      const fence = "`".repeat(run);
      let end = text.indexOf(fence, i + run);
      while (end !== -1 && text[end + run] === "`") end = text.indexOf(fence, end + run + 1);
      if (end === -1) {
        out += escapeHtml(fence);
        i += run;
        continue;
      }
      let code = text.slice(i + run, end).replace(/\n/g, " ");
      if (/^ .*[^ ].* $/.test(code)) code = code.slice(1, -1);
      out += `<code>${escapeHtml(code)}</code>`;
      i = end + run;
      continue;
    }
    if ((c === "*" || c === "_" || c === "~") && depth < 8) {
      let run = 1;
      while (text[i + run] === c && run < 3) run += 1;
      const opensWord = !SPACE.test(text[i + run] ?? " ") && !(c === "_" && WORD.test(text[i - 1] ?? ""));
      if (opensWord && !(c === "~" && run < 2)) {
        // The widest emphasis that closes: *** is bold and italic, ** bold, * italic, ~~ struck.
        for (let width = c === "~" ? 2 : run; width >= (c === "~" ? 2 : 1); width -= 1) {
          const mark = c.repeat(width);
          const end = closing(text, mark, i + width);
          if (end === -1) continue;
          const inner = renderInline(text.slice(i + width, end), depth + 1);
          const html = c === "~" ? `<del>${inner}</del>`
            : width === 3 ? `<strong><em>${inner}</em></strong>`
            : width === 2 ? `<strong>${inner}</strong>`
            : `<em>${inner}</em>`;
          out += escapeHtml(c.repeat(run - width)) + html;
          i = end + width;
          break;
        }
        if (text[i] === c) {
          // Nothing closed it: the marks are text.
          out += escapeHtml(c.repeat(run));
          i += run;
        }
        continue;
      }
      out += escapeHtml(c.repeat(run));
      i += run;
      continue;
    }
    if (c === "[" && depth < 8) {
      const found = readLink(text, i);
      if (found) {
        const href = safeUrl(found.target);
        const label = renderInline(found.label, depth + 1);
        out += href ? link(href, label) : label;
        i = found.end;
        continue;
      }
    }
    if (c === "<") {
      const auto = /^<(https?:\/\/[^\s<>]+)>/i.exec(text.slice(i));
      const href = auto && safeUrl(auto[1]);
      if (href) {
        out += link(href, escapeHtml(auto[1]));
        i += auto[0].length;
        continue;
      }
    }
    if ((c === "h" || c === "H") && !WORD.test(text[i - 1] ?? "")) {
      const bare = readBareUrl(text, i);
      const href = bare && safeUrl(bare);
      if (href) {
        out += link(href, escapeHtml(bare));
        i += bare.length;
        continue;
      }
    }
    out += escapeHtml(c);
    i += 1;
  }
  return out;
}

const FENCE = /^ {0,3}(`{3,}|~{3,})\s*([\w+#.-]*)/;
const HEADING = /^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$/;
const RULE = /^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$/;
const QUOTE = /^ {0,3}> ?/;
const ITEM = /^( *)([-*+]|\d{1,9}[.)])[ \t]+(.*)$/;
const EMPTY_ITEM = /^( *)([-*+]|\d{1,9}[.)])[ \t]*$/;
const DELIMITER_ROW = /^ *\|? *:?-+:? *(?:\| *:?-+:? *)*\|? *$/;
const blank = (line) => line.trim() === "";

/** A table row's cells: split on each `|` outside a code span and not escaped, outer pipes dropped. */
function cells(line) {
  const row = line.trim().replace(/^\|/, "").replace(/(?<!\\)\|$/, "");
  const out = [];
  let cell = "";
  let code = false;
  for (let i = 0; i < row.length; i++) {
    const c = row[i];
    if (c === "\\" && row[i + 1] === "|") { cell += "|"; i += 1; continue; }
    if (c === "`") code = !code;
    if (c === "|" && !code) { out.push(cell.trim()); cell = ""; continue; }
    cell += c;
  }
  out.push(cell.trim());
  return out;
}

/** Whether line `i` opens a table: a row with a pipe, then a delimiter row of as many columns. */
function opensTable(lines, i) {
  const head = lines[i];
  const next = lines[i + 1];
  if (!head?.includes("|") || next === undefined || !DELIMITER_ROW.test(next) || !next.includes("-")) return false;
  return cells(next).length === cells(head).length || (next.includes("|") && cells(head).length > 1);
}

/** Whether a line starts a block of its own, and so ends the paragraph above it. */
function opensBlock(lines, i) {
  const line = lines[i];
  return FENCE.test(line) || HEADING.test(line) || RULE.test(line) || QUOTE.test(line) || ITEM.test(line)
    || opensTable(lines, i);
}

function renderTable(lines, i) {
  const head = cells(lines[i]);
  const align = cells(lines[i + 1]).map((d) => (d.startsWith(":") && d.endsWith(":") ? "center"
    : d.endsWith(":") ? "right" : d.startsWith(":") ? "left" : null));
  const cell = (tag, text, col) => {
    const a = align[col];
    return `<${tag}${a ? ` style="text-align:${a}"` : ""}>${renderInline(text)}</${tag}>`;
  };
  let html = `<div class="table"><table><thead><tr>${head.map((t, col) => cell("th", t, col)).join("")}</tr></thead>`;
  let j = i + 2;
  const rows = [];
  while (j < lines.length && !blank(lines[j]) && lines[j].includes("|")) {
    const row = cells(lines[j]);
    rows.push(`<tr>${head.map((_, col) => cell("td", row[col] ?? "", col)).join("")}</tr>`);
    j += 1;
  }
  if (rows.length) html += `<tbody>${rows.join("")}</tbody>`;
  return { html: `${html}</table></div>`, next: j };
}

/** A list from line `i`: its items, each with the lines that continue it, and one nested level. */
function renderList(lines, i, nested = false) {
  // An item still being written ("-" alone, mid-stream) opens a list as well as one with words.
  const first = ITEM.exec(lines[i]) ?? EMPTY_ITEM.exec(lines[i]);
  const indent = first[1].length;
  const ordered = /\d/.test(first[2]);
  const start = ordered ? parseInt(first[2], 10) : 1;
  const items = [];
  let j = i;
  while (j < lines.length) {
    const line = lines[j];
    const item = ITEM.exec(line) ?? EMPTY_ITEM.exec(line);
    if (item && item[1].length < indent) break; // the parent list's next item
    if (item && item[1].length <= indent + 1 && /\d/.test(item[2]) === ordered) {
      items.push({ text: [item[3] ?? ""], children: "" });
      j += 1;
      continue;
    }
    if (item && item[1].length <= indent + 1) break; // a list of the other kind starts here
    if (blank(line)) {
      // A blank line between two items of this list keeps it going; anything else ends it.
      let k = j + 1;
      while (k < lines.length && blank(lines[k])) k += 1;
      const after = lines[k] !== undefined ? ITEM.exec(lines[k]) : null;
      if (after && after[1].length >= indent && (after[1].length > indent + 1 || /\d/.test(after[2]) === ordered)) {
        j = k;
        continue;
      }
      break;
    }
    const current = items[items.length - 1];
    if (item && !nested) {
      const sub = renderList(lines, j, true);
      current.children += sub.html;
      j = sub.next;
      continue;
    }
    if (item) {
      // A third level joins the nested list as an item of its own.
      items.push({ text: [item[3] ?? ""], children: "" });
      j += 1;
      continue;
    }
    if (current.children || opensBlock(lines, j) && !/^\s/.test(line)) break;
    current.text.push(line.trim());
    j += 1;
  }
  const tag = ordered ? "ol" : "ul";
  const open = ordered && start !== 1 ? `<ol start="${start}">` : `<${tag}>`;
  const body = items.map((it) => `<li>${renderInline(it.text.join("\n").trim())}${it.children}</li>`).join("");
  return { html: `${open}${body}</${tag}>`, next: j };
}

function renderBlocks(lines, depth) {
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (blank(line)) { i += 1; continue; }
    const fence = FENCE.exec(line);
    if (fence) {
      const mark = fence[1];
      const body = [];
      let j = i + 1;
      while (j < lines.length && !new RegExp(`^ {0,3}${mark[0]}{${mark.length},}\\s*$`).test(lines[j])) {
        body.push(lines[j]);
        j += 1;
      }
      const lang = fence[2] ? ` data-lang="${escapeHtml(fence[2])}"` : "";
      out.push(`<pre${lang}><code>${escapeHtml(body.join("\n"))}</code></pre>`);
      i = j + 1;
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading) {
      const level = Math.min(6, heading[1].length + 2);
      out.push(`<h${level}>${renderInline(heading[2] ?? "")}</h${level}>`);
      i += 1;
      continue;
    }
    if (RULE.test(line)) {
      out.push("<hr>");
      i += 1;
      continue;
    }
    if (QUOTE.test(line)) {
      const inner = [];
      let j = i;
      while (j < lines.length && !blank(lines[j]) && (QUOTE.test(lines[j]) || !opensBlock(lines, j))) {
        inner.push(lines[j].replace(QUOTE, ""));
        j += 1;
      }
      out.push(`<blockquote>${depth < 4 ? renderBlocks(inner, depth + 1) : `<p>${renderInline(inner.join("\n"))}</p>`}</blockquote>`);
      i = j;
      continue;
    }
    if (ITEM.test(line)) {
      const list = renderList(lines, i);
      out.push(list.html);
      i = list.next;
      continue;
    }
    if (opensTable(lines, i)) {
      const table = renderTable(lines, i);
      out.push(table.html);
      i = table.next;
      continue;
    }
    const para = [line.trim()];
    let j = i + 1;
    while (j < lines.length && !blank(lines[j]) && !opensBlock(lines, j)) {
      para.push(lines[j].trim());
      j += 1;
    }
    out.push(`<p>${renderInline(para.join("\n"))}</p>`);
    i = j;
  }
  return out.join("");
}

/** A message's Markdown as HTML, every character of it escaped and only this file's markup added. */
export function renderMarkdown(source) {
  const lines = String(source ?? "").replace(/\r\n?/g, "\n").replace(/\t/g, "    ").split("\n");
  return renderBlocks(lines, 0);
}
